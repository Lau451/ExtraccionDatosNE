# comparativas 3.7: format retrieval by embedding similarity with a threshold

Task 3.7 of openspec/changes/comparativas-agente-formatos: retrieve the memory of the most similar active format
(gemini-embedding-2 at 768 over the profile description, cosine) when the huella finds none; empty below the
threshold. Embeddings are computed when validation inserts a format, plus a backfill script.

## Specs

- S1. tasks.md 3.7: "Test + `memoria.py`: recuperación por similitud con umbral; vacío por debajo del umbral."
  spec.md:168-169: "La recuperación MUST seguir este orden: formato del cliente, huella exacta, similitud." and
  "Una recuperación por similitud por debajo del umbral MUST devolver vacío." design.md:157-158: "4. **Similitud**
  (más adelante, tarea 3.7): pgvector sobre el embedding de la descripción del perfil, con umbral mínimo. Si no
  supera el umbral, no se recupera nada."
- S2. Threshold, user decision 2026-12-16: "Provisorio 0,85 configurable, calibrar en 3.8 (Rec.)" — option text:
  "Constante en memoria.py (similitud coseno ≥ 0,85); la medición 3.8 lo ajusta con datos reales."
- S3. When it runs, user decision 2026-12-16: "Solo si la huella no encuentra formato (Rec.)" — option text:
  "Respaldo: trae lecciones y ejemplos del formato activo más parecido sobre el umbral, en un nivel nuevo
  'similitud' con cupo 3. Si la huella encuentra uno, no se embebe nada (sin costo ni latencia)."
- S4. Documents without huella, user decision 2026-12-16: "Sí, buscar por similitud sin huella (Rec.)" — option
  text: "Es justo el caso donde la huella no ayuda; el embedding sale de la descripción del perfil, que existe
  aunque no haya encabezados. Guardar el formato sigue requiriendo huella."
- S5. Existing rows, user decision 2026-12-16: "Embeber al validar + script de backfill (Rec.)" — option text: "Al
  insertar el formato en la validación se calcula el embedding; si Gemini falla se guarda sin embedding (los dos
  nulos). Un script aparte completa las filas viejas y las que fallaron."
- S6. From 3.6 (tasks.md 3.6, design PA-2): model gemini-embedding-2 at 768, no `task_type` (the task goes as an
  instruction in the text); `embedding_modelo` names the model and only rows of the current model are compared;
  `<=>` lives in schema `extensions`. A similar format is not the document's format: `formato_id` (and
  processing_sessions.formato_documento_id) stays the huella's; the trace records the similar format and its
  similarity apart. Any failure of the embedding or the lookup degrades to no similarity, never blocks.

## Tasks

- T1 [S1, S6] Migration 0054: SQL function `buscar_formato_similar` (droguería, doc_type, embedding, model,
  threshold -> the most similar active format at or above the threshold), grants to service_role only; down,
  structural test, schema snapshot. Route: inline, test-first. Risk: item 2 (function grants). Commit: own.
- T2 [S1-S4, S6] `embeddings.py` (gemini-embedding-2, 768) + `memoria.recuperar` similarity level (nivel
  `similitud`, CUPO_SIMILITUD 3, UMBRAL_SIMILITUD 0.85, examples of the similar format) + orquestador runs it
  without huella too; trace. Route: inline, test-first.
- T3 [S5, S6] Validation embeds the format it inserts (null pair on failure) + backfill script for rows without
  embedding. Route: inline, test-first.
- T4 [S1-S6] User applies 0054 on test and production; read-only check on test; tasks.md/design.md close 3.7.

## Log

- L1. User 2026-12-16: "si" — to "¿Pusheo `d44a48c` y arranco la 3.7?". Pushed d44a48c.
- L2. Exploration (gentle-ai-explore): nothing for similarity exists; validation inserts formats through
  presupuestacion/extraccion repository.guardar_formato_documento with its own `_describir_perfil` copy; the
  orchestrator returns without memory when there is no huella; PostgREST cannot order by `<=>`, so a SQL function
  is needed. Decisions S2-S5 asked and answered.
- L3. T1 inline, test-first: RED 4 failed (no 0054), GREEN 0051-0054 structural 24 passed. Read-only check on the
  test project: the function's SELECT (literal 768-dim vector, OPERATOR(extensions.<=>), threshold 0.85) parses
  and runs (0 rows: no embeddings yet); `hnsw.iterative_scan` exists with values off/relaxed_order/strict_order
  (default off); `1 - ('[1,0,0]' <=> '[1,1,0]')` = 0.7071 (similarity = 1 - cosine distance).
- L4. T1 commit bef2afd. Assess (escalated item 2): high, review due. Native review review-ae9cde57cd9f7d8e (risk,
  reliability; 2 model runs, pi_host_relay): approved, receipt burned. Advisory: R3-001 only a text-equality test,
  no executable proof of threshold/filters/ties (plan: integration test against the test project once 0054 is
  applied, in T4); R3-002 strict_order needs pgvector >= 0.8.0 (production has 0.8.0, L10 of 3.6); R3-003 a
  dimension mismatch raises instead of returning empty (T2's caller degrades on any exception, S6).
