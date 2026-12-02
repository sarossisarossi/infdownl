# mdhub — reglas para Claude

## Secretos: `.env` no se lee ni se muestra

- **Nunca** abrir, leer, imprimir, buscar con grep ni citar `.env`, ni sus copias (`.env.*`), por ningún medio:
  Read, cat, grep, sed, `$(…)`, `source`, scripts. Tampoco para sacar la URL de la base.
- La configuración se usa solo a través de `app.config.get_settings()`, dentro del código. Nunca se imprime
  ningún valor de configuración: token EODHD, `DATABASE_URL`, contraseñas.
- Para consultar la base: `PYTHONPATH=. .venv/bin/python -c "from app.db import SessionLocal; …"`. No usar
  `psql` con la URL armada desde `.env`.
- Para llamar a EODHD a mano: `from app.ingest.eodhd import _token` dentro del script, sin imprimirlo. En los
  errores, el token se reemplaza por `***`.
- Si el usuario pega un token o una contraseña en el chat, no repetirlo nunca: ni en respuestas, ni en código,
  ni en archivos, ni en comandos.
- Si hace falta cambiar algo de `.env`, pedírselo al usuario y decirle qué variable cambiar, sin pedirle el valor.

## Datos

- **No borrar datos ni editar tablas a mano.** Todo cambio va por la API y queda en `dividend_change_log`. Lo
  anulado se marca con `revoked_at`, no se borra.
- El parquet SAFP no se modifica. Las correcciones de precio van en `price_override`.
- Esquema `eodhd`: lo descargado se guarda tal cual llega. Lo que desaparece se marca con `removed_at`. El
  relleno `99999.99999` se trata al leer (vista `eodhd.dividend_clean`).
- No tocar los alias AGUAS/EMOS (#26, #27): los revisa el usuario.
- Antes de cualquier acción destructiva, de escritura masiva, de descarga masiva que gaste cuota EODHD o de
  un commit: preguntar.
- Números con coma o punto decimal. `paid_amount` siempre en CLP.

## Forma de trabajo

- Documentos y respuestas en español.
- Verificar con datos reales y decir qué se probó y qué no.
- Al usuario le sirven las vistas que llevan directo a los datos con problemas.
- Pruebas: `PYTHONPATH=. .venv/bin/python -m pytest app/tests/ -q`. Tipos del frontend:
  `cd web && node_modules/.bin/tsc --noEmit -p .`
- Documentación de uso en `USER_README.md`; pendientes y lo hecho en `pending.md`; ramas de git y qué
  incluye cada una en `RAMAS.md`.
