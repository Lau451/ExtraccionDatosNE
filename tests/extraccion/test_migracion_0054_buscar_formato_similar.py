"""Structural guard of migration 0054 (odd comparativas-3-7-similitud T1, S1, S6): the SQL function
buscar_formato_similar returns the most similar active format of one droguería and doc_type whose embedding comes
from the given model, only at or above the threshold; executable by service_role only. No table, no data change.
Cheap: reads the SQL, never touches the database."""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRACIONES = REPO_ROOT / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "0054_buscar_formato_similar.sql"
DOWN = MIGRACIONES / "0054_buscar_formato_similar.down.sql"
SNAPSHOT = REPO_ROOT / "docs" / "schema" / "extractor_final.sql"

FIRMA = "public.buscar_formato_similar(UUID, TEXT, extensions.vector, TEXT, DOUBLE PRECISION)"

FUNCION = (
    "CREATE OR REPLACE FUNCTION public.buscar_formato_similar( "
    "p_drogueria_id UUID, p_doc_type TEXT, p_embedding extensions.vector, p_embedding_modelo TEXT, "
    "p_umbral DOUBLE PRECISION ) "
    "RETURNS TABLE (id UUID, similitud DOUBLE PRECISION) "
    "LANGUAGE sql STABLE SECURITY INVOKER "
    "SET search_path = '' "
    "AS $$ "
    "WITH candidatos AS MATERIALIZED ( "
    "SELECT f.id, f.embedding OPERATOR(extensions.<=>) p_embedding AS distancia "
    "FROM public.formatos_documento f "
    "WHERE f.drogueria_id = p_drogueria_id "
    "AND f.doc_type = p_doc_type "
    "AND f.activo "
    "AND f.embedding IS NOT NULL "
    "AND f.embedding_modelo = p_embedding_modelo "
    ") "
    "SELECT c.id, 1 - c.distancia AS similitud "
    "FROM candidatos c "
    "WHERE c.distancia <= 1 - p_umbral "
    "ORDER BY c.distancia, c.id "
    "LIMIT 1; "
    "$$;"
)

PERMISOS = (
    f"REVOKE EXECUTE ON FUNCTION {FIRMA} FROM PUBLIC; "
    f"REVOKE EXECUTE ON FUNCTION {FIRMA} FROM anon; "
    f"REVOKE EXECUTE ON FUNCTION {FIRMA} FROM authenticated; "
    f"GRANT EXECUTE ON FUNCTION {FIRMA} TO service_role;"
)


def _sentencias(texto: str) -> str:
    sin_comentarios = re.sub(r"--[^\n]*", "", texto)
    return re.sub(r"\s+", " ", sin_comentarios).strip()


def test_creates_the_similarity_function_and_grants_it_to_service_role_only():
    assert _sentencias(MIGRACION.read_text(encoding="utf-8")) == (
        f"{FUNCION} {PERMISOS} NOTIFY pgrst, 'reload schema';"
    )


def test_changes_no_table_and_no_data():
    for path in (MIGRACION, DOWN):
        sql = _sentencias(path.read_text(encoding="utf-8")).upper()
        for prohibido in ("ALTER TABLE", "CREATE TABLE", "INSERT ", "UPDATE ", "DELETE FROM", "TRUNCATE", "POLICY",
                          "SECURITY DEFINER", "CREATE EXTENSION", "DROP EXTENSION"):
            assert prohibido not in sql, (path.name, prohibido)


def test_down_drops_only_the_function():
    assert _sentencias(DOWN.read_text(encoding="utf-8")) == (
        f"DROP FUNCTION IF EXISTS {FIRMA}; NOTIFY pgrst, 'reload schema';"
    )


def test_the_schema_snapshot_shows_the_function_and_its_grants():
    snapshot = _sentencias(SNAPSHOT.read_text(encoding="utf-8"))
    assert FUNCION in snapshot
    assert PERMISOS in snapshot


def test_sets_no_extension_parameter():
    # The first 0054 failed on Supabase with 42501 "permission denied to set parameter hnsw.iterative_scan": a
    # function SET clause for an extension parameter needs a superuser there.
    sql = _sentencias(MIGRACION.read_text(encoding="utf-8"))
    assert "hnsw." not in sql.lower()
    # Case-insensitive (review R3-002 of 192f39b): a lowercase `set ivfflat.probes = ...` must fail too.
    assert re.findall(r"\bSET (\w[\w.]*)", sql, flags=re.IGNORECASE) == ["search_path"]
