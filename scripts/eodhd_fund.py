"""Fundamentales EODHD: descarga (raw), carga a PostgreSQL, refrescos manuales, estado y verificación.

Plan: fundamental_plan.md. Uso desde la raíz del proyecto:

    PYTHONPATH=. .venv/bin/python scripts/eodhd_fund.py status
    PYTHONPATH=. .venv/bin/python scripts/eodhd_fund.py fetch --scope tickers --tickers AAPL.US,SQM-B.SN
    PYTHONPATH=. .venv/bin/python scripts/eodhd_fund.py fetch --scope all --yes          # carga histórica
    PYTHONPATH=. .venv/bin/python scripts/eodhd_fund.py load                              # raw -> tablas
    PYTHONPATH=. .venv/bin/python scripts/eodhd_fund.py refresh --tickers AAPL.US,MSFT.US
    PYTHONPATH=. .venv/bin/python scripts/eodhd_fund.py refresh --reported-between 2027-01-20 2027-01-31
    PYTHONPATH=. .venv/bin/python scripts/eodhd_fund.py verify

Ctrl+C (o SIGTERM / `docker compose stop`) termina lo que está en vuelo, guarda el estado y sale. Al relanzar
sigue con lo que falta. El token nunca se imprime.
"""
from __future__ import annotations

import argparse
import signal
import sys
import threading
import time
from datetime import date, datetime
from pathlib import Path

from app.db import SessionLocal
from app.ingest import eodhd_fund as F
from app.ingest.eodhd import EodhdError

LOG_FILE = F.ROOT / "data" / "logs" / "eodhd_fund.log"
STOP = threading.Event()


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def _on_signal(signum, _frame):
    if STOP.is_set():
        log("segunda señal: saliendo ya")
        sys.exit(130)
    log(f"señal {signal.Signals(signum).name}: termino lo que está en curso y me detengo (otra vez para salir ya)")
    STOP.set()


def _n(x) -> str:
    return f"{x:,}".replace(",", ".")


def _when(s: str | None) -> datetime | None:
    """Fecha u hora local (2026-12-04 o 2026-12-04T21:30) -> datetime con zona."""
    if not s:
        return None
    d = datetime.fromisoformat(s)
    return d.astimezone() if d.tzinfo is None else d


def _confirm(msg: str, yes: bool) -> bool:
    if yes:
        return True
    if not sys.stdin.isatty():
        log("sin terminal para confirmar: agregue --yes")
        return False
    return input(f"{msg} ¿Continuar? [s/N] ").strip().lower() in ("s", "si", "sí", "y", "yes")


def _tickers(args) -> list[tuple[str, str]]:
    items = F.parse_tickers(args.tickers)
    if args.tickers_file:
        items += F.parse_tickers(Path(args.tickers_file).read_text(encoding="utf-8"))
    return list(dict.fromkeys(items))


def _wait_from(start: datetime | None) -> bool:
    if not start:
        return True
    if datetime.now().astimezone() < start:
        log(f"esperando el inicio de la ventana: {start.isoformat(timespec='minutes')}")
    while not STOP.is_set() and datetime.now().astimezone() < start:
        time.sleep(5)
    return not STOP.is_set()


def _run(items, args, load=True) -> F.RunStats | None:
    if not items:
        log("nada por descargar")
        return None
    if not _wait_from(_when(getattr(args, "from_date", None))):
        return None
    return F.run_fetch(SessionLocal, items, log=log, stop=STOP, workers=args.workers, rpm=args.rpm,
                       reserve=args.reserve, max_calls=args.max_calls, until=_when(args.until_date), load=load)


def _idle_if_stay(args) -> None:
    """--stay (servicio Docker): al terminar no sale, para que `restart: unless-stopped` no lo relance en bucle."""
    if getattr(args, "stay", False) and not STOP.is_set():
        log("terminado; queda en espera sin hacer nada (detener con `docker compose stop eodhd-fund`)")
        while not STOP.is_set():
            time.sleep(30)


# ------------------------------------------------------------------------------------------- comandos

def cmd_status(args) -> int:
    db = SessionLocal()
    try:
        rows = F.status(db, args.include_preferred, args.reserve)
        types = db.execute(F.text(
            "SELECT exchange_code, type, coalesce(delisted, false), count(*) FROM eodhd.symbol "
            "WHERE exchange_code IN ('US', 'SN') AND removed_at IS NULL GROUP BY 1, 2, 3 ORDER BY 1, 4 DESC")).all()
    finally:
        db.close()
    try:
        q = F.fetch_quota()
        log(f"cuota EODHD: {_n(q['used'])} usadas de {_n(q['daily_limit'])}, quedan {_n(q['remaining'])}; "
            f"próxima renovación {datetime.fromisoformat(q['next_reset']).astimezone():%Y-%m-%d %H:%M}"
            + (" (renovada; EODHD aún muestra el contador anterior)" if q.get("renewed") else ""))
    except Exception as e:
        log(f"cuota EODHD: no se pudo consultar ({type(e).__name__})")
    print(f"\n{'alcance':10} {'total':>8} {'hechas':>8} {'c/datos':>8} {'sin dat':>8} {'error':>6} "
          f"{'pendien':>8} {'sin carg':>8} {'llamadas':>10} {'días':>5}  última descarga")
    for r in rows:
        last = r["last_fetch"].astimezone().strftime("%Y-%m-%d %H:%M") if r["last_fetch"] else "—"
        print(f"{r['scope']:10} {_n(r['total']):>8} {_n(r['done']):>8} {_n(r['with_data']):>8} "
              f"{_n(r['no_data']):>8} {_n(r['error']):>6} {_n(r['pending']):>8} {_n(r['unloaded']):>8} "
              f"{_n(r['calls']):>10} {r['days']:>5.1f}  {last}")
    if args.types:
        print("\ntipos en eodhd.symbol (bolsa, tipo, deslistada, cantidad):")
        for t in types:
            print(f"  {t[0]:3} {str(t[1]):18} {'deslistada' if t[2] else 'vigente':10} {_n(t[3]):>8}")
    print("\n'c/datos' = trae al menos un estado financiero; 'sin carg' = descargadas aún no cargadas a las tablas")
    return 0


def cmd_fetch(args) -> int:
    db = SessionLocal()
    try:
        if args.scope == "tickers":
            items = _tickers(args)
            if not items:
                log("--scope tickers necesita --tickers o --tickers-file")
                return 2
            sc = F.scope_of(db, items)
            missing = [f"{c}.{e}" for (e, c), d in sc.items() if d is None]
            if missing:
                log(f"no están en eodhd.symbol (se piden igual): {', '.join(missing[:20])}")
        else:
            if args.force:
                log("--force solo se permite con --scope tickers (para no repetir miles de descargas)")
                return 2
            items = F.universe(db, args.scope, args.include_preferred)
        todo = F.pending(db, items, force=args.force)
    finally:
        db.close()
    log(f"alcance {args.scope}: {_n(len(items))} empresas, {_n(len(items) - len(todo))} ya hechas o cerradas, "
        f"{_n(len(todo))} por descargar ≈ {_n(len(todo) * F.COST)} llamadas "
        f"≈ {len(todo) * F.COST / max(100_000 - args.reserve, 1):.1f} días de cuota")
    if not todo:
        _idle_if_stay(args)
        return 0
    if not _confirm(f"Se van a gastar hasta {_n(len(todo) * F.COST)} llamadas EODHD.", args.yes or args.stay):
        return 1
    st = _run(todo, args, load=not args.no_load)
    if st:
        log(f"fin: {st.line(None, args.reserve)}")
    _idle_if_stay(args)
    return 0


def cmd_load(args) -> int:
    items = _tickers(args) if (args.tickers or args.tickers_file) else None
    out = F.run_load(SessionLocal, log=log, stop=STOP, items=items, reload_all=args.all)
    log(f"carga: {_n(out['loaded'])} de {_n(out['total'])} empresas, {out['errors']} errores, "
        f"{out['missing_raw']} sin archivo raw")
    return 0 if not out["errors"] else 1


def cmd_refresh(args) -> int:
    if args.reported_between:
        a, b = (date.fromisoformat(x) for x in args.reported_between)
        if b < a:
            log("--reported-between: la fecha final es anterior a la inicial")
            return 2
        n_cal = F.calendar_calls(a, b)
        log(f"consultando el calendario de earnings {a} a {b} ({n_cal} llamada{'s' if n_cal > 1 else ''})")
        reported = F.earnings_reported(a, b)
        reported = [x for x in reported if x[0] in ("US", "SN")]
        db = SessionLocal()
        try:
            sc = F.scope_of(db, reported)
            listed = set(F.universe(db, "listed", args.include_preferred)) | set(F.universe(db, "chile", args.include_preferred))
        finally:
            db.close()
        items = [x for x in reported if sc.get(x) is False and x in listed]
        log(f"{_n(len(reported))} reportes US/SN en el rango; {_n(len(items))} son empresas vigentes del universo")
    else:
        items = _tickers(args)
        if not items:
            log("refresh necesita --tickers, --tickers-file o --reported-between")
            return 2
        db = SessionLocal()
        try:
            sc = F.scope_of(db, items)
        finally:
            db.close()
        delisted = [x for x in items if sc.get(x)]
        if delisted and not args.force:
            log(f"se omiten {len(delisted)} deslistadas (se descargan una sola vez; use --force para repetirlas): "
                + ", ".join(f"{c}.{e}" for e, c in delisted[:20]))
            items = [x for x in items if not sc.get(x)]
    if not items:
        log("nada por refrescar")
        return 0
    print("\n".join(f"  {c}.{e}" for e, c in items[:200]) + (f"\n  … y {len(items) - 200} más" if len(items) > 200 else ""))
    if not _confirm(f"Refrescar {_n(len(items))} empresas ≈ {_n(len(items) * F.COST)} llamadas.", args.yes):
        return 1
    st = _run(items, args, load=True)
    if st:
        log(f"fin: {st.line(None, args.reserve)}")
    return 0


def cmd_verify(args) -> int:
    db = SessionLocal()
    try:
        r = F.verify(db, sample=args.sample)
    finally:
        db.close()
    print("filas por tabla:", {k: _n(v) for k, v in r["counts"].items()})
    print(f"descargadas sin cargar: {_n(r['unloaded'])}")
    s = r["sample"]
    print(f"muestra contra raw: {s['checked']} revisadas, {len(s['mismatches'])} distintas")
    for m in s["mismatches"]:
        print(f"  {m[0]}: raw {m[1]} períodos, base {m[2]}")
    print(f"balances descuadrados (>5%): {_n(r['unbalanced'])}")
    print(f"grandes (>1.000 millones) con menos de 3 años de resultados: {len(r['short_history'])}")
    for t, cap, n in r["short_history"][:30]:
        print(f"  {t}: capitalización {cap:,.0f}, {n} años".replace(",", "."))
    print(f"posible símbolo reutilizado (deslistada antes de su primer período): {len(r['reused_symbol'])}")
    for t, dd, fp, lp in r["reused_symbol"][:30]:
        print(f"  {t}: deslistada {dd}, períodos {fp}..{lp}")
    return 0


def cmd_probe(args) -> int:
    """Mide costo y contenido de unas pocas fichas (sin registrar en fund_download)."""
    import json
    import requests
    items = _tickers(args)
    if not items:
        log("probe necesita --tickers")
        return 2
    if not _confirm(f"El probe gasta ~{len(items) * F.COST} llamadas.", args.yes):
        return 1
    token, lim, s = F._token(), F.RateLimiter(30, 60.0), requests.Session()
    base = F.RAW_DIR / "probe"
    for ex, code in items:
        u0 = F.fetch_quota()["used"]
        res = F.fetch_one(s, token, ex, code, lim)
        time.sleep(1.5)
        cost = F.fetch_quota()["used"] - u0
        line = f"{code}.{ex}: {res.status} HTTP {res.http}, costo medido {cost}"
        if res.content:
            gz = F.write_raw(ex, code, res.content, base)
            p = F.parse(json.loads(res.content))
            a, b = p.period_range
            g = p.general or {}
            line += (f", {len(res.content) // 1024} KB ({gz // 1024} KB gzip), {p.n_periods} filas de estados "
                     f"{a}..{b}, {len(p.shares)} de acciones, {len(p.earnings)} de earnings, "
                     f"sector {g.get('sector')}, deslistada {g.get('is_delisted')}")
        elif res.error:
            line += f", {res.error}"
        log(line)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Fundamentales EODHD (ver fundamental_plan.md)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common_run(p):
        p.add_argument("--workers", type=int, default=2)
        p.add_argument("--rpm", type=int, default=60, help="consultas por minuto (por defecto 60)")
        p.add_argument("--reserve", type=int, default=10_000,
                       help="llamadas que se dejan libres cada día para el resto de mdhub (por defecto 10.000)")
        p.add_argument("--max-calls", type=int, default=None, help="tope total de llamadas de esta corrida")
        p.add_argument("--from-date", help="no empieza antes de esta fecha/hora local (2026-12-04T21:00)")
        p.add_argument("--until-date", help="se detiene al llegar a esta fecha/hora local")
        p.add_argument("--yes", action="store_true", help="no pedir confirmación")

    def tick(p):
        p.add_argument("--tickers", help="lista separada por comas: AAPL.US,SQM-B.SN")
        p.add_argument("--tickers-file", help="archivo con un ticker por línea (o separados por comas)")
        p.add_argument("--include-preferred", action="store_true", help="incluir Preferred Stock")

    p = sub.add_parser("status", help="avance por alcance, cuota y ETA")
    p.add_argument("--include-preferred", action="store_true")
    p.add_argument("--reserve", type=int, default=10_000)
    p.add_argument("--types", action="store_true", help="mostrar también los tipos de eodhd.symbol")
    p.set_defaults(fn=cmd_status)

    p = sub.add_parser("fetch", help="descarga histórica a archivos raw (y carga a las tablas)")
    p.add_argument("--scope", required=True, choices=F.SCOPES)
    tick(p)
    common_run(p)
    p.add_argument("--force", action="store_true", help="repetir aunque ya estén hechas (solo con --scope tickers)")
    p.add_argument("--no-load", action="store_true", help="solo descargar; cargar después con `load`")
    p.add_argument("--stay", action="store_true", help="al terminar queda en espera (servicio Docker)")
    p.set_defaults(fn=cmd_fetch)

    p = sub.add_parser("load", help="carga los raw a las tablas (no llama a EODHD)")
    p.add_argument("--tickers")
    p.add_argument("--tickers-file")
    p.add_argument("--all", action="store_true", help="recargar todo, aunque ya esté cargado")
    p.set_defaults(fn=cmd_load)

    p = sub.add_parser("refresh", help="vuelve a bajar empresas vigentes puntuales")
    tick(p)
    common_run(p)
    p.add_argument("--reported-between", nargs=2, metavar=("DESDE", "HASTA"))
    p.add_argument("--force", action="store_true", help="incluir deslistadas")
    p.set_defaults(fn=cmd_refresh)

    p = sub.add_parser("verify", help="conteos, muestra contra raw y empresas sospechosas")
    p.add_argument("--sample", type=int, default=20)
    p.set_defaults(fn=cmd_verify)

    p = sub.add_parser("probe", help="mide costo y contenido de unas pocas fichas")
    p.add_argument("--tickers", required=True)
    p.add_argument("--tickers-file")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(fn=cmd_probe)

    args = ap.parse_args(argv)
    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)
    try:
        return args.fn(args)
    except EodhdError as e:
        log(f"error: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
