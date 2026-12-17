"""Task 3.9b T3 (odd/tasks/comparativas-3-9b-aviso-formatos.md, S1-S4, S6): detectar_formatos_sin_clasificar against
the Supabase test project, from seeded processing_sessions through v_formatos_sin_clasificar to the notice and the
admins' notifications.

Every test seeds its own sessions and users and removes them, their notices and the droguería's notifications."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from services.presupuestacion.notificaciones import formatos_sin_clasificar as modulo
from services.presupuestacion.notificaciones.formatos_sin_clasificar import detectar_formatos_sin_clasificar

pytestmark = pytest.mark.integration

AVISOS = "formatos_sin_clasificar_avisos"


@pytest.fixture
def entorno(service_client, seed_drogueria, crear_usuario_autenticado, limpiar_notificaciones):
    a = seed_drogueria["id"]
    admin_id, _ = crear_usuario_autenticado(rol="admin", drogueria_id=a)
    comercial_id, _ = crear_usuario_autenticado(rol="comercial", drogueria_id=a)
    sesiones: list[str] = []
    huella = f"aviso-e2e-{uuid.uuid4().hex}"

    def sesion(*, dias_atras: int = 1, huella_sesion: str | None = None) -> str:
        fila = service_client.table("processing_sessions").insert({
            "drogueria_id": a,
            "doc_name": f"otro-{len(sesiones)}.xlsx",
            "doc_type": "comparativa",
            "status": "completed",
            "created_at": (datetime.now(UTC) - timedelta(days=dias_atras)).isoformat(),
            "traza": {"huella": huella_sesion or huella, "clase_documento": "otro", "marca_en": "columna_propia",
                      "hojas": "una", "perfil": {"layout": "proveedores_en_columnas"}},
        }).execute().data[0]
        sesiones.append(fila["id"])
        return fila["id"]

    try:
        yield {"a": a, "admin": admin_id, "comercial": comercial_id, "sesion": sesion, "huella": huella}
    finally:
        service_client.table(AVISOS).delete().eq("drogueria_id", a).execute()
        if sesiones:
            service_client.table("processing_sessions").delete().in_("id", sesiones).execute()


def _notificaciones(service_client, drogueria_id: str) -> list[dict]:
    return (service_client.table("notificaciones").select("*").eq("drogueria_id", drogueria_id)
            .eq("tipo", "formato_sin_clasificar").execute().data)


def test_tres_documentos_abren_un_aviso_y_avisan_solo_a_los_admins(service_client, entorno):
    # S1, S2: 3 documents of one pattern in 90 days; the droguería's admin is told, a comercial is not.
    sesiones = sorted(entorno["sesion"]() for _ in range(3))

    [aviso] = detectar_formatos_sin_clasificar(service_client, drogueria_id=entorno["a"])

    assert (aviso["creado"], aviso["contador"]) == (True, 3)
    fila = service_client.table(AVISOS).select("*").eq("id", aviso["aviso_id"]).single().execute().data
    assert sorted(fila["sesiones"]) == sesiones
    assert fila["huellas"] == [entorno["huella"]]
    assert fila["notificado_at"] is not None
    [notificacion] = _notificaciones(service_client, entorno["a"])
    assert notificacion["destinatario_id"] == entorno["admin"]
    assert notificacion["titulo"] == "Formato de documento sin clasificar"
    assert notificacion["mensaje"].startswith("3 documentos tienen un formato que no encaja")
    assert notificacion["metadata"]["aviso_id"] == aviso["aviso_id"]


def test_mas_documentos_suben_el_contador_sin_volver_a_avisar(service_client, entorno):
    # S2: "si siguen llegando documentos, se actualiza el contador del aviso abierto".
    for _ in range(3):
        entorno["sesion"]()
    [primero] = detectar_formatos_sin_clasificar(service_client, drogueria_id=entorno["a"])
    [repetido] = detectar_formatos_sin_clasificar(service_client, drogueria_id=entorno["a"])
    entorno["sesion"]()

    [cuarto] = detectar_formatos_sin_clasificar(service_client, drogueria_id=entorno["a"])

    assert primero["aviso_id"] == repetido["aviso_id"] == cuarto["aviso_id"]
    assert (repetido["creado"], repetido["contador"]) == (False, 3)
    assert (cuarto["creado"], cuarto["contador"]) == (False, 4)
    assert len(_notificaciones(service_client, entorno["a"])) == 1


def test_una_sesion_de_hace_mas_de_90_dias_no_cuenta(service_client, entorno):
    entorno["sesion"]()
    entorno["sesion"]()
    entorno["sesion"](dias_atras=91)

    assert detectar_formatos_sin_clasificar(service_client, drogueria_id=entorno["a"]) == []
    assert service_client.table(AVISOS).select("id").eq("drogueria_id", entorno["a"]).execute().data == []
    assert _notificaciones(service_client, entorno["a"]) == []


def test_si_la_notificacion_falla_la_proxima_deteccion_avisa(service_client, entorno, monkeypatch):
    # Review R4-002 of 0057: a failed delivery releases the claim; the notice is not lost.
    for _ in range(3):
        entorno["sesion"]()
    original = modulo.crear_notificacion

    def _falla(*_args, **_kwargs):
        raise RuntimeError("canal caído")

    monkeypatch.setattr(modulo, "crear_notificacion", _falla)
    [aviso] = detectar_formatos_sin_clasificar(service_client, drogueria_id=entorno["a"])
    fila = service_client.table(AVISOS).select("notificado_at").eq("id", aviso["aviso_id"]).single().execute().data
    assert fila["notificado_at"] is None
    assert _notificaciones(service_client, entorno["a"]) == []

    monkeypatch.setattr(modulo, "crear_notificacion", original)
    [reintento] = detectar_formatos_sin_clasificar(service_client, drogueria_id=entorno["a"])

    assert reintento["aviso_id"] == aviso["aviso_id"]
    assert [n["destinatario_id"] for n in _notificaciones(service_client, entorno["a"])] == [entorno["admin"]]


def test_las_sesiones_de_un_aviso_cerrado_no_vuelven_a_contar(service_client, entorno):
    for _ in range(3):
        entorno["sesion"]()
    [aviso] = detectar_formatos_sin_clasificar(service_client, drogueria_id=entorno["a"])
    service_client.table(AVISOS).update({"estado": "cerrado", "cerrado_at": datetime.now(UTC).isoformat()}).eq(
        "id", aviso["aviso_id"]).execute()

    assert detectar_formatos_sin_clasificar(service_client, drogueria_id=entorno["a"]) == []

    for _ in range(3):
        entorno["sesion"]()
    [nuevo] = detectar_formatos_sin_clasificar(service_client, drogueria_id=entorno["a"])
    assert nuevo["creado"] is True
    assert nuevo["contador"] == 3
