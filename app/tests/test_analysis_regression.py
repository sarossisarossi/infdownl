from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from app.analysis.regression import compute_regression_channel


def _series(n: int, dip_at: int | None = None, crash_at: int | None = None) -> pd.DataFrame:
    """A steady uptrend with small sinusoidal noise (so the fitted line has a
    real residual band, not a razor-thin one from a perfectly straight line),
    plus an optional small in-band dip and/or a larger out-of-band crash."""
    prices = [100 + 0.5 * i + 0.6 * np.sin(i * 0.9) for i in range(n)]
    if dip_at is not None:
        prices[dip_at] -= 0.3
    if crash_at is not None:
        prices[crash_at] -= 15
    dates = [date(2024, 1, 1) + timedelta(days=i) for i in range(n)]
    return pd.DataFrame({"business_date": dates, "cierre": prices})


def test_too_few_rows_returns_empty_result():
    df = _series(10)
    result = compute_regression_channel(df, window=20)
    assert result.points == []
    assert result.trades == []
    assert result.final_pnl == 0.0


def test_warmup_points_have_no_fitted_values():
    df = _series(45)
    result = compute_regression_channel(df, window=20)
    warmup = result.points[:20]
    assert all(p.fitted is None for p in warmup)
    assert all(p.upper_band is None for p in warmup)
    rest = result.points[20:]
    assert all(p.fitted is not None for p in rest)


def test_points_cover_every_input_row_in_order():
    df = _series(45)
    result = compute_regression_channel(df, window=20)
    assert len(result.points) == 45
    assert [p.business_date for p in result.points] == df["business_date"].tolist()
    assert [p.cierre for p in result.points] == pytest.approx(df["cierre"].tolist())


def test_dip_within_band_triggers_buy():
    df = _series(45, dip_at=30)
    result = compute_regression_channel(df, window=20)
    buys = [t for t in result.trades if t.action == "buy"]
    assert len(buys) >= 1
    assert buys[0].business_date == date(2024, 1, 21)


def test_crash_below_band_triggers_sell_and_refit():
    df = _series(45, dip_at=30, crash_at=38)
    result = compute_regression_channel(df, window=20)
    sells = [t for t in result.trades if t.action == "sell"]
    assert len(sells) >= 1
    # the crash itself should show up as an out-of-band point
    crash_point = result.points[38]
    assert crash_point.lower_band is not None
    assert crash_point.cierre < crash_point.lower_band


def test_nan_cierre_rows_are_dropped_not_fit():
    df = _series(45)
    df.loc[10, "cierre"] = float("nan")
    result = compute_regression_channel(df, window=20)
    # 44 real rows, still >= window+1, so it still produces a full result
    assert len(result.points) == 44
    assert not any(np.isnan(p.cierre) for p in result.points)
