#!/usr/bin/env python3
"""TEMPORARY helper: extract a sub-file from consolidado_afp.parquet.

Filters (all optional; a filter you leave out means "all"):

    --afp          afp code(s)               e.g.  cup;hab
    --fondo        tipo_de_fondo             e.g.  A;B
    --instrumento  tipo_de_instrumento       e.g.  ACC   or  BT*;CFI
    --fecha        dates / years / months    e.g.  2022   2022-10   2022-01..2022-06   2022-10-28

Rules:
  * Several values inside ONE filter are alternatives (OR), separated by ';'.
  * Different filters are combined with AND.
  * Matching ignores upper/lower case; '*' and '?' are wildcards.
  * --fecha accepts: YYYY, YYYY-MM, YYYY-MM-DD, DD/MM/YYYY and ranges 'a..b'.

Examples:
    python -m app.afp.extract --afp "cup;hab" --instrumento ACC --fecha 2022
    python -m app.afp.extract --fondo A --fecha 2022-01..2022-06 --out /tmp/a.csv
    python -m app.afp.extract --list-values
    python -m app.afp.extract --ask "acciones de cuprum y habitat el 2022"   # needs the LLM, see --help
"""
from __future__ import annotations

import argparse
import calendar
import difflib
import fnmatch
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.dataset as ds
import pyarrow.parquet as pq

DEFAULT_INPUT = Path("/mnt/data/projects/AfpAnalisis/output/consolidado_afp.parquet")
EXCEL_MAX_ROWS = 1_048_575
LLM_MODEL = "claude-sonnet-5-5"

# CLI filter name -> parquet column
FILTER_COLUMNS = {
    "afp": "afp",
    "fondo": "tipo_de_fondo",
    "instrumento": "tipo_de_instrumento",
}


class FilterError(Exception):
    """Invalid filter value (message is shown to the user)."""


# ---------------------------------------------------------------- values
def distinct_values(dataset: ds.Dataset, column: str) -> List[str]:
    table = dataset.to_table(columns=[column])
    values = pc.unique(table[column]).to_pylist()
    return sorted(v for v in values if v is not None)


def split_values(text: Optional[str]) -> List[str]:
    if text is None:
        return []
    return [p.strip() for p in re.split(r"[;|]", text) if p.strip()]


def resolve_values(requested: List[str], valid: List[str], label: str) -> List[str]:
    """Map requested values (case-insensitive, wildcards) to real values."""
    by_lower = {v.lower(): v for v in valid}
    chosen: List[str] = []
    for req in requested:
        low = req.lower()
        if any(ch in low for ch in "*?"):
            hits = [by_lower[k] for k in fnmatch.filter(by_lower, low)]
        else:
            hits = [by_lower[low]] if low in by_lower else []
        if not hits:
            close = difflib.get_close_matches(low, list(by_lower), n=3)
            hint = f" Did you mean: {', '.join(by_lower[c] for c in close)}?" \
                if close else ""
            raise FilterError(
                f"{label}: no value matches {req!r}.{hint} "
                f"(see --list-values)")
        for h in hits:
            if h not in chosen:
                chosen.append(h)
    return chosen


# ----------------------------------------------------------------- dates
def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def parse_date_bound(text: str, end: bool) -> date:
    """Start (or end) of the period named by *text*."""
    t = text.strip()
    m = re.fullmatch(r"(\d{4})", t)
    if m:
        y = int(m[1])
        return date(y, 12, 31) if end else date(y, 1, 1)
    m = re.fullmatch(r"(\d{4})[-/](\d{1,2})", t)
    if m:
        y, mo = int(m[1]), int(m[2])
        if not 1 <= mo <= 12:
            raise FilterError(f"fecha: invalid month in {text!r}")
        return _month_end(y, mo) if end else date(y, mo, 1)
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            pass
    raise FilterError(
        f"fecha: cannot understand {text!r} (use YYYY, YYYY-MM, YYYY-MM-DD, "
        f"DD/MM/YYYY or ranges like 2022-01..2022-06)")


def parse_date_ranges(text: Optional[str]) -> List[Tuple[date, date]]:
    ranges = []
    for item in split_values(text):
        if ".." in item:
            lo_text, hi_text = (s.strip() for s in item.split("..", 1))
            lo = parse_date_bound(lo_text, end=False)
            hi = parse_date_bound(hi_text, end=True)
        else:
            lo = parse_date_bound(item, end=False)
            hi = parse_date_bound(item, end=True)
        if lo > hi:
            raise FilterError(f"fecha: range {item!r} ends before it starts")
        ranges.append((lo, hi))
    return ranges


# ------------------------------------------------------------- expression
def build_filter(dataset: ds.Dataset, afp=None, fondo=None, instrumento=None,
                 fecha=None) -> Tuple[Optional[ds.Expression], Dict[str, list]]:
    """Return (expression or None, human-readable description of the filters)."""
    given = {"afp": afp, "fondo": fondo, "instrumento": instrumento}
    parts: List[ds.Expression] = []
    described: Dict[str, list] = {}
    for name, text in given.items():
        requested = split_values(text)
        if not requested:
            continue
        column = FILTER_COLUMNS[name]
        values = resolve_values(requested, distinct_values(dataset, column),
                                column)
        parts.append(ds.field(column).isin(values))
        described[column] = values
    ranges = parse_date_ranges(fecha)
    if ranges:
        expr = None
        for lo, hi in ranges:
            one = (ds.field("fecha") >= lo) & (ds.field("fecha") <= hi)
            expr = one if expr is None else (expr | one)
        parts.append(expr)
        described["fecha"] = [f"{lo}..{hi}" for lo, hi in ranges]
    final = None
    for p in parts:
        final = p if final is None else (final & p)
    return final, described


# --------------------------------------------------------------------- LLM
SYSTEM_PROMPT = (
    "You translate a short request (Spanish or English) into filters for a "
    "table of Chilean pension-fund (AFP) portfolio holdings. Reply with ONLY "
    "a JSON object with the keys afp, fondo, instrumento, fecha and "
    "unmatched. afp, fondo and instrumento are lists of codes taken "
    "EXACTLY from the catalog, or null when the request does not restrict "
    "them. fecha is a list of strings in the formats YYYY, YYYY-MM, "
    "YYYY-MM-DD or 'start..end', or null. unmatched is a list of words from "
    "the request you could not map to the catalog. Never invent codes."
)


def interpret_request(question: str, catalog: Dict[str, List[str]],
                      caller: Callable[[str, str], str]) -> Dict[str, object]:
    """Ask the LLM (via *caller*) for filters; returns the parsed JSON."""
    user = (f"Catalog of valid codes:\n{json.dumps(catalog, ensure_ascii=False)}"
            f"\n\nRequest: {question}")
    raw = caller(SYSTEM_PROMPT, user).strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise FilterError(f"the LLM did not return valid JSON: {raw[:200]!r}") \
            from exc
    if not isinstance(data, dict):
        raise FilterError("the LLM answer is not a JSON object")
    return data


def anthropic_caller(system: str, user: str) -> str:
    try:
        import anthropic
    except ImportError as exc:
        raise FilterError(
            "--ask needs the 'anthropic' package: pip3 install anthropic") \
            from exc
    import os
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise FilterError("--ask needs the ANTHROPIC_API_KEY environment "
                          "variable")
    client = anthropic.Anthropic()
    reply = client.messages.create(
        model=LLM_MODEL, max_tokens=500, system=system,
        messages=[{"role": "user", "content": user}])
    return "".join(b.text for b in reply.content if b.type == "text")


def llm_to_filters(question: str, dataset: ds.Dataset,
                   caller: Callable[[str, str], str] = anthropic_caller
                   ) -> Dict[str, Optional[str]]:
    """Run the LLM and convert its answer to the explicit --flags values."""
    catalog = {name: distinct_values(dataset, col)
               for name, col in FILTER_COLUMNS.items()}
    data = interpret_request(question, catalog, caller)
    out: Dict[str, Optional[str]] = {}
    for name in ("afp", "fondo", "instrumento", "fecha"):
        value = data.get(name)
        if isinstance(value, str):
            value = [value]
        out[name] = ";".join(str(v) for v in value) if value else None
    unmatched = data.get("unmatched") or []
    if unmatched:
        print(f"LLM could not map these words (ignored): {unmatched}")
    return out


# ------------------------------------------------------------------ output
def default_output(input_path: Path, fmt: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return input_path.parent / f"extract_{stamp}.{fmt}"


def write_rows(scanner: ds.Scanner, out: Path, fmt: str, sep: str,
               limit: Optional[int]) -> int:
    out.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    schema = scanner.projected_schema
    if fmt == "parquet":
        sink = pq.ParquetWriter(str(out), schema, compression="snappy")
        fh = None
    else:
        fh = open(out, "wb")
        fh.write(b"\xef\xbb\xbf")  # BOM so Excel reads accents correctly
        sink = pacsv.CSVWriter(
            fh, schema, write_options=pacsv.WriteOptions(delimiter=sep))
    try:
        for batch in scanner.to_batches():
            if limit is not None and written + batch.num_rows > limit:
                batch = batch.slice(0, limit - written)
            if batch.num_rows:
                sink.write_batch(batch)
                written += batch.num_rows
            if limit is not None and written >= limit:
                break
    finally:
        sink.close()
        if fh is not None:
            fh.close()
    return written


# --------------------------------------------------------------------- CLI
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", type=Path, default=DEFAULT_INPUT,
                   help=f"consolidated parquet (default: {DEFAULT_INPUT})")
    p.add_argument("--afp", help="afp code(s), e.g. 'cup;hab'")
    p.add_argument("--fondo", help="tipo_de_fondo, e.g. 'A;B'")
    p.add_argument("--instrumento", help="tipo_de_instrumento, e.g. 'ACC' or 'BT*;CFI'")
    p.add_argument("--fecha", help="e.g. 2022, 2022-10, 2022-01..2022-06")
    p.add_argument("--ask", metavar="TEXT",
                   help="describe the filter in words and let an LLM translate "
                   "it (needs 'pip3 install anthropic' and ANTHROPIC_API_KEY; "
                   "sends only your words and the lists of valid codes, no "
                   "data rows). Explicit flags override the LLM's choice.")
    p.add_argument("--out", type=Path, help="output file (default: "
                   "extract_<timestamp>.csv next to the parquet)")
    p.add_argument("--format", choices=["csv", "parquet"], default=None,
                   help="output format (default: from --out extension, else csv)")
    p.add_argument("--sep", default=";", help="CSV separator (default ';')")
    p.add_argument("--limit", type=int, help="write at most N rows")
    p.add_argument("--count", action="store_true",
                   help="only count the matching rows; write nothing")
    p.add_argument("--list-values", action="store_true",
                   help="show the valid afp / fondo / instrumento values "
                   "and the date range, then exit")
    return p


def main(argv=None, llm_caller: Callable[[str, str], str] = anthropic_caller) -> int:
    args = build_parser().parse_args(argv)
    if not args.input.exists():
        print(f"ERROR: input not found: {args.input}", file=sys.stderr)
        return 2
    dataset = ds.dataset(str(args.input), format="parquet")

    if args.list_values:
        for name, col in FILTER_COLUMNS.items():
            vals = distinct_values(dataset, col)
            print(f"--{name} ({col}, {len(vals)} values):")
            print("  " + " ".join(vals))
        dates = dataset.to_table(columns=["fecha"])["fecha"]
        mm = pc.min_max(dates).as_py()
        print(f"--fecha: {mm['min']} .. {mm['max']} "
              f"({len(pc.unique(dates))} distinct dates)")
        return 0

    try:
        flags = {"afp": args.afp, "fondo": args.fondo,
                 "instrumento": args.instrumento, "fecha": args.fecha}
        if args.ask:
            from_llm = llm_to_filters(args.ask, dataset, llm_caller)
            for k, v in from_llm.items():
                if flags[k] is None:
                    flags[k] = v
        expr, described = build_filter(dataset, **flags)
    except FilterError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print("Filters (AND between fields, OR inside a field):")
    if not described:
        print("  none -> all rows")
    for col, values in described.items():
        shown = values if len(values) <= 12 else values[:12] + ["..."]
        print(f"  {col} = {shown}")
    if args.ask:
        eq = " ".join(f'--{k} "{v}"' for k, v in flags.items() if v)
        print(f"  (same as: python -m app.afp.extract {eq})")

    total = dataset.count_rows(filter=expr)
    to_write = total if args.limit is None else min(total, args.limit)
    print(f"Matching rows: {total}" +
          (f" (writing first {to_write})" if to_write != total else ""))
    if args.count:
        return 0
    if total == 0:
        print("Nothing matched; no file written.")
        return 1

    fmt = args.format or (args.out.suffix.lstrip(".").lower()
                          if args.out and args.out.suffix.lower()
                          in (".csv", ".parquet") else "csv")
    out = args.out or default_output(args.input, fmt)
    if fmt == "csv" and to_write > EXCEL_MAX_ROWS:
        print(f"WARNING: {to_write} rows exceed Excel's limit "
              f"({EXCEL_MAX_ROWS}); consider --format parquet or narrower "
              f"filters.")
    scanner = dataset.scanner(filter=expr)
    written = write_rows(scanner, out, fmt, args.sep, args.limit)
    print(f"Wrote {written} rows to {out} ({out.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
