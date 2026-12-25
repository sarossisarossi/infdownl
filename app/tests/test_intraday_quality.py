"""Intradía › Calidad: detección de saltos (sin base: la función detect es pura)."""
from datetime import date, datetime, timezone

import pandas as pd

from app.ingest import intraday_quality as Q


def _bars(prices, start="2026-03-10 14:00", vols=None):
    t0 = int(pd.Timestamp(start, tz="UTC").timestamp())
    return pd.DataFrame({"ts": [t0 + 60 * i for i in range(len(prices))], "open": prices, "high": prices, "low": prices,
                         "close": prices, "volume": vols or [100] * len(prices)})


EOD = {date(2026, 3, 10): 100.0}


def test_quiet_series_has_no_jumps():
    assert Q.detect(_bars([100.0 + 0.01 * i for i in range(30)]), EOD).empty


def test_spike_that_reverts_far_from_eod_is_off_scale_and_rebound_not_repeated():
    p = [100.0] * 10 + [30.0] + [100.0] * 10
    f = Q.detect(_bars(p), EOD)
    assert list(f["kind"]) == ["fuera_de_escala"] and len(f) == 1
    assert f.iloc[0]["price"] == 30.0 and f.iloc[0]["price_prev"] == 100.0


def test_moderate_spike_that_reverts_is_pico():
    p = [100.0] * 10 + [108.0] + [100.0] * 10
    f = Q.detect(_bars(p), EOD)
    assert list(f["kind"]) == ["pico"]


def test_level_shift_is_salto_nivel_and_session_is_labeled():
    p = [100.0] * 10 + [110.0] * 10  
    f = Q.detect(_bars(p, start="2026-03-10 12:00"), EOD)  # 12:10 UTC = 8:10 ET (verano) → premercado
    assert list(f["kind"]) == ["salto_nivel"] and list(f["session"]) == ["pre"]
    g = Q.detect(_bars(p, start="2026-03-10 17:30"), EOD)  # 13:30 ET → regular
    assert list(g["session"]) == ["regular"]


def test_gap_between_days_or_big_time_gap_is_not_a_jump():
    a = _bars([100.0] * 5, start="2026-03-10 19:55")
    b = _bars([120.0] * 5, start="2026-03-11 14:30")
    assert Q.detect(pd.concat([a, b], ignore_index=True), {}).empty
    c = _bars([100.0] * 5)
    d = _bars([120.0] * 5, start="2026-03-10 15:00")  # hueco de más de 5 min en el mismo día
    assert Q.detect(pd.concat([c, d], ignore_index=True), {}).empty
