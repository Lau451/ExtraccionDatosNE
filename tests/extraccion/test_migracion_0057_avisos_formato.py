"""Structural guard of migration 0057 (odd/tasks/comparativas-3-9b-aviso-formatos.md T1, S1-S3, S6): the table
formatos_sin_clasificar_avisos (one open notice per pattern with a counter, RLS by droguería, writes only by
service_role), the function registrar_aviso_formato (serialized per droguería; an open notice sharing a huella, a
clave_ejes or a session absorbs the pattern) and the notification type formato_sin_clasificar in ck_notif_tipo and in
TipoNotificacion. Cheap: reads the SQL and the Literal, never touches the database."""

import re
import typing
from pathlib import Path

from services.presupuestacion.notificaciones.models import TipoNotificacion

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRACIONES = REPO_ROOT / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "0057_avisos_formato.sql"
DOWN = MIGRACIONES / "0057_avisos_formato.down.sql"
SNAPSHOT = REPO_ROOT / "docs" / "schema" / "extractor_final.sql"

TABLA = "public.formatos_sin_clasificar_avisos"
FIRMA = "public.registrar_aviso_formato(UUID, TEXT[], TEXT[], UUID[], TIMESTAMPTZ, TIMESTAMPTZ, INTEGER)"
FIRMA_SIN_AVISO = "public.sesiones_sin_aviso(UUID, TIMESTAMPTZ)"
TIPOS_PREVIOS = [
    "oc_creada", "evento_vencido", "evento_asignado", "ia_completada", "error_automatizacion",
    "comparativa_disponible", "presupuesto_aprobado", "presupuesto_pendiente", "proceso_por_vencer",
    "entrega_atrasada", "precio_por_vencer", "sistema", "otro", "pcp_cerrada",
]
TIPO = "formato_sin_clasificar"


def _sentencias(texto: str) -> str:
    sin_comentarios = re.sub(r"--[^\n]*", "", texto)
    return re.sub(r"\s+", " ", sin_comentarios).strip()


def _leer(path: Path) -> str:
    return _sentencias(path.read_text(encoding="utf-8"))


def _tabla(sql: str) -> str:
    return sql.split(f"CREATE TABLE IF NOT EXISTS {TABLA} (", 1)[1].split(");", 1)[0]


def _funcion(sql: str, nombre: str = "registrar_aviso_formato") -> str:
    return sql.split(f"CREATE OR REPLACE FUNCTION public.{nombre}(", 1)[1].split("$$;", 1)[0]


def _tipos_del_check(sql: str) -> list[str]:
    check = sql.split("ADD CONSTRAINT ck_notif_tipo CHECK (tipo IN (", 1)[1].split("))", 1)[0]
    return re.findall(r"'([a-z_]+)'", check)


def test_the_table_has_drogueria_state_keys_sessions_and_counter():
    tabla = _tabla(_leer(MIGRACION))
    for columna in (
        "drogueria_id UUID NOT NULL REFERENCES public.droguerias (id)",
        "estado TEXT NOT NULL DEFAULT 'abierto'",
        "huellas TEXT[] NOT NULL DEFAULT '{}'",
        "claves_ejes TEXT[] NOT NULL DEFAULT '{}'",
        "sesiones UUID[] NOT NULL",
        "contador INTEGER NOT NULL",
        "primera_sesion_at TIMESTAMPTZ NOT NULL",
        "ultima_sesion_at TIMESTAMPTZ NOT NULL",
        "cerrado_at TIMESTAMPTZ NULL",
        "cerrado_por UUID NULL",
        "notificado_at TIMESTAMPTZ NULL",
        "notificando_desde TIMESTAMPTZ NULL",
        "fusionado_en UUID NULL REFERENCES public.formatos_sin_clasificar_avisos (id)",
    ):
        assert columna in tabla, columna
    assert "CHECK (estado IN ('abierto', 'cerrado', 'fusionado'))" in tabla
    assert "CHECK (contador = cardinality(sesiones) AND contador > 0)" in tabla
    assert "CHECK ((estado = 'cerrado') = (cerrado_at IS NOT NULL))" in tabla
    assert "CHECK ((estado = 'fusionado') = (fusionado_en IS NOT NULL))" in tabla
    # Review R3-002 of 0057: no NULL key or session is ever stored (a NULL session would inflate contador).
    assert ("CHECK (array_position(huellas, NULL) IS NULL AND array_position(claves_ejes, NULL) IS NULL "
            "AND array_position(sesiones, NULL) IS NULL)") in tabla


def test_rls_reads_by_drogueria_and_only_service_role_writes():
    # S6, risk item 2: admins and superadmin of the same droguería read; no write policy (deny by default); the
    # project's default privileges are revoked first, anon gets nothing.
    sql = _leer(MIGRACION)
    assert f"ALTER TABLE {TABLA} ENABLE ROW LEVEL SECURITY;" in sql
    assert re.findall(rf"CREATE POLICY \w+ ON {re.escape(TABLA)}[^;]*;", sql) == [
        f"CREATE POLICY fsca_sel ON {TABLA} FOR SELECT USING ((select get_rol()) IN ('superadmin','admin') "
        "AND (select mismo_tenant(drogueria_id)));"
    ]
    assert f"REVOKE ALL ON {TABLA} FROM PUBLIC, anon, authenticated;" in sql
    assert re.findall(rf"GRANT [^;]* ON {re.escape(TABLA)} [^;]*;", sql) == [
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON {TABLA} TO service_role;",
        f"GRANT SELECT ON {TABLA} TO authenticated;",
    ]
    assert sql.index("REVOKE ALL ON " + TABLA) < sql.index("GRANT SELECT, INSERT")


def test_the_function_is_serialized_per_drogueria_and_absorbs_into_an_open_notice():
    # S2, S3, risk item 4: two validations of one droguería must not open two notices for one pattern.
    funcion = _funcion(_leer(MIGRACION))
    assert "SECURITY INVOKER" in funcion
    assert "SET search_path = ''" in funcion
    assert "#variable_conflict use_column" in funcion
    bloqueo = funcion.index("pg_catalog.pg_advisory_xact_lock(")
    assert "p_drogueria_id" in funcion[bloqueo:bloqueo + 140]
    assert bloqueo < funcion.index("FROM public.formatos_sin_clasificar_avisos")
    busqueda = funcion.split("FROM public.formatos_sin_clasificar_avisos a", 1)[1].split("FOR UPDATE", 1)[0]
    assert "a.drogueria_id = p_drogueria_id" in busqueda
    assert "a.estado = 'abierto'" in busqueda
    assert "a.huellas && v_huellas OR a.claves_ejes && v_claves OR a.sesiones && v_sesiones" in busqueda
    assert "ORDER BY a.created_at, a.id" in busqueda


def test_the_function_drops_null_entries_and_merges_every_open_notice_it_bridges():
    # Review R3-002 and R3-001 of 0057: NULL entries are filtered before matching; a pattern that bridges two open
    # notices folds the newer ones into the oldest, which keeps every key and session.
    funcion = _funcion(_leer(MIGRACION))
    for parametro in ("p_huellas", "p_claves_ejes", "p_sesiones"):
        assert f"FROM pg_catalog.unnest({parametro}) x WHERE x IS NOT NULL" in funcion, parametro
    assert "RAISE EXCEPTION" in funcion.split("v_sesiones IS NULL", 1)[1][:80]
    assert "SET estado = 'fusionado', fusionado_en = v_id" in funcion
    assert "WHERE a.id = ANY (v_ids[2:])" in funcion


def test_the_function_reports_whether_the_notice_still_needs_notifying():
    # Review R4-002 of 0057: creado is one-shot; notificado lets the detector retry a notice never delivered.
    funcion = _funcion(_leer(MIGRACION))
    assert funcion.lstrip().startswith(
        "p_drogueria_id UUID, p_huellas TEXT[], p_claves_ejes TEXT[], p_sesiones UUID[], "
        "p_primera_sesion_at TIMESTAMPTZ, p_ultima_sesion_at TIMESTAMPTZ, p_minimo INTEGER ) "
        "RETURNS TABLE (aviso_id UUID, creado BOOLEAN, contador INTEGER, notificado BOOLEAN)"
    )


def test_a_pattern_below_the_minimum_only_joins_an_open_notice():
    # Review R3-002 of the detector: a new session of an open notice's pattern is absorbed even when the window
    # holds fewer than p_minimo of its sessions; a new notice still needs p_minimo sessions. Decided under the lock.
    funcion = _funcion(_leer(MIGRACION))
    condicion = funcion.split("IF v_ids IS NULL THEN", 1)[1]
    assert condicion.lstrip().startswith(
        "IF pg_catalog.cardinality(v_sesiones) < p_minimo THEN RETURN; END IF; INSERT INTO"
    )


def test_sesiones_sin_aviso_reads_only_sessions_outside_every_notice():
    # Review R4-003 / R4-005 of the detector: the database filters the sessions already in a notice of the
    # droguería (any state), so a validation transfers only new sessions; a GIN index serves the containment.
    sql = _leer(MIGRACION)
    funcion = _funcion(sql, "sesiones_sin_aviso")
    assert "RETURNS TABLE (session_id UUID, created_at TIMESTAMPTZ, huella TEXT, clave_ejes JSONB)" in funcion
    assert "LANGUAGE sql STABLE SECURITY INVOKER SET search_path = ''" in funcion
    assert "FROM public.v_formatos_sin_clasificar v" in funcion
    assert "v.drogueria_id = p_drogueria_id AND v.created_at >= p_desde" in funcion
    assert ("NOT EXISTS ( SELECT 1 FROM public.formatos_sin_clasificar_avisos a "
            "WHERE a.drogueria_id = p_drogueria_id AND a.sesiones @> ARRAY[v.session_id] )") in funcion
    assert "ORDER BY v.created_at, v.session_id" in funcion
    assert ("CREATE INDEX IF NOT EXISTS ix_fsca_sesiones ON public.formatos_sin_clasificar_avisos "
            "USING gin (sesiones);") in sql


def test_execute_only_for_service_role():
    sql = _leer(MIGRACION)
    assert re.findall(r"\b(?:GRANT|REVOKE) EXECUTE[^;]*;", sql) == [
        f"REVOKE EXECUTE ON FUNCTION {FIRMA} FROM PUBLIC, anon, authenticated;",
        f"GRANT EXECUTE ON FUNCTION {FIRMA} TO service_role;",
        f"REVOKE EXECUTE ON FUNCTION {FIRMA_SIN_AVISO} FROM PUBLIC, anon, authenticated;",
        f"GRANT EXECUTE ON FUNCTION {FIRMA_SIN_AVISO} TO service_role;",
    ]


def test_the_notification_type_is_added_in_the_check_and_in_the_literal():
    # S1: a value only in the Literal passes FastAPI and fails in Postgres with 23514 (0013).
    sql = _leer(MIGRACION)
    assert "ALTER TABLE public.notificaciones DROP CONSTRAINT IF EXISTS ck_notif_tipo;" in sql
    assert _tipos_del_check(sql) == TIPOS_PREVIOS + [TIPO]
    assert list(typing.get_args(TipoNotificacion)) == TIPOS_PREVIOS + [TIPO]


def test_every_function_body_is_dollar_quoted_with_two_dollars():
    # Review R3-001/R4-001 of 6623b7c: a lone `$` is a syntax error (42601 applying 0057 on test).
    for texto in (_leer(MIGRACION), _sentencias(SNAPSHOT.read_text(encoding="utf-8"))):
        assert not re.search(r"AS \$(?!\$)|(?<!\$)\$;", texto)
    assert _leer(MIGRACION).count("AS $$") == _leer(MIGRACION).count("$$;") == 2


def test_rerunnable():
    sql = _leer(MIGRACION)
    assert f"CREATE TABLE IF NOT EXISTS {TABLA} (" in sql
    assert "CREATE INDEX IF NOT EXISTS" in sql
    assert f"DROP POLICY IF EXISTS fsca_sel ON {TABLA};" in sql
    assert "CREATE OR REPLACE FUNCTION public.registrar_aviso_formato(" in sql
    assert "CREATE OR REPLACE FUNCTION public.sesiones_sin_aviso(" in sql
    assert sql.endswith("NOTIFY pgrst, 'reload schema';")


def test_the_down_drops_both_and_restores_the_previous_check():
    down = _leer(DOWN)
    assert f"DROP FUNCTION IF EXISTS {FIRMA};" in down
    assert f"DROP FUNCTION IF EXISTS {FIRMA_SIN_AVISO};" in down
    assert f"DROP TABLE IF EXISTS {TABLA};" in down
    assert _tipos_del_check(down) == TIPOS_PREVIOS
    assert "DELETE" not in down.upper()


def test_the_down_restores_the_check_before_dropping_anything():
    # Review R4-001 of 0057: the step that fails while formato_sin_clasificar notifications exist runs first, so a
    # statement-by-statement run cannot leave the notices dropped and notificaciones without its CHECK.
    down = _leer(DOWN)
    assert down.index("ADD CONSTRAINT ck_notif_tipo") < down.index("DROP FUNCTION") < down.index("DROP TABLE")


def test_the_schema_snapshot_shows_the_table_the_function_and_the_type():
    snapshot, sql = _sentencias(SNAPSHOT.read_text(encoding="utf-8")), _leer(MIGRACION)
    assert _tabla(sql) in snapshot
    assert _funcion(sql) in snapshot
    assert _funcion(sql, "sesiones_sin_aviso") in snapshot
    assert f"GRANT EXECUTE ON FUNCTION {FIRMA} TO service_role;" in snapshot
    notificaciones = snapshot.split("CREATE TABLE notificaciones (", 1)[1].split(");", 1)[0]
    assert re.findall(r"'([a-z_]+)'", notificaciones.split("ck_notif_tipo", 1)[1].split("))", 1)[0]) == (
        TIPOS_PREVIOS + [TIPO]
    )
