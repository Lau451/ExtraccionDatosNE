# comparativas 3.3: recognize a known format by huella and save it at validation

Task 3.3 of openspec/changes/comparativas-agente-formatos, reduced by the user (L3): the analysis still runs; the
huella only recognizes the format, and the format is saved when the extraction is validated.

## Specs

- S1. tasks.md 3.3 as written: "Test + orquestador: omitir el análisis cuando la huella es conocida." User decision
  2026-12-13: "Analizar igual; la huella solo reconoce el formato (Rec.)" — option text: "Se sigue llamando al
  modelo. Con la huella se busca el formato conocido, se anota su id en la traza y en la sesión y se le pasa la
  memoria a la 3.4. Saltear la llamada queda para después de medir en la 3.8."
- S2. Extraction side: after the analysis, the agent looks up the memory with
  `memoria.recuperar(client, drogueria_id=..., doc_type="comparativa", huella=..., perfil=..., cliente_id=...)`
  only when a droguería and a Supabase client are given; without them (scripts, baseline runs) it behaves exactly
  as today. The found active format id goes to `Traza.formato_documento_id` and to
  `processing_sessions.formato_documento_id`; the retrieved memory travels on the agent result for 3.4 (no prompt
  change in 3.3).
- S3. A memory lookup failure never blocks or changes the extraction: it is logged as a warning and the extraction
  continues with no format.
- S4. The result JSON trace carries the data validation needs: `huella` (already there) and `perfil` = the
  PerfilEstructura dump without `proveedores` (same shape memoria.guardar_formato stores).
- S5. User decision 2026-12-13: "Perfil en la traza; presupuestacion lo guarda (Rec.)" — option text: "La
  extracción deja la huella y el perfil sin proveedores en la traza del JSON de resultado. Al validar,
  presupuestacion inserta el formato con su propio repositorio y anota formato_id en la corrección. No se cruzan
  imports entre servicios."
- S6. Validation side: when a comparativa is validated and its result trace has `huella` and `perfil`, the format
  is inserted into `formatos_documento` for (drogueria_id, 'comparativa', huella) if missing (insert ignoring
  duplicates, never overwriting), and its id is written to `extraccion_correcciones.formato_id` of that validation.
  Every query filters by drogueria_id (service_role). A failure never blocks the validation (same fire-and-forget
  as the correction).
- S7. User decision 2026-12-13: "Se trata como desconocido, sin reactivarlo (Rec.)" — option text: "Alguien lo
  desactivó por algo: no se usa su memoria y guardar no lo revive." -> an inactive format is never reactivated,
  never used for memory, and its id is not written to the correction.
- S8. `cliente_id` of the upload (`/procesar` form field) reaches the agent as an optional hint (design 3.3: "El
  cliente es solo una pista de prioridad, no un filtro").

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 | S1-S4, S7, S8 | worker A: extraction side (thread ids and client, lookup, trace perfil, session column) | 43b134e |
| T2 | S5-S7 | worker B: validation side (presupuestacion repository insert + correction formato_id) | c2c9914, 04d5422 |
| T3 | S2, S3, S6, S7 | gentle-ai-verify (Risk items 1 and 2) + native review per commit | verify L7; reviews review-e1229e2d461f7e11, review-6fbf4ed83aeb151d |
| T4 | S2, S3, S8 | inline: fix R4-001 (keep the trace) + non-UUID cliente_id hint | 8ebc913 |

## Log

- L1. User 2026-12-13: "sii" (push and start 3.3).
- L2. Map (gentle-ai-explore 2026-12-13): huella_estructural needs layout and provider names from the model; the
  stored profile has no providers and only OFERENTE-labelled providers are detectable by code, so skipping the
  analysis needs a provider detector that does not exist. ejecutar has no ids; main passes session_id and
  drogueria_id to procesar_comparativa, cliente_id only resolved in /procesar. validar_extraccion hook
  _guardar_correccion_comparativa writes "formato_id": None (service.py:~1510), service_role client, reads the
  result JSON trace (service.py:~109-129); no presupuestacion module imports services.extraccion.
- L3. User decisions 2026-12-13: scope "Analizar igual; la huella solo reconoce el formato (Rec.)"; saving "Perfil
  en la traza; presupuestacion lo guarda (Rec.)"; inactive "Se trata como desconocido, sin reactivarlo (Rec.)".
- L4. Parent choices: the trace contract between T1 and T2 is `traza["huella"]` (str) and `traza["perfil"]` (dict,
  PerfilEstructura dump without proveedores), so both workers run in parallel. Format name = the document name
  stem. Counters `usos` / `validadas_sin_cambios` are NOT written in 3.3: each validation already records
  formato_id and sin_cambios in extraccion_correcciones, so the counts are derivable without a read-modify-write
  race; writing them is left for the learning stage.
- L5. T2 2026-12-13 (worker B): repository.buscar_formato_documento / guardar_formato_documento (drogueria_id on every
  query, upsert ignore duplicates + read-back, never updates), service._formato_id_de_la_comparativa (nombre =
  source_filename stem, catches every error with a warning), _describir_perfil copied from memoria.describir_perfil
  (no cross import). Tests tests/extraccion_validacion/test_formato_al_validar.py: RED 5 failed / 3 passed, GREEN 8;
  + test_extraccion_correcciones 17 passed; test_service/test_router/test_nuevo_proceso 103 passed. Commit c2c9914.
  Native review review-e1229e2d461f7e11 (risk, resilience, reliability; escalated item 1) approved with suggestions:
  R3-001 concurrent-save and RuntimeError paths untested; R3-002 _describir_perfil not compared with the extraction
  side; R3-003 unreadable/missing/malformed result file path untested.
- L6. T1 2026-12-13 (worker A): commit 43b134e. Native review review-6fbf4ed83aeb151d (range c2c9914..04d5422,
  risk/resilience/reliability, escalated item 1) approved and acknowledged 2026-12-14 with advisories:
  R3-001 cerrar_sesion writes formato_documento_id even when None (would overwrite an earlier non-null value);
  R3-002 empty-string cliente_id not tested; R3-003 trace without perfil not asserted; R4-001 the retry at
  persistent_chunking.py:256-257 drops traza together with formato_documento_id, so an FK rejection on the format
  id loses the trace (fix: retry first without formato_documento_id only); R4-002 a failed lookup is
  indistinguishable from an unknown format in the trace (matters for the 3.8 measurement).
- L7. T3 verify 2026-12-14 (gentle-ai-verify, read-only, fake env, no live Supabase): S1-S8 all pass; focused suite
  tests/extraccion_agente + tests/extraccion_validacion + tests/test_main_integration.py 1077 passed (twice);
  23/23 probes (extraction-written perfil gives the same formatos_documento row as memoria.guardar_formato; other
  droguería ignored; inactive format never upserted). Full suite not run (background job lost). Confirmed R4-001 by
  simulating FK 23503: the retry drops traza too (dropping traza on APIError predates 3.3; 3.3 adds a new trigger).
  New advisory: cliente_id is a free Form string never checked as UUID; a non-UUID value would make the whole
  lookup fail (extraction continues, S3) and lose the format id.
- L8. User 2026-12-14: "ARREGLA Y DESPUES PUSHEA". T4 inline, test-first (RED 5 failed): cerrar_sesion retries
  first without formato_documento_id keeping traza, then without both; orquestador._cliente_id_como_pista drops a
  non-UUID cliente_id hint with a warning (lookup still runs). Focused 1108 passed; full suite
  `pytest -q -m "not integration"` 3084 passed, 4 skipped. RDD assess medium, review not due. Commit 8ebc913.
  Open follow-ups: R3-001 None overwrite (harmless today, column NULL before close), R3-002/R3-003 untested
  branches, R4-002 failed lookup indistinguishable from unknown format (relevant for 3.8). Task 3.3 DONE.
