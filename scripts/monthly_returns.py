"""Recalcula la tabla safp_monthly_return (retorno total mensual de todas las acciones SAFP).

Uso: python scripts/monthly_returns.py
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import SessionLocal  # noqa: E402
from app.store.monthly_returns import rebuild  # noqa: E402


def main() -> int:
    t = time.time()
    with SessionLocal() as db:
        res = rebuild(db)
    print(f"{res['nemos']} nemos, {res['filas']} meses guardados en {time.time() - t:.1f}s "
          f"({res['con_termino']} con fecha de término)")
    if res["reemplazados"]:
        print(f"omitidos por seguir en un sucesor ({len(res['reemplazados'])}): "
              + ", ".join(f"{a}→{b}" for a, b in sorted(res["reemplazados"].items())))
    if res["sin_movimiento"]:
        print(f"excluidos por no cambiar nunca de precio ({len(res['sin_movimiento'])}): "
              + ", ".join(res["sin_movimiento"]))
    if res["solo_propio"]:
        print(f"fusionados, guardados solo hasta el canje ({len(res['solo_propio'])}): "
              + ", ".join(f"{a}→{b}" for a, b in sorted(res["solo_propio"].items())))
    for nemo, err in res["errores"].items():
        print(f"  error {nemo}: {err}")
    return 1 if res["errores"] else 0


if __name__ == "__main__":
    sys.exit(main())
