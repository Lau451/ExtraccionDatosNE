"""Structural guard of migration 0052 (odd comparativas-3-5-aislamiento T3, S6, S9): the format memory tables
keep only SELECT for authenticated and nothing for anon. 0051 granted SELECT but never revoked Supabase's default
privileges (L4: relacl authenticated=arwdDxtm, anon=arwdDxtm). service_role, policies and RLS are untouched.
Cheap: reads the SQL, never touches the database."""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRACIONES = REPO_ROOT / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "0052_memoria_formatos_grants.sql"
DOWN = MIGRACIONES / "0052_memoria_formatos_grants.down.sql"

TABLAS = ("formatos_documento", "formato_lecciones", "formato_ejemplos")


def _sentencias(path: Path) -> str:
    sin_comentarios = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8"))
    return re.sub(r"\s+", " ", sin_comentarios).strip()


def test_revokes_everything_from_anon_and_authenticated_then_grants_select_to_authenticated():
    sql = _sentencias(MIGRACION)
    assert sql == (
        "REVOKE ALL ON formatos_documento, formato_lecciones, formato_ejemplos FROM anon, authenticated; "
        "GRANT SELECT ON formatos_documento, formato_lecciones, formato_ejemplos TO authenticated; "
        "NOTIFY pgrst, 'reload schema';"
    )


def test_never_touches_service_role_policies_or_rls():
    for path in (MIGRACION, DOWN):
        sql = _sentencias(path)
        assert "service_role" not in sql, path.name
        for prohibido in ("POLICY", "ROW LEVEL SECURITY", "ALTER TABLE", "PUBLIC"):
            assert prohibido not in sql.upper(), (path.name, prohibido)
        tablas = set()
        for lista in re.findall(r"(?:REVOKE|GRANT) [\w, ]+? ON ([\w, ]+?) (?:FROM|TO) ", sql):
            tablas |= {t.strip() for t in lista.split(",")}
        assert tablas == set(TABLAS), path.name


def test_down_restores_the_default_privileges_the_live_database_had():
    # L4: before 0052 both roles held every privilege (arwdDxtm), which is GRANT ALL.
    sql = _sentencias(DOWN)
    assert sql == (
        "GRANT ALL ON formatos_documento, formato_lecciones, formato_ejemplos TO anon, authenticated; "
        "NOTIFY pgrst, 'reload schema';"
    )


def _roles(sentencias: str, palabra: str) -> set[str]:
    return {rol.strip() for rol in re.search(palabra + r" ([\w, ]+);", sentencias).group(1).split(",")}


def test_down_reverts_exactly_the_roles_up_revoked():
    # Verify of 3.5 T4: the down gives back privileges to the same roles the up took them from.
    assert _roles(_sentencias(MIGRACION), "FROM") == _roles(_sentencias(DOWN), "TO") == {"anon", "authenticated"}


def test_the_schema_snapshot_shows_the_0052_privileges():
    # Review R3-001 of 3.5: docs/schema/rls_final.sql must not drift from what 0052 does.
    snapshot = (REPO_ROOT / "docs" / "schema" / "rls_final.sql").read_text(encoding="utf-8")
    bloque = snapshot.split("-- 0052:", 1)[1].split("\n\n", 1)[0]
    en_snapshot = " ".join(" ".join(bloque.splitlines()[1:]).split())
    assert en_snapshot == _sentencias(MIGRACION).replace(" NOTIFY pgrst, 'reload schema';", "")

