"""Pesos aproximados de los 11 sectores en el S&P 500, para la correlación implícita.

Son aproximados y hay que revisarlos cada trimestre contra la ficha de cada ETF (Select Sector SPDR). No cambian los
resultados de forma brusca: la correlación implícita se usa para ver su cambio de un día al otro."""

WEIGHTS_AS_OF = "2026-12 (aproximado, sin verificar contra las fichas)"
WEIGHTS = {
    "XLK": 0.335, "XLF": 0.13, "XLC": 0.10, "XLY": 0.105, "XLV": 0.095, "XLI": 0.085,
    "XLP": 0.055, "XLE": 0.03, "XLU": 0.025, "XLRE": 0.02, "XLB": 0.02,
}
