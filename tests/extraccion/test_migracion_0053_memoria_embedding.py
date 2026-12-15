"""Structural guard of migration 0053 (odd comparativas-3-6-pgvector T1, S2, S4): the pgvector extension in
schema extensions, the nullable embedding vector(768) and embedding_modelo columns on formatos_documento (both set or
both null) and an HNSW cosine index. Additive only: no other table, no data change.
Cheap: reads the SQL, never touches the database."""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRACIONES = REPO_ROOT / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "0053_memoria_embedding.sql"
DOWN = MIGRACIONES / "0053_memoria_embedding.down.sql"
SNAPSHOT = REPO_ROOT / "docs" / "schema" / "extractor_final.sql"


def _sentencias(path: Path) -> str:
    sin_comentarios = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8"))
    return re.sub(r"\s+", " ", sin_comentarios).strip()


CHECK_PAR = (
    "CHECK ((embedding IS NULL AND embedding_modelo IS NULL) "
    "OR (embedding IS NOT NULL AND embedding_modelo IS NOT NULL AND embedding_modelo <> ''))"
)


def test_adds_the_extension_the_columns_the_pair_check_and_the_hnsw_index():
    assert _sentencias(MIGRACION) == (
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace "
        "WHERE e.extname = 'vector' AND n.nspname <> 'extensions') THEN "
        "RAISE EXCEPTION '0053: the vector extension is installed outside schema extensions; "
        "run ALTER EXTENSION vector SET SCHEMA extensions first'; END IF; END $$; "
        "CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions; "
        "ALTER TABLE formatos_documento "
        "ADD COLUMN IF NOT EXISTS embedding extensions.vector(768) NULL, "
        "ADD COLUMN IF NOT EXISTS embedding_modelo TEXT NULL; "
        "ALTER TABLE formatos_documento DROP CONSTRAINT IF EXISTS ck_fdoc_embedding; "
        f"ALTER TABLE formatos_documento ADD CONSTRAINT ck_fdoc_embedding {CHECK_PAR}; "
        "CREATE INDEX IF NOT EXISTS idx_fdoc_embedding ON formatos_documento "
        "USING hnsw (embedding extensions.vector_cosine_ops); "
        "NOTIFY pgrst, 'reload schema';"
    )


def test_touches_only_formatos_documento_and_changes_no_data():
    for path in (MIGRACION, DOWN):
        sql = _sentencias(path)
        assert set(re.findall(r"ALTER TABLE (\w+)", sql)) == {"formatos_documento"}, path.name
        assert set(re.findall(r"INDEX IF (?:NOT )?EXISTS \w+(?: ON (\w+))?", sql)) <= {"formatos_documento", ""}
        for prohibido in ("UPDATE ", "DELETE FROM", "TRUNCATE", "DROP TABLE", "GRANT", "REVOKE", "POLICY"):
            assert prohibido not in sql.upper(), (path.name, prohibido)


def test_down_drops_the_index_the_check_and_the_columns_but_keeps_the_extension():
    # Review R3/R4 and verify A2 of 3.6: 0053 may find vector already installed (IF NOT EXISTS), so its down must
    # not drop an extension it may not have created.
    assert _sentencias(DOWN) == (
        "DROP INDEX IF EXISTS idx_fdoc_embedding; "
        "ALTER TABLE formatos_documento DROP CONSTRAINT IF EXISTS ck_fdoc_embedding; "
        "ALTER TABLE formatos_documento DROP COLUMN IF EXISTS embedding, DROP COLUMN IF EXISTS embedding_modelo; "
        "NOTIFY pgrst, 'reload schema';"
    )
    assert "EXTENSION" not in _sentencias(DOWN).upper()


def test_vector_type_and_opclass_are_always_schema_qualified():
    # Verify of 3.6: the type and the operator class resolve without the role's search_path.
    for path in (MIGRACION, SNAPSHOT):
        sql = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8"))
        assert not re.search(r"(?<!extensions\.)\bvector\(", sql), path.name
        assert not re.search(r"(?<!extensions\.)\bvector_cosine_ops\b", sql), path.name


def test_the_schema_snapshot_shows_the_embedding_columns_check_and_index():
    snapshot = re.sub(r"\s+", " ", re.sub(r"--[^\n]*", "", SNAPSHOT.read_text(encoding="utf-8")))
    assert 'CREATE EXTENSION IF NOT EXISTS "vector" WITH SCHEMA extensions;' in snapshot
    tabla = snapshot.split("CREATE TABLE formatos_documento (", 1)[1].split(");", 1)[0]
    assert "embedding extensions.vector(768) NULL," in tabla
    assert "embedding_modelo TEXT NULL," in tabla
    assert f"CONSTRAINT ck_fdoc_embedding {CHECK_PAR}" in tabla
    assert (
        "CREATE INDEX idx_fdoc_embedding ON formatos_documento USING hnsw (embedding extensions.vector_cosine_ops);"
        in snapshot
    )
