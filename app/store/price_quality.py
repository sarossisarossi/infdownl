"""Calidad de la serie de precios de un nemo, mirando retornos de la serie YA ajustada.

Idea: tras ajustar por splits, liberadas, canjes y dividendos, un buen precio no debería tener saltos
enormes de un día a otro. Lo que queda es dato dudoso o una acción corporativa que falta registrar.

Estados:
- `bien`: sin saltos grandes ni eventos sin aplicar.
- `revisar`: algún salto > JUMP, o dividendos/eventos que no se pudieron aplicar.
- `detalle`: >= DETAIL_JUMPS saltos > BIG, o un split/liberada que no se pudo aplicar, o un retorno de
  5 días > FIVE_DAY junto con al menos 2 saltos > BIG. Un salto aislado es normal en acciones poco líquidas.
Cada salto se clasifica como `escalon` (el precio se queda en el nuevo nivel: típico de una acción corporativa
que falta) o `pico` (vuelve al nivel anterior: típico de un dato malo).
- `inactiva`: no tiene nada raro pero el precio lleva >= INACTIVE_DAYS días repetido (sin transacciones).
"""
from __future__ import annotations

from datetime import date

import numpy as np

JUMP = 0.25            # retorno diario sobre el que se pide revisar
BIG = 0.50             # retorno diario sobre el que se pide revisar en detalle
FIVE_DAY = 1.0         # retorno a 5 registros sobre el que se pide revisar en detalle
MAX_GAP_DAYS = 10      # un retorno entre registros más separados que esto no es "diario"
INACTIVE_DAYS = 90     # días de precio repetido al final de la serie
TOP = 5
DETAIL_JUMPS = 3        # saltos > BIG a partir de los cuales se pide revisar en detalle
RETURN_WITHIN = 0.25    # un salto es `pico` si 5 registros después el precio vuelve a este rango del anterior


def assess(nemo: str, rows: list[dict], events: list[dict], splices: list[dict]) -> dict:
    ok = [r for r in rows if r.get("precio_ajustado_div") and r["precio_ajustado_div"] > 0]
    out = {"nemo": nemo, "registros": len(rows), "desde": rows[0]["fecha"] if rows else None,
           "hasta": rows[-1]["fecha"] if rows else None}
    reasons: list[str] = []
    level = 0  # 0 bien, 1 revisar, 2 detalle

    jumps = []
    max5 = (None, None)
    if len(ok) >= 2:
        p = np.array([r["precio_ajustado_div"] for r in ok], dtype=float)
        d = [r["fecha"] for r in ok]
        r1 = p[1:] / p[:-1] - 1
        gaps = np.array([(d[i + 1] - d[i]).days for i in range(len(d) - 1)])
        valid = gaps <= MAX_GAP_DAYS
        for i in np.argsort(-np.abs(r1)):
            if valid[i] and abs(r1[i]) >= JUMP and len(jumps) < 10_000:
                back = p[min(i + 6, len(p) - 1)]
                tipo = "pico" if abs(back / p[i] - 1) < RETURN_WITHIN else "escalon"
                jumps.append({"fecha": d[i + 1], "ret": float(r1[i]), "antes": float(p[i]), "despues": float(p[i + 1]),
                              "tipo": tipo})
        out["max_gap_dias"] = int(gaps.max())
        out["huecos"] = int((gaps > MAX_GAP_DAYS).sum())
        if len(p) > 5:
            r5 = p[5:] / p[:-5] - 1
            k = int(np.argmax(np.abs(r5)))
            max5 = (float(r5[k]), d[k + 5])
    else:
        out["max_gap_dias"], out["huecos"] = None, 0
    n25 = len(jumps)
    n50 = sum(1 for j in jumps if abs(j["ret"]) >= BIG)
    out.update({"saltos_25": n25, "saltos_50": n50, "top_saltos": jumps[:TOP],
                "max_ret_dia": jumps[0]["ret"] if jumps else (float(np.max(np.abs(r1))) if len(ok) >= 2 else None),
                "max_ret_5d": max5[0], "max_ret_5d_fecha": max5[1]})
    esc = sum(1 for j in jumps if j["tipo"] == "escalon" and abs(j["ret"]) >= BIG)
    if n50 >= DETAIL_JUMPS:
        level = max(level, 2); reasons.append(f"{n50} saltos diarios de 50% o más sin explicar ({esc} escalones, {n50 - esc} picos)")
    elif n50:
        level = max(level, 1); reasons.append(f"{n50} salto(s) diario(s) de 50% o más ({esc} escalón, {n50 - esc} pico)")
    elif n25:
        level = max(level, 1); reasons.append(f"{n25} salto(s) diario(s) de 25% o más")
    if max5[0] is not None and abs(max5[0]) >= FIVE_DAY:
        level = max(level, 2 if n50 >= 2 else 1); reasons.append(f"retorno de 5 días de {max5[0]:+.0%} ({max5[1]})")
    if out["huecos"]:
        reasons.append(f"{out['huecos']} hueco(s) de más de {MAX_GAP_DAYS} días en los datos")

    # precio repetido
    prices = [r["precio"] for r in rows if r.get("precio") is not None]
    longest = run = 1 if prices else 0
    for a, b in zip(prices, prices[1:]):
        run = run + 1 if a == b else 1
        longest = max(longest, run)
    trailing = 0
    for v in reversed(prices):
        if v == prices[-1]:
            trailing += 1
        else:
            break
    out["racha_repetida"], out["repetido_al_final"] = longest, trailing

    # eventos que no se pudieron aplicar (solo los que caen dentro del rango de precios)
    first = rows[0]["fecha"] if rows else date.max
    unapplied_acc = [e for e in events if e["categoria"] == "accion" and not e["applied"] and e["fec_lim"] >= first]
    unapplied_div = [e for e in events if e["categoria"] == "dividendo" and not e["applied"] and e["fec_lim"] >= first
                     and e["reason"] and not e["reason"].startswith(("sin precio cercano", "optativo"))]
    if unapplied_acc:
        level = max(level, 2)
        reasons.append("no se pudo aplicar: " + "; ".join(f"{e['action_type']} {e['fec_lim']} ({e['reason']})" for e in unapplied_acc[:3]))
    if unapplied_div:
        level = max(level, 1)
        sos = sum(1 for e in unapplied_div if e["reason"].startswith("monto"))
        sm = sum(1 for e in unapplied_div if e["reason"].startswith("sin monto"))
        if sos:
            reasons.append(f"{sos} dividendo(s) con monto >= 50% del precio")
        if sm:
            reasons.append(f"{sm} dividendo(s) sin monto pagado")
    # los hermanos de un mismo sucesor ("ya se unió ...") son por diseño; solo importan los que no se pudieron unir
    skipped = [s for s in splices if not s["empalmado"] and not (s.get("reason") or "").startswith("no unido")]
    out["eventos_aplicados"] = sum(1 for e in events if e["applied"])
    out["eventos_sin_aplicar"] = len(unapplied_acc) + len(unapplied_div)
    out["empalmes"] = sum(1 for s in splices if s["empalmado"])
    if skipped:
        reasons.append(f"{len(skipped)} canje(s) registrado(s) sin unir")

    if level == 0 and trailing >= INACTIVE_DAYS:
        status = "inactiva"
        reasons.append(f"mismo precio los últimos {trailing} registros (sin transacciones)")
    else:
        status = ("bien", "revisar", "detalle")[level]
        if trailing >= INACTIVE_DAYS:
            reasons.append(f"mismo precio los últimos {trailing} registros (sin transacciones)")
    score = 5 * len(unapplied_acc) + 3 * n50 + n25 + 2 * len(unapplied_div) + (3 if level == 2 and max5[0] and abs(max5[0]) >= FIVE_DAY else 0)
    out.update({"estado": status, "razones": reasons, "puntaje": score})
    return out


SPIKE_MIN = 0.3        # |salto| mínimo (en ln ≈ ×1.35) del pico respecto del precio anterior
SPIKE_BACK = 0.1       # tras el pico, el precio vuelve a este rango (en ln) del anterior
SPIKE_MAX_DAYS = 3     # largo máximo del tramo anómalo


def _suggest(raw: float, prev_raw: float | None, next_raw: float | None) -> tuple[float | None, str]:
    """Valor sugerido para un precio anómalo: el mismo con la coma corrida si calza con un vecino (error de
    dígitos, p. ej. 2,6886 → 268,86); si no, el precio publicado antes del pico."""
    opts = []
    for c in (next_raw, prev_raw):
        if c and raw and c > 0 and raw > 0:
            r = np.log10(c / raw)
            k = int(round(r))
            if k != 0 and abs(r - k) < 0.05:
                opts.append(k)
    if opts:
        k = min(opts, key=abs)
        return raw * 10 ** k, f"coma corrida ({'×' if k > 0 else '÷'}{10 ** abs(k):g})"
    return prev_raw, "precio del día anterior"


def spikes(nemo: str, rows: list[dict]) -> list[dict]:
    """Tramos de 1 a SPIKE_MAX_DAYS días en que el precio ajustado salta y luego vuelve al nivel anterior:
    típico de un precio mal publicado. Solo filas propias del nemo (no las empalmadas de otro)."""
    s = [r for r in rows if r.get("origen", nemo) == nemo and r.get("precio_ajustado_div")
         and r["precio_ajustado_div"] > 0 and r.get("precio")]
    out, used = [], set()
    for k in range(1, SPIKE_MAX_DAYS + 1):
        for i in range(1, len(s) - k):
            if any(j in used for j in range(i, i + k)):
                continue
            a0, ak = s[i - 1]["precio_ajustado_div"], s[i + k]["precio_ajustado_div"]
            lv = [np.log(s[j]["precio_ajustado_div"] / a0) for j in range(i, i + k)]
            if (all(abs(v) >= SPIKE_MIN for v in lv) and all(np.sign(v) == np.sign(lv[0]) for v in lv)
                    and abs(np.log(ak / a0)) <= SPIKE_BACK):
                for j in range(i, i + k):
                    used.add(j)
                    sug, why = _suggest(s[j]["precio"], s[i - 1]["precio"], s[i + k]["precio"])
                    out.append({"nemo": nemo, "fecha": s[j]["fecha"], "dias": k, "precio_safp": s[j]["precio"],
                                "precio_anterior": s[i - 1]["precio"], "fecha_anterior": s[i - 1]["fecha"],
                                "precio_siguiente": s[i + k]["precio"], "fecha_siguiente": s[i + k]["fecha"],
                                "salto": float(np.exp(lv[j - i])), "sugerido": sug, "motivo": why})
    return sorted(out, key=lambda x: -abs(np.log(x["salto"])))
