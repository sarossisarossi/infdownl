"""Validadores de la carga manual (tickers, dividendos y acciones corporativas).

Son funciones puras: lanzan `ManualInputError` con un mensaje claro y los endpoints lo
traducen a HTTP 400. Así se prueban sin base de datos y la misma regla sirve para todos
los puntos de entrada manuales.
"""
from __future__ import annotations

import math
import re
from datetime import date

from app.extract.dividendos import normalize_nemo

NEMO_RE = re.compile(r"^[A-Z0-9][A-Z0-9_.\-]*$")
CURRENCY_RE = re.compile(r"^[A-Z]{2,4}$")
MAX_NEMO_LEN = 30
MAX_DESCRIP_LEN = 200
MIN_DATE = date(1900, 1, 1)
MAX_DATE = date(2100, 12, 31)
MAX_AMOUNT = 1e12
MAX_RATIO = 1e9
# Tipos donde la contraparte es OTRO activo: recibir el mismo ticker no tiene sentido.
OTHER_ASSET_TYPES = frozenset({"exchange_other", "spinoff", "merger"})


class ManualInputError(ValueError):
    """Dato manual inválido; el mensaje se muestra tal cual al usuario."""


def validate_nemo(raw: str, what: str = "ticker") -> str:
    nemo = normalize_nemo(raw or "")
    if not nemo:
        raise ManualInputError(f"{what}: es obligatorio")
    if len(nemo) > MAX_NEMO_LEN:
        raise ManualInputError(f"{what} '{nemo}': máximo {MAX_NEMO_LEN} caracteres")
    if not NEMO_RE.match(nemo):
        raise ManualInputError(
            f"{what} '{nemo}': solo letras, números, guion, punto y guion bajo (sin símbolos ni tildes)"
        )
    return nemo


def validate_descrip(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        raise ManualInputError("descripción: es obligatoria")
    if len(text) > MAX_DESCRIP_LEN:
        raise ManualInputError(f"descripción: máximo {MAX_DESCRIP_LEN} caracteres")
    return text


def validate_currency(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    cur = raw.strip().upper()
    if not CURRENCY_RE.match(cur):
        raise ManualInputError(f"moneda '{raw}': use un código de 2 a 4 letras (CLP, USD, EUR, UF)")
    return cur


def validate_amount(value: float | None, what: str, *, allow_zero: bool = True) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ManualInputError(f"{what}: debe ser un número")
    if value < 0 or (value == 0 and not allow_zero):
        raise ManualInputError(f"{what}: debe ser {'mayor que' if not allow_zero else 'mayor o igual a'} 0")
    if value > MAX_AMOUNT:
        raise ManualInputError(f"{what}: valor fuera de rango")
    return float(value)


def validate_ratio(value: float, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ManualInputError(f"{what}: debe ser un número")
    if value <= 0:
        raise ManualInputError(f"{what}: debe ser mayor que 0")
    if value > MAX_RATIO:
        raise ManualInputError(f"{what}: valor fuera de rango")
    return float(value)


def validate_dates(fec_lim: date, fec_pago: date | None) -> None:
    if not (MIN_DATE <= fec_lim <= MAX_DATE):
        raise ManualInputError(f"fec_lim {fec_lim}: fuera del rango {MIN_DATE.year}-{MAX_DATE.year}")
    if fec_pago is not None:
        if not (MIN_DATE <= fec_pago <= MAX_DATE):
            raise ManualInputError(f"fec_pago {fec_pago}: fuera del rango {MIN_DATE.year}-{MAX_DATE.year}")
        if fec_pago < fec_lim:
            raise ManualInputError(f"fec_pago {fec_pago} es anterior a fec_lim {fec_lim}")


def validate_dividend(*, nemo: str, descrip: str, fec_lim: date, fec_pago: date | None,
                      declared_currency: str | None, declared_amount: float | None,
                      paid_amount: float | None) -> dict:
    """Devuelve los campos normalizados. `paid_amount` es siempre CLP."""
    out = {
        "nemo": validate_nemo(nemo),
        "descrip": validate_descrip(descrip),
        "declared_currency": validate_currency(declared_currency),
        "declared_amount": validate_amount(declared_amount, "monto declarado"),
        "paid_amount": validate_amount(paid_amount, "monto pagado (CLP)"),
    }
    validate_dates(fec_lim, fec_pago)
    if out["declared_amount"] is not None and out["declared_currency"] is None:
        raise ManualInputError("monto declarado: indique también la moneda")
    return out


def validate_corporate_action(*, nemo: str, action_type: str, descrip: str, fec_lim: date,
                              fec_pago: date | None,
                              legs: list[tuple[str, float, float]]) -> tuple[str, str, list[tuple[str, float, float]]]:
    """legs = [(contraparte, ratio_new, ratio_old)]. Devuelve (nemo, descrip, legs normalizados)."""
    origin = validate_nemo(nemo)
    text = validate_descrip(descrip)
    validate_dates(fec_lim, fec_pago)
    if not legs:
        raise ManualInputError("se necesita al menos una serie (contraparte y ratio)")
    clean: list[tuple[str, float, float]] = []
    seen: set[str] = set()
    for i, (cp, rn, ro) in enumerate(legs, start=1):
        n = f"serie {i}"
        cp_n = validate_nemo(cp, f"{n}: contraparte")
        if action_type in OTHER_ASSET_TYPES and cp_n == origin:
            raise ManualInputError(f"{n}: la contraparte no puede ser el mismo ticker en '{action_type}'")
        if cp_n in seen:
            raise ManualInputError(f"{n}: la contraparte {cp_n} está repetida")
        seen.add(cp_n)
        clean.append((cp_n, validate_ratio(rn, f"{n}: ratio nuevo"), validate_ratio(ro, f"{n}: ratio anterior")))
    return origin, text, clean
