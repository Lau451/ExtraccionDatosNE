# Comparativas: validator false positives, first round (task 2.8)

Stage 2 of openspec `comparativas-agente-formatos`. Fix the four false-positive classes the 2.2c measurement found (`linea_base/20261203-152010`, tasks.md 2.2c), in `services/extraccion/comparativas_agente/validadores.py`, then measure again with `scripts/validar_corrida_comparativas.py` (cache only, no Gemini). The orchestrator still does not call the validators (2.3).

## Specs

- S1. tasks.md 2.8 (verbatim): "Medición. Revisar falsos positivos del anclaje sobre el set de referencia y ajustar (con 2.2c, sin llamar a Gemini). La etapa se acepta con 2.0a-2.0c: errores críticos que no suben y ningún documento que caiga fuera de su banda de ruido."
- S2. Cobertura, numbering gaps: one problem per gap, not one per missing number. Its renglon is the first missing number and its detalle names the range and the count ("faltan los renglones 5 a 9 (5) entre 4 y 10"). Today: 8,078,893 problems in Descartables ("falta el 1872 entre 148 y 1873"), 49,190 in IPre.
- S3. Cobertura, parsed keys that are not renglones: a numeric parsed key greater than 10 times the median of the block's numeric parsed keys is left out of the cobertura check (no "falta" for it, not a gap end; a result renglon equal to it is still not an inverse error). Left-out keys produce no problem. If every parsed key is left out, the rule skips and `motivo_skip` lists them. Examples from the run: 8070015, 7301, 1873, 1641 (Descartables), 2026 and 49229 (IPre), 1108 (c10150). Decision L2 (agent): same factor as escala.
- S4. Anclaje, brand: a brand that `postproceso.normalizar_marca` reads as `SIN_MARCA` (empty or a "no brand" text, e.g. "sin marca" as the model returns it) is not checked. Today most of the 4,127 brand false positives are "sin marca".
- S5. Anonymous providers: a provider name the extractor generates for an offer without provider name ("Proveedor N", extractor.py ~175-190) is not checked by anclaje (provider field) nor by proveedor fuera de lista. Use one helper that recognizes exactly the names the extractor generates (share the extractor's own definition if it has one; do not duplicate a looser pattern). Today: PEDIDO 2099 453 and PEDIDO 725 104 fuera-de-lista false positives, nov_26 "Proveedor 12206".
- S6. Anclaje, price as written: a price also anchors when its text as written (whitespace collapsed, `*` dropped) appears in the block text (whitespace collapsed). Examples: "3 .210,00", "5 99,00", "6 5,00" (Faltas Ocasa). The S5 rule of task 2.2 stays: "| 10 20 |" does not anchor "1020".
- S7. Everything else in the 2.1 and 2.2 rules keeps its behavior: the existing tests in `tests/extraccion_agente/test_validadores.py` and `test_validadores_advertencias.py` stay green, except the 2.1 test(s) that pinned one problem per missing gap number, which change to S2 (say which in the Log).
- S8. Measure: run `python -m scripts.validar_corrida_comparativas` on `linea_base/20261203-152010` (cache only) and record per rule problems / con_diferencia / falso_positivo next to the 2.2c numbers in tasks.md 2.8.

## Tasks

- [x] T1 (S2-S7) Test-first fixes in `validadores.py` (+ a helper in extractor.py only if S5 needs it). Route: worker (context backstop). Commit: fix(comparativas-agente).
- [ ] T2 (S8) Measure again and record in tasks.md 2.8 (stays open: thresholds and acceptance). Commit: docs(comparativas).

## Log

- L1 (user, 2026-12-04): "vamos" (to "propongo la 2.8: corregir, test primero, las cuatro clases de falsos positivos ... arrancando por los saltos de cobertura, después 'sin marca', los 'Proveedor N' anónimos y los precios con espacios internos; al final se vuelve a medir con el mismo script, sin Gemini. ¿Vamos?").
- L2 (agent, 2026-12-04): evidence from validacion.json of 2.2c: gaps (66, 8070015) 8,068,373 problems, (20, 7301), (148, 1873), (55, 1641) in Descartables; (24, 49229) and "falta 2026" in IPre; (4, 1108) in c10150; small gaps in F-LPR-034-26 Adjudicacion are unawarded renglones (exentos, 2.3). Anonymous names come from extractor.py:185 `f"Proveedor {posicion + 1}"` and :187 `f"Proveedor {nombre}"`. Outlier factor 10x median chosen by the agent (same as escala).
