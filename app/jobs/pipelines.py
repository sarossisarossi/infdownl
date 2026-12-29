"""Job-runner target functions: download, extract+load, and the daily
combination of both. Each opens its own DB session and reports through the
JobContext passed by app.jobs.runner.

process_document is also called directly (synchronously, no job) by the
POST /api/documents/{id}/reprocess endpoint -- a single-PDF extract+load
takes well under a second, so it doesn't need the async job machinery.
"""

import threading
from collections.abc import Callable
from datetime import date, datetime

from app.config import get_settings
from app.db import SessionLocal
from app.extract.bulletin import BulletinFormatError, extract_bulletin_table
from app.extract.dividendos import extract_dividendos, normalize_nemo, read_capture_files
from app.ingest.bolsa import backfill_existing_bulletins, download_bulletin_range
from app.jobs.registry import register
from app.jobs.runner import JobContext
from app.models import Document, DocumentStatus, JobType
from app.store.bulletin_loader import load_bulletin_dataframe
from app.store.dividendos_loader import (
    load_corporate_actions_dataframe,
    load_dividends_dataframe,
    load_row_exclusions,
    record_empty_sources,
)


@register(JobType.backfill_filesbb)
def backfill_filesbb(ctx: JobContext) -> None:
    db = SessionLocal()
    try:
        docs = backfill_existing_bulletins(db)
        ctx.log(f"registered {len(docs)} document(s) from the existing filesbb archive")
    finally:
        db.close()


@register(JobType.download_range)
def download_range(ctx: JobContext, start_date: str, end_date: str) -> None:
    start = datetime.strptime(start_date, "%Y-%m-%d").date()
    end = datetime.strptime(end_date, "%Y-%m-%d").date()

    db = SessionLocal()
    try:
        docs = download_bulletin_range(db, start, end)
        ctx.log(f"downloaded/registered {len(docs)} document(s) for {start}..{end}")
    finally:
        db.close()


def process_document(db, doc: Document, log: Callable[[str], None] = lambda msg: None) -> None:
    try:
        df = extract_bulletin_table(doc.file_path, business_date=doc.business_date)
        doc.status = DocumentStatus.extracted
        db.commit()
    except BulletinFormatError as e:
        doc.status = DocumentStatus.error
        doc.error_detail = str(e)
        db.commit()
        log(f"extract failed for {doc.file_path}: {e}")
        return
    except Exception as e:
        # Anything else is an extraction bug we didn't anticipate -- still
        # flag the document rather than let it crash a whole batch job or
        # backfill run partway through and lose progress on everything after it.
        db.rollback()
        doc.status = DocumentStatus.error
        doc.error_detail = f"unexpected extract error: {e}"
        db.commit()
        log(f"unexpected extract error for {doc.file_path}: {e}")
        return

    try:
        result = load_bulletin_dataframe(db, df)
        doc.status = DocumentStatus.loaded
        doc.error_detail = None
        db.commit()
        log(f"loaded {doc.file_path}: {result['rows_upserted']} rows, {result['stocks_created']} new stocks")
    except Exception as e:
        db.rollback()
        doc.status = DocumentStatus.error
        doc.error_detail = f"load failed: {e}"
        db.commit()
        log(f"load failed for {doc.file_path}: {e}")


def _process_pending_documents(db, ctx: JobContext) -> None:
    pending = db.query(Document).filter(Document.status == DocumentStatus.downloaded).all()
    ctx.set_progress(0, len(pending))
    for i, doc in enumerate(pending, start=1):
        process_document(db, doc, log=ctx.log)
        ctx.set_progress(i, len(pending))


@register(JobType.process_pending)
def process_pending(ctx: JobContext) -> None:
    db = SessionLocal()
    try:
        _process_pending_documents(db, ctx)
    finally:
        db.close()


@register(JobType.daily_pipeline)
def daily_pipeline(ctx: JobContext) -> None:
    today = date.today()
    db = SessionLocal()
    try:
        docs = download_bulletin_range(db, today, today)
        ctx.log(f"daily download for {today}: {len(docs)} document(s)")
        _process_pending_documents(db, ctx)
        # cierres nuevos del boletín: días nuevos de la rentabilidad diaria con precios de cierre
        try:
            _rentabilidad_diaria(ctx, db, fuentes=("cierre",))
        except Exception as e:  # el boletín quedó cargado; la diaria se rearma al abrir la pestaña
            ctx.log(f"ERROR rearmando la rentabilidad diaria: {e}")
    finally:
        db.close()


@register(JobType.load_dividendos)
def load_dividendos(ctx: JobContext) -> None:
    db = SessionLocal()
    try:
        data_dir = get_settings().data_dir / "dividendosbolsa"
        exclusions = load_row_exclusions(db)
        dividends_df, corp_actions_df = extract_dividendos(data_dir, exclusions)
        _, empty_sources, malformed_rows = read_capture_files(data_dir)
        empty_files = {e["source_file"] for e in empty_sources}
        nemos_with_data = {normalize_nemo(p.stem) for p in data_dir.glob("*.json") if p.name not in empty_files}
        empty_result = record_empty_sources(db, empty_sources, nemos_with_data)
        for bad in malformed_rows:
            ctx.log(f"skipped malformed row in {bad['source_file']}: missing {bad['missing']}")
        div_result = load_dividends_dataframe(db, dividends_df)
        corp_result = load_corporate_actions_dataframe(db, corp_actions_df)
        ctx.log(
            f"dividends: {div_result['rows_upserted']} rows ({div_result['manual_review']} manual), "
            f"corporate actions: {corp_result['rows_upserted']} rows "
            f"({corp_result['manual_review']} manual_review), "
            f"{div_result['stocks_created'] + corp_result['stocks_created']} new stock(s) auto-created, "
            f"{len(empty_sources)} empty capture(s) skipped ({empty_result['recorded']} recorded, "
            f"{empty_result['cleared']} cleared)"
        )
    finally:
        db.close()


_safp_lock = threading.Lock()


def _rentabilidad_diaria(ctx: JobContext, db, fuentes: tuple[str, ...] = ("safp", "cierre")) -> None:
    """Rearma la rentabilidad diaria (de cada fuente de precios) si cambió algo: carteras, eventos, precios SAFP,
    boletines o EODHD. Es completa: con una cartera nueva, los días estimados con la cartera anterior se reemplazan
    por los calculados con la nueva."""
    from app.afp import rentabilidad as R
    from app.afp import rentabilidad_diaria as D
    from app.afp import service

    output = service.paths()[1]
    if not output.exists():
        return
    for f in fuentes:
        with D._lock:
            if D.up_to_date(db, output, f):
                continue
            n = D.build(db, f)
        ctx.log(f"rentabilidad diaria ({R.FUENTE_LABEL[f]}): {n:,} filas (AFP × día, con días estimados hasta el "
                f"último precio) → {D.path(output, f).name}")


@register(JobType.safp_download)
def safp_download(ctx: JobContext, dias: int = 10) -> None:
    """Descarga diaria de precios SAFP: ayer y cualquier día hábil pendiente de los últimos `dias`.
    Falla (job `failed`) si algún día no se pudo descargar tras los reintentos."""
    from datetime import timedelta

    from app.ingest import safp

    if not _safp_lock.acquire(blocking=False):
        ctx.log("ya hay una descarga SAFP en curso; esta ejecución no hace nada")
        return
    try:
        today = date.today()
        stats = safp.run(today - timedelta(days=dias), today - timedelta(days=1),
                         get_settings().safp_dir, sleep=0.5, today=today, say=ctx.log)
        ctx.log(f"resumen: {stats}")
        try:
            from app.ingest import safp_consolidar

            safp_consolidar.consolidate(incremental=True, say=ctx.log)
        except Exception as e:  # no tapar la descarga; se avisa y se reintenta mañana
            ctx.log(f"ERROR consolidando parquet SAFP: {e}")
            raise
        # días nuevos de la rentabilidad diaria (estimados con la última cartera)
        db = SessionLocal()
        try:
            _rentabilidad_diaria(ctx, db)
        except Exception as e:  # la descarga quedó bien; la diaria se rearma al abrir la pestaña
            ctx.log(f"ERROR rearmando la rentabilidad diaria: {e}")
        finally:
            db.close()
        if stats["errores"]:
            raise RuntimeError(f"no se pudieron descargar: {', '.join(stats['fallidos'])}")
    finally:
        _safp_lock.release()


@register(JobType.monthly_returns)
def monthly_returns(ctx: JobContext) -> None:
    """Recalcula la tabla safp_monthly_return (meses cerrados). Completa: recoge también correcciones de
    acciones corporativas, alias o fechas de término."""
    from app.store.monthly_returns import rebuild

    db = SessionLocal()
    try:
        res = rebuild(db)
    finally:
        db.close()
    ctx.log(f"{res['nemos']} nemos, {res['filas']} meses; último mes {res['ultimo_mes']}; "
            f"{len(res['sin_movimiento'])} sin movimiento, {len(res['reemplazados'])} empalmados en su sucesor, "
            f"{res['con_termino']} con fecha de término")
    if res["errores"]:
        raise RuntimeError(f"errores en {len(res['errores'])} nemos: {res['errores']}")


_eodhd_locks = {"eod": threading.Lock(), "div": threading.Lock()}


def _eodhd_download(ctx: JobContext, kind: str, exchange_code: str, codes: list[str] | None, scope: str | None,
                    skip_downloaded: bool) -> None:
    from app.ingest.eodhd_eod import download_many, select_codes

    what = "precios" if kind == "eod" else "dividendos"
    if not _eodhd_locks[kind].acquire(blocking=False):
        ctx.log(f"ya hay una descarga EODHD de {what} en curso; esta ejecución no hace nada")
        return
    try:
        if not codes:
            db = SessionLocal()
            try:
                codes = select_codes(db, exchange_code, scope or "active", skip_downloaded, kind=kind)
            finally:
                db.close()
        ctx.log(f"{exchange_code}: {len(codes)} tickers por descargar ({what})"
                + (f" ({scope}{', sin los ya descargados' if skip_downloaded else ''})" if scope else ""))
        ctx.set_progress(0, len(codes))
        download_many(SessionLocal, exchange_code, codes, log=ctx.log, progress=ctx.set_progress,
                      cancelled=ctx.is_cancelled, job_id=str(ctx.job_id), kind=kind)
    finally:
        _eodhd_locks[kind].release()


@register(JobType.eodhd_eod)
def eodhd_eod(ctx: JobContext, exchange_code: str | None = None, codes: list[str] | None = None,
              scope: str | None = None, skip_downloaded: bool = False,
              items: list[list[str]] | None = None) -> None:
    """Precios diarios EODHD (historia completa) de `codes`, o de todos los tickers `scope`
    (active | delisted | all) de la bolsa. Con `items` ([[bolsa, código], …], pestaña Monedas e índices)
    baja tickers de varias bolsas, una bolsa tras otra. Uno a la vez: una segunda descarga no hace nada."""
    if items:
        by_ex: dict[str, list[str]] = {}
        for ex, code in items:
            by_ex.setdefault(ex, []).append(code)
        for ex, cs in by_ex.items():
            if ctx.is_cancelled():
                return
            _eodhd_download(ctx, "eod", ex, cs, None, False)
        return
    _eodhd_download(ctx, "eod", exchange_code, codes, scope, skip_downloaded)


@register(JobType.eodhd_div)
def eodhd_div(ctx: JobContext, exchange_code: str, codes: list[str] | None = None, scope: str | None = None,
              skip_downloaded: bool = False) -> None:
    """Dividendos EODHD (historia completa), mismos parámetros que eodhd_eod. Puede correr a la vez que una
    descarga de precios: ambas comparten el límite de llamadas por minuto."""
    _eodhd_download(ctx, "div", exchange_code, codes, scope, skip_downloaded)


_eodhd_fund_lock = threading.Lock()


@register(JobType.eodhd_fund)
def eodhd_fund(ctx: JobContext, exchange_code: str, codes: list[str] | None = None, scope: str | None = None,
               skip_downloaded: bool = True, include_preferred: bool = False, reserve: int = 10_000,
               items: list[list[str]] | None = None, limit: int | None = None, history: bool = False,
               targets: dict[str, str] | None = None) -> None:
    """Fundamentales EODHD (pestaña Descarga fundamentales): `codes` elegidos, todas las empresas `scope`
    (active | delisted | all) de la bolsa, o `items` [[bolsa, código], …] a refrescar aunque ya estén bajadas
    (las que reportaron entre fechas). `limit`: con `scope`, solo las N primeras pendientes; las vigentes van
    de más a menos transadas. Mismo código que scripts/eodhd_fund.py: respeta la cuota real
    (deja `reserve` libres y espera la renovación), no repite lo hecho y carga a las tablas. Uno a la vez.
    `history`: además guarda una copia con fecha de cada ficha. `targets` {"CODE.EX": "AAAA-MM-DD"}: trimestre que se
    esperaba de cada empresa; al terminar se anota el intento (pestaña Estados nuevos)."""
    import threading as _th
    from datetime import date as _date, datetime as _dt, timezone as _tz

    from app.ingest import eodhd_fund as F

    if not _eodhd_fund_lock.acquire(blocking=False):
        ctx.log("ya hay una descarga de fundamentales en curso; esta ejecución no hace nada")
        return
    stop = _th.Event()
    params_items = bool(items)
    started = _dt.now(_tz.utc)
    try:
        db = SessionLocal()
        try:
            if items:
                items = [(e, c) for e, c in items]
                todo = F.pending(db, items, force=True)
            elif codes:
                items = [(exchange_code, c) for c in codes]
                todo = F.pending(db, items, force=not skip_downloaded)
            else:
                items = F.universe_exchange(db, exchange_code, scope or "active", include_preferred, by_traded=True)
                todo = F.pending(db, items)
                if limit:
                    todo = todo[:limit]
        finally:
            db.close()
        what = "refresco de las que reportaron" if params_items else f"{len(codes)} elegidas" if codes else f"{scope or 'active'}"
        if limit and not codes and not params_items:
            what += f", tope {limit}, más transadas primero" if (scope or "active") != "delisted" else f", tope {limit}"
        ctx.log(f"{exchange_code} ({what}): {len(items)} empresas, {len(items) - len(todo)} ya hechas o fuera del tope, "
                f"{len(todo)} por descargar (~{len(todo) * F.COST} llamadas)")
        ctx.set_progress(0, len(todo))
        if not todo:
            return

        def watch():  # Detener en la pestaña → stop: termina lo que está en vuelo y sale
            while not stop.is_set():
                if ctx.is_cancelled():
                    ctx.log("detenido por el usuario: termino lo que está en curso")
                    stop.set()
                    return
                stop.wait(3)

        w = _th.Thread(target=watch, daemon=True)
        w.start()
        st = F.run_fetch(SessionLocal, todo, log=ctx.log, stop=stop, reserve=reserve, progress=ctx.set_progress,
                         progress_every=60, history=history)
        ctx.log(f"fin: {st.line(None, reserve)}")
        if targets:
            from app.store import fund_updates as U

            tg = {}
            for k, v in targets.items():
                code, ex = k.rsplit(".", 1)
                tg[(ex, code)] = _date.fromisoformat(v)
            db = SessionLocal()
            try:
                r = U.record_attempts(db, tg, started, str(ctx.job_id) if hasattr(ctx, "job_id") else None)
            finally:
                db.close()
            ctx.log(f"trimestre nuevo: {r['got']} de {r['tried']} fichas ya lo traen; el resto se reintenta en "
                    f"{U.RETRY_DAYS} días (hasta {U.MAX_ATTEMPTS} intentos)")
    finally:
        stop.set()
        _eodhd_fund_lock.release()


_eodhd_bulk_lock = threading.Lock()


@register(JobType.eodhd_bulk)
def eodhd_bulk(ctx: JobContext, exchange_code: str, start: str, end: str, kinds: list[str],
               skip_downloaded: bool = True, use_calendar: bool = True) -> None:
    """Bulk EODHD (`eod-bulk-last-day`) de `exchange_code` para cada día con sesión entre start y end, de los
    tipos `kinds` (eod, dividends, splits). Uno a la vez."""
    from datetime import date as _date

    from app.ingest.eodhd_bulk import BULK_COST, download_bulk, plan

    if not _eodhd_bulk_lock.acquire(blocking=False):
        ctx.log("ya hay una descarga bulk en curso; esta ejecución no hace nada")
        return
    try:
        db = SessionLocal()
        try:
            p = plan(db, exchange_code, _date.fromisoformat(start), _date.fromisoformat(end), kinds,
                     skip_downloaded, use_calendar)
        finally:
            db.close()
        ctx.log(f"{exchange_code} {start} a {end}: {p['n_days']} días ({p['calendar']}), tipos {', '.join(p['kinds'])}; "
                f"{p['n_requests']} consultas = {p['n_requests'] * BULK_COST} llamadas"
                + (f"; {p['n_skipped']} ya descargadas se saltan" if p["n_skipped"] else ""))
        ctx.set_progress(0, p["n_requests"])
        download_bulk(SessionLocal, exchange_code, p["todo"], log=ctx.log, progress=ctx.set_progress,
                      cancelled=ctx.is_cancelled, job_id=str(ctx.job_id))
    finally:
        _eodhd_bulk_lock.release()


_afp_lock = threading.Lock()


@register(JobType.afp_consolidate)
def afp_consolidate(ctx: JobContext, rebuild: bool = False, allow_overlap: bool = False) -> None:
    """Pestaña AFP → Consolidar: procesa los archivos nuevos o modificados de chistAFP* y rearma
    consolidado_afp.parquet (mismo código que `python -m app.afp.cli`). Uno a la vez."""
    from app.afp import ranking, rentabilidad, rentabilidad_diaria, service
    from app.afp.consolidate import SourceFileError
    from app.afp.update import UpdateError, update

    if not _afp_lock.acquire(blocking=False):
        ctx.log("ya hay una consolidación AFP en curso; esta ejecución no hace nada")
        return
    try:
        root, output = service.paths()
        if not root.is_dir():
            raise RuntimeError(f"no existe la carpeta de origen: {root}")
        ctx.log(f"origen: {root}\nsalida: {output}\nmodo: {'reconstrucción completa' if rebuild else 'incremental'}"
                f"{' (acepta fechas repetidas)' if allow_overlap else ''}")
        from app.afp.update import classify_files, load_manifest

        items = classify_files(root, load_manifest(output), force=rebuild)["items"]
        total = sum(1 for i in items if i["status"] != "unchanged")
        done = [0]

        def progress(msg: str) -> None:
            ctx.log(msg)
            if msg.startswith("["):
                done[0] += 1
                ctx.set_progress(done[0], max(total, done[0]))

        try:
            report, total_rows = update(root, output, report_path=service.report_path(output), force=rebuild,
                                        allow_overlap=allow_overlap, progress=progress)
        except UpdateError as exc:
            raise RuntimeError(f"actualización rechazada, no se cambió nada: {exc}") from exc
        except SourceFileError as exc:
            raise RuntimeError(str(exc)) from exc
        info = report["update"]
        ctx.log(f"\nnuevos: {len(info['new'])} | reemplazados: {len(info['replaced'])} | "
                f"sin cambios: {info['unchanged']} | filas agregadas: {info['rows_added']:,} | "
                f"parquet rearmado: {'sí' if info['output_rebuilt'] else 'no (ya estaba al día)'}")
        for k in info["new"]:
            ctx.log(f"  + {k}")
        for k in info["replaced"]:
            ctx.log(f"  ~ {k}")
        dropped = report.get("dropped_rows_total") or 0
        if dropped:
            ctx.log(f"AVISO: {dropped} líneas que no son datos fueron descartadas (detalle en el reporte)")
        for w in info["warnings"]:
            ctx.log(f"REVISAR: {w}")
        ctx.log(f"total de filas en el parquet: {total_rows:,}")
        if not service.acc_up_to_date(output):
            ctx.log(f"copia solo acciones (ACC): {service.build_acc_subset(output):,} filas → {service.acc_path(output).name}")
        if not ranking.activo_up_to_date(output):
            res, pes = ranking.build_activo_files(output)
            names = " y ".join(x.name for x in ranking.activo_paths(output))
            ctx.log(f"inversión activa: {res:,} filas (AFP) y {pes:,} filas (acciones) → {names}")
        db = SessionLocal()
        try:
            for f in rentabilidad.FUENTES:
                with rentabilidad._lock:
                    if rentabilidad.up_to_date(output, rentabilidad.version(db, f), f):
                        continue
                    res, det = rentabilidad.build(db, f)
                ctx.log(f"rentabilidad ({rentabilidad.FUENTE_LABEL[f]}): {res:,} filas (AFP × mes) y {det:,} filas "
                        f"(acciones y eventos) → " + " y ".join(p.name for p in rentabilidad.paths(output, f)))
            _rentabilidad_diaria(ctx, db)
        finally:
            db.close()
    finally:
        _afp_lock.release()


_afp_agg_lock = threading.Lock()


@register(JobType.afp_agregada)
def afp_agregada(ctx: JobContext, desde: str | None = None, hasta: str | None = None, download: bool = True,
                 redownload: bool = False, consolidate: bool = True, rebuild: bool = False) -> None:
    """Pestaña AFP → ConsolidaAfp: baja de spensiones.cl los zips de la cartera agregada de los meses desde..hasta
    (AAAAMM; salta los que ya están salvo `redownload`) y consolida todos los zips en cartera_agregada.parquet.
    Uno a la vez; se puede cancelar entre meses."""
    import time as _time

    from app.afp import agregada as A

    if not _afp_agg_lock.acquire(blocking=False):
        ctx.log("ya hay una descarga o consolidación de la cartera agregada en curso; esta ejecución no hace nada")
        return
    try:
        zdir, output = A.paths()
        delay = get_settings().afp_agg_delay_seconds
        failed: list[str] = []
        if download:
            session = A.new_session()
            available = A.site_periods(session)
            wanted = [p for p in available if (not desde or p >= desde) and (not hasta or p <= hasta)]
            have = set(A.local_periods(zdir)) if zdir.exists() else set()
            todo = wanted if redownload else [p for p in wanted if p not in have]
            ctx.log(f"sitio: {len(available)} meses ({available[0]}..{available[-1]}); pedidos {len(wanted)}; "
                    f"ya descargados {len(wanted) - len(todo)}; a bajar {len(todo)}")
            for n, p in enumerate(todo, 1):
                if ctx.is_cancelled():
                    ctx.log("cancelado: se detiene la descarga")
                    return
                _time.sleep(delay)
                try:
                    f = A.download_period(session, p, zdir, delay=delay)
                    ctx.log(f"[{n}/{len(todo)}] {p}: {f.stat().st_size / 1e3:,.0f} KB")
                except Exception as exc:  # un mes que falla no detiene los demás
                    failed.append(p)
                    ctx.log(f"[{n}/{len(todo)}] {p}: ERROR {exc}")
                ctx.set_progress(n, len(todo))
        if consolidate and not ctx.is_cancelled():
            ctx.log("consolidando…")
            r = A.consolidate(zdir, output, log=ctx.log, progress=ctx.set_progress, force=rebuild)
            ctx.log(f"parquet: {r['periods']} meses, {r['rows']:,} valores; procesados ahora {len(r['processed'])}; "
                    f"rearmado: {'sí' if r['rebuilt'] else 'no (ya estaba al día)'}")
        if failed:
            raise RuntimeError(f"no se pudieron bajar {len(failed)} meses: {', '.join(failed)} (se reintentan en la "
                               f"próxima ejecución)")
    finally:
        _afp_agg_lock.release()


_analisis_monto_lock = threading.Lock()


@register(JobType.analisis_monto)
def analisis_monto(ctx: JobContext, exchange_code: str) -> None:
    """Análisis › Monto transado: monto transado por acción y mes de una bolsa (en la base, por lotes) y lo guarda
    en analysis_dir/monto_transado_{bolsa}.parquet. Uno a la vez; se puede cancelar entre lotes (el archivo
    anterior queda intacto)."""
    from app.analisis import monto_transado as mt

    if not _analisis_monto_lock.acquire(blocking=False):
        ctx.log("ya hay un cálculo de monto transado en curso; esta ejecución no hace nada")
        return
    try:
        mt.build(SessionLocal, exchange_code, log=ctx.log, progress=ctx.set_progress, cancelled=ctx.is_cancelled)
    finally:
        _analisis_monto_lock.release()


_intraday_lock = threading.Lock()


@register(JobType.intraday)
def intraday(ctx: JobContext, interval: str, start: str, end: str, min_liq: float = 0.0, max_liq: float | None = None,
             codes: list[str] | None = None, limit_tickers: int | None = None, reserve: int = 10_000,
             exchange_code: str = "US", daily_cap: int | None = None) -> None:
    """Velas intradía de EODHD (pestaña Intradía › Descarga): arma el plan (ventanas fijas aún no pedidas, de más a
    menos transados) y las baja a Parquet. Respeta la cuota real (deja `reserve` libres y espera la renovación), no
    repite lo hecho y se puede detener. Uno a la vez."""
    import threading as _th
    from datetime import date as _date

    from app.ingest import eodhd_intraday as I

    if not _intraday_lock.acquire(blocking=False):
        ctx.log("ya hay una descarga intradía en curso; esta ejecución no hace nada")
        return
    stop = _th.Event()
    try:
        db = SessionLocal()
        try:
            p = I.plan(db, interval, _date.fromisoformat(start), _date.fromisoformat(end), min_liq, max_liq, codes,
                       limit_tickers)
        finally:
            db.close()
        items = p["items"]
        ctx.log(f"{interval} {start} a {end}: {p['tickers']} tickers, {p['windows']} ventanas por pedir "
                f"(~{p['calls']} llamadas, ~{p['est_gb']} GB) en {I.base_dir()}")
        ctx.set_progress(0, len(items))
        if not items:
            return

        def watch():  # Detener en la pestaña → stop: termina lo que está en vuelo y sale
            while not stop.is_set():
                if ctx.is_cancelled():
                    ctx.log("detenido por el usuario: termino lo que está en curso")
                    stop.set()
                    return
                stop.wait(3)

        _th.Thread(target=watch, daemon=True).start()
        cap = get_settings().intraday_daily_cap if daily_cap is None else daily_cap
        st = I.run_download(SessionLocal, items, interval, log=ctx.log, stop=stop, reserve=reserve,
                            progress=ctx.set_progress, daily_cap=cap)
        ctx.log(f"fin: {st.line(None)}")
    finally:
        stop.set()
        _intraday_lock.release()


_iq_lock = threading.Lock()


@register(JobType.intraday_quality)
def intraday_quality(ctx: JobContext, interval: str = "1m", codes: list[str] | None = None, limit: int | None = None,
                     start: str | None = None, jump: float = 0.05, off: float = 0.30) -> None:
    """Intradía › Calidad: busca saltos sospechosos en las velas ya guardadas y los registra en
    eodhd.intraday_anomaly. No toca las velas ni gasta cuota. Uno a la vez."""
    import os

    from app.ingest import eodhd_intraday as I
    from app.ingest import intraday_quality as Q

    if not _iq_lock.acquire(blocking=False):
        ctx.log("ya hay una revisión de calidad en curso; esta ejecución no hace nada")
        return
    try:
        base = I.base_dir() / interval
        have = sorted(os.listdir(base)) if base.is_dir() else []
        todo = [c for c in (codes or have) if c in have]
        if limit:
            todo = todo[:limit]
        ctx.log(f"{interval}: {len(todo)} tickers, saltos > {jump:.0%}, fuera de escala > {off:.0%} del cierre diario")
        ctx.set_progress(0, len(todo))
        db = SessionLocal()
        try:
            st = Q.scan(db, todo, interval, date.fromisoformat(start) if start else None, jump, off, log=ctx.log,
                        stop=ctx.is_cancelled, progress=ctx.set_progress)
        finally:
            db.close()
        ctx.log(f"fin: {st.tickers} tickers revisados, {st.skipped} sin velas, {st.found} saltos registrados")
    finally:
        _iq_lock.release()


_options_lock = threading.Lock()


@register(JobType.options_snapshot)
def options_snapshot(ctx: JobContext) -> None:
    """Foto diaria de las cadenas de opciones de SPY y los sectores (pestaña Opciones). Solo agrega lo que falta."""
    from app.ingest import options_yahoo as O

    if not _options_lock.acquire(blocking=False):
        ctx.log("ya hay una captura de opciones en curso; esta ejecución no hace nada")
        return
    db = SessionLocal()
    try:
        r = O.capture(db, log=ctx.log, progress=ctx.set_progress)
        if r["failed"]:
            raise RuntimeError(f"quedaron sin guardar: {', '.join(r['failed'])} (se reintentan en la próxima ejecución)")
    finally:
        db.close()
        _options_lock.release()


@register(JobType.automation)
def automation(ctx: JobContext, task: str) -> None:
    """Descarga automática de EODHD (Configuración): bulk diario US/SN, Monedas e índices o Estados nuevos."""
    from app.jobs import automation as A

    A.run_task(ctx, task)


_macro_lock = threading.Lock()


@register(JobType.macro_update)
def macro_update(ctx: JobContext, codes: list[str] | None = None, category: str | None = None, force: bool = False,
                 calculate: bool = True, only_calc: bool = False, events: str | None = None) -> None:
    """Módulo Macro: actualiza el catálogo y baja de FRED lo nuevo o revisado (todo, una categoría o códigos) y recalcula
    los indicadores derivados, el régimen y el riesgo de recesión (solo cuando la actualización es completa)."""
    from app.analysis import macro_analysis as A
    from app.analysis import macro_calc as C
    from app.ingest import macro as M

    if not _macro_lock.acquire(blocking=False):
        ctx.log("ya hay una actualización macro en curso; esta ejecución no hace nada")
        return
    db = SessionLocal()
    try:
        tot = {"error": 0}
        ev_err = None
        if events == "history":  # carga completa del calendario de EODHD (una llamada por mes desde 2019)
            from datetime import date, timedelta

            from app.ingest import macro_events as EV
            r = EV.run(db, EV.HISTORY_START, date.today() + timedelta(days=60), log=ctx.log, cancelled=ctx.is_cancelled,
                       skip_loaded_before=date.today() - timedelta(days=40))
            EV.derive_series(db, ctx.log)
            if r["errors"]:
                raise RuntimeError(f"calendario EODHD: {r['errors']} meses con error (ver el log); el resto quedó guardado")
            return
        if not only_calc:
            tot = M.run(db, codes=codes, category=category, force=force, job_id=ctx.job_id, log=ctx.log,
                        progress=ctx.set_progress, cancelled=ctx.is_cancelled)
        if not codes and not category and not only_calc:  # actualización completa: calendario de EODHD (±35/+60 días)
            try:
                from app.ingest import macro_events as EV
                EV.refresh(db, ctx.log)
            except Exception as e:  # noqa: BLE001 -- EODHD caído no debe impedir los cálculos de FRED
                ev_err = [str(e)[:200]]
                ctx.log(f"calendario EODHD: error {str(e)[:200]}")
        if (calculate and not codes and not category) or only_calc:
            c = C.compute_all(db, log=ctx.log)
            a = A.compute_analysis(db, log=ctx.log)
            from app.analysis import macro_breadth as B
            b = B.compute(db, log=ctx.log)
            from app.analysis import macro_options as MO
            MO.compute(db, log=ctx.log)
            from app.analysis import macro_valuation as MV
            MV.compute(db, log=ctx.log)
            from app.analysis import macro_environments as ME
            ME.compute(db, log=ctx.log)
            if b.get("error"):
                ctx.log(f"amplitud: {b['error']}")
            if c["errors"] or a.get("error"):
                raise RuntimeError(f"cálculos con error: {len(c['errors'])} (ver el log)")
        if ev_err:
            raise RuntimeError(f"calendario EODHD con error: {ev_err}")
        if tot["error"]:
            raise RuntimeError(f"{tot['error']} series con error (ver macro.update_log); el resto quedó guardado")
    finally:
        db.close()
        _macro_lock.release()

