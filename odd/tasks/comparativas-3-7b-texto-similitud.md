# comparativas 3.7b: the document's own text for format similarity

Task 3.7b of openspec/changes/comparativas-agente-formatos: the 3.8 measurement showed that the embedding of
describir_perfil does not separate templates, so similarity is off (memoria.SIMILITUD_ACTIVA False). Embed text of
the document itself and re-measure; measure first, wire into the product only if it separates.

## Specs

- S1. tasks.md 3.7b: "Test + texto propio del documento para la similitud (decisión del usuario 2026-12-16, tras
  la 3.8): embeber la apertura del primer fragmento + la fila de encabezados (donde difieren emisor y sistema) en
  vez de `describir_perfil`, y volver a medir con `scripts/reconocimiento_formatos_comparativas.py`. Hasta entonces
  la similitud queda apagada (`memoria.SIMILITUD_ACTIVA = False`)."
- S2. User decision 2026-12-16 (3.8 L5): "Apagar la similitud y rehacer el texto (Rec.)" — option text: "Ahora: la
  similitud queda desactivada (sin llamada de embedding ni búsqueda; el código y la 0054 quedan). Tarea nueva
  3.7b: embeber texto del propio documento (apertura del primer fragmento + fila de encabezados, donde difieren
  emisor y sistema) y volver a medir con este script (~US$0,6)."
- S3. User 2026-12-16: "si" to "¿Pusheo y arranco la 3.7b?".
- S4. Constraints carried over: the format memory stores no provider names (design 4, perfil_sin_proveedores);
  the embedded text must be the same at retrieval and when validation saves the format (3.7 S7: it travels in
  the trace, no cross-service import); a failure never blocks the extraction (3.7 S6).

## Tasks

- T1 [S1, S4] Pure function that builds the similarity text from the parsed fragments (opening of the first
  fragment + header row(s), provider names removed, digits masked, bounded length) + a `--texto` option in the
  measurement script to embed it instead of describir_perfil. Route: worker, test-first. No product wiring yet.
- T2 [S1, S2] Re-measure (cache on for the analysis; only the control documents and embeddings call Gemini).
- T3 [S1, S4] Only if it separates templates: user decides the threshold and turning similarity on; then wire the
  text into the product (analysis result, recuperar, trace, validation descripcion, backfill).

## Log

- L1. Parent design: measure before changing product code. The first fragment's opening carries the issuer and
  the system name (measurement doc huella-comparativas-3-6.md section 3: they differ in every collision bucket)
  but also variable data (expediente numbers, dates) and provider names; digits are masked and the analysis's
  provider names removed, as the huella does. Pushed 321064b.
- L2. T1 (worker, test-first): analizador.texto_de_similitud = opening of the first fragment up to the first data
  row + the huella's header titles (<= 400 chars), normalized like the huella (no accents, no digits, no pipes),
  the profile's providers removed with the huella's matching, capped at 1,200 chars (None when empty). Script
  `--texto {perfil,documento}` (default perfil, unchanged). RED 8 + 20 failed; GREEN tests/extraccion_agente +
  tests/scripts 1339 passed. Local parse (no analysis, so providers not removed): F1, F4, F10 give short issuer +
  header texts; F6 Pliego's page 1 is one table row, so its text runs to the cap with data in it.
