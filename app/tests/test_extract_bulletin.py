from datetime import date
from pathlib import Path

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
    with pytest.raises(BulletinFormatError, match="expected 10"):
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


def test_extract_flags_genuinely_merged_row():
    """ibd060217.pdf: WATTS' Monto/Mayor/Menor/Medio values are merged into a
    single cell by PyMuPDF's column clustering -- unrecoverable, must raise."""
    with pytest.raises(BulletinFormatError, match="WATTS"):
        extract_bulletin_table(str(FILESBB / "ibd060217.pdf"), business_date=date(2017, 2, 6))


def test_extract_missing_header_raises(tmp_path):
    import fitz

    blank_pdf = tmp_path / "blank.pdf"
    doc = fitz.open()
    doc.new_page()
    doc.save(str(blank_pdf))
    doc.close()

    with pytest.raises(BulletinFormatError, match="header"):
        extract_bulletin_table(str(blank_pdf), business_date=date(2024, 1, 1))
