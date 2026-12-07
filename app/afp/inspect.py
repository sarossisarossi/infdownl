"""Cheap file inspection: encoding, delimiter, header and <= 3 sample rows.

Source files can be heavy, so inspection never reads more than the header
plus the first 3 data rows of a text file (plus a small byte prefix used
only for encoding detection). Excel files are read with ``nrows=3``.
"""
from __future__ import annotations

import csv
import re
import itertools
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

MAX_SAMPLE_ROWS = 3
_SNIFF_BYTES = 8192
_EXCEL_SUFFIXES = {".xlsx", ".xls"}
_CANDIDATE_DELIMITERS = ";,\t|"


@dataclass
class FileInspection:
    """Result of inspecting a source file."""

    path: str
    encoding: Optional[str]
    delimiter: Optional[str]
    header: List[str] = field(default_factory=list)
    sample_rows: List[List[str]] = field(default_factory=list)
    # First undecodable-as-UTF-8 location (1-based line, 1-based byte column,
    # offending byte as hex) when a non-UTF-8 fallback was needed, else None.
    utf8_error: Optional[dict] = None


_HIGH_RE = re.compile(rb"[\x80-\xff]")
_C1_RE = re.compile(rb"[\x80-\x9f]")
_CP1252_UNDEFINED_RE = re.compile(rb"[\x81\x8d\x8f\x90\x9d]")


def _detect_encoding(path: Path) -> Tuple[str, Optional[dict]]:
    """Detect the encoding by scanning the *whole* file in one streamed pass.

    Returns ``(encoding, info)``. ``info`` is ``None`` for a valid UTF-8
    file. Otherwise it describes the non-UTF-8 fallback::

        line/column/byte      first byte that is not valid UTF-8
        invalid_lines         lines that are not valid UTF-8
        valid_utf8_lines      lines with non-ASCII text that ARE valid UTF-8
        mixed                 True if both kinds exist (mixed-encoding file,
                              decoding it with one codec corrupts text)
        undefined_cp1252      True if bytes cp1252 leaves undefined occur
                              (latin-1 is then used instead of cp1252)

    A prefix-only check would miss bad bytes appearing later in the file.
    """
    with open(path, "rb") as fh:
        bom = fh.read(3) == b"\xef\xbb\xbf"

    first = None
    invalid_lines = valid_utf8_lines = 0
    has_c1 = has_undefined = False
    with open(path, "rb") as fh:
        for lineno, raw in enumerate(fh, start=1):
            if not _HIGH_RE.search(raw):
                continue  # pure ASCII line
            try:
                raw.decode("utf-8")
                valid_utf8_lines += 1
            except UnicodeDecodeError as exc:
                invalid_lines += 1
                if first is None:
                    first = {
                        "line": lineno,
                        "column": exc.start + 1,
                        "byte": "0x%02x" % raw[exc.start],
                    }
                if _C1_RE.search(raw):
                    has_c1 = True
                    if _CP1252_UNDEFINED_RE.search(raw):
                        has_undefined = True

    if first is None:
        return ("utf-8-sig" if bom else "utf-8"), None
    encoding = "cp1252" if has_c1 and not has_undefined else "latin-1"
    info = dict(first)
    info.update(
        invalid_lines=invalid_lines,
        valid_utf8_lines=valid_utf8_lines,
        mixed=valid_utf8_lines > 0,
        undefined_cp1252=has_undefined,
    )
    return encoding, info


def _detect_delimiter(lines: List[str]) -> str:
    """Detect the delimiter from the sampled lines."""
    sample = "\n".join(lines)
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=_CANDIDATE_DELIMITERS)
        return dialect.delimiter
    except csv.Error:
        header = lines[0] if lines else ""
        counts = {d: header.count(d) for d in _CANDIDATE_DELIMITERS}
        best = max(counts, key=counts.get)
        return best if counts[best] > 0 else ";"


def _inspect_excel(path: Path) -> FileInspection:
    import pandas as pd

    df = pd.read_excel(path, nrows=MAX_SAMPLE_ROWS, dtype=str)
    header = [str(c) for c in df.columns]
    sample_rows = df.fillna("").astype(str).values.tolist()
    return FileInspection(
        path=str(path),
        encoding=None,
        delimiter=None,
        header=header,
        sample_rows=sample_rows,
    )


def inspect_file(path) -> FileInspection:
    """Inspect *path* reading only the header and the first 3 data rows.

    Returns a :class:`FileInspection` with the detected encoding and
    delimiter, the header names and at most 3 sample rows.
    """
    path = Path(path)
    if path.suffix.lower() in _EXCEL_SUFFIXES:
        return _inspect_excel(path)

    encoding, utf8_error = _detect_encoding(path)
    # Read at most MAX_SAMPLE_ROWS + 1 lines (header + 3 data rows).
    with open(path, "r", encoding=encoding, newline="") as fh:
        lines = list(itertools.islice(fh, MAX_SAMPLE_ROWS + 1))

    delimiter = _detect_delimiter(lines)
    rows = [row for row in csv.reader(lines, delimiter=delimiter)]
    header = rows[0] if rows else []
    sample_rows = rows[1 : MAX_SAMPLE_ROWS + 1]
    return FileInspection(
        path=str(path),
        encoding=encoding,
        delimiter=delimiter,
        header=header,
        sample_rows=sample_rows,
        utf8_error=utf8_error,
    )
