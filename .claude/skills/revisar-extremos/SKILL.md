---
name: revisar-extremos
description: Revisa los retornos mensuales extremos de las acciones SAFP buscando en la web si ese mes hubo una acción corporativa (split, canje, liberadas, fusión, división, aumento de capital, dividendo grande) que falte en la base. Uso /revisar-extremos [umbral, ej. 0.5] [nemo opcional]. Solo investiga y resume; no carga nada sin que el usuario lo pida.
---

# Revisar retornos extremos contra acciones corporativas

Objetivo: para cada mes con retorno total extremo, averiguar si se explica por una acción corporativa no
registrada, y entregar al usuario un resumen para que decida qué cargar. **No registrar nada por cuenta propia.**

## 1. Obtener los casos con contexto

```bash
cd /mnt/data/projects/mdhub
PYTHONPATH=. .venv/bin/python scripts/extremos_contexto.py --umbral 0.5 --json <scratchpad>/extremos.json
```

Argumentos: umbral = primer argumento (por defecto 0.5 = ±50 %). Si se da un nemo, filtrar a ese nemo.
Si la tabla de retornos está desactualizada, recalcular antes: `POST /api/returns/monthly/rebuild`.

Cada fila trae: salto diario más grande del mes (fecha, antes → después, razón), `revierte` (el precio vuelve
al nivel previo en ≤3 meses) y eventos/dividendos ya registrados entre 2 meses antes y 1 después.

## 2. Priorizar (leer las señales antes de buscar)

- **Salto de un día con razón ≤ 0,5 o ≥ 2 que no revierte** → candidato fuerte a split / canje / agrupación.
  Comparar la razón con números "redondos" (1:10, 1:100, 51,97…).
- **Caída grande con evento ya registrado cerca** → el evento existe pero quizá con ratio o fecha mal; revisar
  en Price + CA (`/api/safp/acc/{nemo}/prices-adjusted`, campo `events[].reason`).
- **Revierte en pocos días** → más probable precio mal publicado (pestaña Precios corregidos), no CA.
- **Muchos saltos chicos en el mes / acción poco transada** → probablemente movimiento real; buscar igual pero
  con menor prioridad.

## 3. Buscar en la web

Una búsqueda por acción y período (agrupar meses cercanos de la misma acción). Usar el nombre de la empresa,
no solo el nemo. Consultas tipo:
- `"<empresa>" canje acciones <mes> <año>` / `división de acciones` / `aumento de capital` / `fusión`
- `"<empresa>" hecho esencial <año> acciones`
Fuentes útiles: CMF (cmfchile.cl, hechos esenciales), Bolsa de Santiago, prensa (Diario Financiero, El
Mercurio Inversiones, La Tercera Pulso), memorias anuales.

## 4. Cruzar con la base

Antes de proponer algo, verificar que no esté ya registrado: `corporate_actions_review` (join `stocks`,
`corporate_action_type`) y `nemo_alias` para renombres. Un renombre se registra como alias, no como CA.

## 5. Entregar el resumen

Solo los casos **con** evento encontrado, en una tabla: acción, mes, retorno, salto observado, qué pasó
(tipo y ratio), fuente (link), ¿está en la base?, propuesta concreta (tipo, fec_lim, ratio). Luego, aparte y
breve, cuántos casos no tuvieron evento (y si alguno parece precio mal publicado). Esperar a que el usuario
diga qué cargar; para cargar usar `POST /api/dividends/corporate-actions` (tipo, descrip, fec_lim, legs) y
después recalcular retornos.
