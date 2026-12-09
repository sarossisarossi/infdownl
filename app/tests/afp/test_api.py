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
