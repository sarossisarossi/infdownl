import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.analysis.regression import (
    DEFAULT_BUY_THRESHOLD,
    DEFAULT_NOTIONAL,
    DEFAULT_SELL_THRESHOLD,
    DEFAULT_WINDOW,
    compute_regression_channel,
)
from app.db import get_db
from app.models import Price, Stock

router = APIRouter()


@router.get("/analysis/tickers", response_model=list[str])
def list_tickers(db: Session = Depends(get_db)):
    rows = db.query(Stock.nemo).join(Price).distinct().order_by(Stock.nemo).all()
    return [r[0] for r in rows]


@router.get("/analysis/regression")
def get_regression_channel(
    ticker: str,
    window: int = DEFAULT_WINDOW,
    buy_threshold: float = DEFAULT_BUY_THRESHOLD,
    sell_threshold: float = DEFAULT_SELL_THRESHOLD,
    notional: float = DEFAULT_NOTIONAL,
    db: Session = Depends(get_db),
):
    rows = (
        db.query(Price.business_date, Price.cierre)
        .join(Stock)
        .filter(Stock.nemo == ticker)
        .order_by(Price.business_date)
        .all()
    )
    if not rows:
        raise HTTPException(status_code=404, detail=f"no price history for ticker {ticker!r}")

    df = pd.DataFrame(rows, columns=["business_date", "cierre"])
    result = compute_regression_channel(df, window=window, buy_threshold=buy_threshold, sell_threshold=sell_threshold, notional=notional)

    return {
        "ticker": ticker,
        "window": window,
        "final_pnl": result.final_pnl,
        "points": [
            {
                "business_date": p.business_date.isoformat(),
                "cierre": p.cierre,
                "fitted": p.fitted,
                "upper_band": p.upper_band,
                "lower_band": p.lower_band,
                "return_annual": p.return_annual,
            }
            for p in result.points
        ],
        "trades": [
            {
                "business_date": t.business_date.isoformat(),
                "action": t.action,
                "price": t.price,
                "shares": t.shares,
            }
            for t in result.trades
        ],
    }
