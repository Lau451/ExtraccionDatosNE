# Comparativas 2.6: per-renglón warnings in GET /extracciones/{id}/filas

Stage 2 of openspec `comparativas-agente-formatos`. `services/presupuestacion/extraccion` returns, next to the rows, the
agent's problems per renglón, read from the result JSON at `extraction_results.resultado_path`. Frontend is task 2.7.

## Specs

- S1. tasks.md 2.6 (verbatim): "2.6 Test + cambio en `presupuestacion/extraccion`: `GET /extracciones/{id}/filas` devuelve advertencias por renglón." design.md:400 (verbatim): "`GET /extracciones/{id}/filas`: suma `advertencias` por renglón, leídas del JSON de resultado."
- S2. User 2026-12-06, severities (verbatim): "Errores y advertencias (Recomendado)" — every problem in `traza.problemas`, with its severity so the UI can tell them apart (escala de precio included).
- S3. User 2026-12-06, renglones without a visible row (verbatim): "Devolverlos igual por renglón (Recomendado)" — cobertura gaps and offers outside the top 3 keep their renglón key even when no row is shown.
- S4. Shape (parent): `FilasExtraccionOut` gains `advertencias_por_renglon: dict[str, list[ProblemaFila]]` and `advertencias_generales: list[ProblemaFila]`, both empty by default. `ProblemaFila` = `tipo`, `severidad` ("error" | "advertencia"), `bloque` (int | None), `detalle`. Key = renglón normalized with the extractor's rule (`normalizar_renglon`: "01", "1.0", " 1 " -> "1"; anything else as written). Problems keep the JSON order. A problem without renglón goes to `advertencias_generales`. Source: `traza.problemas` only; the JSON's plain `advertencias` strings are not used (they are already in `traza.problemas`, orquestador.py:174).
- S5. Never fails the endpoint (parent): both fields are empty for a non-comparativa document, `resultado_path` NULL (agent off, extraction older than 0048), a missing or unreadable file, invalid JSON, a JSON without `traza` or `problemas`. A malformed problem entry is skipped. An unreadable or invalid file logs a warning.
- S6. Unchanged (parent): rows, columns, the top-3 cut, `editable`, and every other field; licitación and orden_compra responses only gain the two empty fields. The router's select adds `resultado_path`.

## Tasks

- [x] T1 (S1-S6) Test-first in `services/presupuestacion/extraccion` (models, service, router) and its tests. Route: inline. Commit: feat(comparativas) (see L3).

## Log

- L1 (user, 2026-12-06): "si seguimos asi" (after the 2.5 follow-ups, commit 46e1d52, start 2.6).
- L2 (explore mxcfj953-1-tssw): per-renglón data is `traza.problemas` (`Problema`: tipo, severidad, bloque, renglon, detalle; modelos.py:72-79), not the flat `advertencias` list[str]. Endpoint router.py:76-89 (select lacks resultado_path), service `leer_filas_extraccion` service.py:210 (comparativa branch :268-294, top 3 :94), `FilasExtraccionOut` models.py:201. Tests: tests/extraccion/test_service.py, test_router.py:351 (integration), test_comparativas_top3_presupuestacion.py. Frontend type frontend/src/lib/api/extracciones.ts:59-87 (task 2.7). `Problema` has no proveedor: provider-level targeting needs an agent change (out of 2.6). Hoja is in neither the CSV nor `Problema.renglon`: repeated renglón numbers across sheets share a key.
- L3 (parent): T1 done inline. `ProblemaFila` + two fields in `FilasExtraccionOut` (models.py); `_advertencias_del_resultado` + `_normalizar_renglon` (same rule as the extractor, presupuestacion does not import services.extraccion) in service.py, called only in the comparativa branch; router select adds `resultado_path`. Tests: tests/extraccion/test_advertencias_filas.py (15, unit) + test_router.py integration test. RED 8 failed/8 passed (the empty-field cases pass on the model default); GREEN 16 passed; `pytest tests/extraccion` 387 passed. Risk: none (new optional response fields; other document types only gain them empty, pinned).
