#!/usr/bin/env python
"""Descarga los precios diarios de la Superintendencia de Pensiones (SAFP).

Fuente: https://www.spensiones.cl/apps/preciosIF.php
Archivo diario: https://www.spensiones.cl/apps/GetFile.php?id=006&namefile=2026/nov/p20261119.zip
(el mes va en español abreviado; solo existen los días hábiles de Chile; desde 2001-01-03).

Para cada día hace primero un HEAD: si el día existe responde 200 (application/zip, con
content-length); si no existe (feriado, fin de semana, aún no publicado) responde 302 hacia
/405 y no se descarga nada. Del zip se guarda SOLO el .txt, en `preciosSafp/pAAAAMMDD.txt`.

Uso:
  python scripts/descarga_safp_precios.py historico            # 2001-01-03 → hoy (reanudable)
  python scripts/descarga_safp_precios.py historico --desde 2024-01-01 --hasta 2024-03-31
  python scripts/descarga_safp_precios.py diario               # ayer + días pendientes recientes
  python scripts/descarga_safp_precios.py estado               # resumen de lo descargado

Se puede repetir sin problema: nunca vuelve a bajar un archivo que ya existe.
Programación diaria (cron, 06:00): ver `diario --ayuda-cron`.
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.ingest.safp import (  # noqa: E402
    DEFAULT_DIR, FIRST_DAY, MISSING_FILE, RECENT_DAYS, load_missing, run,
)


def cmd_estado(out_dir: Path) -> None:
    files = sorted(out_dir.glob("p????????.txt"))
    if not files:
        print(f"{out_dir}: sin archivos")
        return
    dates = [datetime.strptime(f.stem[1:], "%Y%m%d").date() for f in files]
    print(f"{out_dir}: {len(files)} archivos, de {dates[0]} a {dates[-1]}")
    by_year: dict[int, int] = {}
    for d in dates:
        by_year[d.year] = by_year.get(d.year, 0) + 1
    print("por año:", ", ".join(f"{y}:{n}" for y, n in sorted(by_year.items())))
    print(f"días registrados sin dato (feriados): {len(load_missing(out_dir))}")


CRON_HELP = """# Todos los días a las 06:00 (hora del servidor). `diario` también recupera días pendientes.
0 6 * * * cd /mnt/data/projects/mdhub && .venv/bin/python scripts/descarga_safp_precios.py diario >> logs_safp.txt 2>&1
"""


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dir", type=Path, default=DEFAULT_DIR, help="carpeta de salida (por defecto preciosSafp/)")
    p.add_argument("--sleep", type=float, default=0.3, help="pausa entre días, en segundos")
    sub = p.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("historico", help="descarga un rango (por defecto 2001-01-03 → hoy)")
    h.add_argument("--desde", type=date.fromisoformat, default=FIRST_DAY)
    h.add_argument("--hasta", type=date.fromisoformat, default=None)
    d = sub.add_parser("diario", help="ayer y cualquier día hábil pendiente de los últimos días")
    d.add_argument("--dias", type=int, default=RECENT_DAYS, help="cuántos días atrás revisar pendientes")
    d.add_argument("--ayuda-cron", action="store_true", help="muestra la línea de cron y termina")
    sub.add_parser("estado", help="resumen de lo descargado")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    today = date.today()
    if args.cmd == "estado":
        cmd_estado(args.dir)
        return 0
    if args.cmd == "diario":
        if args.ayuda_cron:
            print(CRON_HELP)
            return 0
        start, end = today - timedelta(days=args.dias), today - timedelta(days=1)
    else:
        start, end = args.desde, args.hasta or today
    start = max(start, FIRST_DAY)
    stats = run(start, end, args.dir, args.sleep, today)
    print(stats)
    return 1 if stats["errores"] else 0


if __name__ == "__main__":
    sys.exit(main())
