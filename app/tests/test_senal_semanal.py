"""Análisis › Señal semanal: filas semanales del cálculo, retorno semanal ponderado por el monto de la semana
anterior, puntaje z sin mirar el futuro, probabilidades de persistencia y semana parcial. Las pruebas con base usan
la bolsa ficticia ZZTEST (fixture de test_analisis_monto); las de la señal, un panel armado a mano."""
from collections import namedtuple
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from app.analisis import monto_transado as mt
from app.analisis import senal_semanal as ss
from app.db import SessionLocal
from app.tests.test_analisis_monto import EX, _stock, db  # noqa: F401  (fixture)

MON = date(2024, 1, 1)  # lunes


def test_weekly_rows_from_sql(db):  # noqa: F811
    # lunes y viernes de la semana 1, miércoles de la semana 2
    _stock(db, "W", [(MON, 10.0, 10.0, 100.0), (MON + timedelta(days=4), 11.0, 11.0, 100.0),
                     (MON + timedelta(days=9), 12.0, 12.0, 50.0)])
    w = {r.semana: r for r in db.execute(mt._SQL, {"ex": EX, "codes": ["W"]}) if r.semana is not None}
    assert list(w) == ["2024-01-01", "2024-01-08"]
    a, b = w["2024-01-01"], w["2024-01-08"]
    assert a.monto == pytest.approx(10 * 100 + 11 * 100) and a.dias == 2 and float(a.adj_last) == 11.0
    assert str(a.ult) == "2024-01-05" and b.monto == pytest.approx(600) and float(b.adj_last) == 12.0


R = namedtuple("R", "code semana monto dias monto_limpio n_atipicos adj_last ult")


def test_aggregate_batch_returns():
    meta = {"A": ("Financiero", "X", "a"), "B": ("Financiero", "X", "b"), "C": ("Energía", "X", "c")}
    rows = [
        R("A", "2024-01-01", 100.0, 5, 100.0, 0, 10.0, "2024-01-05"),
        R("A", "2024-01-08", 50.0, 5, 50.0, 0, 11.0, "2024-01-12"),    # +10 %, peso 100
        R("B", "2024-01-01", 300.0, 5, 300.0, 0, 20.0, "2024-01-05"),
        R("B", "2024-01-08", 10.0, 5, 10.0, 0, 18.0, "2024-01-12"),    # −10 %, peso 300
        R("C", "2024-01-01", 10.0, 5, 10.0, 0, 5.0, "2024-01-05"),
        R("C", "2024-01-15", 10.0, 5, 10.0, 0, 6.0, "2024-01-19"),     # sin la semana anterior: sin retorno
        R("C", "2024-01-22", 10.0, 5, 10.0, 0, 60.0, "2024-01-26"),    # ×10: dato malo, sin retorno
    ]
    agg, top = ss.aggregate_batch(rows, meta)
    g = agg.set_index(["semana", "sector"])
    f = g.loc[("2024-01-08", "Financiero")]
    assert f["w"] == pytest.approx(400) and f["rw"] / f["w"] == pytest.approx((100 * 0.10 - 300 * 0.10) / 400)
    assert g.loc[("2024-01-15", "Energía"), "w"] == 0 and g.loc[("2024-01-22", "Energía"), "w"] == 0
    assert f["monto"] == 60 and f["n"] == 2
    assert set(top["code"]) == {"A", "B", "C"}


def _fake(monkeypatch, shares: dict[str, list[float]], start="2020-01-06", ult_last=None):
    """Panel semanal ficticio: participación de cada sector (en %), monto total 1.000 por semana."""
    n = len(next(iter(shares.values())))
    weeks = [(pd.Timestamp(start) + pd.Timedelta(weeks=i)).strftime("%Y-%m-%d") for i in range(n)]
    rows = []
    for s, v in shares.items():
        for i, wk in enumerate(weeks):
            ult = (pd.Timestamp(wk) + pd.Timedelta(days=4)).strftime("%Y-%m-%d")
            if i == n - 1 and ult_last:
                ult = ult_last
            rows.append({"semana": wk, "sector": s, "bolsa": "X", "monto": v[i] * 10, "monto_limpio": v[i] * 10,
                         "n": 1, "n_limpio": 1, "n_atipicos": 0, "dias": 5, "ult": ult,
                         "rw": v[i] * 10 * (0.01 if s == "A" else 0.0), "w": v[i] * 10})
    df = pd.DataFrame(rows)
    monkeypatch.setattr(ss, "load", lambda ex: df)
    return weeks


def test_senal_no_lookahead_and_counts(monkeypatch):
    rng = np.random.default_rng(1)
    a = list(30 + rng.normal(0, 1, 200))
    for i in (100, 101, 102, 150, 170, 171):  # semanas con participación muy alta (A), seguidas a veces
        a[i] = 40.0
    shares = {"A": a, "B": [100 - x for x in a]}
    weeks = _fake(monkeypatch, shares)
    r = ss.senal(EX, None, desde=weeks[0], corte=weeks[160], ventana=52, umbral=2.0)
    z_full = dict(zip(r["vista"]["semanas"], r["vista"]["z"]["A"]))
    # cambiar el futuro no cambia el z de una semana anterior
    a2 = a[:]
    a2[199] = 99.0
    _fake(monkeypatch, {"A": a2, "B": [100 - x for x in a2]})
    r2 = ss.senal(EX, None, desde=weeks[0], corte=weeks[160], ventana=52, umbral=2.0)
    assert dict(zip(r2["vista"]["semanas"], r2["vista"]["z"]["A"]))[weeks[150]] == z_full[weeks[150]]
    pa = next(p for p in r["persistencia"] if p["sector"] == "A")["alto"]
    # estimación: 100, 101, 102 y 150 son altas; siguen 100 -> 101 y 101 -> 102 (la 102 y la 150 no)
    est = pa["est"]
    assert est["n"] >= 4 and est["k"] >= 2 and est["p"] == pytest.approx(est["k"] / est["n"], abs=1e-4)
    assert est["lo"] <= est["p"] <= est["hi"]
    assert pa["prueba"]["n"] >= 2 and pa["prueba"]["k"] >= 1  # 170 -> 171
    assert r["parcial"] is None and r["ultima"] == weeks[-1]
    # el retorno en exceso de A es +1 % − el del mercado (A pondera ~30 %): positivo
    assert r["vista"]["exceso"]["A"][-1] > 0


def test_senal_partial_week(monkeypatch):
    rng = np.random.default_rng(2)
    a = list(30 + rng.normal(0, 1, 80))
    a[-1] = 45.0
    weeks = _fake(monkeypatch, {"A": a, "B": [100 - x for x in a]},
                  ult_last=None)
    last_monday = weeks[-1]
    _fake(monkeypatch, {"A": a, "B": [100 - x for x in a]}, ult_last=last_monday)  # solo el lunes
    r = ss.senal(EX, None, ventana=26, umbral=1.0)
    assert r["parcial"] == last_monday and r["ultima"] == weeks[-2]
    act = next(x for x in r["actual"] if x["sector"] == "A")
    assert act["z_parcial"] > 3 and act["share_parcial"] == pytest.approx(45.0)


def test_build_writes_weekly_and_top(db):  # noqa: F811
    days = [(MON + timedelta(days=i), 10.0 + i * 0.1, 10.0 + i * 0.1, 100.0) for i in range(0, 60) if
            (MON + timedelta(days=i)).weekday() < 5]
    _stock(db, "A", days)
    mt.build(SessionLocal, EX, log=lambda *_: None)
    assert ss.built(EX)
    t = ss.top(EX, None, "2024-01-08", None)
    assert t["rows"][0]["code"] == "A" and t["rows"][0]["ret"] == pytest.approx((11.1 / 10.4 - 1) * 100, abs=1e-3)
    assert next(e for e in mt.exchanges(SessionLocal()) if e["code"] == EX)["semanal"]


def test_small_sectors_left_out(monkeypatch):
    rng = np.random.default_rng(3)
    a = list(30 + rng.normal(0, 1, 120))
    tiny = [0.2 + abs(x) for x in rng.normal(0, 0.1, 120)]
    tiny[-1] = 5.0  # salto enorme de un sector chico: no es señal
    _fake(monkeypatch, {"A": a, "T": tiny, "B": [100 - x - y for x, y in zip(a, tiny)]})
    r = ss.senal(EX, None, ventana=26)
    t = next(x for x in r["actual"] if x["sector"] == "T")
    assert t["poco_peso"] and t["dir"] is None and t["z"] > 3
    assert "T" not in [p["sector"] for p in r["persistencia"]] and r["poco_peso"] == ["T"]
