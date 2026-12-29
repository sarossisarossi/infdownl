from datetime import date, datetime, timezone

from app.ingest import options_probe as P


def _r(c, t, oi, vol, exp=date(2027, 1, 22)):
    return {"contract": c, "type": t, "expiration": exp, "open_interest": oi, "volume": vol, "strike": 100.0, "bid": 1.0,
            "ask": 1.1, "last": 1.05, "iv": 0.2, "last_trade_at": None}


def test_aggregate_totals_and_hash_changes_with_oi():
    at = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)
    a = P.aggregate([_r("a", "C", 10, 1), _r("b", "P", 20, 2), _r("c", "P", 5, None, date(2027, 2, 19))], 100.0, "SPY", at)
    assert [x["expiration"] for x in a] == [date(2027, 1, 22), date(2027, 2, 19)]
    assert a[0]["oi_calls"] == 10 and a[0]["oi_puts"] == 20 and a[0]["vol_puts"] == 2 and a[0]["n_contracts"] == 2
    b = P.aggregate([_r("a", "C", 11, 1), _r("b", "P", 20, 2)], 100.0, "SPY", at)
    assert b[0]["oi_hash"] != a[0]["oi_hash"]
    assert P.aggregate([_r("b", "P", 20, 2), _r("a", "C", 10, 1)], 100.0, "SPY", at)[0]["oi_hash"] == a[0]["oi_hash"]


def test_run_probe_isolates_failures_and_skips_non_sessions():
    class Db:
        def __init__(self): self.n = 0
        def add(self, o): o.id = 1
        def flush(self): pass
        def execute(self, *a, **k): self.n += 1
        def commit(self): pass
        def rollback(self): pass
    def fetch(s):
        if s == "XLB":
            raise RuntimeError("x")
        return 1.0, [_r("a", "C", 1, 1)]
    mon = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)
    r = P.run_probe(Db(), ["SPY", "XLB", "XLE"], fetch, mon)
    assert r["saved"] == ["SPY", "XLE"] and r["failed"] == ["XLB"]
    sat = datetime(2026, 12, 26, 15, 0, tzinfo=timezone.utc)
    assert P.run_probe(Db(), ["SPY"], fetch, sat)["skipped"]


def test_market_window_and_full_chain_only_when_open():
    mon_open = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)   # 10:00 NY
    mon_night = datetime(2026, 12, 29, 1, 0, tzinfo=timezone.utc)   # 20:00 NY
    early_after = datetime(2026, 12, 24, 19, 0, tzinfo=timezone.utc)  # 14:00 NY, cierre anticipado a las 13:00
    assert P.in_market_window(mon_open) and not P.in_market_window(mon_night) and not P.in_market_window(early_after)
    assert not P.in_market_window(datetime(2026, 12, 26, 15, 0, tzinfo=timezone.utc))  # sábado
