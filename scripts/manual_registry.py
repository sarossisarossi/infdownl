"""Exporta o importa el registro de lo hecho a mano (tickers, filas, revisiones, overrides).

  python scripts/manual_registry.py export [ruta]          (por defecto manual_overrides/manual_registry.json)
  python scripts/manual_registry.py import ruta [--apply]  (sin --apply solo simula y no escribe)

Usa DATABASE_URL del entorno o de .env, así que sirve para una base distinta de la de desarrollo.
Ver app/store/manual_registry.py para el orden recomendado en un computador nuevo.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import SessionLocal  # noqa: E402
from app.store.manual_registry import export_registry, import_registry  # noqa: E402

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "manual_overrides" / "manual_registry.json"


def main(argv):
    if len(argv) < 2 or argv[1] not in ("export", "import"):
        print(__doc__)
        return 2
    with SessionLocal() as db:
        if argv[1] == "export":
            path = Path(argv[2]) if len(argv) > 2 else DEFAULT_PATH
            data = export_registry(db)
            path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            print(f"escrito {path}: " + ", ".join(
                f"{k}={len(data[k])}" for k in ("stocks", "dividend_overrides", "corporate_action_overrides",
                                                  "row_exclusions", "rights_terms", "dividends", "corporate_actions")))
            return 0
        if len(argv) < 3:
            print(__doc__)
            return 2
        data = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
        apply = "--apply" in argv
        report = import_registry(db, data, apply=apply)
        print("APLICADO" if apply else "SIMULACIÓN (no se escribió nada)")
        print(json.dumps(report["counts"], indent=1))
        for line in report["details"][:50]:
            print(" ", line)
        if len(report["details"]) > 50:
            print(f"  … y {len(report['details']) - 50} más")
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
