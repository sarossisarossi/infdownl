from datetime import datetime, timedelta, timezone

from app.analysis import options_intraday as I

T0 = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)


def cap(t, price, rows):
    return {"t": t, "price": price, "rows": rows}


def row(t, k, vol, last, bid=1.0, ask=2.0, lt=None):
    return {"type": t, "strike": k, "bid": bid, "ask": ask, "last": last, "volume": vol, "open_interest": 0,
            "last_trade_at": lt, "iv": 0.2}


def test_side_by_position_in_spread():
    prev = T0 - timedelta(minutes=20)  # último trade del contrato en la pasada anterior
    ok = T0 - timedelta(minutes=10)    # posterior: nuevo (aunque sea anterior a la hora de captura, por el retraso de Yahoo)
    assert I.side(1.9, 1.0, 2.0, ok, prev) == I.BUY
    assert I.side(1.1, 1.0, 2.0, ok, prev) == I.SELL
    assert I.side(1.5, 1.0, 2.0, ok, prev) == I.MID
    assert I.side(1.9, 1.0, 2.0, prev, prev) == I.UNK  # el mismo trade de antes: no es de este intervalo
    assert I.side(1.9, 1.0, 2.0, ok, None) == I.BUY    # sin trade previo
    assert I.side(None, 1.0, 2.0, ok, prev) == I.UNK
    assert I.side(1.5, 2.0, 2.0, ok, prev) == I.UNK


def test_flows_zones_and_only_positive_increments():
    t1, t2 = T0 + timedelta(minutes=15), T0 + timedelta(minutes=30)
    ok = T0 + timedelta(minutes=10)
    a = cap(T0, 100.0, [row("P", 90.0, 10, 1.5), row("C", 100.0, 5, 1.5)])
    b = cap(t1, 100.0, [row("P", 90.0, 30, 1.9, lt=ok), row("C", 100.0, 5, 1.5)])      # +20 puts bajo 95 %, compra
    c = cap(t2, 100.0, [row("P", 90.0, 25, 1.9, lt=ok), row("C", 100.0, 5, 1.5)])      # baja el volumen: se ignora
    f = I.flows([a, b, c])
    z0 = f["intervals"][0]["zones"]
    assert z0["put"][I.BUY] == 20 and z0["put_low"][I.BUY] == 20 and "call" not in z0
    assert f["intervals"][1]["zones"] == {}
    assert f["per_strike"][("P", 90.0)]["vol"] == 20


def test_day_volume_ignores_previous_session():
    from datetime import date
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    today = datetime(2026, 12, 29, 15, 0, tzinfo=timezone.utc)
    old = datetime(2026, 12, 28, 21, 0, tzinfo=timezone.utc)
    rows = [row("C", 100.0, 7, 1.5, lt=today), row("P", 100.0, 9, 1.5, lt=old), row("P", 101.0, 4, 1.5, lt=None)]
    out = I.day_volume(rows, date(2026, 12, 29), ny)
    assert [r["volume"] for r in out] == [7, 0, 0] and rows[1]["volume"] == 9  # copia: no toca el original
