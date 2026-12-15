-- Down of 0053: drops the HNSW index, the pair check and the two embedding columns of formatos_documento (the
-- stored embeddings are lost; descripcion stays, so they can be recomputed), then the vector extension, which
-- nothing else uses.
DROP INDEX IF EXISTS idx_fdoc_embedding;
ALTER TABLE formatos_documento DROP CONSTRAINT IF EXISTS ck_fdoc_embedding;
ALTER TABLE formatos_documento DROP COLUMN IF EXISTS embedding, DROP COLUMN IF EXISTS embedding_modelo;
DROP EXTENSION IF EXISTS vector;

NOTIFY pgrst, 'reload schema';
