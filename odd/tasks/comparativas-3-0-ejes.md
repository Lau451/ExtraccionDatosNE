# Comparativas 3.0: closed analysis axes `clase_documento`, `marca_en`, `hojas`

Task 3.0 of openspec `comparativas-agente-formatos` (design 3.2, DEC-9). `clase_documento` already exists end to end
(presupuestos sueltos); this adds `marca_en` and `hojas` and measures that the classification is stable across runs.

## Specs

- S1. Task text (openspec tasks.md 3.0): "3.0 Test + analizador: ejes cerrados `clase_documento`, `marca_en` y `hojas`
  (design 3.2, DEC-9), con `otro` donde corresponde; `layout` no cambia y `ubicacion_marca` sigue como descripción
  libre. Los ejes van en la traza (2.5). Medir que la clasificación del set de referencia sea estable entre corridas."
- S2. Values (design.md 3.2 table): `marca_en`: `columna_propia`, `celda_del_precio`, `fila_aparte`, `no_informada`,
  `otro`; `hojas`: `una`, `varias_una_valida`, `varias_validas` (no `otro`). `clase_documento` keeps its current five
  values (`comparativa`, `acta_adjudicacion`, `listado_pedido`, `presupuestos_sueltos`, `otro`; `presupuestos_sueltos`
  is routed by orquestador.py:119 and stays). Design rule: "Gemini solo elige de la lista (enum en
  `response_schema`); no inventa categorías." and "Un documento que no encaja en un eje queda en `otro` y se procesa
  igual".
- S3. Schema and prompt: both new axes are STRING enums in the analysis `response_schema` and in `required`; the
  prompt defines every value; a value outside the list is an error without retry (as `clase_documento`). `layout`,
  `ubicacion_marca` (free text) and the fingerprint (huella) do not change.
- S4. Old profiles (user 2026-12-12, "marca_en=otro, hojas=una (Rec.)"): a stored profile without the axes loads
  with `marca_en="otro"` and `hojas="una"`.
- S5. Trace: `Traza.marca_en` and `Traza.hojas` are optional (None for results stored before), set from the profile
  on the block path and the vision path, like `Traza.clase_documento`.
- S6. Stability measurement (user 2026-12-12, "Script solo de análisis, 3 corridas (Rec.)"): a script that runs only
  the analysis call, without model cache, N times (default 3) over the reference set, and compares the axes
  (`layout`, `clase_documento`, `marca_en`, `hojas`) document by document; it writes a JSON report and prints which
  documents are stable and which change, with the values per run. Tests never call Gemini.
- S7. Criterion (user 2026-12-12, "Reportar y ajustar el prompt una vez (Rec.)"): unstable documents are recorded;
  one adjustment of the prompt definitions is tried and measured again; what stays unstable is left as a follow-up.
- S8. marca_en follow-up (user 2026-12-12, "resolvamos el pendiente y luego 3.1"; rule "Código decide si hay marca,
  modelo dónde (Rec.)"): "sin encabezado MARCA/LAB/OBS  -> no_informada (código) / con encabezado: modelo:
  columna_propia | celda_del_precio | fila_aparte -> se respeta / modelo: otro | no_informada -> columna_propia".
  Recorded in design.md 3.2 as a change to DEC-9.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 | S2-S5 | worker (axes in model, schema, prompt, trace) | dc2e88f |
| T2 | S6 | worker (analysis-only stability script) | 475f192 |
| T3 | S6, S7 | parent (run 3 analyses over the reference set, report) | run only (L7) |
| T4 | S7 | parent (one prompt adjustment + re-measure, only if T3 shows unstable docs) | 8502998 |
| T5 | S1 | parent (record in openspec tasks.md 3.0) | see L11 |
| T6 | S8 | parent inline (fijar_marca_en + design note + re-measure) | 2da7bd8 |

## Log

- L1. User 2026-12-12: "bien fijate que esas tareas queno estan  tildadasse  completaron y ssi es asi vamos con la
  3.0" (4.1/4.2/4.2b checked off in 32f79ff).
- L2. Map (gentle-ai-explore 2026-12-12): modelos.py:17 ClaseDocumento, :39-56 PerfilEstructura (clase_documento
  default "comparativa"), :231 Traza.clase_documento; analizador.py:756-788 schema (enum via get_args, every field
  required; test_analizador.py:465 asserts required == model fields), :796-823 prompt, :728-744 huella (layout +
  headers); orquestador.py:168 and :215 set the trace; fixtures test_lector_vision.py:20 and
  tests/extraccion/test_comparativas_agente_fachada.py:252 (expected trace dict). No consumer branches on marca_en or
  hojas. linea_base CacheModelo key includes prompt and schema: the change misses the analysis cache.
- L3. User decisions 2026-12-12: old profiles "marca_en=otro, hojas=una (Rec.)"; measurement "Script solo de
  análisis, 3 corridas (Rec.)"; criterion "Reportar y ajustar el prompt una vez (Rec.)".
- L4. T2 2026-12-12 (worker): scripts/estabilidad_ejes_comparativas.py parses once (parse_document_fragmentos on a
  short temp copy, lb.copia_de_trabajo) and calls analizar_estructura N times without cache, as orquestador.py:116-117;
  axes read with getattr (None if missing); report corridas/ejes/documentos/totales (estables, inestables,
  con_errores); default output <ref>/estabilidad_ejes/<timestamp>.json; exit 2 on bad args/no documents. RED: import
  error (module missing); GREEN 15 passed; tests/scripts 151 passed. A scanned PDF's parser may itself call Gemini
  (once per document). Run: `venv/Scripts/python -m scripts.estabilidad_ejes_comparativas "$COMPARATIVAS_REFERENCIA_DIR"
  --corridas 3`.
- L5. T1 2026-12-12 (worker, status partial only because T2's test file was mid-write at its final collection):
  modelos.py MarcaEn/Hojas Literals, PerfilEstructura defaults otro/una, Traza Optional None; analizador.py schema
  enums + required, prompt definitions; orquestador.py both Traza sites. RED 17 failed / 187 passed, GREEN 204 passed;
  suite without T2 test 1560 passed, 4 skipped. No doc under docs/ lists profile or trace fields. Parent translated
  the new prompt definitions to English to match the rest of _PROMPT_ANALISIS (the Spanish wording was a parent
  handoff error) and the matching test assertion. Parent rerun: tests/extraccion_agente tests/extraccion tests/scripts
  1575 passed, 4 skipped. RDD assess 32f79ff..dc2e88f: medium, review not due. Risk: none (additive optional trace
  fields; no step branches on the new axes; prompt quality measured in T3).
- L6. Native review 2026-12-12 of d0d0a79..d8b63ad (lenses readability/reliability, lineage review-d8ef8f23f31cda86):
  approved, authority burned. Advisories (follow-up, script only): R3-001 TemporaryDirectory cleanup outside the
  try/except, a Windows PermissionError would abort the whole run with no report; R2-002/R3-002 fallo_parseo bound only
  in except; R2-001 default report folder prefers $COMPARATIVAS_REFERENCIA_DIR over the input folder (undocumented);
  R2-003 duplicated _parsear/_analizar injection; R3-003 prompt test `otro (` also matches clase_documento's otro.
- L7. T3 2026-12-12: Ejemplos-comparativas/estabilidad_ejes/t3-20261212.json (17 min 50 s, 26 docs, 0 errors): 23
  stable, 3 unstable: ANAULA marca_en columna_propia|otro|columna_propia; PEDIDO 2099 marca_en otro|no_informada|
  no_informada; PlanillaPreAdj clase_documento comparativa|acta_adjudicacion|comparativa. Expected CSVs: PEDIDO 2099 and
  PlanillaPreAdj are all "sin marca" (right value no_informada; PlanillaPreAdj stable but wrong, otro x3); ANAULA has a
  brand on every offer; PlanillaPreAdj has 81 renglones with up to 12 offers each (a comparativa, not an award report).
- L8. T4 2026-12-12 (one adjustment, S7): prompt clase_documento says a pre-adjudication sheet with several bidders per
  item is comparativa and acta_adjudicacion lists only the winning offer; marca_en: columna_propia includes its own
  field next to each offer, no_informada is used (not otro) when no offer gives a brand, otro only when brands are
  given elsewhere (8502998). Review advisories fixed in 1cb0509: cleanup in try/finally ignoring OSError (R3-001),
  empty parse recorded as "el parser no devolvió fragmentos" (R2-002/R3-002), prompt test scoped per axis (R3-003, in
  8502998). RED 2 failed / 15 passed, GREEN tests/scripts estabilidad + tests/extraccion_agente 965 passed. R2-001 and
  R2-003 left as follow-ups. Re-measure: estabilidad_ejes/t4-20261212.json.
- L9. Native review 2026-12-12 of d8b63ad..91349cd (lineage review-fa496f6cc10c8ff1): approved, authority burned.
  Advisories: R3-001 T4 effect on the reference set unproved in the candidate (answered by L10); R2-003 columna_propia
  vs celda_del_precio boundary (follow-up, the one adjustment is spent); R2-001/R3-002 silent leftover copy; R2-002
  hojas test slice ran to the end of the prompt; R3-003 cleanup test left an orphan folder and did not check the
  rmtree argument. Fixed R2-001/R3-002 (stderr warning naming the folder), R2-002 (bounded slice), R3-003 (tempdir in
  tmp_path, rmtree argument asserted): RED 1 failed / 16 passed, GREEN 93 passed.
- L10. T4 re-measure 2026-12-12 (10 min 36 s, 0 errors): 23 stable, 3 unstable, all on marca_en: ANAULA
  otro|columna_propia|columna_propia, PEDIDO 2099 otro|columna_propia|otro, medicamentos_nov_26 otro|columna_propia|otro.
  The 23 stable documents keep every value of T3; clase_documento 26/26 stable (PlanillaPreAdj fixed). Docs whose
  expected CSV is all "sin marca": 7 no_informada, 4 otro (CP 30-26, Comparativa (2), F-LPR-034, PlanillaPreAdj), 1
  columna_propia (Pliego 461, may carry an empty brand column), PEDIDO 2099 unstable. Per S7 the remaining marca_en
  instability is a follow-up (before marca_en is used to retrieve formats in 3.2 and in measurement 3.8).
- L11. T5 2026-12-12: openspec tasks.md 3.0 checked with the commits, both measurements and the marca_en follow-up.
- L12. User 2026-12-12: "resolvamos el pendiente y luego 3.1". Diagnosis (gentle-ai-explore, cache only): the prompt
  asks where a brand is written, the pipeline keeps a brand only under a MARCA/LABORATORIO/OBSERVACIONES header
  (calcular_senales analizador.py:693, postproceso.py:529, decision 1.16); brand inside the description (Comparativa
  (2), PlanillaPreAdj, F-LPR-034) gives otro but outputs "sin marca"; design.md:148 "Un eje en `otro` no recupera
  lecciones de tipo". User chose "Código decide si hay marca, modelo dónde (Rec.)".
- L13. T6: analizador.fijar_marca_en applied in analizar_estructura after completar_proveedores (before huella; the
  vision path goes through the same call). Tests: no header x4 model values -> no_informada; header keeps
  columna_propia/celda_del_precio/fila_aparte; header otro/no_informada -> columna_propia; the old values test now
  uses a page with a MARCA header. RED 6 failed / 79 passed, GREEN tests/extraccion_agente + estabilidad 974 passed.
- L14. Native review 2026-12-12 of 188e043..a30536b (lineage review-cf9d104e6cc51dd8, reliability): approved. R3-001
  (vision fragments may lack a brand header -> no_informada) is consistent: the vision path post-processes with the
  same senales.columna_de_marca (orquestador.py:192) and drops those brands; R3-002 answered by L15; R3-003 (profiles
  stored before T6 may hold otro) matters only once formats are stored (3.1/3.2); today only the trace keeps marca_en
  and older traces hold None.
- L15. T6 re-measure 2026-12-12 (estabilidad_ejes/t6-20261212.json, 10 min 16 s, 0 errors): 26/26 stable. layout,
  clase_documento and hojas identical to T4. marca_en: 15 columna_propia, 10 no_informada, 1 celda_del_precio, no otro.
  Changed vs T4: CP 30-26, Comparativa (2), F-LPR-034, PlanillaPreAdj, PEDIDO 2099, Pliego 461 -> no_informada (no
  brand header); ANAULA, medicamentos_nov_26 -> columna_propia; 34-26, PEDIDO 725, Comparativa (3) no_informada ->
  columna_propia (the parser sees a Marca/Observaciones header; their expected CSV is all "sin marca", so the column is
  present but empty: structurally a column, as postproceso treats it).
