"""Tests for the AFP extract helper (app.afp.extract)."""
from __future__ import annotations

import json
from datetime import date

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pytest

from app.afp import extract as ex


@pytest.fixture
def parquet(tmp_path):
    rows = []
    afps = ["cup", "hab", "cap"]
    for i in range(60):
        rows.append({
            "fecha": date(2021 + (i // 6) % 2, (i % 6) + 1, 28),
            "afp": afps[(i // 2) % 3],
            "tipo_de_fondo": "AB"[i % 2],
            "tipo_de_instrumento": ["ACC", "BTU", "BTP", "CFI"][i % 4],
            "inversion": 1.5 * i,
            "nombre_del_emisor": "COMPAÑIA",
        })
    table = pa.Table.from_pylist(rows)
    path = tmp_path / "c.parquet"
    pq.write_table(table, path)
    return path, rows


def run(parquet_path, tmp_path, *argv):
    out = tmp_path / "o.csv"
    code = ex.main(["--input", str(parquet_path), "--out", str(out), *argv])
    return code, out


def read(out):
    return pacsv.read_csv(
        out, parse_options=pacsv.ParseOptions(delimiter=";")).to_pylist()


def test_no_filter_returns_everything(parquet, tmp_path):
    path, rows = parquet
    code, out = run(path, tmp_path)
    assert code == 0 and len(read(out)) == len(rows)


def test_or_inside_field_and_between_fields(parquet, tmp_path):
    path, rows = parquet
    code, out = run(path, tmp_path, "--afp", "cup;hab", "--instrumento", "ACC")
    got = read(out)
    want = [r for r in rows if r["afp"] in ("cup", "hab")
            and r["tipo_de_instrumento"] == "ACC"]
    assert code == 0 and len(got) == len(want) > 0
    assert {r["afp"] for r in got} <= {"cup", "hab"}
    assert {r["tipo_de_instrumento"] for r in got} == {"ACC"}


def test_case_insensitive_and_wildcard(parquet, tmp_path):
    path, rows = parquet
    code, out = run(path, tmp_path, "--afp", "CUP", "--instrumento", "bt*")
    got = read(out)
    want = [r for r in rows if r["afp"] == "cup"
            and r["tipo_de_instrumento"].startswith("BT")]
    assert len(got) == len(want) > 0


@pytest.mark.parametrize("fecha,pred", [
    ("2021", lambda d: d.year == 2021),
    ("2022-03", lambda d: (d.year, d.month) == (2022, 3)),
    ("2021-02..2021-04", lambda d: d.year == 2021 and 2 <= d.month <= 4),
    ("2021-01-28;2022-06-28", lambda d: d in (date(2021, 1, 28), date(2022, 6, 28))),
    ("28/05/2021", lambda d: d == date(2021, 5, 28)),
])
def test_date_filters(parquet, tmp_path, fecha, pred):
    path, rows = parquet
    code, out = run(path, tmp_path, "--fecha", fecha, "--count")
    want = [r for r in rows if pred(r["fecha"])]
    code, out = run(path, tmp_path, "--fecha", fecha)
    assert len(read(out)) == len(want) > 0


def test_unknown_value_is_rejected_with_suggestion(parquet, tmp_path, capsys):
    path, _ = parquet
    code, out = run(path, tmp_path, "--afp", "cupp")
    assert code == 2 and not out.exists()
    assert "Did you mean: cup" in capsys.readouterr().err


def test_bad_date_is_rejected(parquet, tmp_path, capsys):
    path, _ = parquet
    code, _ = run(path, tmp_path, "--fecha", "ayer")
    assert code == 2
    assert "cannot understand" in capsys.readouterr().err


def test_nothing_matched_writes_no_file(parquet, tmp_path):
    path, _ = parquet
    code, out = run(path, tmp_path, "--fondo", "A", "--instrumento", "CFI",
                    "--afp", "hab", "--fecha", "2030")
    assert code == 1 and not out.exists()


def test_limit_count_and_parquet_output(parquet, tmp_path, capsys):
    path, rows = parquet
    code, out = run(path, tmp_path, "--limit", "5")
    assert len(read(out)) == 5
    code = ex.main(["--input", str(path), "--afp", "cap", "--count"])
    assert code == 0 and f"Matching rows: {sum(r['afp']=='cap' for r in rows)}" \
        in capsys.readouterr().out
    pout = tmp_path / "x.parquet"
    code = ex.main(["--input", str(path), "--afp", "cap", "--out", str(pout)])
    assert code == 0 and pq.read_metadata(pout).num_rows == 20


def test_csv_keeps_accents_with_bom(parquet, tmp_path):
    path, _ = parquet
    code, out = run(path, tmp_path, "--limit", "1")
    raw = out.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert "COMPAÑIA".encode("utf-8") in raw


def test_list_values(parquet, capsys):
    path, _ = parquet
    assert ex.main(["--input", str(path), "--list-values"]) == 0
    out = capsys.readouterr().out
    assert "cap cup hab" in out and "ACC BTP BTU CFI" in out
    assert "2021-01-28 .. 2022-06-28" in out


def test_ask_translates_words_with_a_fake_llm(parquet, tmp_path, capsys):
    path, rows = parquet
    seen = {}

    def fake(system, user):
        seen["user"] = user
        return "```json\n" + json.dumps({
            "afp": ["cup", "hab"], "fondo": None, "instrumento": ["ACC"],
            "fecha": ["2022"], "unmatched": ["xyz"]}) + "\n```"

    out = tmp_path / "o.csv"
    code = ex.main(["--input", str(path), "--out", str(out), "--ask",
                    "acciones de cuprum y habitat el 2022"], llm_caller=fake)
    got = read(out)
    want = [r for r in rows if r["afp"] in ("cup", "hab")
            and r["tipo_de_instrumento"] == "ACC" and r["fecha"].year == 2022]
    assert code == 0 and len(got) == len(want) > 0
    text = capsys.readouterr().out
    assert "same as: python -m app.afp.extract" in text and "xyz" in text
    # only codes and the question were sent, never data rows
    assert "COMPAÑIA" not in seen["user"] and "1.5" not in seen["user"]


def test_ask_with_invented_code_is_rejected(parquet, tmp_path, capsys):
    path, _ = parquet
    fake = lambda s, u: json.dumps({"afp": ["zzz"], "fondo": None,
                                    "instrumento": None, "fecha": None})
    code = ex.main(["--input", str(path), "--out", str(tmp_path / "o.csv"),
                    "--ask", "algo"], llm_caller=fake)
    assert code == 2 and "no value matches" in capsys.readouterr().err


def test_explicit_flags_override_llm(parquet, tmp_path):
    path, rows = parquet
    fake = lambda s, u: json.dumps({"afp": ["cup"], "fondo": None,
                                    "instrumento": None, "fecha": None})
    out = tmp_path / "o.csv"
    ex.main(["--input", str(path), "--out", str(out), "--afp", "hab",
             "--ask", "cuprum"], llm_caller=fake)
    assert {r["afp"] for r in read(out)} == {"hab"}


def test_ask_without_package_or_key_gives_clear_error(parquet, tmp_path,
                                                      capsys, monkeypatch):
    path, _ = parquet
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    code = ex.main(["--input", str(path), "--out", str(tmp_path / "o.csv"),
                    "--ask", "algo"])
    assert code == 2
    err = capsys.readouterr().err
    assert "anthropic" in err or "ANTHROPIC_API_KEY" in err
