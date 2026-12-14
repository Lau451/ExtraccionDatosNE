# comparativas 3.4: prompt layers 4 (lessons) and 5 (examples) from the format memory

Task 3.4 of openspec/changes/comparativas-agente-formatos: the memory that 3.3 retrieves reaches the extraction
prompt. Today formato_lecciones and formato_ejemplos are empty (lessons come in stage 4), so tests use fakes.

## Specs

- S1. tasks.md 3.4 as written: "Test + `prompt_builder.py`: capas 4 y 5; solo lecciones `validada`. La traza guarda
  id y versión de cada lección y ejemplo recuperado." Design 3.4 table: "| 4 | Lecciones validadas |
  `formato_lecciones` | Sí |" and "| 5 | Ejemplos | `formato_ejemplos` | Sí |"; "La capa 1 no se modifica nunca en
  tiempo de ejecución. Las demás agregan, no reemplazan."
- S2. Layer 4 lists the lessons of the retrieved memory (memoria.recuperar already returns only `validada` and
  current ones), ordered cliente, formato, tipo. Whole lessons are added until the layer cap; a lesson is never cut
  in the middle, and a lesson left out is not recorded as used.
- S3. Layer 5 shows the retrieved examples (at most 2): the input fragment and its expected output, labelled as an
  example whose providers are not this document's. Whole examples until the cap, never cut.
- S4. Without memory, or with a memory that has no lessons and no examples, every prompt is byte for byte today's
  (model cache keys and measurements unchanged) and Traza.capas does not list 4 or 5.
- S5. The reprocessing rounds use the same layers 4 and 5 as the first pass.
- S6. User decision 2026-12-14: "Solo lecciones en visión (Rec.)" — option text: "Las lecciones son instrucciones en
  texto y sirven igual. Los ejemplos son fragmentos de tabla en texto y no se parecen a una imagen, así que en
  visión no van."
- S7. User decision 2026-12-14: "Precedencia en el prompt (Rec.)" — option text: "La capa de lecciones dice que las
  reglas base ganan y que la lección más específica (cliente > formato > tipo) gana sobre la más general.
  Registrar conflictos queda para la prueba antes de aprobar una lección (4.4b), donde sí se pueden detectar."
- S8. The trace records, for the lessons actually put in the prompt, id, version and nivel (Traza.lecciones), and
  the ids of the examples actually put in it (Traza.ejemplos); both empty when none.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 | S1-S8 | gentle-ai-worker (context backstop), test-first: prompt_builder layers 4/5, extractor + orquestador + lector_vision threading, Traza | 5790f17 |
| T2 | S1-S8 | close: tasks.md 3.4, this document, mirror | this commit |

## Log

- L1. User 2026-12-14: "dale arranquemos" (start 3.4 after the proposal: layers 4 and 5 in prompt_builder, tested
  with fakes because formato_lecciones / formato_ejemplos are empty until stage 4).
- L2. Map (parent, 2026-12-14): construir_prompt(perfil, bloque, instrucciones, problemas) builds layers 1/2/3/6
  with TOPE_TOKENS caps; extractor.extraer_bloques -> _extraer_bloque -> _extraer_partes -> construir_prompt;
  orquestador.ejecutar passes instrucciones to extraer_bloques and validar_y_reprocesar, memoria only reaches
  _ejecutar_vision; lector_vision.leer_presupuestos appends client instructions to PROMPT. Traza.lecciones is
  list[str], unused anywhere else; MemoriaRecuperada.referencias() gives lesson id/version/nivel and example ids.
- L3. User decisions 2026-12-14: S6 and S7.
- L4. Parent choices: caps layer 4 = 800 tokens, layer 5 = 1500 tokens; Traza.lecciones becomes a list of
  {id, version, nivel} (no stored trace has a lesson yet) and Traza.ejemplos is added.
- L5. Parent plan for T1 (2026-12-14), binding for the writer:
  - prompt_builder: TOPE_TOKENS[4] = 800, TOPE_TOKENS[5] = 1500; titles "=== VALIDATED LESSONS ===" and
    "=== EXAMPLES ===". Layer 4 opens with a precedence note (S7): the rules above always win over a lesson; a client
    lesson wins over a format lesson, and a format lesson over a structure-type lesson. One line per lesson with its
    level tag, ordered cliente, formato, tipo (stable within a level). Layer 5 opens with a note that the examples
    use synthetic values and their providers and indices are their own, not this document's; each example shows its
    fragmento_entrada and salida_esperada (json.dumps ensure_ascii=False when it is not a str). Whole items until the
    cap (S2, S3); layers 4/5 never get MARCA_TRUNCADO.
  - A public pure function (e.g. `memoria_en_prompt(memoria) -> MemoriaEnPrompt` with the layer texts and the used
    lessons/examples) so construir_prompt and the orchestrator trace use the same selection.
  - construir_prompt(perfil, bloque, instrucciones_cliente=None, problemas=(), memoria=None): layer order 1,2,3,4,5,6
    then the block; None or empty memory -> byte-identical output (S4).
  - extractor: `memoria` keyword threaded extraer_bloques -> _extraer_bloque -> _extraer_partes (also the halves on
    truncation) -> construir_prompt.
  - orquestador: ejecutar passes memoria to extraer_bloques and to validar_y_reprocesar (new keyword, forwarded to
    its extraer_bloques call, S5); Traza.lecciones = used lessons as {id, version, nivel}, Traza.ejemplos = used
    example ids, on the text path when layers 4/5 were used, and lessons only on the vision path (S6, S8).
  - lector_vision.leer_presupuestos(ruta, perfil, instrucciones_cliente=None, lecciones=()): appends layer 4 text
    (same function) after the client instructions; never examples (S6). Without lessons the prompt is unchanged.
  - modelos.Traza: lecciones: list[LeccionUsada] (id: str, version: int, nivel: str); ejemplos: list[str] = [].
- L6. T1 2026-12-14 (gentle-ai-worker, test-first): RED 20 failed / 189 passed (memoria/lecciones keywords and
  memoria_en_prompt missing; test_orquestador could not import LeccionUsada). GREEN: agente+extraccion+validacion
  1531 passed, 4 skipped; full suite `pytest -q -m "not integration"` 3111 passed, 4 skipped. Parent-approved edits
  outside the first surfaces: test_modelos.py (lecciones as {id, version, nivel}), test_comparativas_agente_fachada.py
  ("ejemplos": [] in the expected trace), tests/scripts/test_validar_corrida_comparativas.py (fake _extraer accepts
  memoria). scripts/validar_corrida_comparativas.py:129 wraps with *args/**kwargs, unchanged. Deviations from L5:
  lessons/examples recorded only when layer 4/5 is in the final capas (differs only with no blocks); an item over the
  cap alone, or any after the first that does not fit, is left out; nothing fits -> no layer. Parent spot check
  1084 passed; commit 5790f17 (parent commits: worker may not commit). RDD assess medium, review not due.
  Follow-up: the layer 4/5 wording can only be measured once formato_lecciones / formato_ejemplos have rows (stage 4).
