-- Down of 0053: drops the HNSW index, the pair check and the two embedding columns of formatos_documento (the
-- stored embeddings are lost; descripcion stays, so they can be recomputed). The vector extension stays: 0053 may
-- have found it already installed (CREATE EXTENSION IF NOT EXISTS), so dropping it here could remove something this
-- migration did not create (review R3-down-drops-preexisting-extension, R4-001; verify A2). Drop it by hand when
-- nothing uses it.
DROP INDEX IF EXISTS idx_fdoc_embedding;
ALTER TABLE formatos_documento DROP CONSTRAINT IF EXISTS ck_fdoc_embedding;
ALTER TABLE formatos_documento DROP COLUMN IF EXISTS embedding, DROP COLUMN IF EXISTS embedding_modelo;

NOTIFY pgrst, 'reload schema';
