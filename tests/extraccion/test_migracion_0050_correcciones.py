"""Structural guard of migration 0050 (odd comparativas-etapa-3a-correcciones T1, S1-S2):
extraccion_correcciones with the design columns (design.md:348-361), read by admins of the same
tenant, written only by the backend. Cheap: reads the SQL, never touches the database."""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRACIONES = REPO_ROOT / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "0050_extraccion_correcciones.sql"
DOWN = MIGRACIONES / "0050_extraccion_correcciones.down.sql"


def _sentencias(path: Path) -> str:
    sin_comentarios = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8"))
    return re.sub(r"\s+", " ", sin_comentarios).strip()


def test_creates_the_table_with_the_design_columns():
    sql = _sentencias(MIGRACION)
    columnas = [
        "id UUID PRIMARY KEY DEFAULT gen_random_uuid()",
        "drogueria_id UUID NOT NULL REFERENCES droguerias (id)",
        "extraction_id UUID NOT NULL REFERENCES extraction_results (id) ON DELETE CASCADE",
        "formato_id UUID NULL",
        "filas_agregadas JSONB NOT NULL DEFAULT '[]'",
        "filas_eliminadas JSONB NOT NULL DEFAULT '[]'",
        "filas_modificadas JSONB NOT NULL DEFAULT '[]'",
        "clases_error TEXT[] NOT NULL DEFAULT '{}'",
        "sin_cambios BOOLEAN NOT NULL",
        "procesada BOOLEAN NOT NULL DEFAULT FALSE",
        "validado_por UUID NOT NULL",
        "created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
    ]
    assert "CREATE TABLE IF NOT EXISTS extraccion_correcciones ( " + ", ".join(columnas) + " )" in sql


def test_admins_of_the_same_tenant_read_and_nobody_writes_from_the_client():
    sql = _sentencias(MIGRACION)
    assert "ALTER TABLE extraccion_correcciones ENABLE ROW LEVEL SECURITY" in sql
    assert ("CREATE POLICY ecorr_sel ON extraccion_correcciones FOR SELECT USING ((select get_rol()) IN "
            "('superadmin','admin') AND (select mismo_tenant(drogueria_id)))") in sql
    assert sql.count("CREATE POLICY") == 1
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON extraccion_correcciones TO service_role" in sql
    assert "GRANT SELECT ON extraccion_correcciones TO authenticated" in sql
    assert "NOTIFY pgrst, 'reload schema'" in sql


def test_indexes_the_lookups_by_extraction_and_by_tenant():
    sql = _sentencias(MIGRACION)
    assert "CREATE INDEX IF NOT EXISTS idx_ecorr_extraction ON extraccion_correcciones (extraction_id)" in sql
    assert ("CREATE INDEX IF NOT EXISTS idx_ecorr_drogueria ON extraccion_correcciones "
            "(drogueria_id, created_at DESC)") in sql


def test_touches_no_other_table():
    sql = _sentencias(MIGRACION).upper()
    for prohibido in ("ALTER TABLE EXTRACTION_RESULTS", "DROP TABLE", "UPDATE ", "DELETE FROM"):
        assert prohibido not in sql, prohibido


def test_down_drops_only_the_new_table():
    sql = _sentencias(DOWN)
    assert sql == "DROP TABLE IF EXISTS extraccion_correcciones; NOTIFY pgrst, 'reload schema';"
