"""Consultar cartera agregada: etiquetas estables de las glosas repetidas, temas que cambian de número y series por
mes, sobre un parquet sintético en el formato largo de agregada.SCHEMA."""
from __future__ import annotations

import pyarrow as pa
import pyarrow.parquet as pq
from fastapi.testclient import TestClient

from app.afp import agregada as A
from app.afp import agregada_query as Q
from app.config import get_settings
from app.main import app


def _row(periodo, cuadro, fila, glosa, valor, columna="TOTAL", medida="monto_dolares", seccion=None, detalle=None,
         titulo=None):
    return {"periodo": periodo, "fecha_publicacion": None, "cuadro": cuadro,
            "titulo": titulo or f"CUADRO Nº {cuadro}: PRUEBA", "subtitulo": f"Al {periodo}", "seccion": seccion,
            "fila": fila, "glosa": glosa, "detalle": detalle, "col_tipo": "total" if columna == "TOTAL" else "tipofondo",
            "columna": columna, "medida": medida, "valor": valor, "texto": None}


def _write(tmp_path, monkeypatch, rows):
    monkeypatch.setattr(get_settings(), "afp_root", tmp_path)
    _, out = A.paths()
    out.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=A.SCHEMA), str(out))
    return out


def _cuadro1(periodo, extranjero=True):
    """Cuadro 1: encabezados '… TOTAL' y DERIVADOS repetido (nacional y extranjero)."""
    rows = [_row(periodo, 1, 1, "INVERSIÓN NACIONAL TOTAL", 100), _row(periodo, 1, 2, "DERIVADOS", -3)]
    if extranjero:
        rows += [_row(periodo, 1, 3, "INVERSIÓN EXTRANJERA TOTAL", 200), _row(periodo, 1, 4, "DERIVADOS", -2)]
    return rows


def test_repeated_glosas_get_stable_context(tmp_path, monkeypatch):
    rows = _cuadro1("2026-09") + _cuadro1("2026-10", extranjero=False)
    # cuadro 29: bloques que reinician la numeración, con 'GRUPO:item' en la primera fila de cada uno
    for p in ("2026-09", "2026-10"):
        rows += [
            _row(p, 29, 1, "SWAP TASAS:BANCO X", 1.0, detalle="unidad_indexada=NO"),
            _row(p, 29, 2, "BANCO X", 2.0, detalle="unidad_indexada=UF"),
            _row(p, 29, 3, "TOTAL SWAP TASAS", 3.0),
            _row(p, 29, 1, "SWAP MONEDA:BANCO X", 4.0, detalle="unidad_indexada=NO"),
        ]
    _write(tmp_path, monkeypatch, rows)

    s = Q.serie(1, desde="2026-09", hasta="2026-10")
    by = {r["etiqueta"]: r["values"] for r in s["rows"]}
    # en 2026-10 DERIVADOS aparece una sola vez, pero conserva el contexto: la serie no se corta
    assert by["DERIVADOS (INVERSIÓN NACIONAL TOTAL)"] == {"2026-09": -3, "2026-10": -3}
    assert by["DERIVADOS (INVERSIÓN EXTRANJERA TOTAL)"] == {"2026-09": -2}
    assert "DERIVADOS" not in by

    s29 = Q.serie(29, hasta="2026-10", desde="2026-10")
    assert [r["etiqueta"] for r in s29["rows"]] == [
        "SWAP TASAS › BANCO X · NO", "SWAP TASAS › BANCO X · UF", "SWAP TASAS › TOTAL SWAP TASAS",
        "SWAP MONEDA › BANCO X · NO"]


def test_old_derivatives_join_new_cuadro_and_errors(tmp_path, monkeypatch):
    rows = [
        _row("2012-03", 25, 1, "WNMC", 10, titulo="CUADRO Nº 25: CARTERA EN INSTRUMENTOS DERIVADOS NACIONALES"),
        _row("2012-04", 25, 1, "ALBEMARLE", 5, titulo="CUADRO Nº 25: INVERSIÓN EN EL EXTRANJERO POR EMISOR",
             detalle="nemotecnico=US01"),
        _row("2012-04", 27, 1, "WNMC", 11, titulo="CUADRO Nº 27: CARTERA EN INSTRUMENTOS DERIVADOS NACIONALES (1)"),
        _row("2012-04", 2, 1, "RENTA VARIABLE", 7, columna="CAPITAL", seccion="tipofondo=A"),
        _row("2012-04", 2, 1, "RENTA VARIABLE", 9, columna="CAPITAL"),
    ]
    _write(tmp_path, monkeypatch, rows)
    cat = {c["tema"]: c for c in Q.catalog()}
    assert cat[27]["desde"] == "2012-03" and cat[25]["desde"] == "2012-04"
    assert [s["label"] for s in cat[2]["secciones"]] == ["Total", "Fondo A"]

    assert Q.serie(27)["rows"][0]["values"] == {"2012-03": 10, "2012-04": 11}
    assert [r["etiqueta"] for r in Q.serie(25)["rows"]] == ["ALBEMARLE · US01"]
    assert Q.serie(2, seccion="tipofondo=A")["rows"][0]["values"] == {"2012-04": 7}
    assert Q.serie(2)["rows"][0]["values"] == {"2012-04": 9}
    assert Q.serie(25, texto="us01")["n_rows"] == 1  # el texto busca también en el detalle

    client = TestClient(app)
    assert client.get("/api/afp/agregada/cuadros").status_code == 200
    r = client.post("/api/afp/agregada/serie", json={"tema": 2, "medida": "plazo"})
    assert r.status_code == 400 and "no tiene la medida" in r.text
    assert client.post("/api/afp/agregada/serie", json={"tema": 2, "seccion": "zz"}).status_code == 400


def test_without_parquet_is_404(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "afp_root", tmp_path)
    assert TestClient(app).get("/api/afp/agregada/cuadros").status_code == 404
