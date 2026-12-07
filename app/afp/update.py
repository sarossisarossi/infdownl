"""Incremental update of the consolidated parquet.

Every source file is parsed **once** into its own parquet *part*
(``<output stem>_parts/<folder>__<file>.parquet``). A manifest
(``<output stem>.manifest.json``) records, per source file, its size, mtime,
SHA-256, the processing entry (encoding, mapping, dropped rows ...) and
per-date statistics. On each run only new or changed files are parsed; the
single consolidated parquet is then rebuilt by copying the parts together,
which never re-parses a CSV.

Safety: parts, manifest and output are written to temporary files and
swapped in with ``os.replace`` only on success; new files whose dates
already exist in another file are rejected (unless ``allow_overlap``).
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import pyarrow as pa
import pyarrow.parquet as pq

from app.afp.consolidate import (
    SourceFileError,
    _display_path,
    _encoding_summary,
    process_file,
)
from app.afp.discovery import find_source_files
from app.afp.schema import SCHEMA

MANIFEST_VERSION = 1
ROW_DEVIATION_THRESHOLD = 0.10  # warn if a new date differs >10% from previous
_HASH_BLOCK = 8 * 1024 * 1024
_COPY_BATCH_ROWS = 200_000


class UpdateError(Exception):
    """The update was refused (e.g. overlapping dates); nothing was changed."""


# ----------------------------------------------------------------- paths
def parts_dir(output) -> Path:
    output = Path(output)
    return output.parent / f"{output.stem}_parts"


def manifest_path(output) -> Path:
    return Path(output).with_suffix(".manifest.json")


def _part_name(key: str) -> str:
    return "__".join(Path(key).parts) + ".parquet"


# -------------------------------------------------------------- manifest
def load_manifest(output) -> dict:
    path = manifest_path(output)
    if not path.exists():
        return {"version": MANIFEST_VERSION, "files": {}, "history": [],
                "output_fingerprint": None}
    with open(path, "r", encoding="utf-8") as fh:
        manifest = json.load(fh)
    manifest.setdefault("files", {})
    manifest.setdefault("history", [])
    manifest.setdefault("output_fingerprint", None)
    return manifest


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def sha256_of(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(_HASH_BLOCK), b""):
            digest.update(block)
    return digest.hexdigest()


# --------------------------------------------------------- classification
def classify_files(root, manifest: dict, force: bool = False) -> dict:
    """Compare the source files under *root* with the manifest.

    Returns ``{"items": [...], "missing": [...]}``. Each item has ``path``,
    ``key`` (path relative to root), ``status`` (``new``, ``changed`` or
    ``unchanged``), ``size``, ``mtime_ns`` and ``sha256`` (``None`` when it
    was not needed). A file whose size or mtime differ is only ``changed``
    if its SHA-256 differs too (a plain ``touch`` is not a change).
    """
    root = Path(root)
    known = manifest["files"]
    items: List[dict] = []
    keys = set()
    for path in find_source_files(root):
        key = _display_path(path, root)
        keys.add(key)
        stat = path.stat()
        item = {"path": path, "key": key, "size": stat.st_size,
                "mtime_ns": stat.st_mtime_ns, "sha256": None}
        old = known.get(key)
        if old is None:
            item["status"] = "new"
        elif force:
            item["status"] = "changed"
        elif old["size"] == item["size"] and old["mtime_ns"] == item["mtime_ns"]:
            item["status"] = "unchanged"
        else:
            sha = sha256_of(path)
            item["sha256"] = sha
            same = sha == old["sha256"] and old["size"] == item["size"]
            item["status"] = "unchanged" if same else "changed"
        items.append(item)
    missing = sorted(k for k in known if k not in keys)
    return {"items": items, "missing": missing}


# ------------------------------------------------------------ part stats
def _date_stats(part: Path) -> Dict[str, dict]:
    """Per-date row count and number of distinct (afp, fund) combinations."""
    df = pq.read_table(
        part, columns=["fecha", "afp", "tipo_de_fondo"]
    ).to_pandas()
    if df.empty:
        return {}
    rows = df.groupby("fecha").size()
    combos = (
        df.groupby(["fecha", "afp", "tipo_de_fondo"], dropna=False)
        .size().reset_index().groupby("fecha").size()
    )
    return {
        str(d): {"rows": int(rows[d]), "combos": int(combos[d])}
        for d in rows.index
    }


def _check_overlap(processed: Dict[str, dict],
                   manifest: dict) -> Tuple[List[str], List[str]]:
    """Find dates shared between files.

    Returns ``(conflicts, same_run)``. ``conflicts`` are dates of a
    (re)processed file that already belong to a *cached* file: the monthly
    case, refused by default. ``same_run`` are dates shared by files parsed
    in the same run (e.g. a first build); they are only reported.
    """
    cached: Dict[str, str] = {}
    for key, meta in manifest["files"].items():
        if key not in processed:
            for d in meta["date_stats"]:
                cached[d] = key
    conflicts: List[str] = []
    same_run: List[str] = []
    seen: Dict[str, str] = {}
    for key in sorted(processed):
        for d in sorted(processed[key]["date_stats"]):
            if d in cached:
                conflicts.append(f"{key}: date {d} already present in {cached[d]}")
            elif d in seen:
                same_run.append(f"{key}: date {d} also present in {seen[d]}")
            else:
                seen[d] = key
    return conflicts, same_run


def _sanity_warnings(processed: Dict[str, dict], manifest: dict) -> List[str]:
    """Compare each *new month* with the immediately preceding date.

    Only dates newer than everything already cached are checked, so a first
    build, a rebuild or a back-fill does not report the historical changes
    of the data (AFP mergers, the 2002 multifund system, ...).
    """
    cached_dates = sorted(
        d for key, meta in manifest["files"].items() if key not in processed
        for d in meta["date_stats"])
    if not cached_dates:
        return []
    cached_max = cached_dates[-1]
    all_stats: Dict[str, dict] = {}
    for key, meta in manifest["files"].items():
        if key not in processed:
            all_stats.update(meta["date_stats"])
    for meta in processed.values():
        all_stats.update(meta["date_stats"])
    ordered = sorted(all_stats)
    warnings_: List[str] = []
    for key in sorted(processed):
        for d in sorted(processed[key]["date_stats"]):
            if d <= cached_max:
                continue
            earlier = [x for x in ordered if x < d]
            if not earlier:
                continue
            prev = earlier[-1]
            cur, ref = all_stats[d], all_stats[prev]
            if ref["rows"] and abs(cur["rows"] - ref["rows"]) / ref["rows"] \
                    > ROW_DEVIATION_THRESHOLD:
                warnings_.append(
                    f"{key}: {d} has {cur['rows']} rows vs {ref['rows']} on "
                    f"{prev} ({100 * (cur['rows'] - ref['rows']) / ref['rows']:+.1f}%)")
            if cur["combos"] != ref["combos"]:
                warnings_.append(
                    f"{key}: {d} has {cur['combos']} AFP x fund combinations "
                    f"vs {ref['combos']} on {prev}")
    return warnings_


# ----------------------------------------------------------- output build
def _fingerprint(manifest: dict) -> str:
    digest = hashlib.sha256()
    for key in sorted(manifest["files"]):
        meta = manifest["files"][key]
        digest.update(f"{key}:{meta['sha256']}:{meta['entry']['row_count']}\n"
                      .encode("utf-8"))
    return digest.hexdigest()


def _build_output(output: Path, manifest: dict, pdir: Path) -> int:
    tmp = output.with_name(output.name + ".tmp")
    total = 0
    try:
        with pq.ParquetWriter(str(tmp), SCHEMA, compression="snappy") as writer:
            for key in sorted(manifest["files"]):
                pf = pq.ParquetFile(pdir / manifest["files"][key]["part"])
                for batch in pf.iter_batches(batch_size=_COPY_BATCH_ROWS):
                    table = pa.Table.from_batches([batch]).cast(SCHEMA)
                    writer.write_table(table)
                    total += table.num_rows
        os.replace(tmp, output)
    finally:
        if tmp.exists():
            tmp.unlink()
    return total


# ------------------------------------------------------------------ main
def update(root, output, chunksize: int = 100_000, report_path=None,
           force: bool = False, allow_overlap: bool = False,
           progress: Optional[Callable[[str], None]] = None
           ) -> Tuple[dict, int]:
    """Parse new/changed files and refresh the consolidated parquet.

    ``force`` re-parses every file (full rebuild). Returns the report dict
    and the total number of rows in the consolidated parquet.
    """
    say = progress or (lambda _msg: None)
    root, output = Path(root), Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    pdir = parts_dir(output)
    pdir.mkdir(parents=True, exist_ok=True)

    manifest = load_manifest(output)
    plan = classify_files(root, manifest, force=force)
    todo = [i for i in plan["items"] if i["status"] != "unchanged"]
    touched = [i for i in plan["items"]
               if i["status"] == "unchanged" and i["sha256"] is not None]

    # 1. parse new/changed files into temporary parts -------------------
    processed: Dict[str, dict] = {}
    tmp_parts: Dict[str, Path] = {}
    try:
        for n, item in enumerate(todo, start=1):
            key = item["key"]
            say(f"[{n}/{len(todo)}] {item['status']}: {key}")
            tmp = pdir / (_part_name(key) + ".tmp")
            tmp_parts[key] = tmp
            with pq.ParquetWriter(str(tmp), SCHEMA, compression="snappy") as w:
                entry = process_file(item["path"], w, chunksize, root=root)
            processed[key] = {
                "part": _part_name(key),
                "size": item["size"],
                "mtime_ns": item["mtime_ns"],
                "sha256": item["sha256"] or sha256_of(item["path"]),
                "processed_at": datetime.now(timezone.utc).isoformat(
                    timespec="seconds"),
                "entry": entry,
                "date_stats": _date_stats(tmp),
                "_status": item["status"],
            }

        # 2. guards before touching anything ----------------------------
        conflicts, same_run = _check_overlap(processed, manifest)
        if conflicts and not allow_overlap:
            raise UpdateError(
                "dates already present in other files (nothing was changed; "
                "use --allow-overlap to accept):\n  " + "\n  ".join(conflicts))
        warnings_ = _sanity_warnings(processed, manifest)
        warnings_ += [f"overlap accepted: {c}" for c in conflicts]
        warnings_ += [f"duplicate dates in the same run: {c}" for c in same_run]
        warnings_ += [f"source file missing, existing part kept: {k}"
                      for k in plan["missing"]]
    except BaseException:
        for tmp in tmp_parts.values():
            if tmp.exists():
                tmp.unlink()
        raise

    # 3. commit parts + manifest ----------------------------------------
    for key, meta in processed.items():
        os.replace(tmp_parts[key], pdir / meta["part"])
    new_keys = sorted(k for k, m in processed.items() if m["_status"] == "new")
    replaced_keys = sorted(
        k for k, m in processed.items() if m["_status"] == "changed")
    previous_rows = {k: manifest["files"][k]["entry"]["row_count"]
                     for k in replaced_keys if k in manifest["files"]}
    for key, meta in processed.items():
        meta.pop("_status")
        manifest["files"][key] = meta
    for item in touched:  # touched only: refresh stored mtime
        manifest["files"][item["key"]]["mtime_ns"] = item["mtime_ns"]
        manifest["files"][item["key"]]["size"] = item["size"]
    manifest["version"] = MANIFEST_VERSION
    rows_added = sum(
        processed[k]["entry"]["row_count"] - previous_rows.get(k, 0)
        for k in processed)
    _atomic_write_json(manifest_path(output), manifest)

    # 4. rebuild the consolidated parquet if needed ---------------------
    fingerprint = _fingerprint(manifest)
    rebuilt = bool(todo) or not output.exists() \
        or manifest.get("output_fingerprint") != fingerprint
    total_rows = sum(m["entry"]["row_count"] for m in manifest["files"].values())
    if rebuilt:
        say(f"rebuilding {output.name} from {len(manifest['files'])} parts ...")
        written = _build_output(output, manifest, pdir)
        if written != total_rows:
            raise SourceFileError(
                f"rebuilt parquet has {written} rows, manifest says "
                f"{total_rows}")
        manifest["output_fingerprint"] = fingerprint
    if todo:
        manifest["history"].append({
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "new": new_keys,
            "replaced": replaced_keys,
            "rows_added": rows_added,
            "total_rows": total_rows,
        })
    _atomic_write_json(manifest_path(output), manifest)

    # 5. report ---------------------------------------------------------
    files_report = [manifest["files"][k]["entry"]
                    for k in sorted(manifest["files"])]
    report = {
        "root": str(root),
        "output": str(output),
        "chunksize": chunksize,
        "files": files_report,
        "total_rows": total_rows,
        "encoding_summary": _encoding_summary(files_report),
        "dropped_rows_total": sum(
            f["dropped_rows"]["count"] for f in files_report),
        "update": {
            "mode": "rebuild" if force else "update",
            "new": new_keys,
            "replaced": replaced_keys,
            "unchanged": len(plan["items"]) - len(todo),
            "missing_sources": plan["missing"],
            "rows_added": rows_added,
            "output_rebuilt": rebuilt,
            "warnings": warnings_,
        },
    }
    if report_path is not None:
        _atomic_write_json(Path(report_path), report)
    return report, total_rows
