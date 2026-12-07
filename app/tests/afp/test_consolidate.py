"""Tests for app.afp.discovery, .consolidate and the CLI."""
from __future__ import annotations

import json
import subprocess
import sys
import warnings
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from app.afp.cli import main as cli_main
from app.afp.consolidate import consolidate
from app.afp.discovery import find_source_files
from app.afp.schema import CANONICAL_COLUMNS, SOURCE_COLUMN

from app.tests.afp.conftest import file_checksums, file_mtimes

REPO_ROOT = Path(__file__).resolve().parents[3]  # raíz de mdhub


class TestDiscovery:
    def test_finds_files_recursively_in_sorted_order(self, source_tree):
        files = find_source_files(source_tree)
        assert files == sorted(files, key=str)
        names = [str(f.relative_to(source_tree)) for f in files]
        assert names == [
            "chistAFP_2022/datos_enero.csv",
            "chistAFP_2022/nested/datos_feb.csv",
            "chistAFP_2023/datos_2023.txt",
            "chistAFP_2024/anual.csv",
        ]

    def test_ignores_files_outside_chistafp_folders(self, source_tree):
        files = find_source_files(source_tree)
        assert not any("notas" in f.name or "otros" in str(f) for f in files)

    def test_ignores_unsupported_extensions(self, source_tree):
        (source_tree / "chistAFP_2022" / "doc.pdf").write_bytes(b"%PDF")
        files = find_source_files(source_tree)
        assert not any(f.suffix == ".pdf" for f in files)

    def test_warns_only_when_no_folders_and_accepts_any_count(self, tmp_path):
        root = tmp_path / "root"
        root.mkdir()
        with pytest.warns(UserWarning, match="No 'chistafp\\*' folders"):
            find_source_files(root)
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            for name in ("chistAFP_one", "chistAFP_two", "chistAFP_three",
                         "chistAFP_four"):
                (root / name).mkdir()
            find_source_files(root)  # any non-zero count -> no warning


class TestConsolidate:
    def test_schema_matches_canonical_order_plus_source_file(
        self, source_tree, tmp_path
    ):
        output = tmp_path / "out" / "consolidado.parquet"
        consolidate(source_tree, output)
        schema = pq.read_schema(output)
        assert schema.names == CANONICAL_COLUMNS + [SOURCE_COLUMN]
        assert schema.field("fecha").type == pa.date32()
        numeric = [
            "unidades", "precio", "inversion", "precio_ejercicio_forward",
            "plazo_economico", "tasa_pactada_del_fondo_swap",
            "tasa_pactada_de_la_contraparte_swap",
        ]
        for name in numeric:
            assert schema.field(name).type == pa.float64(), name
        for name in CANONICAL_COLUMNS:
            if name != "fecha" and name not in numeric:
                assert schema.field(name).type == pa.string(), name
        assert schema.field(SOURCE_COLUMN).type == pa.string()

    def test_row_count_equals_sum_of_source_rows(
        self, source_tree, tmp_path, expected_total_rows
    ):
        output = tmp_path / "consolidado.parquet"
        _, total = consolidate(source_tree, output)
        assert total == expected_total_rows
        assert pq.read_metadata(output).num_rows == expected_total_rows

    def test_output_directory_is_created(self, source_tree, tmp_path):
        output = tmp_path / "deep" / "nested" / "dir" / "out.parquet"
        assert not output.parent.exists()
        consolidate(source_tree, output)
        assert output.exists()

    def test_missing_column_filled_with_nulls(self, source_tree, tmp_path):
        output = tmp_path / "consolidado.parquet"
        consolidate(source_tree, output)
        table = pq.read_table(output)
        df = table.to_pandas()
        from_b = df[df["source_file"] == "chistAFP_2023/datos_2023.txt"]
        assert len(from_b) == 5
        assert from_b["tasa_pactada_de_la_contraparte_swap"].isna().all()
        # Files that do have the column keep their values.
        from_a = df[df["source_file"] == "chistAFP_2022/datos_enero.csv"]
        assert from_a["tasa_pactada_de_la_contraparte_swap"].notna().all()

    def test_extra_column_dropped_and_reported(self, source_tree, tmp_path):
        output = tmp_path / "consolidado.parquet"
        report, _ = consolidate(source_tree, output)
        entry = next(
            e for e in report["files"] if e["file"].endswith("datos_2023.txt")
        )
        assert entry["unmapped_source_columns"] == ["observaciones"]
        assert "observaciones" not in pq.read_schema(output).names

    def test_mapping_methods_per_file(self, source_tree, tmp_path):
        output = tmp_path / "consolidado.parquet"
        report, _ = consolidate(source_tree, output)
        methods = {
            Path(e["file"]).name: e["mapping_method"] for e in report["files"]
        }
        assert methods["datos_enero.csv"] == "name"
        assert methods["datos_2023.txt"] == "name"
        assert methods["anual.csv"] == "positional"

    def test_source_files_unchanged(self, source_tree, tmp_path):
        before_sums = file_checksums(source_tree)
        before_times = file_mtimes(source_tree)
        consolidate(source_tree, tmp_path / "out.parquet")
        assert file_checksums(source_tree) == before_sums
        assert file_mtimes(source_tree) == before_times

    def test_chunksize_does_not_change_row_count(
        self, source_tree, tmp_path, expected_total_rows
    ):
        out_small = tmp_path / "small.parquet"
        out_big = tmp_path / "big.parquet"
        _, total_small = consolidate(source_tree, out_small, chunksize=2)
        _, total_big = consolidate(source_tree, out_big, chunksize=100_000)
        assert total_small == expected_total_rows
        assert total_big == expected_total_rows
        assert pq.read_metadata(out_small).num_rows == (
            pq.read_metadata(out_big).num_rows
        )
        # Same data regardless of chunksize.
        assert pq.read_table(out_small).equals(pq.read_table(out_big))

    def test_snappy_compression(self, source_tree, tmp_path):
        output = tmp_path / "out.parquet"
        consolidate(source_tree, output)
        metadata = pq.read_metadata(output)
        for i in range(metadata.num_row_groups):
            for j in range(metadata.num_columns):
                column = metadata.row_group(i).column(j)
                assert column.compression == "SNAPPY"

    def test_report_contents(self, source_tree, tmp_path,
                             expected_total_rows):
        output = tmp_path / "out.parquet"
        report_path = tmp_path / "report.json"
        report, total = consolidate(
            source_tree, output, report_path=report_path
        )
        assert report["total_rows"] == total == expected_total_rows
        assert len(report["files"]) == 4
        for entry in report["files"]:
            assert isinstance(entry["row_count"], int) and entry["row_count"] > 0
            assert entry["mapping_method"] in {"name", "positional"}
            assert isinstance(entry["mapping"], dict)
            assert isinstance(entry["unmapped_source_columns"], list)
            assert isinstance(entry["missing_canonical_columns"], list)
        assert report["total_rows"] == pq.read_metadata(output).num_rows

        # The report on disk is valid JSON with the same totals.
        on_disk = json.loads(report_path.read_text(encoding="utf-8"))
        assert on_disk["total_rows"] == expected_total_rows
        assert {Path(e["file"]).name for e in on_disk["files"]} == {
            "datos_enero.csv", "datos_feb.csv", "datos_2023.txt", "anual.csv"
        }

    def test_fecha_is_parsed_as_date(self, source_tree, tmp_path):
        output = tmp_path / "out.parquet"
        consolidate(source_tree, output)
        df = pq.read_table(output, columns=["fecha", "source_file"]).to_pandas()
        assert df["fecha"].notna().all()

    def test_numeric_parsing_with_european_format(
        self, source_tree, tmp_path
    ):
        output = tmp_path / "out.parquet"
        consolidate(source_tree, output)
        df = pq.read_table(output).to_pandas()
        from_a = df[df["source_file"] == "chistAFP_2022/datos_enero.csv"]
        # "1.000,50" style values must parse to floats.
        assert from_a["unidades"].tolist()[0] == pytest.approx(1000.50)
        assert from_a["precio"].tolist()[0] == pytest.approx(10.25)


class TestCli:
    def test_main_writes_output_and_prints_summary(
        self, source_tree, tmp_path, capsys, expected_total_rows
    ):
        output = tmp_path / "out" / "consolidado.parquet"
        report = tmp_path / "report.json"
        exit_code = cli_main([
            "--root", str(source_tree),
            "--output", str(output),
            "--chunksize", "3",
            "--report", str(report),
        ])
        assert exit_code == 0
        assert output.exists()
        assert report.exists()
        out = capsys.readouterr().out
        assert "Total rows written: " in out
        assert str(expected_total_rows) in out
        assert "datos_enero.csv" in out
        assert "mapping method: name" in out
        assert "mapping method: positional" in out

    def test_main_defaults_report_path(self, source_tree, tmp_path):
        output = tmp_path / "consolidado_afp.parquet"
        exit_code = cli_main([
            "--root", str(source_tree),
            "--output", str(output),
        ])
        assert exit_code == 0
        assert output.with_suffix(".parquet.report.json").exists()

    def test_entry_point_script_runs(self, source_tree, tmp_path,
                                     expected_total_rows):
        output = tmp_path / "consolidado.parquet"
        completed = subprocess.run(
            [
                sys.executable, "-m", "app.afp.cli",
                "--root", str(source_tree),
                "--output", str(output),
                "--chunksize", "2",
            ],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        assert completed.returncode == 0, completed.stderr
        assert output.exists()
        assert pq.read_metadata(output).num_rows == expected_total_rows
        assert "Total rows written" in completed.stdout


def test_parse_numerics_scientific_notation():
    import pandas as pd
    from app.afp.consolidate import parse_numerics

    out = parse_numerics(pd.Series(["3.58e+07", "2.71e+09", "1.234,5", "-1E-3", None]))
    assert out.iloc[0] == 3.58e7
    assert out.iloc[1] == 2.71e9
    assert out.iloc[2] == 1234.5
    assert out.iloc[3] == -1e-3
    assert pd.isna(out.iloc[4])


def test_non_data_lines_are_dropped_and_logged(tmp_path):
    root = tmp_path / "root"
    folder = root / "chistAFP_x"
    folder.mkdir(parents=True)
    header = ";".join(CANONICAL_COLUMNS)
    good = ";".join(["20221028"] + ["a"] * (len(CANONICAL_COLUMNS) - 1))
    path = folder / "cartera_x.csv"
    path.write_text(
        "\n".join([header, good, "Error en conexion", "Error en conexion",
                  good, ""]),
        encoding="utf-8",
    )
    out = tmp_path / "out.parquet"
    report, total = consolidate(root, out, chunksize=2)
    assert total == 2
    assert pq.read_table(out).num_rows == 2
    entry = report["files"][0]
    assert entry["dropped_rows"]["count"] == 2
    assert [r["approx_line"] for r in entry["dropped_rows"]["rows"]] == [3, 4]
    assert entry["dropped_rows"]["rows"][0]["text"] == "Error en conexion"
    assert report["dropped_rows_total"] == 2
