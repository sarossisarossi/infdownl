"""Chunked consolidation of the source files into a single parquet file."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from app.afp.discovery import find_source_files
from app.afp.inspect import inspect_file
from app.afp.mapping import map_headers
from app.afp.schema import (
    CANONICAL_COLUMNS,
    DATE_COLUMNS,
    NUMERIC_COLUMNS,
    SCHEMA,
    SOURCE_COLUMN,
)

class SourceFileError(Exception):
    """A source file could not be read; the message names file and line."""


MAX_DROPPED_LOGGED = 200
EXCEL_SUFFIXES = {".xlsx", ".xls"}
_NUMERIC_STRIP_RE = re.compile(r"[^\d\-.,]")
# Scientific notation such as 3.58e+07 (must be detected before stripping).
_SCIENTIFIC_RE = r"[+-]?(?:\d+\.?\d*|\.\d+)[eE][+-]?\d+"


def parse_dates(series: pd.Series) -> pd.Series:
    """Parse a date/datetime series to datetime64 for the date32 column."""
    if pd.api.types.is_datetime64_any_dtype(series):
        return series
    parsed = pd.to_datetime(
        series, errors="coerce", dayfirst=True, format="mixed"
    )
    if parsed.notna().sum() == 0 and len(series) > 0:
        # Some sources use ISO order (year first); retry without dayfirst.
        parsed = pd.to_datetime(
            series, errors="coerce", dayfirst=False, format="mixed"
        )
    return parsed


def parse_numerics(series: pd.Series) -> pd.Series:
    """Parse a numeric series that may use thousand/decimal separators."""
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce")
    stripped = series.astype("string").str.strip()
    scientific = stripped.str.fullmatch(_SCIENTIFIC_RE, na=False).to_numpy(bool)
    cleaned = stripped.str.replace(_NUMERIC_STRIP_RE, "", regex=True)

    def convert(text):
        if pd.isna(text):
            return np.nan
        if not text or text in {"-", ".", ",", "-."}:
            return np.nan
        if "," in text and "." in text:
            # Both separators: the rightmost one is the decimal separator.
            if text.rfind(",") > text.rfind("."):
                text = text.replace(".", "").replace(",", ".")
            else:
                text = text.replace(",", "")
        elif "," in text:
            parts = text.split(",")
            if len(parts) == 2 and len(parts[1]) != 3:
                text = text.replace(",", ".")
            else:
                text = text.replace(",", "")
        try:
            return float(text)
        except ValueError:
            return np.nan

    result = cleaned.map(convert).astype("float64")
    if scientific.any():
        result[scientific] = pd.to_numeric(
            stripped[scientific], errors="coerce"
        ).astype("float64").to_numpy()
    return result


def coerce_chunk(df: pd.DataFrame) -> pd.DataFrame:
    """Coerce a canonicalized chunk to the target dtypes (18 columns)."""
    df = df.copy()
    for col in DATE_COLUMNS:
        df[col] = parse_dates(df[col])
    for col in NUMERIC_COLUMNS:
        df[col] = parse_numerics(df[col])
    for col in CANONICAL_COLUMNS:
        if col not in DATE_COLUMNS and col not in NUMERIC_COLUMNS:
            df[col] = df[col].astype("string")
    return df


def _chunk_to_table(df: pd.DataFrame, source_file: str) -> pa.Table:
    df = df.copy()
    df[SOURCE_COLUMN] = source_file
    return pa.Table.from_pandas(df, schema=SCHEMA, preserve_index=False)


def _text_chunks(path: Path, encoding: str, delimiter: str, chunksize: int):
    return pd.read_csv(
        path,
        sep=delimiter,
        encoding=encoding,
        dtype=str,
        chunksize=chunksize,
        on_bad_lines="warn",
    )


def _excel_chunks(path: Path, chunksize: int):
    nrows = 0
    while True:
        df = pd.read_excel(
            path, skiprows=range(1, nrows + 1), nrows=chunksize, dtype=str
        )
        if df.empty:
            break
        yield df
        nrows += len(df)


def _display_path(path: Path, root: Optional[Path]) -> str:
    """Path used for ``source_file``/reports: relative to *root* if possible."""
    if root is not None:
        try:
            return str(path.relative_to(root))
        except ValueError:
            pass
    return str(path)


def process_file(path, writer, chunksize: int, root=None) -> dict:
    """Stream one source file into the parquet writer.

    Returns the per-file report entry (row count and mapping details).
    The ``source_file`` value written to the parquet is the path of the
    file relative to *root* (or the full path if *root* is not given).
    """
    path = Path(path)
    display = _display_path(path, Path(root) if root is not None else None)
    info = inspect_file(path)
    result = map_headers(info.header)

    if path.suffix.lower() in EXCEL_SUFFIXES:
        chunks = _excel_chunks(path, chunksize)
    else:
        chunks = _text_chunks(path, info.encoding, info.delimiter, chunksize)

    row_count = 0
    dropped: List[dict] = []
    try:
        row_count = _write_chunks(
            chunks, result, writer, display, row_count, dropped)
    except UnicodeDecodeError as exc:
        raise SourceFileError(
            f"{display}: cannot decode as {info.encoding} "
            f"(byte {exc.object[exc.start:exc.start + 1]!r}); "
            f"first invalid UTF-8 at {info.utf8_error}"
        ) from exc
    except pd.errors.ParserError as exc:
        raise SourceFileError(f"{display}: parse error: {exc}") from exc

    return {
        "file": display,
        "encoding": info.encoding,
        "utf8_error": info.utf8_error,
        "delimiter": info.delimiter,
        "row_count": row_count,
        "dropped_rows": {
            "count": len(dropped),
            "reason": "no parseable date and every other column empty "
                      "(non-data text lines, e.g. exporter error messages)",
            "rows": dropped[:MAX_DROPPED_LOGGED],
        },
        "mapping": result.mapping,
        "mapping_method": result.method,
        "unmapped_source_columns": result.unmapped_source_columns,
        "missing_canonical_columns": result.missing_canonical_columns,
    }


def _write_chunks(chunks, result, writer, display, row_count, dropped) -> int:
    non_date = [c for c in CANONICAL_COLUMNS if c not in DATE_COLUMNS]
    for chunk in chunks:
        chunk.columns = [str(c) for c in chunk.columns]
        chunk = chunk.rename(columns=result.mapping)
        for col in CANONICAL_COLUMNS:
            if col not in chunk.columns:
                chunk[col] = pd.Series(pd.NA, index=chunk.index, dtype="object")
        chunk = chunk[CANONICAL_COLUMNS]
        raw_dates = chunk[DATE_COLUMNS[0]].copy()
        chunk = coerce_chunk(chunk)

        # Non-data lines (e.g. "Error en conexion" written by the exporter)
        # parse as one text column: no date and every other column empty.
        junk = chunk[DATE_COLUMNS[0]].isna() & chunk[non_date].isna().all(axis=1)
        if junk.any():
            for idx in chunk.index[junk]:
                dropped.append({
                    # data-row position + header; approximate if the
                    # reader skipped blank lines before this point
                    "approx_line": int(idx) + 2,
                    "text": str(raw_dates.loc[idx])[:200],
                })
            chunk = chunk[~junk]

        table = _chunk_to_table(chunk, display)
        writer.write_table(table)
        row_count += len(chunk)
    return row_count


def plan_inspection(root, files=None) -> dict:
    """Inspect every source file under *root* without writing anything.

    Reads only the header and the first 3 rows of each file and returns a
    report-like dict with the detected encoding/delimiter and the header
    mapping that would be applied, flagging unmapped and missing columns.
    """
    root = Path(root)
    if files is None:
        files = find_source_files(root)
    entries: List[dict] = []
    for path in files:
        info = inspect_file(path)
        result = map_headers(info.header)
        entries.append({
            "file": _display_path(path, root),
            "encoding": info.encoding,
            "utf8_error": info.utf8_error,
            "delimiter": info.delimiter,
            "row_count": None,  # unknown until the file is fully read
            "header": info.header,
            "mapping": result.mapping,
            "mapping_method": result.method,
            "unmapped_source_columns": result.unmapped_source_columns,
            "missing_canonical_columns": result.missing_canonical_columns,
        })
    return {"root": str(root), "files": entries}


def _encoding_summary(files_report: List[dict]) -> dict:
    """Counts per encoding plus the files needing manual review."""
    counts: dict = {}
    for f in files_report:
        key = str(f["encoding"])
        counts[key] = counts.get(key, 0) + 1
    return {
        "by_encoding": counts,
        "non_utf8_files": [f["file"] for f in files_report
                           if f.get("utf8_error")],
        "mixed_encoding_files": [
            f["file"] for f in files_report
            if (f.get("utf8_error") or {}).get("mixed")],
    }


def consolidate(root, output, chunksize: int = 100_000,
                report_path=None) -> Tuple[dict, int]:
    """Consolidate every source file under *root* into *output*.

    Returns the report dict and the total number of rows written. The
    output directory is created if missing. Source files are never
    modified.
    """
    root = Path(root)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)

    files = find_source_files(root)
    files_report: List[dict] = []
    total_rows = 0

    with pq.ParquetWriter(str(output), SCHEMA, compression="snappy") as writer:
        for path in files:
            entry = process_file(path, writer, chunksize, root=root)
            files_report.append(entry)
            total_rows += entry["row_count"]

    report = {
        "root": str(root),
        "output": str(output),
        "chunksize": chunksize,
        "files": files_report,
        "total_rows": total_rows,
        "encoding_summary": _encoding_summary(files_report),
        "dropped_rows_total": sum(
            f["dropped_rows"]["count"] for f in files_report),
    }
    if report_path is not None:
        report_path = Path(report_path)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        with open(report_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2, ensure_ascii=False)
    return report, total_rows
