"""Structural guard of migration 0051 (odd comparativas-3-1-memoria-tablas T1, S1-S7): the format memory
tables formatos_documento, formato_lecciones and formato_ejemplos (design.md:286-353, without embedding),
read by admins of the same tenant, written only by the backend, with every reference tied to the row's
droguería. Cheap: reads the SQL, never touches the database."""

import re
from pathlib import Path
from typing import get_args

from services.extraccion.comparativas_agente.modelos import ClaseDocumento, Hojas, Layout, MarcaEn

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRACIONES = REPO_ROOT / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "0051_memoria_formatos.sql"
DOWN = MIGRACIONES / "0051_memoria_formatos.down.sql"

TABLAS = {"formatos_documento": "fdoc", "formato_lecciones": "flec", "formato_ejemplos": "fej"}

CLASES = "('comparativa', 'acta_adjudicacion', 'listado_pedido', 'presupuestos_sueltos', 'otro')"
MARCAS = "('columna_propia', 'celda_del_precio', 'fila_aparte', 'no_informada', 'otro')"
HOJAS = "('una', 'varias_una_valida', 'varias_validas')"
LAYOUTS = "('proveedores_en_columnas', 'proveedores_en_filas', 'bloque_por_proveedor', 'mixto')"
EJES = "array['layout', 'clase_documento', 'marca_en', 'hojas']"


def _sentencias(path: Path) -> str:
    sin_comentarios = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8"))
    return re.sub(r"\s+", " ", sin_comentarios).strip()


def _create_table(tabla: str, items: list[str]) -> str:
    return f"CREATE TABLE IF NOT EXISTS {tabla} ( " + ", ".join(items) + " )"


def test_creates_formatos_documento_with_the_design_columns_and_no_embedding():
    sql = _sentencias(MIGRACION)
    items = [
        "id UUID PRIMARY KEY DEFAULT gen_random_uuid()",
        "drogueria_id UUID NOT NULL REFERENCES droguerias (id)",
        "doc_type TEXT NOT NULL",
        "nombre TEXT NOT NULL",
        "huella TEXT NOT NULL",
        "clase_documento TEXT NOT NULL",
        "marca_en TEXT NOT NULL",
        "hojas TEXT NOT NULL",
        "perfil JSONB NOT NULL",
        "descripcion TEXT NOT NULL",
        "usos INTEGER NOT NULL DEFAULT 0",
        "validadas_sin_cambios INTEGER NOT NULL DEFAULT 0",
        "activo BOOLEAN NOT NULL DEFAULT TRUE",
        "created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
        "updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
        "CONSTRAINT uq_fdoc_huella UNIQUE (drogueria_id, doc_type, huella)",
        "CONSTRAINT uq_fdoc_id_drog UNIQUE (id, drogueria_id)",
        f"CONSTRAINT ck_fdoc_clase CHECK (clase_documento IN {CLASES})",
        f"CONSTRAINT ck_fdoc_marca_en CHECK (marca_en IN {MARCAS})",
        f"CONSTRAINT ck_fdoc_hojas CHECK (hojas IN {HOJAS})",
    ]
    assert _create_table("formatos_documento", items) in sql
    assert "embedding" not in sql.lower()


def test_creates_formato_lecciones_with_doc_type_scope_version_and_validity():
    sql = _sentencias(MIGRACION)
    tipo_ejes = (
        "CONSTRAINT ck_flec_tipo_ejes CHECK (tipo_ejes IS NULL OR (jsonb_typeof(tipo_ejes) = 'object' "
        f"AND tipo_ejes ?& {EJES} AND tipo_ejes - {EJES} = '{{}}'::jsonb "
        f"AND COALESCE(tipo_ejes->>'layout', '') IN {LAYOUTS} "
        f"AND COALESCE(tipo_ejes->>'clase_documento', '') IN {CLASES} "
        f"AND COALESCE(tipo_ejes->>'marca_en', '') IN {MARCAS} "
        f"AND COALESCE(tipo_ejes->>'hojas', '') IN {HOJAS}))"
    )
    items = [
        "id UUID PRIMARY KEY DEFAULT gen_random_uuid()",
        "drogueria_id UUID NOT NULL REFERENCES droguerias (id)",
        "doc_type TEXT NOT NULL DEFAULT 'comparativa'",
        "ambito TEXT NOT NULL CHECK (ambito IN ('cliente', 'formato', 'tipo'))",
        "cliente_id UUID NULL",
        "formato_id UUID NULL",
        "tipo_ejes JSONB NULL",
        "instruccion TEXT NOT NULL",
        "problema TEXT NOT NULL",
        "clase_error TEXT NULL",
        "contenido_hash TEXT NOT NULL",
        "version INTEGER NOT NULL DEFAULT 1",
        "reemplaza_a UUID NULL",
        "estado TEXT NOT NULL DEFAULT 'candidata' "
        "CHECK (estado IN ('candidata', 'validada', 'rechazada', 'retirada'))",
        "origen_correccion_id UUID NULL",
        "aprobada_por UUID NULL",
        "aprobada_at TIMESTAMPTZ NULL",
        "vigente_desde TIMESTAMPTZ NULL",
        "retirada_en TIMESTAMPTZ NULL",
        "usos INTEGER NOT NULL DEFAULT 0",
        "usos_sin_correccion INTEGER NOT NULL DEFAULT 0",
        "usos_con_correccion INTEGER NOT NULL DEFAULT 0",
        "created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
        "CONSTRAINT ck_flec_ambito CHECK ((ambito = 'cliente' AND cliente_id IS NOT NULL) "
        "OR (ambito = 'formato' AND formato_id IS NOT NULL) OR (ambito = 'tipo' AND tipo_ejes IS NOT NULL))",
        tipo_ejes,
        "CONSTRAINT uq_flec_contenido UNIQUE (drogueria_id, ambito, contenido_hash, version)",
        "CONSTRAINT uq_flec_id_drog UNIQUE (id, drogueria_id)",
        "CONSTRAINT fk_flec_cli FOREIGN KEY (cliente_id, drogueria_id) REFERENCES clientes (id, drogueria_id)",
        "CONSTRAINT fk_flec_fdoc FOREIGN KEY (formato_id, drogueria_id) "
        "REFERENCES formatos_documento (id, drogueria_id)",
        "CONSTRAINT fk_flec_reemplaza FOREIGN KEY (reemplaza_a, drogueria_id) "
        "REFERENCES formato_lecciones (id, drogueria_id)",
        "CONSTRAINT fk_flec_origen FOREIGN KEY (origen_correccion_id, drogueria_id) "
        "REFERENCES extraccion_correcciones (id, drogueria_id) ON DELETE SET NULL (origen_correccion_id)",
    ]
    assert _create_table("formato_lecciones", items) in sql


def test_creates_formato_ejemplos_cascading_with_its_format_in_the_same_tenant():
    sql = _sentencias(MIGRACION)
    items = [
        "id UUID PRIMARY KEY DEFAULT gen_random_uuid()",
        "drogueria_id UUID NOT NULL REFERENCES droguerias (id)",
        "formato_id UUID NOT NULL",
        "fragmento_entrada TEXT NOT NULL",
        "salida_esperada JSONB NOT NULL",
        "version_reglas TEXT NOT NULL",
        "aprobado_por UUID NULL",
        "created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
        "CONSTRAINT fk_fej_fdoc FOREIGN KEY (formato_id, drogueria_id) "
        "REFERENCES formatos_documento (id, drogueria_id) ON DELETE CASCADE",
    ]
    assert _create_table("formato_ejemplos", items) in sql


def _valores(sql: str, patron: str) -> tuple[str, ...]:
    encontrado = re.search(patron, sql)
    assert encontrado, patron
    return tuple(re.findall(r"'([^']*)'", encontrado.group(1)))


def test_the_check_value_lists_are_the_code_literals():
    sql = _sentencias(MIGRACION)
    assert _valores(sql, r"CHECK \(clase_documento IN \(([^)]*)\)\)") == get_args(ClaseDocumento)
    assert _valores(sql, r"CHECK \(marca_en IN \(([^)]*)\)\)") == get_args(MarcaEn)
    assert _valores(sql, r"CHECK \(hojas IN \(([^)]*)\)\)") == get_args(Hojas)
    assert _valores(sql, r"'layout', ''\) IN \(([^)]*)\)") == get_args(Layout)
    assert _valores(sql, r"'clase_documento', ''\) IN \(([^)]*)\)") == get_args(ClaseDocumento)
    assert _valores(sql, r"'marca_en', ''\) IN \(([^)]*)\)") == get_args(MarcaEn)
    assert _valores(sql, r"'hojas', ''\) IN \(([^)]*)\)") == get_args(Hojas)


def test_admins_of_the_same_tenant_read_and_nobody_writes_from_the_client():
    sql = _sentencias(MIGRACION)
    for tabla, prefijo in TABLAS.items():
        assert f"ALTER TABLE {tabla} ENABLE ROW LEVEL SECURITY" in sql
        assert f"DROP POLICY IF EXISTS {prefijo}_sel ON {tabla}" in sql
        assert (f"CREATE POLICY {prefijo}_sel ON {tabla} FOR SELECT USING ((select get_rol()) IN "
                "('superadmin','admin') AND (select mismo_tenant(drogueria_id)))") in sql
        assert f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tabla} TO service_role" in sql
        assert f"GRANT SELECT ON {tabla} TO authenticated" in sql
    assert sql.count("CREATE POLICY") == 3
    assert sql.count("GRANT ") == 6
    assert sql.endswith("NOTIFY pgrst, 'reload schema';")


def test_indexes_the_lesson_retrieval_and_the_foreign_keys():
    sql = _sentencias(MIGRACION)
    indices = [
        "CREATE INDEX IF NOT EXISTS idx_flec_vigentes ON formato_lecciones "
        "(drogueria_id, doc_type, ambito, estado) WHERE retirada_en IS NULL",
        "CREATE INDEX IF NOT EXISTS idx_flec_cli ON formato_lecciones (cliente_id) WHERE cliente_id IS NOT NULL",
        "CREATE INDEX IF NOT EXISTS idx_flec_fdoc ON formato_lecciones (formato_id) WHERE formato_id IS NOT NULL",
        # Review R3-origen-fk-unindexed: deleting a correction or a lesson does not scan formato_lecciones.
        "CREATE INDEX IF NOT EXISTS idx_flec_origen ON formato_lecciones (origen_correccion_id) "
        "WHERE origen_correccion_id IS NOT NULL",
        "CREATE INDEX IF NOT EXISTS idx_flec_reemplaza ON formato_lecciones (reemplaza_a) WHERE reemplaza_a IS NOT NULL",
        "CREATE INDEX IF NOT EXISTS idx_fej_fdoc ON formato_ejemplos (formato_id)",
    ]
    for indice in indices:
        assert indice in sql, indice
    assert sql.count("CREATE INDEX") == len(indices)


def test_ties_the_existing_format_columns_to_formatos_documento_in_the_same_tenant():
    sql = _sentencias(MIGRACION)
    assert ("ALTER TABLE processing_sessions DROP CONSTRAINT IF EXISTS fk_ps_fdoc; "
            "ALTER TABLE processing_sessions ADD CONSTRAINT fk_ps_fdoc FOREIGN KEY "
            "(formato_documento_id, drogueria_id) REFERENCES formatos_documento (id, drogueria_id) "
            "ON DELETE SET NULL (formato_documento_id);") in sql
    assert ("ALTER TABLE extraccion_correcciones DROP CONSTRAINT IF EXISTS fk_ecorr_fdoc; "
            "ALTER TABLE extraccion_correcciones ADD CONSTRAINT fk_ecorr_fdoc FOREIGN KEY "
            "(formato_id, drogueria_id) REFERENCES formatos_documento (id, drogueria_id) "
            "ON DELETE SET NULL (formato_id);") in sql


def test_the_origin_correction_is_unique_per_tenant_before_the_lessons_reference_it():
    # User 2026-12-12 (verify warning 1): a lesson cannot point to another droguería's correction.
    sql = _sentencias(MIGRACION)
    # Added only when missing (review R3-rerun-uq-ecorr): on a rerun fk_flec_origen depends on it, so a DROP fails.
    unica = ("DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_ecorr_id_drog' "
             "AND conrelid = 'extraccion_correcciones'::regclass) THEN "
             "ALTER TABLE extraccion_correcciones ADD CONSTRAINT uq_ecorr_id_drog UNIQUE (id, drogueria_id); "
             "END IF; END $$;")
    assert unica in sql
    assert sql.index(unica) < sql.index("CREATE TABLE IF NOT EXISTS formato_lecciones")


def test_touches_no_other_table():
    sql = _sentencias(MIGRACION)
    alteradas = set(re.findall(r"ALTER TABLE (\w+)", sql))
    assert alteradas == set(TABLAS) | {"processing_sessions", "extraccion_correcciones"}
    assert set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", sql)) == set(TABLAS)
    assert set(re.findall(r"CREATE INDEX IF NOT EXISTS \w+ ON (\w+)", sql)) == {
        "formato_lecciones", "formato_ejemplos"}
    for prohibido in ("DROP TABLE", "DROP COLUMN", "ADD COLUMN", "UPDATE ", "DELETE FROM", "TRUNCATE"):
        assert prohibido not in sql.upper(), prohibido


def test_down_drops_what_0051_adds_in_dependency_order():
    sql = _sentencias(DOWN)
    assert sql == (
        "ALTER TABLE processing_sessions DROP CONSTRAINT IF EXISTS fk_ps_fdoc; "
        "ALTER TABLE extraccion_correcciones DROP CONSTRAINT IF EXISTS fk_ecorr_fdoc; "
        "DROP TABLE IF EXISTS formato_ejemplos; "
        "DROP TABLE IF EXISTS formato_lecciones; "
        "DROP TABLE IF EXISTS formatos_documento; "
        "ALTER TABLE extraccion_correcciones DROP CONSTRAINT IF EXISTS uq_ecorr_id_drog; "
        "NOTIFY pgrst, 'reload schema';"
    )
