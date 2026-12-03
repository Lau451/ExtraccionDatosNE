# Comparativas: error validators cobertura, duplicados, esquema (task 2.1)

Stage 2 of openspec `comparativas-agente-formatos`. Pure per-block validators in `services/extraccion/comparativas_agente/validadores.py`; wiring into the orchestrator and reprocessing are task 2.3, the warning validators are 2.2.

## Specs

- S1. tasks.md 2.1 (verbatim): "Test + `validadores.py`: cobertura, duplicados y esquema (errores).
      - Cada regla es una función pura que devuelve `pass`, `fail` o `skip`, con severidad. Si a la regla le faltan datos de entrada (por ejemplo, el bloque no tiene renglones numerados), da `skip`, no `fail`.
      - Cobertura también en sentido inverso: un renglón del resultado que no está en el bloque parseado es error (guarda contra renglones repetidos o inventados al dividir un bloque)."
- S2. design.md 3.6 (verbatim rows): "| Cobertura | Renglones del parseo que faltan en el resultado; saltos en la numeración | Error |", "| Duplicados | Mismo renglón + proveedor más de una vez con valores distintos | Error |", "| Esquema | Precio no numérico, renglón vacío | Error |". "Cada problema lleva `bloque`, `renglon`, `tipo` y `detalle`" (existing `Problema` model, `tipo` already has "cobertura", "duplicado", "esquema").
- S3. spec.md (verbatim): "**Given** un documento con renglones 1 a 40 y un resultado sin el 17 / **When** corre el validador de cobertura / **Then** se registra un error que nombra el renglón 17 y su bloque." and "Los renglones sin adjudicar no cuentan como faltantes para el validador de cobertura."
- S4. Validator inputs (decision, task 2.1): optional fields with defaults so stored JSON still loads and the CSV output does not change:
      - `Bloque.renglones: Optional[list[str]] = None`: the parsed renglon keys of the block, in order, filled by `cortar_en_bloques` and by both halves of `dividir_bloque`.
      - `ResultadoBloque.renglones: Optional[list[str]] = None`: the item numbers the model returned for the block, in order, also renglones without offers, `""` for a renglon without number, taken before `_numerar_por_posicion`.
      - `ResultadoBloque.precios_ilegibles: list[OfertaExtraida] = []`: offers the extractor drops today because their price is neither a price nor a "no cotiza"/empty/0 text (es_oferta false and `_precio_en_centavos` None on non-empty, non no-cotiza text). They stay dropped from `ofertas`.
- S5. Rule result: each rule returns a result with `regla`, `estado` (`pass`/`fail`/`skip`), `severidad` ("error"), its `problemas` (one `Problema` per finding, with `bloque`, `renglon` when known, `tipo`, `detalle` in Spanish), and the skip reason. A helper runs the three rules on one block.
- S6. Cobertura: keys compared on the item number (same reading as the extractor's `_numero_de_renglon` + `normalizar_renglon`, so "R1", "01" and "1" match). Skip when the block has no parsed renglones (None or empty), when a parsed key has no item number, when the block has a `bloque_sin_extraer` problem, or when the model returned a renglon without number. Fail: each parsed renglon missing from the result (unless in an `exentos` set the caller passes, for S3's unawarded renglones; wiring of that set is 2.3); each result renglon not in the parse (inverse); a numbering gap inside the block's parsed integers (a missing integer between two consecutive ascending keys) that the result does not have either. When `ResultadoBloque.renglones` is None (stored JSON), the result renglones are those of its offers.
- S7. Duplicados: within one block, offers with the same normalized renglon and provider (provider compared case-, accent- and space-insensitive) and different values (price in cents or marca) are one error each pair-group; identical repeats pass (CO-9 handles them). Alternative offers (`alt`) are not compared. Skip when `perfil.numeracion_reinicia_por_seccion` (a repeated number can be another section).
- S8. Esquema: fail for each `precios_ilegibles` offer ("precio no numérico") and for each renglon without number in `ResultadoBloque.renglones` when the block has parsed renglones with item numbers ("renglón vacío"); a block without numbered renglones keeps the positional numbering as today (pass for that check). Skip when `ResultadoBloque.renglones` is None and there are no `precios_ilegibles`.
- S9. Never touch production behavior beyond S4's data: the orchestrator does not call the validators yet (2.3); `services/presupuestacion` is not imported (test_dependencias stays green).

## Tasks

- [x] T1 (S1-S9) Test-first: `tests/extraccion_agente/test_validadores.py` + `validadores.py`, S4 fields and their tests in test_bloques/test_extractor. Route: worker (context backstop). Commit: feat(comparativas-agente).
- [x] T2 Record in tasks.md 2.1. Commit: docs(comparativas).

## Log

- L1 (user, 2026-12-03): "vamos" (to the proposal "¿Arrancamos por la 2.1?").
- L2: T1 commit 20a73cc (worker, test-first; RED 10 failures + missing module, GREEN 1075 passed = 1031 + 44). Interpretations kept: a renglon the parser missed and the model read is an inverse error; each missing gap integer is its own problem (no cap); renglón vacío Problema has renglon=None with the position in detalle; validadores imports private _numero_de_renglon and _precio_en_centavos. Both false-positive risks go to 2.8.
