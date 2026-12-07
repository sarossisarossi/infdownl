"""Tests for app.afp.inspect."""
from __future__ import annotations

import builtins
import itertools
from pathlib import Path

import pytest

from app.afp import inspect as inspect_module
from app.afp.inspect import inspect_file


@pytest.fixture
def utf8_semicolon_file(tmp_path):
    path = tmp_path / "sample.csv"
    lines = ["fecha;afp;tipo_de_fondo"]
    for i in range(10):
        lines.append(f"02/01/2022;AFP-{i};A")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def latin1_file(tmp_path):
    path = tmp_path / "latin.csv"
    content = "Fecha;Nombre del Emisor\n01/01/2022;Emisión Café\n"
    path.write_bytes(content.encode("latin-1"))
    return path


@pytest.fixture
def comma_file(tmp_path):
    path = tmp_path / "comma.txt"
    content = "fecha,afp\n2023-01-02,AFP-X\n2023-01-03,AFP-Y\n"
    path.write_text(content, encoding="utf-8")
    return path


class TestInspectFile:
    def test_detects_semicolon_and_utf8(self, utf8_semicolon_file):
        info = inspect_file(utf8_semicolon_file)
        assert info.encoding == "utf-8"
        assert info.delimiter == ";"
        assert info.header == ["fecha", "afp", "tipo_de_fondo"]

    def test_detects_latin1(self, latin1_file):
        info = inspect_file(latin1_file)
        assert info.encoding == "latin-1"
        assert info.delimiter == ";"
        assert info.header == ["Fecha", "Nombre del Emisor"]

    def test_detects_comma(self, comma_file):
        info = inspect_file(comma_file)
        assert info.encoding == "utf-8"
        assert info.delimiter == ","
        assert info.header == ["fecha", "afp"]

    def test_returns_at_most_3_sample_rows(self, utf8_semicolon_file):
        info = inspect_file(utf8_semicolon_file)
        assert len(info.sample_rows) == 3
        assert info.sample_rows[0] == ["02/01/2022", "AFP-0", "A"]

    def test_never_reads_more_than_header_plus_3_lines(
        self, utf8_semicolon_file, monkeypatch
    ):
        real_islice = itertools.islice
        observed = {}

        def spy_islice(iterable, *args):
            if args and len(args) == 1:
                observed["stop"] = args[0]
            return real_islice(iterable, *args)

        monkeypatch.setattr(inspect_module.itertools, "islice", spy_islice)
        info = inspect_file(utf8_semicolon_file)
        # The file has 11 lines, but inspection must stop after 4.
        assert observed.get("stop") == inspect_module.MAX_SAMPLE_ROWS + 1
        assert len(info.sample_rows) == 3

    def test_malformed_fifth_row_is_ignored(self, tmp_path):
        # A 5th data row that would break parsing must never be read.
        path = tmp_path / "bad5.csv"
        lines = ["a;b", "1;2", "3;4", "5;6", "7;8",
                 'BROKEN;"unterminated;row', "9;10"]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        info = inspect_file(path)
        assert len(info.sample_rows) == 3
        assert info.sample_rows == [["1", "2"], ["3", "4"], ["5", "6"]]

    def test_read_text_never_opens_file(self, utf8_semicolon_file,
                                        monkeypatch):
        real_open = builtins.open
        calls = []

        def spy_open(file, mode="r", *args, **kwargs):
            if Path(file) == utf8_semicolon_file:
                calls.append(mode)
            return real_open(file, mode, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", spy_open)
        inspect_file(utf8_semicolon_file)
        # One binary read (encoding sniff) + one text read (sample lines).
        assert "rb" in calls
        assert calls.count("r") == 1


def test_late_non_utf8_byte_reports_line(tmp_path):
    from app.afp.inspect import inspect_file

    lines = ["a;b\n"] + ["x;y\n"] * 5000 + ["NU\xd1OZ;1\n"]
    path = tmp_path / "late.csv"
    path.write_bytes("".join(lines).encode("latin-1"))
    info = inspect_file(path)
    assert info.encoding == "latin-1"
    assert info.utf8_error["line"] == 5002
    assert info.utf8_error["column"] == 3
    assert info.utf8_error["byte"] == "0xd1"
    assert info.utf8_error["invalid_lines"] == 1
    assert info.utf8_error["mixed"] is False


def test_cp1252_fallback_when_c1_bytes_present(tmp_path):
    from app.afp.inspect import inspect_file

    path = tmp_path / "c1.csv"
    path.write_bytes(b"a;b\nNU\xd1OZ;\x80\n")  # 0x80 = euro in cp1252
    assert inspect_file(path).encoding == "cp1252"


def test_mixed_encoding_file_is_flagged(tmp_path):
    from app.afp.inspect import inspect_file

    path = tmp_path / "mixed.csv"
    path.write_bytes(
        b"a;b\n" + "NU\u00d1OZ;1\n".encode("utf-8") + b"NU\xd1OZ;2\n")
    info = inspect_file(path)
    assert info.utf8_error["mixed"] is True
    assert info.utf8_error["valid_utf8_lines"] == 1
    assert info.utf8_error["invalid_lines"] == 1


def test_encoding_notes_levels():
    from app.afp.cli import encoding_notes

    clean = {"encoding": "latin-1", "utf8_error": {
        "line": 2, "column": 3, "byte": "0xd1", "invalid_lines": 4,
        "valid_utf8_lines": 0, "mixed": False, "undefined_cp1252": False}}
    mixed = {"encoding": "latin-1", "utf8_error": dict(
        clean["utf8_error"], mixed=True, valid_utf8_lines=2)}
    assert encoding_notes({"encoding": "utf-8", "utf8_error": None}) == []
    assert encoding_notes(clean)[0][0] == "note"
    assert encoding_notes(mixed)[0][0] == "WARNING"
