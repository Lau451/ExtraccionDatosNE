# Comparativas: 5% columns (compre santafesino) are the offer price (task 2.0e)

Implements the user's 2026-12-03 decision that a provider's 5% column price is its offer, in the expected files and in the agent (openspec `comparativas-agente-formatos`, task 2.0e).

## Specs

- S1. User decision (verbatim): "LA COLUMNA DEL 5% ES LA QUE VA PORQUE SE LE SUMA EL 5 POR NO SER DE LA PROVINCIA"; option chosen "Solo el precio con 5%": "Una sola oferta por proveedor con el precio de la columna 5% (ej. VI FARMA 548.10 en vez de 522). Cambian los esperados de FARMACIA y 34-26 y la regla del agente reemplaza el precio base por el 5%". Supersedes the 1.30 decision "No son ofertas".
- S2. Inventory without Gemini: which reference (`Escritorio\ejemplos-comparativas`) and control (`Escritorio\nuevas compas`) documents have 5% columns, their titles, positions, and whether every value equals the previous provider's price x 1.05.
- S3. Expected files of those documents rebuilt from the original (base price replaced by the 5% price for providers with a 5% column), previous files backed up in `revision/`, reviewed by the user.
- S4. Agent: deterministic detection of 5% columns and a post-process rule leaving one offer per provider at the 5% price (CRITERIOS_OFERTA_V4), test first.
- S5. Measurement: no-Gemini simulation on the 2.0b runs, then one Gemini run of the affected documents.

## Tasks

- [x] T1 (S2) Inventory in `data/diag_columnas_5/`. Route: worker, read-only on originals. Commit: none.
- [x] T2 (S3) Rebuild expected files. Route: after T1, user review. Done with data/diag_columnas_5/t2_esperados.py: FARMACIA 120 and 34-26 174 prices replaced (offer counts unchanged, CRLF kept); backups `ejemplos-comparativas\revision\<stem>.antes_5pct.csv`.
- [x] T3 (S4) Agent detection + post-process rule. Route: inline or worker by size, test-first.
- [x] T4 (S5) Measurement and record in tasks.md 2.0e.

## Log

- L1 (user, 2026-12-03): "LA COLUMNA DEL 5% ES LA QUE VA PORQUE SE LE SUMA EL 5 POR NO SER DE LA PROVINCIA"; "Solo el precio con 5%"; "SI" (start T1).
- L2: T1 inventory (data/diag_columnas_5/NOTAS.md, s3_detalle.csv): only FARMACIA (5 columns, 120 cells, all = base x1.05) and 34-26 (8 generic-title columns, 175 cells, 174 = x1.05; AB31 formula `=AA31*105`) are affected; no control-set document. 294 expected offers would change price. Open: AB31 value; FARMACIA adjudicates 10 renglones at the base price of a provider with a 5% column. Agent-owned: rounding half-up (as medir_comparativas); ALT rows stay excluded (existing criterion).
- L3 (user): FARMACIA adjudication at base price -> "El 5% siempre"; 34-26 AB31 -> "Lo que muestra la celda: 1696275". So the 5% price must come from the cell value, not from base x 1.05.
- L4: No-Gemini simulation on the 2.0b FARMACIA outputs (drop the base offer of X when "X 5%" exists in the renglon, rename "X 5%" to X), against the new expected file: 998/1032/1003 of 1037 (vs 885 unmodified), invented 17/3/12. 34-26 needs detection: the agent never outputs its generic-title 5% columns.
- L5: T3 commit c7aea1c (worker, test-first; 1004 passed; differential: signals only in FARMACIA and 34-26). T4: FARMACIA 1020/1037, invented 7. 34-26 with CO-12 769/695/691; A/B with the pre-CO-12 code (temporary checkout of 1a4a6a3, restored) 588/552 on the same expected. Non-5% providers lose offers with both codes (column shifts): model variance, class 2.2d. Recorded in tasks.md 2.0e.
