"""Acceso a las series del módulo Macro «tal como se conocían» en cada fecha (punto en el tiempo).

- Series de FRED con vintages (modo full): para una fecha de corte se usa, de cada observación, el valor vigente ese día
  (realtime_start <= corte <= realtime_end). Una observación aún no publicada no existe.
- Series de mercado (modo none, Yahoo y EODHD): su cierre se considera disponible el día hábil siguiente.
- Modo current (NFCI, OCDE, NBER): solo hay el valor vigente; se tratan como publicadas en la primera descarga cuando
  eso es posible. Para esas series una simulación histórica NO es estrictamente punto en el tiempo y se avisa.

Nada de esto escribe en la base: son lecturas.
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
from pandas.tseries.offsets import BDay
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.ingest.macro_catalog import BY_CODE

OPEN = np.datetime64("9999-12-31")


class Vintage:
    """Todas las versiones de una serie. `asof(d)` entrega lo que se sabía el día d."""

    def __init__(self, obs: np.ndarray, rs: np.ndarray, re_: np.ndarray, val: np.ndarray, pit: bool = True):
        o = np.argsort(obs, kind="stable")
        self.obs, self.rs, self.re, self.val = obs[o], rs[o], re_[o], val[o]
        self.pit = pit  # False: solo hay el valor vigente (no es un punto en el tiempo estricto)

    @classmethod
    def from_rows(cls, rows: list[tuple], pit: bool = True) -> "Vintage":
        if not rows:
            return cls(*(np.array([], dtype="datetime64[D]") for _ in range(3)), np.array([], dtype=float), pit=pit)
        a = np.array([(r[0], r[1], r[2]) for r in rows], dtype="datetime64[D]")
        v = np.array([np.nan if r[3] is None else r[3] for r in rows], dtype=float)
        return cls(a[:, 0], a[:, 1], a[:, 2], v, pit=pit)

    def asof(self, d: date | None = None) -> pd.Series:
        """Serie (índice = fecha de observación) con lo conocido el día d; sin valores faltantes. d=None: lo vigente hoy."""
        if d is None:
            m = self.re == OPEN
        else:
            t = np.datetime64(d, "D")
            m = (self.rs <= t) & (self.re >= t)
        s = pd.Series(self.val[m], index=pd.DatetimeIndex(self.obs[m]))
        s = s[~s.index.duplicated(keep="last")]
        return s.dropna().sort_index()

    def first_date(self) -> date | None:
        return pd.Timestamp(self.rs.min()).date() if len(self.rs) else None


# Rezago típico entre el inicio del período de una observación y su primera publicación (días). Solo se usa en el modo
# aproximado, para observaciones anteriores al primer vintage que guarda ALFRED (p. ej. solicitudes de desempleo antes
# de 2009, encuesta de Filadelfia antes de 2015).
LAG_BY_FREQ = {"D": 1, "W": 6, "BW": 10, "M": 45, "Q": 120}
LAG_BY_CODE = {"INITIAL_CLAIMS": 5, "CONT_CLAIMS": 12, "PHILLY_FED": 20, "UMICH_SENTIMENT": 30, "PAYROLLS": 37, "UNEMPLOYMENT": 37,
               "INDUSTRIAL_PROD": 47, "RETAIL_SALES": 45, "CPI": 45, "CORE_CPI": 45, "CORE_PCE": 60, "PCE": 60, "BUILDING_PERMITS": 48,
               "HOURLY_EARNINGS": 37, "PPI": 45}


def load(db: Session, code: str, approx: bool = False) -> Vintage:
    """Vintage de un indicador del catálogo (macro.observation o precios de EODHD).

    approx=False: estricto, solo lo que ALFRED registra. approx=True: las observaciones anteriores al primer vintage de
    ALFRED se consideran publicadas con el rezago típico de la serie (con su valor actual, que puede haberse revisado
    después): sirve para extender una simulación hacia atrás; queda marcado como aproximado."""
    e = BY_CODE[code]
    if e.source == "eodhd":
        ex, _, c = e.source_id.partition(":")
        rows = db.execute(text("SELECT date, close FROM eodhd.eod_price WHERE exchange_code = :e AND code = :c AND close IS NOT NULL ORDER BY date"),
                          {"e": ex, "c": c}).all()
        return _market(rows)
    rows = db.execute(text(
        "SELECT o.observation_date, o.realtime_start, o.realtime_end, o.value FROM macro.observation o "
        "JOIN macro.indicator i ON i.id = o.indicator_id WHERE i.code = :c ORDER BY o.observation_date, o.realtime_start"), {"c": code}).all()
    if e.vintage == "none":
        return _market([(r[0], r[3]) for r in rows if r[2] == date(9999, 12, 31) and r[3] is not None])
    v = Vintage.from_rows(rows, pit=e.vintage == "full")
    if approx and e.vintage == "full" and len(v.rs):
        freq = db.execute(text("SELECT frequency_short FROM macro.indicator WHERE code = :c"), {"c": code}).scalar()
        lag = np.timedelta64(LAG_BY_CODE.get(code, LAG_BY_FREQ.get(freq or "M", 45)), "D")
        first = v.rs.min()
        init = (v.rs <= first + np.timedelta64(7, "D")) & (v.obs + lag < v.rs)
        v.rs = np.where(init, v.obs + lag, v.rs)
    return v


def _market(rows: list[tuple]) -> Vintage:
    """Cierres diarios: disponibles el día hábil siguiente."""
    if not rows:
        return Vintage.from_rows([])
    obs = pd.DatetimeIndex([r[0] for r in rows])
    avail = (obs + BDay(1)).values.astype("datetime64[D]")
    n = len(rows)
    return Vintage(obs.values.astype("datetime64[D]"), avail, np.full(n, OPEN, dtype="datetime64[D]"),
                   np.array([r[1] for r in rows], dtype=float), pit=True)


def monthly(s: pd.Series, how: str = "last") -> pd.Series:
    """Serie de cualquier frecuencia a mensual (índice = inicio de mes). Semanal/diaria: último dato o promedio del mes."""
    if s.empty:
        return s
    g = s.groupby(s.index.to_period("M"))
    m = g.last() if how == "last" else g.mean()
    m.index = m.index.to_timestamp()
    return m


def yoy(s: pd.Series, periods: int = 12) -> pd.Series:
    return (s / s.shift(periods) - 1.0) * 100.0


def zscore_last(x: pd.Series, window: int = 120, min_obs: int = 60) -> float | None:
    """z del último valor de x frente a los `window` anteriores (solo pasado)."""
    x = x.dropna()
    if len(x) < min_obs + 1:
        return None
    hist = x.iloc[-(window + 1):-1]
    sd = hist.std()
    if not np.isfinite(sd) or sd == 0:
        return None
    return float((x.iloc[-1] - hist.mean()) / sd)
