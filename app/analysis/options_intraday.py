"""Lectura intradía de las cadenas de Yahoo (pasadas cada 15 min).

Estimación de agresor: entre dos pasadas, el volumen de un contrato que subió se atribuye a compra o venta según
dónde cayó el último precio operado dentro del bid/ask (más cerca del ask: compra; más cerca del bid: venta). Es
una aproximación: Yahoo entrega solo el último trade de cada contrato, no todos, y el bid/ask es el de la pasada
nueva. Sirve como señal de sesgo, no como dato de agresor real. Yahoo entrega las opciones con ~15 minutos de
retraso: una pasada de las 10:00 muestra el mercado de ~09:45, y la de la apertura trae casi todo sin bid/ask.
"""
from datetime import datetime

BUY, SELL, MID, UNK = "buy", "sell", "mid", "unk"
LEAN = 0.3  # posición del último precio en el spread: ≥ 1−LEAN compra, ≤ LEAN venta


def side(last, bid, ask, last_trade_at, prev_trade_at: datetime | None) -> str:
    """Lado estimado del volumen nuevo de un contrato entre dos pasadas. El trade es nuevo si es posterior al último
    trade de ese contrato en la pasada anterior (Yahoo entrega las opciones con ~15 min de retraso: no se compara con
    la hora de captura)."""
    if last is None or bid is None or ask is None or ask <= bid or ask <= 0:
        return UNK
    if last_trade_at is None or (prev_trade_at is not None and last_trade_at <= prev_trade_at):
        return UNK  # el último trade no es de este intervalo: no se sabe a qué precio se operó lo nuevo
    pos = (last - bid) / (ask - bid)
    if pos >= 1 - LEAN:
        return BUY
    if pos <= LEAN:
        return SELL
    return MID


def day_volume(rows: list[dict], day, tz) -> list[dict]:
    """Volumen del día de cada contrato. Yahoo deja en `volume` el de la sesión anterior mientras un contrato no opera: se
    cuenta solo si su último trade es de `day` (hora `tz`); si no, es 0. Devuelve copias; no modifica `rows`."""
    out = []
    for r in rows:
        lt = r["last_trade_at"]
        out.append({**r, "volume": (r["volume"] or 0) if (lt is not None and lt.astimezone(tz).date() == day) else 0})
    return out


def zone(t: str, strike: float, spot: float) -> list[str]:
    z = ["put" if t == "P" else "call"]
    if t == "P" and strike < 0.95 * spot:
        z.append("put_low")
    if t == "C" and strike > 1.05 * spot:
        z.append("call_high")
    return z


def flows(captures: list[dict]) -> dict:
    """`captures`: lista ordenada de {t, price, rows:[{type,strike,bid,ask,last,volume,open_interest,last_trade_at,iv}]}.
    Devuelve, por intervalo entre pasadas, los contratos nuevos por zona y lado, y el acumulado por strike."""
    intervals, per_strike = [], {}
    for prev, cur in zip(captures, captures[1:]):
        pv = {(r["type"], r["strike"]): r for r in prev["rows"]}
        acc: dict = {}
        for r in cur["rows"]:
            k = (r["type"], r["strike"])
            p = pv.get(k)
            inc = (r["volume"] or 0) - ((p["volume"] or 0) if p else 0)
            if inc <= 0:
                continue
            sd = side(r["last"], r["bid"], r["ask"], r["last_trade_at"], p["last_trade_at"] if p else None)
            for z in zone(r["type"], r["strike"], cur["price"]):
                acc.setdefault(z, {BUY: 0, SELL: 0, MID: 0, UNK: 0})[sd] += inc
            ps = per_strike.setdefault(k, {BUY: 0, SELL: 0, MID: 0, UNK: 0, "vol": 0})
            ps[sd] += inc
            ps["vol"] += inc
        intervals.append({"t": cur["t"], "zones": acc})
    return {"intervals": intervals, "per_strike": per_strike}
