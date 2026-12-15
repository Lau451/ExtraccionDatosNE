-- 0053: pgvector and the embedding of formatos_documento (comparativas-agente-formatos task 3.6, design.md:157-158
-- and :303-304, PA-2, PA-5; odd/tasks/comparativas-3-6-pgvector.md T1, S2, S4).
--
-- The extension goes to schema extensions, where Supabase keeps pgcrypto and uuid-ossp; the type and the operator
-- class are schema-qualified so the migration does not depend on the role's search_path.
-- embedding: gemini-embedding-2 at 768 dimensions (PA-2, user 2026-12-15) of formatos_documento.descripcion.
-- embedding_modelo names the model that produced it: the spaces of two models are incompatible, so a model change
-- re-embeds every row (design.md:304). Both are set or both are null (ck_fdoc_embedding).
-- HNSW with cosine distance: it builds on an empty table (no training step, unlike ivfflat) and indexes vector up
-- to 2000 dimensions. Filling the column and the similarity lookup are task 3.7.
-- Additive only: existing rows keep both columns null; grants and policies of 0051/0052 cover the new columns.

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;

ALTER TABLE formatos_documento
  ADD COLUMN IF NOT EXISTS embedding extensions.vector(768) NULL,
  ADD COLUMN IF NOT EXISTS embedding_modelo TEXT NULL;

ALTER TABLE formatos_documento DROP CONSTRAINT IF EXISTS ck_fdoc_embedding;
ALTER TABLE formatos_documento ADD CONSTRAINT ck_fdoc_embedding
  CHECK ((embedding IS NULL) = (embedding_modelo IS NULL));

CREATE INDEX IF NOT EXISTS idx_fdoc_embedding ON formatos_documento
  USING hnsw (embedding extensions.vector_cosine_ops);

NOTIFY pgrst, 'reload schema';
