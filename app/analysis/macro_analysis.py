"""Historia punto en el tiempo del régimen y del riesgo de recesión, y su validación (se guardan en macro.*).

Dos variantes, siempre las dos:
- LEVEL_STRICT: solo lo que ALFRED registra (las series empiezan a existir cuando ALFRED las tiene: reclamos de desempleo
  desde 2009, encuesta de Filadelfia desde 2015).
- LEVEL: las observaciones anteriores al primer vintage de ALFRED se consideran publicadas con el rezago típico de la serie
  (macro_data.LAG_BY_*), con su valor actual (puede haberse revisado). Es la que cubre 2001 y 2008; está marcada como aproximada.
"""
from __future__ import annotations

import time as _time
from collections.abc import Callable
from datetime import date, datetime, timezone

import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.analysis import macro_data as D
from app.analysis import macro_regime as R
from app.analysis.macro_calc import VERSION, _write

START = date(1993, 1, 31)


def codes() -> set[str]:
    return {c for c, *_ in R.GROWTH} | {c for c, *_ in R.INFLATION} | {c for c, *_ in R.REC_SPEC}


def vintages(db: Session, approx: bool) -> dict[str, D.Vintage]:
    return {c: D.load(db, c, approx=approx) for c in codes()}


def usrec(db: Session) -> pd.Series:
    return D.load(db, "NBER_RECESSION").asof(None)


def compute_analysis(db: Session, log: Callable[[str], None] = print, cfg: R.RegimeConfig | None = None) -> dict:
    cfg = cfg or R.RegimeConfig()
    t0 = _time.time()
    ids = {c: i for c, i in db.execute(text("SELECT code, id FROM macro.indicator WHERE code IN ('GROWTH_SCORE','INFLATION_SCORE','REGIME','RECESSION_SCORE')"))}
    if len(ids) < 4:
        log("faltan los indicadores calculados: corra la actualización macro primero")
        return {"error": "sin indicadores"}
    now = datetime.now(timezone.utc)
    dates = R.month_ends(START, date.today())
    # el último mes en curso se evalúa con lo conocido hoy
    ur = usrec(db)
    payload: dict = {"version": VERSION, "config": cfg.__dict__, "variants": {}}
    for approx, calc in ((False, "LEVEL_STRICT"), (True, "LEVEL")):
        V = vintages(db, approx)
        g, i, r, q = {}, {}, {}, {}
        cov = {}
        for d in dates + [date.today()]:
            ts = pd.Timestamp(d)
            reg = R.regime_at(V, d, cfg)
            rec = R.recession_at(V, d)
            if reg["regime"] is not None:
                g[ts], i[ts], r[ts] = reg["growth"], reg["inflation"], float(reg["regime"])
            if rec["score"] is not None:
                q[ts] = rec["score"]
            cov[ts] = rec["coverage"]
        for code, ser in (("GROWTH_SCORE", g), ("INFLATION_SCORE", i), ("REGIME", r), ("RECESSION_SCORE", q)):
            _write(db, ids[code], calc, pd.Series(ser, dtype=float).sort_index(), now)
        db.commit()
        sq = pd.Series(q, dtype=float).sort_index()
        sq = sq[sq.index.day > 27] if len(sq) else sq  # solo cierres de mes (sin el día de hoy)
        sq.index = sq.index.to_period("M").to_timestamp()
        payload["variants"][calc] = {"approximate": approx, "validation": R.validate(sq, ur)}
        payload["variants"][calc]["regime_months"] = len(r)
        log(f"{calc}: regímenes {len(r)} meses, riesgo de recesión {len(q)} meses")
    payload["computed_at"] = now.isoformat()
    db.execute(text("INSERT INTO macro.analysis_result (code, version, computed_at, payload) VALUES ('recession_validation', :v, :t, CAST(:p AS json)) "
                    "ON CONFLICT (code) DO UPDATE SET version = EXCLUDED.version, computed_at = EXCLUDED.computed_at, payload = EXCLUDED.payload"),
               {"v": VERSION, "t": now, "p": __import__("json").dumps(payload, default=str)})
    db.commit()
    log(f"análisis: régimen y riesgo de recesión recalculados ({_time.time() - t0:.0f} s)")
    return payload
