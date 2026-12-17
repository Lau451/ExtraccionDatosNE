"""Structural guard of migration 0056 (odd comparativas-3-9-vista-otro T3, S6): v_formatos_sin_clasificar gives
clave_ejes NULL instead of {} when no fitting axis is left, so task 3.9b never groups unrelated sessions by an empty
key (verifier advisory A1). Same view as 0055 otherwise, same grants; the down restores 0055 exactly. Cheap: reads
the SQL, never touches the database."""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRACIONES = REPO_ROOT / "supabase" / "migrations"
MIGRACION_0055 = MIGRACIONES / "0055_v_formatos_sin_clasificar.sql"
MIGRACION = MIGRACIONES / "0056_clave_ejes_vacia.sql"
DOWN = MIGRACIONES / "0056_clave_ejes_vacia.down.sql"
SNAPSHOT = REPO_ROOT / "docs" / "schema" / "extractor_final.sql"

VISTA_NOMBRE = "public.v_formatos_sin_clasificar"

CLAVE_0055 = (
    "jsonb_strip_nulls(jsonb_build_object( "
    "'layout', ps.traza -> 'perfil' ->> 'layout', "
    "'clase_documento', NULLIF(ps.traza ->> 'clase_documento', 'otro'), "
    "'marca_en', NULLIF(ps.traza ->> 'marca_en', 'otro'), "
    "'hojas', ps.traza ->> 'hojas' "
    ")) AS clave_ejes"
)
CLAVE_0056 = (
    "NULLIF(jsonb_strip_nulls(jsonb_build_object( "
    "'layout', ps.traza -> 'perfil' ->> 'layout', "
    "'clase_documento', NULLIF(ps.traza ->> 'clase_documento', 'otro'), "
    "'marca_en', NULLIF(ps.traza ->> 'marca_en', 'otro'), "
    "'hojas', ps.traza ->> 'hojas' "
    ")), '{}'::jsonb) AS clave_ejes"
)
PERMISOS = (
    f"REVOKE ALL ON {VISTA_NOMBRE} FROM PUBLIC, anon, authenticated, service_role; "
    f"GRANT SELECT ON {VISTA_NOMBRE} TO service_role;"
)


def _sentencias(texto: str) -> str:
    sin_comentarios = re.sub(r"--[^\n]*", "", texto)
    return re.sub(r"\s+", " ", sin_comentarios).strip()


def _leer(path: Path) -> str:
    return _sentencias(path.read_text(encoding="utf-8"))


def _comentario(sql: str) -> str:
    match = re.search(rf"COMMENT ON VIEW {re.escape(VISTA_NOMBRE)} IS '(?:[^']|'')*';", sql)
    assert match, "missing COMMENT ON VIEW"
    return match.group(0)


def _vista(sql: str) -> str:
    return sql.split(" COMMENT ON VIEW ", 1)[0]


def test_the_view_is_0055_with_an_empty_key_turned_into_null():
    sql_0055, sql = _leer(MIGRACION_0055), _leer(MIGRACION)
    assert CLAVE_0055 in sql_0055

    assert _vista(sql) == _vista(sql_0055).replace(CLAVE_0055, CLAVE_0056)
    assert sql == f"{_vista(sql)} {_comentario(sql)} {PERMISOS} NOTIFY pgrst, 'reload schema';"


def test_the_comment_tells_the_empty_key_is_null():
    comentario = _comentario(_leer(MIGRACION))
    assert "NULL cuando no queda ningún eje" in comentario
    assert "0056" in comentario


def test_grants_select_to_service_role_only():
    sql = _leer(MIGRACION)
    assert "WITH (security_invoker = true)" in sql
    assert re.findall(r"\bGRANT\b[^;]*;", sql) == [f"GRANT SELECT ON {VISTA_NOMBRE} TO service_role;"]
    assert not re.search(r"\bTO\b[^;]*\b(anon|authenticated|PUBLIC)\b", sql)


def test_the_down_restores_0055_exactly():
    assert _leer(DOWN) == _leer(MIGRACION_0055)


def test_changes_no_table_and_no_data():
    for path in (MIGRACION, DOWN):
        sql = _leer(path).upper()
        for prohibido in ("ALTER TABLE", "CREATE TABLE", "DROP ", "INSERT ", "UPDATE ", "DELETE FROM",
                          "TRUNCATE", "POLICY", "SECURITY DEFINER", "CREATE FUNCTION", "MATERIALIZED"):
            assert prohibido not in sql, (path.name, prohibido)


CHEQUEO = REPO_ROOT / "supabase" / "checks" / "verificar_0055_0056_test.sql"


def test_the_check_script_runs_the_committed_migrations_in_order():
    # Review advisory R3-001 of 0056: the rerun/down round trip run on the test project is versioned and cannot
    # drift from the migrations it proves (0055 twice, its down, 0055, 0056 twice, its down, 0056).
    chequeo = _leer(CHEQUEO)
    u55, d55 = _leer(MIGRACION_0055), _leer(MIGRACIONES / "0055_v_formatos_sin_clasificar.down.sql")
    u56, d56 = _leer(MIGRACION), _leer(DOWN)
    posiciones, desde = [], 0
    for paso in (u55, d55, u55, u56, u56, d56, u56):
        desde = chequeo.index(paso, desde) + len(paso)
        posiciones.append(desde)
    assert posiciones == sorted(posiciones)
    assert chequeo.count("RAISE EXCEPTION") == 6
    assert "grnamollopxdlstcpxhc" in CHEQUEO.read_text(encoding="utf-8")


def test_the_schema_snapshot_shows_the_0056_view():
    snapshot, sql = _sentencias(SNAPSHOT.read_text(encoding="utf-8")), _leer(MIGRACION)
    assert _vista(sql) in snapshot
    assert _comentario(sql) in snapshot
    assert PERMISOS in snapshot
    assert CLAVE_0055 not in snapshot
