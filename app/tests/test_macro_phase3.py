"""Macro fase 3: cálculos, punto en el tiempo, régimen y riesgo de recesión.
Las de «valores conocidos» comparan contra datos reales ya cargados en la base (solo lectura)."""
from datetime import date

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import text

from app.analysis import macro_calc as C
from app.analysis import macro_data as D
from app.analysis import macro_regime as R
from app.db import SessionLocal

OPEN = np.datetime64("9999-12-31")


def ser(vals, start="2020-01-01", freq="MS"):
    return pd.Series(vals, index=pd.date_range(start, periods=len(vals), freq=freq), dtype=float)


# ---- cálculos ------------------------------------------------------------------------------------------------------------
def test_yoy_mom_annualized_and_sahm():
    s = ser([100.0] * 12 + [110.0, 121.0])
    assert C.yoy(s).round(6).tolist() == [10.0, 21.0]
    assert C.mom(ser([100, 110, 99])).round(6).tolist() == [10.0, -10.0]
    assert C.annualized(ser([100.0, 101.0]), 1, 4).iloc[0] == pytest.approx((1.01 ** 4 - 1) * 100)
    u = ser([4.0] * 20 + [6.0, 8.0, 10.0])  # desempleo estable y luego sube: Sahm cero y luego positivo y creciente
    sh = C.sahm(u)
    assert sh.iloc[0] == 0 and sh.iloc[-1] > sh.iloc[-2] > 0


def test_lag_days_uses_last_known_value_and_handles_resolution():
    s = pd.Series([1.0, 2.0, 4.0], index=pd.DatetimeIndex(["2024-01-01", "2024-01-10", "2024-02-20"]).astype("datetime64[s]"))
    c = C.chg_days(s, 30)  # 2024-02-20 − 30 días = 2024-01-21 → último conocido: 2.0; 2024-01-10 no tiene dato 30 días antes
    assert c.loc["2024-02-20"] == 2.0 and len(c) == 1


def test_net_liquidity_units_and_missing_rrp():
    w = pd.date_range("2022-06-01", periods=3, freq="W-WED")
    assets = pd.Series([8_900_000.0, 8_950_000.0, 9_000_000.0], index=w)   # millones
    tga = pd.Series([600_000.0, 650_000.0, 700_000.0], index=w)            # millones
    rrp = pd.Series([2_100.0, 2_200.0], index=w[:2])                        # miles de millones
    nl = C.net_liquidity(assets, tga, rrp)
    assert nl.iloc[0] == pytest.approx(8900 - 600 - 2100) and nl.iloc[1] == pytest.approx(8950 - 650 - 2200)
    assert nl.iloc[2] == pytest.approx(9000 - 700 - 2200)  # sin dato del día: último conocido (hasta 10 días)
    late = C.net_liquidity(assets, tga, pd.Series([2_100.0], index=w[:1]))  # RRP vencido por más de 10 días: no es cero, se omite
    assert late.index.max() < w[2] and late.iloc[0] == pytest.approx(6200)
    old = pd.date_range("2010-06-02", periods=2, freq="W-WED")  # antes de que existiera el RRP
    assert C.net_liquidity(pd.Series([2_300_000.0, 2_310_000.0], index=old), pd.Series([100_000.0, 100_000.0], index=old),
                           pd.Series([5.0], index=[pd.Timestamp("2013-09-23")])).iloc[0] == pytest.approx(2200)


def test_regional_pmi_needs_two_surveys_and_does_not_normalize():
    a = ser([10.0, 20.0, 30.0], "2020-01-01")
    b = ser([0.0, 10.0], "2020-02-01")
    c = ser([], "2020-01-01")
    r = C.regional_pmi(a, b, c)
    assert r.index[0] == pd.Timestamp("2020-02-01") and r.tolist() == [10.0, 20.0]  # enero: solo una encuesta → no hay valor
    assert C.regional_pmi(a, min_n=1).tolist() == [10.0, 20.0, 30.0] and C.regional_pmi().empty


def test_fiscal_ratios():
    q = pd.date_range("2025-01-01", periods=4, freq="QS")
    assert C.ratio_quarterly(ser([30_000_000.0] * 4, "2025-01-01", "QS"), ser([30_000.0] * 4, "2025-01-01", "QS")).iloc[0] == pytest.approx(100.0)
    bal = ser([-100_000.0] * 12, "2025-01-01")  # −100 mil millones/mes
    d = C.deficit_gdp(bal, pd.Series([30_000.0], index=[pd.Timestamp("2025-01-01")]))
    assert d.iloc[-1] == pytest.approx(-1_200_000 / 30_000_000 * 100)  # −4 %


# ---- punto en el tiempo --------------------------------------------------------------------------------------------------
def test_vintage_asof_respects_publication_and_revision():
    d = lambda x: np.datetime64(x, "D")  # noqa: E731
    v = D.Vintage(np.array([d("2024-01-01")] * 3 + [d("2024-02-01")]), np.array([d("2024-02-05"), d("2024-03-05"), d("2024-04-05"), d("2024-03-05")]),
                  np.array([d("2024-03-04"), d("2024-04-04"), OPEN, OPEN]), np.array([1.0, 2.0, 3.0, 10.0]))
    assert v.asof(date(2024, 2, 1)).empty                     # aún no publicado
    assert v.asof(date(2024, 2, 10)).tolist() == [1.0]        # primera publicación
    assert v.asof(date(2024, 3, 10)).tolist() == [2.0, 10.0]  # revisado y nuevo mes
    assert v.asof(date(2024, 5, 1)).tolist() == [3.0, 10.0] and v.asof(None).tolist() == [3.0, 10.0]


def test_market_series_available_next_business_day():
    v = D._market([(date(2024, 3, 8), 1.0), (date(2024, 3, 11), 2.0)])  # viernes y lunes
    assert v.asof(date(2024, 3, 8)).empty and v.asof(date(2024, 3, 11)).tolist() == [1.0] and v.asof(date(2024, 3, 12)).tolist() == [1.0, 2.0]


def test_zscore_uses_only_the_past():
    x = ser(list(np.sin(np.arange(100)) * 0.1) + [5.0])
    z = D.zscore_last(x, 120, 60)
    assert z is not None and z > 10  # el valor extremo no entra en su propia media/desviación
    assert D.zscore_last(x.iloc[:30], 120, 60) is None


# ---- régimen y riesgo ----------------------------------------------------------------------------------------------------
def _fake(vals_by_code, start="2010-01-01"):
    out = {}
    for code, vals in vals_by_code.items():
        idx = pd.date_range(start, periods=len(vals), freq="MS")
        n = len(vals)
        out[code] = D.Vintage(idx.values.astype("datetime64[D]"), (idx + pd.Timedelta(days=30)).values.astype("datetime64[D]"),
                              np.full(n, OPEN, dtype="datetime64[D]"), np.array(vals, dtype=float))
    return out


def test_regime_quadrants_and_ambiguity():
    n = 200
    base = {c: list(np.sin(np.arange(n)) * 0.5 + 100 + np.arange(n) * 0.1) for c, *_ in R.GROWTH + R.INFLATION if c != "INITIAL_CLAIMS"}
    base["INITIAL_CLAIMS"] = list(np.sin(np.arange(n)) * 0.5 + 100 + np.arange(n) * 0.1)
    up = {c: v[:-8] + [x + 25 + 3 * k for k, x in enumerate(v[-8:])] for c, v in base.items()}   # todo sube fuerte al final
    dn = {c: v[:-8] + [x - 25 - 3 * k for k, x in enumerate(v[-8:])] for c, v in base.items()}
    r_up = R.regime_at(_fake(up), date(2026, 9, 30))
    r_dn = R.regime_at(_fake(dn), date(2026, 9, 30))
    assert r_up["regime"] == 2 and r_up["name"] == "Reflación" and not r_up["ambiguous"]       # crecimiento ↑ e inflación ↑
    assert r_dn["growth"] < 0 and r_dn["inflation"] < 0 and r_dn["regime"] == 4                # crecimiento ↓ e inflación ↓ (sin invertir claims)
    comps = {c["code"]: c for c in r_up["growth_components"]}
    assert comps["INITIAL_CLAIMS"]["z"] < 0 < comps["INDUSTRIAL_PROD"]["z"]                    # los reclamos restan al crecimiento
    assert R.regime_at(_fake({"CPI": base["CPI"]}), date(2026, 9, 30))["regime"] is None      # faltan componentes: no se inventa


def test_risk_mapping_and_coverage():
    assert R.risk(1.0, 1.0, -0.5) == 0 and R.risk(-0.5, 1.0, -0.5) == 100 and R.risk(0.25, 1.0, -0.5) == pytest.approx(50)
    assert R.risk(9, 0, 0.5) == 100 and R.risk(-3, 0, 0.5) == 0
    rec = R.recession_at({}, date(2026, 12, 31))
    assert rec["score"] is None and rec["coverage"] == 0  # sin datos no hay puntaje


def test_validate_auc_and_recession_pairs():
    idx = pd.date_range("2000-01-01", periods=120, freq="MS")
    u = pd.Series(0, index=idx)
    u[(idx >= "2005-01-01") & (idx <= "2005-12-01")] = 1
    perfect = pd.Series(10.0, index=idx)
    perfect[(idx >= "2004-07-01") & (idx <= "2005-12-01")] = 80.0
    v = R.validate(perfect, u)
    assert v["auc_recession_within_6m"] == pytest.approx(1.0) and v["months_above_threshold_outside"] == 0
    assert v["recessions"][0]["first_signal"] == date(2004, 7, 1) and v["recessions"][0]["lead_months"] == 6
    assert R.recessions(u)[0][0] == pd.Timestamp("2005-01-01")


# ---- valores conocidos con datos reales (solo lectura) ---------------------------------------------------------------------
@pytest.fixture(scope="module")
def db():
    s = SessionLocal()
    yield s
    s.close()


def _calc(db, ind, calc, d):
    r = db.execute(text("SELECT value FROM macro.calculation c JOIN macro.indicator i ON i.id = c.indicator_id "
                        "WHERE i.code = :i AND calculation_code = :c AND observation_date = :d AND calculation_version = 1"), {"i": ind, "c": calc, "d": d}).first()
    return None if r is None else r[0]


def test_known_historical_values(db):
    if _calc(db, "CPI", "YOY", date(2022, 6, 1)) is None:
        pytest.skip("cálculos macro no cargados")
    assert _calc(db, "CPI", "YOY", date(2022, 6, 1)) == pytest.approx(9.0, abs=0.2)             # IPC jun-2022 ≈ 9,1 % (serie sin ajustar)
    assert _calc(db, "REAL_GDP", "QOQ_ANN", date(2020, 4, 1)) == pytest.approx(-28.0, abs=1.5)  # 2T-2020
    assert _calc(db, "UNEMPLOYMENT", "SAHM", date(2024, 8, 1)) == pytest.approx(0.57, abs=0.03)  # activó la regla en ago-2024
    assert _calc(db, "UNEMPLOYMENT", "SAHM", date(2020, 4, 1)) == pytest.approx(4.0, abs=0.2)
    assert _calc(db, "PAYROLLS", "MOM_CHG", date(2020, 4, 1)) == pytest.approx(-20_500, abs=300)
    assert _calc(db, "M2", "YOY", date(2021, 2, 1)) == pytest.approx(26.8, abs=1.0)


def test_pit_recession_score_in_known_episodes(db):
    s = {d: _calc(db, "RECESSION_SCORE", "LEVEL", d) for d in (date(2001, 2, 28), date(2007, 6, 30), date(2008, 9, 30))}
    if None in s.values():
        pytest.skip("análisis macro no calculado")
    assert s[date(2001, 2, 28)] > 45 and s[date(2008, 9, 30)] > 45 and s[date(2007, 6, 30)] < 30
    pay = db.execute(text("SELECT payload FROM macro.analysis_result WHERE code = 'recession_validation'")).scalar()
    assert pay["variants"]["LEVEL"]["validation"]["auc_recession_within_6m"] > 0.75
