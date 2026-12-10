# Comparativas: loose scanned quotations (presupuestos sueltos) through a vision path

A document that is a set of loose supplier quotations (one per provider, often scanned) instead of a
comparative table is classified by the analysis and read from the page images. Reference document:
`nuevas compas/Ofertas de LA 48.pdf` (8 pages, 6 quotations, 37 expected offers; today 0/37).

## Specs

- S1. Loose quotation documents are supported. User: "Frecuente: soportarlo bien".
- S2. Routing. User: "Cuando el análisis lo clasifica (Rec.)". The analysis gains a closed axis
  `clase_documento` with the design 3.2 values (`comparativa`, `acta_adjudicacion`, `listado_pedido`, `otro`)
  plus `presupuestos_sueltos`. Only a document classified `presupuestos_sueltos` takes the vision path; every
  other document (scanned comparative tables included) keeps its current path.
- S3. Vision reading of a `presupuestos_sueltos` document: the page images go to the model, which returns per
  quotation: provider = the company issuing the quotation (logo, letterhead or company name of the issuer;
  never the hospital/buyer, never a slogan such as "Lider regional en tecnologia medica"); renglón as the
  quotation numbers it ("Item 3" -> "3"), and for a quotation that does not number its rows (transposed table)
  deduced from description and quantity against the numbered rows of the other quotations of the same
  document; unit price (not subtotal/total), separators interpreted by context ("$ 8.189.00" is 8189.00);
  alternatives and "NO COTIZA" rows flagged.
- S4. Offers of the vision path go through the same post-process as the other offers: alternatives excluded
  (user, Litoral renglón 3 ENBRACE ENERGY HP X 500 ML, $ 11.750,7456: "Es alternativa: queda fuera"),
  "NO COTIZA"/zero price excluded, expiry rules CO-5/CO-7 as today ("VTO 06/27" excluded, "VTO.PROMEDIO:13
  MESES" kept). Renglón has no section prefix ("1-1", "3-7" today).
- S5. Measurement: LA 48 reaches 37/37 against `nuevas compas/esperado/Ofertas de LA 48.csv` (expected
  unchanged, Litoral renglón 3 stays out). The other documents of the reference (26) and control sets keep
  their results.
- S6. The vision call goes through the measurement model cache (`scripts/linea_base_comparativas.py`
  `CacheModelo`/`ClienteConCache`), so a cache-only replay of LA 48 makes no Gemini call.
- S7. `clase_documento` is recorded in the session trace (task 2.5) with the other profile data.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 | S2, S7 | worker | this commit (feat T1) |
| T2 | S3, S4, S6 | worker | |
| T3 | S5 | parent (Gemini run needs user go-ahead) | |

## Log

- L1. User 2026-12-10, after the diagnosis of LA 48 (0/37, Docling OCR loses the Labelec name in the logo,
  transposed tables of Ciafarma and Pharma Center, "$ 8.189.00" read ×100): "Frecuente: soportarlo bien";
  approach: "Prueba de visión primero (Rec.)".
- L2. Vision spike 2026-12-10 (throwaway, `%TEMP%/gpHBepMw/la48/spike_vision.py`): one gemini-3.8-flash call
  (LOW thinking, JSON schema, 32000 max output) with the 8 pages as PNG (PyMuPDF at the scan's native width,
  max 3000 px per side) and the S3 rules as prompt; 39 s, 9,076 input / 6,006 output tokens, STOP. All 6
  providers (Labelec from the logo), Pharma Center renglones 7/9/10/12 deduced, 37/37 expected offers read
  (6 Fresenius only dropped by the spike's crude VTO rule); 1 extra: Litoral renglón 3 11750.7456.
- L3. User 2026-12-10: routing "Cuando el análisis lo clasifica (Rec.)"; Litoral renglón 3 "Es alternativa:
  queda fuera".
- L4. Cost note: adding `clase_documento` to the analysis changes its prompt and schema, so the analysis
  answers of every document miss the measurement cache; S5 needs one live Gemini run over both sets. Ask the
  user before that run (T3).
- L5. T1 2026-12-10: closed axis `clase_documento` (`ClaseDocumento` in `modelos.py`: comparativa,
  acta_adjudicacion, listado_pedido, presupuestos_sueltos, otro) in `PerfilEstructura`, the analysis schema
  (enum, required) and prompt (presupuestos_sueltos described as loose quotations, one per provider, each with
  its own letterhead/header and item table); an unknown value fails like an unknown `layout`
  (AnalisisEstructuraError, no retry). Old profiles load as `comparativa`: every document analyzed before the
  axis went through the comparativa path (`otro` would mark them as outside the catalogue, design 3.9). Huella
  unchanged (headers + layout). `Traza.clase_documento` (None in results stored before) set from the profile in
  `orquestador.ejecutar`; no routing change. tests/extraccion_agente + tests/scripts: 1016 passed.
  Pending: `tests/extraccion/test_comparativas_agente_fachada.py` pins the stored trace JSON (4 failures, missing
  `"clase_documento": None`), outside T1's edit surface.
- L6. Parent 2026-12-10: facade test expected trace gets `"clase_documento": None` (32 passed). Full suite:
  3410 passed, 4 skipped. Risk: item 3 (the analysis prompt and schema are shared by every document); covered by
  the independent verify after T2 and the live measurement of T3.
