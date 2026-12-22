"""Structural guard of migration 0058 (odd/tasks/comparativas-3-9b-aviso-formatos.md T5, S7; verifier advisory 3):
the delivery lease of a formato_sin_clasificar notice is taken with the database clock, so app instances with
different clocks cannot shift the 10-minute window. Cheap: reads the SQL, never touches the database."""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRACIONES = REPO_ROOT / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "0058_turno_aviso_reloj_bd.sql"
DOWN = MIGRACIONES / "0058_turno_aviso_reloj_bd.down.sql"
SNAPSHOT = REPO_ROOT / "docs" / "schema" / "extractor_final.sql"
FIRMA = "public.tomar_turno_aviso_formato(UUID, INTEGER)"


def _sentencias(texto: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"--[^\n]*", "", texto)).strip()


def _leer(path: Path) -> str:
    return _sentencias(path.read_text(encoding="utf-8"))


def _funcion(sql: str) -> str:
    return sql.split("CREATE OR REPLACE FUNCTION public.tomar_turno_aviso_formato(", 1)[1].split("$$;", 1)[0]


def test_the_lease_is_taken_with_the_database_clock():
    funcion = _funcion(_leer(MIGRACION))
    assert funcion.lstrip().startswith(
        "p_aviso_id UUID, p_plazo_segundos INTEGER ) RETURNS BOOLEAN LANGUAGE sql VOLATILE SECURITY INVOKER "
        "SET search_path = '' AS $$"
    )
    assert "SET notificando_desde = pg_catalog.now()" in funcion
    assert "a.id = p_aviso_id AND a.notificado_at IS NULL" in funcion
    assert ("(a.notificando_desde IS NULL OR a.notificando_desde < pg_catalog.now() "
            "- pg_catalog.make_interval(secs => p_plazo_segundos))") in funcion
    assert "a.estado = 'abierto'" in funcion


def test_execute_only_for_service_role_and_no_table_change():
    sql = _leer(MIGRACION)
    assert re.findall(r"\b(?:GRANT|REVOKE) [^;]*;", sql) == [
        f"REVOKE EXECUTE ON FUNCTION {FIRMA} FROM PUBLIC, anon, authenticated;",
        f"GRANT EXECUTE ON FUNCTION {FIRMA} TO service_role;",
    ]
    for prohibido in ("ALTER TABLE", "CREATE TABLE", "DROP TABLE", "POLICY", "SECURITY DEFINER", "INSERT INTO"):
        assert prohibido not in sql.upper()
    assert not re.search(r"AS \$(?!\$)|(?<!\$)\$;", sql)
    assert sql.endswith("NOTIFY pgrst, 'reload schema';")


def test_the_down_drops_only_the_function():
    assert _leer(DOWN) == f"DROP FUNCTION IF EXISTS {FIRMA}; NOTIFY pgrst, 'reload schema';"


def test_the_schema_snapshot_shows_the_function():
    snapshot, sql = _sentencias(SNAPSHOT.read_text(encoding="utf-8")), _leer(MIGRACION)
    assert _funcion(sql) in snapshot
    assert f"GRANT EXECUTE ON FUNCTION {FIRMA} TO service_role;" in snapshot
