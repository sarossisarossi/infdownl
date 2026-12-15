"""Ajuste de precios por acciones corporativas, como decorador de una fuente de precios.

`with_corporate_actions(fuente, eventos)` envuelve una función `fuente(nemo) -> list[dict]` (filas con
`fecha` y `precio`) y devuelve otra con el mismo contrato más `factor` y `precio_ajustado`.

Qué ajusta (mismas fórmulas que `investment_evolution`):
- `forward_split` / `reverse_split`: las acciones se multiplican por ratio_new / ratio_old.
- `bonus_issue` (liberadas): se reciben `ratio_new / ratio_old` acciones por cada una, o sea el total se
  multiplica por 1 + ratio_new / ratio_old.
El precio anterior a la fecha efectiva se divide por ese multiplicador. Así la serie queda continua y
comparable con el precio actual. La fecha efectiva es el día siguiente a `fec_lim` (último día con derecho),
salvo en splits grandes, donde se ubica mirando dónde saltó el precio (ver `resolve_events`).

- Dividendos en efectivo (provisorio, definitivo, adicional, eventual, reparto de capital): el precio cae el
  monto pagado. Multiplicador P / (P - D), con P el último cierre con derecho (hasta `fec_lim`) y D el
  `paid_amount` (CLP, igual que los precios SAFP). Van aparte: `precio_ajustado` solo considera splits y
  liberadas; `precio_ajustado_div` agrega además los dividendos (serie de retorno total).

- `spinoff` (división): por cada acción se reciben `ratio_new / ratio_old` acciones de la sociedad nueva
  (contraparte). Multiplicador (P + r·S) / P, con P el primer precio ex de la acción y S el primer precio de la
  nueva el día ex (o el primero que tenga, hasta SPINOFF_MAX_DAYS después). Se trata como acción: entra
  en `precio_ajustado` y en `precio_ajustado_div`.

- Emisión de pago (`rights_issue`): el derecho vale V = n·máx(S − K, 0) por acción antigua, con n = acciones
  nuevas por cada antigua, S el precio al término de la opción (`fec_pago`) y K el precio de ejercicio en CLP.
  Se anota en la fecha ex: multiplicador (P_ex + V) / P_ex; entra solo en `precio_ajustado_div`. Un valor
  anotado a mano (`valor_manual`) reemplaza la fórmula. Si V supera el último precio con derecho es absurdo
  (p. ej. LTM 2022, acciones entregadas semanas después): no se aplica y queda por revisar. Las segundas
  vueltas y remanentes no se suman.

Qué NO ajusta (a propósito): canjes por otra compañía, fusiones y dividendos "optativo" (efectivo o acciones);
requieren precios de ejercicio o de otra compañía.
Eventos que no se pueden aplicar (ratio inválido, o un split sin salto visible en los precios) se listan
con `applied=False` y un `reason`; no mueven el precio.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from datetime import date, timedelta

SPLIT_TYPES = ("forward_split", "reverse_split")
ADJUSTING = SPLIT_TYPES + ("bonus_issue",)
SPINOFF = "spinoff"
SPINOFF_MAX_DAYS = 30      # la sociedad nueva debe tener precio a más tardar estos días después de la fecha ex
CASH_DIVIDENDS = ("provisorio", "definitivo", "adicional", "eventual", "reparto_capital")
DIVIDEND_MAX_YIELD = 0.5   # D / P a partir del cual el dato se considera sospechoso
RIGHTS = "rights_issue"
RIGHTS_MAX_GAP = 30        # días máximos entre una fecha del evento y el precio que se usa


def multiplier(ev: dict) -> float | None:
    """Cuánto se multiplica el número de acciones con el evento, o None si no se puede calcular."""
    a, rn, ro = ev.get("action_type"), ev.get("ratio_new"), ev.get("ratio_old")
    if a not in ADJUSTING or not rn or not ro or rn <= 0 or ro <= 0:
        return None
    return rn / ro if a in SPLIT_TYPES else 1 + rn / ro


def adjusting_events(events: list[dict]) -> list[dict]:
    """Eventos ajustables, ordenados por fecha. Acciones: `multiplier` ya calculado. Dividendos: el
    multiplicador depende del precio y se calcula en `resolve_events`. `applied`/`reason` se resuelven
    después contra los precios."""
    out = []
    for ev in events:
        base = {"fec_lim": ev["fec_lim"], "descrip": ev["descrip"], "ratio_new": None, "ratio_old": None,
                "multiplier": None, "applied": False, "reason": None, "effective_from": None,
                "monto": None, "precio_cum": None}
        if ev.get("kind") == "dividend":
            tipo, pa = ev.get("tipo"), ev.get("paid_amount")
            if tipo == "optativo":
                out.append({**base, "action_type": tipo, "categoria": "dividendo", "monto": pa,
                            "reason": "optativo: se trata como emisión de pago (no se ajusta)"})
            elif tipo in CASH_DIVIDENDS:
                ok = pa is not None and pa > 0
                out.append({**base, "action_type": tipo, "categoria": "dividendo", "monto": pa, "applied": ok,
                            "reason": None if ok else "sin monto pagado"})
            continue
        if ev.get("kind") == "action" and ev.get("action_type") == SPINOFF:
            rn, ro, cp = ev.get("ratio_new"), ev.get("ratio_old"), ev.get("counterparty")
            ok = bool(rn and ro and rn > 0 and ro > 0 and cp)
            out.append({**base, "action_type": SPINOFF, "categoria": "accion", "ratio_new": rn, "ratio_old": ro,
                        "counterparty": cp, "applied": ok,
                        "reason": None if ok else "división sin contraparte o ratio"})
            continue
        if ev.get("kind") == "action" and ev.get("action_type") == RIGHTS and "n" in ev:
            why = ev.get("motivo")
            out.append({**base, "action_type": RIGHTS, "categoria": "emision", "n": ev.get("n"),
                        "strike": ev.get("strike"), "fec_pago": ev.get("fec_pago"),
                        "valor_manual": ev.get("valor_manual"), "nota": ev.get("nota"),
                        "applied": why is None, "reason": why})
            continue
        if ev.get("kind") != "action" or ev.get("action_type") not in ADJUSTING:
            continue
        m = multiplier(ev)
        out.append({**base, "action_type": ev["action_type"], "categoria": "accion",
                    "ratio_new": ev.get("ratio_new"), "ratio_old": ev.get("ratio_old"),
                    "multiplier": m, "applied": m is not None,
                    "reason": None if m is not None else "ratio incompleto o inválido"})
    return sorted(out, key=lambda e: e["fec_lim"])


# Un split/canje grande cambia el precio de forma inconfundible; se busca dónde ocurrió de verdad.
BIG_LOG = 0.5            # |ln multiplicador| desde el cual se verifica contra los precios
JUMP_TOLERANCE = 0.3     # error máximo (en ln) entre el retorno observado y el esperado
WINDOW_BEFORE, WINDOW_AFTER = 3, 45   # días alrededor de fec_lim donde se busca el salto


def resolve_events(prices: list[dict], events: list[dict],
                   precio_de: Callable[[str], list[dict] | None] | None = None,
                   empalmada: list[dict] | None = None) -> list[dict]:
    """Fija desde qué fecha el precio ya es "post-evento" (`effective_from`) y valida cada evento.

    - Liberadas y cambios chicos: no son detectables; el precio ex es el día siguiente a `fec_lim`.
    - Splits/canjes grandes: la fecha efectiva puede caer el mismo día de `fec_lim`, unos días después
      (fines de semana, feriados, huecos en los datos); se toma el día cuyo retorno diario más se parece
      al esperado. Si ninguno se parece (p. ej. precio congelado) no se aplica y se explica.
    - Divisiones (spinoff): `precio_de(contraparte)` entrega los precios de la sociedad nueva (None si no
      tiene o si es la misma serie). Fecha efectiva = primer día con precio después de `fec_lim`. Si se da
      `empalmada` (la serie empalmada en acciones de este nombre), el precio con derecho y el ex salen de ella:
      tras un cambio de nombre, el precio propio del nombre viejo puede seguir publicado (congelado o valorizado
      como la suma de lo recibido) y haría rechazar la división del día del cambio.
    """
    series = [(p["fecha"], p["precio"]) for p in prices if p.get("precio")]
    serie_div = [(p["fecha"], p["precio"]) for p in empalmada if p.get("precio")] if empalmada else series
    out = []
    for ev in events:
        ev = dict(ev)
        if ev["applied"] and ev["categoria"] == "dividendo":
            lim = ev["fec_lim"]
            cum = [(d, p) for d, p in series if d <= lim and (lim - d).days <= 7]
            if not cum:
                ev["applied"], ev["reason"] = False, "sin precio cercano a la fecha límite"
            else:
                price = cum[-1][1]
                if ev["monto"] >= DIVIDEND_MAX_YIELD * price:
                    ev["applied"], ev["reason"] = False, "monto ≥ 50% del precio: dato sospechoso"
                else:
                    ev["precio_cum"] = price
                    ev["multiplier"] = price / (price - ev["monto"])
                    ev["effective_from"] = lim + timedelta(days=1)
        elif ev["applied"] and ev["action_type"] == SPINOFF:
            lim = ev["fec_lim"]
            ex = next(((d, p) for d, p in serie_div if d > lim), None)
            cp_rows = precio_de(ev["counterparty"]) if precio_de else None
            cp_rows = [r for r in (cp_rows or []) if r.get("precio")]
            if ex is None or (ex[0] - lim).days > SPINOFF_MAX_DAYS:
                ev["applied"], ev["reason"] = False, "sin precio ex de la acción después de la división"
            elif not cp_rows:
                ev["applied"], ev["reason"] = False, f"sin precios de {ev['counterparty']} (o es la misma serie)"
            else:
                # sociedad nueva: su primer precio; acción que ya cotizaba (reparto en especie): la del día ex
                first = next((r for r in cp_rows if r["fecha"] >= ex[0]), None)
                if first is None or (first["fecha"] - ex[0]).days > SPINOFF_MAX_DAYS:
                    ev["applied"], ev["reason"] = False, f"{ev['counterparty']} sin precio cerca de la fecha ex"
                else:
                    r = ev["ratio_new"] / ev["ratio_old"]
                    s_val = r * first["precio"]
                    detalle = f"{r:g} {ev['counterparty']} × {first['precio']:,.2f} ({first['fecha'].isoformat()}) por acción"
                    cum = [p for d, p in serie_div if d <= lim]
                    ev["monto"] = s_val
                    # el precio debe caer más o menos lo entregado: precio ex + lo recibido ≈ último precio con derecho
                    if cum and abs(math.log((ex[1] + s_val) / cum[-1])) >= JUMP_TOLERANCE:
                        ev["applied"] = False
                        ev["reason"] = (f"{detalle}; el precio no cae lo esperado ({cum[-1]:,.2f} → {ex[1]:,.2f}): "
                                        "¿precio congelado o ratio mal?")
                    else:
                        ev["multiplier"] = (ex[1] + s_val) / ex[1]
                        ev["effective_from"] = ex[0]
                        ev["reason"] = detalle
        elif ev["applied"] and ev["categoria"] == "emision":
            _resolve_rights(ev, series, serie_div)
        elif ev["applied"]:
            lim = ev["fec_lim"]
            if abs(math.log(ev["multiplier"])) <= BIG_LOG:
                ev["effective_from"] = lim + timedelta(days=1)
            else:
                def best_jump(step: int):
                    """Día (en la ventana) cuyo retorno a `step` registros más se parece al esperado."""
                    best, best_err = None, None
                    for (d0, p0), (d1, p1) in zip(series, series[step:]):
                        if lim - timedelta(days=WINDOW_BEFORE) <= d1 <= lim + timedelta(days=WINDOW_AFTER):
                            err = abs(math.log(p1 / p0) + math.log(ev["multiplier"]))
                            if best_err is None or err < best_err:
                                best, best_err = d1, err
                    return best, best_err

                best, best_err = best_jump(1)
                if best is not None and best_err >= JUMP_TOLERANCE:
                    # Un precio intermedio mal publicado (p. ej. con dígitos de menos) rompe el salto diario:
                    # se acepta el salto a dos registros, saltándose ese dato, que queda como pico aislado.
                    best2, err2 = best_jump(2)
                    if best2 is not None and err2 < JUMP_TOLERANCE:
                        prev = max(d for d, _ in series if d < best2)
                        best, best_err = best2, err2
                        ev["reason"] = f"salto en dos días; precio del {prev.isoformat()} parece mal publicado"
                if best is not None and best_err < JUMP_TOLERANCE:
                    ev["effective_from"] = best
                else:
                    ev["applied"] = False
                    ev["reason"] = ("sin precios alrededor del evento" if best is None
                                    else "no se observa el salto de precio esperado (¿precio congelado?)")
        out.append(ev)
    return out


def _resolve_rights(ev: dict, series: list, serie_div: list) -> None:
    """Valor del derecho de una emisión de pago y su multiplicador (ver la cabecera del módulo)."""
    def reject(why: str) -> None:
        ev["applied"], ev["reason"] = False, why

    lim, manual = ev["fec_lim"], ev.get("valor_manual")
    ex = next(((d, p) for d, p in serie_div if d > lim), None)
    cum = [(d, p) for d, p in serie_div if d <= lim]
    if ex is None or not cum or (ex[0] - lim).days > RIGHTS_MAX_GAP or (lim - cum[-1][0]).days > RIGHTS_MAX_GAP:
        return reject("sin precio de la acción alrededor de la fecha límite")
    cum_price = cum[-1][1]
    ev["precio_cum"] = cum_price
    if manual is not None:
        value = manual
        detalle = f"valor anotado a mano {manual:,.4g} por acción" + (f": {ev['nota']}" if ev.get("nota") else "")
    else:
        term, n, k = ev.get("fec_pago"), ev.get("n"), ev.get("strike")
        if term is None or term <= lim:
            return reject("sin fecha de término de la opción")
        if not series or series[-1][0] < term:
            return reject("la opción todavía no tiene precio al término")
        at = next(((d, p) for d, p in reversed(series) if d <= term), None)
        if at is None or at[0] <= lim or (term - at[0]).days > RIGHTS_MAX_GAP:
            return reject("sin precio de la acción al término de la opción")
        value = n * max(at[1] - k, 0.0)
        detalle = f"{n:.4g} × máx({at[1]:,.6g} − {k:,.6g}, 0) = {value:,.4g} por acción ({at[0].isoformat()})"
        if value > cum_price:
            ev["monto"] = value
            return reject(f"por revisar: {detalle} vale más que la acción ({cum_price:,.6g})")
    ev["monto"] = value
    ev["multiplier"] = (ex[1] + value) / ex[1]
    ev["effective_from"] = ex[0]
    ev["reason"] = detalle


def apply_adjustments(prices: list[dict], events: list[dict]) -> list[dict]:
    """Agrega a cada fila `factor`/`precio_ajustado` (splits y liberadas) y `factor_div`/`precio_ajustado_div`
    (además dividendos). `events` ya resueltos por `resolve_events`."""
    applied = [(e["effective_from"], e["multiplier"], e["categoria"]) for e in events if e["applied"]]
    out = []
    for p in prices:
        d: date = p["fecha"]
        factor = factor_div = 1.0
        for eff, m, cat in applied:
            if d < eff:
                factor_div *= m
                if cat == "accion":
                    factor *= m
        precio = p.get("precio")
        out.append({**p, "factor": factor, "precio_ajustado": None if precio is None else precio / factor,
                    "factor_div": factor_div, "precio_ajustado_div": None if precio is None else precio / factor_div})
    return out


def _scaled(rows: list[dict], seg_nemo: str, scale: float, lo: date | None, hi: date | None) -> list[dict]:
    out = []
    for r in rows:
        if (lo is not None and r["fecha"] <= lo) or (hi is not None and r["fecha"] > hi):
            continue
        p = r.get("precio")
        out.append({**r, "precio_origen": p, "precio": None if p is None else p * scale, "origen": seg_nemo})
    return out


def with_corporate_actions(
    fuente: Callable[[str], list[dict]],
    eventos: Callable[[str], list[dict]],
    enlaces: Callable[[], list[dict]] | None = None,
    norm: Callable[[str], str] = lambda n: n.strip().upper(),
    nombre: Callable[[str], str | None] = lambda n: n,
):
    """Decora `fuente`: devuelve (filas con precio ajustado, eventos considerados, empalmes).

    `enlaces()` entrega los canjes registrados {pred, succ, fec_lim, ratio_new, ratio_old, descrip}: quien
    tenía `pred` recibe `ratio_new / ratio_old` acciones de `succ`. Con ellos la serie del nemo pedido se
    prolonga hacia atrás (antecesores) y hacia adelante (sucesores), convertida a acciones del nemo pedido;
    `nombre` traduce un nombre normalizado al nombre del origen de precios (None si no existe).
    """

    def build(nemo: str):
        root = norm(nemo)
        segs: dict[str, dict] = {root: {"name": nemo, "scale": 1.0, "lo": None, "hi": None,
                                        "rows": fuente(nemo)}}
        links = [l for l in (enlaces() if enlaces else []) if l["pred"] != l["succ"]
                 and l.get("ratio_new") and l.get("ratio_old") and l["ratio_new"] > 0 and l["ratio_old"] > 0]
        used, skipped = [], []
        parent = {}

        def find(x):
            while parent.setdefault(x, x) != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for l in links:
            if l.get("rename"):
                parent[find(l["pred"])] = find(l["succ"])

        def alias_group(n):
            r = find(n)
            return {m for m in list(parent) if find(m) == r} | {n}

        stack = [(root, ("pred", "succ"))]
        while stack:
            cur, directions = stack.pop()
            # Desde un antecesor solo se sigue hacia más atrás, y desde un sucesor hacia más adelante;
            # si no, se saltaría a "hermanos" (otras series con el mismo sucesor) y se duplicarían fechas.
            for direction in directions:
                cands = []
                for l in links:
                    other = l["pred"] if direction == "pred" else l["succ"]
                    me = l["succ"] if direction == "pred" else l["pred"]
                    if me != cur or other in segs:
                        continue
                    if direction == "pred" and not l.get("rename"):
                        first = min((r["fecha"] for r in segs[cur]["rows"]), default=None)
                        if first is not None and first <= l["fec_lim"]:
                            # El sucesor ya cotizaba antes del canje: no es un cambio de nombre sino una
                            # fusión/absorción; su historial no incluye al antecesor.
                            skipped.append({**l, "reason": f"{cur} ya cotizaba antes del canje (no es cambio de nombre)"})
                            continue
                    name = nombre(other)
                    if name is None:
                        skipped.append({**l, "reason": f"{other} no tiene precios ACC en el parquet"})
                        continue
                    cands.append((l, other, name, fuente(name)))
                cands = [c for c in cands if c[3]]
                if not cands:
                    continue
                # un solo vecino por lado: el de historia más larga (los demás se solapan en el tiempo)
                cands.sort(key=lambda c: len(c[3]), reverse=True)
                l, other, name, rows = cands[0]
                for c in cands[1:]:
                    skipped.append({**c[0], "reason": f"no unido: ya se unió {other}"})
                rn, ro, lim = l["ratio_new"], l["ratio_old"], l["fec_lim"]
                c = segs[cur]
                if direction == "pred":
                    segs[other] = {"name": name, "scale": c["scale"] * ro / rn, "lo": None, "hi": lim, "rows": rows,
                                   "heredar": (cur, lim)}
                    c["lo"] = lim if c["lo"] is None else max(c["lo"], lim)
                else:
                    segs[other] = {"name": name, "scale": c["scale"] * rn / ro, "lo": lim, "hi": None, "rows": rows}
                    c["hi"] = lim if c["hi"] is None else min(c["hi"], lim)
                used.append(l)
                stack.append((other, (direction,)))

        combined, evs = [], []
        for sg in segs.values():
            combined += _scaled(sg["rows"], sg["name"], sg["scale"], sg["lo"], sg["hi"])
        combined.sort(key=lambda r: r["fecha"])
        for key, sg in segs.items():
            # las divisiones se validan contra la serie empalmada, en acciones de este segmento (ver resolve_events)
            empalmada = [{"fecha": r["fecha"], "precio": r["precio"] / sg["scale"]} for r in combined
                         if r.get("precio")] if len(segs) > 1 else None
            raw = list(eventos(sg["name"]))
            heredado = None
            grupo = alias_group(norm(sg["name"]))
            if len(grupo) > 1:
                # Cambio de nombre registrado: la bolsa guarda el historial bajo un solo nombre. Se juntan los
                # eventos de todos los nombres del papel (sin duplicar); abajo se recortan al tramo del segmento.
                visto = {(e.get("kind"), e["fec_lim"], e["descrip"], e.get("tipo") or e.get("action_type")) for e in raw}
                for g in sorted(grupo):
                    if g == norm(sg["name"]):
                        continue
                    for e in eventos(nombre(g) or g):
                        k = (e.get("kind"), e["fec_lim"], e["descrip"], e.get("tipo") or e.get("action_type"))
                        if k not in visto:
                            visto.add(k)
                            raw.append(e)
            elif sg.get("heredar") and not [e for e in adjusting_events(raw) if e["categoria"] != "emision"]:
                # Renombre: el historial de eventos quedó guardado bajo el nombre nuevo (la bolsa lo lista
                # así). Un antecesor sin eventos propios hereda los del sucesor anteriores al canje.
                cur_key, lim = sg["heredar"]
                heredado = segs[cur_key]["name"]
                raw = [e for e in eventos(heredado) if e["fec_lim"] <= lim]
            def precio_de(cp: str, grupo=grupo) -> list[dict] | None:
                n = norm(cp)
                if n in grupo:
                    return None
                name = nombre(n)
                return fuente(name) if name else None

            own = resolve_events(sg["rows"], adjusting_events(raw), precio_de, empalmada)
            for e in own:
                e["heredado_de"] = heredado
                lo, hi = sg["lo"], sg["hi"]
                if (lo is None or e["fec_lim"] > lo) and (hi is None or e["fec_lim"] <= hi):
                    evs.append({**e, "nemo": sg["name"]})
        evs.sort(key=lambda e: e["fec_lim"])
        # razón en el empalme: ~1 si el precio es continuo al cambiar de nombre
        empalmes = []
        for l in used:
            pre = [r for r in combined if r["origen"] == segs[l["pred"]]["name"]]
            post = [r for r in combined if r["origen"] == segs[l["succ"]]["name"]]
            ratio = (post[0]["precio"] / pre[-1]["precio"]) if pre and post and pre[-1]["precio"] and post[0]["precio"] else None
            empalmes.append({**l, "empalmado": True, "reason": None, "razon_empalme": ratio})
        empalmes += [{**l, "empalmado": False, "razon_empalme": None} for l in skipped]
        return apply_adjustments(combined, evs), evs, sorted(empalmes, key=lambda e: e["fec_lim"])

    return build
