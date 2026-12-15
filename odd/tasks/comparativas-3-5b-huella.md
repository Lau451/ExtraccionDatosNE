# comparativas 3.5b: a structural fingerprint (huella) that separates templates

New task before 3.6 of openspec/changes/comparativas-agente-formatos. The measurement in
odd/mediciones/huella-comparativas-3-6.md shows the current huella merges unrelated templates and splits same-template
documents, so exact-huella recognition (3.3) and the memory layers (3.4) would mix formats.

## Specs

- S1. User decision 2026-12-14: "Arreglar la huella primero (Rec.)" — option text: "Tarea nueva antes de la 3.6: (1)
  freno inmediato: una huella sin encabezados no reconoce ni guarda formato; (2) huella_estructural toma la fila de
  encabezados real y maneja los PDF de texto. Re-mido gratis desde el mismo caché y recién ahí decidimos pgvector."
- S2. Guard: a huella computed without any header (only the layout) is no huella. Such a document gets no memory
  lookup (no format recognized, no lessons or examples), its trace carries no huella, and validation saves no format
  for it. The extraction itself is unchanged.
- S3. huella_estructural uses the real header row of each table instead of the first row (a first row that is blank,
  column numbers or provider names is not the header), and gives PDFs read as plain text (no tables) a header
  signature from their text when one is recognizable. Provider names stay out of the huella. Deterministic: no
  model call is added.
- S4. Acceptance, by re-running the measurement of odd/mediciones/huella-comparativas-3-6.md from the same model cache
  (answers of the prompt at commit f78a2bf, no Gemini spending): no huella shared by documents of different
  templates (0 collisions), and fewer than the current 6 fragmented same-template families. The report states the
  new numbers next to the old ones, and which documents fall under the S2 guard.
- S5. No stored data depends on the old huellas: the test project has 0 rows in formatos_documento and 0 corrections
  with formato_id (checked 2026-12-14), so no data migration is needed.

- S6. User decision 2026-12-14: "Corregir todo" — option text: "Lo anterior más los casos que solo parten la misma
  plantilla (nombres parciales de proveedor, líneas extra en PDF de texto). Más trabajo y más riesgo de romper lo que
  hoy junta bien." where "lo anterior" is: "La lista de palabras solo sirve para encontrar la fila de encabezados; a la
  huella entran todas las palabras de esas celdas (menos proveedores y números). Un encabezado de dos niveles combina
  ambas filas. Unifico N°/Nº y sumo los tests de entradas degeneradas. Re-mido gratis."
- S7. User decision 2026-12-14: F5 and F10 "Misma plantilla (Rec.)" — option text: "Es lo que dice el diseño: \"lo
  aprendido con un cliente se usa con otros clientes que tengan la misma plantilla\". Dentro de la droguería
  comparten formato, lecciones y ejemplos." So the S4 collision count treats F5+F10 as one family.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 | S1-S5 | gentle-ai-worker (context backstop): guard + new huella_estructural, test-first, re-measure | 67e8e96 |
| T3 | S3, S4, S6 | gentle-ai-worker: fix the review/verify collision and fragmentation cases (L4), test-first, re-measure | 798f822 |
| T4 | S6 | native review of the T3 commit (Risk item 1) | review-bf6d11abbd256624 (approved) |
| T2 | S1-S7 | close: tasks.md (new 3.5b), this document, measurement report, mirror | this docs commit |

## Log

- L1. User 2026-12-14: "Medir primero la huella (Rec.)" before 3.6; measurement by gentle-ai-worker: all 39 documents
  miss the cache with the current analysis prompt (marca_en/hojas added 2026-12-12, dc2e88f/1cb0509), measured with
  the prompt of f78a2bf (39/39 hits; layout matches current code on the 26 reference docs). 25/39 huellas have no
  headers; buckets 2dc91780 (11 docs, 10 templates) and 642cd5d8 (12 docs, 9 templates); 6 of 10 same-template
  families split (F1 in 3, F2 F3 F4 F5 F10 in 2). Cause: huella_estructural takes the first row of each table
  (analizador.py:727): often blank or column numbers in spreadsheets; text PDFs have no tables; a first row of
  provider names becomes empty once names are removed. Similarity over the same headers would recover F3, F4 and part
  of F1, none of the merges. Family grouping is the worker's judgment (F4 debatable).
- L2. User decision 2026-12-14: S1. Test project read-only check: formatos_documento 0 rows, extraccion_correcciones
  with formato_id 0 (S5).

- L3. T1 2026-12-14 (worker): RED 14 failed / 5 passed, GREEN 219 focused; agente+extraccion+validacion 1563 passed;
  full suite 3135 passed. Re-measurement (39/39 cache hits, prompt f78a2bf, no Gemini): headerless 25 -> 3 (guarded:
  Muni Rivadavia c1449, Pliego 461, Pliego 1058), distinct huellas 17 -> 29, fragmented families 6 -> 4 (F1 Unidad
  column, F2 extra html header row, F8 different header rows, F9 extra sheet), F6 guarded, only shared huella across
  families bc037663 = F5+F10 (same header block and columns). Commit 67e8e96.
- L4. T1 review review-127f11153420a342 (risk, reliability; escalated item 1) approved with R3-001 (closed title-word
  list: out-of-vocabulary headers -> guarded; templates differing only in out-of-vocabulary columns collide), R3-002
  (provider header cells not exactly equal to the profile list leak "laboratorio"/"marca" -> fragmentation), R3-003
  (text-PDF fallback unions every qualifying line, no limit). Verify (gentle-ai-verify): S1 S2 S3 S5 met, S4 met if
  F5+F10 is one template; suite not runnable in its scratch (.env protected). Its cases: two-level header row
  (DATOS DEL RENGLON | OFERTA DEL PROVEEDOR) taken as the header -> collision ("break" on the first header row);
  lossy wording (c/IVA vs s/IVA, Producto Ofrecido vs Solicitado -> producto); generic headers inherent; partial
  provider names (DROGUERIA PRECIO vs DROGUERIA PRECIO S.A., LABORATORIO ELEA) -> fragmentation; N° -> n vs Nº -> no.
  Proposed tests: degenerate inputs (empty, "||", separator-only, whitespace, digit rows) give [] and None; provider
  cell with a title word in the list is excluded; a data row without digits before the header is skipped.
- L5. User decisions 2026-12-14: S6, S7.
- L6. T3 2026-12-14 (worker), commit 798f822: every header-cell word enters the huella (title list only finds the
  header row), two-level headers combined, partial provider names, N°/Nº/No/Nro forms, text-PDF header lines only
  (first + repeated on 2+ pages), majority vote across same-shape header blocks. Re-measurement (39/39 cache hits,
  prompt f78a2bf, no Gemini; report section "Re-measurement after 3.5b T3"): headerless 3/39 under S2 guard (Muni
  Rivadavia c1449, Pliego 461-2026, Pliego 1058-2026), 29 distinct huellas, collisions 0 (F5+F10 one family, S7),
  fragmented 4/10 (F1, F2, F8, F9, each with header rows that really differ), together 5/10. S4 met.
- L7. T4 2026-12-15: native review review-bf6d11abbd256624 (risk, reliability; escalated item 1) approved, receipt
  burned. Advisory, non-blocking, left as follow-ups for 3.8 measurement: R3-001 (the data-word filter drops a
  non-title header word that also appears in one document's data rows, so same-template files can fragment; no
  test); R3-002 (the same-shape majority vote also drops title cells when 3+ same-shape blocks have genuinely
  different headers, which can end in no huella; no test); R3-003 (text-PDF header lines keep up to 40% non-title
  words with no provider or data-word filter, so a glued provider or first item can fragment text PDFs; no test);
  R3-004 (no test that an `Insumos Salud | No cotiza` row is not merged as a second header level).
