#!/usr/bin/env python3
"""Print one line of a (large) file, streaming, for manual inspection.

Usage:
    python3 show_line.py chistAFP_2006_2015/cartera_mensual_2010.csv 247953
    python3 show_line.py <file> <line> [--column 45] [--context 2] [--root DIR]

Relative paths are resolved against --root (default: the AFP data root).
The line is decoded as latin-1 (never fails); the raw bytes are shown too,
and the offending byte is highlighted when --column is given.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

DEFAULT_ROOT = Path("/mnt/data/projects/AfpAnalisis")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("file", type=Path)
    ap.add_argument("line", type=int, help="1-based line number")
    ap.add_argument("--column", type=int,
                    help="1-based byte column to mark (from the warning)")
    ap.add_argument("--context", type=int, default=0,
                    help="also print N lines before and after")
    ap.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = ap.parse_args(argv)

    path = args.file if args.file.is_absolute() else args.root / args.file
    if not path.is_file():
        print(f"ERROR: file not found: {path}", file=sys.stderr)
        return 1

    first = max(1, args.line - args.context)
    last = args.line + args.context
    found = False
    with open(path, "rb") as fh:
        for lineno, raw in enumerate(fh, start=1):
            if lineno < first:
                continue
            if lineno > last:
                break
            found = found or lineno == args.line
            raw = raw.rstrip(b"\r\n")
            mark = ">>" if lineno == args.line else "  "
            print(f"{mark} {path.name}:{lineno}")
            print(f"   text (latin-1): {raw.decode('latin-1')}")
            if lineno == args.line:
                print(f"   raw bytes     : {raw!r}")
                if args.column and 0 < args.column <= len(raw):
                    c = args.column - 1
                    ctx = raw[max(0, c - 20):c + 20].decode("latin-1")
                    print(f"   byte {args.column} = 0x{raw[c]:02x} "
                          f"({raw[c:c + 1].decode('latin-1')!r}), "
                          f"around it: ...{ctx}...")
    if not found:
        print(f"ERROR: {path} has fewer than {args.line} lines",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
