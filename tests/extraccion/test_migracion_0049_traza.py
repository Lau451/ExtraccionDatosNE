"""Structural guard of migration 0049 (comparativas-agente-formatos, task 2.4):
processing_sessions gains traza JSONB NULL and formato_documento_id UUID NULL, both
additive and without a foreign key (formatos_documento is created in stage 3). Cheap:
reads the SQL, never touches the database."""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRACIONES = REPO_ROOT / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "0049_processing_sessions_traza.sql"
DOWN = MIGRACIONES / "0049_processing_sessions_traza.down.sql"


def _sentencias(path: Path) -> str:
    sin_comentarios = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8"))
    return re.sub(r"\s+", " ", sin_comentarios).strip()


def test_adds_both_nullable_columns_idempotently():
    sql = _sentencias(MIGRACION)
    assert "ALTER TABLE processing_sessions ADD COLUMN IF NOT EXISTS traza JSONB NULL" in sql
    assert "ALTER TABLE processing_sessions ADD COLUMN IF NOT EXISTS formato_documento_id UUID NULL" in sql


def test_is_additive_only():
    sql = _sentencias(MIGRACION).upper()
    for prohibido in ("DROP ", "UPDATE ", "DELETE ", "REFERENCES", "NOT NULL", "POLICY", "DEFAULT"):
        assert prohibido not in sql, prohibido


def test_documents_both_columns():
    sql = _sentencias(MIGRACION)
    assert "COMMENT ON COLUMN processing_sessions.traza IS" in sql
    assert "COMMENT ON COLUMN processing_sessions.formato_documento_id IS" in sql


def test_only_the_four_expected_statements():
    sentencias = [s.strip() for s in _sentencias(MIGRACION).split(";") if s.strip()]
    assert len(sentencias) == 4, sentencias
    assert all(
        s.startswith(("ALTER TABLE processing_sessions ADD COLUMN IF NOT EXISTS", "COMMENT ON COLUMN processing_sessions."))
        for s in sentencias
    )


def test_down_drops_exactly_the_two_columns():
    down = _sentencias(DOWN)
    assert "ALTER TABLE processing_sessions DROP COLUMN IF EXISTS traza" in down
    assert "ALTER TABLE processing_sessions DROP COLUMN IF EXISTS formato_documento_id" in down
    assert down.upper().count("DROP ") == 2
