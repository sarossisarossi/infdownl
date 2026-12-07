"""AFP consolidation tool.

Discovers data files in chistAFP* subfolders, maps their headers to the
canonical 18-column schema in memory, and streams all rows into a
single snappy-compressed parquet file.
"""

from app.afp.schema import CANONICAL_COLUMNS, SCHEMA
from app.afp.discovery import find_source_files, find_source_folders
from app.afp.inspect import inspect_file, FileInspection
from app.afp.mapping import map_headers, normalize_header, MappingResult
from app.afp.consolidate import consolidate

__all__ = [
    "CANONICAL_COLUMNS",
    "SCHEMA",
    "find_source_files",
    "find_source_folders",
    "inspect_file",
    "FileInspection",
    "map_headers",
    "normalize_header",
    "MappingResult",
    "consolidate",
]
