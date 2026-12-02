# Prompt para continuar mdhub (copiar y pegar al asistente)

Estoy trabajando en **mdhub**, en `/mnt/data/projects/mdhub` (FastAPI + PostgreSQL + React/Vite), rama
`adddividend` (nada commiteado). Es mi herramienta para curar datos de acciones chilenas:
- dividendos y acciones corporativas, desde los JSON que captura mi extensión de Firefox
  (`/mnt/data/projects/fedivbs/dividend-capture-ext/`) en `/mnt/data/projects/datappl/data/dividendosbolsa/`;
- precios diarios SAFP (parquet), ajustados por acciones corporativas, y **retornos mensuales totales**
  (dividendos reinvertidos) en la tabla `safp_monthly_return`.

**Lee primero, en este orden:** `project_summary.md` (qué es y cómo está armado), `pending.md` (estado al
2026-11-27 y pendientes), `USER_README.md` (guía de uso de las pestañas), `docs/CHANGELOG_DIVIDENDOS.md`.

**Reglas que sigo (no las rompas):**
- **No borrar datos ni editar tablas a mano.** Todo cambio va por API y queda en `dividend_change_log`.
  Lo anulado se marca `revoked_at`, no se borra. El parquet SAFP no se modifica: las correcciones de precio
  van en `price_override` (pestaña Precios corregidos).
- Renombres = alias (`POST /api/safp/acc/aliases`); splits/canjes/divisiones = acción corporativa
  (`POST /api/dividends/corporate-actions`). Después de cambiar datos: recalcular retornos
  (`POST /api/returns/monthly/rebuild` o botón "Recalcular ahora").
- Antes de cualquier acción destructiva, de escritura masiva o commit: preguntar.
- **No tocar los alias AGUAS/EMOS (#26, #27): los reviso yo.**
- Números con coma o punto decimal. `paid_amount` siempre en CLP.
- Documentos y respuestas en español. Verificar con datos reales; decir qué se probó y qué no.
- Me sirven las vistas que llevan directo a los datos con problemas (Extremos, Precios corregidos).

**Cómo arrancar:** `./start.sh` (tmux: postgres, pgweb, backend :8000, frontend :5173, shell). Parar: `./end.sh`.
Python: `PYTHONPATH=. .venv/bin/python …`. Pruebas: `PYTHONPATH=. .venv/bin/python -m pytest app/tests/ -q`
(fallan 3 conocidas, ver `pending.md`). Tipos web: `cd web && node_modules/.bin/tsc --noEmit -p .`.
Skill del proyecto: `/revisar-extremos [umbral] [nemo]` (busca acciones corporativas faltantes en meses extremos).

**Dónde quedamos (2026-11-27):**
- Recién agregado: ajuste por divisiones (spinoff) — GASCO 2016 → GNCHILE quedó bien; alias BICECORP → BICE;
  split MELON 51,97×1 (2011-05-26).
- Revisión de extremos con Google: confirmado **split 4×1 de D&S** (06-12-2004, historia de WMTCL) que falta
  en la base. Propuesta: forward_split 4:1 en `D&S`, fec_lim 2004-12-03. **Pendiente mi aprobación.**
- Lista de saltos fuertes sin evento para buscar en CMF: ver `pending.md`, sección precios y retornos, punto 2.

**Qué hacer primero:** pregúntame si cargo el split de D&S; luego sigamos con los pendientes de
`pending.md` (precios y retornos) en el orden indicado.
