"""Análisis › Monto transado: deshacer el ajuste de splits del volumen, no confundir dividendos grandes con
splits, agregación por sector y participación. Las pruebas con base usan una bolsa ficticia (ZZTEST) y solo
tocan sus propias filas; los archivos van a un directorio temporal."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.analisis import monto_transado as mt
from app.db import SessionLocal
from app.models import EodhdEodDownload, EodhdEodPrice, EodhdExchange, EodhdSymbol

EX = "ZZTEST"
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def db(tmp_path, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "analysis_dir", tmp_path)
    mt._cache.clear()
    s = SessionLocal()

    def clean():
        for M in (EodhdEodPrice, EodhdEodDownload, EodhdSymbol):
            s.query(M).filter(M.exchange_code == EX).delete(synchronize_session=False)
        s.query(EodhdExchange).filter(EodhdExchange.code == EX).delete(synchronize_session=False)
        s.commit()

    clean()
    s.add(EodhdExchange(code=EX, name="Prueba", currency="CLP", first_seen_at=NOW, last_seen_at=NOW))
    s.commit()
    try:
        yield s
    finally:
        clean()
        s.close()


def _stock(db, code, days, kind="Common Stock", sub="ZZ"):
    """days: [(fecha, close, adjusted_close, volume)]; open = high = low = close."""
    db.add(EodhdSymbol(exchange_code=EX, code=code, name=code, type=kind, exchange=sub, delisted=False,
                       first_seen_at=NOW, last_seen_at=NOW))
    for d, c, a, v in days:
        db.add(EodhdEodPrice(exchange_code=EX, code=code, date=d, open=c, high=c, low=c, close=c,
                             adjusted_close=a, volume=v, fetched_at=NOW))
    db.add(EodhdEodDownload(exchange_code=EX, code=code, fetched_at=NOW, ok_at=NOW, n_rows=len(days)))
    db.commit()


def _months(db, code):
    return {r.mes: (r.monto, r.dias) for r in db.execute(mt._SQL, {"ex": EX, "codes": [code]}) if r.semana is None}


D = date(2020, 8, 27)


def test_split_volume_is_unadjusted(db):
    # split 4:1 el 31-ago: EODHD da el volumen de antes ya ×4 (en acciones de hoy) y el precio sin ajustar
    _stock(db, "SPL", [(D, 500.0, 125.0, 400.0), (D + timedelta(days=5), 125.0, 125.0, 100.0)])  # 1-sep
    m = _months(db, "SPL")
    assert m["2020-08"] == (pytest.approx(500 * 100), 1)  # 400 / 4 = 100 acciones reales × 500
    assert m["2020-09"] == (pytest.approx(125 * 100), 1)


def test_reverse_split_and_big_dividend(db):
    # agrupación 1 por 4.500 (ITAUCL 2023): volumen de antes viene ÷4.500
    _stock(db, "REV", [(D, 2.0, 9000.0, 100.0), (D + timedelta(days=1), 9000.0, 9000.0, 100.0)])
    assert _months(db, "REV")["2020-08"][0] == pytest.approx(2.0 * 100 * 4500 + 9000.0 * 100)
    # misma agrupación con el volumen BRUTO (SOS): el volumen cae 1/4.500 ese día, no se toca
    _stock(db, "RAW", [(D, 2.0, 9000.0, 450000.0), (D + timedelta(days=1), 9000.0, 9000.0, 100.0)])
    assert _months(db, "RAW")["2020-08"][0] == pytest.approx(2.0 * 450000 + 9000.0 * 100)
    # días con el relleno 999999.9999 de EODHD: fuera
    _stock(db, "PAD", [(D, 999999.9999, 999999.9999, 5.0), (D + timedelta(days=1), 10.0, 10.0, 5.0)])
    assert _months(db, "PAD")["2020-08"] == (pytest.approx(50.0), 1)
    # dividendo de 30 % (VAPORES): salto ×1,38 en adjusted/close, no es split; el volumen no se toca
    _stock(db, "DIV", [(D, 100.0, 72.0, 10.0), (D + timedelta(days=1), 70.0, 70.0, 10.0)])
    assert _months(db, "DIV")["2020-08"][0] == pytest.approx(100 * 10 + 70 * 10)
    # 3:2 exacto sí es split
    _stock(db, "TRE", [(D, 150.0, 100.0, 30.0), (D + timedelta(days=1), 100.0, 100.0, 30.0)])
    assert _months(db, "TRE")["2020-08"][0] == pytest.approx(150 * 20 + 100 * 30)


def test_atypical_day_kept_apart(db):
    days = [(date(2021, 1, 1) + timedelta(days=i), 10.0, 10.0, 100.0) for i in range(30)]
    days[15] = (days[15][0], 10.0, 10.0, 100.0 * 1000)  # un día con 1.000 veces el volumen normal
    _stock(db, "ATI", days)
    r = {x.mes: x for x in db.execute(mt._SQL, {"ex": EX, "codes": ["ATI"]}) if x.semana is None}
    _, _, _, monto, dias, max_dia, limpio, n_at, _, _ = r["2021-01"]
    assert (dias, n_at) == (30, 1) and max_dia == pytest.approx(1_000_000)
    assert monto == pytest.approx(1_000_000 + 29 * 1000) and limpio == pytest.approx(29 * 1000)


def test_build_resumen_top_and_filters(db):
    _stock(db, "A", [(date(2024, 1, 2), 10.0, 10.0, 100.0), (date(2025, 1, 2), 10.0, 10.0, 300.0)], sub="BIG")
    _stock(db, "B", [(date(2024, 1, 2), 10.0, 10.0, 300.0), (date(2025, 1, 2), 10.0, 10.0, 100.0)], sub="OTC")
    _stock(db, "E", [(date(2024, 1, 2), 10.0, 10.0, 999.0)], kind="ETF")  # no es acción: fuera
    stamp = mt.build(SessionLocal, EX, log=lambda *_: None)
    assert stamp["n_codes"] == 2 and mt.file_status(EX)["built"]
    r = mt.resumen(EX, None, "anual")
    assert r["periodos"] == ["2024", "2025"] and r["sectores"] == [mt.SIN_SECTOR]  # sin fundamentales
    assert r["total"] == [4000.0, 4000.0] and r["share"][mt.SIN_SECTOR] == [100.0, 100.0]
    assert r["dias"] == [1, 1] and r["diario"] == [4000.0, 4000.0]
    r = mt.resumen(EX, ["BIG"], "mensual")
    assert r["periodos"] == ["2024-01", "2025-01"] and r["total"] == [1000.0, 3000.0]
    t = mt.top(EX, None, "2024", None)
    assert [x["code"] for x in t["rows"]] == ["B", "A"] and t["rows"][0]["share_total"] == pytest.approx(75.0)
    csv_txt = mt.csv_export(EX, None, "anual", None, None)
    assert csv_txt.splitlines()[1].startswith(f"2024;{mt.SIN_SECTOR};4000,000000;100,000000;0,000000;2;")
    assert {b["bolsa"]: b["share"] for b in mt.bolsas(EX)} == {"BIG": 0.5, "OTC": 0.5}


def test_sector_label():
    assert mt.sector_label("Financials", None) == "Financiero"
    assert mt.sector_label(None, "Healthcare") == "Salud"  # sin GICS: se traduce el sector de EODHD
    assert mt.sector_label(None, "Other") == mt.SIN_SECTOR
    assert mt.sector_label(None, None) == mt.SIN_SECTOR
