"""Dividendos Bolsa JSON -> two clean DataFrames (dividends, corporate actions).

Bolsa de Santiago's `getDividendos` endpoint returns one JSON file per ticker
(`payload.listaResult[]`), mixing cash dividends with other corporate actions
(share issues, spin-offs, mergers, splits) in the same free-text `descrip_vc`
field -- there is no structured type field in the source at all.

Classification is a fixed set of prefix/keyword rules validated against the
real 86-file archive (6,052 rows): ~5,670 rows are cash dividends, ~387 are
other corporate actions, routed to two separate outputs. Ambiguous or
unrecognized descrip_vc text routes to 'manual_review' -- it never raises.
`DividendosFormatError` is reserved for structurally malformed JSON (a
missing payload/listaResult, or a row missing a required raw key).
"""

import json
import re
from datetime import date, datetime
from pathlib import Path

import pandas as pd

REQUIRED_RAW_KEYS = [
    "descrip_vc", "fec_lim", "nemo",
    "num_acc_ant", "num_acc_der", "num_acc_nue", "pre_ant_vc", "pre_ex_vc", "val_acc",
]
# 'fec_pago' and 'moneda' are sometimes entirely absent from a row (not just
# empty) -- confirmed in the real archive (438 rows have no 'moneda' key at
# all) -- so they're read via .get(), not required.

CURRENCY_RE = re.compile(r"(US\$|EURO|\$)")
AMOUNT_RE = re.compile(r"(US\$|EURO|\$)\s*([\d.,]+)")
SENTINEL_DATE_PREFIXES = ("0001-", "0000-", "1899-")

CORP_RIGHTS_RE = re.compile(r"^(EMIS|EMISION|EM\.|EMI\.|EP\b|E\.)")
CORP_FUSION_RE = re.compile(r"^(FUSION|CANJE\s+FUS|CNJE\s+FUSION|CA\s+FUS|C\.\s*FUS)")
CORP_SPINOFF_RE = re.compile(r"^(DIVISION|DIVIS)")
CORP_CANJE_RE = re.compile(r"^(CANJE|CNJE)")
DIV_PREFIX_RE = re.compile(r"^(D?DIVIDENDO|I?VIDENDO|DIVID|DIV\.|DIV\b|DIVIDEN)")  # tolerates source typos dDIVIDENDO / IVIDENDO
REPARTO_RE = re.compile(r"^(REPARTO|REPAR)")
RATIO_RE = re.compile(r"(?P<new>\d[\d.,]*)\s*(?:[A-Z][A-Z0-9\-\./]*\s*)?X\s*(?P<old>\d[\d.,]*)")
X_TOKEN_RE = re.compile(r"\bX\b")
# Stock payments: the company pays in shares. "EN ACCIONES <STOCK> <qty>"
# (given stock optional) and "REPARTO <qty> <STOCK> X1 <origin>".
STOCK_PAY_RE = re.compile(r"\bEN ACC\w*\.?\s+(?:(?P<given>[A-Z][A-Z0-9\-]*)\s+)?(?P<qty>\d[\d.,]*)")
REPARTO_SHARES_RE = re.compile(r"^REPAR\w*\s+(?P<qty>\d[\d.,]*)\s+(?P<given>[A-Z][A-Z0-9\-]*)\s+X\s*1\b")
COUNTERPARTY_RE = re.compile(
    r"(?P<sym1>[A-Z][A-Z0-9\-\.]*)?\s*\d*[\d.,]*\s*X\s*\d*[\d.,]*\s*(?P<sym2>[A-Z][A-Z0-9\-\. ,]*)?"
)


class DividendosFormatError(Exception):
    """Raised only when a JSON file itself is malformed (missing payload/
    listaResult, or a row missing a required raw key) -- classification
    ambiguity is handled by routing to manual_review, not raising."""


def normalize_nemo(nemo: str) -> str:
    """Canonical form for matching against stocks.nemo AND for any newly
    created stocks.nemo: collapse whitespace/underscore runs to a single
    underscore, uppercase. 'LAS CONDES' and 'LAS_CONDES' both -> 'LAS_CONDES'.
    """
    return re.sub(r"[ _]+", "_", nemo.strip().upper())


def normalize_descrip(descrip: str) -> str:
    return re.sub(r"\s+", " ", descrip.upper()).strip()


def _parse_chilean_number(text: str) -> float | None:
    """Best-effort Chilean-format number parser.

    Documented ambiguity: a lone '.' with no ',' is genuinely ambiguous
    between a thousands separator ('1.234' == 1234) and a legacy decimal
    point used in some pre-2000 rows in this same feed ('$0.50' == 0.5).
    Heuristic: '.' is treated as a thousands separator only when every group
    after the first is exactly 3 digits AND there's more than one such group
    (a real '1.234.567' grouping pattern); a single '.' with any other digit
    count is treated as a decimal point. Only feeds declared_amount, never
    paid_amount (which is val_acc verbatim), so low-stakes if imperfect on
    an edge case.
    """
    text = text.strip()
    if not text:
        return None
    has_comma, has_period = "," in text, "." in text
    if has_comma and has_period:
        text = text.replace(".", "").replace(",", ".")
    elif has_comma:
        text = text.replace(",", ".")
    elif has_period:
        parts = text.split(".")
        if len(parts) > 2 and all(len(p) == 3 for p in parts[1:]):
            text = text.replace(".", "")
    return float(text)


def parse_currency_amount(descrip_norm: str) -> tuple[str | None, float | None]:
    m = AMOUNT_RE.search(descrip_norm)
    if not m:
        return None, None
    symbol, amount_text = m.groups()
    currency = {"US$": "USD", "EURO": "EUR", "$": "CLP"}[symbol]
    try:
        return currency, _parse_chilean_number(amount_text)
    except ValueError:
        return currency, None


def classify_dividend_tipo(descrip_norm: str) -> str:
    if "OPT" in descrip_norm:
        return "optativo"
    if "PROV" in descrip_norm:
        return "provisorio"
    if "DEF" in descrip_norm:
        return "definitivo"
    if "ADIC" in descrip_norm:
        return "adicional"
    if "EVEN" in descrip_norm:
        return "eventual"
    if REPARTO_RE.match(descrip_norm):
        return "reparto_capital"
    return "generico"


def _parse_ratio(descrip_norm: str) -> tuple[float | None, float | None]:
    m = RATIO_RE.search(descrip_norm)
    if not m:
        return None, None
    try:
        return _parse_chilean_number(m.group("new")), _parse_chilean_number(m.group("old"))
    except ValueError:
        return None, None


def _extract_counterparty(descrip_norm: str, own_nemo_norm: str) -> str | None:
    """The two bare symbol tokens flanking the ratio's 'X'; whichever one
    does NOT normalize-equal the row's own nemo.

    Known, documented limitation: some real rows have neither token equal
    the row's own nemo (a holding company's printed name differs from its
    ticker, e.g. ALMENDRAL's "DIVISION 1 PACIF.X 1 CHILQUINT" -- neither
    token is "ALMENDRAL"). In that case this falls back to the post-X token
    deterministically; the row keeps classification_source='auto' so it's
    easy to find later for manual review (see the reconciliation query in
    the development plan: rows whose counterparty_nemo doesn't resolve
    against stocks.nemo).
    """
    m = COUNTERPARTY_RE.search(descrip_norm)
    if not m:
        return None
    sym1 = (m.group("sym1") or "").strip(" .")
    sym2 = (m.group("sym2") or "").strip(" .")
    if sym1 and normalize_nemo(sym1) != own_nemo_norm:
        return sym1
    if sym2 and normalize_nemo(sym2) != own_nemo_norm:
        return sym2
    return sym2 or sym1 or None


def _stock_payment(qty_text: str, given: str | None) -> dict:
    """A dividend paid in shares: origin stock receives `given` stock at
    `qty` per share (ratio_new = qty, ratio_old = 1)."""
    return {
        "bucket": "corp_action", "action_type": "stock_dividend_inkind",
        "ratio_new": _parse_chilean_number(qty_text), "ratio_old": 1.0,
        "counterparty_nemo": normalize_nemo(given) if given else None,
    }


def classify_row(descrip_raw: str, own_nemo_norm: str) -> dict:
    """Classify one row's descrip_vc. Returns a dict with key "bucket"
    ("dividend" or "corp_action") plus bucket-specific fields.
    """
    d = normalize_descrip(descrip_raw)

    if CORP_RIGHTS_RE.match(d):
        if "LIB" in d:
            # Bonus shares of the same company: the stock given is the origin itself.
            ratio_new, ratio_old = _parse_ratio(d)
            return {
                "bucket": "corp_action", "action_type": "bonus_issue",
                "ratio_new": ratio_new, "ratio_old": ratio_old,
                "counterparty_nemo": own_nemo_norm,
            }
        return {
            "bucket": "corp_action", "action_type": "rights_issue",
            "ratio_new": None, "ratio_old": None, "counterparty_nemo": None,
        }
    if CORP_FUSION_RE.match(d):
        ratio_new, ratio_old = _parse_ratio(d)
        return {
            "bucket": "corp_action", "action_type": "merger",
            "ratio_new": ratio_new, "ratio_old": ratio_old,
            "counterparty_nemo": _extract_counterparty(d, own_nemo_norm),
        }
    if CORP_SPINOFF_RE.match(d):
        ratio_new, ratio_old = _parse_ratio(d)
        return {
            "bucket": "corp_action", "action_type": "spinoff",
            "ratio_new": ratio_new, "ratio_old": ratio_old,
            "counterparty_nemo": _extract_counterparty(d, own_nemo_norm),
        }
    if CORP_CANJE_RE.match(d):
        ratio_new, ratio_old = _parse_ratio(d)
        if ratio_new is None or ratio_old is None or ratio_new == ratio_old:
            action_type = "exchange_other"
        elif ratio_new > ratio_old:
            action_type = "forward_split"
        else:
            action_type = "reverse_split"
        return {
            "bucket": "corp_action", "action_type": action_type,
            "ratio_new": ratio_new, "ratio_old": ratio_old,
            "counterparty_nemo": _extract_counterparty(d, own_nemo_norm),
        }
    if DIV_PREFIX_RE.match(d) and not CURRENCY_RE.search(d):
        m = STOCK_PAY_RE.search(d)
        if m:
            return _stock_payment(m.group("qty"), m.group("given"))
    if REPARTO_RE.match(d):
        m = REPARTO_SHARES_RE.match(d)
        if m:
            return _stock_payment(m.group("qty"), m.group("given"))
    if DIV_PREFIX_RE.match(d):
        has_currency = bool(CURRENCY_RE.search(d))
        if X_TOKEN_RE.search(d) and not has_currency:
            ratio_new, ratio_old = _parse_ratio(d)
            return {
                "bucket": "corp_action", "action_type": "stock_dividend_inkind",
                "ratio_new": ratio_new, "ratio_old": ratio_old,
                "counterparty_nemo": _extract_counterparty(d, own_nemo_norm),
            }
        currency, amount = parse_currency_amount(d)
        return {
            "bucket": "dividend", "tipo": classify_dividend_tipo(d),
            "declared_currency": currency, "declared_amount": amount,
        }
    if REPARTO_RE.match(d):
        currency, amount = parse_currency_amount(d)
        return {
            "bucket": "dividend", "tipo": "reparto_capital",
            "declared_currency": currency, "declared_amount": amount,
        }

    return {
        "bucket": "corp_action", "action_type": "manual_review",
        "ratio_new": None, "ratio_old": None, "counterparty_nemo": None,
    }


def _sentinel_date(value: str | None) -> date | None:
    if not value or any(value.startswith(p) for p in SENTINEL_DATE_PREFIXES):
        return None
    return datetime.strptime(value, "%Y-%m-%d").date()


def read_capture_files(data_dir: Path) -> tuple[list[dict], list[dict], list[dict]]:
    """Returns (rows, empty_sources, malformed_rows).

    A capture whose payload is empty (``{}``, null, or no ``listaResult``)
    is not an error: the page returned nothing (typically a delisted ticker).
    Those files are returned in ``empty_sources``. Items missing a required
    key are returned in ``malformed_rows`` and left out of ``rows``, so one
    bad item does not stop the whole load.
    """
    rows: list[dict] = []
    empty_sources: list[dict] = []
    malformed_rows: list[dict] = []
    for path in sorted(data_dir.glob("*.json")):
        capture = json.loads(path.read_text())
        payload = capture.get("payload")
        if not isinstance(payload, dict) or "listaResult" not in payload:
            empty_sources.append({
                "nemo": normalize_nemo(path.stem),
                "source_file": path.name,
                "page_url": capture.get("page_url"),
                "request_url": capture.get("request_url"),
                "captured_at": _capture_timestamp(capture, path),
            })
            continue
        try:
            captured_at = _capture_timestamp(capture, path)
            items = payload["listaResult"]
        except KeyError as e:
            raise DividendosFormatError(f"{path}: missing key {e}") from None
        for item in items:
            missing = [k for k in REQUIRED_RAW_KEYS if k not in item]
            if missing:
                malformed_rows.append({"source_file": path.name, "missing": missing, "item": item})
                continue
            rows.append({**item, "source_file": path.name, "captured_at": captured_at})
    return rows, empty_sources, malformed_rows


def _capture_timestamp(capture: dict, path: Path):
    value = capture.get("captured_at")
    if value is None:
        raise DividendosFormatError(f"{path}: missing key 'captured_at'")
    return pd.to_datetime(value, utc=True).to_pydatetime()


def _read_files(data_dir: Path) -> list[dict]:
    rows, _, _ = read_capture_files(data_dir)
    return rows


def extract_dividendos(
    data_dir: Path, exclusions: dict[str, set] | None = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Returns (dividends_df, corporate_actions_df).

    Every row's classification_source starts 'auto' here -- override
    precedence (manual reclassification surviving re-runs) is applied later,
    in the loader, since overrides live in the database.

    ``exclusions`` maps a target table ('dividends' or
    'corporate_actions_review') to a set of (nemo_norm, descrip_norm, fec_lim)
    keys. A captured row whose key is excluded for the bucket it would land in
    is skipped.
    """
    rows = _read_files(data_dir)
    dividend_records, corp_records = [], []
    exclusions = exclusions or {}

    for r in rows:
        own_norm = normalize_nemo(r["nemo"])
        c = classify_row(r["descrip_vc"], own_norm)
        fec_lim = _sentinel_date(r["fec_lim"])
        target = "dividends" if c["bucket"] == "dividend" else "corporate_actions_review"
        if (own_norm, normalize_descrip(r["descrip_vc"]), fec_lim) in exclusions.get(target, set()):
            continue
        fec_pago = _sentinel_date(r.get("fec_pago"))
        common = dict(
            nemo=r["nemo"], nemo_norm=own_norm, descrip_vc=r["descrip_vc"],
            descrip_norm=normalize_descrip(r["descrip_vc"]),
            fec_lim=fec_lim, fec_pago=fec_pago,
            num_acc_ant=r["num_acc_ant"], num_acc_der=r["num_acc_der"], num_acc_nue=r["num_acc_nue"],
            source_file=r["source_file"], captured_at=r["captured_at"],
            classification_source="auto",
        )
        if c["bucket"] == "dividend":
            val_acc = r["val_acc"]
            currency = c["declared_currency"]
            fx_pending = bool(currency and currency != "CLP" and not val_acc)
            dividend_records.append({
                **common, "tipo": c["tipo"],
                "declared_currency": currency, "declared_amount": c["declared_amount"],
                "paid_amount": None if fx_pending else val_acc, "fx_pending": fx_pending,
                "pre_ant_vc": r["pre_ant_vc"], "pre_ex_vc": r["pre_ex_vc"],
            })
        else:
            corp_records.append({
                **common, "action_type": c["action_type"],
                "ratio_new": c["ratio_new"], "ratio_old": c["ratio_old"],
                "counterparty_nemo": c["counterparty_nemo"],
            })

    dividends_df = pd.DataFrame(dividend_records)
    if not dividends_df.empty:
        dividends_df["dedup_seq"] = dividends_df.groupby(["nemo_norm", "fec_lim", "descrip_vc"]).cumcount()
    corp_df = pd.DataFrame(corp_records)
    if not corp_df.empty:
        corp_df["dedup_seq"] = corp_df.groupby(["nemo_norm", "fec_lim", "descrip_vc"]).cumcount()
    return dividends_df, corp_df
