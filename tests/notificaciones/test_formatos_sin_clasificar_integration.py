"""Task 3.9b T3 (odd/tasks/comparativas-3-9b-aviso-formatos.md, S1-S4, S6): detectar_formatos_sin_clasificar against
the Supabase test project, from seeded processing_sessions through v_formatos_sin_clasificar and sesiones_sin_aviso to
the notice and the admins' notifications.

Every test seeds its own sessions (with its own huella and layout, so no other session of the shared droguería joins
its pattern: review R3-004 of T3) and users, and removes them, their notices and the droguería's notifications."""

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
    marca = uuid.uuid4().hex
    huella, layout = f"aviso-e2e-{marca}", f"layout-e2e-{marca}"

    def sesion(*, dias_atras: int = 1) -> str:
        fila = service_client.table("processing_sessions").insert({
            "drogueria_id": a,
            "doc_name": f"otro-{len(sesiones)}.xlsx",
            "doc_type": "comparativa",
            "status": "completed",
            "created_at": (datetime.now(UTC) - timedelta(days=dias_atras)).isoformat(),
            "traza": {"huella": huella, "clase_documento": "otro", "marca_en": "columna_propia", "hojas": "una",
                      "perfil": {"layout": layout}},
        }).execute().data[0]
        sesiones.append(fila["id"])
        return fila["id"]

    try:
        yield {"a": a, "admin": admin_id, "comercial": comercial_id, "sesion": sesion, "huella": huella,
               "crear_usuario": crear_usuario_autenticado}
    finally:
        service_client.table(AVISOS).delete().eq("drogueria_id", a).execute()
        if sesiones:
            service_client.table("processing_sessions").delete().in_("id", sesiones).execute()


def _notificaciones(service_client, drogueria_id: str) -> list[dict]:
    return (service_client.table("notificaciones").select("*").eq("drogueria_id", drogueria_id)
            .eq("tipo", "formato_sin_clasificar").order("created_at").execute().data)


def _aviso(service_client, aviso_id: str) -> dict:
    return service_client.table(AVISOS).select("*").eq("id", aviso_id).single().execute().data


def _detectar(service_client, entorno) -> list[dict]:
    return detectar_formatos_sin_clasificar(service_client, drogueria_id=entorno["a"])


def test_tres_documentos_abren_un_aviso_y_avisan_solo_a_los_admins(service_client, entorno):
    # S1, S2: 3 documents of one pattern in 90 days; the droguería's admin is told, a comercial is not.
    sesiones = sorted(entorno["sesion"]() for _ in range(3))

    [aviso] = _detectar(service_client, entorno)

    assert (aviso["creado"], aviso["contador"]) == (True, 3)
    fila = _aviso(service_client, aviso["aviso_id"])
    assert sorted(fila["sesiones"]) == sesiones
    assert fila["huellas"] == [entorno["huella"]]
    assert fila["notificado_at"] is not None
    assert fila["notificando_desde"] is None
    [notificacion] = _notificaciones(service_client, entorno["a"])
    assert notificacion["destinatario_id"] == entorno["admin"]
    assert notificacion["titulo"] == "Formato de documento sin clasificar"
    assert notificacion["mensaje"].startswith("3 documentos tienen un formato que no encaja")
    assert notificacion["metadata"]["aviso_id"] == aviso["aviso_id"]


def test_mas_documentos_suben_el_contador_sin_volver_a_avisar(service_client, entorno):
    # S2: "si siguen llegando documentos, se actualiza el contador del aviso abierto"; nothing new, nothing to do.
    for _ in range(3):
        entorno["sesion"](dias_atras=80)
    [primero] = _detectar(service_client, entorno)

    assert _detectar(service_client, entorno) == []

    entorno["sesion"]()
    [cuarto] = _detectar(service_client, entorno)

    assert (cuarto["aviso_id"], cuarto["creado"], cuarto["contador"]) == (primero["aviso_id"], False, 4)
    assert len(_notificaciones(service_client, entorno["a"])) == 1


def test_una_sesion_de_hace_mas_de_90_dias_no_cuenta(service_client, entorno):
    entorno["sesion"]()
    entorno["sesion"]()
    entorno["sesion"](dias_atras=91)

    assert _detectar(service_client, entorno) == []
    assert service_client.table(AVISOS).select("id").eq("drogueria_id", entorno["a"]).execute().data == []
    assert _notificaciones(service_client, entorno["a"]) == []


def test_si_la_notificacion_falla_la_proxima_validacion_avisa(service_client, entorno, monkeypatch):
    # Review R4-002 of T1: a failed delivery releases the lease; the notice is not lost.
    for _ in range(3):
        entorno["sesion"]()
    original = modulo.crear_notificacion

    def _falla(*_args, **_kwargs):
        raise RuntimeError("canal caído")

    monkeypatch.setattr(modulo, "crear_notificacion", _falla)
    [aviso] = _detectar(service_client, entorno)
    fila = _aviso(service_client, aviso["aviso_id"])
    assert (fila["notificado_at"], fila["notificando_desde"]) == (None, None)
    assert _notificaciones(service_client, entorno["a"]) == []

    monkeypatch.setattr(modulo, "crear_notificacion", original)
    assert _detectar(service_client, entorno) == []

    assert [n["destinatario_id"] for n in _notificaciones(service_client, entorno["a"])] == [entorno["admin"]]
    assert _aviso(service_client, aviso["aviso_id"])["notificado_at"] is not None


def test_una_entrega_parcial_no_duplica_al_reintentar(service_client, entorno, monkeypatch):
    # Reviews R3-001 / R4-001 of T3: with two admins, the first gets it, the second fails; the retry sends only to
    # the second.
    segundo, _ = entorno["crear_usuario"](rol="admin", drogueria_id=entorno["a"])
    admins = sorted([entorno["admin"], segundo])
    for _ in range(3):
        entorno["sesion"]()
    original = modulo.crear_notificacion

    def _falla_el_segundo(client, *, destinatario_id, **kwargs):
        if destinatario_id == admins[1]:
            raise RuntimeError("canal caído")
        return original(client, destinatario_id=destinatario_id, **kwargs)

    monkeypatch.setattr(modulo, "crear_notificacion", _falla_el_segundo)
    _detectar(service_client, entorno)
    assert [n["destinatario_id"] for n in _notificaciones(service_client, entorno["a"])] == [admins[0]]

    monkeypatch.setattr(modulo, "crear_notificacion", original)
    _detectar(service_client, entorno)

    assert sorted(n["destinatario_id"] for n in _notificaciones(service_client, entorno["a"])) == admins


def test_un_turno_vencido_se_retoma(service_client, entorno):
    # Review R4-002 of T3: a lease left by a dead request expires after 10 minutes; a live one is respected.
    for _ in range(3):
        entorno["sesion"]()
    aviso_id = service_client.rpc("registrar_aviso_formato", {
        "p_drogueria_id": entorno["a"], "p_huellas": [entorno["huella"]], "p_claves_ejes": [],
        "p_sesiones": [str(uuid.uuid4()) for _ in range(3)], "p_primera_sesion_at": datetime.now(UTC).isoformat(),
        "p_ultima_sesion_at": datetime.now(UTC).isoformat(), "p_minimo": 3,
    }).execute().data[0]["aviso_id"]
    vivo = (datetime.now(UTC) - timedelta(minutes=2)).isoformat()
    service_client.table(AVISOS).update({"notificando_desde": vivo}).eq("id", aviso_id).execute()

    _detectar(service_client, entorno)
    assert _notificaciones(service_client, entorno["a"]) == []

    vencido = (datetime.now(UTC) - timedelta(minutes=11)).isoformat()
    service_client.table(AVISOS).update({"notificando_desde": vencido}).eq("id", aviso_id).execute()
    _detectar(service_client, entorno)

    assert [n["destinatario_id"] for n in _notificaciones(service_client, entorno["a"])] == [entorno["admin"]]


def test_las_sesiones_de_un_aviso_cerrado_no_vuelven_a_contar(service_client, entorno):
    for _ in range(3):
        entorno["sesion"]()
    [aviso] = _detectar(service_client, entorno)
    service_client.table(AVISOS).update({"estado": "cerrado", "cerrado_at": datetime.now(UTC).isoformat()}).eq(
        "id", aviso["aviso_id"]).execute()

    assert _detectar(service_client, entorno) == []

    for _ in range(3):
        entorno["sesion"]()
    [nuevo] = _detectar(service_client, entorno)
    assert (nuevo["creado"], nuevo["contador"]) == (True, 3)
    assert nuevo["aviso_id"] != aviso["aviso_id"]


def test_sesiones_sin_aviso_devuelve_solo_las_nuevas_de_la_ventana(service_client, entorno):
    # Reviews R4-003 / R4-005 of T3: sessions already in a notice are filtered by the database.
    viejas = [entorno["sesion"]() for _ in range(3)]
    _detectar(service_client, entorno)
    nueva = entorno["sesion"]()
    entorno["sesion"](dias_atras=95)
    desde = (datetime.now(UTC) - timedelta(days=90)).isoformat()

    filas = service_client.rpc("sesiones_sin_aviso", {"p_drogueria_id": entorno["a"], "p_desde": desde}).execute().data

    ids = [f["session_id"] for f in filas]
    assert nueva in ids
    assert not set(viejas).intersection(ids)
    assert all(f["created_at"] >= desde[:10] for f in filas)


def test_dos_detecciones_concurrentes_avisan_una_sola_vez(service_client, entorno):
    # Verifier focus (b), risk item 4: two validations at once leave one notice and one notification per admin.
    import threading

    from services.presupuestacion.core.database import get_service_client

    for _ in range(3):
        entorno["sesion"]()
    barrera, errores = threading.Barrier(2), []

    def detectar():
        try:
            barrera.wait()
            detectar_formatos_sin_clasificar(get_service_client(), drogueria_id=entorno["a"])
        except Exception as error:  # noqa: BLE001 - reported below
            errores.append(error)

    hilos = [threading.Thread(target=detectar) for _ in range(2)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join(timeout=60)

    assert errores == []
    assert [n["destinatario_id"] for n in _notificaciones(service_client, entorno["a"])] == [entorno["admin"]]
    assert len(service_client.table(AVISOS).select("id").eq("drogueria_id", entorno["a"]).execute().data) == 1


def test_un_admin_que_recibio_un_aviso_fusionado_no_recibe_otro(service_client, entorno):
    # Verifier advisory 2: notice B reached the admin, then a pattern merged B into the older notice A, never
    # notified; delivering A skips the admin (the dedup follows fusionado_en) and marks A notified.
    def registrar(huellas):
        ahora = datetime.now(UTC).isoformat()
        return service_client.rpc("registrar_aviso_formato", {
            "p_drogueria_id": entorno["a"], "p_huellas": huellas, "p_claves_ejes": [],
            "p_sesiones": [str(uuid.uuid4()) for _ in range(3)], "p_primera_sesion_at": ahora,
            "p_ultima_sesion_at": ahora, "p_minimo": 3,
        }).execute().data[0]["aviso_id"]

    marca = uuid.uuid4().hex
    aviso_a, aviso_b = registrar([f"a-{marca}"]), registrar([f"b-{marca}"])
    service_client.table("notificaciones").insert({
        "drogueria_id": entorno["a"], "destinatario_id": entorno["admin"], "tipo": "formato_sin_clasificar",
        "titulo": "Formato de documento sin clasificar", "metadata": {"aviso_id": aviso_b},
    }).execute()
    assert registrar([f"a-{marca}", f"b-{marca}"]) == aviso_a

    detectar_formatos_sin_clasificar(service_client, drogueria_id=entorno["a"])

    assert [n["metadata"]["aviso_id"] for n in _notificaciones(service_client, entorno["a"])] == [aviso_b]
    assert _aviso(service_client, aviso_a)["notificado_at"] is not None
    assert _aviso(service_client, aviso_b)["estado"] == "fusionado"


def test_el_turno_usa_el_reloj_de_la_base(service_client, entorno):
    # Verifier advisory 3 (0058): a lease written 2 minutes ahead of the database clock is live, whatever the app's
    # clock says; one 11 minutes behind the database clock is taken over.
    for _ in range(3):
        entorno["sesion"]()
    from services.presupuestacion.notificaciones import repository

    aviso_id = service_client.rpc("registrar_aviso_formato", {
        "p_drogueria_id": entorno["a"], "p_huellas": [entorno["huella"]], "p_claves_ejes": [],
        "p_sesiones": [str(uuid.uuid4()) for _ in range(3)], "p_primera_sesion_at": datetime.now(UTC).isoformat(),
        "p_ultima_sesion_at": datetime.now(UTC).isoformat(), "p_minimo": 3,
    }).execute().data[0]["aviso_id"]
    plazo = modulo.LEASE_NOTIFICACION

    assert repository.tomar_turno_notificacion(service_client, aviso_id=aviso_id, plazo=plazo) is True
    assert repository.tomar_turno_notificacion(service_client, aviso_id=aviso_id, plazo=plazo) is False
    vencido = (datetime.now(UTC) - timedelta(minutes=11)).isoformat()
    service_client.table(AVISOS).update({"notificando_desde": vencido}).eq("id", aviso_id).execute()
    assert repository.tomar_turno_notificacion(service_client, aviso_id=aviso_id, plazo=plazo) is True
