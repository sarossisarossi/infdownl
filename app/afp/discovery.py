"""Discovery of source files inside the chistAFP* subfolders."""
from __future__ import annotations

import warnings
from pathlib import Path
from typing import List

FOLDER_PREFIX = "chistafp"
SOURCE_EXTENSIONS = {".csv", ".txt", ".xlsx", ".xls"}


def find_source_folders(root) -> List[Path]:
    """Return the direct subfolders of *root* whose name starts with 'chistAFP'.

    The match is case-insensitive. Results are sorted by folder name.
    """
    root = Path(root)
    if not root.is_dir():
        raise FileNotFoundError(f"Root directory not found: {root}")
    folders = [
        p
        for p in root.iterdir()
        if p.is_dir() and p.name.lower().startswith(FOLDER_PREFIX)
    ]
    return sorted(folders, key=lambda p: p.name.lower())


def find_source_files(root) -> List[Path]:
    """Return data files found recursively under the chistAFP* subfolders.

    Only files with extensions .csv, .txt, .xlsx or .xls (case-insensitive)
    are returned, in sorted order. Files directly under *root* or in
    non-matching folders are ignored.

    Emits a ``UserWarning`` if no chistAFP* folder exists (any number of
    folders is accepted so new ones can be added over time).
    """
    root = Path(root)
    folders = find_source_folders(root)
    if not folders:
        warnings.warn(
            f"No '{FOLDER_PREFIX}*' folders found under {root}",
            UserWarning,
            stacklevel=2,
        )
    files: List[Path] = []
    for folder in folders:
        for path in folder.rglob("*"):
            if path.is_file() and path.suffix.lower() in SOURCE_EXTENSIONS:
                files.append(path)
    return sorted(files, key=lambda p: str(p))
