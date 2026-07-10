from datetime import date
from pathlib import Path

import pytest

from app.extract.dividendos import extract_dividendos

DIVIDENDOSBOLSA = Path("/mnt/data/projects/datappl/data/dividendosbolsa")


@pytest.fixture(scope="module")
def extracted():
    return extract_dividendos(DIVIDENDOSBOLSA)


def test_extract_reconciles_total_row_count(extracted):
    dividends_df, corp_df = extracted
    assert len(dividends_df) + len(corp_df) == 6052


def test_extract_classifies_cash_dividend_types(extracted):
    dividends_df, _ = extracted
    row = dividends_df[dividends_df["descrip_vc"] == "DIVIDENDO DEF. 78 $ 12,4850"].iloc[0]
    assert row["tipo"] == "definitivo"
    assert row["declared_currency"] == "CLP"
    assert row["declared_amount"] == pytest.approx(12.485)


def test_extract_classifies_usd_dividend_with_paid_amount_verbatim_clp(extracted):
    dividends_df, _ = extracted
    row = dividends_df[dividends_df["descrip_vc"] == "DIVIDENDO DEF. 47 US$ 0,216"].iloc[0]
    assert row["declared_currency"] == "USD"
    assert row["declared_amount"] == pytest.approx(0.216)
    assert row["paid_amount"] == pytest.approx(191.745)
    assert bool(row["fx_pending"]) is False


def test_extract_carves_out_stock_dividend_inkind(extracted):
    _, corp_df = extracted
    row = corp_df[corp_df["descrip_vc"] == "DIV. 1 RIOVILSA X 1 MOLYMET"].iloc[0]
    assert row["action_type"] == "stock_dividend_inkind"


def test_extract_classifies_rights_vs_bonus_issue(extracted):
    _, corp_df = extracted
    rights = corp_df[corp_df["descrip_vc"] == "EMISION 0.23834652 X 1 PAGADA A $45.108921"].iloc[0]
    assert rights["action_type"] == "rights_issue"
    bonus = corp_df[corp_df["descrip_vc"].str.contains(r"EMISION 0,1285300832 X 1 LIB", regex=False)].iloc[0]
    assert bonus["action_type"] == "bonus_issue"


def test_extract_classifies_forward_and_reverse_split(extracted):
    _, corp_df = extracted
    fwd = corp_df[corp_df["descrip_vc"] == "CANJE 5 X 1"].iloc[0]
    assert fwd["action_type"] == "forward_split"
    rev = corp_df[corp_df["descrip_vc"] == "CANJE 1 X 10"].iloc[0]
    assert rev["action_type"] == "reverse_split"


def test_extract_classifies_merger_and_spinoff(extracted):
    _, corp_df = extracted
    merger = corp_df[corp_df["descrip_vc"] == "FUSION 1 CENCOSUD X 1,1144 PARIS"].iloc[0]
    assert merger["action_type"] == "merger"
    spinoff = corp_df[corp_df["descrip_vc"] == "DIVISION 1 CAP        X 1 INVERCAP"].iloc[0]
    assert spinoff["action_type"] == "spinoff"
    assert spinoff["counterparty_nemo"] == "INVERCAP"


def test_extract_falls_back_to_manual_review_for_unmatched_prefix(extracted):
    _, corp_df = extracted
    row = corp_df[corp_df["descrip_vc"] == "1VICONTO+1EMILIANAX1CONCHATORO"].iloc[0]
    assert row["action_type"] == "manual_review"


def test_extract_nulls_sentinel_and_missing_fec_pago(extracted):
    dividends_df, corp_df = extracted
    assert not (dividends_df["fec_pago"].astype(str) == "0001-01-01").any()
    assert not (corp_df["fec_pago"].astype(str) == "0001-01-01").any()


def test_extract_dedup_seq_disambiguates_repeated_natural_key(extracted):
    dividends_df, _ = extracted
    afp = dividends_df[
        (dividends_df["nemo"] == "AFPCAPITAL") & (dividends_df["fec_lim"] == date(2006, 5, 9))
    ]
    assert len(afp) == 2
    assert sorted(afp["dedup_seq"]) == [0, 1]
    assert sorted(afp["paid_amount"]) == pytest.approx([0.015, 1.285])


def test_extract_no_fx_pending_in_todays_archive(extracted):
    dividends_df, _ = extracted
    assert dividends_df["fx_pending"].sum() == 0
