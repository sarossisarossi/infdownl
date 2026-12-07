"""End-to-end integration tests: run the CLI as a subprocess.

Builds a realistic synthetic ``AfpAnalisis`` tree (3 ``chistAFP*`` folders,
nested subfolders, mixed csv/txt/xlsx files and a heavy ~50k-row file),
runs ``python -m app.afp.cli`` via subprocess and validates every
acceptance criterion of the brief:

* the command exits 0 and produces one parquet file,
* the parquet has exactly the 18 canonical columns (in order) plus
  ``source_file`` (last), with the expected pyarrow types,
* ``num_rows`` equals the sum of the fixture data rows,
* ``source_file`` values match the relative paths of the fixtures,
* sha256 and mtime of every fixture file are unchanged after the run,
* ``--dry-run`` prints the per-file header mappings and the flagged
  unmapped columns, writes nothing and exits 0,
* a nonexistent ``--root`` yields a non-zero exit and a clear error.
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]  # raíz de mdhub
SCRIPT_ARGS = ["-m", "app.afp.cli"]

from app.afp.schema import (  # noqa: E402
    CANONICAL_COLUMNS,
    DATE_COLUMNS,
    NUMERIC_COLUMNS,
    SOURCE_COLUMN,
)

# Row counts of the synthetic fixture files.
HEAVY_ROWS = 50_000
FOLDER2_TXT_ROWS = 12
FOLDER3_CSV_ROWS = 8
NESTED_XLSX_ROWS = 6
EXPECTED_TOTAL_ROWS = (
    HEAVY_ROWS + FOLDER2_TXT_ROWS + FOLDER3_CSV_ROWS + NESTED_XLSX_ROWS
)

FOLDER1 = "chistAFP_2022"
FOLDER2 = "chistAFP_2023"
FOLDER3 = "chistAFP_2024"

# Header variants ----------------------------------------------------------------

# Canonical names, upper-cased, ';' delimiter, latin-1 encoding (name mapping).
HEADERS_1 = [c.upper() for c in CANONICAL_COLUMNS]

# Accented, space-separated variant with an extra column (tab delimiter,
# latin-1) -> the extra column must be flagged as unmapped.
HEADERS_2 = [
    "Fecha",
    "AFP",
    "Tipo de Fondo",
    "Tipo de Instrumento",
    "Nemotécnico del Instrumento",
    "Nombre del Emisor",
    "Nacionalidad del Emisor",
    "Unidad de Reajuste de Moneda",
    "Unidades",
    "Precio",
    "Inversión",
    "Grupo Económico",
    "Moneda Contrato Forward",
    "Moneda Objeto Forward",
    "Precio Ejercicio Forward",
    "Plazo Económico",
    "Tasa Pactada del Fondo (Swap)",
    "Tasa Pactada de la Contraparte (Swap)",
    "Observaciones",  # extra column -> dropped and flagged
]
EXTRA_COLUMN_2 = "Observaciones"

# Headers that never match by name -> positional mapping (',' delimiter, utf-8).
HEADERS_3 = [
    "fecha_operación",
    "afp_administradora",
    "tip_fondo",
    "tipo_instrumnto",
    "nemotecnico",
    "emisor",
    "nacionalidad",
    "unidad_reajuste",
    "unidads",
    "precio_unitario",
    "inversión_total",
    "grupo_económico_emisor",
    "moneda_contrato_fwd",
    "moneda_objeto_fwd",
    "precio_ejercicio_fwd",
    "plazo",
    "tasa_fondo_swap",
    "tasa_contraparte_swap",
]

# Shuffled canonical headers for the xlsx (name mapping must follow the
# names, not the positions).
HEADERS_XLSX = [
    "inversion",
    "afp",
    "precio",
    "fecha",
    "tipo_de_fondo",
    "unidades",
    "tipo_de_instrumento",
    "nemotecnico_del_instrumento",
    "nombre_del_emisor",
    "nacionalidad_del_emisor",
    "unidad_de_reajuste_de_moneda",
    "grupo_economico",
    "moneda_contrato_forward",
    "moneda_objeto_forward",
    "precio_ejercicio_forward",
    "plazo_economico",
    "tasa_pactada_del_fondo_swap",
    "tasa_pactada_de_la_contraparte_swap",
]


# Row generation ------------------------------------------------------------------

def _values_for(canonical_headers, i, decimal, date_fmt):
    """One synthetic data row in the order of *canonical_headers*."""
    values = []
    for name in canonical_headers:
        if name == "fecha":
            values.append(date_fmt.format(day=(i % 28) + 1,
                                          month=(i % 12) + 1))
        elif name == "afp":
            values.append(f"AFP-{i % 6}")
        elif name == "tipo_de_fondo":
            values.append(chr(ord("A") + i % 5))
        elif name in NUMERIC_COLUMNS:
            base = float((i % 1000) + 1)
            if name in ("tasa_pactada_del_fondo_swap",
                        "tasa_pactada_de_la_contraparte_swap"):
                base = 0.01 * ((i % 9) + 1)
            elif name == "plazo_economico":
                base = float(30 + (i % 360))
            values.append(f"{base:.2f}".replace(".", decimal))
        else:
            values.append(f"{name}_{i}")
    return values


def _write_text_file(path, headers, nrows, delimiter, encoding, date_fmt):
    # Data values are generated in canonical order and then rearranged to
    # the (possibly shuffled or extended) header order of the file.
    canonical_of = {}
    if headers == HEADERS_1:
        canonical_of = {h: h.lower() for h in headers}
    elif headers == HEADERS_2:
        canonical_of = {
            h: c for h, c in zip(headers, CANONICAL_COLUMNS + [None])
        }
    elif headers == HEADERS_3:
        canonical_of = {h: c for h, c in zip(headers, CANONICAL_COLUMNS)}
    else:  # shuffled canonical names
        canonical_of = {h: h for h in headers}

    decimal = "." if delimiter == "," else ","
    lines = [delimiter.join(headers)]
    for i in range(nrows):
        canonical_row = dict(zip(
            CANONICAL_COLUMNS,
            _values_for(CANONICAL_COLUMNS, i, decimal, date_fmt),
        ))
        row = []
        for h in headers:
            canonical = canonical_of[h]
            if canonical is None:
                row.append(f"extra_{i}")
            else:
                row.append(canonical_row[canonical])
        lines.append(delimiter.join(row))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding=encoding)


def _write_xlsx(path, headers, nrows):
    data = {}
    for h in headers:
        idx = CANONICAL_COLUMNS.index(h)
        column_values = [
            _values_for(CANONICAL_COLUMNS, i, ".", "2024-01-{day:02d}")[idx]
            for i in range(nrows)
        ]
        data[h] = column_values
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(data, columns=headers).to_excel(
        path, index=False, engine="openpyxl"
    )


@pytest.fixture(scope="module")
def afp_tree(tmp_path_factory):
    """A realistic synthetic AfpAnalisis tree (module-scoped: ~50k rows)."""
    root = tmp_path_factory.mktemp("AfpAnalisis")

    # Folder 1: heavy ~50k-row csv, canonical upper-case headers, ';',
    # latin-1, with a nested subfolder containing an xlsx.
    heavy = root / FOLDER1 / "mensual_2022.csv"
    _write_text_file(heavy, HEADERS_1, HEAVY_ROWS, ";", "latin-1",
                     "{day:02d}/{month:02d}/2022")
    nested_xlsx = root / FOLDER1 / "detalle" / "interno" / "resumen.xlsx"
    _write_xlsx(nested_xlsx, HEADERS_XLSX, NESTED_XLSX_ROWS)

    # Folder 2: txt with accented/space-separated headers + extra column,
    # tab delimiter, latin-1, inside a nested subfolder.
    txt = root / FOLDER2 / "por_mes" / "datos_2023.txt"
    _write_text_file(txt, HEADERS_2, FOLDER2_TXT_ROWS, "\t", "latin-1",
                     "{day:02d}-{month:02d}-2023")

    # Folder 3: csv with foreign headers (positional mapping), ',', utf-8.
    csv3 = root / FOLDER3 / "anual_2024.csv"
    _write_text_file(csv3, HEADERS_3, FOLDER3_CSV_ROWS, ",", "utf-8",
                     "{day:02d}/{month:02d}/2024")

    # Files outside the chistAFP* folders must be ignored.
    (root / "notas.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    other = root / "otros"
    other.mkdir()
    (other / "data.csv").write_text("a,b\n1,2\n", encoding="utf-8")

    return root


def run_cli(*args):
    """Run ``python -m app.afp.cli <args>`` and return the result."""
    return subprocess.run(
        [sys.executable, *SCRIPT_ARGS, *[str(a) for a in args]],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )


def _snapshot(root):
    """Map of relative path -> (sha256, mtime_ns) for every file."""
    snap = {}
    for path in sorted(Path(root).rglob("*")):
        if path.is_file():
            snap[str(path.relative_to(root))] = (
                hashlib.sha256(path.read_bytes()).hexdigest(),
                path.stat().st_mtime_ns,
            )
    return snap


@pytest.fixture(scope="module")
def run_result(afp_tree, tmp_path_factory):
    """Snapshot the tree, run the CLI once, and snapshot it again."""
    before = _snapshot(afp_tree)
    out_dir = tmp_path_factory.mktemp("output")
    output = out_dir / "consolidado_afp.parquet"
    completed = run_cli(
        "--root", afp_tree,
        "--output", output,
        "--chunksize", "4096",
    )
    after = _snapshot(afp_tree)
    return {
        "root": afp_tree,
        "output": output,
        "completed": completed,
        "before": before,
        "after": after,
    }


class TestEndToEnd:
    def test_cli_exits_zero(self, run_result):
        completed = run_result["completed"]
        assert completed.returncode == 0, (
            f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )

    def test_parquet_exists_and_is_snappy(self, run_result):
        output = run_result["output"]
        assert output.is_file()
        metadata = pq.read_metadata(output)
        for i in range(metadata.num_row_groups):
            for j in range(metadata.num_columns):
                assert metadata.row_group(i).column(j).compression == "SNAPPY"

    def test_row_count_equals_sum_of_fixture_rows(self, run_result):
        metadata = pq.read_metadata(run_result["output"])
        assert metadata.num_rows == EXPECTED_TOTAL_ROWS
        # The printed summary agrees with the parquet.
        assert f"Total rows written: {EXPECTED_TOTAL_ROWS}" in (
            run_result["completed"].stdout
        )

    def test_schema_is_canonical_18_plus_source_file(self, run_result):
        schema = pq.read_schema(run_result["output"])
        assert schema.names == CANONICAL_COLUMNS + [SOURCE_COLUMN]
        for name in DATE_COLUMNS:
            assert schema.field(name).type == pa.date32(), name
        for name in NUMERIC_COLUMNS:
            assert schema.field(name).type == pa.float64(), name
        for name in CANONICAL_COLUMNS:
            if name not in DATE_COLUMNS and name not in NUMERIC_COLUMNS:
                assert schema.field(name).type == pa.string(), name
        assert schema.field(SOURCE_COLUMN).type == pa.string()

    def test_source_file_matches_fixture_relative_paths(self, run_result):
        output = run_result["output"]
        df = pq.read_table(output, columns=[SOURCE_COLUMN]).to_pandas()
        counts = df[SOURCE_COLUMN].value_counts().to_dict()
        expected = {
            f"{FOLDER1}/mensual_2022.csv": HEAVY_ROWS,
            f"{FOLDER1}/detalle/interno/resumen.xlsx": NESTED_XLSX_ROWS,
            f"{FOLDER2}/por_mes/datos_2023.txt": FOLDER2_TXT_ROWS,
            f"{FOLDER3}/anual_2024.csv": FOLDER3_CSV_ROWS,
        }
        assert counts == expected

    def test_fixture_files_are_unchanged(self, run_result):
        # sha256 and mtime of every fixture file are identical after the run.
        assert run_result["before"] == run_result["after"]

    def test_report_summary_mentions_every_file(self, run_result):
        stdout = run_result["completed"].stdout
        for relative in (
            f"{FOLDER1}/mensual_2022.csv",
            f"{FOLDER1}/detalle/interno/resumen.xlsx",
            f"{FOLDER2}/por_mes/datos_2023.txt",
            f"{FOLDER3}/anual_2024.csv",
        ):
            assert relative in stdout
        assert "mapping method: positional" in stdout
        # The extra column of the txt file is flagged as unmapped.
        assert EXTRA_COLUMN_2 in stdout
        # The ignored files outside chistAFP* folders never appear.
        assert "notas.csv" not in stdout

    def test_data_values_survive_chunking_and_coercion(self, run_result):
        output = run_result["output"]
        df = pq.read_table(
            output, columns=["fecha", "unidades", "afp", SOURCE_COLUMN]
        ).to_pandas()
        heavy = df[df[SOURCE_COLUMN] == f"{FOLDER1}/mensual_2022.csv"]
        assert len(heavy) == HEAVY_ROWS
        assert heavy["fecha"].notna().all()
        assert heavy["unidades"].notna().all()
        assert heavy["afp"].str.startswith("AFP-").all()


class TestDryRun:
    @pytest.fixture(scope="class")
    @classmethod
    def dry_run_result(cls, afp_tree, tmp_path_factory):
        out_dir = tmp_path_factory.mktemp("dryrun_output")
        output = out_dir / "consolidado_afp.parquet"
        completed = run_cli(
            "--root", afp_tree,
            "--output", output,
            "--dry-run",
        )
        return {"output": output, "out_dir": out_dir,
                "completed": completed}

    def test_exits_zero(self, dry_run_result):
        completed = dry_run_result["completed"]
        assert completed.returncode == 0, (
            f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )

    def test_prints_per_file_header_mappings(self, dry_run_result):
        stdout = dry_run_result["completed"].stdout
        assert "DRY RUN" in stdout
        for relative in (
            f"{FOLDER1}/mensual_2022.csv",
            f"{FOLDER1}/detalle/interno/resumen.xlsx",
            f"{FOLDER2}/por_mes/datos_2023.txt",
            f"{FOLDER3}/anual_2024.csv",
        ):
            assert relative in stdout
        # Per-file header mappings are printed.
        assert "'FECHA' -> 'fecha'" in stdout
        assert "'Nemotécnico del Instrumento' -> " \
               "'nemotecnico_del_instrumento'" in stdout
        # Both mapping strategies appear.
        assert "mapping method: name" in stdout
        assert "mapping method: positional" in stdout

    def test_flags_unmapped_columns(self, dry_run_result):
        stdout = dry_run_result["completed"].stdout
        assert "UNMAPPED source columns" in stdout
        assert EXTRA_COLUMN_2 in stdout

    def test_writes_nothing(self, dry_run_result):
        assert not dry_run_result["output"].exists()
        # No parquet or report anywhere in the requested output dir.
        leftovers = [p for p in dry_run_result["out_dir"].rglob("*")
                     if p.is_file()]
        assert leftovers == []

    def test_does_not_touch_source_files(self, afp_tree, tmp_path):
        before = _snapshot(afp_tree)
        completed = run_cli(
            "--root", afp_tree,
            "--output", tmp_path / "x.parquet",
            "--dry-run",
        )
        assert completed.returncode == 0
        assert _snapshot(afp_tree) == before


class TestBadRoot:
    def test_nonexistent_root_fails_with_clear_error(self, tmp_path):
        missing = tmp_path / "no_such_dir"
        output = tmp_path / "out.parquet"
        completed = run_cli(
            "--root", missing,
            "--output", output,
        )
        assert completed.returncode != 0
        assert "not found" in completed.stderr.lower()
        assert str(missing) in completed.stderr
        assert not output.exists()

    def test_nonexistent_root_fails_also_with_dry_run(self, tmp_path):
        completed = run_cli(
            "--root", tmp_path / "no_such_dir",
            "--output", tmp_path / "out.parquet",
            "--dry-run",
        )
        assert completed.returncode != 0
        assert "not found" in completed.stderr.lower()
