"""Command-line interface for the AFP consolidation tool."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

from app.afp.consolidate import SourceFileError, plan_inspection
from app.afp.discovery import find_source_folders
from app.afp.update import (
    UpdateError,
    classify_files,
    load_manifest,
    manifest_path,
    update,
)

DEFAULT_ROOT = Path("/mnt/data/projects/AfpAnalisis")
DEFAULT_OUTPUT = DEFAULT_ROOT / "output" / "consolidado_afp.parquet"
DEFAULT_CHUNKSIZE = 100_000


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.afp.cli",
        description=(
            "Consolidate the data files found in the chistAFP* subfolders "
            "of a root directory into a single snappy-compressed parquet "
            "file. Incremental by default: only new or changed source "
            "files are parsed (each is cached as a parquet part), then the "
            "single file is rebuilt from the parts. Headers are inspected "
            "(only the first 3 rows are read for inspection) and renamed "
            "in memory; source files are never modified."
        ),
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=DEFAULT_ROOT,
        help=f"Root directory containing the chistAFP* folders "
        f"(default: {DEFAULT_ROOT})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Path of the output parquet file (default: {DEFAULT_OUTPUT}). "
        "The parent directory is created if missing.",
    )
    parser.add_argument(
        "--chunksize",
        type=int,
        default=DEFAULT_CHUNKSIZE,
        help=f"Number of rows read per chunk (default: {DEFAULT_CHUNKSIZE})",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Optional path for the JSON report "
        "(default: <output>.report.json)",
    )
    parser.add_argument(
        "--update",
        action="store_true",
        help="Incremental update (this is already the default; accepted "
        "for clarity).",
    )
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="Ignore the cache and re-parse every source file.",
    )
    parser.add_argument(
        "--allow-overlap",
        action="store_true",
        help="Accept new/changed files whose dates already exist in another "
        "file (by default such an update is refused to avoid duplicates).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show which files are new/changed/unchanged and inspect only the "
        "new/changed ones (header + first 3 rows, plus the encoding "
        "scan), print their header mapping with unmapped columns "
        "flagged, and exit without writing anything.",
    )
    return parser


def encoding_notes(entry: dict) -> list:
    """Return ``(level, text)`` notes about a file's encoding.

    A clean non-UTF-8 fallback is only a NOTE. A WARNING is reserved for
    cases where decoding may corrupt text (mixed encodings, undefined
    cp1252 bytes forcing latin-1).
    """
    e = entry.get("utf8_error")
    if not e:
        return []
    where = (f"first non-UTF-8 byte {e['byte']} at line {e['line']}, "
             f"column {e['column']}")
    notes = []
    if e.get("mixed"):
        notes.append((
            "WARNING",
            f"MIXED encodings: {e['invalid_lines']} non-UTF-8 lines and "
            f"{e['valid_utf8_lines']} valid UTF-8 lines with accents; "
            f"decoded as {entry['encoding']}, so the UTF-8 lines may be "
            f"garbled -> check manually ({where})"))
    elif e.get("undefined_cp1252"):
        notes.append((
            "WARNING",
            f"bytes undefined in cp1252 found; decoded as latin-1, "
            f"0x80-0x9f may be control characters -> check manually "
            f"({where})"))
    else:
        notes.append((
            "note",
            f"source is {entry['encoding']} (not UTF-8), decoded OK "
            f"[{e['invalid_lines']} lines; {where}]"))
    return notes


def print_encoding_summary(files: list) -> None:
    """Print a per-file encoding table and the list of files to check."""
    print("Encoding summary:")
    width = max((len(f["file"]) for f in files), default=10)
    flagged = []
    for f in files:
        notes = encoding_notes(f)
        status = "WARNING" if any(l == "WARNING" for l, _ in notes) else (
            "note" if notes else "ok")
        if status == "WARNING":
            flagged.append(f["file"])
        print(f"  {f['file']:<{width}}  {str(f['encoding']):<9}  {status}")
    counts = {}
    for f in files:
        counts[f["encoding"]] = counts.get(f["encoding"], 0) + 1
    print("  totals: " + ", ".join(f"{k}={v}" for k, v in sorted(
        counts.items(), key=lambda kv: str(kv[0]))))
    if flagged:
        print("  FILES TO CHECK MANUALLY: " + ", ".join(flagged))
    else:
        print("  No files need manual checking.")


def _print_mapping(entry: dict) -> None:
    print(f"  - {entry['file']}")
    print(f"      encoding: {entry['encoding']} | "
          f"delimiter: {entry['delimiter']!r} | "
          f"mapping method: {entry['mapping_method']}")
    for level, text in encoding_notes(entry):
        print(f"      {level}: {text}")
    print("      header mapping (source -> canonical):")
    for source, canonical in entry["mapping"].items():
        print(f"        {source!r} -> {canonical!r}")
    if entry["unmapped_source_columns"]:
        print("      UNMAPPED source columns (would be dropped): "
              f"{entry['unmapped_source_columns']}")
    if entry["missing_canonical_columns"]:
        print("      missing canonical columns (would be nulls): "
              f"{entry['missing_canonical_columns']}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.chunksize <= 0:
        parser.error("--chunksize must be a positive integer")

    if not args.root.is_dir():
        print(f"ERROR: root directory not found or not a directory: "
              f"{args.root}", file=sys.stderr)
        return 2

    folders = find_source_folders(args.root)
    print(f"Root: {args.root}")
    print(f"Source folders ({len(folders)}): "
          f"{', '.join(f.name for f in folders) or '(none)'}")
    print(f"Output: {args.output}")

    if args.dry_run:
        print("Mode: DRY RUN (inspection only, no files are written)")
        print()
        manifest = load_manifest(args.output)
        plan = classify_files(args.root, manifest, force=args.rebuild)
        todo = [i for i in plan["items"] if i["status"] != "unchanged"]
        counts = {st: sum(1 for i in plan["items"] if i["status"] == st)
                  for st in ("new", "changed", "unchanged")}
        print(f"Files to process: {len(todo)} "
              f"(new {counts['new']}, changed {counts['changed']}, "
              f"unchanged {counts['unchanged']})")
        for item in plan["items"]:
            if item["status"] != "unchanged":
                print(f"  {item['status']:<9} {item['key']}")
        for key in plan["missing"]:
            print(f"  missing   {key} (source file no longer present; "
                  f"its cached part would be kept)")
        if todo:
            inspected = plan_inspection(
                args.root, files=[i["path"] for i in todo])
            for entry in inspected["files"]:
                _print_mapping(entry)
            print()
            print_encoding_summary(inspected["files"])
            print()
        print("Dry run finished: no parquet, cache or report was written; "
              "source files were not modified.")
        return 0

    print(f"Chunksize: {args.chunksize}")
    print()

    report_path = args.report
    if report_path is None:
        report_path = args.output.with_suffix(args.output.suffix + ".report.json")

    try:
        report, total_rows = update(
            args.root, args.output, chunksize=args.chunksize,
            report_path=report_path, force=args.rebuild,
            allow_overlap=args.allow_overlap, progress=print,
        )
    except UpdateError as exc:
        print(f"ERROR: update refused: {exc}", file=sys.stderr)
        return 1
    except SourceFileError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    info = report["update"]
    processed = set(info["new"]) | set(info["replaced"])
    print()
    if processed:
        print("Files processed:")
        for entry in report["files"]:
            if entry["file"] not in processed:
                continue
            print(f"  - {entry['file']}")
            print(f"      rows: {entry['row_count']} | "
                  f"mapping method: {entry['mapping_method']} | "
                  f"encoding: {entry['encoding']} | "
                  f"delimiter: {entry['delimiter']!r}")
            for level, text in encoding_notes(entry):
                print(f"      {level}: {text}")
            dr = entry.get("dropped_rows") or {}
            if dr.get("count"):
                lines = [r["approx_line"] for r in dr["rows"]]
                print(f"      WARNING: dropped {dr['count']} non-data rows "
                      f"(approx. lines {lines[0]}..{lines[-1]}); "
                      f"details in the report")
            if entry["unmapped_source_columns"]:
                print(f"      unmapped source columns "
                      f"(dropped): {entry['unmapped_source_columns']}")
            if entry["missing_canonical_columns"]:
                print(f"      missing canonical columns "
                      f"(filled with nulls): {entry['missing_canonical_columns']}")
        print()
    print_encoding_summary(report["files"])
    print()
    print("Update summary:")
    print(f"  mode: {info['mode']} | new files: {len(info['new'])} | "
          f"replaced: {len(info['replaced'])} | "
          f"unchanged: {info['unchanged']}")
    for key in info["new"]:
        print(f"  + new      {key}")
    for key in info["replaced"]:
        print(f"  ~ replaced {key}")
    print(f"  rows added: {info['rows_added']} | "
          f"output rebuilt: {'yes' if info['output_rebuilt'] else 'no (up to date)'}")
    if info["warnings"]:
        print("  CHECK THESE:")
        for w in info["warnings"]:
            print(f"    WARNING: {w}")
    else:
        print("  no warnings")
    print()
    print(f"Total rows written: {total_rows}")
    print(f"Report written to: {report_path}")
    print(f"Cache manifest: {manifest_path(args.output)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
