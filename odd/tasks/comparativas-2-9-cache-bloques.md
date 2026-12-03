# Comparativas: per-block model cache for measurement scripts (task 2.9)

Stage 2 of openspec `comparativas-agente-formatos`. Lets measurement runs reuse model answers so a change to criteria, post-process or validators re-asks only the model calls whose input changed.

## Specs

- S1. tasks.md 2.9 (verbatim): "Caché por bloque solo para los scripts de medición (nunca en producción): clave = texto y contexto del bloque, versión del prompt base, modelo y config. Si se cambia un criterio o un validador, se vuelven a pedir solo los bloques cuya clave cambió (hoy una corrida completa tarda de 40 min a 2 h). Opción `--sin-cache` para las corridas de 2.0b, porque el caché congela una sola muestra del modelo."
- S2. Never in production: production code paths (`services/`) must not read any cache setting (env var, file, default dir). The cache is installed only by `scripts/linea_base_comparativas.py` (injection or wrapper around the model call), so the API/background extraction behaves exactly as today.
- S3. Key: a hash of everything that determines the model answer for that call: model id, generation config, and the full rendered request (system/base prompt and its version, block text, block context). Covers both the per-document analysis call and the per-block extraction calls, so a post-process-only change replays a whole document with zero model calls.
- S4. Only successful model answers are stored; errors, exceptions, safety blocks or answers the pipeline rejects as unusable are not cached. Writes are atomic (temp file + rename).
- S5. `--sin-cache` runs without reading or writing the cache. The run's `resumen.json` reports cache hits and misses (total and per document).
- S6. Cache location: `<COMPARATIVAS_REFERENCIA_DIR>/cache_modelo/` by default (one cache per reference folder), overridable by a script option.

## Tasks

- [x] T1 (S1-S6) Test + cache wrapper and its wiring in `scripts/linea_base_comparativas.py`. Route: worker, test-first.
- [x] T2 (S3, S5) Check: a second run of one small document with the cache gives the same CSVs with 0 model calls; `--sin-cache` makes model calls. Route: inline.
- [x] T3 Record in tasks.md 2.9. Commit: docs(comparativas).

## Log

- L1 (user, 2026-12-03): "vamos con 2.9".
- L2: T1 commit 1d8e585 (worker, test-first, 1031 passed; services/ unchanged). T2 with Gemini: Pliego 461 + 624.26 on an empty cache, run 20261203-150233 0 hits / 5 misses, run 20261203-150554 5 hits / 0 misses, both CSVs byte-identical. --sin-cache covered by unit tests. Known gap (S4): valid JSON later rejected by the pipeline is still cached.
