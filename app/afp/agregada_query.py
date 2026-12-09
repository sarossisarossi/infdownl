"""Consulta de la cartera agregada (cartera_agregada.parquet, formato largo): catálogo de cuadros y series por mes.

Detalles que resuelve:
- Los cuadros 25 y 26 hasta 2012-03 eran derivados nacionales/extranjeros; desde 2012-04 esos cuadros son el 27 y
  el 28 y el 25/26 pasan a ser otra cosa. Se agrupan por "tema": derivados antiguos → 27/28, para que la serie siga.
- Una misma glosa puede repetirse dentro de un cuadro (p. ej. ACC en instituciones financieras y en empresas, o
  DERIVADOS nacional y extranjero). Se distingue con el nemotécnico del detalle, si lo hay, o con el grupo: el
  encabezado anterior que termina en TOTAL (cuadro 1) o el siguiente renglón que empieza con TOTAL (cuadro 3)."""
from __future__ import annotations

import re
import threading
from collections import OrderedDict
from pathlib import Path

import pandas as pd
import pyarrow.dataset as ds
import pyarrow.parquet as pq

from app.afp import agregada as A

MAX_ROWS = 500
_lock = threading.Lock()
_catalog_cache: dict = {"key": None, "value": None}
_tema_cache: OrderedDict = OrderedDict()  # (mtime, tema) → DataFrame con etiquetas
_TEMA_CACHE_SIZE = 4


class QueryError(ValueError):
    pass


def _output() -> Path:
    out = A.paths()[1]
    if not out.exists():
        raise FileNotFoundError("todavía no hay cartera_agregada.parquet: descárgala y consolídala en ConsolidaAfp")
    return out


def _tema(cuadro: int, titulo: str | None) -> int:
    if cuadro in (25, 26) and titulo and "DERIVADOS" in titulo.upper():
        return cuadro + 2
    return cuadro


def clean_title(titulo: str | None) -> str:
    """Quita 'CUADRO Nº n:', el tipo de fondo y las notas del título, para mostrarlo como nombre del tema."""
    t = re.sub(r"^\s*CUADRO\s*N\S*\s*\d+\s*:?\s*", "", titulo or "", flags=re.I)
    t = re.sub(r"\s+(DEL FONDO |DE LOS FONDOS DE PENSIONES )?TIPO [A-E]\b,?", "", t)
    t = re.sub(r"\s*\(\d+\)\s*$", "", t)
    return re.sub(r"\s+", " ", t).strip()


def seccion_label(seccion: str | None) -> str:
    if not seccion:
        return "Total"
    parts = [] if "tipofondo=" in seccion or "fondos_por_moneda_objeto=" in seccion else ["Total"]
    for kv in seccion.split("; "):
        k, _, v = kv.partition("=")
        parts.append(f"Fondo {v}" if k == "tipofondo" else v)
    return " · ".join(parts)


def catalog() -> list[dict]:
    """Un elemento por tema: número, título vigente, meses, secciones, medidas y columnas disponibles."""
    out = _output()
    key = out.stat().st_mtime_ns
    with _lock:
        if _catalog_cache["key"] == key:
            return _catalog_cache["value"]
    t = pq.read_table(str(out), columns=["periodo", "cuadro", "titulo", "seccion", "medida", "col_tipo", "columna"])
    df = t.group_by(["periodo", "cuadro", "titulo", "seccion", "medida", "col_tipo", "columna"]).aggregate([]).to_pandas()
    df["tema"] = [_tema(c, ti) for c, ti in zip(df.cuadro, df.titulo)]
    items = []
    for tema, d in df.groupby("tema"):
        last = d.periodo.max()
        dl = d[d.periodo == last]
        # el título vigente: el de la sección total si existe (sin "TIPO A")
        titulo = clean_title(dl.sort_values("seccion", na_position="first").titulo.iloc[0])
        secciones = sorted(d.seccion.dropna().unique().tolist(), key=lambda s: ("tipofondo=" in s, s))
        if d.seccion.isna().any():
            secciones = [""] + secciones
        col_order = {"tipofondo": 0, "afp": 1, "instrumento": 2, "zona_geografica": 3, "total": 9}
        cols = (d.drop_duplicates("columna").assign(o=lambda x: x.col_tipo.map(col_order).fillna(5))
                .sort_values(["o", "columna"]).columna.tolist())
        items.append({
            "tema": int(tema), "titulo": titulo, "desde": d.periodo.min(), "hasta": last,
            "meses": int(d.periodo.nunique()),
            "secciones": [{"value": s, "label": seccion_label(s)} for s in secciones],
            "medidas": sorted(d.medida.unique().tolist(), key=lambda m: (not m.startswith("monto"), m)),
            "columnas": cols,
        })
    with _lock:
        _catalog_cache.update(key=key, value=items)
    return items


_DETALLE_KEYS = ("nemotecnico", "unidad_indexada")  # lo que distingue filas de igual glosa (no cambia con el tiempo)


def _is_header(glosa: str) -> bool:
    """Encabezado de grupo: en mayúsculas y que no sea un total al pie."""
    u = glosa.upper()
    return glosa == u and any(ch.isalpha() for ch in glosa) and not u.startswith(("TOTAL", "SUBTOTAL"))


def _rules(base: list[str], glosas: list[str]) -> list:
    """Reglas para dar contexto a una glosa repetida, en orden de preferencia. Cada una devuelve el contexto del
    renglón i, o None si no aplica."""
    n = len(glosas)
    up = [g.upper() for g in glosas]
    counts: dict[str, int] = {}
    for b in base:
        counts[b] = counts.get(b, 0) + 1

    def prev(i, cond):
        return next((glosas[j] for j in range(i - 1, -1, -1) if cond(j)), None)

    def nxt(i, cond):
        return next((glosas[j] for j in range(i + 1, n) if cond(j)), None)

    return [
        # hijo en minúsculas bajo un encabezado en mayúsculas (cuadro 28: WEMC / WEMV)
        lambda i: prev(i, lambda j: _is_header(glosas[j])) if glosas[i] != up[i] else None,
        # encabezado que termina en TOTAL (cuadro 1: INVERSIÓN NACIONAL TOTAL)
        lambda i: prev(i, lambda j: up[j].endswith("TOTAL")),
        # total al pie (cuadro 3: TOTAL INSTITUCIONES FINANCIERAS; cuadro 26: SUBTOTAL RENTA FIJA)
        lambda i: nxt(i, lambda j: up[j].startswith(("TOTAL", "SUBTOTAL"))),
        # renglón anterior que no se repite (cuadro 5: Categoria AA › Nacional)
        lambda i: prev(i, lambda j: counts[base[j]] == 1),
    ]


def _label_rows(d: pd.DataFrame) -> pd.DataFrame:
    """Agrega 'etiqueta': nombre único y estable de cada renglón dentro de periodo + sección.

    Recorre los renglones en el orden del XML. 'Grupo:item' abre un grupo que sigue hasta el próximo ':' o hasta
    que la numeración de filas vuelve a empezar (bloque nuevo, p. ej. cuadro 29). El nemotécnico o la unidad
    indexada del detalle se agregan al nombre. Una glosa que se repite en algún mes lleva su contexto en todos los
    meses, con la misma regla, para que la serie no se corte cuando un mes aparece una sola vez."""
    d = d.reset_index(drop=True)
    seccion_chg = (d.periodo != d.periodo.shift()) | (d.seccion != d.seccion.shift())
    unit_chg = seccion_chg | (d.fila != d.fila.shift()) | (d.glosa != d.glosa.shift())
    unit = unit_chg.cumsum().to_numpy() - 1
    first = d[unit_chg.to_numpy()]
    grp_ids = (first.periodo != first.periodo.shift()) | (first.seccion != first.seccion.shift())

    groups = []  # (base, glosas) por periodo + sección, en orden
    for _, g in first.groupby(grp_ids.cumsum(), sort=False):
        items = []
        grupo, prev_fila = None, None
        for fila, glosa, detalle in zip(g.fila, g.glosa, g.detalle):
            glosa = (glosa or "").strip()
            if prev_fila is not None and fila < prev_fila:
                grupo = None  # bloque nuevo
            prev_fila = fila
            if ":" in glosa:
                grupo, glosa = (x.strip() for x in glosa.split(":", 1))
            extra = [v.strip() for k, _, v in (kv.strip().partition("=") for kv in (detalle or "").split(";"))
                     if k in _DETALLE_KEYS and v]
            items.append((grupo, glosa, " · ".join(extra)))
        base = [(f"{gr} › " if gr else "") + it + (f" · {ex}" if ex else "") for gr, it, ex in items]
        groups.append((base, [it for _, it, _ in items]))

    # 1ª pasada: para cada glosa repetida, qué regla la distingue (la más usada entre los meses)
    votes: dict[str, dict[int, int]] = {}
    for base, glosas in groups:
        rules = _rules(base, glosas)
        dup: dict[str, list[int]] = {}
        for i, b in enumerate(base):
            dup.setdefault(b, []).append(i)
        for b, idx in dup.items():
            if len(idx) < 2:
                continue
            for r, rule in enumerate(rules):
                c = [rule(i) for i in idx]
                if all(c) and len(set(c)) == len(c):
                    votes.setdefault(b, {}).setdefault(r, 0)
                    votes[b][r] += 1
                    break
    chosen = {b: max(v, key=v.get) for b, v in votes.items()}

    # 2ª pasada: etiquetas
    labels: list[str] = []
    for base, glosas in groups:
        rules = _rules(base, glosas)
        seen: dict[str, int] = {}
        for i, lab in enumerate(base):
            if lab in chosen and (c := rules[chosen[lab]](i)):
                lab = f"{lab} ({c})"
            n = seen.get(lab, 0)
            seen[lab] = n + 1
            labels.append(f"{lab} #{n + 1}" if n else lab)
    # orden: posición del renglón dentro del mes, en el orden del XML (la numeración de filas se reinicia por bloque)
    return d.assign(etiqueta=pd.Series(labels).to_numpy()[unit], orden=d.groupby("periodo").cumcount())


def _tema_frame(tema: int) -> pd.DataFrame:
    out = _output()
    key = (out.stat().st_mtime_ns, tema)
    with _lock:
        if key in _tema_cache:
            _tema_cache.move_to_end(key)
            return _tema_cache[key]
    cuadros = [tema] + ([tema - 2] if tema in (27, 28) else [])
    t = ds.dataset(str(out)).to_table(filter=ds.field("cuadro").isin(cuadros),
                                      columns=["periodo", "cuadro", "titulo", "subtitulo", "seccion", "fila", "glosa",
                                               "detalle", "columna", "medida", "valor"])
    df = t.to_pandas()
    if tema in (25, 26):  # sin los derivados antiguos
        df = df[[_tema(c, ti) == tema for c, ti in zip(df.cuadro, df.titulo)]]
    elif tema in (27, 28):
        df = df[[_tema(c, ti) == tema for c, ti in zip(df.cuadro, df.titulo)]]
    df = df[df.valor.notna()].assign(seccion=lambda x: x.seccion.fillna(""))
    df = _label_rows(df)
    with _lock:
        _tema_cache[key] = df
        while len(_tema_cache) > _TEMA_CACHE_SIZE:
            _tema_cache.popitem(last=False)
    return df


def serie(tema: int, seccion: str = "", medida: str | None = None, columnas: list[str] | None = None,
          desde: str | None = None, hasta: str | None = None, texto: str | None = None) -> dict:
    """Valores de un tema por mes. Filas: etiqueta (+ columna si se piden varias). Meses en columnas."""
    cat = {c["tema"]: c for c in catalog()}
    if tema not in cat:
        raise QueryError(f"no existe el cuadro {tema}")
    info = cat[tema]
    medida = medida or info["medidas"][0]
    if medida not in info["medidas"]:
        raise QueryError(f"el cuadro {tema} no tiene la medida {medida} (tiene {', '.join(info['medidas'])})")
    for v in (desde, hasta):
        if v and not re.fullmatch(r"\d{4}-\d{2}", v):
            raise QueryError(f"mes no válido: {v} (AAAA-MM)")
    df = _tema_frame(tema)
    if seccion not in {s["value"] for s in info["secciones"]}:
        raise QueryError(f"el cuadro {tema} no tiene la sección {seccion!r}")
    m = (df.seccion == (seccion or "")) & (df.medida == medida)
    if columnas:
        m &= df.columna.isin(columnas)
    if desde:
        m &= df.periodo >= desde
    if hasta:
        m &= df.periodo <= hasta
    if texto and texto.strip():
        tx = texto.strip()
        m &= (df.etiqueta.str.contains(tx, case=False, regex=False)
              | df.detalle.fillna("").str.contains(tx, case=False, regex=False))
    d = df[m]
    months = sorted(d.periodo.unique().tolist())
    if d.empty:
        return {"tema": tema, "titulo": info["titulo"], "subtitulo": None, "medida": medida, "months": [],
                "columnas": [], "rows": [], "truncated": False, "n_rows": 0}
    # orden de las filas: el del cuadro en el último mes en que aparecen
    last = d.sort_values("periodo").groupby("etiqueta").agg(periodo=("periodo", "last"))
    orden = d.merge(last.reset_index(), on=["etiqueta", "periodo"]).groupby("etiqueta").orden.min()
    col_pos = {c: i for i, c in enumerate(info["columnas"])}
    cols = sorted(d.columna.unique().tolist(), key=lambda c: col_pos.get(c, 999))
    # si hubiera dos valores para la misma etiqueta/columna/mes (no debiera), se toma el primero
    g = d.drop_duplicates(["periodo", "etiqueta", "columna"]).pivot(index=["etiqueta", "columna"], columns="periodo",
                                                                     values="valor")
    keys = sorted(g.index, key=lambda k: (orden.get(k[0], 10**9), col_pos.get(k[1], 999)))
    n_rows = len(keys)
    keys = keys[:MAX_ROWS]
    rows = []
    for et, col in keys:
        vals = g.loc[(et, col)]
        rows.append({"etiqueta": et, "columna": col,
                     "values": {p: float(v) for p, v in vals.items() if pd.notna(v)}})
    sub = d[d.periodo == months[-1]].subtitulo.dropna()
    return {"tema": tema, "titulo": info["titulo"], "subtitulo": sub.iloc[0] if len(sub) else None, "medida": medida,
            "months": months, "columnas": cols, "rows": rows, "truncated": n_rows > MAX_ROWS, "n_rows": n_rows}
