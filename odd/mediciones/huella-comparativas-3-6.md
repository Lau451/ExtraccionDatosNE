# Huella measurement before tasks 3.6/3.7 (comparativas-agente-formatos)

Date: 2026-12-14. Question: does the structural fingerprint (`huella`, design 3.3; `analizador.huella_estructural`) split documents that share a template (fragmentation), or put documents from different templates under one huella (collision)?

No Gemini calls were made. The documents were read from temporary copies (`linea_base_comparativas.copia_de_trabajo`) and were not moved or changed. No files under `services/`, `scripts/` or `tests/` were changed.

## 0. Method and cache status (read first)

**With the current code, the analysis call misses the cache for all 39 documents.** Each document was parsed with `parse_document_fragmentos`, which is the same input `orquestador.ejecutar` gets. Its analysis request was then rebuilt with the current `seleccionar_muestra` + `calcular_senales` + `_armar_contenido` and looked up with `CacheModelo.clave` (for the principal and the fallback model) in each set's `cache_modelo/`. That gave 0 hits out of 39.

- **Reason:** the newest analysis answers in the caches are from 2026-12-11. The reference cache has 78 analysis answers and the control cache has 38. **None of them has a `marca_en` field.** Commits `dc2e88f` and `1cb0509` (2026-12-12) added `marca_en`/`hojas` to `_RESPONSE_SCHEMA`, which is part of the key through the config. They also rewrote the `clase_documento` wording of `_PROMPT_ANALISIS`. As a result, every analysis key changed.
- **Proxy used, with no Gemini spending.** The huella takes only two inputs from the model: `perfil.layout`, and `perfil.proveedores`, whose names are removed from the headers. Everything else comes from the parsed document. So I rebuilt the request with the prompt, schema and config of commit `f78a2bf` (2026-12-11), the last version before the axes were added, over the same current-parser fragments. That gave **39/39 cache hits**, all from `gemini-3.8-flash` (principal). Each cached answer then went through the current `completar_proveedores` → `fijar_marca_en` → `huella_estructural`.
  - Since `f78a2bf` there have been no changes to the parsers (last change `e4e613a`, 2026-12-08), to `huella_estructural` or to `completar_proveedores`.
  - Check: the proxy `layout` matches the current-code `layout` from `estabilidad_ejes/t6-20261212.json` (3 runs of the current code, all stable) for **26/26** reference documents. `proveedores` under the current prompt could not be checked. A different provider list can only change the huella by leaving in a header cell that names a provider.
- **Axes (`tipo_ejes`):** the reference rows use the current-code axes from the t6 stability run, which was 3/3 stable for every document. The control rows have no current-code run:
  - `clase_documento` and `layout` come from the proxy answer.
  - `marca_en` is exact only when it is `no_informada`, because the code decides it (no brand-column header). Otherwise the model chooses where the brand is, and that is unknown.
  - `hojas` is unknown (`?`).

## 1. Table

Huella = first 8 hex chars. "Cache (current)" is the current-code analysis key; "Cache (proxy)" is the `f78a2bf` key. The provider count is from the proxy profile after `completar_proveedores`.

| Document | Set | Cache (current) | Cache (proxy) | Huella | clase_documento | layout | marca_en | hojas | Providers |
|---|---|---|---|---|---|---|---|---|---|
| 624.26.html | reference | miss | hit | `2dc91780` | comparativa | proveedores_en_columnas | celda_del_precio | una | 16 |
| c10150_sept.xlsx | reference | miss | hit | `2dc91780` | comparativa | proveedores_en_columnas | columna_propia | varias_una_valida | 10 |
| COMP 93-458-011 JUNIO 2 Y N.D. URG.pdf | reference | miss | hit | `b4d617f4` | comparativa | proveedores_en_columnas | columna_propia | una | 4 |
| compa Muni Rivadavia c1449.xlsx | reference | miss | hit | `2dc91780` | comparativa | proveedores_en_columnas | no_informada | una | 14 |
| COMPARA CP 30-26.pdf | reference | miss | hit | `2d4a3bde` | comparativa | proveedores_en_filas | no_informada | una | 0 |
| Comparativa (2).html | reference | miss | hit | `1a01ca1f` | comparativa | proveedores_en_filas | no_informada | una | 4 |
| Comparativa (3).pdf | reference | miss | hit | `92f6f7b1` | comparativa | proveedores_en_filas | columna_propia | una | 0 |
| COMPARATIVA 066-2026 MED.xlsx | reference | miss | hit | `2dc91780` | comparativa | proveedores_en_columnas | columna_propia | varias_una_valida | 15 |
| COMPARATIVA ANAULA Y REEMPLAZA.pdf | reference | miss | hit | `764d4642` | comparativa | proveedores_en_filas | columna_propia | una | 0 |
| Comparativa Descartables Junio 2026.pdf | reference | miss | hit | `40650444` | comparativa | proveedores_en_filas | columna_propia | una | 38 |
| Comparativa Licitacion Acelerada  Nº 11-26 Medicamentos.xlsx | reference | miss | hit | `642cd5d8` | comparativa | proveedores_en_filas | no_informada | una | 0 |
| Comparativa Licitacion Acelerada 06-26 FARMACIA.xlsx | reference | miss | hit | `2dc91780` | comparativa | proveedores_en_columnas | columna_propia | una | 22 |
| COMPARATIVA LICITACION ACELERADA Nº 34-26 (INCLUYE COMPRE SANTAFESINO).xlsx | reference | miss | hit | `2dc91780` | comparativa | proveedores_en_columnas | columna_propia | una | 24 |
| Comparativa Medicamentos JUNIO 2026.pdf | reference | miss | hit | `26ce0203` | comparativa | proveedores_en_filas | columna_propia | una | 0 |
| Comparativa medicamentos OCTUBRE.pdf | reference | miss | hit | `2dc91780` | comparativa | proveedores_en_columnas | no_informada | una | 8 |
| Comparativa N° 168-458-17 Faltas Ocasa 1er Carga MEDICAMENTOS y NUTROTERAPICOS Septiembre 2026 Bell Ville.- (1).pdf | reference | miss | hit | `2dc91780` | comparativa | proveedores_en_columnas | columna_propia | una | 18 |
| COMPARATIVA PEDIDO Nº 2099 (N).xlsx | reference | miss | hit | `2dc91780` | comparativa | proveedores_en_columnas | no_informada | varias_validas | 12 |
| COMPARATIVA PEDIDO Nº 725 (P).pdf | reference | miss | hit | `634c54b7` | comparativa | proveedores_en_columnas | columna_propia | una | 5 |
| Comparativa Pliego - LICITACION PRIVADA 461-2026.PDF | reference | miss | hit | `642cd5d8` | comparativa | proveedores_en_filas | no_informada | una | 11 |
| COMPARATIVA PRECIOS LICITACION 05 2026.xlsx | reference | miss | hit | `2dc91780` | comparativa | proveedores_en_columnas | columna_propia | una | 8 |
| Comparativa_medicamentos_nov_26.xls | reference | miss | hit | `642cd5d8` | comparativa | proveedores_en_filas | columna_propia | una | 25 |
| F-LPR-034-26 Adjudicacion.pdf | reference | miss | hit | `81f6e0c8` | acta_adjudicacion | bloque_por_proveedor | no_informada | una | 12 |
| IPre-2026-00135782-APPSF-PE#MS.pdf | reference | miss | hit | `642cd5d8` | acta_adjudicacion | proveedores_en_filas | no_informada | una | 0 |
| LIC PRIV 12-26 COMP.pdf | reference | miss | hit | `542f2f54` | comparativa | proveedores_en_columnas | columna_propia | una | 9 |
| LICITACION ACELERADA Nº 05-26 - COMPARATIVA GENERAL (CON COMPRE SANTAFESINO) - PRE ADJUDICACIÓN.xlsx | reference | miss | hit | `642cd5d8` | acta_adjudicacion | proveedores_en_filas | columna_propia | una | 19 |
| PlanillaPreAdj.pdf | reference | miss | hit | `642cd5d8` | comparativa | proveedores_en_filas | no_informada | una | 0 |
| 5.1 - Comparativa 2026-217.pdf | control | miss | hit | `29e113f7` | comparativa | proveedores_en_columnas | brand column (location ?) | ? | 14 |
| 5.1 - Comparativa 2026-222.pdf | control | miss | hit | `2dc91780` | comparativa | proveedores_en_columnas | brand column (location ?) | ? | 4 |
| C1163_presupuesto_2_menores_precios.xlsx | control | miss | hit | `642cd5d8` | comparativa | proveedores_en_filas | brand column (location ?) | ? | 13 |
| C1644_medicamentos_menores_precios.xlsx | control | miss | hit | `642cd5d8` | comparativa | proveedores_en_filas | brand column (location ?) | ? | 0 |
| Comparativa de Precios correspondiente al Expediente 001791 PEDIDO 1924.pdf | control | miss | hit | `897243e4` | comparativa | proveedores_en_columnas | brand column (location ?) | ? | 18 |
| COMPARATIVA LIC. PUBLICA 03-26 MEDICAMENTOS.pdf | control | miss | hit | `29ae6030` | comparativa | proveedores_en_filas | no_informada | ? | 11 |
| Comparativa med.xlsx | control | miss | hit | `642cd5d8` | comparativa | proveedores_en_filas | brand column (location ?) | ? | 0 |
| Comparativa Pliego - LICITACION PRIVADA 1058-2026.PDF | control | miss | hit | `642cd5d8` | comparativa | proveedores_en_filas | no_informada | ? | 0 |
| COTI 2204 - SP 2254.pdf | control | miss | hit | `51c4aa42` | comparativa | proveedores_en_filas | no_informada | ? | 0 |
| F-LPR-037-26 Adjudicacion.pdf | control | miss | hit | `81f6e0c8` | acta_adjudicacion | bloque_por_proveedor | no_informada | ? | 12 |
| Garay_descartables_menores_precios.xlsx | control | miss | hit | `642cd5d8` | acta_adjudicacion | proveedores_en_filas | brand column (location ?) | ? | 16 |
| Ofertas de LA 48.pdf | control | miss | hit | `9d7021d8` | presupuestos_sueltos | bloque_por_proveedor | brand column (location ?) | ? | 6 |
| Precios_minimos_noviembre.xlsx | control | miss | hit | `642cd5d8` | comparativa | proveedores_en_filas | brand column (location ?) | ? | 0 |

The 3 large huellas are each the hash of a layout with an **empty header set**:

- `2dc91780` = sha256(`{"layout": "proveedores_en_columnas", "encabezados": []}`)
- `642cd5d8` = the same for `proveedores_en_filas`
- `81f6e0c8` = the same for `bloque_por_proveedor`

I checked this by hashing those strings directly. **25 of the 39 documents (64%) have no header in their huella at all.**

## 2. Groups

### By identical huella

| Huella | Docs | Members |
|---|---|---|
| `642cd5d8` (filas + no headers) | 12 | 11-26 Medicamentos.xlsx, Pliego 461-2026.PDF, Comparativa_medicamentos_nov_26.xls, IPre-2026-00135782.pdf, 05-26 PRE ADJUDICACIÓN.xlsx, PlanillaPreAdj.pdf, C1163_…xlsx, C1644_…xlsx, Comparativa med.xlsx, Pliego 1058-2026.PDF, Garay_descartables_…xlsx, Precios_minimos_noviembre.xlsx |
| `2dc91780` (columnas + no headers) | 11 | 624.26.html, c10150_sept.xlsx, compa Muni Rivadavia c1449.xlsx, COMPARATIVA 066-2026 MED.xlsx, 06-26 FARMACIA.xlsx, 34-26.xlsx, Comparativa medicamentos OCTUBRE.pdf, 168-458-17 Bell Ville.pdf, PEDIDO 2099 (N).xlsx, PRECIOS LICITACION 05 2026.xlsx, 5.1 - Comparativa 2026-222.pdf |
| `81f6e0c8` (bloque + no headers) | 2 | F-LPR-034-26 Adjudicacion.pdf, F-LPR-037-26 Adjudicacion.pdf |
| 14 other huellas | 1 each | all other documents |

### By identical `tipo_ejes` (layout, clase_documento, marca_en, hojas)

Reference (current code, t6):

| tipo_ejes | Docs | Members |
|---|---|---|
| columnas, comparativa, columna_propia, una | 7 | COMP 93-458-011, 06-26 FARMACIA, 34-26, 168-458-17 Bell Ville, PEDIDO 725 (P), PRECIOS LICITACION 05 2026, LIC PRIV 12-26 |
| filas, comparativa, no_informada, una | 5 | COMPARA CP 30-26, Comparativa (2).html, 11-26, Pliego 461-2026, PlanillaPreAdj |
| filas, comparativa, columna_propia, una | 5 | Comparativa (3).pdf, ANAULA, Descartables Junio, Medicamentos JUNIO, nov_26.xls |
| columnas, comparativa, columna_propia, varias_una_valida | 2 | c10150_sept, 066-2026 MED |
| columnas, comparativa, no_informada, una | 2 | Muni Rivadavia c1449, medicamentos OCTUBRE |
| columnas, comparativa, celda_del_precio, una | 1 | 624.26.html |
| columnas, comparativa, no_informada, varias_validas | 1 | PEDIDO 2099 (N) |
| bloque, acta_adjudicacion, no_informada, una | 1 | F-LPR-034-26 |
| filas, acta_adjudicacion, no_informada, una | 1 | IPre-2026-00135782 |
| filas, acta_adjudicacion, columna_propia, una | 1 | 05-26 PRE ADJUDICACIÓN |

Control (partial axes: `hojas` unknown; a `marca_en` other than `no_informada` is unknown):

| Partial tipo_ejes | Members |
|---|---|
| filas, comparativa, brand column | C1163, C1644, Comparativa med, Precios_minimos |
| columnas, comparativa, brand column | 5.1-217, 5.1-222, Expediente 001791 PEDIDO 1924 |
| filas, comparativa, no_informada | LIC. PUBLICA 03-26, Pliego 1058-2026, COTI 2204 |
| bloque, acta_adjudicacion, no_informada | F-LPR-037-26 |
| filas, acta_adjudicacion, brand column | Garay_descartables |
| bloque, presupuestos_sueltos, brand column | Ofertas de LA 48 |

## 3. Template families (evidence) and what the huella did with them

These are judged from the first-fragment text and column headers of the parsed documents.

| # | Family | Evidence | Huellas | Result |
|---|---|---|---|---|
| F1 | "Comparativa de Precios correspondiente al Expediente …", one row per offer | All three open with "Comparativa de Precios correspondiente al Expediente … Tipo de Compra … Nro. Gestión … Apertura", then the header `Proveedor \| Item \| Cant \| Descripción \| PU \| Importe` (ANAULA adds `Unidad`). Docs: Comparativa (2).html, Comparativa (3).pdf, COMPARATIVA ANAULA Y REEMPLAZA.pdf | `1a01ca1f`, `92f6f7b1`, `764d4642` | **Fragmented (3 → 3).** Data rows get into the header set: (3) adds "canula de traqueostomia ajustable con balon n"; ANAULA adds ~20 laboratory names ("baliarda ariston", "biol", "craveri"…). tipo_ejes also splits it: (2) is no_informada, (3) and ANAULA are columna_propia |
| F2 | Same system, providers in columns | Same "Comparativa de Precios correspondiente al Expediente …" opening, then `Item \| Cant. \| Artículo \| Unidad \| <provider> …`. Docs: 624.26.html (ref), Expediente 001791 PEDIDO 1924.pdf (control) | `2dc91780`, `897243e4` | **Fragmented.** In the html, the first table row is the provider row; once the providers are removed it is empty, so the huella falls into the no-header bucket. The PDF keeps {articulo, cant, item, unidad} |
| F3 | Bionexo "Reporte General del PDC" (Sanatorio Garay) | Both: "Bionexo Bionexo.com Reporte emitido el … Comprador Empresa: Sanatorio Garay S.A." Docs: Comparativa Descartables Junio 2026.pdf, Comparativa Medicamentos JUNIO 2026.pdf | `40650444`, `26ce0203` | **Fragmented.** Header Jaccard 0.78. The differences are PDF text artefacts and contact text: "dias despues de" vs "dias despues de la", "marcas acepta alternativa" vs "marcas aceptaalternativa", "administracion inoutmed com mas informaciones" |
| F4 | "Comparación de Ofertas" system (Hoja x de N, Cotización / Nro.Llamado / Solicitud de pedido) | Same form header in both. The issuer differs: "Municipalidad de Chascomús" vs "Sistema Integrado de Salud Pública". Docs: COMPARA CP 30-26.pdf, COTI 2204 - SP 2254.pdf | `2d4a3bde`, `51c4aa42` | **Fragmented** (Jaccard 0.71). The issuer name is in the first table row ("municipalidad de chascomus" vs "sistema integrado de salud publica"), and so is "alt"/"al". Whether two issuers on the same software count as one template is a judgment call; it is counted here as one family |
| F5 | Hospital Elpidio Torres "5.1 - Comparativa" | Both: "HOSPITAL ELPIDIO TORRES … COTIZACION Nº … OFERENTE N°1 …". Docs: 5.1 - Comparativa 2026-217.pdf, 2026-222.pdf (control) | `29e113f7`, `2dc91780` | **Fragmented** (Jaccard 0). 217's first row is {"cotizacion no", "hospital elpidio torres"}; 222's first row came out as a different table, and once the providers are removed the header set is empty |
| F6 | Hospital Central "San Martín", Paraná, "Comparativa Pliego" | Both: "MINISTERIO DE SALUD DE E.R. PARANA … HOSPITAL CENTRAL "SAN MARTIN" LICITACION PRIVADA Nº … Renglón Descripción Item Cantidad … Nº Prov. Nº Alternat. Proveedor Descripción P.U. Total". Docs: 461-2026.PDF (ref), 1058-2026.PDF (control) | `642cd5d8` both | **Together, but only inside the no-header bucket** (no pipe table, so the header set is empty). The same huella covers 10 other documents |
| F7 | "Adjudicación Procedimiento: F-LPR-0xx-26" | Both: "Adjudicación Procedimiento:F-LPR-0xx-26 Objeto: Compra de Medicamentos N° Código Descripción Producto C.Adj P.U.s/Iva %IVA P.U.c/Iva Sub-Total". Docs: F-LPR-034-26 (ref), F-LPR-037-26 (control) | `81f6e0c8` both | **Together.** This is also an empty-header huella (`bloque_por_proveedor` + []), so it would also match any other text-only bloque document |
| F8 | Licitación Acelerada sheets with compre santafesino columns | Both have column-number rows, then entrega columns ("1ª entrega 2º entrega 3º entrega MEDICAMENTOS Y DROGAS MADRES" / "R 1ER ENTREGA 2DA ENTREGA UNID. INSUMOS") and provider + "5%" columns. Docs: 06-26 FARMACIA.xlsx, 34-26.xlsx | `2dc91780` both | **Together, but only inside the no-header bucket** (the first row of the sheet is blank). 05-26 PRE ADJUDICACIÓN uses the same `R \| 1ER ENTREGA \| 2DA ENTREGA \| 3ER ENTREGA \| UNID. \| INSUMOS` labels but has one row per offer (a different layout), so it is left out of the family |
| F9 | Sanatorio Garay "menores precios" summary sheets | `N° ítem PDF \| Producto según PDF/presupuesto \| Menor precio unitario / Precio disponible \| Marca / detalle \| Proveedor \| Observaciones`. Docs: C1163_…, C1644_…, Garay_descartables_… (control) | `642cd5d8` all | **Together, but only inside the no-header bucket.** Precios_minimos_noviembre.xlsx is similar but has different columns and is left out of the family |
| F10 | "COTIZACION Nº ../458-.. / FECHA / HORA DE APERTURA / OFERENTE Nº n" | Same header block and the same "458" numbering. Docs: COMP 93-458-011.pdf, 168-458-17 Bell Ville.pdf | `b4d617f4`, `2dc91780` | **Fragmented** (Jaccard 0). 93-458's first row is a stray "h" cell; in Bell Ville, the provider row is removed and the header set is empty |

There are also looser look-alikes that are not counted as families: 066-2026 MED.xlsx ("CD Nº … OFERENTE Nº 1") resembles F10; PEDIDO 2099 (N).xlsx and PEDIDO 725 (P).pdf share only the file-name pattern.

### Collisions (one huella, different templates)

- **`2dc91780`:** 11 documents from **10 different templates**: F2-html, F5-222, F8 (2 docs), F10-Bell Ville, FIDEICOMISO COOPSER c10150, Muni Rivadavia c1449, CD 066-2026, "Compra medicamentos … OCTUBRE", "PLANILLA COMPARATIVA" 2099, LICITACION 05 2026 (`ITEM \| GAMMA \| … IDENTIFICACIÓN DE MARCA …`).
- **`642cd5d8`:** 12 documents from **9 different templates**:
  - families: F6 (2), F9 (3);
  - single documents: SAMCo Villa Constitución 11-26 ("EVALUACION DE PROPUESTAS Y ADJUDICACION"), nov_26.xls (`Item \| Art_Interno \| Producto \| … \| IDCOT \| IDVen`), the Santa Fe GDE act IPre-2026, the 05-26 pre-adjudication sheet, PlanillaPreAdj (Municipalidad de Río Cuarto), Comparativa med.xlsx (`Item \| Producto \| Cantidad \| Precio \| Observaciones`), Precios_minimos.
- **`81f6e0c8`:** no collision today (only F7).

**Root cause of the collisions** (`analizador.py:727`, `_encabezados_de_tablas` + `_es_encabezado`): the huella uses only the **first row of each pipe table**, and only if that row looks like a header. Three cases leave the header set empty:

- In spreadsheets (parsed with `header=None`), that first row is blank or holds column numbers, so it is rejected as a header. Examples: c10150 starts `| | | |…`; Comparativa med.xlsx has a blank row before `Item | Producto | …`.
- PDFs read as plain text have no pipe table at all (Paraná Pliego, F-LPR, OCTUBRE, IPre, PlanillaPreAdj).
- When the first row holds the provider names (624.26, Bell Ville, 5.1-222), removing those names leaves nothing.

In all three cases the huella is the hash of the layout alone.

## 4. Counts

- **Families:** 10 (22 documents). 4 are within the reference set (F1, F3, F8, F10), 2 within the control set (F5, F9), and 4 span both sets (F2, F4, F6, F7).
- **Fragmented:** **6 / 10** (F1, F2, F3, F4, F5, F10). The 6 families have 13 documents spread over 13 huellas, so not one fragmented family has even two members sharing a huella.
- **Kept together:** 4 / 10 (F6, F7, F8, F9). 3 of those 4 are together **only because they fall in a no-header collision bucket** that they share with unrelated templates. Only F7 has a huella of its own, and that huella is also an empty-header one.
- **Collisions:** 2 huellas merge different templates: `2dc91780` (10 templates) and `642cd5d8` (9 templates), 23 documents in total. An exact-huella lookup (`memoria._buscar_formato_por_huella`) for any of these 23 documents would return the format, and the examples, of whichever template in its bucket was saved first.
- **What a similarity search over the same input (the normalized header set) would recover** (Jaccard of the huella header sets):
  - It would recover F3 (0.78), F4 (0.71) and two thirds of F1 ((2)↔(3) at 0.86; ANAULA only 0.15, because of the laboratory names).
  - It would **not** recover F2, F5 or F10. Their Jaccard is 0 because one member's header set is empty.
  - **It would fix 0 collisions:** 25/39 documents have an empty header set, so there is nothing to compare, and exact match already returns a (wrong) format for them.
  - A search over richer text, such as the opening of the first fragment, would separate most of these documents: the issuer and system names differ in every bucket. That is not what the huella stores today, though.

## 5. Excluded documents and caveats

- **Excluded:** `Comparativa de Precios correspondiente al Expediente 001791 PEDIDO 1924.docx` (control). The parser raises `UnsupportedFormatError: '.docx'`, and `.docx` is outside `linea_base_comparativas.EXTENSIONES`. Its PDF twin is included.
- **Current-code cache misses:** all 39 (see section 0). No document was sent to Gemini. The figures come from the `f78a2bf` proxy, which hit the cache 39/39.
- **Caveats:**
  - Under the current prompt the model might return a different `proveedores` list, and that could add or remove header cells that name providers. It cannot fill an empty header set, though, so the collision finding does not depend on it.
  - Control-set `hojas`, and every control `marca_en` other than `no_informada`, were not measured.
  - The family assignment is a judgment from the document text, quoted above.

## Reading for the 3.6/3.7 decision

By the rule the user set ("si se fragmenta, hacemos 3.6/3.7"), the huella **does fragment** (6/10 families). But the measurement shows a larger problem that pgvector would not fix: **two catch-all huellas cover 23/39 documents across 19 templates**. In those cases exact-match memory would pick the wrong format's examples, and a similarity search over the same header set has nothing to compare for 64% of the documents.

I recommend fixing `huella_estructural` before or together with 3.6/3.7: take the header row from the first rows that look like a header rather than only the first table row, skip blank or column-number rows, and use a text signature when a document has no pipe table. Then repeat this measurement. The same scripted method, run from the cache, costs nothing.

## Re-measurement after 3.5b

Date: 2026-12-14 (odd/tasks/comparativas-3-5b-huella.md, T1, S4). Same method as section 0: the same 39 documents, parsed from temporary copies with `parse_document_fragmentos`; the analysis request rebuilt with the prompt, schema and config of commit `f78a2bf` (the `f78a2bf` analyzer module loaded from `git show`) and looked up in each set's `cache_modelo/` for the principal and the fallback model. **39/39 cache hits, no miss, no Gemini call.** Each cached answer went through the current `completar_proveedores` → `fijar_marca_en`, then the new `huella_estructural`. The old huellas were recomputed with the `HEAD` (`9e007e7`) `huella_estructural` over the same input and match section 1 for all 39 documents. The documents were not moved or changed.

### What changed in the huella

- `huella_estructural` hashes the layout plus `encabezados_de_huella`: the **column-title words** of the real header row of every table. That row is the first row that looks like a header (`_es_encabezado`) and has 2 or more distinct titles. Blank rows, column-number rows, the providers' row, title rows and data rows are skipped.
- A cell is a title when at least half of its words are column-title words (`_PALABRAS_DE_TITULO`; a few stop words do not count) and it is not a `label: value` cell. Only those words enter the huella. A provider name, a hospital or a product never does, and neither does a cell equal to a provider name.
- A row with a single filled cell (the whole header in one cell: PlanillaPreAdj, LIC. PUBLICA 03-26) and, when the document has no header row in any table, its text lines (a PDF read as plain text: F-LPR, OCTUBRE, IPre) are read as header lines: 3+ distinct title words making at least 60% of the words.
- **S2 guard:** no header at all → `huella_estructural` returns `None`. The orchestrator does no memory lookup for it, the trace carries `"huella": null`, and validation (`_traza_formato`) saves no format.

### Per document

"Fam." is the family of section 3 ("-" = single document).

| Document | Set | Fam. | Old huella | New huella | layout | Titles in the huella |
|---|---|---|---|---|---|---|
| 624.26.html | reference | F2 | `2dc91780` | `64556cd6` | proveedores_en_columnas | articulo · cant · item · precio marca comentario · unidad |
| c10150_sept.xlsx | reference | - | `2dc91780` | `f06f87b7` | proveedores_en_columnas | cant · descripcion · item · marca · observaciones · plazo entrega · precio iva · renglon · unidad |
| COMP 93-458-011 JUNIO 2 Y N.D. URG.pdf | reference | F10 | `b4d617f4` | `bc037663` | proveedores_en_columnas | cant · detalle · marca · menor · proveedor · r · total |
| compa Muni Rivadavia c1449.xlsx | reference | - | `2dc91780` | **none (S2 guard)** | proveedores_en_columnas | *(none)* |
| COMPARA CP 30-26.pdf | reference | F4 | `2d4a3bde` | `be4390f7` | proveedores_en_filas | cantidad · costo total · detalle · precio · proveedor · u medida |
| Comparativa (2).html | reference | F1 | `1a01ca1f` | `1a01ca1f` | proveedores_en_filas | cant · descripcion · importe · item · proveedor · pu |
| Comparativa (3).pdf | reference | F1 | `92f6f7b1` | `1a01ca1f` | proveedores_en_filas | cant · descripcion · importe · item · proveedor · pu |
| COMPARATIVA 066-2026 MED.xlsx | reference | - | `2dc91780` | `bf201b99` | proveedores_en_columnas | cant · detalle · marca · menor · no · nombre · nro · observacion · observaciones · precio menor · proveedor · r · razon social · total |
| COMPARATIVA ANAULA Y REEMPLAZA.pdf | reference | F1 | `764d4642` | `32c6a2f1` | proveedores_en_filas | cant · descripcion · importe · item · proveedor · pu · unidad |
| Comparativa Descartables Junio 2026.pdf | reference | F3 | `40650444` | `49683f5e` | proveedores_en_filas | cantidad unidades marcas · cantidad unidades marcas alternativa · comentario · embalaje · items · iva · marca · precio unitario · proveedor · valor total |
| Comparativa Licitacion Acelerada  Nº 11-26 Medicamentos.xlsx | reference | - | `642cd5d8` | `b2d02743` | proveedores_en_filas | importe · nombre proveedor |
| Comparativa Licitacion Acelerada 06-26 FARMACIA.xlsx | reference | F8 | `2dc91780` | `c4117ba5` | proveedores_en_columnas | entrega · marca · observaciones · precio total · precio unitario · proveedor |
| COMPARATIVA LICITACION ACELERADA Nº 34-26 (INCLUYE COMPRE SANTAFESINO).xlsx | reference | F8 | `2dc91780` | `21fb4c74` | proveedores_en_columnas | entrega · insumos · r · unid |
| Comparativa Medicamentos JUNIO 2026.pdf | reference | F3 | `26ce0203` | `49683f5e` | proveedores_en_filas | cantidad unidades marcas · cantidad unidades marcas alternativa · comentario · embalaje · items · iva · marca · precio unitario · proveedor · valor total |
| Comparativa medicamentos OCTUBRE.pdf | reference | - | `2dc91780` | `bf3304ee` | proveedores_en_columnas | nombre generico forma farmaceutica cantidad |
| Comparativa N° 168-458-17 Faltas Ocasa 1er Carga MEDICAMENTOS y NUTROTERAPICOS Septiembre 2026 Bell Ville.- (1).pdf | reference | F10 | `2dc91780` | `bc037663` | proveedores_en_columnas | cant · detalle · marca · menor · proveedor · r · total |
| COMPARATIVA PEDIDO Nº 2099 (N).xlsx | reference | - | `2dc91780` | `70ada3b4` | proveedores_en_columnas | cant · cantidad · descripcion presentacion · items · no |
| COMPARATIVA PEDIDO Nº 725 (P).pdf | reference | - | `634c54b7` | `a86434bd` | proveedores_en_columnas | cant · insumo · item |
| Comparativa Pliego - LICITACION PRIVADA 461-2026.PDF | reference | F6 | `642cd5d8` | **none (S2 guard)** | proveedores_en_filas | *(none)* |
| COMPARATIVA PRECIOS LICITACION 05 2026.xlsx | reference | - | `2dc91780` | `d54dec94` | proveedores_en_columnas | identificacion marca modelo · precio unitario iva |
| Comparativa_medicamentos_nov_26.xls | reference | - | `642cd5d8` | `e3b8de5d` | proveedores_en_filas | cant · cantidad · importe · item · laboratorio · marca · nombre comercial · observacion · precio · presentacion · producto |
| F-LPR-034-26 Adjudicacion.pdf | reference | F7 | `81f6e0c8` | `1ac56fd7` | bloque_por_proveedor | n codigo descripcion producto adj p u iva iva p u iva sub total · renglones renglones no renglones n |
| IPre-2026-00135782-APPSF-PE#MS.pdf | reference | - | `642cd5d8` | `3b3c5a1f` | proveedores_en_filas | r alternativa numero · renglon item alternativa oferente · renglon item alternativa razon social cantidad cantidad precio unitario precio total |
| LIC PRIV 12-26 COMP.pdf | reference | - | `542f2f54` | `746b1351` | proveedores_en_columnas | cant · insumo · items · laboratorio · p unitario · total |
| LICITACION ACELERADA Nº 05-26 - COMPARATIVA GENERAL (CON COMPRE SANTAFESINO) - PRE ADJUDICACIÓN.xlsx | reference | - | `642cd5d8` | `d6ffe411` | proveedores_en_filas | marca · observaciones · precio total · precio unitario · proveedor |
| PlanillaPreAdj.pdf | reference | - | `642cd5d8` | `228c25b9` | proveedores_en_filas | item alter orden razon social cantidad descripcion importe total |
| 5.1 - Comparativa 2026-217.pdf | control | F5 | `29e113f7` | `bc037663` | proveedores_en_columnas | cant · detalle · marca · menor · proveedor · r · total |
| 5.1 - Comparativa 2026-222.pdf | control | F5 | `2dc91780` | `bc037663` | proveedores_en_columnas | cant · detalle · marca · menor · proveedor · r · total |
| C1163_presupuesto_2_menores_precios.xlsx | control | F9 | `642cd5d8` | `9f9e9ed0` | proveedores_en_filas | item · marca detalle · menor precio unitario · n item · observaciones · precio unitario · producto · proveedor |
| C1644_medicamentos_menores_precios.xlsx | control | F9 | `642cd5d8` | `64dc5d39` | proveedores_en_filas | articulo · marca detalle · n item · observaciones · precio · producto · proveedor |
| Comparativa de Precios correspondiente al Expediente 001791 PEDIDO 1924.pdf | control | F2 | `897243e4` | `897243e4` | proveedores_en_columnas | articulo · cant · item · unidad |
| COMPARATIVA LIC. PUBLICA 03-26 MEDICAMENTOS.pdf | control | - | `29ae6030` | `46d62730` | proveedores_en_filas | nro articulo razon social cantidad precio subtotal |
| Comparativa med.xlsx | control | - | `642cd5d8` | `0dc78f06` | proveedores_en_filas | cantidad · item · observaciones · precio · producto |
| Comparativa Pliego - LICITACION PRIVADA 1058-2026.PDF | control | F6 | `642cd5d8` | **none (S2 guard)** | proveedores_en_filas | *(none)* |
| COTI 2204 - SP 2254.pdf | control | F4 | `51c4aa42` | `be4390f7` | proveedores_en_filas | cantidad · costo total · detalle · precio · proveedor · u medida |
| F-LPR-037-26 Adjudicacion.pdf | control | F7 | `81f6e0c8` | `1ac56fd7` | bloque_por_proveedor | n codigo descripcion producto adj p u iva iva p u iva sub total · renglones renglones no renglones n |
| Garay_descartables_menores_precios.xlsx | control | F9 | `642cd5d8` | `d3a30285` | proveedores_en_filas | marca detalle · menor precio unitario · n item · observaciones · producto · proveedor |
| Ofertas de LA 48.pdf | control | - | `9d7021d8` | `d5f305bf` | bloque_por_proveedor | articulo · cant · cantidad · descripcion · detalle · item cant n · marca · nombre r cant · p unidad p · p unit · p unitario · precio · precio total · reng · subtotal · total |
| Precios_minimos_noviembre.xlsx | control | - | `642cd5d8` | `879e5115` | proveedores_en_filas | marca · n item · producto presentacion · proveedor |

### Groups by new huella

| New huella | Docs | Members |
|---|---|---|
| `bc037663` | 4 | COMP 93-458-011 (F10), 168-458-17 Bell Ville (F10), 5.1 - Comparativa 2026-217 (F5), 5.1 - Comparativa 2026-222 (F5) |
| `1a01ca1f` | 2 | Comparativa (2).html, Comparativa (3).pdf (F1) |
| `49683f5e` | 2 | Comparativa Descartables Junio 2026, Comparativa Medicamentos JUNIO 2026 (F3) |
| `be4390f7` | 2 | COMPARA CP 30-26, COTI 2204 - SP 2254 (F4) |
| `1ac56fd7` | 2 | F-LPR-034-26, F-LPR-037-26 (F7) |
| 24 other huellas | 1 each | all other documents with a huella |
| none (S2 guard) | 3 | compa Muni Rivadavia c1449.xlsx, Comparativa Pliego 461-2026.PDF, Comparativa Pliego 1058-2026.PDF |

`1a01ca1f` is also the old huella of Comparativa (2).html: the old header set of that file was already exactly these six titles. No stored row depends on it (S5).

### Families

| # | Old | New | Evidence |
|---|---|---|---|
| F1 | fragmented (3 → 3) | **fragmented (3 → 2)** | (2) and (3) join; the laboratory names and the glued description are gone. ANAULA still differs: its header really has one more column, `Proveedor \| Item \| Cant \| Descripción \| Unidad \| PU \| Importe` |
| F2 | fragmented | **fragmented** | The html has a second header row `Item \| Cant. \| Artículo \| Unidad \| Cant. \| Precio, marca y comentario …`. The PDF has only `Item \| Cant. \| Artículo \| Unidad \| <providers>` and no column titled price. The two files render the same system differently |
| F3 | fragmented | **together** | Only title words are kept, so the PDF artefacts ("1 días después de" / "… de la") no longer matter. The `label: value` data cell (`ABBOCATH N 24 Código: 90003`) is left out |
| F4 | fragmented | **together** | The issuer names are not titles. "Alt"/"Al" are not title words |
| F5 | fragmented | **together** | 222's provider row is skipped. The MARCA cells with a provider name glued in count as `marca` |
| F6 | together (in the `642cd5d8` bucket) | **S2 guard (no huella)** | Each page is one cell holding the hospital header, the column titles and the data together (`… Sección FARMACIA Renglón Descripción Item Cantidad 1 DIAZEPAN 10 MG …`). No header line can be told apart, so both files get no memory and save no format |
| F7 | together (empty-header huella) | **together** (own huella from the text line `N° Código Descripción Producto C.Adj P.U.s/Iva %IVA P.U.c/Iva Sub-Total`) | — |
| F8 | together (in the `2dc91780` bucket) | **fragmented** | The header rows really differ: 06-26 `1ª entrega \| 2º entrega \| 3º entrega \| MEDICAMENTOS Y DROGAS MADRES \| OBSERVACIONES \| <providers>` and a `Proveedor \| Marca \| Precio unitario \| Precio total` block; 34-26 `R \| 1ER ENTREGA \| 2DA ENTREGA \| UNID. \| INSUMOS \| <providers>` |
| F9 | together (in the `642cd5d8` bucket) | **fragmented (3 → 3)** | C1163's first sheet ("Menores precios") gives exactly Garay's titles. C1163 also has a second sheet, "Ofertas de origen", with `item · marca detalle · precio unitario · producto · proveedor`, and Garay has no second sheet, so the two huellas differ by that sheet. C1644 has other columns: `N° ítem PDF \| Producto según presupuesto \| Precio disponible ($) \| Marca / detalle del Excel \| Proveedor \| Producto vinculado del Excel \| Fila Excel origen \| Artículo del presupuesto \| Observaciones` |
| F10 | fragmented | **together** | 93-458's stray "h" row and Bell Ville's provider row are skipped |

### Counts, old vs new

| Measure | Old (`HEAD` 9e007e7) | New (3.5b) |
|---|---|---|
| Documents without a header in the huella | 25/39 (all hashed as the layout alone) | 3/39, under the S2 guard (no huella) |
| Distinct huellas over the 39 documents | 17 | 29, plus 3 documents with none |
| Huellas shared by different templates (collisions) | 2 (`2dc91780`: 11 docs / 10 templates; `642cd5d8`: 12 docs / 9 templates) | **1 by the section 3 families: `bc037663` = F5 + F10** (see below); 0 if F5 and F10 are one template |
| Fragmented families | 6/10 (F1, F2, F3, F4, F5, F10) | **4/10 (F1, F2, F8, F9)**, all with header rows that really differ (table above) |
| Families together | 4/10, 3 of them only inside an empty-header bucket | 5/10 (F3, F4, F5, F7, F10), each on its own header titles |
| Families under the S2 guard | — | 1/10 (F6) |

**`bc037663` (F5 + F10).** All four files are the same spreadsheet layout:

- a header block `COTIZACION Nº: … / FECHA DE APERTURA: … / HORA DE APERTURA … / OFERENTE Nº1 … OFERENTE Nº n`;
- then the same columns `R | CANT | DETALLE | Marca | Menor | Proveedor | Total | MARCA | <provider> …`.

Only the issuing hospital differs: Iturraspe and Bell Ville in F10, Elpidio Torres in F5. Section 3 counted two issuers on one software as one family (F4), and by that rule F5 and F10 are one template, so the collision count is 0. Kept as separate families, as section 3 listed them, it is 1. Splitting them would need the issuer's name in the huella, and that would split F4 again. That is a design decision, so it was not made here. The similar 066-2026 MED (`R | CANT | DETALLE | Observaciones | Marca | Menor | Proveedor | Total …` with extra `Nombre`/`Razón social` titles) keeps its own huella `bf201b99`.

**S4 targets.** Collisions: 0 if F5 and F10 are one template, as argued above; otherwise 1. Fragmented families: 4, under the target of fewer than 6. The 4 that remain have header rows that really differ, so joining any of them would take a similarity measure (3.6) or a family decision, not a fix to the header row.

## Re-measurement after 3.5b T3

Date: 2026-12-14 (odd/tasks/comparativas-3-5b-huella.md, T3, S3, S4, S6, S7). Same method as before: the same 39 documents, parsed from temporary copies with `parse_document_fragmentos`; the analysis request rebuilt with the prompt, schema and config of commit `f78a2bf` (that analyzer module loaded from `git show`) and looked up in each set's `cache_modelo/` for the principal and the fallback model. **39/39 cache hits (all `gemini-3.8-flash`), no miss, no Gemini call.** Each cached answer went through the current `completar_proveedores` → `fijar_marca_en`. The T1 huellas were recomputed with the `67e8e96` `huella_estructural` (loaded from `git show`) over the same input and match the T1 table above for 39/39 documents; the new huellas come from the working tree. Helper scripts and document copies stayed in the OS temp dir, Python ran with `-I`, and the documents were not moved or changed.

### What changed in the huella (S6)

- **The title list only finds the header row.** A header row is still a row that looks like one (`_es_encabezado`) with 2+ distinct title cells, a title cell being one where at least half of its words are title words. The list now also has pharma column words (monodroga, droga, principio activo, concentración, vencimiento, lote, bonificación, descuento, oferta/ofertado, ofrecido, solicitado, cotización, origen, envase, certificado, presentaciones).
- **Every word of the header cells enters the huella**, not just the title words: `Producto Ofrecido` ≠ `Producto Solicitado`, `Precio c/IVA` ≠ `Precio s/IVA`, `Lote` / `Monodroga` columns tell templates apart. `s` and `c` are no longer stop words; `al` is one. These are left out:
  - provider names;
  - numbers;
  - `label: value` cells;
  - stop words;
  - glued-in data: a non-title cell with digits, a `:` or only words of 3 letters or fewer (`Alt`/`Al`, `E.T.`); a word outside the title list that also shows up in the document's data rows (a brand or an unlisted provider: Bionexo's `Cantidad Unidades Marcas Jelco Preferidas`); the varying part of 3+ cells with the same title words in one header (`MARCA PHARMAKON | MARCA MARENGO | MARCA ROFREN` → `marca`).
- **The same header must repeat.** A cell enters when it appears in at least half of the document's header blocks with the same number of cells. A lab name the PDF reader put into a few copies of a repeated page header (ANAULA: `RAYMOS` instead of `Descripción`) does not enter.
- **Two-level headers.** The rows right under the first header row are added to its block when 2+ of their cells are made only of title words (`DATOS DEL RENGLON | OFERTA DEL PROVEEDOR` over `Renglón | Descripción | Cantidad | Marca | Precio unitario`). Two rows are not added: a non-quoting provider row such as `Insumos Salud | No cotiza`, and Bell Ville's footer row `RENG | LONES N° | CONFECCIONÓ: | NTO`, which sits right under each page's header row and has only one cell made only of title words.
- **Partial provider names.** A header cell names a provider when it contains the provider's distinctive words, or the other way round, or when the two are equal once spaces are removed. The legal suffix (S.A., SRL, S.R.L., SAS…) and `DROGUERIA`/`LABORATORIO`/`DISTRIBUIDORA`/`FARMACIA` do not count. Examples: `DROGUERIA PRECIO S.A.` for `DROGUERIA PRECIO`, `LABORATORIO ELEA` for `ELEA`, `DROGUERÍA AFEX FARMACÉUT ICA S.R.L.` for `DROGUERÍA AFEX FARMACÉUTICA S.R.L.`. Such a cell keeps only its title words (`MARCA ELEA` → `marca`).
- **N°/Nº/No/Nro/N.º** are all the word `n`.
- **Text PDFs** take only their header line(s): the first header line of the document, plus any header line repeated on 2+ pages, counted once. They no longer take every line that reads as a header. A header line keeps all its words.
- The S2 guard is unchanged: no header → no huella.

### Per document

"Fam." is the family of section 3. "T1" is the huella of commit `67e8e96`. Titles are separated by ` · `; a text-PDF header line is one title.

| Document | Set | Fam. | Old (9e007e7) | T1 | T3 | Titles in the T3 huella |
|---|---|---|---|---|---|---|
| 624.26.html | reference | F2 | `2dc91780` | `64556cd6` | `64556cd6` | articulo · cant · item · precio marca comentario · unidad |
| c10150_sept.xlsx | reference | - | `2dc91780` | `f06f87b7` | `f06f87b7` | cant · descripcion · item · marca · observaciones · plazo entrega · precio iva · renglon · unidad |
| COMP 93-458-011 JUNIO 2 Y N.D. URG.pdf | reference | F10 | `b4d617f4` | `bc037663` | `bc037663` | cant · detalle · marca · menor · proveedor · r · total |
| compa Muni Rivadavia c1449.xlsx | reference | - | `2dc91780` | none (S2) | **none (S2)** | *(none)* |
| COMPARA CP 30-26.pdf | reference | F4 | `2d4a3bde` | `be4390f7` | `e08ba98a` | cantidad · costo total · cotizacion · detalle · n llamado · precio · proveedor · solicitud pedido · u medida |
| Comparativa (2).html | reference | F1 | `1a01ca1f` | `1a01ca1f` | `1a01ca1f` | cant · descripcion · importe · item · proveedor · pu |
| Comparativa (3).pdf | reference | F1 | `92f6f7b1` | `1a01ca1f` | `1a01ca1f` | cant · descripcion · importe · item · proveedor · pu |
| COMPARATIVA 066-2026 MED.xlsx | reference | - | `2dc91780` | `bf201b99` | `b58a9093` | alimentos · alquileres · automotores ambulancias · cant · cuit · cuit n · desinfeccion · detalle · diferencia · estandar · gastos financieros · marca · mediana · menor · nombre · obras · observacion · observaciones · precio menor · promedio · prov n · proveedor · publicos telefonia · r · racionamiento · razon social · referencia · resiuduos patogenos · total · transferencias municipios · transferencias municipios ayudas sociales · variacion · variacion mediana |
| COMPARATIVA ANAULA Y REEMPLAZA.pdf | reference | F1 | `764d4642` | `32c6a2f1` | `32c6a2f1` | cant · descripcion · importe · item · proveedor · pu · unidad |
| Comparativa Descartables Junio 2026.pdf | reference | F3 | `40650444` | `49683f5e` | `181a7039` | cantidad unidades marcas alternativa · comentario · embalaje · estado · facturacion minima · iva · marca · num items · precio unitario · proveedor · validez propuesta · valor total |
| Comparativa Licitacion Acelerada  Nº 11-26 Medicamentos.xlsx | reference | - | `642cd5d8` | `b2d02743` | `ffed2b69` | importe · n · nombre proveedor |
| Comparativa Licitacion Acelerada 06-26 FARMACIA.xlsx | reference | F8 | `2dc91780` | `c4117ba5` | `68609974` | entrega · marca · medicamentos drogas madres · observaciones · precio total · precio unitario · proveedor |
| COMPARATIVA LICITACION ACELERADA Nº 34-26 (INCLUYE COMPRE SANTAFESINO).xlsx | reference | F8 | `2dc91780` | `21fb4c74` | `dc0f2d26` | da entrega · er entrega · insumos · r · unid |
| Comparativa Medicamentos JUNIO 2026.pdf | reference | F3 | `26ce0203` | `49683f5e` | `181a7039` | *(same as Descartables Junio)* |
| Comparativa medicamentos OCTUBRE.pdf | reference | - | `2dc91780` | `bf3304ee` | `bf3304ee` | nombre generico forma farmaceutica cantidad |
| Comparativa N° 168-458-17 … Bell Ville.- (1).pdf | reference | F10 | `2dc91780` | `bc037663` | `bc037663` | cant · detalle · marca · menor · proveedor · r · total |
| COMPARATIVA PEDIDO Nº 2099 (N).xlsx | reference | - | `2dc91780` | `70ada3b4` | `1a69301b` | cant · cantidad · descripcion presentacion · items · n |
| COMPARATIVA PEDIDO Nº 725 (P).pdf | reference | - | `634c54b7` | `a86434bd` | `a86434bd` | cant · insumo · item |
| Comparativa Pliego - LICITACION PRIVADA 461-2026.PDF | reference | F6 | `642cd5d8` | none (S2) | **none (S2)** | *(none)* |
| COMPARATIVA PRECIOS LICITACION 05 2026.xlsx | reference | - | `2dc91780` | `d54dec94` | `11257d3e` | identificacion marca modelo especificacion tecnica · precio unitario iva incluido |
| Comparativa_medicamentos_nov_26.xls | reference | - | `642cd5d8` | `e3b8de5d` | `b3b6d274` | art interno · cantidad · cantidad renegociada · condicion vendedor · fecha cotizacion · idccoi · idcot · idven · importe · item · laboratorio · marca · nombre comercial · observacion · porcentaje variacion · precio · presentacion · producto · uc cant · uc fecha · uc importe · uc porc var · uc vendedor |
| F-LPR-034-26 Adjudicacion.pdf | reference | F7 | `81f6e0c8` | `1ac56fd7` | `b57edd3e` | n codigo descripcion producto c adj p u s iva iva p u c iva sub total |
| IPre-2026-00135782-APPSF-PE#MS.pdf | reference | - | `642cd5d8` | `3b3c5a1f` | `7ea47b6f` | renglon item alternativa razon social cantidad cantidad solicitada moneda precio unitario precio total |
| LIC PRIV 12-26 COMP.pdf | reference | - | `542f2f54` | `746b1351` | `746b1351` | cant · insumo · items · laboratorio · p unitario · total |
| LICITACION ACELERADA Nº 05-26 - … PRE ADJUDICACIÓN.xlsx | reference | - | `642cd5d8` | `d6ffe411` | `d6ffe411` | marca · observaciones · precio total · precio unitario · proveedor |
| PlanillaPreAdj.pdf | reference | - | `642cd5d8` | `228c25b9` | `b857a7b2` | item alter orden razon social cantidad descripcion importe total ord ent pag |
| 5.1 - Comparativa 2026-217.pdf | control | F5 | `29e113f7` | `bc037663` | `bc037663` | cant · detalle · marca · menor · proveedor · r · total |
| 5.1 - Comparativa 2026-222.pdf | control | F5 | `2dc91780` | `bc037663` | `bc037663` | cant · detalle · marca · menor · proveedor · r · total |
| C1163_presupuesto_2_menores_precios.xlsx | control | F9 | `642cd5d8` | `9f9e9ed0` | `4b33424b` | fila · item · marca detalle · menor precio unitario · motivo exclusion · n item · observaciones · precio unitario · producto · proveedor |
| C1644_medicamentos_menores_precios.xlsx | control | F9 | `642cd5d8` | `64dc5d39` | `e7fdb342` | articulo · excel origen · fuentes criterio · marca detalle excel · n item · observaciones · precio · producto · producto excel · proveedor |
| Comparativa de Precios … Expediente 001791 PEDIDO 1924.pdf | control | F2 | `897243e4` | `897243e4` | `897243e4` | articulo · cant · item · unidad |
| COMPARATIVA LIC. PUBLICA 03-26 MEDICAMENTOS.pdf | control | - | `29ae6030` | `46d62730` | `44e49f89` | n articulo razon social cantidad precio subtotal ite |
| Comparativa med.xlsx | control | - | `642cd5d8` | `0dc78f06` | `0dc78f06` | cantidad · item · observaciones · precio · producto |
| Comparativa Pliego - LICITACION PRIVADA 1058-2026.PDF | control | F6 | `642cd5d8` | none (S2) | **none (S2)** | *(none)* |
| COTI 2204 - SP 2254.pdf | control | F4 | `51c4aa42` | `be4390f7` | `e08ba98a` | *(same as COMPARA CP 30-26)* |
| F-LPR-037-26 Adjudicacion.pdf | control | F7 | `81f6e0c8` | `1ac56fd7` | `b57edd3e` | n codigo descripcion producto c adj p u s iva iva p u c iva sub total |
| Garay_descartables_menores_precios.xlsx | control | F9 | `642cd5d8` | `d3a30285` | `908140d8` | marca detalle ofertado · menor precio unitario · n item · observaciones · producto · proveedor |
| Ofertas de LA 48.pdf | control | - | `9d7021d8` | `d5f305bf` | `bc84cf69` | articulo · cant · cantidad · ctdad · descripcion · detalle · item cant pres n · marca · nombre r cant · p unidad p pres · p unit · p unitario · precio · precio total · reng · subtotal · total |
| Precios_minimos_noviembre.xlsx | control | - | `642cd5d8` | `879e5115` | `55dc7865` | marca · n item · precio mas bajo · producto presentacion · proveedor |

21 huellas changed from T1, 15 stayed the same, and 3 documents still have none. No stored row depends on any of them (S5).

### Groups by T3 huella

| T3 huella | Docs | Members |
|---|---|---|
| `bc037663` | 4 | COMP 93-458-011 (F10), 168-458-17 Bell Ville (F10), 5.1 - 2026-217 (F5), 5.1 - 2026-222 (F5) |
| `1a01ca1f` | 2 | Comparativa (2).html, Comparativa (3).pdf (F1) |
| `181a7039` | 2 | Comparativa Descartables Junio 2026, Comparativa Medicamentos JUNIO 2026 (F3) |
| `e08ba98a` | 2 | COMPARA CP 30-26, COTI 2204 - SP 2254 (F4) |
| `b57edd3e` | 2 | F-LPR-034-26, F-LPR-037-26 (F7) |
| 24 other huellas | 1 each | all other documents with a huella |
| none (S2 guard) | 3 | compa Muni Rivadavia c1449.xlsx, Comparativa Pliego 461-2026.PDF, Comparativa Pliego 1058-2026.PDF |

### Families: T1 vs T3

No family moved from together to split or from split to together. The table below gives the evidence for the families whose header set changed.

| # | T1 | T3 | Evidence |
|---|---|---|---|
| F1 | fragmented (3 → 2) | **fragmented (3 → 2)** | (2) and (3) still match. Two kinds of rows are kept out: the description glued into one of (3)'s 139 repeated header rows, because it has digits, and the `Insumos Salud \| No cotiza` row, which is not a second header level. ANAULA really has one more column (`Unidad`). Its laboratory names (`RAYMOS`…), which replaced `Descripción` in a few page headers, stay out (minority of the header blocks). |
| F2 | fragmented | **fragmented** | Unchanged: the html has a `Precio, marca y comentario` header row and the PDF does not. |
| F3 | together | **together** (`181a7039`) | Both now also carry `facturacion minima`, `validez propuesta`, `estado`, `num items`. The `Cantidad Unidades Marcas <brand> Preferidas` variants, one per item, are left out, so the brand of each item does not split the two documents. |
| F4 | together | **together** (`e08ba98a`) | Both gain `cotizacion`, `n llamado` and `solicitud pedido` (`Nro.Llamado` and `Nº` now give the same `n`). `Alt` / `Al` are left out as abbreviations. |
| F5 + F10 | together (`bc037663`) | **together** (`bc037663`) | 217's unlisted `MARCA MARENGO` → `marca` (repeated title). Bell Ville's footer row `RENG \| LONES N° \| CONFECCIONÓ: \| NTO`, right under each page's header row, is not a second header level. Partial provider cells such as `DROGUERÍA AFEX FARMACÉUT ICA S.R.L.` are matched. |
| F6 | S2 guard | **S2 guard** | Unchanged: each page is one cell, so there is no header line. |
| F7 | together | **together** (`b57edd3e`) | Only the header line `N° Código Descripción Producto C.Adj P.U.s/Iva %IVA P.U.c/Iva Sub-Total` is kept, now with `c`/`s`. The second line T1 took (`renglones renglones no renglones n`, from the totals at the end) is gone. |
| F8 | fragmented | **fragmented** | The header rows really differ (`MEDICAMENTOS Y DROGAS MADRES` and a provider/marca/precio block in 06-26; `R \| 1ER ENTREGA \| 2DA ENTREGA \| UNID. \| INSUMOS` in 34-26). |
| F9 | fragmented (3 → 3) | **fragmented (3 → 3)** | The columns really differ. C1163 has a second sheet (`Motivo de exclusión`, `Fila Excel`), Garay has `Marca / detalle ofertado`, and C1644 has `Producto vinculado del Excel`, `Fila Excel origen`, `Fuentes y criterio`. |

### Counts: old, T1, T3

| Measure | Old (`9e007e7`) | T1 (`67e8e96`) | T3 |
|---|---|---|---|
| Documents without a header in the huella | 25/39 (hashed as the layout alone) | 3/39, S2 guard | **3/39, S2 guard** (Muni Rivadavia c1449, Pliego 461-2026, Pliego 1058-2026) |
| Distinct huellas over the 39 documents | 17 | 29 + 3 with none | **29 + 3 with none** |
| Collisions (F5 + F10 one family, S7) | 2 (19 templates in 2 buckets) | 0 | **0** |
| Fragmented families | 6/10 | 4/10 (F1, F2, F8, F9) | **4/10 (F1, F2, F8, F9)**: the same 4, each with header rows that really differ |
| Families together | 4/10 (3 of them only in an empty-header bucket) | 5/10 (F3, F4, F5, F7, F10) | **5/10, the same** |
| Families under the S2 guard | — | 1 (F6) | **1 (F6)** |

**S4 targets.**
- Collisions: **0**, counting F5 and F10 as one family (S7).
- Fragmented families: **4**, under the target of fewer than 6. This is the same count as T1. The T3 rules for partial provider names, N° forms and text lines did not join any of these 4, because each of them differs in a real column, not in a name, a number form or an extra line. What those rules did was keep F3, F4, F5+F10 and F7 together while every header word now goes into the huella.

**Trade-offs seen in the data.**
- **Lost qualifiers.** When 3+ cells of one header block share the same title words and differ in the rest, the rest is treated as a provider name. In nov_26.xls this collapses `UC_Precio` and `Precio_renegociado` to `precio`. The document still has its own huella from its other columns.
- **Lost words from data.** A non-title word that also appears in the document's data rows is dropped, so a qualifier that also shows up in the data (C1163: `según PDF`) does not distinguish templates.
- **Extra sheets add words.** 066-2026 MED now carries the words of its budget sheet's header (`Alimentos`, `Alquileres`…). This is stable for that template but makes its huella sensitive to that extra sheet.
