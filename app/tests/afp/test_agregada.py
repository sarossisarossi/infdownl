"""Cartera agregada (ConsolidaAfp): lectura de los XML (formatos safp.cl y spensiones.cl), consolidación y job,
sin red (la descarga se reemplaza por una función que escribe zips locales)."""
from __future__ import annotations

import zipfile

import pyarrow.parquet as pq

from app.afp import agregada as A
from app.config import get_settings
from app.jobs import pipelines


def _xml(ns: str, periodo: str, monto_a: str) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<constitucion_cartera_agregada xmlns="{ns}" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <encabezado><periodo>{periodo}</periodo><fecha_publicacion>2026-11-04</fecha_publicacion></encabezado>
  <listado numero="1"><listado_por_fondo>
    <titulo>CUADRO Nº 1: CARTERA AGREGADA</titulo><subtitulo>En millones de dólares</subtitulo>
    <fila numero="1"><glosa>INVERSIÓN NACIONAL TOTAL</glosa><columnas>
      <tipofondo codigo="A"><monto_dolares>{monto_a}</monto_dolares><porcentaje>14.74</porcentaje></tipofondo>
      <tipofondo codigo="B"><monto_dolares xsi:nil="true" /></tipofondo>
      <total><monto_dolares>98442.81</monto_dolares></total>
    </columnas></fila>
  </listado_por_fondo></listado>
  <listado numero="2"><listado_por_afp><tipofondo codigo="A">
    <titulo>CUADRO Nº 2: POR AFP</titulo>
    <fila numero="1"><glosa>RENTA VARIABLE</glosa><columnas>
      <afp><rut><numero>98000000</numero><dv>1</dv></rut><nombre>CAPITAL</nombre><monto_dolares>1396.77</monto_dolares></afp>
    </columnas></fila>
  </tipofondo></listado_por_afp></listado>
  <listado numero="25"><listado_por_fondo><titulo>CUADRO Nº 25: POR EMISOR</titulo>
    <fila numero="1"><glosa>ALBEMARLE CORP</glosa><nemotecnico>US0126531013</nemotecnico><columnas>
      <total><monto_dolares>0.01</monto_dolares></total></columnas></fila>
  </listado_por_fondo></listado>
  <listado numero="27"><listado_por_instrumento_monedaobjeto><titulo>CUADRO Nº 27: FORWARD</titulo>
    <fondos_por_moneda_objeto moneda_objeto="Dólar"><fondos_por_agrupacion agrupacion_instrumentos="Forward">
      <fila numero="1"><glosa>WNMC</glosa><columnas><tipofondo codigo="A"><monto_dolares>1916.37</monto_dolares></tipofondo></columnas></fila>
    </fondos_por_agrupacion></fondos_por_moneda_objeto>
  </listado_por_instrumento_monedaobjeto></listado>
</constitucion_cartera_agregada>""".encode()


def _zip(path, ns, periodo, monto_a="6711.70"):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(f"cartera_agregada{periodo.replace('-', '')}.xml", _xml(ns, periodo, monto_a))


def test_parse_both_namespaces():
    for ns in ("http://www.safp.cl/xml", "http://www.spensiones.cl/xml"):
        rows = A.parse_xml(_xml(ns, "2026-10", "6711.70"))
        by = {(r["cuadro"], r["seccion"], r["col_tipo"], r["columna"], r["medida"]): r for r in rows}
        assert by[(1, None, "tipofondo", "A", "monto_dolares")]["valor"] == 6711.70
        assert (1, None, "tipofondo", "B", "monto_dolares") not in by  # nil no se guarda
        assert by[(1, None, "total", "TOTAL", "monto_dolares")]["valor"] == 98442.81
        r = by[(2, "tipofondo=A", "afp", "CAPITAL", "monto_dolares")]
        assert r["valor"] == 1396.77 and r["titulo"] == "CUADRO Nº 2: POR AFP"
        assert not any(r["medida"] in ("numero", "dv", "nombre") for r in rows)  # el RUT no es un valor
        assert by[(25, None, "total", "TOTAL", "monto_dolares")]["detalle"] == "nemotecnico=US0126531013"
        fwd = by[(27, "fondos_por_moneda_objeto=Dólar; fondos_por_agrupacion=Forward", "tipofondo", "A", "monto_dolares")]
        assert fwd["glosa"] == "WNMC" and fwd["periodo"] == "2026-10"


def test_job_downloads_missing_and_consolidates(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "afp_root", tmp_path)
    monkeypatch.setattr(get_settings(), "afp_agg_delay_seconds", 0)
    zdir, output = A.paths()
    zdir.mkdir(parents=True)
    _zip(zdir / "cartera_agregada200809.zip", "http://www.safp.cl/xml", "2008-09")  # ya descargado

    asked = []

    def fake_download(session, periodo, dest_dir, delay=0):
        asked.append(periodo)
        _zip(dest_dir / A.zip_name(periodo), "http://www.spensiones.cl/xml", f"{periodo[:4]}-{periodo[4:]}")
        return dest_dir / A.zip_name(periodo)

    monkeypatch.setattr(A, "site_periods", lambda s: ["200809", "200810", "200811"])
    monkeypatch.setattr(A, "download_period", fake_download)

    class Ctx:
        lines: list[str] = []
        def log(self, m): self.lines.append(m)
        def set_progress(self, c, t): pass
        def is_cancelled(self): return False

    pipelines.afp_agregada(Ctx(), desde="200809", hasta="200810")
    assert asked == ["200810"]  # 200809 ya estaba, 200811 queda fuera del rango
    t = pq.read_table(output)
    assert sorted(set(t["periodo"].to_pylist())) == ["2008-09", "2008-10"]
    st = A.status()
    assert st["local"] == ["200809", "200810"] and st["pending_consolidation"] == []

    # cambia un zip → solo ese mes se vuelve a procesar
    _zip(zdir / "cartera_agregada200810.zip", "http://www.spensiones.cl/xml", "2008-10", monto_a="1.5")
    r = A.consolidate(zdir, output, log=lambda m: None)
    assert r["processed"] == ["200810"] and r["rebuilt"]
    vals = pq.read_table(output).to_pylist()
    assert {v["valor"] for v in vals if v["periodo"] == "2008-10" and v["cuadro"] == 1 and v["columna"] == "A"
            and v["medida"] == "monto_dolares"} == {1.5}
