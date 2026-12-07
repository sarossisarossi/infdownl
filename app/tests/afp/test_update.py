"""Tests for the incremental update (app.afp.update)."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from app.afp import update as upd
from app.afp.cli import main as cli_main
from app.afp.update import (
    UpdateError,
    manifest_path,
    parts_dir,
    update,
)

from app.tests.afp.conftest import HEADERS_A, HEADERS_B, _write_csv


@pytest.fixture
def built(source_tree, tmp_path, expected_total_rows):
    """A source tree with a first full update already done."""
    output = tmp_path / "out" / "consolidado.parquet"
    report, total = update(source_tree, output)
    assert total == expected_total_rows
    return {"root": source_tree, "output": output, "report": report,
            "total": total}


def _new_month(root, name="datos_2025.csv", count=4):
    """A new file whose dates (2025) exist nowhere else."""
    path = root / "chistAFP_2024" / name
    _write_csv(path, HEADERS_A, count, ";", "latin-1",
               "{day:02d}/{month:02d}/2025")
    return path


def _forbid_parsing(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a source file was parsed unexpectedly")
    monkeypatch.setattr(upd, "process_file", boom)


def test_first_run_builds_parts_manifest_and_output(built):
    output = built["output"]
    assert output.exists()
    assert manifest_path(output).exists()
    parts = sorted(p.name for p in parts_dir(output).glob("*.parquet"))
    assert len(parts) == 4
    assert not list(parts_dir(output).glob("*.tmp"))
    assert len(built["report"]["update"]["new"]) == 4
    assert pq.read_metadata(output).num_rows == built["total"]


def test_second_run_without_changes_parses_nothing(built, monkeypatch):
    _forbid_parsing(monkeypatch)
    before = built["output"].stat().st_mtime_ns
    report, total = update(built["root"], built["output"])
    info = report["update"]
    assert total == built["total"]
    assert info["new"] == [] and info["replaced"] == []
    assert info["unchanged"] == 4
    assert info["output_rebuilt"] is False
    assert built["output"].stat().st_mtime_ns == before


def test_new_file_is_the_only_one_parsed(built, monkeypatch):
    new = _new_month(built["root"])
    calls = []
    real = upd.process_file

    def spy(path, writer, chunksize, root=None):
        calls.append(Path(path).name)
        return real(path, writer, chunksize, root=root)

    monkeypatch.setattr(upd, "process_file", spy)
    report, total = update(built["root"], built["output"])
    assert calls == [new.name]
    assert total == built["total"] + 4
    assert report["update"]["new"] == [f"chistAFP_2024/{new.name}"]
    assert report["update"]["rows_added"] == 4
    table = pq.read_table(built["output"])
    assert table.num_rows == total
    assert f"chistAFP_2024/{new.name}" in set(
        table["source_file"].to_pylist())
    history = json.loads(manifest_path(built["output"]).read_text())["history"]
    assert history[-1]["rows_added"] == 4


def test_new_file_with_existing_dates_is_refused_and_changes_nothing(built):
    # same dates as datos_enero.csv (2022) -> duplicates
    dup = built["root"] / "chistAFP_2024" / "copia_enero.csv"
    _write_csv(dup, HEADERS_A, 7, ";", "latin-1", "{day:02d}/{month:02d}/2022")
    out_before = built["output"].read_bytes()
    man_before = manifest_path(built["output"]).read_bytes()
    with pytest.raises(UpdateError, match="already present"):
        update(built["root"], built["output"])
    assert built["output"].read_bytes() == out_before
    assert manifest_path(built["output"]).read_bytes() == man_before
    assert not list(parts_dir(built["output"]).glob("*.tmp"))
    assert len(list(parts_dir(built["output"]).glob("*.parquet"))) == 4


def test_allow_overlap_accepts_the_file_with_a_warning(built):
    dup = built["root"] / "chistAFP_2024" / "copia_enero.csv"
    _write_csv(dup, HEADERS_A, 7, ";", "latin-1", "{day:02d}/{month:02d}/2022")
    report, total = update(built["root"], built["output"],
                           allow_overlap=True)
    assert total == built["total"] + 7
    assert any("overlap accepted" in w for w in report["update"]["warnings"])


def test_changed_file_replaces_only_its_own_rows(built):
    path = built["root"] / "chistAFP_2023" / "datos_2023.txt"
    # longer version of the same monthly file (5 -> 8 rows)
    _write_csv(path, HEADERS_B, 8, ",", "utf-8", "2023-01-{day:02d}")
    report, total = update(built["root"], built["output"])
    assert report["update"]["replaced"] == ["chistAFP_2023/datos_2023.txt"]
    assert report["update"]["rows_added"] == 3
    assert total == built["total"] + 3
    sources = pq.read_table(built["output"])["source_file"].to_pylist()
    assert sources.count("chistAFP_2023/datos_2023.txt") == 8
    assert len(sources) == total


def test_touched_but_identical_file_is_not_reparsed(built, monkeypatch):
    path = built["root"] / "chistAFP_2022" / "datos_enero.csv"
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    _forbid_parsing(monkeypatch)
    report, _ = update(built["root"], built["output"])
    assert report["update"]["replaced"] == []
    assert report["update"]["unchanged"] == 4


def test_rebuild_reparses_every_file(built):
    report, total = update(built["root"], built["output"], force=True)
    assert report["update"]["mode"] == "rebuild"
    assert len(report["update"]["replaced"]) == 4
    assert total == built["total"]


def test_missing_source_keeps_its_part_and_warns(built):
    gone = built["root"] / "chistAFP_2023" / "datos_2023.txt"
    gone.unlink()
    report, total = update(built["root"], built["output"])
    assert total == built["total"]
    assert report["update"]["missing_sources"] == [
        "chistAFP_2023/datos_2023.txt"]
    assert any("missing" in w for w in report["update"]["warnings"])


def test_deleted_output_is_rebuilt_from_parts_without_parsing(
        built, monkeypatch):
    built["output"].unlink()
    _forbid_parsing(monkeypatch)
    report, total = update(built["root"], built["output"])
    assert report["update"]["output_rebuilt"] is True
    assert pq.read_metadata(built["output"]).num_rows == total


def test_unusual_new_month_raises_sanity_warnings(built):
    # one new date with 3 rows / 3 AFPs, while previous dates have 1 row
    path = built["root"] / "chistAFP_2024" / "raro_2025.csv"
    lines = [";".join(HEADERS_A)]
    for afp in ("AFP-0", "AFP-1", "AFP-2"):
        row = ["15/01/2025", afp, "A", "ACC", "X", "Emisor", "CL", "CLP",
               "1", "1", "1", "G", "", "", "", "", "", ""]
        lines.append(";".join(row))
    path.write_text("\n".join(lines) + "\n", encoding="latin-1")
    report, _ = update(built["root"], built["output"])
    text = " ".join(report["update"]["warnings"])
    assert "rows vs" in text
    assert "combinations" in text


def test_failed_parse_leaves_previous_state_untouched(built, monkeypatch):
    _new_month(built["root"])
    out_before = built["output"].read_bytes()
    man_before = manifest_path(built["output"]).read_bytes()

    def boom(*a, **k):
        raise RuntimeError("disk error")
    monkeypatch.setattr(upd, "process_file", boom)
    with pytest.raises(RuntimeError):
        update(built["root"], built["output"])
    assert built["output"].read_bytes() == out_before
    assert manifest_path(built["output"]).read_bytes() == man_before
    assert not list(parts_dir(built["output"]).glob("*.tmp"))


def test_cli_default_is_incremental_and_dry_run_reports_status(
        built, capsys):
    new = _new_month(built["root"])
    code = cli_main(["--root", str(built["root"]),
                     "--output", str(built["output"]), "--dry-run"])
    out = capsys.readouterr().out
    assert code == 0
    assert "new 1, changed 0, unchanged 4" in out
    assert new.name in out
    assert pq.read_metadata(built["output"]).num_rows == built["total"]

    code = cli_main(["--root", str(built["root"]),
                     "--output", str(built["output"])])
    out = capsys.readouterr().out
    assert code == 0
    assert "Update summary:" in out
    assert f"+ new      chistAFP_2024/{new.name}" in out
    assert "rows added: 4" in out
    assert f"Total rows written: {built['total'] + 4}" in out

    code = cli_main(["--root", str(built["root"]),
                     "--output", str(built["output"])])
    out = capsys.readouterr().out
    assert "output rebuilt: no (up to date)" in out


def test_cli_refused_update_exits_nonzero(built, capsys):
    dup = built["root"] / "chistAFP_2024" / "copia_enero.csv"
    _write_csv(dup, HEADERS_A, 7, ";", "latin-1", "{day:02d}/{month:02d}/2022")
    code = cli_main(["--root", str(built["root"]),
                     "--output", str(built["output"])])
    assert code == 1
    assert "update refused" in capsys.readouterr().err


def test_first_build_and_backfill_do_not_raise_sanity_warnings(
        source_tree, tmp_path):
    output = tmp_path / "o" / "c.parquet"
    report, _ = update(source_tree, output)
    assert report["update"]["warnings"] == [] or all(
        "rows vs" not in w and "combinations" not in w
        for w in report["update"]["warnings"])
    # back-fill: an unusual file OLDER than the cached data is not compared
    path = source_tree / "chistAFP_2022" / "antiguo_2020.csv"
    lines = [";".join(HEADERS_A)]
    for afp in ("AFP-0", "AFP-1", "AFP-2"):
        lines.append(";".join(["15/01/2020", afp, "A", "ACC", "X", "E", "CL",
                               "CLP", "1", "1", "1", "G", "", "", "", "", "",
                               ""]))
    path.write_text("\n".join(lines) + "\n", encoding="latin-1")
    report, _ = update(source_tree, output)
    assert not any("combinations" in w for w in report["update"]["warnings"])
