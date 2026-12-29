"""Opciones › Intradía: pasadas de 15 minutos de las cadenas de Yahoo (30 días rodantes)."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.analysis import options_intraday as I
from app.api.options_radar import _clean
from app.db import get_db
from app.ingest import options_yahoo as O

router = APIRouter(prefix="/options/intraday", tags=["options-intraday"])
NYTZ = "America/New_York"


@router.get("/days")
def days(db: Session = Depends(get_db)) -> dict:
    rows = db.execute(text(
        f"SELECT (captured_at AT TIME ZONE '{NYTZ}')::date AS d, symbol, count(*) AS n, "
        f"min(captured_at AT TIME ZONE '{NYTZ}') AS first, max(captured_at AT TIME ZONE '{NYTZ}') AS last "
        "FROM option_intraday_snapshot GROUP BY 1, 2 ORDER BY 1 DESC, 2")).all()
    out: dict = {}
    for d, s, n, a, b in rows:
        x = out.setdefault(d.isoformat(), {"day": d, "symbols": {}, "first": a.strftime("%H:%M"), "last": b.strftime("%H:%M")})
        x["symbols"][s] = n
        x["first"], x["last"] = min(x["first"], a.strftime("%H:%M")), max(x["last"], b.strftime("%H:%M"))
    return _clean({"days": list(out.values()), "symbols": O.SYMBOLS, "names": O.NAMES})


def _load(db: Session, symbol: str, day: date, expiration: date | None) -> list[dict]:
    snaps = db.execute(text(
        f"SELECT id, captured_at, underlying_price FROM option_intraday_snapshot WHERE symbol = :s AND "
        f"(captured_at AT TIME ZONE '{NYTZ}')::date = :d ORDER BY captured_at"), {"s": symbol, "d": day}).all()
    caps = {i: {"t": t, "price": p, "rows": []} for i, t, p in snaps}
    if not caps:
        return []
    sql = ("SELECT snapshot_id, expiration, type, strike, bid, ask, last, iv, volume, open_interest, last_trade_at "
           "FROM option_intraday_quote WHERE snapshot_id = ANY(:ids)" + (" AND expiration = :e" if expiration else ""))
    for r in db.execute(text(sql), {"ids": list(caps), **({"e": expiration} if expiration else {})}).mappings():
        caps[r["snapshot_id"]]["rows"].append(dict(r))
    return list(caps.values())


@router.get("/day")
def day_view(symbol: str, day: date, expiration: str | None = None, db: Session = Depends(get_db)) -> dict:
    """Evolución de un día para un vencimiento (o `all`): precio, volumen acumulado, OI, IV ATM, flujo estimado."""
    exps = [r[0] for r in db.execute(text(
        f"SELECT DISTINCT q.expiration FROM option_intraday_quote q JOIN option_intraday_snapshot s ON s.id = q.snapshot_id "
        f"WHERE s.symbol = :s AND (s.captured_at AT TIME ZONE '{NYTZ}')::date = :d ORDER BY 1"), {"s": symbol, "d": day})]
    if not exps:
        raise HTTPException(404, "No hay pasadas intradía de ese símbolo y día.")
    scope_all = expiration == "all"
    if expiration and not scope_all:
        e = date.fromisoformat(expiration)
    else:
        c = [(abs((x - day).days - 30), x) for x in exps if (x - day).days >= 14]
        e = min(c)[1] if c else exps[0]
    caps = _load(db, symbol, day, None if scope_all else e)
    for c in caps:  # Yahoo deja el volumen de ayer en los contratos que aún no operan hoy
        c["rows"] = I.day_volume(c["rows"], day, O.NY)
    stale = [c["t"].astimezone(O.NY).strftime("%H:%M") for c in caps if not any(r["volume"] for r in c["rows"])]
    out = []
    for c in caps:
        rows, price = c["rows"], c["price"]
        vc = sum(r["volume"] or 0 for r in rows if r["type"] == "C")
        vp = sum(r["volume"] or 0 for r in rows if r["type"] == "P")
        oc = sum(r["open_interest"] or 0 for r in rows if r["type"] == "C")
        op = sum(r["open_interest"] or 0 for r in rows if r["type"] == "P")
        iv = None
        if not scope_all and rows and price:
            k = min({r["strike"] for r in rows}, key=lambda x: abs(x - price))
            ivs = [r["iv"] for r in rows if r["strike"] == k and r["iv"] and r["iv"] > 0.01]
            iv = sum(ivs) / len(ivs) if ivs else None
        out.append({"t": c["t"], "hhmm": c["t"].astimezone(O.NY).strftime("%H:%M"), "price": price, "vol_call": vc, "vol_put": vp,
                    "oi_call": oc, "oi_put": op, "atm_iv": iv})
    # El volumen de la primera pasada válida es el acumulado desde la apertura: se parte de una base en cero.
    base = [{"t": caps[0]["t"] - timedelta(minutes=15), "price": caps[0]["price"], "rows": []}] if caps else []
    f = I.flows(base + caps)
    tot = {z: {s: 0 for s in (I.BUY, I.SELL, I.MID, I.UNK)} for z in ("put", "call", "put_low", "call_high")}
    for it in f["intervals"]:
        for z, v in it["zones"].items():
            for s, n in v.items():
                tot[z][s] += n
    price_end = caps[-1]["price"] if caps else None
    strikes = []
    for (t, k), v in sorted(f["per_strike"].items(), key=lambda kv: -kv[1]["vol"])[:15]:
        last = next((r for r in caps[-1]["rows"] if r["type"] == t and r["strike"] == k), None)
        strikes.append({"type": t, "strike": k, **v, "oi": last and last["open_interest"], "otm_pct": (k / price_end - 1) if price_end else None})
    return _clean({"symbol": symbol, "day": day, "expiration": "all" if scope_all else e, "expirations": exps, "captures": out,
                   "stale_passes": stale,
                   "intervals": [{"hhmm": i["t"].astimezone(O.NY).strftime("%H:%M"), "zones": i["zones"]} for i in f["intervals"]],
                   "totals": tot, "strikes": strikes})
