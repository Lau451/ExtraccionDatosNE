"""Task 3.5 (odd/tasks/comparativas-3-5-aislamiento.md, S5-S8): isolation of the format memory (migration 0051
tables formatos_documento, formato_lecciones, formato_ejemplos) against the Supabase test project.

Production reads use service_role (RLS bypassed), so memoria.py filters every query by drogueria_id; these tests
prove the database layer on its own: RLS lets an admin of A read only A's rows, authenticated users cannot write,
and the composite foreign keys reject a row of B pointing at A's format. Every test creates its own droguerías,
users and rows and removes them afterwards (S8)."""

from __future__ import annotations

import secrets
import uuid

import pytest
from postgrest.exceptions import APIError

pytestmark = pytest.mark.integration

_TABLAS = ("formatos_documento", "formato_lecciones", "formato_ejemplos")


def _crear_drogueria(service_client, nombre: str) -> dict:
    return service_client.table("droguerias").insert(
        {
            "nombre": nombre,
            "razon_social": f"{nombre} SA",
            "cuit": f"20-{secrets.randbelow(99_999_999):08d}-9",
            "ciudad": "Rosario",
            "provincia": "Santa Fe",
            "contacto_email": f"aislamiento-rls-{uuid.uuid4()}@seed.local",
            "contacto_telefono": "0000000000",
        }
    ).execute().data[0]


def _sembrar_memoria(service_client, drogueria_id: str, marca: str) -> dict[str, str]:
    """One format, one formato-level lesson and one example of a droguería; returns their ids by table."""
    formato = service_client.table("formatos_documento").insert(
        {
            "drogueria_id": drogueria_id,
            "doc_type": "comparativa",
            "nombre": f"Formato {marca}",
            "huella": f"aislamiento-rls-{marca}-{uuid.uuid4().hex}",
            "clase_documento": "comparativa",
            "marca_en": "columna_propia",
            "hojas": "una",
            "perfil": {"layout": "proveedores_en_columnas"},
            "descripcion": f"descripción {marca}",
        }
    ).execute().data[0]
    leccion = service_client.table("formato_lecciones").insert(
        {
            "drogueria_id": drogueria_id,
            "ambito": "formato",
            "formato_id": formato["id"],
            "instruccion": f"instrucción {marca}",
            "problema": "p",
            "contenido_hash": f"aislamiento-rls-{marca}-{uuid.uuid4().hex}",
            "estado": "validada",
        }
    ).execute().data[0]
    ejemplo = service_client.table("formato_ejemplos").insert(
        {
            "drogueria_id": drogueria_id,
            "formato_id": formato["id"],
            "fragmento_entrada": f"fragmento {marca}",
            "salida_esperada": {"r": marca},
            "version_reglas": "V-test",
        }
    ).execute().data[0]
    return {"formatos_documento": formato["id"], "formato_lecciones": leccion["id"],
            "formato_ejemplos": ejemplo["id"]}


def _borrar_memoria(service_client, drogueria_id: str) -> None:
    # Only droguerías created by these tests: every row there is ours. Lessons and examples first (the lesson
    # foreign key to the format has no CASCADE).
    for tabla in ("formato_lecciones", "formato_ejemplos", "formatos_documento"):
        service_client.table(tabla).delete().eq("drogueria_id", drogueria_id).execute()


def _filas(service_client, drogueria_id: str) -> dict[str, list[dict]]:
    return {
        tabla: sorted(
            service_client.table(tabla).select("*").eq("drogueria_id", drogueria_id).execute().data,
            key=lambda f: f["id"],
        )
        for tabla in _TABLAS
    }


@pytest.fixture
def dos_droguerias(service_client, seed_drogueria, crear_usuario_autenticado):
    """A (seed_drogueria) and B (created here) with memory rows in the 3 tables, plus an authenticated admin of A.

    Argument order matters for teardown: this fixture tears down first (memory rows and B), then the users of
    crear_usuario_autenticado, then seed_drogueria (A)."""
    drog_a = seed_drogueria
    drog_b = _crear_drogueria(service_client, "Droguería B aislamiento")
    try:
        ids_a = _sembrar_memoria(service_client, drog_a["id"], "A")
        ids_b = _sembrar_memoria(service_client, drog_b["id"], "B")
        _, admin_a = crear_usuario_autenticado(rol="admin", drogueria_id=drog_a["id"])
        yield {"a": drog_a, "b": drog_b, "ids_a": ids_a, "ids_b": ids_b, "admin_a": admin_a}
    finally:
        for drogueria_id in (drog_a["id"], drog_b["id"]):
            _borrar_memoria(service_client, drogueria_id)
        service_client.table("droguerias").delete().eq("id", drog_b["id"]).execute()
        for drogueria_id in (drog_a["id"], drog_b["id"]):
            assert _filas(service_client, drogueria_id) == {t: [] for t in _TABLAS}
        assert service_client.table("droguerias").select("id").eq("id", drog_b["id"]).execute().data == []


# ---------------------------------------------------------------------------
# S5: RLS read
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tabla", _TABLAS)
def test_admin_de_a_sin_filtro_ve_sus_filas_y_ninguna_de_b(dos_droguerias, tabla):
    filas = dos_droguerias["admin_a"].table(tabla).select("id, drogueria_id").execute().data

    ids = {f["id"] for f in filas}
    assert dos_droguerias["ids_a"][tabla] in ids
    assert dos_droguerias["ids_b"][tabla] not in ids
    assert {f["drogueria_id"] for f in filas} == {dos_droguerias["a"]["id"]}


# ---------------------------------------------------------------------------
# S6: RLS write (grants are SELECT only for authenticated)
# ---------------------------------------------------------------------------


def _fila_nueva(tabla: str, drogueria_id: str, formato_id: str) -> dict:
    if tabla == "formatos_documento":
        return {"drogueria_id": drogueria_id, "doc_type": "comparativa", "nombre": "intruso",
                "huella": f"aislamiento-rls-intruso-{uuid.uuid4().hex}", "clase_documento": "comparativa",
                "marca_en": "columna_propia", "hojas": "una", "perfil": {}, "descripcion": "intruso"}
    if tabla == "formato_lecciones":
        return {"drogueria_id": drogueria_id, "ambito": "formato", "formato_id": formato_id,
                "instruccion": "intruso", "problema": "p", "contenido_hash": f"intruso-{uuid.uuid4().hex}"}
    return {"drogueria_id": drogueria_id, "formato_id": formato_id, "fragmento_entrada": "intruso",
            "salida_esperada": {}, "version_reglas": "V-test"}


_CAMBIO = {
    "formatos_documento": {"nombre": "cambiado por admin"},
    "formato_lecciones": {"instruccion": "cambiada por admin"},
    "formato_ejemplos": {"fragmento_entrada": "cambiado por admin"},
}


def _sin_efecto(consulta) -> None:
    """A write attempt of an authenticated user fails: either the database rejects it (permission or RLS error)
    or it touches no row (no UPDATE/DELETE policy, so RLS leaves no row to change; PostgREST returns []).

    The test project's tables carry Supabase's default full grants to authenticated besides 0051's
    GRANT SELECT, so UPDATE/DELETE end in the second case; RLS is what denies them."""
    try:
        respuesta = consulta.execute()
    except APIError as error:
        assert error.code in {"42501"}, error  # insufficient_privilege / new row violates RLS policy
        return
    assert respuesta.data == []


@pytest.mark.parametrize("tabla", _TABLAS)
def test_admin_de_a_no_puede_insertar_actualizar_ni_borrar(service_client, dos_droguerias, tabla):
    admin_a = dos_droguerias["admin_a"]
    a, b = dos_droguerias["a"]["id"], dos_droguerias["b"]["id"]
    antes = {a: _filas(service_client, a), b: _filas(service_client, b)}

    with pytest.raises(APIError) as error:
        admin_a.table(tabla).insert(
            _fila_nueva(tabla, a, dos_droguerias["ids_a"]["formatos_documento"])
        ).execute()
    assert error.value.code == "42501"
    for marca in ("ids_a", "ids_b"):
        fila_id = dos_droguerias[marca][tabla]
        _sin_efecto(admin_a.table(tabla).update(_CAMBIO[tabla]).eq("id", fila_id))
        _sin_efecto(admin_a.table(tabla).delete().eq("id", fila_id))

    assert {a: _filas(service_client, a), b: _filas(service_client, b)} == antes


# ---------------------------------------------------------------------------
# S7: composite foreign keys reject a row of B pointing at A's format
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tabla", ["formato_lecciones", "formato_ejemplos"])
def test_service_role_no_guarda_fila_de_b_con_formato_de_a(service_client, dos_droguerias, tabla):
    b = dos_droguerias["b"]["id"]
    antes = _filas(service_client, b)

    with pytest.raises(APIError) as error:
        service_client.table(tabla).insert(
            _fila_nueva(tabla, b, dos_droguerias["ids_a"]["formatos_documento"])
        ).execute()

    assert error.value.code == "23503"  # foreign_key_violation
    assert _filas(service_client, b) == antes
