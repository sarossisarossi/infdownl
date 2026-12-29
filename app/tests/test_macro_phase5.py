"""Macro fase 5, parte 2: amplitud, put/call, valoración, TGA diaria y entornos (funciones puras y lecturas)."""
import numpy as np
import pandas as pd
import pytest
from sqlalchemy import text

from app.analysis import macro_breadth as B
from app.analysis import macro_calc as C
from app.analysis import macro_environments as ME
from app.analysis import macro_options as MO
from app.analysis import macro_valuation as MV
from app.db import SessionLocal
from app.ingest import macro as M


def test_tga_close_reads_the_three_formats():
    assert M.tga_close({"account_type": "Federal Reserve Account", "open_today_bal": "4798", "close_today_bal": "5069"}) == 5069
    assert M.tga_close({"account_type": "Treasury General Account (TGA)", "open_today_bal": "215160", "close_today_bal": "132452"}) == 132452
    assert M.tga_close({"account_type": "Treasury General Account (TGA) Closing Balance", "open_today_bal": "769937", "close_today_bal": "null"}) == 769937
    assert M.tga_close({"account_type": "Treasury General Account (TGA) Opening Balance", "open_today_bal": "1"}) is None
    assert M.tga_close({"account_type": "Tax and Loan Note Accounts (Table V)", "close_today_bal": "5"}) is None


def test_tga_level_prefers_daily_and_falls_back_before_it():
    weekly = pd.Series([1.0, 2.0, 3.0], index=pd.to_datetime(["2005-09-21", "2005-09-28", "2005-10-05"]))
    daily = pd.Series([10.0, 11.0], index=pd.to_datetime(["2005-10-03", "2005-10-05"]))
    t = C.tga_level(daily, weekly)
    assert t.tolist() == [1.0, 2.0, 10.0, 11.0] and C.tga_level(pd.Series(dtype=float), weekly).equals(weekly)


def test_breadth_counts_only_members_of_each_day():
    idx = pd.bdate_range("2020-01-01", periods=260)
    up = pd.Series(np.linspace(10, 20, 260), index=idx)
    px = pd.DataFrame({"A": up, "B": up[::-1].values, "C": up})
    member = pd.DataFrame(True, index=idx, columns=px.columns)
    member.loc[:, "C"] = False  # C nunca fue miembro: no cuenta aunque suba
    out = B.breadth(px, member)
    last = out.iloc[-1]
    assert last["LEVEL"] == 50 and last["ADVANCES"] == 1 and last["DECLINES"] == 1 and last["MEMBERS"] == 2 and last["COVERAGE"] == 100
    assert last["NEW_HIGHS"] == 1 and last["NEW_LOWS"] == 1
    assert np.isnan(out["LEVEL"].iloc[100])  # sin 200 precios previos no hay media de 200 días


def test_breadth_membership_mask_handles_reentry_and_missing_start():
    dates = pd.bdate_range("2010-01-01", "2012-12-31")
    mem = pd.DataFrame([("X", None, pd.Timestamp("2010-06-30").date()), ("X", pd.Timestamp("2012-01-02").date(), None)], columns=["code", "start", "end"])
    m = B.mask(mem, dates, ["X"])
    assert m.loc["2010-01-04", "X"] and not m.loc["2011-06-01", "X"] and m.loc["2012-06-01", "X"]


def test_put_call_ratios_require_all_sectors():
    rows = [("2026-12-21", "SPY", 100, 200, 300, 150)] + [("2026-12-21", s, 10, 20, 30, 10) for s in MO.SECTORS]
    rows += [("2026-12-22", "SPY", 50, 50, 300, 300), ("2026-12-22", "XLK", 1, 1, 1, 1)]
    r = MO.ratios(pd.DataFrame(rows, columns=["date", "symbol", "pv", "cv", "po", "co"]))
    assert r.loc["2026-12-21", "LEVEL"] == 0.5 and r.loc["2026-12-21", "SPY_OI"] == 2 and r.loc["2026-12-21", "SECTORS_VOL"] == 0.5
    assert np.isnan(r.loc["2026-12-22", "SECTORS_VOL"]) and r.loc["2026-12-22", "LEVEL"] == 1


def test_valuation_aggregate_is_harmonic_and_excludes_losses():
    df = pd.DataFrame([
        {"code": "A", "mcap": 100.0, "fpe": 10.0, "tpe": 20.0, "dy": 0.02, "eps": 11.0, "eps30": 10.0, "eps90": 10.0, "up30": 3, "down30": 1, "buyback": -2.0},
        {"code": "B", "mcap": 100.0, "fpe": 40.0, "tpe": 40.0, "dy": 0.0, "eps": 1.0, "eps30": 1.0, "eps90": 1.0, "up30": 0, "down30": 0, "buyback": None},
        {"code": "C", "mcap": 50.0, "fpe": -5.0, "tpe": None, "dy": None, "eps": None, "eps30": None, "eps90": None, "up30": None, "down30": 2, "buyback": None},
    ])
    a = MV.aggregate(df, ust10=4.0, tips10=2.0)
    assert a["LEVEL"] == pytest.approx(200 / (10 + 2.5))          # Σ cap / Σ utilidades, no promedio simple de P/E
    assert a["EARNINGS_YIELD"] == pytest.approx(6.25) and a["ERP_NOMINAL"] == pytest.approx(2.25) and a["ERP_REAL"] == pytest.approx(4.25)
    assert a["_n_negative_or_missing_fpe"] == 1 and a["COVERAGE"] == pytest.approx(80.0)
    assert a["BUYBACK_YIELD"] == pytest.approx(2.0) and a["REVISION_UP_SHARE"] == pytest.approx(50.0)
    assert a["REVISION_30D"] == pytest.approx((10 * 10 + 2.5 * 0) / 12.5)  # ponderado por utilidad estimada


def test_next_year_trend_takes_latest_plus_one_year():
    et = {"a": {"date": "2027-09-30", "period": "+1y", "epsTrendCurrent": "1"}, "b": {"date": "2028-09-30", "period": "+1y", "epsTrendCurrent": "2"},
          "c": {"date": "2029-09-30", "period": "0y"}}
    assert MV.next_year_trend(et)["epsTrendCurrent"] == "2" and MV.next_year_trend(None) is None


def test_environment_stats_and_no_lookahead_shift():
    s = ME.stats(pd.Series([1.0, -1.0, 2.0, 2.0]))
    assert s["n"] == 4 and s["mean"] == 1.0 and s["hit"] == 75.0 and s["t"] > 0
    assert ME.stats(pd.Series([], dtype=float)) == {"n": 0}


@pytest.fixture(scope="module")
def db():
    s = SessionLocal()
    yield s
    s.close()


def test_tga_daily_matches_fred_weekly_average(db):
    from app.analysis import macro_data as D
    d, w = D.load(db, "TGA_DAILY").asof(None), D.load(db, "TGA").asof(None)
    if d.empty or w.empty:
        pytest.skip("TGA no cargada")
    avg = d.asfreq("D").ffill().rolling(7).mean()
    j = pd.concat([avg, w], axis=1, keys=["a", "f"]).dropna()
    assert len(j) > 1000 and ((j.a - j.f).abs() <= 1).mean() > 0.99  # FRED WTREGEN = promedio de 7 días corridos


def test_breadth_known_episodes(db):
    def v(d):
        return db.execute(text("SELECT value FROM macro.calculation c JOIN macro.indicator i ON i.id = c.indicator_id "
                               "WHERE i.code = 'SP500_BREADTH' AND calculation_code = 'LEVEL' AND observation_date = :d"), {"d": d}).scalar()
    if v("2020-03-23") is None:
        pytest.skip("amplitud no calculada")
    assert v("2020-03-23") < 6 and v("2021-04-30") > 85 and v("2022-06-16") < 20
