"""Task 3.9 (odd/tasks/comparativas-3-9-vista-otro.md, T2, S1-S5): the view v_formatos_sin_clasificar of migration
0055 against the Supabase test project, with seeded processing_sessions through PostgREST.

The structural test pins the migration text; these prove its semantics: one row per session with clase_documento
or marca_en in `otro` (a null axis or a null trace drops out), ejes_en_otro in fixed order, clave_ejes equal for
equal axes whatever the huella, and only SELECT for service_role (no read for authenticated, no write through the
view). Every test creates its own sessions and removes them afterwards."""

from __future__ import annotations

import uuid

import pytest
from postgrest.exceptions import APIError
from supabase import create_client

from services.presupuestacion.core.config import get_settings

pytestmark = pytest.mark.integration

VISTA = "v_formatos_sin_clasificar"


def _traza(clase_documento, marca_en, *, huella=None, layout="proveedores_en_columnas", hojas="una") -> dict:
    return {
        "huella": huella or f"vista-otro-{uuid.uuid4().hex}",
        "clase_documento": clase_documento,
        "marca_en": marca_en,
        "hojas": hojas,
        "perfil": {"layout": layout},
    }


def _sesion(service_client, drogueria_id: str, nombre: str, traza) -> str:
    return service_client.table("processing_sessions").insert({
        "drogueria_id": drogueria_id,
        "doc_name": nombre,
        "doc_type": "comparativa",
        "status": "completed",
        "traza": traza,
    }).execute().data[0]["id"]


@pytest.fixture
def sesiones(service_client, seed_drogueria):
    a = seed_drogueria["id"]
    creadas: list[str] = []

    def crear(nombre: str, traza) -> str:
        creadas.append(_sesion(service_client, a, nombre, traza))
        return creadas[-1]

    try:
        ids = {
            "clase_otro": crear("clase-otro.xlsx", _traza("otro", "columna_propia", huella="vista-otro-h1")),
            "clase_otro_gemela": crear("clase-otro-2.xlsx", _traza("otro", "columna_propia")),
            "ambos_otro": crear("ambos-otro.xlsx", _traza("otro", "otro", hojas="varias")),
            "marca_otro": crear("marca-otro.xlsx", _traza("comparativa", "otro")),
            "encaja": crear("encaja.xlsx", _traza("comparativa", "columna_propia")),
            "ejes_nulos": crear("vieja.xlsx", {"huella": "vista-otro-vieja", "perfil": {"layout": "x"}}),
            "sin_traza": crear("sin-traza.xlsx", None),
            "sin_layout_ni_hojas": crear("sin-layout.xlsx", {
                "huella": "vista-otro-sin-layout", "clase_documento": "otro", "marca_en": "columna_propia",
            }),
            "solo_clase": crear("solo-clase.xlsx", {"huella": "vista-otro-solo", "clase_documento": "otro"}),
            "sin_marca": crear("sin-marca.xlsx", {
                "huella": "vista-otro-sin-marca", "clase_documento": "otro", "hojas": "una",
                "perfil": {"layout": "mixto"},
            }),
        }
        yield {"a": a, "ids": ids}
    finally:
        if creadas:
            service_client.table("processing_sessions").delete().in_("id", creadas).execute()


def _filas(client, drogueria_id: str) -> dict[str, dict]:
    filas = client.table(VISTA).select("*").eq("drogueria_id", drogueria_id).execute().data
    return {f["session_id"]: f for f in filas}


def test_una_fila_por_sesion_con_algun_eje_en_otro(service_client, sesiones):
    # S1, S2: the sessions whose axes fit, whose axes are null (old traces) or without trace drop out.
    ids = sesiones["ids"]

    filas = _filas(service_client, sesiones["a"])

    assert set(filas) == {ids["clase_otro"], ids["clase_otro_gemela"], ids["ambos_otro"], ids["marca_otro"],
                          ids["sin_layout_ni_hojas"], ids["sin_marca"], ids["solo_clase"]}


def test_sin_ejes_que_encajaron_la_clave_es_null(service_client, sesiones):
    # S6 (0056, verifier advisory A1): no fitting axis left gives clave_ejes NULL, never {}, so 3.9b does not
    # group unrelated sessions by an empty key; the huella still groups them.
    fila = _filas(service_client, sesiones["a"])[sesiones["ids"]["solo_clase"]]

    assert fila["ejes_en_otro"] == ["clase_documento"]
    assert fila["huella"] == "vista-otro-solo"
    assert fila["clave_ejes"] is None


def test_los_ejes_nulos_no_entran_en_la_clave(service_client, sesiones):
    # S4, review advisory R3-001: an absent axis is neither otro nor a key of clave_ejes (no JSON null).
    filas = _filas(service_client, sesiones["a"])
    sin_layout = filas[sesiones["ids"]["sin_layout_ni_hojas"]]
    sin_marca = filas[sesiones["ids"]["sin_marca"]]

    assert (sin_layout["layout"], sin_layout["hojas"]) == (None, None)
    assert sin_layout["clave_ejes"] == {"marca_en": "columna_propia"}
    assert sin_marca["marca_en"] is None
    assert sin_marca["ejes_en_otro"] == ["clase_documento"]
    assert sin_marca["clave_ejes"] == {"layout": "mixto", "hojas": "una"}


def test_columnas_de_la_fila(service_client, sesiones):
    # S1, S3, S4: huella, the axes (layout from traza.perfil), the axes in otro and the key without them.
    fila = _filas(service_client, sesiones["a"])[sesiones["ids"]["clase_otro"]]

    assert fila["drogueria_id"] == sesiones["a"]
    assert fila["doc_type"] == "comparativa"
    assert fila["doc_name"] == "clase-otro.xlsx"
    assert fila["huella"] == "vista-otro-h1"
    assert fila["layout"] == "proveedores_en_columnas"
    assert (fila["clase_documento"], fila["marca_en"], fila["hojas"]) == ("otro", "columna_propia", "una")
    assert fila["ejes_en_otro"] == ["clase_documento"]
    assert fila["clave_ejes"] == {"layout": "proveedores_en_columnas", "marca_en": "columna_propia", "hojas": "una"}
    assert fila["formato_documento_id"] is None
    assert fila["created_at"]


def test_ejes_en_otro_en_orden_fijo_y_clave_sin_ellos(service_client, sesiones):
    # S3, S4: both axes in otro come in fixed order and both leave the key.
    filas = _filas(service_client, sesiones["a"])
    ambos = filas[sesiones["ids"]["ambos_otro"]]
    marca = filas[sesiones["ids"]["marca_otro"]]

    assert ambos["ejes_en_otro"] == ["clase_documento", "marca_en"]
    assert ambos["clave_ejes"] == {"layout": "proveedores_en_columnas", "hojas": "varias"}
    assert marca["ejes_en_otro"] == ["marca_en"]
    assert marca["clave_ejes"] == {"layout": "proveedores_en_columnas", "clase_documento": "comparativa",
                                   "hojas": "una"}


def test_la_clave_de_ejes_agrupa_sesiones_de_distinta_huella(service_client, sesiones):
    # S3: 3.9b groups by clave_ejes too; equal axes give an equal key whatever the huella.
    filas = _filas(service_client, sesiones["a"])
    una, gemela = filas[sesiones["ids"]["clase_otro"]], filas[sesiones["ids"]["clase_otro_gemela"]]

    assert una["huella"] != gemela["huella"]
    assert una["clave_ejes"] == gemela["clave_ejes"]


def test_un_usuario_autenticado_no_puede_leerla(sesiones, crear_usuario_autenticado):
    # S5, risk item 2: no SELECT for authenticated, even an admin of the same droguería.
    _, admin_a = crear_usuario_autenticado(rol="admin", drogueria_id=sesiones["a"])

    with pytest.raises(APIError) as error:
        admin_a.table(VISTA).select("session_id").eq("drogueria_id", sesiones["a"]).execute()
    assert error.value.code == "42501", error.value


def test_anon_no_puede_leerla(sesiones):
    # S5, risk item 2: no SELECT for anon either.
    settings = get_settings()
    anon = create_client(settings.supabase_url, settings.supabase_anon_key)

    with pytest.raises(APIError) as error:
        anon.table(VISTA).select("session_id").limit(1).execute()
    assert error.value.code == "42501", error.value


def test_service_role_no_inserta_a_traves_de_la_vista(service_client, sesiones):
    # S5, risk item 2: an auto-updatable view also exposes INSERT; only SELECT is granted.
    with pytest.raises(APIError) as error:
        service_client.table(VISTA).insert({
            "drogueria_id": sesiones["a"], "doc_name": "colada.xlsx", "doc_type": "comparativa",
        }).execute()
    assert error.value.code == "42501", error.value
    assert not service_client.table("processing_sessions").select("id").eq("doc_name", "colada.xlsx").eq(
        "drogueria_id", sesiones["a"]).execute().data


def test_service_role_no_escribe_a_traves_de_la_vista(service_client, sesiones):
    # S5, risk item 2: the view is auto-updatable; only SELECT is granted to service_role.
    sesion = sesiones["ids"]["clase_otro"]

    with pytest.raises(APIError) as error:
        service_client.table(VISTA).update({"doc_name": "pisado.xlsx"}).eq("session_id", sesion).execute()
    assert error.value.code == "42501", error.value

    with pytest.raises(APIError) as error:
        service_client.table(VISTA).delete().eq("session_id", sesion).execute()
    assert error.value.code == "42501", error.value

    assert _filas(service_client, sesiones["a"])[sesion]["doc_name"] == "clase-otro.xlsx"
