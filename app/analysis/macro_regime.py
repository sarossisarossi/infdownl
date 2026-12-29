"""Régimen económico (4 cuadrantes) y puntaje de riesgo de recesión del módulo Macro.

Todo se calcula «punto en el tiempo»: para una fecha de corte solo entran los valores publicados hasta ese día (con las
revisiones que se conocían entonces; macro_data.Vintage.asof). Excepciones (series que solo tienen su valor vigente):
NFCI y las de la OCDE no se usan aquí. La media y la desviación del z-score salen solo del pasado de cada serie.

RÉGIMEN. Dos puntajes, cada uno el promedio de z-scores de componentes (ver GROWTH y INFLATION): el z de cuánto cambió
en 6 meses la variable (su tasa anual o su nivel) frente a la distribución de esos cambios en los 10 años previos.
  crecimiento ↑ e inflación ↓ = Goldilocks · crecimiento ↑ e inflación ↑ = Reflación
  crecimiento ↓ e inflación ↑ = Estanflación · crecimiento ↓ e inflación ↓ = Recesión
Es una clasificación de la DIRECCIÓN reciente, no una predicción. `ambiguous` marca los casos con un puntaje cerca de cero.

RIESGO DE RECESIÓN. Puntaje 0–100: promedio ponderado del riesgo de cada indicador (mapeo lineal entre un umbral «sin
riesgo» y otro «riesgo máximo»). NO es una probabilidad: no está calibrado. Se valida contra las recesiones NBER (validate).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from app.analysis import macro_data as D

# ---- régimen -------------------------------------------------------------------------------------------------------
# (código, transformación, signo, etiqueta). yoy: variación anual (%); level: el nivel. Se mide el cambio a 6 meses.
GROWTH = [
    ("INDUSTRIAL_PROD", "yoy", 1, "Producción industrial (anual)"),
    ("RETAIL_SALES", "yoy", 1, "Ventas minoristas (anual)"),
    ("PAYROLLS", "yoy", 1, "Empleo no agrícola (anual)"),
    ("INITIAL_CLAIMS", "yoy", -1, "Solicitudes iniciales de desempleo (anual, invertido)"),
    ("PHILLY_FED", "level", 1, "Encuesta manufacturera Filadelfia (nivel)"),
    ("UMICH_SENTIMENT", "level", 1, "Sentimiento del consumidor (nivel)"),
    ("BUILDING_PERMITS", "yoy", 1, "Permisos de construcción (anual)"),
]
INFLATION = [
    ("CPI", "yoy", 1, "IPC (anual)"),
    ("CORE_CPI", "yoy", 1, "IPC subyacente (anual)"),
    ("CORE_PCE", "yoy", 1, "PCE subyacente (anual)"),
    ("BREAKEVEN_10Y", "level", 1, "Inflación implícita 10 años (nivel)"),
    ("WTI", "yoy", 1, "Petróleo WTI (anual)"),
]
REGIMES = {1: "Goldilocks", 2: "Reflación", 3: "Estanflación", 4: "Recesión"}
REGIME_HELP = {1: "crecimiento al alza e inflación a la baja", 2: "crecimiento al alza e inflación al alza",
               3: "crecimiento a la baja e inflación al alza", 4: "crecimiento a la baja e inflación a la baja"}


@dataclass
class RegimeConfig:
    horizon: int = 6          # meses sobre los que se mide el cambio
    window: int = 120         # meses de historia para el z-score
    min_obs: int = 60
    min_components: int = 3
    ambiguous_band: float = 0.25


def _monthly_x(s: pd.Series, kind: str, daily: bool) -> pd.Series:
    m = D.monthly(s, "mean" if (not daily and kind == "yoy" and s.index.to_series().diff().median() < pd.Timedelta(days=20)) else "last")
    return D.yoy(m, 12).dropna() if kind == "yoy" else m


def component(vint: D.Vintage, asof: date | None, kind: str, sign: int, cfg: RegimeConfig) -> dict:
    s = vint.asof(asof)
    if len(s) < 30:
        return {"available": False}
    freq = s.index.to_series().diff().median()
    x = _monthly_x(s, kind, daily=freq < pd.Timedelta(days=3))
    ch = (x - x.shift(cfg.horizon)).dropna()
    z = D.zscore_last(ch, cfg.window, cfg.min_obs)
    if z is None:
        return {"available": False}
    last = x.index[-1]
    if asof is not None and (pd.Timestamp(asof) - last).days > 150:  # serie sin datos recientes: no cuenta
        return {"available": False}
    return {"available": True, "value": float(x.iloc[-1]), "change": float(ch.iloc[-1]), "z": z * sign, "last_obs": last.date(), "sign": sign}


def score(vints: dict[str, D.Vintage], spec: list, asof: date | None, cfg: RegimeConfig) -> tuple[float | None, list[dict]]:
    comps, zs = [], []
    for code, kind, sign, label in spec:
        c = component(vints[code], asof, kind, sign, cfg) if code in vints else {"available": False}
        c.update(code=code, label=label, kind=kind)
        comps.append(c)
        if c["available"]:
            zs.append(c["z"])
    if len(zs) < cfg.min_components:
        return None, comps
    n = len(zs)
    for c in comps:
        c["weight"] = 1.0 / n if c["available"] else 0.0
        c["contribution"] = c["z"] / n if c["available"] else None
    return float(np.mean(zs)), comps


def regime_at(vints: dict[str, D.Vintage], asof: date | None, cfg: RegimeConfig | None = None) -> dict:
    cfg = cfg or RegimeConfig()
    g, gc = score(vints, GROWTH, asof, cfg)
    i, ic = score(vints, INFLATION, asof, cfg)
    out = {"asof": asof, "growth": g, "inflation": i, "growth_components": gc, "inflation_components": ic, "regime": None}
    if g is None or i is None:
        return out
    r = 1 if (g > 0 and i <= 0) else 2 if (g > 0 and i > 0) else 3 if (g <= 0 and i > 0) else 4
    out.update(regime=r, name=REGIMES[r], description=REGIME_HELP[r], confidence=min(abs(g), abs(i)),
               ambiguous=min(abs(g), abs(i)) < cfg.ambiguous_band)
    return out


# ---- riesgo de recesión --------------------------------------------------------------------------------------------
# (código, transformación, peso, valor sin riesgo, valor de riesgo máximo, etiqueta)
REC_SPEC = [
    ("SPREAD_10Y3M", "curve", 0.20, 1.0, -0.5, "Curva de tasas 10 años − 3 meses (pp)"),
    ("UNEMPLOYMENT", "sahm", 0.20, 0.0, 0.5, "Regla de Sahm: desempleo 3m vs mínimo de 12m (pp)"),
    ("INITIAL_CLAIMS", "yoy_mean", 0.15, 5.0, 30.0, "Solicitudes iniciales, variación anual (%)"),
    ("CONT_CLAIMS", "yoy_mean", 0.10, 5.0, 35.0, "Solicitudes continuas, variación anual (%)"),
    ("PHILLY_FED", "ma3", 0.15, 10.0, -15.0, "Fed de Filadelfia, media de 3 meses (sustituto del ISM)"),
    ("UMICH_SENTIMENT", "chg6_pct", 0.10, 0.0, -15.0, "Sentimiento del consumidor, variación a 6 meses (%)"),
    ("BAA_SPREAD", "chg6", 0.10, 0.0, 0.8, "Spread Baa−Tesoro 10 años, cambio a 6 meses (pp)"),
]


def risk(value: float, ok: float, bad: float) -> float:
    """0 en `ok`, 100 en `bad`, lineal entre ambos y recortado."""
    return float(np.clip((value - ok) / (bad - ok), 0.0, 1.0) * 100.0)


def _rec_value(s: pd.Series, kind: str) -> tuple[float | None, pd.Timestamp | None]:
    if kind == "curve":
        m = D.monthly(s, "last")
        return (float(m.iloc[-1]), m.index[-1]) if len(m) else (None, None)
    if kind == "sahm":
        v = s.rolling(3).mean()
        x = (v - v.shift(1).rolling(12).min()).dropna()
        return (float(x.iloc[-1]), x.index[-1]) if len(x) else (None, None)
    if kind == "yoy_mean":
        m = D.monthly(s, "mean")
        x = D.yoy(m, 12).dropna()
        return (float(x.iloc[-1]), x.index[-1]) if len(x) else (None, None)
    if kind == "ma3":
        x = s.rolling(3).mean().dropna()
        return (float(x.iloc[-1]), x.index[-1]) if len(x) else (None, None)
    if kind == "chg6_pct":
        x = ((s / s.shift(6) - 1.0) * 100.0).dropna()
        return (float(x.iloc[-1]), x.index[-1]) if len(x) else (None, None)
    if kind == "chg6":
        m = D.monthly(s, "last")
        x = (m - m.shift(6)).dropna()
        return (float(x.iloc[-1]), x.index[-1]) if len(x) else (None, None)
    raise ValueError(kind)


def recession_at(vints: dict[str, D.Vintage], asof: date | None, min_coverage: float = 0.6, spec: list | None = None) -> dict:
    spec = spec or REC_SPEC
    comps, num, den = [], 0.0, 0.0
    for code, kind, w, ok, bad, label in spec:
        c = {"code": code, "label": label, "weight": w, "ok": ok, "max": bad, "available": False}
        if code in vints:
            s = vints[code].asof(asof)
            v, last = _rec_value(s, kind) if len(s) >= 15 else (None, None)
            if v is not None and np.isfinite(v) and (asof is None or (pd.Timestamp(asof) - last).days <= 150):
                c.update(available=True, value=v, last_obs=last.date(), risk=risk(v, ok, bad))
                num += w * c["risk"]
                den += w
        comps.append(c)
    total_w = sum(w for _, _, w, *_ in spec)
    cov = den / total_w
    return {"asof": asof, "score": num / den if cov >= min_coverage else None, "coverage": cov, "components": comps}


# ---- historia punto en el tiempo y validación -----------------------------------------------------------------------
def month_ends(start: date, end: date) -> list[date]:
    return [d.date() for d in pd.date_range(start, end, freq="ME")]


def history(fn: Callable[[date], dict], dates: list[date]) -> list[dict]:
    return [fn(d) for d in dates]


def auc(score_: pd.Series, label: pd.Series) -> float | None:
    """Área bajo la curva ROC por rangos (Mann–Whitney): probabilidad de que un mes «positivo» tenga más puntaje que uno «negativo»."""
    d = pd.concat([score_, label], axis=1, keys=["s", "y"]).dropna()
    pos, neg = d[d.y == 1], d[d.y == 0]
    if len(pos) < 5 or len(neg) < 5:
        return None
    r = d["s"].rank()
    return float((r[d.y == 1].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def recessions(usrec: pd.Series) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Pares (inicio, fin) de los períodos con USREC = 1."""
    u = usrec.dropna().sort_index()
    out, start = [], None
    for d, v in u.items():
        if v == 1 and start is None:
            start = d
        if v == 0 and start is not None:
            out.append((start, prev))
            start = None
        prev = d
    if start is not None:
        out.append((start, u.index[-1]))
    return out


def validate(scores: pd.Series, usrec: pd.Series, threshold: float = 50.0, lead: int = 6) -> dict:
    """Compara el puntaje (mensual, punto en el tiempo) con las recesiones NBER."""
    s = scores.dropna()
    u = usrec.reindex(s.index).dropna()
    s = s.reindex(u.index)
    ahead = pd.Series(0, index=u.index)  # 1 = en recesión o empieza dentro de `lead` meses
    recs = recessions(usrec)
    for a, b in recs:
        ahead[(ahead.index >= a - pd.DateOffset(months=lead)) & (ahead.index <= b)] = 1
    rows = []
    for a, b in recs:
        if a < s.index.min():
            continue
        win = s[(s.index >= a - pd.DateOffset(months=12)) & (s.index <= a + pd.DateOffset(months=6))]
        first = win[win >= threshold]
        rows.append({"start": a.date(), "end": b.date(), "peak": float(win.max()) if len(win) else None,
                     "score_6m_before": float(s.get(a - pd.DateOffset(months=6), np.nan)),
                     "score_at_start": float(s.get(a, np.nan)),
                     "first_signal": first.index[0].date() if len(first) else None,
                     "lead_months": (a.year - first.index[0].year) * 12 + (a.month - first.index[0].month) if len(first) else None})
    free = ahead[ahead == 0].index
    alarms = s.reindex(free)[lambda x: x >= threshold]
    rec_mask = u == 1
    return {"months": int(len(s)), "first": s.index.min().date(), "last": s.index.max().date(),
            "mean_in_recession": float(s[rec_mask].mean()) if rec_mask.any() else None,
            "mean_in_expansion": float(s[~rec_mask].mean()),
            "auc_recession_within_6m": auc(s, ahead), "threshold": threshold,
            "months_above_threshold_outside": int(len(alarms)), "months_outside": int(len(free)),
            "recessions": rows}
