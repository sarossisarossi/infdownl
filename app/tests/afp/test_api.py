"""Pestañas AFP: job de consolidación y endpoints /api/afp/* sobre un árbol chistAFP* sintético."""
from __future__ import annotations

import csv
import io

from fastapi.testclient import TestClient

from app.afp import service
from app.config import get_settings
from app.jobs import pipelines
from app.main import app


class FakeCtx:
    def __init__(self):
        self.lines: list[str] = []
        self.progress: tuple[int, int] | None = None

    def log(self, msg: str) -> None:
        self.lines.append(msg)

    def set_progress(self, current: int, total: int) -> None:
        self.progress = (current, total)


def _consolidate(monkeypatch, root, **kw) -> FakeCtx:
    monkeypatch.setattr(get_settings(), "afp_root", root)
    ctx = FakeCtx()
    pipelines.afp_consolidate(ctx, **kw)
    return ctx


def test_job_consolidates_then_is_up_to_date(source_tree, expected_total_rows, monkeypatch):
    ctx = _consolidate(monkeypatch, source_tree)
    _, output = service.paths()
    assert output == source_tree / "output" / "consolidado_afp.parquet" and output.exists()
    assert f"total de filas en el parquet: {expected_total_rows:,}" in ctx.lines
    assert ctx.progress is not None and ctx.progress[0] == ctx.progress[1] > 0

    st = service.status()
    assert st["pending"] == 0 and st["parquet"]["rows"] == expected_total_rows
    assert len(st["history"]) == 1

    ctx2 = _consolidate(monkeypatch, source_tree)
    assert any("parquet rearmado: no" in line for line in ctx2.lines)


def test_query_values_and_export(source_tree, monkeypatch):
    _consolidate(monkeypatch, source_tree)
    client = TestClient(app)

    vals = client.get("/api/afp/values").json()
    assert vals["afp"] and vals["fondo"] and vals["fechas"]
    afp = vals["afp"][0]

    r = client.post("/api/afp/query", json={"afp": [afp], "limit": 5})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows"] > 0 and len(body["preview"]) <= 5
    assert {row["afp"] for row in body["preview"]} == {afp}
    assert [b["afp"] for b in body["by_afp"]] == [afp]

    # filtro inválido → 400 con sugerencia, no 500
    bad = client.post("/api/afp/query", json={"afp": [afp + "zz"]})
    assert bad.status_code == 400 and "no value matches" in bad.text

    exp = client.get("/api/afp/export", params={"afp": afp})
    assert exp.status_code == 200
    assert exp.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(exp.content[3:].decode("utf-8")), delimiter=";"))
    assert rows[0][0] == "fecha" and rows[0][-1] == "source_file"
    assert len(rows) - 1 == body["rows"]


def test_query_without_parquet_is_404(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "afp_root", tmp_path)
    client = TestClient(app)
    assert client.post("/api/afp/query", json={}).status_code == 404


def test_pivot_months_as_columns(source_tree, monkeypatch):
    _consolidate(monkeypatch, source_tree)
    client = TestClient(app)
    vals = client.get("/api/afp/values").json()

    r = client.post("/api/afp/pivot", json={"rows": "afp", "value": "inversion"})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["dims"] == ["afp"] and p["months"] == sorted({d[:7] for d in vals["fechas"]})
    assert {row["key"][0] for row in p["rows"]} == set(vals["afp"])
    # el total de cada mes es la suma de las filas
    for m in p["months"]:
        assert abs(p["total"][m] - sum(row["values"].get(m) or 0 for row in p["rows"])) < 1e-6 * max(1, abs(p["total"][m]))

    p2 = client.post("/api/afp/pivot", json={"rows": "afp_fondo", "value": "precio"}).json()
    assert p2["dims"] == ["afp", "tipo_de_fondo"] and p2["total"] == {}
    assert client.post("/api/afp/pivot", json={"rows": "otra"}).status_code == 400


def test_acc_copy_is_built_and_gives_same_answer(source_tree, monkeypatch):
    # el árbol sintético no trae ACC: la copia se prueba con otro tipo que sí está
    monkeypatch.setattr(get_settings(), "afp_root", source_tree)
    _, output = service.paths()
    pipelines.afp_consolidate(FakeCtx())
    target = service.values()["instrumento"][0]
    monkeypatch.setattr(service, "ACC", target)
    output.touch()  # el parquet grande queda más nuevo que la copia → hay que rearmarla
    ctx = FakeCtx()
    pipelines.afp_consolidate(ctx)
    assert any("copia solo acciones (ACC)" in line for line in ctx.lines)
    assert service.acc_up_to_date(output)

    import pyarrow.dataset as ds
    full = ds.dataset(str(output)).count_rows(filter=ds.field("tipo_de_instrumento") == target)
    fast = service.query(instrumento=[target], limit=5)
    assert fast["rows"] == full > 0
    assert {r["tipo_de_instrumento"] for r in fast["preview"]} == {target}


def test_ranking_by_afp(source_tree, monkeypatch):
    # el árbol sintético no trae ACC: se usa otro tipo de instrumento como si fuera ACC
    monkeypatch.setattr(get_settings(), "afp_root", source_tree)
    pipelines.afp_consolidate(FakeCtx())
    target = service.values()["instrumento"][0]
    monkeypatch.setattr(service, "ACC", target)
    from app.afp import ranking

    fondo = service.values()["fondo"][0]
    client = TestClient(app)
    r = client.get("/api/afp/ranking", params={"fondo": fondo})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mes"] == body["meses"][-1] and fondo in body["fondos"]
    for p in body["afps"]:
        inv = [it["inversion"] for it in p["items"]]
        assert inv == sorted(inv, reverse=True) and abs(sum(inv) - p["total_acc"]) < 1e-6 * max(1, p["total_acc"])
        assert p["total_fondo"] >= p["total_acc"] - 1e-6
    assert abs(body["total"]["total_acc"] - sum(p["total_acc"] for p in body["afps"])) < 1e-3

    # coincide con una suma directa sobre el parquet
    import pyarrow.compute as pc
    import pyarrow.dataset as ds
    _, output = service.paths()
    t = ds.dataset(str(output)).to_table(filter=(ds.field("tipo_de_instrumento") == target)
                                         & (ds.field("tipo_de_fondo") == fondo))
    t = t.filter(pc.equal(pc.strftime(t["fecha"], format="%Y-%m"), body["mes"]))
    assert abs(pc.sum(t["inversion"]).as_py() - body["total"]["total_acc"]) < 1e-3

    assert client.get("/api/afp/ranking", params={"fondo": "Z"}).status_code == 400
    assert ranking.ranking(fondo, body["meses"][0])["mes"] == body["meses"][0]


def test_active_share_formula():
    from app.afp import ranking

    act = ranking.active_shares({"x": {"a": 50, "b": 50}, "y": {"a": 100}, "z": {"b": 100}})
    # y: benchmark industria sin y = x + z → a 25 %, b 75 %; ½(|1−.25| + |0−.75|) = 0.75
    assert abs(act["y"]["ind"] - 0.75) < 1e-12 and abs(act["z"]["ind"] - 0.75) < 1e-12
    assert abs(act["x"]["ind"]) < 1e-12  # x = 50/50 = industria sin x
    # promedio simple de los pesos: a = (.5 + 1 + 0)/3 = .5 → y: ½(.5 + .5) = .5
    assert abs(act["y"]["prom"] - 0.5) < 1e-12 and abs(act["total"]["prom"]) < 1e-12
    assert act["total"]["ind"] is None


def test_active_share_series_matches_monthly(source_tree, monkeypatch):
    monkeypatch.setattr(get_settings(), "afp_root", source_tree)
    pipelines.afp_consolidate(FakeCtx())
    monkeypatch.setattr(service, "ACC", service.values()["instrumento"][0])
    from app.afp import ranking

    fondo = service.values()["fondo"][0]
    s = TestClient(app).get("/api/afp/ranking/activo", params={"fondo": fondo}).json()
    for i, mes in enumerate(s["meses"]):
        r = ranking.ranking(fondo, mes)
        for p in r["afps"]:
            got = s["afps"][p["afp"]]["prom"][i]
            assert (got is None and p["activo_prom"] is None) or abs(got - p["activo_prom"]) < 1e-3


def test_active_share_files_and_csv(source_tree, monkeypatch):
    monkeypatch.setattr(get_settings(), "afp_root", source_tree)
    pipelines.afp_consolidate(FakeCtx())
    monkeypatch.setattr(service, "ACC", service.values()["instrumento"][0])
    from app.afp import ranking

    _, output = service.paths()
    output.touch()  # el parquet grande queda más nuevo → la consolidación rearma la copia ACC y la inversión activa
    ctx = FakeCtx()
    pipelines.afp_consolidate(ctx)
    assert any(line.startswith("inversión activa:") for line in ctx.lines)
    assert ranking.activo_up_to_date(output)

    fondo = service.values()["fondo"][0]
    client = TestClient(app)
    r = client.get("/api/afp/ranking/activo/export", params={"tabla": "resumen", "fondo": fondo})
    assert r.status_code == 200 and r.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))
    assert rows and {x["fondo"] for x in rows} == {fondo}
    # mismos valores que la pantalla
    for x in rows[:20]:
        if x["afp"] == "total":
            continue
        p = next(p for p in ranking.ranking(fondo, x["mes"])["afps"] if p["afp"] == x["afp"])
        assert abs(float(x["activo_prom"]) - p["activo_prom"]) < 1e-6
        assert x["activo_ind"] == "" or abs(float(x["activo_ind"]) - p["activo_ind"]) < 1e-6

    # la tabla por acción reconstruye la inversión activa: ½ Σ |peso activo|
    r = client.get("/api/afp/ranking/activo/export", params={"tabla": "acciones", "fondo": fondo})
    acc = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))
    x = next(x for x in rows if x["afp"] != "total")
    sel = [a for a in acc if a["mes"] == x["mes"] and a["afp"] == x["afp"]]
    assert abs(0.5 * sum(abs(float(a["activo_prom"])) for a in sel) - float(x["activo_prom"])) < 1e-6
    assert abs(sum(float(a["peso"]) for a in sel) - 100) < 1e-6

    assert client.get("/api/afp/ranking/activo/export", params={"tabla": "otra"}).status_code == 400
    assert client.get("/api/afp/ranking/activo/export", params={"fondo": "Z"}).status_code == 400
