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
  Amended by S7 (how validation gets the embedding).
- S7. User decision 2026-12-16 (T3 conflicted with comparativas 3.3 S5 "No se cruzan imports entre servicios";
  presupuestacion has no Gemini client): "El embedding viaja en la traza (Rec.)" — option text: "La extracción ya
  calcula el embedding del perfil cuando la huella no encuentra formato; se guarda en la traza (con el modelo) y
  al validar se copia a la fila nueva. Sin Gemini ni imports cruzados en presupuestacion. Si falta o falló, los
  dos nulos y lo completa el backfill. Costo: la traza pesa ~10 KB más en esos documentos."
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
- T3 [S5-S7] Validation copies the trace's embedding onto the format it inserts (null pair when absent or
  invalid) + backfill script for rows without embedding (or of another model).
- T3b [S7] Extraction side: Traza.embedding + Traza.embedding_modelo, set only when recuperar embedded the
  profile successfully (memoria exposes the vector it computed). Route: inline, test-first.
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
- L5. T2 design (parent, technical): gemini-embedding-2 docs (ai.google.dev/gemini-api/docs/embeddings, read
  2026-12-16): `client.models.embed_content(model="gemini-embedding-2", contents=text,
  config=types.EmbedContentConfig(output_dimensionality=768))`, values in `result.embeddings[0].values`, truncated
  dimensions come normalized, no task_type; symmetric task prefix "task: sentence similarity | query: {content}"
  for both the stored and the query text (same format on both sides).
  - New `services/extraccion/comparativas_agente/embeddings.py`: MODELO_EMBEDDING "gemini-embedding-2",
    DIMENSION_EMBEDDING 768, `texto_para_embeber(descripcion)` (the prefix), `embeber_descripcion(descripcion,
    *, cliente=None) -> list[float]` (cliente defaults to services.extraccion.config.get_next_client(), imported
    lazily; ValueError when the length is not 768), `vector_literal(valores) -> str` ("[v1,v2,...]", the text
    input of pgvector, used for the RPC parameter and the column).
  - memoria.py: Nivel adds "similitud"; CUPO_SIMILITUD 3; UMBRAL_SIMILITUD 0.85 (S2, one constant). `recuperar`
    takes `huella: Optional[str]`, `embeber: Optional[Callable[[str], list[float]]] = None`,
    `umbral: float = UMBRAL_SIMILITUD`. Order: cliente; formato by huella (no query when huella is None);
    only when no active format was found and embeber is given: embed `describir_perfil(perfil)`, call
    `client.rpc("buscar_formato_similar", {p_drogueria_id, p_doc_type, p_embedding: vector_literal(...),
    p_embedding_modelo: MODELO_EMBEDDING, p_umbral: umbral})`; a returned row gives that format's ámbito
    formato lessons at nivel "similitud" (cupo 3, same dedup by contenido_hash) and up to MAX_EJEMPLOS of its
    examples; then tipo. formato_id stays None for a similar format; MemoriaRecuperada adds
    `formato_similar: Optional[FormatoSimilar(id, similitud)]` and referencias() adds it. A failure of the embed
    or the RPC is caught inside recuperar (warning log with the exception type), so cliente and tipo lessons
    survive and the similarity is just absent (S6); other client errors keep propagating as today.
  - orquestador: `_recuperar_memoria` passes `embeber=embeddings.embeber_descripcion` and no longer returns early
    when huella is None (S4: recuperar runs with huella=None, both text and vision paths); the trace gets
    `formato_similar` (modelos.Traza: `formato_similar: Optional[FormatoSimilar]` with id and similitud;
    LeccionUsada.nivel adds "similitud").
  - prompt_builder: ETIQUETA_NIVEL "similitud" -> "similar format"; _ORDEN_NIVEL cliente 0, formato 1,
    similitud 2, tipo 3; PRECEDENCIA_LECCIONES says a [format] or [similar format] lesson wins over a [structure
    type] lesson (prompts without memory stay byte-identical; the example note stays as is).
- L6. Verify of T1 (bef2afd, gentle-ai-verify): S1, S2, S6 met for T1, risk item 2 met; no blockers. Read-only
  SELECT over literal rows on the test project: only the matching row passes the droguería, doc_type, activo,
  model and threshold filters; the threshold is inclusive (a 0.99504 row is kept at 0.995, nothing at 0.999);
  precedence reads (a <=> b) <= (1 - u). pg_default_acl grants EXECUTE on new public functions to anon and
  authenticated, so the revokes are needed. Its pytest run failed only because its isolated copy has no Supabase
  settings file; the parent ran the same tests in the workspace: 24 passed (L3). Advisory: a vector of another
  dimension raises (T2 degrades). T1 done.
- L7. T2 implemented (writer, test-first, uncommitted). New embeddings.py (MODELO_EMBEDDING, DIMENSION_EMBEDDING
  768, texto_para_embeber, embeber_descripcion with lazy get_next_client and ValueError on another length,
  vector_literal "[1.0,0.5,...]" from float repr). memoria.recuperar: huella Optional (no huella query when None),
  embeber, umbral=UMBRAL_SIMILITUD 0.85, CUPO_SIMILITUD 3, nivel "similitud"; similarity only when no active
  format by huella and embeber given; RPC buscar_formato_similar with the L5 params; embed/RPC failure (also a
  dimension mismatch) caught inside recuperar with a warning naming the exception type; examples query factored
  into _ejemplos. FormatoSimilar(id, similitud) is a frozen pydantic model in modelos.py shared by
  MemoriaRecuperada.formato_similar and Traza.formato_similar; LeccionUsada.nivel adds "similitud". referencias()
  adds "formato_similar" only when there is one (keeps the existing exact-dict test; deviation from a literal
  reading of L5). orquestador passes embeber=embeddings.embeber_descripcion and looks up with huella None (S4),
  both paths put formato_similar in the trace. prompt_builder: "[similar format]" tag, order cliente, formato,
  similitud, tipo, new PRECEDENCIA_LECCIONES ("a [client] lesson wins over a [format] or [similar format]
  lesson, and a [format] or [similar format] lesson over a [structure type] lesson"). RED: test_embeddings
  ImportError (collection error); test_memoria 17 failed/30 passed; test_prompt_builder 2 failed/73 passed;
  test_orquestador 6 failed/83 passed (the Traza default/old-trace test passed at RED since modelos changed with
  the memoria step). GREEN: tests/extraccion_agente 1103 passed (exit 0); 0054 structural test 4 passed (exit 0).
  Covers S1-S4, S6 for T2; S5 is T3.
- L8. Parent check of T2: `pytest tests/extraccion_agente` + 0054 structural: 1107 passed. Commit 21147bf. RDD
  assess (HEAD~1, committed): medium, review not due (under_budget); no verifier (no high-risk item: the
  recuperar signature change is backward compatible, the no-huella lookup is the requested S4). Risk: none.
  T2 done.
- L9. Worker q1 on T3: calling embeddings.py from presupuestacion would be the first cross-service import (3.3 S5);
  presupuestacion has no Gemini client. Asked the user: S7. Trace contract: Traza.embedding (list of 768 floats)
  and Traza.embedding_modelo (non-empty), both present only when the retrieval embedded the profile; validation
  checks length 768, finite numbers and a non-empty model, else inserts without both. T3b split out (extraction
  surfaces, separate worker).
- L12. User 2026-12-16, applying 0054 on the test project: "Error: Failed to run sql query: ERROR: 42501: permission
  denied to set parameter "hnsw.iterative_scan" AL QUERER APLICAR LA 54". Cause: a function SET clause for an
  extension parameter needs a superuser on Supabase; the error aborted the script, nothing was created. Fix
  (inline, test-first: the new test_sets_no_extension_parameter fails on bef2afd, which has `SET
  hnsw.iterative_scan`): no SET besides search_path; a MATERIALIZED CTE filters the droguería's own formats first
  and orders them exactly by distance (the HNSW index is not used by this function, so no post-filter miss).
  Structural 0053+0054: 10 passed. Read-only SELECTs on the test project: the body runs against the real table
  (0 rows); over literal rows another droguería's exact match and an inactive one are excluded, a 0.99504 row is
  kept at 0.85 and 0.995, nothing at 0.999.
