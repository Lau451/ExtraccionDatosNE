# comparativas 3.8: format recognition and similarity threshold calibration

Task 3.8 of openspec/changes/comparativas-agente-formatos, redefined by the user: measure how the memory recognizes
formats (exact huella, then similarity) over two passes of the reference and control sets, and calibrate the 0.85
threshold of task 3.7. The full second extraction pass waits for stage 4 (no lessons exist yet).

## Specs

- S1. tasks.md 3.8: "Medición: procesar dos veces el set y comparar la segunda pasada."
- S2. User decision 2026-12-16: "Medir reconocimiento y calibrar el umbral (Rec.)" — option text: "Pasada 1: los
  documentos de referencia guardan su formato; pasada 2: referencia + control. Mido aciertos por huella, por
  similitud, falsos positivos y similitudes por familia (F1-F10) para fijar el umbral. Solo análisis (del caché) +
  embeddings: menos de US$0,10, o ~US$1 si el análisis va sin caché. La segunda pasada de extracción queda para
  después de la etapa 4."
- S3. Inputs left for 3.8 by earlier tasks: the similarity threshold (3.7, UMBRAL_SIMILITUD 0.85); whether skipping
  the analysis on a known format is safe (3.3); the huella follow-ups R3-001..R3-004 of 3.5b; a failed lookup is
  indistinguishable from an unknown format in the trace (3.3 R4-002).
- S4. Families F1-F10 and the document lists of odd/mediciones/huella-comparativas-3-6.md (sections 3 and
  "Families" of the re-measurement) are the ground truth: a judgment from the document text, quoted there.

## Tasks

- T1 [S2-S4] Script `scripts/reconocimiento_formatos_comparativas.py` + tests with fakes (no Gemini, no database).
  Route: worker, test-first. Risk: none expected (a measurement script; no product code).
- T2 [S2] Run pass 1 and pass 2 with Gemini (analysis + embeddings) in background; record cost and cache hits.
- T3 [S1-S4] Report `odd/mediciones/reconocimiento-comparativas-3-8.md`; threshold proposal to the user; tasks.md
  3.8 and design.md updated with the decision.

## Log

- L1. User 2026-12-16: "pushea y antes de hacer la 3.8 decime cuanto puede gastar". Estimate (explore): a full
  two-pass extraction ≈ US$9-12 before 2026-12-31 (US$18-24 from 2027-01-01). Found: no code creates lessons or
  examples yet (formato_lecciones / formato_ejemplos are only read), so memory today only recognizes the format
  and the prompt does not change; a second extraction pass would only measure run-to-run noise. User: "dale" to
  the plan, then S2.
- L2. T1 design (parent): no database: pass 1 keeps the reference formats in memory (only documents with a huella,
  as validation), pass 2 looks each reference and control document up by exact huella and, when none, by cosine
  similarity top-1 over the stored embeddings of the same doc_type (the same math as 0054, which is already
  integration-tested). The analysis of the current code misses the 2026-12-11 caches (the prompt and schema changed
  on 2026-12-12, measurement doc section 0), so pass 1 calls Gemini and fills the cache; pass 2 runs with
  `--sin-cache` to get an independent second analysis (the embedded text, describir_perfil, includes model free
  text). Estimated cost: ~78 analysis calls + ~78 embeddings ≈ US$1.5 before 2026-12-31.
- L3. T1 (worker, resumed after a quota stop of the first worker): scripts/reconocimiento_formatos_comparativas.py
  + 30 tests with fakes (no Gemini, no database). Pass 1 saves the reference formats in memory (one per huella,
  first saved wins, describir_perfil embedded); pass 2 analyzes reference and control again without the cache and
  looks each one up by exact huella, then cosine top-1 (ties by name, inclusive threshold); each lookup is
  repeated without the document's own entry, and the 0.50-0.99 sweep uses those. Labels:
  odd/mediciones/familias-comparativas.json, 39 documents (26 reference, 13 control), F1-F10 from the measurement
  doc lines 119-128 and 192-230, F5/F10 flagged equivalent, family null = its own template. Cost evidence per
  Gemini call (usage_metadata; embeddings report no tokens on the Gemini API, so `caracteres`). Deviations:
  `--control` / $COMPARATIVAS_CONTROL_DIR; pass 2 embeds every document. RED: ImportError at collection; GREEN:
  tests/scripts 191 passed.
- L4. T2: run of 2026-12-16 (15 min, exit 0), report Ejemplos-comparativas\reconocimiento\t2-20261216.json.
  Huella: 0 changes between passes, hits right (2 wrong are F5/F10). describir_perfil changed in 25/39.
  Similarity: same family 0.959-0.996, different family 0.886-0.990 (median 0.969); at 0.85, 27 of 29 lookups
  wrong; at 0.99, 1 correct, 0 wrong, 3 missed. Cost ≈ US$0.57 (565k in / 37k out tokens, embeddings 46k chars).
- L5. User 2026-12-16: "Apagar la similitud y rehacer el texto (Rec.)" — option text: "Ahora: la similitud queda
  desactivada (sin llamada de embedding ni búsqueda; el código y la 0054 quedan). Tarea nueva 3.7b: embeber texto
  del propio documento (apertura del primer fragmento + fila de encabezados, donde difieren emisor y sistema) y
  volver a medir con este script (~US$0,6)." Done inline, test-first: memoria.SIMILITUD_ACTIVA = False and the
  orchestrator passes no embedder while off (RED 4 failed; GREEN tests/extraccion_agente + extraccion_validacion +
  scripts 1343 passed). T3: report odd/mediciones/reconocimiento-comparativas-3-8.md, tasks.md 3.8 [x] + new 3.7b,
  design.md 3.3 item 4.
