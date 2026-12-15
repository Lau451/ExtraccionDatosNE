# comparativas 3.6: pgvector, embedding column and index on formatos_documento

Task 3.6 of openspec/changes/comparativas-agente-formatos: confirm PA-2 and PA-5 and add migration 0053. The
similarity lookup itself (memoria.py, threshold) and the calls that compute embeddings are task 3.7.

## Specs

- S1. tasks.md 3.6: "Verificar PA-2 y PA-5. Migración: `CREATE EXTENSION vector`, columna `embedding` e índice."
- S2. PA-2, user decision 2026-12-15: "gemini-embedding-2 a 768 (Rec.)" — option text: "Estable desde abril 2026,
  normaliza solo al recortar, admite 8.192 tokens y entra en vector(768) con índice HNSW, como dice el diseño".
  design.md:303-304: `embedding vector(768) NULL`, `embedding_modelo TEXT NULL, -- cambiar de modelo obliga a
  re-embeber todo`.
- S3. PA-5, user decision 2026-12-15: "Lo chequeo yo en producción (Rec.)" — option text: "Corrés select name,
  default_version from pg_available_extensions where name='vector'; y me pasás el resultado. Mientras tanto escribo
  la migración y la aplicás en pruebas".
- S4. 0053 only adds: the `vector` extension (in schema `extensions`, where Supabase keeps pgcrypto), the nullable
  columns `embedding vector(768)` and `embedding_modelo TEXT` on formatos_documento (both set or both null), and an
  HNSW cosine index. No other table, no data change; rerunnable; ends with NOTIFY; a down file reverts it. The
  schema snapshot docs/schema/extractor_final.sql shows the new columns and index.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 | S1, S2, S4 | inline, test-first: 0053 + down + structural test + snapshot + design PA-2 | 5669e67, 2a2fc9f, 8304285 |
| T2 | S3, S4 | user applies 0053 on the test project; read-only check via MCP; user checks production | (no commit: L9, L10) |
| T3 | S1-S4 | close: tasks.md 3.6, this document, mirror | this docs commit |

## Log

- L1. User 2026-12-15: "HACE PUSH Y LUEGO LA 3.6".
- L2. PA-2 evidence 2026-12-15 (aistudio.google.com/docs/embeddings): gemini-embedding-2 and gemini-embedding-001
  both "Stable"; default 3072, "We recommend using 768, 1536, or 3072 output dimensions"; "Gemini Embedding 2 also
  auto-normalizes truncated dimensions"; no `task_type` for gemini-embedding-2 (task goes in the text); the two
  embedding spaces are incompatible. pgvector HNSW indexes `vector` up to 2000 dimensions.
- L3. PA-5 evidence 2026-12-15: the project the Supabase MCP sees is `grnamollopxdlstcpxhc`, the test project
  (comparativas-3-5-aislamiento.md:58), not production. There `vector` 0.8.0 is available, not installed;
  pgcrypto, uuid-ossp and pg_stat_statements live in schema `extensions`; formatos_documento is in `public`.
- L4. User decisions 2026-12-15: S2, S3.
- L5. T1 2026-12-15 (inline): RED 4 failed (test_migracion_0053_memoria_embedding.py, files missing); GREEN with
  0051+0052+0053 structural tests 19 passed. 0053 and its down are rerunnable; the snapshot keeps the columns after
  updated_at (ALTER ADD COLUMN appends). design.md PA-2 resolved, PA-5 updated (production pending, S3).
  Full suite 3161 passed, 4 skipped (not integration). Commit 5669e67. Risk: item 5 (new extension).
- L6. Native review review-d265a5baca1d7016 (risk, resilience, reliability; escalated item 5) approved with
  advisories: the down drops vector even if 0053 did not install it (R3-down-drops-preexisting-extension, R4-001);
  vector already installed in another schema makes `extensions.vector(768)` fail (R3-ext-preinstalled-other-schema);
  tests are textual only (R3-textual-only-tests: live run is T2). gentle-ai-verify: S1, S2, S4 met in the SQL, S3
  for T2/user; A1 = R3-ext..., A2 = R3-down..., A3 the CHECK accepted embedding_modelo = '', A4 for 3.7: the `<=>`
  operator lives in `extensions`, so an RPC with `SET search_path=''` needs `OPERATOR(extensions.<=>)`. Its pytest
  run stopped at collection in its clean environment (no .env), with --noconftest 0052+0053 9 passed; the 0053 test
  fails on 0cb4fb8 (4 failed).
- L7. Fix (inline, test-first: RED 3 failed, GREEN 0051+0052+0053 20 passed): 0053 stops with a clear message when
  vector is installed outside `extensions`; the down keeps the extension; the CHECK requires a non-empty
  embedding_modelo; a test keeps the type and opclass schema-qualified in the migration and the snapshot. The
  production check (S3) also needs `select e.extname, n.nspname from pg_extension e join pg_namespace n on
  n.oid = e.extnamespace where e.extname = 'vector';`. Commit 2a2fc9f.
- L8. Native review review-a6f619ecd5f9cf84 of 2a2fc9f (risk, resilience; escalated item 5): correction required,
  R1-check-null-model-accepted and R4-check-null-modelo-passes (CRITICAL, introduced by L7): `embedding_modelo <> ''`
  is NULL for a null model and a NULL CHECK passes, so an embedding with no model was accepted. Correction plan 6
  diff lines (budget 36): second disjunct adds `embedding_modelo IS NOT NULL` in the migration, snapshot and test
  constant; 20 passed; commit 8304285. Targeted validator approved; receipt burned. T1 closed.
- L9. User 2026-12-15: "APLICADA". Read-only check on the test project: vector 0.8.0 in `extensions`, embedding
  `extensions.vector(768)` nullable, embedding_modelo text nullable, idx_fdoc_embedding hnsw cosine, 0 rows; but
  ck_fdoc_embedding was the 2a2fc9f version (no `embedding_modelo IS NOT NULL`): the file was copied before 8304285.
  Asked to rerun the current 0053 (rerunnable).
- L10. User 2026-12-15: "LA PRIMERAR CONSULTA ME DIO 0.8.0 Y LA SEGUNDA VESTOR EXTENSIO Y  YA APLIQUE LA 53".
  Production: vector 0.8.0 available, installed in schema `extensions` (S3 met; the 0053 guard passes there).
  Test project rechecked: ck_fdoc_embedding is now `((embedding IS NULL) AND (embedding_modelo IS NULL)) OR
  ((embedding IS NOT NULL) AND (embedding_modelo IS NOT NULL) AND (embedding_modelo <> ''::text))`. S4 met live.
  Not tested live: inserting rows against the CHECK (the MCP is read-only); the expression was evaluated in a
  SELECT over literal cases (both null and both set pass; null model, empty model, model only fail).
- L11. User 2026-12-15: "APLIQUE EN PRODUCCION TAMBIEN Y PUSHEA. nO EMPIECES". 0053 applied in production by the
  user (not checked here: the MCP sees only the test project). 3.7 not started.
- L12. User 2026-12-15, production `pg_get_constraintdef` of ck_fdoc_embedding: "CHECK ((((embedding IS NULL) AND
  (embedding_modelo IS NULL)) OR ((embedding IS NOT NULL) AND (embedding_modelo IS NOT NULL) AND (embedding_modelo <>
  ''::text))))" — the corrected (8304285) version.
