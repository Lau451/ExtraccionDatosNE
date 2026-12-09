# Comparativas 2.2e: `desestimada` without a note in the document

Stage 2 follow-up of openspec `comparativas-agente-formatos`. The model marks offers `desestimada` (CO-4 then excludes
them) when their row holds no desestimación text. The agent removes the flag and leaves a warning, with no model call.

## Specs

- S1. tasks.md 2.2e (verbatim): "2.2e `desestimada` sin nota en el documento (de 1.30: FARMACIA renglones 18 y 133, 12
  ofertas, sin ninguna nota de desestimación en su fila). Validador de anclaje: una oferta `desestimada` necesita el
  texto de la desestimación en su fila o su renglon; sin él, advertencia y reproceso."
- S2. User 2026-12-08, action (verbatim, chosen option): "Corregir y advertir (sin llamadas)" — "Se le saca el flag
  desestimada, la oferta entra en la comparativa y queda una advertencia por renglón. Mismo criterio que 2.2d.
  Recomendada." This replaces "advertencia y reproceso" of S1: no reprocess, no model call.
- S3. Desestimación text (parent): the words of the prompt (`prompt_builder.py`: "desestimada, rechazada,
  descalificada"), matched as `desestim`, `rechaz`, `descalific` on the text with accents stripped and casefolded.
- S4. Anchoring (parent): a line of the block (`contexto` + `texto`) with desestimación text anchors the renglón of
  its pipe-table row (`analizador._renglon_de_fila`). A line with desestimación text that is not a row of a known
  renglón (free text, a PDF line, a header row, the page header, a row whose first cell is empty: a
  continuation or a merged renglón cell) anchors every renglón of the block. A `desestimada`
  offer is anchored when its renglón is. A block with no source text is left unchanged.
- S5. Correction (parent, from S2): every unanchored `desestimada` offer gets `desestimada = False`; every other field
  stays as read. One `desestimada_sin_nota` problem per corrected renglón, severity `advertencia`, naming the
  renglón, the block and the providers. A block without corrected offers is returned unchanged (same object).
- S6. Wiring (parent): it runs in the agent's final correction step, next to the shifted-column correction (task
  2.2d), on the kept readings once the rounds are decided; union, post-process and validators are rebuilt on the
  corrected readings. Never a reprocess round, never in `Traza.reprocesos`; the warnings join the block's problems
  (`Traza.problemas`). An exception in one block's check keeps its reading with a `desestimada_sin_nota` warning
  naming the error class; if the re-evaluation raises, the document keeps its uncorrected result and each corrected
  block gets that warning instead; a correction of that block that raised keeps its own failure warning, and one that did not
  change it keeps its warnings.
- S7. Screen (parent): the validar-extraccion screen labels the new type "Desestimada sin nota".
- S8. Measurement (parent): replay FARMACIA and the reference set from the model cache only (no Gemini), and count
  included offers that match the expected CSV, with and without the correction.

## Tasks

- [x] T1 (S3-S5) Test-first: `correccion_desestimadas.py` + `tests/extraccion_agente/test_correccion_desestimadas.py`;
  new `TipoProblema`. Route: inline. Commit: c476d53.
- [x] T2 (S6-S7) Test-first: orchestrator wiring + `test_orquestador.py`; screen label + its test. Route: inline.
  Commit: c476d53.
- [x] T3 (S8) Cache-only replay with and without the correction; record in tasks.md 2.2e. Route: inline. Commit: docs(comparativas) after c476d53.
- [x] T4 (S4, S6) Verifier findings 1-2: keep a failed check's warning when the re-evaluation fails; a row
  with an empty first cell anchors the whole block. Route: inline. Commit: acbb52d.
- [x] T5 (S6) Review R3-001: a failed re-evaluation keeps the warnings of a correction that did not change the
  block. Route: inline. Commit: fix(comparativas-agente).

## Log

- L1. User 2026-12-08 (verbatim): "vamos con la 2.2e"
- L2. User 2026-12-08: action "Corregir y advertir (sin llamadas)" (S2).
- L3. Evidence 2026-12-08 (cache-only replay of FARMACIA, current code): renglones 18 and 133 are no longer read
  `desestimada`. The source rows of 18 and 133 do hold a note, "PRIMERAS OFERTAS NO CUMPLEN CON LAS ESPECIFICACIONES",
  and the expected CSV includes every offer of both. Today's reading marks RIGONI (LABELEC) `desestimada` in 159, 163,
  169 and 170, whose rows say "1° OFERTA NO CUMPLE CON LAS ESPECIFICACIONES" / "PRIMERAS OFERTAS NO CUMPLEN ...";
  the expected CSV includes RIGONI in all four. "No cumple" is therefore not desestimación text (S3). The rows with
  "SE DESESTIMA ..." (5, 6, 34, 88, 91, 144, 148) carry the note in their own row and stay anchored.
- L4. T3 2026-12-08, cache-only replay of the 26 reference documents with an expected CSV (no cache miss, no
  Gemini call), included offers matching the expected (renglon, provider, price), without -> with the correction:
  FARMACIA 1031 -> 1035 of 1037 (the 4 RIGONI offers of 159, 163, 169, 170; `desestimada` exclusions 4 -> 0).
  PlanillaPreAdj keeps its 14 `desestimada` exclusions (anchored) and 660/660. The other 24 documents are
  unchanged. Unit + orchestrator tests: 15 + 3 new; `test_no_included_offer_fails_as_before` now gives its
  `desestimada` offer a note in its row (with no note the offer is included, which is this task's change).
- L5. 2026-12-08: full suite 3391 passed, 4 skipped. Slice boundary: c476d53 (404 lines, code + tests + label) is one work unit; the docs commit follows.
- L6. Independent verify 2026-12-08: S1-S7 met, risk item 3 (shared final-correction step) no regression
  (shifted-column output byte-identical to ed84a7c on 6 probes); S8 not rerun by the verifier. Findings, all
  advisory: (1) with a correction that raised, another that changed the block and a failed re-evaluation, the
  "No se pudo revisar" warning was lost; (2) a continuation row (`| | 500 mg | | SE DESESTIMA |`) or a merged
  renglón cell anchored a wrong renglón ("500 mg", "100"); (3) a renglón written "R-07" in the cell and "7"
  by the model counts as no note (not seen in the 26 documents; left as is). 1 and 2 fixed in T4 with RED
  tests; tests/extraccion_agente + tests/scripts 1006 passed, agent facade/config 42 passed.
- L7. Native review 2026-12-08 (lineage review-49c401978bb6a0b4, range ed84a7c..1b1e277, lenses reliability +
  resilience): approved, acknowledged. Advisory R3-001: a block changed only by the desestimada correction lost
  its columna_corrida no-destination warnings when the re-evaluation failed. Fixed in T5 with a RED test;
  tests/extraccion_agente + tests/scripts + agent facade/config 1049 passed.
