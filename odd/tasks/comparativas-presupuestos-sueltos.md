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
  "NO COTIZA"/zero price excluded, expiry rules CO-5/CO-7 as today ("VTO 06/27" excluded). An average shelf
  life ("VTO.PROMEDIO:13 MESES") is not an expiry, only on this path (user: "No, pero solo en presupuestos
  sueltos"): the offer is kept; CO-5 is unchanged for every other document. Renglón has no section prefix
  ("1-1", "3-7" today).
- S5. Measurement: LA 48 reaches 35/37 (Litoral renglones 1 and 2 stay excluded by CO-9, user L12: "Dejar CO-9
  como está") against `nuevas compas/esperado/Ofertas de LA 48.csv` (expected
  unchanged, Litoral renglón 3 stays out). The other documents of the reference (26) and control sets keep
  their results.
- S6. The vision call goes through the measurement model cache (`scripts/linea_base_comparativas.py`
  `CacheModelo`/`ClienteConCache`), so a cache-only replay of LA 48 makes no Gemini call.
- S7. `clase_documento` is recorded in the session trace (task 2.5) with the other profile data.
- S8. Hardening before the measurement (user: "Endurecer el lector primero y después medir (Rec.)"): (a) the
  render zoom of a PDF page comes from the widest image of the page, never below the no-image default 2.0 (an
  image file keeps its native width; a small letterhead logo no longer makes the page illegible; R3-001, R4-002); (b) a page that cannot be rendered is a
  `bloque_sin_extraer` problem, never an exception (R3-005, R4-003); (c) a chunk holds at most
  MAX_PAGINAS_POR_LLAMADA pages and at most MAX_BYTES_POR_LLAMADA image bytes, a single page over the budget
  going alone (R1-001, R4-001). LA 48 renders unchanged (8 pages, 1240 px scans, 751 KB, one chunk).
- S9. Vision provider name (user L12: "Pedir la razón social en el prompt de visión (Rec.)"): the provider is the
  full company name written in the quotation (razón social, e.g. "DROGUERIA PHARMA CENTER SRL"); the logo name
  only when the quotation writes no other name.
- S10. Brand location of the analysis (user L12: "Arreglarlo y volver a medir todo (Rec.)"; user L14: "Volver al
  prompt de T1 y quedarse con la guarda (Rec.)"): the analysis prompt and schema stay as in T1 (5a3090c); a bare
  token such as
  "en_descripcion" never makes the block extractor copy the product description as the brand (PEDIDO Nº 725:
  baseline "sin marca" on 160/160 rows, live run 0/160 with the description as brand).
- S12. Measurement provider aliases (user L14: "Aceptar ambos nombres al medir"): the measurement accepts, per
  document, an alias of a provider name: in LA 48 "Compañía Farmacéutica SRL" (the razón social the vision
  path reads, S9) equals the expected "Droguería Ciafarma". Only the named document is affected.
- S13. A failed vision reading says why (user 2026-12-11, "si encaralo" on the review advisory R4-004): when a
  `presupuestos_sueltos` document ends with no included offer, the error keeps the message "No offer with a valid
  price in the document" and adds the reader problems (". Vision reading problems: <detalle> | <detalle>"); with
  no reader problem the message is unchanged. No fallback to the block path (LA 48 read 0/37 there).
- S11. Expected of LA 48 (user L12: "El fabricante vale: corregir el esperado (Rec.)"): the Fresenius rows that
  say "sin marca" take FRESENIUS KABI and the Nueva Era rows NESTLE (11 rows), in
  `nuevas compas/esperado/Ofertas de LA 48.csv`.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 | S2, S7 | worker | 5a3090c |
| T2 | S3, S4, S6 | worker | 020d83b |
| T2b | S8 | parent inline | af44c4b |
| T4 | S9, S10 | worker | 51f3b78 |
| T5 | S11 | parent (expected file outside the repo) | done 2026-12-11 (data file, no commit) |
| T6 | S10 (revert of the T4 analysis prompt) | parent inline | f78a2bf |
| T7 | S12 | worker | c2715b7 |
| T3 | S5 | parent (Gemini run needs user go-ahead) | 15be8a9 |
| T8 | S13 | parent inline | this commit (fix T8) |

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
- L7. T2 2026-12-10: new `lector_vision.py` (`leer_presupuestos`): PyMuPDF render to PNG (native width, max 3000 px
  per side; PDF, png/jpg/jpeg/tif/tiff), one model call (English prompt with the S3 rules + client instructions,
  spike schema, `config_json` 65,536, `generate_with_fallback` principal/fallback, `handle_gemini_errors`) per
  chunk of `MAX_PAGINAS_POR_LLAMADA = 12` consecutive pages (more than one chunk is logged and visible in
  the trace). Mapping: proveedor as `_nombre_de_proveedor`, renglón `_numero_de_renglon` ("Item 3" -> "3"),
  price as a decimal string, `alternativa` -> `alt`, row `texto` -> `nota` (the offer's own text, read by
  CO-5/CO-6), `marca`; a no_cotiza / zero row or one without renglón is dropped (CO-1, as the extractor);
  `unir_resultados` with section numbering off (no "1-1" prefix). A failed, truncated, invalid-JSON or
  bad-shape answer is a `bloque_sin_extraer` error of its chunk ("No se pudo extraer (páginas a a b): ..."),
  never an exception. Routing in `orquestador.ejecutar`: `presupuestos_sueltos` + PDF/image -> vision, then
  the same `aplicar_postproceso` (brand signal, adjudications, 5% from the parser signals); no validators nor
  reprocess (they read block text); reader problems are advertencias; providers = those read, in order.
  Trace: `prompt_base = PROMPT_VISION_V1`, `capas = []`, new `Traza.vision: LecturaVision {paginas, tramos:
  [(first, last)]}` (None for the block path and in older traces). S6: `CacheModelo.clave` keys an inline
  image Part as `{mime_type, sha256}` (text-only keys unchanged), `instalar_cache` also patches
  `lector_vision.get_next_client`; solo_cache raises SinCacheError on a miss. FINDING (S4/S5): with the row
  text as the offer's own text, real CO-5 excludes "VTO. PROMEDIO: 13 MESES" (vencimiento) as it excludes
  "VTO 06/27": the 6 Fresenius offers of LA 48 would be lost in T3 unless CO-5/CO-7 or the mapping changes
  (parent decision). The spike also read Litoral renglón 3 ENBRACE as not alternative (the PREFIBRA row is
  the flagged one), so it would stay included. Tests: tests/extraccion_agente + tests/scripts + facade: 1067
  passed. Diff: 6 tracked files 192+/20-, plus lector_vision.py (205) and test_lector_vision.py (183).
- L8. User 2026-12-10, on T2's finding that CO-5 excludes "VTO. PROMEDIO: 13 MESES" (the 6 Fresenius offers
  of LA 48): question "VTO. PROMEDIO: 13 MESES (vida útil promedio, sin fecha) ¿cuenta como vencimiento a
  excluir?", answer "No, pero solo en presupuestos sueltos". S4 rewritten. Parent: `lector_vision._nota` drops
  the expiry word right before PROMEDIO (VTO/VCTO/VENC*) from the note; "VTO 06/27" and "VTO: 03/27 PROMEDIO DE
  LOTES" keep it. RED 3 failed (2 parametrized + the LA 48 post-process test), GREEN: test_lector_vision 14
  passed; tests/extraccion_agente + tests/scripts + facade 1071 passed. Open for T3: the spike did not flag
  Litoral renglón 3 ENBRACE as alternativa (S4 says it is one).
- L9. Verify 2026-12-11 (gentle-ai-verify, Risk item 3, scratch baseline 5a3090c vs working tree, no Gemini/network):
  PASS S2, S3, S4, S6, S7; S1/S5 left to T3. Text-only cache keys byte-identical to baseline; block path only
  moves the lost-prices dict into `_precios_perdidos`; `postproceso.py` untouched. Advisories, no fix: A1 "CORTO
  VENC PROMEDIO" keeps the offer; A2 one non-object presupuesto makes its whole chunk unreadable; A3 a
  cache-only miss retries 4 times across both models before the problem; A4 a vision provider takes the analysis
  profile's spelling when normalized names match; A5 a page-render error raises (outside the per-chunk try).
  Parent added its proposed pins to test_lector_vision (narrow average-shelf-life rule, CO-5 unchanged outside
  the vision path, empty/non-object answer is a problem): 25 passed. Full suite before the pins: 3433 passed,
  4 skipped.
- L10. Native review 2026-12-11 of 020d83b (base 5a3090c, lenses risk/reliability/resilience, lineage
  review-f1bba5ef3e50410e): approved, authority burned. 11 non-blocking advisories, follow-up work: render zoom
  taken from the first page image (a small letterhead logo makes the page illegible; R3-001, R4-002); every page
  rendered to PNG in memory with no size budget per chunk (R1-001, R4-001); per-chunk `except Exception` swallows
  SinCacheError in a cache-only replay (silent partial result; R3-002, R4-005, verify A3); page render outside the
  per-chunk try (R3-005, R4-003, verify A5); no block-path fallback when every chunk fails, real cause lost
  (R4-004); "CORTO VENC PROMEDIO" keeps the offer (R3-003, verify A1); one malformed quotation drops its chunk
  (R3-004, verify A2).
- L11. User 2026-12-11, asked whether to measure now or harden first (a render change after T3 changes the image
  bytes and misses the cache): "Endurecer el lector primero y después medir (Rec.)". S8 added, T2b inline.
  SinCacheError (R3-002, R4-005, A3) left as is: the block extractor swallows it the same way and the cache-only
  replay detects misses through the cache counters (`cache.contadores()`), so no partial result goes unseen.
- L12. T3 first live run 2026-12-11 (af44c4b; live `Ejemplos-comparativas/linea_base/20261211-103849`, `nuevas
  compas/linea_base/20261211-114644`; baseline = cache-only replay of 350aacc, `20261211-103919`, `20261211-104305`):
  LA 48 0/37 -> 31/37 (classified presupuestos_sueltos). Missing: Litoral r1/r2 12402.62 excluded "duplicada" by
  CO-9 (postproceso.py:531-542; same product and price in two renglones); Pharma Center r7/r9/r10/r12 read as
  "PHARMA CENTER" vs expected "DROGUERIA PHARMA CENTER SRL". Invented: those 4 plus Litoral r3 ENBRACE 11750.75
  (model flagged r5 alternative, not r3). Brands 20/31: expected "sin marca" vs FRESENIUS KABI / NESTLE.
  Regression: PEDIDO Nº 725 brands 160 -> 0 (re-asked analysis returned ubicacion_marca "en_descripcion",
  prompt_builder.py:261 passes it to the block prompt). COTI 2204 13 critic: one block's provider "STARICCO MULLER C.
  LEONARDO" (block-path model variation). Others within variation. User answers: Litoral "Dejar CO-9 como está";
  Pharma Center "Pedir la razón social en el prompt de visión (Rec.)"; brands "El fabricante vale: corregir el
  esperado (Rec.)"; PEDIDO 725 "Arreglarlo y volver a medir todo (Rec.)". S5 rewritten, S9-S11 added, T4/T5.
- L13. T4 2026-12-11 (51f3b78): S9 the vision prompt's proveedor rule asks for the full company name written in the
  quotation (razón social, "DROGUERIA PHARMA CENTER SRL", letterhead, header or footer), the logo name only when
  the quotation writes no other name; hospital/buyer and slogan rules kept; `PROMPT_VISION_VERSION` V1 -> V2 (the
  vision cache entry of LA 48 misses). S10 (a) the analysis prompt splits the line: `ubicacion_marca` is a short
  description of where the brand is written ("in the description cell, after 'Marca'") or "" with no brand, never
  a bare code or token; the schema field carries the same description. The analysis prompt and schema changed:
  every analysis cache entry misses. (b) `prompt_builder._ubicacion_marca`: a bare identifier (regex
  `[^\W\d][\w-]*`, no spaces, e.g. "en_descripcion") renders "Brand location: <token> (a code, not a
  description). Write in marca only the brand name ... ("Marca DR GRAY" -> "DR GRAY"); write "" when no brand
  is written."; a descriptive or empty value renders byte-identical. Risk: a single-word value ("MARCA") is also
  treated as a token, so its block prompt changes. RED 5 failed (vision prompt, analysis prompt/schema, 3 token
  cases); GREEN tests/extraccion_agente + tests/scripts + facade 1094 passed. `postproceso.py` untouched.
- L14. T3 second live run 2026-12-11 (a68cda1; `Ejemplos-comparativas/linea_base/20261211-130937`, `nuevas
  compas/linea_base/20261211-141735`): PEDIDO Nº 725 brands back to 160/160; Pharma Center now "DROGUERIA PHARMA
  CENTER SRL" (matches). New: LA 48 22/37, Ciafarma read as its razón social "Compañía Farmacéutica SRL" (13
  critic, prices equal); the re-asked analysis (S10a prompt text) brought regressions absent in the first run:
  COMPARA CP 30-26 1066 -> 0 (provider "4853 - SEISEME SA"), 624.26 10 prices under the wrong provider, COTI 2204
  109 critic (" C." appended to every provider of renglones 184-197). User answers: analysis "Volver al prompt de
  T1 y quedarse con la guarda (Rec.)"; Ciafarma "Aceptar ambos nombres al medir". S10 rewritten, S12 added; T6
  reverts analizador.py and its test to af44c4b (= T1, unchanged since 5a3090c), so the analysis answers of the
  first live run come back from the cache; T7 adds the measurement alias.
- L15. T7 2026-12-11 (c2715b7): S12 optional `<ref>/alias_proveedores.json`, `{"<stem in esperado/>":
  {"<output provider>": "<expected provider>"}}` (`ALIAS_PROVEEDORES`, `cargar_alias_proveedores`,
  `AliasProveedoresError`); an output offer whose normalized provider equals a normalized alias name is keyed as
  the expected provider, only in that document; the offer keeps its output spelling and the document gets
  `alias_proveedores` in medicion.json. Malformed file: exit 2 before measuring. VERSION_MEDICION stays 3 (reference
  data like esperado/, results without the file byte-identical, pinned by a test). Documented in the module
  docstring and docs/modulos/extraccion_ia/api.md. Control set file `nuevas compas/alias_proveedores.json` =
  {"Ofertas de LA 48": {"Compañía Farmacéutica SRL": "Droguería Ciafarma"}}. Re-measure of
  `nuevas compas/linea_base/20261211-141735` (report in %TEMP%): LA 48 22/37 -> 35/37 (missing Litoral r1/r2,
  CO-9; invented Litoral r3 ENBRACE), brands 34/35; the other 12 documents identical to that folder's
  medicion.json; TOTAL 4966 -> 4979/5120. RED 5 failed; GREEN tests/scripts + tests/extraccion_agente 1067 passed.
- L16. T3 third run 2026-12-11 (8d170de, analysis answers of the first live run from the cache, LA 48 vision V2 from
  the second; `Ejemplos-comparativas/linea_base/20261211-145628`, `nuevas compas/linea_base/20261211-150320`,
  13 min): LA 48 35/37 (S5 target), brands 34/35, critic 0; missing Litoral r1/r2 (CO-9, user L12), invented
  Litoral r3 ENBRACE 11750.75 (model flags r5 as the alternative). PEDIDO Nº 725 offers 160/160, brands 158/160
  (first live run 0). Against the cache-only baseline of 350aacc: reference set offers 16173/16210 equal, brands
  15807 -> 15791 (ANAULA -15, 725 -2), critic 5 -> 7 (624.26 +1, PEDIDO 2099 +1); control set PEDIDO 1924
  237 -> 241/241, COTI 2204 2576 -> 2563 (13 critic, one block's provider "STARICCO MULLER C. LEONARDO").
  These deltas are the same as the first live run's re-asked analysis (L12), i.e. model run-to-run variation
  of the re-asked analysis and block calls, not the vision path. C1644 and Precios_minimos (no baseline cache)
  100%. T3 closed.
- L17. T8 2026-12-11 (parent inline, after the push of a94f73f): user "si encaralo" on fixing review advisory R4-004
  before enabling the agent in production. `orquestador._ejecutar_vision` appends the reader problems to the "No
  offer with a valid price in the document" error. RED: the new test got the plain message; GREEN:
  tests/extraccion_agente + tests/scripts + facade + csv_completo 1108 passed. The block path is unchanged.
