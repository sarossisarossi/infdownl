"""Bulletin PDF -> DataFrame extraction, replacing dcmf.py/pdfboletinacsv.py's
tabula-based extraction with PyMuPDF's native table finder.

Bolsa de Santiago's daily bulletin PDF holds the stock-transaction summary as a
table spanning several pages, all sharing the header text ``TARGET_HEADER``.
Each page repeats a multi-line column header and ends with a "Total General"
footer on the last page of the run. ``strategy="text"`` (whitespace/alignment
based) is required here -- the default "lines" strategy expects ruling lines,
which this table doesn't have.
"""

from datetime import date

import fitz
import pandas as pd

TARGET_HEADER = "Resumen de Transacciones de Acciones"
EXPECTED_COLUMNS = ["Nemo", "Special", "Volumen", "Monto", "Mayor", "Menor", "Medio", "Cierre", "Cond", "Var"]


class BulletinFormatError(Exception):
    """Raised when a bulletin PDF doesn't match the expected table shape.

    Bulletins are extremely consistent (~93% of a random sample extract
    cleanly), so an unrecognized shape is treated as an anomaly for manual
    review rather than something to guess at -- see ibd250123.pdf, a single
    day that shipped 14 columns instead of 10.
    """


def find_header_pages(doc: fitz.Document, header_text: str = TARGET_HEADER) -> list[int]:
    return [i for i in range(doc.page_count) if header_text in doc[i].get_text("text")]


def _extract_page_rows(page: fitz.Page) -> list[list[str]]:
    tables = page.find_tables(strategy="text").tables
    if not tables:
        return []
    rows = tables[0].extract()

    start = next((i for i, r in enumerate(rows) if r[0].strip() == "Nemo"), None)
    if start is None:
        return []
    # Checked across the whole row, not just column 0: on sparse pages a
    # ticker name (or this footer text itself) can split across two cells,
    # so "Total General" isn't reliably in the first cell.
    end = next((i for i, r in enumerate(rows) if "Total General" in " ".join(r)), len(rows))

    body = rows[start + 1 : end]
    return [r for r in body if r[0].strip() != ""]


INDEX_FLAG_TOKENS = ("(I)", "(ESP)")


def _normalize_row(row: list[str], pdf_path: str) -> list[str]:
    """Fix up rows PyMuPDF's whitespace-based column clustering gets slightly
    wrong. When a row has no "(I)"/"(ESP)" index-membership flag, that column
    sometimes isn't detected at all (9 fields instead of 10) rather than
    coming through as an empty cell -- safe to pad back in at position 1.

    Any other column count is treated as unrecoverable (values genuinely
    merged across columns, e.g. a large Monto swallowing the next column on
    some 2016/2017 bulletins) and bubbles up as a BulletinFormatError instead
    of risking silently wrong numbers.
    """
    if len(row) == len(EXPECTED_COLUMNS):
        return row
    if len(row) == len(EXPECTED_COLUMNS) - 1:
        return [row[0], ""] + row[1:]
    raise BulletinFormatError(
        f"{pdf_path}: row for {row[0]!r} has {len(row)} columns, expected {len(EXPECTED_COLUMNS)} "
        "-- unrecognized/misaligned bulletin row, needs manual review"
    )


def _extract_flag_from_nemo(df: pd.DataFrame) -> pd.DataFrame:
    """Recover an index-flag token that ended up appended to Nemo instead of
    its own column (happens on the same rows _normalize_row pads)."""
    df = df.copy()
    for token in INDEX_FLAG_TOKENS:
        suffix = f" {token}"
        mask = df["Nemo"].str.endswith(suffix) & df["Special"].isna()
        df.loc[mask, "Special"] = token
        df.loc[mask, "Nemo"] = df.loc[mask, "Nemo"].str[: -len(suffix)]
    return df


def _to_number(value: str, pdf_path: str) -> float | None:
    value = value.strip()
    if not value:
        return None
    try:
        return float(value.replace(".", "").replace(",", "."))
    except ValueError:
        # Same root cause as the column-count mismatches _normalize_row
        # catches (PyMuPDF's column clustering merging two adjacent cells'
        # values), just landing in a cell that happens to keep the right
        # column count -- e.g. '41753353 102' instead of two separate cells.
        raise BulletinFormatError(
            f"{pdf_path}: cell {value!r} isn't a valid number -- unrecognized/misaligned bulletin row, "
            "needs manual review"
        ) from None


def _clean(df: pd.DataFrame, pdf_path: str) -> pd.DataFrame:
    df = df.copy()
    for col in ["Volumen", "Monto", "Mayor", "Menor", "Medio", "Cierre", "Var"]:
        df[col] = df[col].map(lambda v: _to_number(v, pdf_path))
    df["Nemo"] = df["Nemo"].str.strip()
    df["Special"] = df["Special"].str.strip().replace("", None)
    df["Cond"] = df["Cond"].str.strip()
    df = _extract_flag_from_nemo(df)
    df["Cierre"] = df["Cierre"].fillna(df["Monto"] / df["Volumen"])
    return df.reset_index(drop=True)


def extract_bulletin_table(pdf_path: str, business_date: date, header_text: str = TARGET_HEADER) -> pd.DataFrame:
    """Extract the stock-transaction summary table from a bulletin PDF.

    Raises BulletinFormatError if the header text is missing, no data rows are
    found, or the extracted column count doesn't match EXPECTED_COLUMNS.
    """
    doc = fitz.open(pdf_path)
    try:
        pages = find_header_pages(doc, header_text)
        if not pages:
            raise BulletinFormatError(f"header {header_text!r} not found in {pdf_path}")

        all_rows: list[list[str]] = []
        for i in pages:
            all_rows.extend(_extract_page_rows(doc[i]))
    finally:
        doc.close()

    if not all_rows:
        raise BulletinFormatError(f"no data rows extracted from {pdf_path}")

    all_rows = [_normalize_row(row, pdf_path) for row in all_rows]

    df = pd.DataFrame(all_rows, columns=EXPECTED_COLUMNS)
    df.insert(0, "Fecha", business_date)
    return _clean(df, pdf_path)
