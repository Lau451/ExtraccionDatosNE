"""Structural guard of migration 0055 (odd comparativas-3-9-vista-otro T1, S1-S5): the view v_formatos_sin_clasificar
gives one row per processing_sessions row whose trace has clase_documento or marca_en equal to 'otro', with the
huella and the axes key (the four axes minus those in otro and minus nulls) that task 3.9b groups by; readable by
service_role only. No table, no data change. Cheap: reads the SQL, never touches the database."""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRACIONES = REPO_ROOT / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "0055_v_formatos_sin_clasificar.sql"
DOWN = MIGRACIONES / "0055_v_formatos_sin_clasificar.down.sql"
SNAPSHOT = REPO_ROOT / "docs" / "schema" / "extractor_final.sql"

VISTA_NOMBRE = "public.v_formatos_sin_clasificar"

VISTA = (
    f"CREATE OR REPLACE VIEW {VISTA_NOMBRE} WITH (security_invoker = true) AS "
    "SELECT "
    "ps.id AS session_id, "
    "ps.drogueria_id, "
    "ps.created_at, "
    "ps.doc_type, "
    "ps.doc_name, "
    "ps.traza ->> 'huella' AS huella, "
    "ps.traza -> 'perfil' ->> 'layout' AS layout, "
    "ps.traza ->> 'clase_documento' AS clase_documento, "
    "ps.traza ->> 'marca_en' AS marca_en, "
    "ps.traza ->> 'hojas' AS hojas, "
    "array_remove(ARRAY[ "
    "CASE WHEN ps.traza ->> 'clase_documento' = 'otro' THEN 'clase_documento' END, "
    "CASE WHEN ps.traza ->> 'marca_en' = 'otro' THEN 'marca_en' END "
    "]::text[], NULL) AS ejes_en_otro, "
    "jsonb_strip_nulls(jsonb_build_object( "
    "'layout', ps.traza -> 'perfil' ->> 'layout', "
    "'clase_documento', NULLIF(ps.traza ->> 'clase_documento', 'otro'), "
    "'marca_en', NULLIF(ps.traza ->> 'marca_en', 'otro'), "
    "'hojas', ps.traza ->> 'hojas' "
    ")) AS clave_ejes, "
    "ps.formato_documento_id "
    "FROM public.processing_sessions ps "
    "WHERE ps.traza ->> 'clase_documento' = 'otro' "
    "OR ps.traza ->> 'marca_en' = 'otro';"
)

PERMISOS = (
    f"REVOKE ALL ON {VISTA_NOMBRE} FROM PUBLIC, anon, authenticated, service_role; "
    f"GRANT SELECT ON {VISTA_NOMBRE} TO service_role;"
)


def _sentencias(texto: str) -> str:
    sin_comentarios = re.sub(r"--[^\n]*", "", texto)
    return re.sub(r"\s+", " ", sin_comentarios).strip()


def _comentario(sql: str) -> str:
    match = re.search(rf"COMMENT ON VIEW {re.escape(VISTA_NOMBRE)} IS '(?:[^']|'')*';", sql)
    assert match, "missing COMMENT ON VIEW"
    return match.group(0)


def test_creates_the_view_and_grants_select_to_service_role_only():
    sql = _sentencias(MIGRACION.read_text(encoding="utf-8"))
    assert sql == f"{VISTA} {_comentario(sql)} {PERMISOS} NOTIFY pgrst, 'reload schema';"


def test_the_view_is_security_invoker_and_never_granted_to_the_data_api_roles():
    sql = _sentencias(MIGRACION.read_text(encoding="utf-8"))
    assert "WITH (security_invoker = true)" in sql
    assert re.findall(r"\bGRANT\b[^;]*;", sql) == [f"GRANT SELECT ON {VISTA_NOMBRE} TO service_role;"]
    assert not re.search(r"\bTO\b[^;]*\b(anon|authenticated|PUBLIC)\b", sql)


def test_a_null_axis_is_not_otro():
    # Old traces (before tasks 2.5 / 3.0) have null axes: an equality with 'otro' is never true on NULL, so
    # they drop out; no COALESCE may turn a missing axis into 'otro'.
    sql = _sentencias(MIGRACION.read_text(encoding="utf-8"))
    assert "COALESCE" not in sql.upper()
    assert sql.split(" WHERE ", 1)[1].startswith(
        "ps.traza ->> 'clase_documento' = 'otro' OR ps.traza ->> 'marca_en' = 'otro';"
    )


def test_changes_no_table_and_no_data():
    for path in (MIGRACION, DOWN):
        sql = _sentencias(path.read_text(encoding="utf-8")).upper()
        for prohibido in ("ALTER TABLE", "CREATE TABLE", "DROP TABLE", "INSERT ", "UPDATE ", "DELETE FROM",
                          "TRUNCATE", "POLICY", "SECURITY DEFINER", "CREATE FUNCTION", "MATERIALIZED"):
            assert prohibido not in sql, (path.name, prohibido)


def test_down_drops_only_the_view():
    assert _sentencias(DOWN.read_text(encoding="utf-8")) == (
        f"DROP VIEW IF EXISTS {VISTA_NOMBRE}; NOTIFY pgrst, 'reload schema';"
    )


def test_the_schema_snapshot_shows_the_view_and_its_grants():
    snapshot = _sentencias(SNAPSHOT.read_text(encoding="utf-8"))
    assert VISTA in snapshot
    assert PERMISOS in snapshot
    assert _comentario(_sentencias(MIGRACION.read_text(encoding="utf-8"))) in snapshot
    # The view reads processing_sessions.traza (0049), so the snapshot's table must carry it.
    tabla = snapshot.split("CREATE TABLE processing_sessions (", 1)[1].split(");", 1)[0]
    assert "traza JSONB NULL," in tabla
