"""Shared fixtures: a fake source tree with 3 chistAFP* folders."""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest


from app.afp.schema import CANONICAL_COLUMNS

CANONICAL = CANONICAL_COLUMNS

# Accented, upper-case, space-separated header variant (latin-1, ';').
HEADERS_A = [
    "Fecha",
    "AFP",
    "Tipo de Fondo",
    "Tipo de Instrumento",
    "Nemotécnico del Instrumento",
    "Nombre del Emisor",
    "Nacionalidad del Emisor",
    "Unidad de Reajuste de Moneda",
    "Unidades",
    "Precio",
    "Inversión",
    "Grupo Económico",
    "Moneda Contrato Forward",
    "Moneda Objeto Forward",
    "Precio Ejercicio Forward",
    "Plazo Económico",
    "Tasa Pactada del Fondo (Swap)",
    "Tasa Pactada de la Contraparte (Swap)",
]

# Different-order variant with an extra column and a missing one (utf-8, ',').
HEADERS_B = [
    "fecha",
    "afp",
    "tipo_de_instrumento",
    "tipo_de_fondo",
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
    # missing: tasa_pactada_de_la_contraparte_swap
    "observaciones",  # extra column
]

# Variants that never match by exact normalized name, so the file is
# mapped positionally (utf-8, ';'). Row values follow the canonical order.
HEADERS_C = [
    "fecha_operación",
    "afp_administradora",
    "tip_fondo",
    "tipo_instrumnto",
    "nemotecnico",
    "emisor",
    "nacionalidad",
    "unidad_reajuste",
    "unidads",
    "precio_unitario",
    "inversión_total",
    "grupo_económico_emisor",
    "moneda_contrato_fwd",
    "moneda_objeto_fwd",
    "precio_ejercicio_fwd",
    "plazo",
    "tasa_fondo_swap",
    "tasa_contraparte_swap",
]

# Number of data rows per top-level fixture file. A fourth file lives in a
# nested subfolder (3 rows) to prove discovery is recursive.
NROWS = {
    "chistAFP_2022/datos_enero.csv": 7,
    "chistAFP_2023/datos_2023.txt": 5,
    "chistAFP_2024/anual.csv": 4,
}
NESTED_ROWS = 3


def _rows(headers, count, date_fmt, decimal=","):
    rows = []
    for i in range(count):
        values = []
        for h in headers:
            key = h.lower()
            if "fecha" in key:
                values.append(date_fmt.format(day=i + 2, month=(i % 12) + 1))
            elif key.startswith("afp"):
                values.append(f"AFP-{i % 3}")
            elif "fondo" in key and "tasa" not in key:
                values.append("A" if i % 2 == 0 else "B")
            elif "unidad" in key and "reajuste" not in key:
                # European number format: thousand '.', decimal ','.
                values.append(f"1.000{decimal}5{i}")
            elif key.startswith("precio") and "forward" not in key and "ejercicio" not in key:
                values.append(f"1{i}{decimal}25")
            elif "inversi" in key:
                values.append(f"{(i + 1) * 1500}{decimal}75")
            elif "tasa" in key:
                values.append(f"0{decimal}0{i + 1}")
            elif "plazo" in key:
                values.append(str(30 + i))
            else:
                values.append(f"valor_{i}")
        rows.append(values)
    return rows


def _write_csv(path, headers, count, delimiter, encoding, date_fmt):
    lines = [delimiter.join(headers)]
    decimal = "." if delimiter == "," else ","
    for values in _rows(headers, count, date_fmt, decimal=decimal):
        lines.append(delimiter.join(values))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding=encoding)


@pytest.fixture
def source_tree(tmp_path):
    """Create 3 chistAFP* folders with varied headers/delimiters/encodings."""
    root = tmp_path / "AfpAnalisis"
    root.mkdir()

    file_a = root / "chistAFP_2022" / "datos_enero.csv"
    _write_csv(
        file_a, HEADERS_A, NROWS["chistAFP_2022/datos_enero.csv"],
        ";", "latin-1", "{day:02d}/{month:02d}/2022",
    )
    # A file in a nested subfolder must also be discovered (recursive).
    nested = root / "chistAFP_2022" / "nested" / "datos_feb.csv"
    _write_csv(nested, HEADERS_A, NESTED_ROWS, ";", "latin-1",
               "{day:02d}/{month:02d}/2022")

    file_b = root / "chistAFP_2023" / "datos_2023.txt"
    _write_csv(
        file_b, HEADERS_B, NROWS["chistAFP_2023/datos_2023.txt"],
        ",", "utf-8", "2023-01-{day:02d}",
    )

    file_c = root / "chistAFP_2024" / "anual.csv"
    _write_csv(
        file_c, HEADERS_C, NROWS["chistAFP_2024/anual.csv"],
        ";", "utf-8", "{day:02d}-01-2024",
    )

    # Files outside chistAFP* folders must be ignored.
    (root / "notas.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    other = root / "otros" / "data.csv"
    other.parent.mkdir()
    other.write_text("a,b\n1,2\n", encoding="utf-8")

    return root


@pytest.fixture
def expected_total_rows():
    return sum(NROWS.values()) + NESTED_ROWS


def file_checksums(root):
    """Map of relative path -> sha256 hex digest for files under *root*."""
    result = {}
    for path in sorted(Path(root).rglob("*")):
        if path.is_file():
            result[str(path.relative_to(root))] = (
                hashlib.sha256(path.read_bytes()).hexdigest()
            )
    return result


def file_mtimes(root):
    """Map of relative path -> mtime (ns) for files under *root*."""
    result = {}
    for path in sorted(Path(root).rglob("*")):
        if path.is_file():
            result[str(path.relative_to(root))] = path.stat().st_mtime_ns
    return result
