"""Cartera agregada de los Fondos de Pensiones (Superintendencia de Pensiones, Centro de Estadísticas).

Origen: https://www.spensiones.cl/apps/centroEstadisticas/paginaCuadrosCCEE.php?menu=sci&menuN1=estfinfp&menuN2=NOID
listbox "aaaamm1" (2. Cartera de inversiones agregada, desde 2008/09). Por cada mes:

  1. página del mes   /apps/loadCarteras/loadCarAgr.php?...&periodo=AAAAMM   (pide Referer; sin él, página vacía)
  2. primer enlace    /apps/GetFile_v2.0.php?param=<cifrado, cambia por mes>  → cartera_agregadaAAAAMM.zip
  3. el zip trae un XML con ~30 cuadros (26 en 2008); los cuadros cambian con los años.

La consolidación pasa todos los XML a un parquet en formato largo (una fila por valor), que aguanta que los
cuadros cambien: periodo, cuadro, título, sección (p. ej. tipofondo=A), fila, glosa, detalle, tipo de columna
(tipofondo, afp, instrumento, zona_geografica, total…), columna, medida (monto_dolares, monto_pesos,
porcentaje…), valor numérico o texto."""
from __future__ import annotations

import re
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from xml.etree import ElementTree as ET

import pyarrow as pa
import pyarrow.parquet as pq
import requests

from app.config import get_settings

BASE = "https://www.spensiones.cl"
MENU_URL = f"{BASE}/apps/centroEstadisticas/paginaCuadrosCCEE.php?menu=sci&menuN1=estfinfp&menuN2=NOID"
PAGE_URL = f"{BASE}/apps/loadCarteras/loadCarAgr.php?menu=sci&menuN1=estfinfp&menuN2=NOID&orden=20&periodo={{}}&ext=.php"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64)"
NS = ""  # se quita el namespace al leer: los XML antiguos usan safp.cl y los nuevos spensiones.cl

SCHEMA = pa.schema([
    ("periodo", pa.string()),            # 'AAAA-MM'
    ("fecha_publicacion", pa.string()),
    ("cuadro", pa.int16()),
    ("titulo", pa.string()),
    ("subtitulo", pa.string()),
    ("seccion", pa.string()),            # p. ej. 'tipofondo=A'; vacío si el cuadro no se divide
    ("fila", pa.int32()),
    ("glosa", pa.string()),
    ("detalle", pa.string()),            # datos de la fila que no son columnas: nemotecnico=…; unidad_indexada=…
    ("col_tipo", pa.string()),           # tipofondo · afp · instrumento · zona_geografica · total · …
    ("columna", pa.string()),            # A..E, nombre de la AFP, código de instrumento, zona, TOTAL…
    ("medida", pa.string()),             # monto_dolares · monto_pesos · porcentaje · tasa_interes · …
    ("valor", pa.float64()),
    ("texto", pa.string()),              # si la medida no es numérica
])


class DownloadError(Exception):
    pass


def paths() -> tuple[Path, Path]:
    """(carpeta de zips, parquet consolidado)."""
    root = get_settings().afp_root
    return root / "cartera_agregada", root / "output" / "cartera_agregada.parquet"


def zip_name(periodo: str) -> str:
    return f"cartera_agregada{periodo}.zip"


def local_periods(zdir: Path) -> list[str]:
    return sorted(m.group(1) for p in zdir.glob("cartera_agregada*.zip")
                  if (m := re.fullmatch(r"cartera_agregada(\d{6})\.zip", p.name)))


# -------------------------------------------------------------------- descarga
def new_session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    return s


def site_periods(session: requests.Session) -> list[str]:
    """Meses del listbox aaaamm1 (AAAAMM), del más antiguo al más reciente."""
    r = session.get(MENU_URL, timeout=60)
    r.raise_for_status()
    html = r.content.decode("latin-1")
    i = html.find('name="aaaamm1"')
    if i < 0:
        raise DownloadError("la página ya no tiene el listbox aaaamm1 (¿cambió el sitio?)")
    seg = html[i:html.find("</select>", i)]
    return sorted(set(re.findall(r'value="(\d{6})#', seg)))


def download_period(session: requests.Session, periodo: str, dest_dir: Path, delay: float = 3.0) -> Path:
    """Baja el zip de un mes a dest_dir (escritura a temporal + reemplazo). Espera `delay` entre los dos pedidos."""
    page_url = PAGE_URL.format(periodo)
    r = session.get(page_url, headers={"Referer": MENU_URL}, timeout=60)
    r.raise_for_status()
    m = re.search(r"GetFile_v2\.0\.php\?param=[A-Za-z0-9+/=]+", r.content.decode("latin-1"))
    if not m:
        raise DownloadError(f"{periodo}: la página del mes no trae el enlace al zip")
    time.sleep(delay)
    z = session.get(f"{BASE}/apps/{m.group(0)}", headers={"Referer": page_url}, timeout=180)
    z.raise_for_status()
    if not z.content.startswith(b"PK"):
        raise DownloadError(f"{periodo}: no llegó un zip ({z.headers.get('content-type')}, {len(z.content)} bytes)")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / zip_name(periodo)
    tmp = dest.with_suffix(".zip.tmp")
    tmp.write_bytes(z.content)
    with zipfile.ZipFile(tmp) as zf:  # valida antes de reemplazar
        if zf.testzip() is not None or not any(n.endswith(".xml") for n in zf.namelist()):
            tmp.unlink()
            raise DownloadError(f"{periodo}: zip dañado o sin XML")
    tmp.replace(dest)
    return dest


# --------------------------------------------------------------------- lectura
def _t(e: ET.Element | None) -> str | None:
    return e.text.strip() if e is not None and e.text and e.text.strip() else None


def _local(e: ET.Element) -> str:
    return e.tag.rsplit("}", 1)[-1]


def _is_nil(e: ET.Element) -> bool:
    return e.get("{http://www.w3.org/2001/XMLSchema-instance}nil") == "true"


def _num(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def _column_label(col: ET.Element) -> str:
    """A..E (codigo), nombre de la AFP, glosa (instrumento, zona…) o TOTAL."""
    return col.get("codigo") or _t(col.find(NS + "nombre")) or _t(col.find(NS + "glosa")) or _local(col).upper()


def parse_xml(data: bytes) -> list[dict]:
    root = ET.fromstring(data)
    for e in root.iter():  # sin namespace, para leer igual los XML de safp.cl (antiguos) y spensiones.cl
        e.tag = _local(e)
    enc = root.find(NS + "encabezado")
    periodo = _t(enc.find(NS + "periodo")) if enc is not None else None
    publicado = _t(enc.find(NS + "fecha_publicacion")) if enc is not None else None
    out: list[dict] = []

    def walk(elem: ET.Element, cuadro: int, titulo: str | None, subtitulo: str | None, seccion: list[str]) -> None:
        titulo = _t(elem.find(NS + "titulo")) or titulo
        subtitulo = _t(elem.find(NS + "subtitulo")) or subtitulo
        for child in elem:
            name = _local(child)
            if name == "fila":
                fila(child, cuadro, titulo, subtitulo, seccion)
            elif len(child):  # sub-sección: tipofondo codigo=A, fondos_por_moneda_objeto moneda_objeto=…
                attrs = [v for k, v in child.attrib.items() if not k.startswith("{")]
                label = ", ".join(attrs) or _t(child.find(NS + "glosa")) or _t(child.find(NS + "nombre"))
                # contenedores sin etiqueta (listado_por_fondo, fondos_por_instrumento…) no se anotan
                walk(child, cuadro, titulo, subtitulo, seccion + ([f"{name}={label}"] if label else []))

    def fila(f: ET.Element, cuadro: int, titulo, subtitulo, seccion: list[str]) -> None:
        glosa = _t(f.find(NS + "glosa"))
        detalle = []
        columnas = None
        for c in f:
            n = _local(c)
            if n == "columnas":
                columnas = c
            elif n != "glosa":
                if len(c):  # p. ej. <instrumento><glosa>ADR</glosa></instrumento>
                    g = _t(c.find(NS + "glosa")) or _t(c.find(NS + "nombre"))
                    if g and not glosa:
                        glosa = g
                    elif g:
                        detalle.append(f"{n}={g}")
                elif _t(c):
                    detalle.append(f"{n}={_t(c)}")
        base = {"periodo": periodo, "fecha_publicacion": publicado, "cuadro": cuadro, "titulo": titulo,
                "subtitulo": subtitulo, "seccion": "; ".join(seccion) or None, "fila": int(f.get("numero") or 0),
                "glosa": glosa, "detalle": "; ".join(detalle) or None}
        for col in (columnas if columnas is not None else []):
            col_tipo, label = _local(col), _column_label(col)
            for leaf in col.iter():
                if leaf is col or len(leaf) or _is_nil(leaf):
                    continue
                medida = _local(leaf)
                if medida in ("nombre", "glosa", "numero", "dv"):  # etiqueta de la columna o RUT de la AFP
                    continue
                text = _t(leaf)
                if text is None:
                    continue
                v = _num(text)
                out.append({**base, "col_tipo": col_tipo, "columna": label, "medida": medida,
                            "valor": v, "texto": None if v is not None else text})

    for listado in root.findall(NS + "listado"):
        walk(listado, int(listado.get("numero") or 0), None, None, [])
    return out


def read_zip(path: Path) -> list[dict]:
    with zipfile.ZipFile(path) as zf:
        name = next(n for n in zf.namelist() if n.endswith(".xml"))
        return parse_xml(zf.read(name))


# ---------------------------------------------------------------- consolidación
def parts_dir(output: Path) -> Path:
    return output.with_name(output.stem + "_parts")


def consolidate(zdir: Path, output: Path, log: Callable[[str], None] = print,
                progress: Callable[[int, int], None] | None = None, force: bool = False) -> dict:
    """Pasa cada zip a una parte parquet (solo los nuevos o cambiados) y rearma el parquet único."""
    pdir = parts_dir(output)
    pdir.mkdir(parents=True, exist_ok=True)
    periods = local_periods(zdir)
    todo = [p for p in periods if force or not (pdir / f"{p}.parquet").exists()
            or (pdir / f"{p}.parquet").stat().st_mtime_ns < (zdir / zip_name(p)).stat().st_mtime_ns]
    for n, p in enumerate(todo, 1):
        rows = read_zip(zdir / zip_name(p))
        tmp = pdir / f"{p}.parquet.tmp"
        pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), str(tmp), compression="snappy")
        tmp.replace(pdir / f"{p}.parquet")
        log(f"[{n}/{len(todo)}] {p}: {len(rows):,} valores")
        if progress:
            progress(n, len(todo))
    # partes huérfanas (sin zip) se mantienen: igual que CarterasAFP, nada se borra
    parts = sorted(pdir.glob("*.parquet"))
    rebuilt = bool(todo) or not output.exists()
    total = 0
    if rebuilt:
        tmp = output.with_suffix(".parquet.tmp")
        with pq.ParquetWriter(str(tmp), SCHEMA, compression="snappy") as w:
            for part in parts:
                t = pq.read_table(str(part)).cast(SCHEMA)
                w.write_table(t)
                total += t.num_rows
        tmp.replace(output)
    else:
        total = pq.read_metadata(str(output)).num_rows
    return {"periods": len(parts), "processed": todo, "rows": total, "rebuilt": rebuilt}


def status() -> dict:
    zdir, output = paths()
    local = local_periods(zdir) if zdir.exists() else []
    pq_info = None
    if output.exists():
        meta = pq.read_metadata(str(output))
        pq_info = {"rows": meta.num_rows, "size_mb": round(output.stat().st_size / 1e6, 1),
                   "modified": output.stat().st_mtime}
    pdir = parts_dir(output)
    pending = [p for p in local if not (pdir / f"{p}.parquet").exists()
               or (pdir / f"{p}.parquet").stat().st_mtime_ns < (zdir / zip_name(p)).stat().st_mtime_ns]
    return {"folder": str(zdir), "output": str(output), "local": local, "pending_consolidation": pending,
            "parquet": pq_info}
