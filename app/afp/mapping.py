"""Header mapping: source column names -> canonical column names.

Headers are normalized (lowercase, accents stripped, non-alphanumeric
characters collapsed to underscores) and matched against the canonical
names. Near-matches (slight misspellings) are resolved with a fuzzy
match. If none of the 18 columns match by name, the mapping falls back
to positional order.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, Iterable, List

from app.afp.schema import CANONICAL_COLUMNS, CANONICAL_SET

_FUZZY_CUTOFF = 0.8

# Extra aliases for common variants seen in the source files. Keys and
# values are already normalized.
_EXTRA_ALIASES = {
    "tipo_fondo": "tipo_de_fondo",
    "tipo_instrumento": "tipo_de_instrumento",
    "nemotecnico": "nemotecnico_del_instrumento",
    "nemotecnico_instrumento": "nemotecnico_del_instrumento",
    "emisor": "nombre_del_emisor",
    "nacionalidad": "nacionalidad_del_emisor",
    "unidad_de_reajuste": "unidad_de_reajuste_de_moneda",
    "moneda_del_contrato_forward": "moneda_contrato_forward",
    "precio_ejercicio": "precio_ejercicio_forward",
    "plazo": "plazo_economico",
    "tasa_pactada_del_fondo": "tasa_pactada_del_fondo_swap",
    "tasa_pactada_de_la_contraparte": "tasa_pactada_de_la_contraparte_swap",
}


@dataclass
class MappingResult:
    """Result of mapping a file's headers to the canonical schema."""

    mapping: Dict[str, str]
    method: str  # "name" or "positional"
    unmapped_source_columns: List[str] = field(default_factory=list)
    missing_canonical_columns: List[str] = field(default_factory=list)


def normalize_header(header) -> str:
    """Normalize a header: strip accents, lowercase, collapse separators."""
    text = unicodedata.normalize("NFKD", str(header))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "_", text)
    return text.strip("_")


def _lookup(normalized: str, available: Iterable[str]):
    """Return the canonical name for a normalized header, or None."""
    if normalized in CANONICAL_SET and normalized in available:
        return normalized
    alias = _EXTRA_ALIASES.get(normalized)
    if alias and alias in available:
        return alias
    close = difflib.get_close_matches(
        normalized, list(available), n=1, cutoff=_FUZZY_CUTOFF
    )
    if close:
        return close[0]
    return None


def map_headers(headers) -> MappingResult:
    """Map source *headers* to the canonical column names.

    Matching is done by normalized name (exact, then alias, then fuzzy).
    If exactly 18 columns remain unmatched, positional mapping is used
    instead (column i -> CANONICAL_COLUMNS[i]). Columns that cannot be
    mapped are reported as unmapped; canonical columns with no source
    counterpart are reported as missing.
    """
    headers = [str(h) for h in headers]
    mapping: Dict[str, str] = {}
    used = set()
    unmatched: List[str] = []

    # Pass 1: exact normalized-name match.
    for header in headers:
        normalized = normalize_header(header)
        if normalized in CANONICAL_SET and normalized not in used:
            mapping[header] = normalized
            used.add(normalized)
        else:
            unmatched.append(header)

    if not used and len(unmatched) >= len(CANONICAL_COLUMNS):
        # Fallback: positional mapping when there are 18 unmatched columns.
        method = "positional"
        mapping = {}
        used = set()
        for index, header in enumerate(headers):
            if index < len(CANONICAL_COLUMNS):
                mapping[header] = CANONICAL_COLUMNS[index]
                used.add(CANONICAL_COLUMNS[index])
        unmapped = headers[len(CANONICAL_COLUMNS) :]
    else:
        method = "name"
        # Pass 2: aliases and fuzzy matching for the remaining headers.
        unmapped = []
        for header in unmatched:
            available = [c for c in CANONICAL_COLUMNS if c not in used]
            canonical = _lookup(normalize_header(header), available)
            if canonical is not None:
                mapping[header] = canonical
                used.add(canonical)
            else:
                unmapped.append(header)

    missing = [c for c in CANONICAL_COLUMNS if c not in used]
    return MappingResult(
        mapping=mapping,
        method=method,
        unmapped_source_columns=unmapped,
        missing_canonical_columns=missing,
    )
