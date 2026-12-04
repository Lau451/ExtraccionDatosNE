# Comparativas: warning validators anclaje, proveedor fuera de lista, escala, desplazamiento (task 2.2)

Stage 2 of openspec `comparativas-agente-formatos`. Pure warning rules in `services/extraccion/comparativas_agente/validadores.py`, next to the 2.1 error rules; wiring into the orchestrator and reprocessing are task 2.3, false-positive tuning is 2.8.

## Specs

- S1. tasks.md 2.2 (verbatim): "Test + `validadores.py`: anclaje, proveedor fuera de lista, escala de precio y desplazamiento (advertencias).
      - Anclaje: los precios se comparan normalizados con formato argentino (`1.234,56`, `1234.56`, `$ 1.234`), sin confundir separador de miles con decimal. Marca y proveedor anclan si aparecen en el texto del bloque normalizado (sin acentos, minúsculas, espacios colapsados) o si comparten al menos el 85% de sus palabras con un tramo del texto."
- S2. design.md 3.6 (verbatim rows): "| Anclaje | Precio, marca o proveedor que no aparece en el texto fuente del bloque (comparando valores normalizados) | Advertencia |", "| Proveedor fuera de lista | Proveedor que no está en `PerfilEstructura.proveedores` | Advertencia |", "| Escala de precio | Precio muy por encima o por debajo de la mediana del renglón (posible total en vez de unitario) | Advertencia |", "| Desplazamiento | Mismo precio en proveedores contiguos en muchos renglones; marca igual al nombre de un proveedor | Advertencia |". "Cada regla es una función pura que devuelve `pass`, `fail` o `skip`. Sin los datos que necesita, da `skip`, no `fail`". design.md 3.7: the post-process "Corre después de unir los bloques y antes de los validadores de escala y desplazamiento".
- S3. spec.md (verbatim): "**Given** un precio que no aparece en el texto fuente de su bloque / **When** corre el validador de anclaje / **Then** se registra una advertencia para ese renglón y proveedor." "Cada problema MUST identificar bloque y renglón." CO-11: "Precio muy lejos del resto del renglón | Se incluye tal cual (puede ser precio por caja); solo genera advertencia de escala".
- S4. Rule results reuse `ResultadoRegla` with `severidad="advertencia"`; `Regla` gains `anclaje`, `proveedor_fuera_de_lista`, `escala_precio`, `desplazamiento`; Problema `tipo` uses the same names. The 2.1 error rules and `validar_bloque` keep their exact output.
- S5. Anclaje (per block: `Bloque`, `ResultadoBloque`): source text = `bloque.texto` + `bloque.contexto`. Non-alt and alt offers alike, one warning per offer and field that does not anchor, with renglon and provider in the Problema (renglon field, provider in detalle).
      - Price: numbers in the text are read in every Argentine reading; a single `.` or `,` followed by exactly three digits ("$ 1.234", "1,234") is ambiguous and anchors as thousands and as decimal; numbers with spaces between thousand groups ("1 234,56") read joined. The offer price (`*` dropped) anchors when one of its readings equals one of the text's. An unreadable price is esquema's (2.1), not anclaje's.
      - Marca and proveedor: normalized (accents stripped, casefold, whitespace collapsed) substring of the normalized text, or at least 85% of its words in a window of as many consecutive text words. Empty or symbol-only values are not checked.
      - Skip when the block text is empty.
- S6. Proveedor fuera de lista (per block): a provider whose key (the extractor's `_clave_proveedor`: case, accents, punctuation and company suffixes ignored) is not in `perfil.proveedores` nor in `bloque.proveedores`; one warning per distinct provider and renglon. Skip when both lists are empty.
- S7. Escala de precio (merged offers): input = post-processed offers (`OfertaProcesada`, only `incluida` and not `alt`), grouped by (hoja, renglon). With 3 or more offers in the renglon, a price ≥ 10× the renglon median or ≤ median / 10 is one warning (user decision L2). Fewer than 3 offers: no check for that renglon. Skip when no renglon has 3 offers.
- S8. Desplazamiento (merged offers, same input as S7):
      - Contiguous providers = consecutive names in `perfil.proveedores`. A pair whose prices are equal in at least 3 renglones and in at least 50% of the renglones where both quote gives one warning per such renglon (user decision L2).
      - A brand equal to another provider's name of `perfil.proveedores` (same key as S6) is one warning per offer; the offer's own provider name as brand is not flagged (a laboratory quoting its own brand).
      - Same brand in all providers of a renglon: with 3 or more distinct providers in the renglon, all with the same non-empty brand, one warning for the renglon (user decision L2; pending since 1.30, FARMACIA renglón 3).
      - The contiguous-pair check runs only for layouts `proveedores_en_columnas` and `mixto`; the brand checks run for every layout. Skip when there are no offers.
- S9. Merged-offer rules name the block: the caller passes a mapping (hoja, renglon) -> block index; Problema.bloque is None when the renglon is not in it.
- S10. Helpers: `validar_advertencias_bloque(bloque, resultado, perfil)` runs anclaje and proveedor fuera de lista; `validar_advertencias_ofertas(ofertas, perfil, bloques)` runs escala and desplazamiento. The orchestrator does not call them yet (2.3); production output unchanged; `services/presupuestacion` not imported.

## Tasks

- [x] T1 (S1-S10) Test-first: `tests/extraccion_agente/test_validadores_advertencias.py` + `validadores.py`. Route: inline. Commit: feat(comparativas-agente).
- [x] T2 Record in tasks.md 2.2 (thresholds and the "misma marca" decision of 1.30). Commit: docs(comparativas).

## Log

- L1 (user, 2026-12-04): "Arranquemos" (to "¿Arrancamos con la 2.2?").
- L2 (user, 2026-12-04, answers): Escala "10× arriba o 1/10 abajo (Recomendado)"; Desplazamiento "3+ renglones y 50%+ de los compartidos (Rec.)"; Misma marca "Sí, con 3+ proveedores en el renglón (Rec.)".
- L3: T1 commit d7ff2d8 (inline, test-first; RED import error, GREEN 49 passed; full `tests` 3073 passed). Decisions kept: S8 brand check skips the offer's own provider name; anclaje substring is plain (lenient), tuning in 2.8. RDD assess medium, review not due. Risk: none (shared `_resultado`/`_skip` keep severity error by default; 2.1 tests unchanged and green).
