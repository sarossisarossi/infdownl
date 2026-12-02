"""Pruebas de la descarga de precios de Yahoo a parquet (sin red: la descarga se inyecta)."""
import importlib.util
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from app.store.yahoo_prices import (
    COLUMNS,
    MapRow,
    YahooMapError,
    default_yahoo_ticker,
    extend_map,
    merge_frames,
    normalize_frame,
    overlap_matches,
    parquet_path,
    read_map,
    read_stored,
    update_ticker,
    write_map,
)

ROW = MapRow("CMPC", "CMPC.SN")
TODAY = date(2026, 1, 20)


def yf_frame(days, base=100.0, adj_factor=1.0, tz=True):
    """DataFrame con la forma que devuelve yfinance (índice fecha con zona horaria)."""
    idx = pd.DatetimeIndex([pd.Timestamp(d) for d in days])
    if tz:
        idx = idx.tz_localize("America/Santiago")
    n = len(days)
    close = [base + i for i in range(n)]
    return pd.DataFrame({
        "Open": close, "High": close, "Low": close, "Close": close,
        "Adj Close": [c * adj_factor for c in close], "Volume": [1000 + i for i in range(n)],
        "Dividends": [0.0] * n, "Stock Splits": [0.0] * n,
    }, index=idx)


def dates(start, n):
    return [start + timedelta(days=i) for i in range(n)]


# ------------------------------------------------------------------ conversión


@pytest.mark.parametrize("nemo,expected", [
    ("CMPC", "CMPC.SN"), ("cmpc", "CMPC.SN"), ("SM-CHILE_B", "SM-CHILE-B.SN"),
    ("SM-CHILE B", "SM-CHILE-B.SN"), ("ANDINA-A", "ANDINA-A.SN"),
])
def test_default_yahoo_ticker(nemo, expected):
    assert default_yahoo_ticker(nemo) == expected


def test_map_roundtrip_and_parsing(tmp_path):
    p = tmp_path / "m.csv"
    write_map(p, [MapRow("CMPC", "CMPC.SN"), MapRow("BCI-OSA", "BCI-OSA.SN", False, "osa")])
    rows = read_map(p)
    assert rows == [MapRow("BCI-OSA", "BCI-OSA.SN", False, "osa"), MapRow("CMPC", "CMPC.SN", True, "")]


def test_map_normalizes_nemo_and_uppercases_ticker(tmp_path):
    p = tmp_path / "m.csv"
    p.write_text("nemo,yahoo_ticker\nsm-chile b,sm-chile-b.sn\n", encoding="utf-8")
    assert read_map(p) == [MapRow("SM-CHILE_B", "SM-CHILE-B.SN", True, "")]


@pytest.mark.parametrize("content,msg", [
    ("nemo,yahoo_ticker\nA,A.SN\nA,B.SN\n", "repetido"),
    ("nemo,yahoo_ticker\nA,A.SN\nB,A.SN\n", "repetido"),
    ("nemo,yahoo_ticker\nA,\n", "obligatorios"),
    ("nemo,yahoo_ticker\nA,A SN\n", "no válidos"),
    ("nemo,foo\nA,B\n", "faltan columnas"),
])
def test_map_errors(tmp_path, content, msg):
    p = tmp_path / "m.csv"
    p.write_text(content, encoding="utf-8")
    with pytest.raises(YahooMapError, match=msg):
        read_map(p)


def test_map_missing_file(tmp_path):
    with pytest.raises(YahooMapError, match="init-map"):
        read_map(tmp_path / "no.csv")


def test_extend_map_keeps_manual_edits_and_flags_collisions():
    existing = [MapRow("CMPC", "CMPC-EDITADO.SN", True, "a mano")]
    rows, added = extend_map(existing, ["CMPC", "BCI", "BCI-OSA", "SM-CHILE B", "SM-CHILE_B"])
    by = {r.nemo: r for r in rows}
    assert by["CMPC"].yahoo_ticker == "CMPC-EDITADO.SN" and by["CMPC"].note == "a mano"
    assert by["BCI"] == MapRow("BCI", "BCI.SN")
    assert by["BCI-OSA"].enabled is False
    assert by["SM-CHILE_B"].yahoo_ticker == "SM-CHILE-B.SN"
    assert added == ["BCI", "BCI-OSA", "SM-CHILE_B"]  # 'SM-CHILE B' y 'SM-CHILE_B' son el mismo nemo
    assert extend_map(rows, ["BCI"])[1] == []


# ------------------------------------------------------------------ datos


def test_normalize_frame_schema_tz_and_types():
    df = normalize_frame(yf_frame(dates(date(2026, 1, 5), 3)), "CMPC", "CMPC.SN")
    assert list(df.columns) == COLUMNS + ["nemo", "yahoo_ticker"]
    assert list(df["date"]) == dates(date(2026, 1, 5), 3)
    assert df["volume"].dtype == "int64" and df["close"].dtype == "float64"
    assert set(df["nemo"]) == {"CMPC"}


def test_normalize_frame_empty_duplicates_and_missing_close():
    assert normalize_frame(pd.DataFrame(), "X", "X.SN").empty
    f = yf_frame(dates(date(2026, 1, 5), 3))
    f = pd.concat([f, f.iloc[[0]]])  # fecha repetida
    f.iloc[1, f.columns.get_loc("Close")] = float("nan")  # día sin cierre
    out = normalize_frame(f, "X", "X.SN")
    assert len(out) == 2 and out["date"].is_unique


def test_merge_prefers_fresh_and_sorts():
    a = normalize_frame(yf_frame(dates(date(2026, 1, 5), 3), base=100), "X", "X.SN")
    b = normalize_frame(yf_frame(dates(date(2026, 1, 7), 3), base=500), "X", "X.SN")
    m = merge_frames(a, b)
    assert list(m["date"]) == dates(date(2026, 1, 5), 5)
    assert m.loc[m["date"] == date(2026, 1, 7), "close"].iloc[0] == 500


def test_overlap_ignores_last_stored_day_but_detects_adjustment():
    a = normalize_frame(yf_frame(dates(date(2026, 1, 5), 5)), "X", "X.SN")
    fresh = a.copy().iloc[2:].reset_index(drop=True)
    assert overlap_matches(a, fresh)
    partial = fresh.copy()
    partial.loc[partial["date"] == max(a["date"]), "close"] = 999  # la última guardada era parcial
    assert overlap_matches(a, partial)
    adjusted = fresh.copy()
    adjusted["adj_close"] = adjusted["adj_close"] * 0.9  # dividendo nuevo: adj_close cambia hacia atrás
    assert not overlap_matches(a, adjusted)


# ------------------------------------------------------------------ actualización


class Fetcher:
    def __init__(self, frame_for):
        self.frame_for, self.calls = frame_for, []

    def __call__(self, ticker, start):
        self.calls.append((ticker, start))
        return self.frame_for(ticker, start)


def series(start, end, adj=1.0):
    """Precios deterministas: el valor de un día depende solo de su fecha."""
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    f = yf_frame(days)
    base = 100 + pd.Series([d.toordinal() % 50 for d in days], index=f.index)
    for c in ("Open", "High", "Low", "Close"):
        f[c] = base
    f["Adj Close"] = base * adj
    return f


def test_first_download_is_full_and_saves_parquet(tmp_path):
    fetch = Fetcher(lambda t, s: series(date(2025, 12, 1), date(2026, 1, 10)))
    r = update_ticker(ROW, tmp_path, fetch, today=TODAY)
    assert r.status == "ok" and r.mode == "full" and r.rows == 41
    assert fetch.calls == [("CMPC.SN", None)]
    df = read_stored(parquet_path(tmp_path, "CMPC"))
    assert len(df) == 41 and df["date"].is_unique
    assert not list(tmp_path.glob("*.tmp"))


def test_second_run_is_incremental_with_overlap(tmp_path):
    update_ticker(ROW, tmp_path, Fetcher(lambda t, s: series(date(2025, 12, 1), date(2026, 1, 10))), today=TODAY)
    fetch = Fetcher(lambda t, s: series(max(s, date(2025, 12, 1)), date(2026, 1, 19)))
    r = update_ticker(ROW, tmp_path, fetch, today=TODAY)
    assert r.status == "ok" and r.mode == "incremental"
    assert fetch.calls == [("CMPC.SN", date(2026, 1, 3))]  # última fecha guardada - 7 días
    df = read_stored(parquet_path(tmp_path, "CMPC"))
    assert len(df) == 50 and max(df["date"]) == date(2026, 1, 19) and df["date"].is_unique


def test_up_to_date_does_not_call_the_network(tmp_path):
    update_ticker(ROW, tmp_path, Fetcher(lambda t, s: series(date(2025, 12, 1), TODAY)), today=TODAY)
    fetch = Fetcher(lambda t, s: pytest.fail("no debe descargar"))
    r = update_ticker(ROW, tmp_path, fetch, today=TODAY)
    assert r.mode == "up_to_date" and r.status == "ok"


def test_adjustment_in_overlap_triggers_full_rebuild(tmp_path):
    update_ticker(ROW, tmp_path, Fetcher(lambda t, s: series(date(2025, 12, 1), date(2026, 1, 10))), today=TODAY)

    def frame(t, s):  # Yahoo ahora devuelve todo con adj_close distinto (dividendo nuevo)
        return series(s or date(2025, 12, 1), date(2026, 1, 19), adj=0.9)

    fetch = Fetcher(frame)
    r = update_ticker(ROW, tmp_path, fetch, today=TODAY)
    assert r.mode == "full" and "ajuste" in r.detail
    assert len(fetch.calls) == 2 and fetch.calls[1][1] is None
    df = read_stored(parquet_path(tmp_path, "CMPC"))
    assert (df["adj_close"] / df["close"]).round(6).eq(0.9).all()  # todo el historial con el ajuste nuevo


def test_no_data_and_errors_do_not_write_files(tmp_path):
    r = update_ticker(ROW, tmp_path, Fetcher(lambda t, s: pd.DataFrame()), today=TODAY)
    assert r.status == "no_data" and not parquet_path(tmp_path, "CMPC").exists()

    def boom(t, s):
        raise RuntimeError("429 Too Many Requests")

    r = update_ticker(ROW, tmp_path, boom, today=TODAY)
    assert r.status == "error" and "429" in r.detail and not parquet_path(tmp_path, "CMPC").exists()


def test_error_keeps_existing_file_untouched(tmp_path):
    update_ticker(ROW, tmp_path, Fetcher(lambda t, s: series(date(2025, 12, 1), date(2026, 1, 10))), today=TODAY)
    p = parquet_path(tmp_path, "CMPC")
    before = p.read_bytes()

    def boom(t, s):
        raise RuntimeError("sin red")

    assert update_ticker(ROW, tmp_path, boom, today=TODAY).status == "error"
    assert p.read_bytes() == before


def test_corrupt_parquet_is_rebuilt(tmp_path):
    p = parquet_path(tmp_path, "CMPC")
    p.write_bytes(b"no es parquet")
    r = update_ticker(ROW, tmp_path, Fetcher(lambda t, s: series(date(2025, 12, 1), date(2026, 1, 10))), today=TODAY)
    assert r.status == "ok" and r.mode == "full" and "ilegible" in r.detail
    assert len(read_stored(p)) == 41


def test_full_flag_ignores_stored_file(tmp_path):
    update_ticker(ROW, tmp_path, Fetcher(lambda t, s: series(date(2025, 12, 1), date(2026, 1, 10))), today=TODAY)
    fetch = Fetcher(lambda t, s: series(date(2025, 11, 1), date(2026, 1, 10)))
    r = update_ticker(ROW, tmp_path, fetch, full=True, today=TODAY)
    assert r.mode == "full" and r.rows == 71 and fetch.calls == [("CMPC.SN", None)]


def test_parquet_path_is_safe():
    assert parquet_path(Path("/x"), "SM-CHILE_B").name == "SM-CHILE_B.parquet"
    assert parquet_path(Path("/x"), "A/B").name == "A_B.parquet"


# ------------------------------------------------------------------ script


def _load_script():
    spec = importlib.util.spec_from_file_location("yahoo_script", Path(__file__).resolve().parents[2] / "scripts" / "yahoo_prices.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_script_download_and_status_and_unknown_ticker(tmp_path, monkeypatch, capsys):
    mod = _load_script()
    m = tmp_path / "map.csv"
    write_map(m, [MapRow("CMPC", "CMPC.SN"), MapRow("BCI-OSA", "BCI-OSA.SN", False, "osa")])
    monkeypatch.setattr(mod, "_yfinance_fetch", lambda t, s: series(date(2025, 12, 1), date(2026, 1, 10)))
    args = ["--map", str(m), "--out", str(tmp_path / "out")]
    assert mod.main(args + ["download", "--sleep", "0"]) == 0  # el deshabilitado no se baja
    assert parquet_path(tmp_path / "out", "CMPC").exists()
    assert not parquet_path(tmp_path / "out", "BCI-OSA").exists()
    assert (tmp_path / "out" / "_status.csv").exists()
    assert mod.main(args + ["status"]) == 0
    assert "CMPC" in capsys.readouterr().out
    assert mod.main(args + ["download", "--tickers", "NOEXISTE"]) == 2
    assert mod.main(["--map", str(tmp_path / "nada.csv"), "download"]) == 2
