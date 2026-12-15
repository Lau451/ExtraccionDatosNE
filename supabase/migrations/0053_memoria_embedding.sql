-- 0053: pgvector and the embedding of formatos_documento (comparativas-agente-formatos task 3.6, design.md:157-158
-- and :303-304, PA-2, PA-5; odd/tasks/comparativas-3-6-pgvector.md T1, S2, S4).
--
-- The extension goes to schema extensions, where Supabase keeps pgcrypto and uuid-ossp; the type and the operator
-- class are schema-qualified so the migration does not depend on the role's search_path.
-- embedding: gemini-embedding-2 at 768 dimensions (PA-2, user 2026-12-15) of formatos_documento.descripcion.
-- embedding_modelo names the model that produced it: the spaces of two models are incompatible, so a model change
-- re-embeds every row (design.md:304). Both are set (with a non-empty model name) or both are null
-- (ck_fdoc_embedding).
-- HNSW with cosine distance: it builds on an empty table (no training step, unlike ivfflat) and indexes vector up
-- to 2000 dimensions. Filling the column and the similarity lookup are task 3.7.
-- Additive only: existing rows keep both columns null; grants and policies of 0051/0052 cover the new columns.
-- PA-5: production may already have vector (IF NOT EXISTS then does nothing). If it lives in another schema (a
-- dashboard install in public), extensions.vector would not exist and the ALTER would fail with an unclear error,
-- so the migration stops first and says how to move it (review R3-ext-preinstalled-other-schema, verify A1).

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
             WHERE e.extname = 'vector' AND n.nspname <> 'extensions') THEN
    RAISE EXCEPTION '0053: the vector extension is installed outside schema extensions; run ALTER EXTENSION vector SET SCHEMA extensions first';
  END IF;
END $$;

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;

ALTER TABLE formatos_documento
  ADD COLUMN IF NOT EXISTS embedding extensions.vector(768) NULL,
  ADD COLUMN IF NOT EXISTS embedding_modelo TEXT NULL;

ALTER TABLE formatos_documento DROP CONSTRAINT IF EXISTS ck_fdoc_embedding;
ALTER TABLE formatos_documento ADD CONSTRAINT ck_fdoc_embedding
  CHECK ((embedding IS NULL AND embedding_modelo IS NULL)
      OR (embedding IS NOT NULL AND embedding_modelo IS NOT NULL AND embedding_modelo <> ''));

CREATE INDEX IF NOT EXISTS idx_fdoc_embedding ON formatos_documento
  USING hnsw (embedding extensions.vector_cosine_ops);

NOTIFY pgrst, 'reload schema';
