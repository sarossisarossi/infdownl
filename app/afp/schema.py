"""Canonical schema for the AFP consolidation.

Defines the 18 canonical column names (in order), their target pyarrow
types and the extra ``source_file`` column appended to the output.
"""
from __future__ import annotations

import pyarrow as pa

# The 18 canonical column names, in order.
CANONICAL_COLUMNS = [
    "fecha",
    "afp",
    "tipo_de_fondo",
    "tipo_de_instrumento",
    "nemotecnico_del_instrumento",
    "nombre_del_emisor",
    "nacionalidad_del_emisor",
    "unidad_de_reajuste_de_moneda",
    "unidades",
    "precio",
    "inversion",
    "grupo_economico",
    "moneda_contrato_forward",
    "moneda_objeto_forward",
    "precio_ejercicio_forward",
    "plazo_economico",
    "tasa_pactada_del_fondo_swap",
    "tasa_pactada_de_la_contraparte_swap",
]

# Column groups by target type.
DATE_COLUMNS = ["fecha"]
NUMERIC_COLUMNS = [
    "unidades",
    "precio",
    "inversion",
    "precio_ejercicio_forward",
    "plazo_economico",
    "tasa_pactada_del_fondo_swap",
    "tasa_pactada_de_la_contraparte_swap",
]
STRING_COLUMNS = [
    c for c in CANONICAL_COLUMNS if c not in DATE_COLUMNS and c not in NUMERIC_COLUMNS
]

# Extra column appended after the canonical ones.
SOURCE_COLUMN = "source_file"

CANONICAL_SET = frozenset(CANONICAL_COLUMNS)


def arrow_schema() -> pa.Schema:
    """Return the pyarrow schema of the consolidated parquet file."""
    fields = []
    for name in CANONICAL_COLUMNS:
        if name in DATE_COLUMNS:
            arrow_type = pa.date32()
        elif name in NUMERIC_COLUMNS:
            arrow_type = pa.float64()
        else:
            arrow_type = pa.string()
        fields.append(pa.field(name, arrow_type))
    fields.append(pa.field(SOURCE_COLUMN, pa.string()))
    return pa.schema(fields)


# Shared schema instance (field names: the 18 canonical names + source_file).
SCHEMA = arrow_schema()
