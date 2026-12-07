"""Tests for app.afp.mapping."""
from __future__ import annotations

from app.afp.mapping import map_headers, normalize_header
from app.afp.schema import CANONICAL_COLUMNS

from app.tests.afp.conftest import HEADERS_A, HEADERS_B


class TestNormalizeHeader:
    def test_strips_accents(self):
        assert normalize_header("Nemotécnico del Instrumento") == (
            "nemotecnico_del_instrumento"
        )

    def test_lowercases(self):
        assert normalize_header("TIPO DE FONDO") == "tipo_de_fondo"

    def test_collapses_separators(self):
        assert normalize_header("Tasa Pactada del Fondo (Swap)") == (
            "tasa_pactada_del_fondo_swap"
        )
        assert normalize_header("  Fecha  ") == "fecha"
        assert normalize_header("Inversión") == "inversion"
        assert normalize_header("Grupo   Económico") == "grupo_economico"

    def test_canonical_names_normalize_to_themselves(self):
        for name in CANONICAL_COLUMNS:
            assert normalize_header(name) == name


class TestMapHeadersByName:
    def test_exact_canonical_headers(self):
        result = map_headers(CANONICAL_COLUMNS)
        assert result.method == "name"
        assert result.mapping == {c: c for c in CANONICAL_COLUMNS}
        assert result.unmapped_source_columns == []
        assert result.missing_canonical_columns == []

    def test_accented_uppercase_spaced_headers(self):
        result = map_headers(HEADERS_A)
        assert result.method == "name"
        assert set(result.mapping.values()) == set(CANONICAL_COLUMNS)
        assert result.mapping["Nemotécnico del Instrumento"] == (
            "nemotecnico_del_instrumento"
        )
        assert result.mapping["Tipo de Fondo"] == "tipo_de_fondo"
        assert result.mapping["Tasa Pactada del Fondo (Swap)"] == (
            "tasa_pactada_del_fondo_swap"
        )
        assert result.mapping["Tasa Pactada de la Contraparte (Swap)"] == (
            "tasa_pactada_de_la_contraparte_swap"
        )
        assert result.unmapped_source_columns == []
        assert result.missing_canonical_columns == []

    def test_upper_case_variant(self):
        headers = [h.upper() for h in CANONICAL_COLUMNS]
        result = map_headers(headers)
        assert result.method == "name"
        for header in headers:
            assert result.mapping[header] == header.lower()

    def test_different_order_is_matched_by_name(self):
        shuffled = list(reversed(CANONICAL_COLUMNS))
        result = map_headers(shuffled)
        assert result.method == "name"
        assert result.mapping == {c: c for c in shuffled}

    def test_missing_column_is_reported_and_extra_column_unmapped(self):
        result = map_headers(HEADERS_B)
        assert result.method == "name"
        assert result.unmapped_source_columns == ["observaciones"]
        assert result.missing_canonical_columns == [
            "tasa_pactada_de_la_contraparte_swap"
        ]
        assert "observaciones" not in result.mapping
        # In-order columns still map by name, not by position.
        assert result.mapping["tipo_de_instrumento"] == "tipo_de_instrumento"
        assert result.mapping["tipo_de_fondo"] == "tipo_de_fondo"


class TestPositionalFallback:
    def test_eighteen_unmatched_columns_fall_back_to_positional(self):
        headers = [f"columna_{i}" for i in range(18)]
        result = map_headers(headers)
        assert result.method == "positional"
        assert result.mapping == {
            f"columna_{i}": CANONICAL_COLUMNS[i] for i in range(18)
        }
        assert result.unmapped_source_columns == []
        assert result.missing_canonical_columns == []

    def test_positional_with_extra_columns_reports_unmapped(self):
        headers = [f"col{i}" for i in range(20)]
        result = map_headers(headers)
        assert result.method == "positional"
        assert len(result.mapping) == 18
        assert result.unmapped_source_columns == ["col18", "col19"]
        assert result.missing_canonical_columns == []

    def test_seventeen_unmatched_columns_use_name_method(self):
        headers = [f"col{i}" for i in range(17)]
        result = map_headers(headers)
        assert result.method == "name"
        assert result.mapping == {}
        assert result.unmapped_source_columns == headers
        assert result.missing_canonical_columns == CANONICAL_COLUMNS
