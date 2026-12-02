# Ramas de git

| Rama | Estado | Qué contiene |
|---|---|---|
| `master` | base | Commit inicial (`2377bc8 init`). |
| `addbordedcases` | antigua | Extractor JSON en Python (`834a886`). |
| `adddividend` | **cerrada el 2026-12-02**: funciona; no se toca salvo correcciones | Todo lo de abajo. |
| `fundamental` | **en curso** (desde `adddividend`) | Descarga de los datos fundamentales de las compañías (EODHD). |

## `adddividend`: qué incluye (hasta el 2026-12-02)

- **Dividendos y acciones corporativas** del extractor JSON, con su registro de cambios (`dividend_change_log`):
  carga manual, overrides de clasificación y de derechos preferentes, alias de nemos (`nemo_alias`).
- **Precios SAFP**: descarga diaria, consolidación, precios corregidos (`price_override`), ajuste por splits y
  divisiones, fechas de término.
- **Retornos mensuales** (retorno total) con job programado y pestaña Retornos; skill `/revisar-extremos`.
- **EODHD** (esquema `eodhd`):
  - lista de bolsas y tickers (vigentes y deslistados);
  - precios por ticker y dividendos por ticker (el relleno `99999.99999` se anula en la vista
    `eodhd.dividend_clean`);
  - descarga bulk por día (precios, dividendos, splits) con calendarios NYSE y Bolsa de Santiago;
  - cuota diaria con renovación a medianoche GMT.
- `CLAUDE.md` (reglas: `.env` no se lee ni se muestra), `USER_README.md`, `pending.md`.
- Migración de alembic al cierre: `d8f4b2c6e0a3`.

Para volver a la versión que funciona: `git switch adddividend`. Ojo: git guarda el código, no la base. Si
una rama nueva agrega migraciones, al volver hay que bajar la base con `alembic downgrade d8f4b2c6e0a3` o
restaurar un respaldo.

## `fundamental`

Descarga de datos fundamentales de las compañías desde EODHD. Se registra aquí lo que vaya incluyendo.
