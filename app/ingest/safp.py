"""Descarga de precios diarios de la Superintendencia de Pensiones (SAFP).

Lógica compartida por `scripts/descarga_safp_precios.py` (línea de comandos) y por el job
`safp_download` (proceso diario a las 06:00). Fuente:
https://www.spensiones.cl/apps/GetFile.php?id=006&namefile=2026/nov/p20261119.zip
(mes en español abreviado; solo existen los días hábiles de Chile; desde 2001-01-03).

Por cada día se hace primero un HEAD: día con datos → 200 + application/zip + content-length;
día sin datos → 302 hacia /405 (no se baja nada). Del zip se guarda SOLO el .txt.
"""
from __future__ import annotations

import io
import logging
import time
import zipfile
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

BASE_URL = "https://www.spensiones.cl/apps/GetFile.php"
FIRST_DAY = date(2001, 1, 3)
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
DEFAULT_DIR = Path(__file__).resolve().parent.parent.parent / "preciosSafp"
MIN_ZIP_BYTES = 200          # un zip real con un txt pesa kilobytes; menos que esto no es un dato
RECENT_DAYS = 10             # los "sin dato" más recientes que esto se vuelven a consultar
MISSING_FILE = "_sin_dato.txt"
USER_AGENT = "Mozilla/5.0 (compatible; mdhub-safp/1.0)"

log = logging.getLogger("safp")


def url_for(d: date) -> str:
    return f"{BASE_URL}?id=006&namefile={d.year}/{MESES[d.month - 1]}/p{d:%Y%m%d}.zip"


def txt_path(out_dir: Path, d: date) -> Path:
    return out_dir / f"p{d:%Y%m%d}.txt"


def weekdays(start: date, end: date):
    d = start
    while d <= end:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


def load_missing(out_dir: Path) -> set[date]:
    f = out_dir / MISSING_FILE
    if not f.exists():
        return set()
    return {date.fromisoformat(x) for x in f.read_text().split() if x}


def save_missing(out_dir: Path, missing: set[date]) -> None:
    (out_dir / MISSING_FILE).write_text("\n".join(sorted(d.isoformat() for d in missing)) + "\n")


def extract_txt(content: bytes, d: date) -> bytes:
    """Devuelve el contenido del único .txt del zip (nunca extrae rutas del zip)."""
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".txt") and not n.endswith("/")]
        if not names:
            raise ValueError("el zip no contiene un .txt")
        want = f"p{d:%Y%m%d}.txt"
        name = next((n for n in names if Path(n).name.lower() == want), names[0])
        return zf.read(name)


def fetch_day(session: requests.Session, d: date, retries: int = 3, timeout: int = 60) -> bytes | None:
    """None si el día no existe. Lanza RuntimeError si hay un error de red/servidor persistente."""
    url = url_for(d)
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            head = session.head(url, allow_redirects=False, timeout=timeout)
            if head.status_code in (301, 302, 303, 307, 308, 404):
                return None  # redirige a /405: no existe
            if head.status_code != 200:
                raise RuntimeError(f"HEAD respondió {head.status_code}")
            ctype = head.headers.get("content-type", "")
            size = int(head.headers.get("content-length", "-1"))
            if "zip" not in ctype.lower() or (0 <= size < MIN_ZIP_BYTES):
                return None  # no es un zip real o es demasiado pequeño
            resp = session.get(url, allow_redirects=False, timeout=timeout)
            if resp.status_code != 200:
                raise RuntimeError(f"GET respondió {resp.status_code}")
            if size > 0 and len(resp.content) != size:
                raise RuntimeError(f"tamaño recibido {len(resp.content)} ≠ declarado {size}")
            return extract_txt(resp.content, d)
        except (requests.RequestException, RuntimeError, zipfile.BadZipFile, ValueError) as exc:
            last = exc
            log.warning("%s intento %d/%d: %s", d, attempt, retries, exc)
            time.sleep(2 * attempt)
    raise RuntimeError(f"{d}: falló tras {retries} intentos ({last})")


def run(start: date, end: date, out_dir: Path, sleep: float, today: date,
        say: Callable[[str], None] = log.info,
        fetch: Callable[[requests.Session, date], bytes | None] = fetch_day) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    missing = load_missing(out_dir)
    stats: dict = {"descargados": 0, "existentes": 0, "sin_dato": 0, "saltados": 0, "errores": 0}
    errors: list[date] = []
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    days = list(weekdays(start, end))
    for i, d in enumerate(days, start=1):
        target = txt_path(out_dir, d)
        if target.exists():
            stats["existentes"] += 1
            continue
        if d in missing and (today - d).days > RECENT_DAYS:
            stats["saltados"] += 1
            continue
        try:
            data = fetch(session, d)
        except RuntimeError as exc:
            say(f"ERROR {exc}")
            stats["errores"] += 1
            errors.append(d)
            continue
        if data is None:
            missing.add(d)
            stats["sin_dato"] += 1
            say(f"{d}: sin dato (feriado o aún no publicado)")
        else:
            tmp = target.with_suffix(".txt.part")
            tmp.write_bytes(data)
            tmp.replace(target)
            missing.discard(d)
            stats["descargados"] += 1
            say(f"{d}: guardado ({len(data)} bytes)")
        if i % 200 == 0:
            save_missing(out_dir, missing)
            say(f"avance {i}/{len(days)} días revisados")
        time.sleep(sleep)
    save_missing(out_dir, missing)
    stats["fallidos"] = [x.isoformat() for x in errors]
    return stats


def recent_days_state(out_dir: Path, today: date, days: int = RECENT_DAYS) -> list[dict]:
    """Estado local (sin red) de cada día hábil reciente hasta ayer:
    ok = archivo guardado · sin_dato = consultado y no publicado (feriado) · pendiente = aún no intentado."""
    missing = load_missing(out_dir)
    out = []
    for d in weekdays(today - timedelta(days=days), today - timedelta(days=1)):
        state = "ok" if txt_path(out_dir, d).exists() else "sin_dato" if d in missing else "pendiente"
        out.append({"date": d.isoformat(), "state": state})
    return out


def folder_summary(out_dir: Path) -> dict:
    files = sorted(out_dir.glob("p????????.txt")) if out_dir.exists() else []
    if not files:
        return {"files": 0, "first": None, "last": None}
    parse = lambda f: datetime.strptime(f.stem[1:], "%Y%m%d").date().isoformat()  # noqa: E731
    return {"files": len(files), "first": parse(files[0]), "last": parse(files[-1])}
