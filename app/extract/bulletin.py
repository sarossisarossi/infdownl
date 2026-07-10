"""Bulletin PDF -> DataFrame extraction, replacing dcmf.py/pdfboletinacsv.py's
tabula-based extraction with PyMuPDF's native table finder.

Bolsa de Santiago's daily bulletin PDF holds the stock-transaction summary as a
table spanning several pages, all sharing the header text ``TARGET_HEADER``.
Each page repeats a multi-line column header and ends with a "Total General"
footer on the last page of the run. ``strategy="text"`` (whitespace/alignment
based) is required here -- the default "lines" strategy expects ruling lines,
which this table doesn't have.

The text strategy clusters columns from whitespace, which fails on sparse
pages (typically the short last page of the run): with few rows to align,
adjacent columns get merged or a wide value gets split. Those pages are
rescued by ``_rescue_page``: it rebuilds rows directly from the page's words,
assigning each word to the column whose alignment anchor (numeric columns are
right-aligned, text columns left-aligned) it sits closest to. The anchors are
learned from the same document's cleanly-extracted pages, so the rescue never
guesses at the layout -- and rescued rows still go through the same
column-count and numeric validation as everything else, so a page that can't
be rebuilt confidently is flagged rather than loaded with wrong numbers.
"""

import statistics
from collections import defaultdict
from datetime import date

import fitz
import pandas as pd

TARGET_HEADER = "Resumen de Transacciones de Acciones"
EXPECTED_COLUMNS = ["Nemo", "Special", "Volumen", "Monto", "Mayor", "Menor", "Medio", "Cierre", "Cond", "Var"]

# Printed in place of the table body on days with zero stock trades (e.g. the
# half-session of 30-Dec-2025): a valid empty bulletin, not a format anomaly.
NO_TRADES_MARKER = "SIN MOVIMIENTO"
NUMERIC_COLUMN_INDEXES = [EXPECTED_COLUMNS.index(c) for c in ["Volumen", "Monto", "Mayor", "Menor", "Medio", "Cierre", "Var"]]

# Word-line clustering tolerance for _reconstruct_rows: the bulletin's row
# pitch is ~9pt, intra-row baseline jitter well under 1pt.
_LINE_GAP = 3.0


class BulletinFormatError(Exception):
    """Raised when a bulletin PDF doesn't match the expected table shape.

    Bulletins are extremely consistent, so an unrecognized shape that survives
    the anchor-based page rescue is treated as an anomaly for manual review
    rather than something to guess at -- see ibd250123.pdf, a single day that
    shipped 14 columns instead of 10.
    """


def find_header_pages(doc: fitz.Document, header_text: str = TARGET_HEADER) -> list[int]:
    return [i for i in range(doc.page_count) if header_text in doc[i].get_text("text")]


def _find_table(page: fitz.Page):
    tables = page.find_tables(strategy="text").tables
    return tables[0] if tables else None


def _slice_body(rows: list[list[str]]) -> list[list[str]] | None:
    """Rows strictly between the "Nemo" column-header row and the
    "Total General" footer; None if there is no "Nemo" row at all.
    """
    start = next((i for i, r in enumerate(rows) if r[0].strip() == "Nemo"), None)
    if start is None:
        return None
    # Checked across the whole row, not just column 0: on sparse pages a
    # ticker name (or this footer text itself) can split across two cells,
    # so "Total General" isn't reliably in the first cell.
    end = next((i for i, r in enumerate(rows) if "Total General" in " ".join(r)), len(rows))
    return rows[start + 1 : end]


INDEX_FLAG_TOKENS = ("(I)", "(ESP)")


def _normalize_row(row: list[str], pdf_path: str) -> list[str]:
    """Fix up rows PyMuPDF's whitespace-based column clustering gets slightly
    wrong. When a row has no "(I)"/"(ESP)" index-membership flag, that column
    sometimes isn't detected at all (9 fields instead of 10) rather than
    coming through as an empty cell -- safe to pad back in at position 1.

    Any other column count is unrecoverable in place (values genuinely merged
    across columns) and raises, which sends the page through _rescue_page.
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
        # Two adjacent cells' values merged into one (e.g. '41753353 102') --
        # same clustering root cause as the column-count mismatches, just
        # landing in a cell that happens to keep the right column count.
        raise BulletinFormatError(
            f"{pdf_path}: cell {value!r} isn't a valid number -- unrecognized/misaligned bulletin row, "
            "needs manual review"
        ) from None


def _validate_body(body: list[list[str]], pdf_path: str) -> list[list[str]]:
    """Normalize each body row and prove every numeric cell parses; raises
    BulletinFormatError otherwise. This is the gate both the primary
    extraction and the rescue path must pass before rows are trusted.
    """
    validated = []
    for row in body:
        normalized = _normalize_row(row, pdf_path)
        for i in NUMERIC_COLUMN_INDEXES:
            _to_number(normalized[i], pdf_path)
        validated.append(normalized)
    return validated


def _collect_anchor_samples(page: fitz.Page, table, rows: list[list[str]], samples: dict[int, list]) -> None:
    """From a cleanly-extracted page, record each body word's (x0, x1) under
    the column the table finder put it in, for _column_anchors to learn the
    document's column alignment positions."""
    start = next(i for i, r in enumerate(rows) if r[0].strip() == "Nemo")
    end = next((i for i, r in enumerate(rows) if "Total General" in " ".join(r)), len(rows))
    body_rows = table.rows[start + 1 : end]
    if not body_rows:
        return
    y0 = min(r.bbox[1] for r in body_rows)
    y1 = max(r.bbox[3] for r in body_rows)

    edges = sorted({round(x, 1) for c in table.cells if c for x in (c[0], c[2])})
    if len(edges) != len(EXPECTED_COLUMNS) + 1:
        return
    for wx0, wy0, wx1, wy1, _text, *_ in page.get_text("words"):
        if not (y0 - 1 <= (wy0 + wy1) / 2 <= y1 + 1):
            continue
        cx = (wx0 + wx1) / 2
        for k in range(len(EXPECTED_COLUMNS)):
            if edges[k] <= cx < edges[k + 1]:
                samples[k].append((wx0, wx1))
                break


def _column_anchors(samples: dict[int, list]) -> dict[int, tuple[str, float]]:
    """Per column: the alignment side with the smaller positional spread and
    its median x. Numeric columns come out right-aligned ("R"), Nemo/flag
    left-aligned ("L") -- but this is measured, not assumed, so it also holds
    for layout variants across the 2016-2026 archive.
    """
    anchors = {}
    for k, words in samples.items():
        if not words:
            continue
        x0s = [w[0] for w in words]
        x1s = [w[1] for w in words]
        if statistics.pstdev(x0s) <= statistics.pstdev(x1s):
            anchors[k] = ("L", statistics.median(x0s))
        else:
            anchors[k] = ("R", statistics.median(x1s))
    return anchors


def _reconstruct_rows(page: fitz.Page, anchors: dict[int, tuple[str, float]]) -> list[list[str]]:
    """Rebuild the page as rows of len(EXPECTED_COLUMNS) cells straight from
    its words: cluster words into lines by y, then drop each word into the
    column whose alignment anchor is nearest. Unlike edge-based re-extraction,
    a value wider than anything seen on the reference pages can't end up
    split or shifted -- its aligned edge still sits on the anchor.
    """
    words = sorted(page.get_text("words"), key=lambda w: (w[1] + w[3]) / 2)
    lines: list[list] = []
    prev_cy = None
    for w in words:
        cy = (w[1] + w[3]) / 2
        if prev_cy is None or cy - prev_cy > _LINE_GAP:
            lines.append([])
        lines[-1].append(w)
        prev_cy = cy

    rows = []
    for line in lines:
        row = [""] * len(EXPECTED_COLUMNS)
        for wx0, _wy0, wx1, _wy1, text, *_ in sorted(line, key=lambda w: w[0]):
            col = min(
                anchors,
                key=lambda k: abs(wx0 - anchors[k][1]) if anchors[k][0] == "L" else abs(wx1 - anchors[k][1]),
            )
            row[col] = f"{row[col]} {text}".strip()
        rows.append(row)
    return rows


def _rescue_page(page: fitz.Page, anchors: dict[int, tuple[str, float]], pdf_path: str) -> list[list[str]]:
    """Re-extract a page whose table-finder output failed validation, using
    word-to-anchor assignment. Raises BulletinFormatError if the document has
    no cleanly-extracted page to learn anchors from, or if the rebuilt rows
    still don't validate -- flagging beats loading wrong numbers.
    """
    # Every column except the optional index flag must have an anchor.
    required = set(range(len(EXPECTED_COLUMNS))) - {EXPECTED_COLUMNS.index("Special")}
    if not required <= set(anchors):
        raise BulletinFormatError(
            f"{pdf_path}: page {page.number} failed extraction and no cleanly-extracted page "
            "provides column anchors to rescue it -- needs manual review"
        )

    body = _slice_body(_reconstruct_rows(page, anchors))
    if body is None:
        raise BulletinFormatError(
            f"{pdf_path}: page {page.number} failed extraction and its rescue found no 'Nemo' "
            "header row -- needs manual review"
        )
    # A body line whose Nemo cell is empty but that still carries text means a
    # row was torn apart (e.g. its words landed on two y-lines); dropping it
    # would silently lose a ticker, so flag instead.
    for row in body:
        if not row[0].strip() and any(cell.strip() for cell in row):
            raise BulletinFormatError(
                f"{pdf_path}: page {page.number} rescue produced an orphan line {row!r} "
                "-- needs manual review"
            )
    return _validate_body([r for r in body if r[0].strip()], pdf_path)


def _extract_page_rows(page: fitz.Page) -> list[list[str]] | None:
    """Primary per-page extraction via the table finder. Returns the raw
    (unvalidated) body rows, or None if the page needs rescuing because no
    "Nemo" header row was found."""
    table = _find_table(page)
    if table is None:
        return []
    body = _slice_body(table.extract())
    if body is None:
        return None
    return [r for r in body if r[0].strip() != ""]


def extract_bulletin_table(pdf_path: str, business_date: date, header_text: str = TARGET_HEADER) -> pd.DataFrame:
    """Extract the stock-transaction summary table from a bulletin PDF.

    Days with zero stock trades (the bulletin prints NO_TRADES_MARKER in
    place of the table body) return an empty DataFrame.

    Raises BulletinFormatError if the file is corrupt, the header text is
    missing, no data rows are found on a day that did have trades, or a page
    fails validation and can't be rescued via column anchors from the
    document's cleanly-extracted pages.
    """
    try:
        doc = fitz.open(pdf_path)
    except Exception as e:
        raise BulletinFormatError(f"{pdf_path}: cannot open as PDF ({e}) -- corrupted/truncated download") from None
    try:
        if doc.page_count == 0:
            # PyMuPDF "repairs" truncated downloads into empty documents
            # instead of refusing to open them.
            raise BulletinFormatError(f"{pdf_path}: PDF has 0 pages -- corrupted/truncated download, re-download it")

        pages = find_header_pages(doc, header_text)
        if not pages:
            raise BulletinFormatError(f"header {header_text!r} not found in {pdf_path}")

        bodies: dict[int, list[list[str]]] = {}
        failed_pages: list[int] = []
        anchor_samples: dict[int, list] = defaultdict(list)
        for i in pages:
            table = _find_table(doc[i])
            if table is None:
                bodies[i] = []
                continue
            rows = table.extract()
            body = _slice_body(rows)
            if body is None:
                failed_pages.append(i)
                continue
            try:
                bodies[i] = _validate_body([r for r in body if r[0].strip() != ""], pdf_path)
            except BulletinFormatError:
                failed_pages.append(i)
                continue
            _collect_anchor_samples(doc[i], table, rows, anchor_samples)

        if failed_pages:
            anchors = _column_anchors(anchor_samples)
            for i in failed_pages:
                bodies[i] = _rescue_page(doc[i], anchors, pdf_path)

        all_rows = [row for i in pages for row in bodies[i]]
        no_trades_day = not all_rows and any(NO_TRADES_MARKER in doc[i].get_text("text") for i in pages)
    finally:
        doc.close()

    if not all_rows and not no_trades_day:
        raise BulletinFormatError(f"no data rows extracted from {pdf_path}")

    df = pd.DataFrame(all_rows, columns=EXPECTED_COLUMNS)
    df.insert(0, "Fecha", business_date)
    return _clean(df, pdf_path)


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
