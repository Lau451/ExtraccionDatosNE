"""Task 3.9b T2 (odd/tasks/comparativas-3-9b-aviso-formatos.md, S1-S3, S6; review R3-003 of 0057): the function
registrar_aviso_formato and the table formatos_sin_clasificar_avisos of migration 0057 against the Supabase test
project, through PostgREST.

The structural test pins the migration text; these prove its behavior: insert versus absorb, union and dedup of
keys and sessions, the counter, the timestamps, a pattern bridging two open notices, NULL entries, closed notices,
notificado, other droguerías, concurrent calls, and who may read, write and execute. Every test creates its own
notices and removes them afterwards."""

from __future__ import annotations

import secrets
import threading
import uuid

import pytest
from postgrest.exceptions import APIError

pytestmark = pytest.mark.integration

TABLA = "formatos_sin_clasificar_avisos"
ENERO = "2026-01-10T12:00:00+00:00"
FEBRERO = "2026-02-10T12:00:00+00:00"
MARZO = "2026-03-10T12:00:00+00:00"


def _sesiones(n: int) -> list[str]:
    return sorted(str(uuid.uuid4()) for _ in range(n))


def _filas_registro(client, drogueria_id, *, huellas=(), claves=(), sesiones=(), primera=FEBRERO, ultima=FEBRERO,
                    minimo=3) -> list[dict]:
    return client.rpc("registrar_aviso_formato", {
        "p_drogueria_id": drogueria_id,
        "p_huellas": list(huellas),
        "p_claves_ejes": list(claves),
        "p_sesiones": list(sesiones),
        "p_primera_sesion_at": primera,
        "p_ultima_sesion_at": ultima,
        "p_minimo": minimo,
    }).execute().data


def _registrar(client, drogueria_id, **kwargs) -> dict:
    [fila] = _filas_registro(client, drogueria_id, **kwargs)
    return fila


def _aviso(service_client, aviso_id: str) -> dict:
    return service_client.table(TABLA).select("*").eq("id", aviso_id).single().execute().data


def _crear_drogueria(service_client) -> dict:
    nombre = f"Droguería avisos {uuid.uuid4().hex[:6]}"
    return service_client.table("droguerias").insert({
        "nombre": nombre, "razon_social": f"{nombre} SA", "cuit": f"20-{secrets.randbelow(99_999_999):08d}-9",
        "ciudad": "Rosario", "provincia": "Santa Fe", "contacto_email": f"avisos-{uuid.uuid4()}@seed.local",
        "contacto_telefono": "0000000000",
    }).execute().data[0]


@pytest.fixture
def droguerias(service_client, seed_drogueria):
    otra = _crear_drogueria(service_client)
    try:
        yield {"a": seed_drogueria["id"], "b": otra["id"]}
    finally:
        for drogueria_id in (seed_drogueria["id"], otra["id"]):
            service_client.table(TABLA).delete().eq("drogueria_id", drogueria_id).execute()
        service_client.table("droguerias").delete().eq("id", otra["id"]).execute()


def test_el_primer_registro_crea_el_aviso(service_client, droguerias):
    sesiones = _sesiones(3)

    fila = _registrar(service_client, droguerias["a"], huellas=["h1", "h1"], claves=['{"hojas": "una"}'],
                      sesiones=sesiones + [sesiones[0]], primera=ENERO, ultima=FEBRERO)

    assert (fila["creado"], fila["contador"], fila["notificado"]) == (True, 3, False)
    aviso = _aviso(service_client, fila["aviso_id"])
    assert aviso["drogueria_id"] == droguerias["a"]
    assert aviso["estado"] == "abierto"
    assert aviso["huellas"] == ["h1"]
    assert aviso["claves_ejes"] == ['{"hojas": "una"}']
    assert sorted(aviso["sesiones"]) == sesiones
    assert aviso["contador"] == 3
    assert aviso["primera_sesion_at"].startswith("2026-01-10")
    assert aviso["ultima_sesion_at"].startswith("2026-02-10")
    assert aviso["notificado_at"] is None


def test_el_mismo_patron_suma_al_aviso_abierto(service_client, droguerias):
    # S2: one notice per pattern; more documents update its counter. Matching by huella, clave or session.
    a, sesiones = droguerias["a"], _sesiones(5)
    creado = _registrar(service_client, a, huellas=["h1"], sesiones=sesiones[:3], primera=FEBRERO, ultima=FEBRERO)

    por_huella = _registrar(service_client, a, huellas=["h1", "h2"], sesiones=sesiones[:4], primera=ENERO,
                            ultima=FEBRERO)
    por_clave_y_sesion = _registrar(service_client, a, claves=["k1"], sesiones=[sesiones[3], sesiones[4]],
                                    primera=FEBRERO, ultima=MARZO)

    assert por_huella["aviso_id"] == por_clave_y_sesion["aviso_id"] == creado["aviso_id"]
    assert (por_huella["creado"], por_huella["contador"]) == (False, 4)
    assert (por_clave_y_sesion["creado"], por_clave_y_sesion["contador"]) == (False, 5)
    aviso = _aviso(service_client, creado["aviso_id"])
    assert aviso["huellas"] == ["h1", "h2"]
    assert aviso["claves_ejes"] == ["k1"]
    assert sorted(aviso["sesiones"]) == sesiones
    assert aviso["primera_sesion_at"].startswith("2026-01-10")
    assert aviso["ultima_sesion_at"].startswith("2026-03-10")
    assert service_client.table(TABLA).select("id").eq("drogueria_id", a).execute().data == [{"id": creado["aviso_id"]}]


def test_debajo_del_minimo_solo_se_suma_a_un_aviso_abierto(service_client, droguerias):
    # S2 and review R3-002 of T3: 2 sessions open nothing; 1 session sharing the huella of an open notice joins it.
    a = droguerias["a"]

    assert _filas_registro(service_client, a, huellas=["h1"], sesiones=_sesiones(2)) == []
    assert service_client.table(TABLA).select("id").eq("drogueria_id", a).execute().data == []

    abierto = _registrar(service_client, a, huellas=["h1"], sesiones=_sesiones(3))
    sumado = _registrar(service_client, a, huellas=["h1"], sesiones=_sesiones(1))

    assert (sumado["aviso_id"], sumado["creado"], sumado["contador"]) == (abierto["aviso_id"], False, 4)


def test_un_patron_que_une_dos_avisos_los_fusiona_en_el_mas_viejo(service_client, droguerias):
    # Review R3-001: notice A by huella h1 and B by clave k1; a pattern with both folds B into A.
    a = droguerias["a"]
    s_a, s_b, s_puente = _sesiones(3), _sesiones(3), _sesiones(1)
    aviso_a = _registrar(service_client, a, huellas=["h1"], sesiones=s_a)["aviso_id"]
    aviso_b = _registrar(service_client, a, claves=["k1"], sesiones=s_b)["aviso_id"]

    fila = _registrar(service_client, a, huellas=["h1"], claves=["k1"], sesiones=s_puente)

    assert (fila["aviso_id"], fila["creado"], fila["contador"]) == (aviso_a, False, 7)
    a_final, b_final = _aviso(service_client, aviso_a), _aviso(service_client, aviso_b)
    assert a_final["estado"] == "abierto"
    assert sorted(a_final["sesiones"]) == sorted(s_a + s_b + s_puente)
    assert (a_final["huellas"], a_final["claves_ejes"]) == (["h1"], ["k1"])
    assert (b_final["estado"], b_final["fusionado_en"]) == ("fusionado", aviso_a)
    # The merged notice is no longer matched: a new pattern by k1 goes to A.
    assert _registrar(service_client, a, claves=["k1"], sesiones=_sesiones(1))["aviso_id"] == aviso_a


def test_las_entradas_nulas_no_se_guardan(service_client, droguerias):
    # Review R3-002: NULL keys and sessions are dropped; a pattern without any session is rejected.
    sesiones = _sesiones(3)
    fila = _registrar(service_client, droguerias["a"], huellas=["h1", None], claves=[None],
                      sesiones=sesiones + [None])

    assert fila["contador"] == 3
    aviso = _aviso(service_client, fila["aviso_id"])
    assert (aviso["huellas"], aviso["claves_ejes"]) == (["h1"], [])
    assert None not in aviso["sesiones"]

    with pytest.raises(APIError):
        _registrar(service_client, droguerias["a"], huellas=["h9"], sesiones=[None])
    assert len(service_client.table(TABLA).select("id").eq("drogueria_id", droguerias["a"]).execute().data) == 1


def test_un_aviso_cerrado_no_absorbe_y_se_abre_otro(service_client, droguerias):
    a = droguerias["a"]
    cerrado = _registrar(service_client, a, huellas=["h1"], sesiones=_sesiones(3))["aviso_id"]
    service_client.table(TABLA).update({"estado": "cerrado", "cerrado_at": MARZO}).eq("id", cerrado).execute()

    fila = _registrar(service_client, a, huellas=["h1"], sesiones=_sesiones(3))

    assert fila["creado"] is True
    assert fila["aviso_id"] != cerrado


def test_notificado_refleja_notificado_at(service_client, droguerias):
    # Review R4-002: the detector retries while notificado_at is NULL.
    a, sesiones = droguerias["a"], _sesiones(4)
    aviso_id = _registrar(service_client, a, huellas=["h1"], sesiones=sesiones[:3])["aviso_id"]
    assert _registrar(service_client, a, huellas=["h1"], sesiones=sesiones[:3])["notificado"] is False

    service_client.table(TABLA).update({"notificado_at": MARZO}).eq("id", aviso_id).execute()

    assert _registrar(service_client, a, huellas=["h1"], sesiones=sesiones)["notificado"] is True


def test_no_mezcla_droguerias(service_client, droguerias):
    en_a = _registrar(service_client, droguerias["a"], huellas=["h1"], sesiones=_sesiones(3))

    en_b = _registrar(service_client, droguerias["b"], huellas=["h1"], sesiones=_sesiones(3))

    assert en_b["creado"] is True
    assert en_b["aviso_id"] != en_a["aviso_id"]


def test_llamadas_concurrentes_abren_un_solo_aviso(service_client, droguerias):
    # Risk item 4: two validations of one droguería at once register the same new pattern.
    from services.presupuestacion.core.database import get_service_client

    a, sesiones, resultados, errores = droguerias["a"], _sesiones(3), [], []
    barrera = threading.Barrier(4)

    def registrar():
        try:
            barrera.wait()
            resultados.append(_registrar(get_service_client(), a, huellas=["h-concurrente"], sesiones=sesiones))
        except Exception as error:  # noqa: BLE001 - reported below
            errores.append(error)

    hilos = [threading.Thread(target=registrar) for _ in range(4)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join(timeout=60)

    assert errores == []
    assert len({r["aviso_id"] for r in resultados}) == 1
    assert sum(r["creado"] for r in resultados) == 1
    assert len(service_client.table(TABLA).select("id").eq("drogueria_id", a).execute().data) == 1


def test_un_admin_lee_solo_su_drogueria_y_no_escribe_ni_ejecuta(service_client, droguerias,
                                                                  crear_usuario_autenticado):
    # S6, risk item 2: RLS SELECT for admin of the same droguería; no write policy; EXECUTE only for service_role.
    aviso_a = _registrar(service_client, droguerias["a"], huellas=["h1"], sesiones=_sesiones(3))["aviso_id"]
    _registrar(service_client, droguerias["b"], huellas=["h1"], sesiones=_sesiones(3))
    _, admin_a = crear_usuario_autenticado(rol="admin", drogueria_id=droguerias["a"])
    _, comercial_a = crear_usuario_autenticado(rol="comercial", drogueria_id=droguerias["a"])

    assert [f["id"] for f in admin_a.table(TABLA).select("id").execute().data] == [aviso_a]
    assert comercial_a.table(TABLA).select("id").execute().data == []

    with pytest.raises(APIError) as error:
        _registrar(admin_a, droguerias["a"], huellas=["h2"], sesiones=_sesiones(3))
    assert error.value.code == "42501", error.value

    with pytest.raises(APIError) as error:
        admin_a.table(TABLA).insert({"drogueria_id": droguerias["a"], "sesiones": _sesiones(1), "contador": 1,
                                     "primera_sesion_at": ENERO, "ultima_sesion_at": ENERO}).execute()
    assert error.value.code == "42501", error.value

    # UPDATE is not granted either: the open notice stays as it was.
    with pytest.raises(APIError) as error:
        admin_a.table(TABLA).update({"estado": "cerrado", "cerrado_at": MARZO}).eq("id", aviso_a).execute()
    assert error.value.code == "42501", error.value
    assert _aviso(service_client, aviso_a)["estado"] == "abierto"


def test_un_superadmin_lee_los_avisos_de_todas_las_droguerias(service_client, droguerias, crear_usuario_autenticado):
    # Verifier focus (a): mismo_tenant lets a superadmin read every droguería (the 3.9c list needs it); still no
    # EXECUTE for authenticated.
    aviso_a = _registrar(service_client, droguerias["a"], huellas=["h1"], sesiones=_sesiones(3))["aviso_id"]
    aviso_b = _registrar(service_client, droguerias["b"], huellas=["h1"], sesiones=_sesiones(3))["aviso_id"]
    _, superadmin = crear_usuario_autenticado(rol="superadmin", drogueria_id=None)

    ids = {f["id"] for f in superadmin.table(TABLA).select("id").execute().data}

    assert {aviso_a, aviso_b} <= ids
    with pytest.raises(APIError) as error:
        _registrar(superadmin, droguerias["a"], huellas=["h2"], sesiones=_sesiones(3))
    assert error.value.code == "42501", error.value


def test_la_pantalla_lista_los_abiertos_y_cierra_solo_un_aviso_abierto(service_client, droguerias):
    # Task 3.9c (odd/tasks/comparativas-3-9c-pantalla-avisos.md T2, S1, S4) against the test project: the list has
    # the open notices of every droguería and no closed or merged one; closing sets estado, cerrado_at and
    # cerrado_por, a second close is a 404 that changes nothing, and the closed notice absorbs no more sessions.
    from services.presupuestacion.core.exceptions import NotFoundError
    from services.presupuestacion.notificaciones.formatos_sin_clasificar import (
        cerrar_aviso_para_endpoint,
        listar_avisos_abiertos_para_endpoint,
    )

    aviso_a = _registrar(service_client, droguerias["a"], huellas=["h1"], sesiones=_sesiones(3))["aviso_id"]
    aviso_b = _registrar(service_client, droguerias["b"], huellas=["h1"], sesiones=_sesiones(3))["aviso_id"]
    fusionado = _registrar(service_client, droguerias["a"], claves=["k1"], sesiones=_sesiones(3))["aviso_id"]
    _registrar(service_client, droguerias["a"], huellas=["h1"], claves=["k1"], sesiones=_sesiones(1))
    cerrador = str(uuid.uuid4())

    ids = [a["id"] for a in listar_avisos_abiertos_para_endpoint()]
    assert aviso_a in ids and aviso_b in ids
    assert fusionado not in ids

    cerrado = cerrar_aviso_para_endpoint(aviso_id=aviso_a, usuario_id=cerrador)

    assert (cerrado["id"], cerrado["estado"], cerrado["cerrado_por"]) == (aviso_a, "cerrado", cerrador)
    assert cerrado["cerrado_at"] is not None
    assert aviso_a not in [a["id"] for a in listar_avisos_abiertos_para_endpoint()]
    with pytest.raises(NotFoundError):
        cerrar_aviso_para_endpoint(aviso_id=aviso_a, usuario_id=str(uuid.uuid4()))
    assert _aviso(service_client, aviso_a)["cerrado_por"] == cerrador
    with pytest.raises(NotFoundError):
        cerrar_aviso_para_endpoint(aviso_id=fusionado, usuario_id=cerrador)
    assert _aviso(service_client, fusionado)["estado"] == "fusionado"
    nuevo = _registrar(service_client, droguerias["a"], huellas=["h1"], sesiones=_sesiones(3))
    assert nuevo["creado"] is True and nuevo["aviso_id"] != aviso_a
