"""Walk-forward rolling-linear-regression price channel + buy/sell signal.

Port of datappl's regresiones.py: same windowing/threshold mechanics (fit an
OLS line on the trailing `window` trading days, project it forward one day at
a time, refit whenever the actual price breaks outside the fitted line's own
historical residual band), minus the per-frame PNG/MP4 rendering -- replaced
here by one JSON time series that feeds the Analysis tab's chart instead of a
stitched-together video.
"""

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

DEFAULT_WINDOW = 20
DEFAULT_BUY_THRESHOLD = 0.10
DEFAULT_SELL_THRESHOLD = 0.07
DEFAULT_NOTIONAL = 10_000_000.0


@dataclass
class ChannelPoint:
    business_date: date
    cierre: float
    fitted: float | None
    upper_band: float | None
    lower_band: float | None
    return_annual: float | None


@dataclass
class Trade:
    business_date: date
    action: str  # "buy" | "sell"
    price: float
    shares: float


@dataclass
class RegressionChannelResult:
    points: list[ChannelPoint]
    trades: list[Trade]
    final_pnl: float


def _fit_line(x: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    slope, intercept = np.polyfit(x, y, 1)
    return float(slope), float(intercept)


def compute_regression_channel(
    df: pd.DataFrame,
    window: int = DEFAULT_WINDOW,
    buy_threshold: float = DEFAULT_BUY_THRESHOLD,
    sell_threshold: float = DEFAULT_SELL_THRESHOLD,
    notional: float = DEFAULT_NOTIONAL,
) -> RegressionChannelResult:
    """df must have columns ['business_date', 'cierre'] for a single stock,
    sorted ascending by business_date. Gaps in calendar dates (holidays,
    no-trade days) are fine -- only trading-day sequence position is used as
    the regression's X axis, not the calendar date itself.
    """
    df = df.dropna(subset=["cierre"]).reset_index(drop=True)
    n = len(df)
    if n < window + 1:
        return RegressionChannelResult(points=[], trades=[], final_pnl=0.0)

    x_all = np.arange(n, dtype=float)
    y_all = df["cierre"].to_numpy(dtype=float)
    dates = df["business_date"].tolist()

    def fit_window(end_idx: int) -> tuple[float, float, float, float, float]:
        """Fit on the `window` points ending at end_idx (inclusive).
        Returns (slope, intercept, residual_min, residual_max, return_annual)."""
        start_idx = end_idx - window + 1
        xw = x_all[start_idx : end_idx + 1]
        yw = y_all[start_idx : end_idx + 1]
        slope, intercept = _fit_line(xw, yw)
        residuals = yw - (slope * xw + intercept)
        price_at_window_start = yw[0]
        return_7d = (7 * slope + price_at_window_start) / price_at_window_start - 1
        return_annual = (1 + return_7d) ** 52 - 1
        return slope, intercept, float(residuals.min()), float(residuals.max()), float(return_annual)

    slope, intercept, residual_min, residual_max, return_annual = fit_window(window - 1)

    points: list[ChannelPoint] = [ChannelPoint(dates[i], float(y_all[i]), None, None, None, None) for i in range(window)]

    trades: list[Trade] = []
    status = 0  # 0 = flat, 1 = long
    shares = 0.0
    pnl = 0.0

    for i in range(window, n):
        fitted = slope * x_all[i] + intercept
        upper = fitted + residual_max
        lower = fitted + residual_min
        actual = y_all[i]

        if return_annual > buy_threshold and status == 0 and lower < actual < fitted:
            status = 1
            shares = notional / actual
            trades.append(Trade(dates[i], "buy", float(actual), float(shares)))
        elif status == 1 and (return_annual < sell_threshold or actual < lower):
            pnl += shares * actual - notional
            status = 0
            trades.append(Trade(dates[i], "sell", float(actual), float(shares)))
            shares = 0.0

        points.append(ChannelPoint(dates[i], float(actual), float(fitted), float(upper), float(lower), float(return_annual)))

        if actual > upper or actual < lower:
            slope, intercept, residual_min, residual_max, return_annual = fit_window(i)

    return RegressionChannelResult(points=points, trades=trades, final_pnl=pnl)
