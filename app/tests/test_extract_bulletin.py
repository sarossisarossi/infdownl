from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from app.extract.bulletin import BulletinFormatError, EXPECTED_COLUMNS, extract_bulletin_table

FILESBB = Path("/mnt/data/projects/datappl/data/filesbb")


def test_extract_standard_bulletin():
    df = extract_bulletin_table(str(FILESBB / "ibd010218.pdf"), business_date=date(2018, 2, 1))

    assert list(df.columns) == ["Fecha"] + EXPECTED_COLUMNS
    assert len(df) > 90  # ~100 tickers on a typical trading day
    assert df["Nemo"].is_unique
    assert (df["Fecha"] == date(2018, 2, 1)).all()

    aesgener = df[df["Nemo"] == "AESGENER"].iloc[0]
    assert aesgener["Special"] == "(I)"
    assert aesgener["Volumen"] == 6255921
    assert aesgener["Cierre"] == pytest.approx(190.760)


def test_extract_anomalous_bulletin_raises():
    """ibd250123.pdf shipped a genuinely different 14-column format on every
    page, so there is no cleanly-extracted page to learn column anchors from
    and the whole document must stay flagged."""
    with pytest.raises(BulletinFormatError, match="no cleanly-extracted page"):
        extract_bulletin_table(str(FILESBB / "ibd250123.pdf"), business_date=date(2023, 1, 25))


def test_extract_recovers_missing_index_flag_column():
    """ibd020616.pdf: several rows lose the optional "(I)" flag column
    entirely (9 fields instead of 10) rather than rendering it blank."""
    df = extract_bulletin_table(str(FILESBB / "ibd020616.pdf"), business_date=date(2016, 6, 2))
    vspt = df[df["Nemo"] == "VSPT"].iloc[0]
    assert vspt["Special"] == "(I)"
    ventanas = df[df["Nemo"] == "VENTANAS"].iloc[0]
    assert ventanas["Special"] is None
    assert ventanas["Volumen"] == 3570
    assert ventanas["Cierre"] == pytest.approx(172.0)


def test_extract_page_rows_ignores_footer_split_across_cells():
    """On sparse pages a ticker name (or the footer text itself) can split
    across two cells -- e.g. 'Total'/'General' instead of 'Total General' in
    column 0 -- so the footer boundary must be checked across the whole row,
    not just column 0, or legal-notice text leaks in as fake ticker rows."""
    from app.extract.bulletin import _extract_page_rows

    class FakeTable:
        def __init__(self, rows):
            self._rows = rows

        def extract(self):
            return self._rows

    class FakeTables:
        def __init__(self, rows):
            self.tables = [FakeTable(rows)]

    class FakePage:
        def __init__(self, rows):
            self._rows = rows

        def find_tables(self, strategy):
            return FakeTables(self._rows)

    rows = [
        ["Nemo", "", "Volumen", "Monto", "Mayor", "Menor", "Medio", "Cierre", "Cond", "Var"],
        ["ZOFRI", "", "41.002", "15.841.054", "388,400", "384,350", "386,263", "388,370", "T", "1,97"],
        ["Total", "General", "", "1", "17.221.618.509", "", "", "", "", ""],
        ["I) Acc", "ión componente del Índice", "", "", "", "", "", "", "", ""],
    ]
    data_rows = _extract_page_rows(FakePage(rows))
    assert data_rows == [["ZOFRI", "", "41.002", "15.841.054", "388,400", "384,350", "386,263", "388,370", "T", "1,97"]]


def test_to_number_flags_merged_cell_instead_of_crashing():
    """A column-count-10 row can still have two numbers merged into a single
    cell (e.g. '41753353 102' from a real backfill run) -- must raise
    BulletinFormatError, not a bare ValueError that would crash the whole
    batch/backfill run partway through."""
    from app.extract.bulletin import _to_number

    with pytest.raises(BulletinFormatError, match="isn't a valid number"):
        _to_number("41753353 102", "some.pdf")


def test_extract_rescues_merged_row_via_column_anchors():
    """ibd060217.pdf: on the sparse last page, PyMuPDF's column clustering
    merges WATTS' Monto/Mayor/Menor/Medio values into a single cell. The
    anchor-based rescue must rebuild the row from the page's words, matching
    the values printed in the PDF."""
    df = extract_bulletin_table(str(FILESBB / "ibd060217.pdf"), business_date=date(2017, 2, 6))
    watts = df[df["Nemo"] == "WATTS"].iloc[0]
    assert watts["Volumen"] == 1100549
    assert watts["Monto"] == pytest.approx(1246878432)
    assert watts["Mayor"] == pytest.approx(1133.100)
    assert watts["Menor"] == pytest.approx(1132.700)
    assert watts["Medio"] == pytest.approx(1132.823)
    assert watts["Cierre"] == pytest.approx(1132.700)
    assert watts["Cond"] == "T"
    assert watts["Var"] == pytest.approx(2.76)


def test_extract_rescues_sparse_last_page_with_collapsed_columns():
    """ibd220420.pdf: the last page holds only two tickers, so the text
    strategy collapses the layout to 6 columns. Rescue must realign them --
    WATTS traded 513 shares for 486.955 CLP with only a Cierre price."""
    df = extract_bulletin_table(str(FILESBB / "ibd220420.pdf"), business_date=date(2020, 4, 22))
    watts = df[df["Nemo"] == "WATTS"].iloc[0]
    assert watts["Volumen"] == 513
    assert watts["Monto"] == pytest.approx(486955)
    assert pd.isna(watts["Mayor"]) and pd.isna(watts["Menor"]) and pd.isna(watts["Medio"])
    assert watts["Cierre"] == pytest.approx(950.0)


def test_extract_rescues_wide_value_crossing_reference_columns():
    """ibd010322.pdf: SQM-B's 18.991.134.592 Monto on the sparse last page is
    wider than any value on the reference pages, which defeats boundary-based
    re-extraction (its leading digit crosses into the Volumen column). The
    word-anchor rescue must keep the value whole."""
    df = extract_bulletin_table(str(FILESBB / "ibd010322.pdf"), business_date=date(2022, 3, 1))
    sqm = df[df["Nemo"] == "SQM-B"].iloc[0]
    assert sqm["Special"] == "(I)"
    assert sqm["Volumen"] == 368082
    assert sqm["Monto"] == pytest.approx(18991134592)
    assert sqm["Cierre"] == pytest.approx(51000.0)


def test_extract_no_trades_day_returns_empty_dataframe():
    """ibd301225.pdf (the 30-Dec-2025 half session): the bulletin prints
    'SIN MOVIMIENTO' in place of the table body -- a valid empty day, not a
    format anomaly to flag."""
    df = extract_bulletin_table(str(FILESBB / "ibd301225.pdf"), business_date=date(2025, 12, 30))
    assert df.empty
    assert list(df.columns) == ["Fecha"] + EXPECTED_COLUMNS


def test_extract_truncated_pdf_raises(tmp_path):
    """Truncated downloads are 'repaired' by PyMuPDF into 0-page documents
    instead of failing to open -- must flag as corrupt, not 'header missing'."""
    valid = fitz_bytes_of_blank_pdf()
    truncated_pdf = tmp_path / "truncated.pdf"
    truncated_pdf.write_bytes(valid[: len(valid) // 2])

    with pytest.raises(BulletinFormatError, match="truncated"):
        extract_bulletin_table(str(truncated_pdf), business_date=date(2025, 9, 17))


def fitz_bytes_of_blank_pdf() -> bytes:
    import fitz

    doc = fitz.open()
    doc.new_page()
    data = doc.tobytes()
    doc.close()
    return data


def test_extract_missing_header_raises(tmp_path):
    import fitz

    blank_pdf = tmp_path / "blank.pdf"
    doc = fitz.open()
    doc.new_page()
    doc.save(str(blank_pdf))
    doc.close()

    with pytest.raises(BulletinFormatError, match="header"):
        extract_bulletin_table(str(blank_pdf), business_date=date(2024, 1, 1))
