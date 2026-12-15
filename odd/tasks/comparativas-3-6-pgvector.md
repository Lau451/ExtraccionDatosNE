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
| T1 | S1, S2, S4 | inline, test-first: 0053 + down + structural test + snapshot + design PA-2 | |
| T2 | S3, S4 | user applies 0053 on the test project; read-only check via MCP; user checks production | |
| T3 | S1-S4 | close: tasks.md 3.6, this document, mirror | |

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
