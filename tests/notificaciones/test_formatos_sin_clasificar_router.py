"""Task 3.9c T1 (odd/tasks/comparativas-3-9c-pantalla-avisos.md, S1-S4): the superadmin endpoints over
formatos_sin_clasificar_avisos. GET /notificaciones/formatos-sin-clasificar lists the open notices of every
droguería, oldest first; PATCH /notificaciones/formatos-sin-clasificar/{aviso_id}/cerrar closes one open notice
(estado 'cerrado', cerrado_at, cerrado_por = caller) and gives 404 otherwise. Both need the capability
`formatos_sin_clasificar.gestionar` (superadmin only).

Unit tests: the user is injected with dependency_overrides and the repository is replaced by an in-memory table, so
they run without Supabase. A recording fake client pins the conditional UPDATE the repository sends."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.presupuestacion.core.auth import UsuarioPerfil, get_current_user
from services.presupuestacion.notificaciones import formatos_sin_clasificar as modulo
from services.presupuestacion.notificaciones import repository as repo
from services.presupuestacion.notificaciones.router import router
from services.shared.exceptions import register_exception_handlers
from services.shared.permisos import roles_con

URL = "/notificaciones/formatos-sin-clasificar"
VIEJO = "11111111-1111-1111-1111-111111111111"
NUEVO = "22222222-2222-2222-2222-222222222222"
CERRADO = "33333333-3333-3333-3333-333333333333"
INEXISTENTE = "44444444-4444-4444-4444-444444444444"
SERVICE_CLIENT = object()


def _aviso(aviso_id: str, *, drogueria_id: str, estado: str = "abierto", dia: int = 1) -> dict:
    return {
        "id": aviso_id,
        "drogueria_id": drogueria_id,
        "estado": estado,
        "contador": 3,
        "huellas": [f"huella-{aviso_id[:4]}"],
        "claves_ejes": ['{"layout":"mixto"}'],
        "sesiones": ["s1", "s2", "s3"],
        "primera_sesion_at": f"2026-12-{dia:02d}T10:00:00+00:00",
        "ultima_sesion_at": f"2026-12-{dia + 2:02d}T10:00:00+00:00",
        "created_at": f"2026-12-{dia + 2:02d}T10:05:00+00:00",
        "cerrado_at": "2026-12-20T10:00:00+00:00" if estado == "cerrado" else None,
        "cerrado_por": "otro-superadmin" if estado == "cerrado" else None,
    }


@dataclass
class Tabla:
    """In-memory formatos_sin_clasificar_avisos: the rows by id and the clients the repository was called with."""

    filas: dict[str, dict]
    clientes: list[object] = field(default_factory=list)


@pytest.fixture
def tabla(monkeypatch) -> Tabla:
    filas = {
        NUEVO: _aviso(NUEVO, drogueria_id="d-b", dia=10),
        VIEJO: _aviso(VIEJO, drogueria_id="d-a", dia=1),
        CERRADO: _aviso(CERRADO, drogueria_id="d-a", estado="cerrado", dia=5),
    }
    tabla = Tabla(filas=filas)
    clientes = tabla.clientes

    def _listar(client):
        clientes.append(client)
        abiertos = [f for f in filas.values() if f["estado"] == "abierto"]
        return sorted(abiertos, key=lambda f: f["created_at"])

    def _cerrar(client, *, aviso_id, cerrado_por, ahora):
        clientes.append(client)
        fila = filas.get(aviso_id)
        if fila is None or fila["estado"] != "abierto":
            return None
        fila.update(estado="cerrado", cerrado_at=ahora.isoformat(), cerrado_por=cerrado_por)
        return dict(fila)

    monkeypatch.setattr(modulo, "get_service_client", lambda: SERVICE_CLIENT)
    monkeypatch.setattr(repo, "listar_avisos_abiertos", _listar)
    monkeypatch.setattr(repo, "cerrar_aviso", _cerrar)
    return tabla


def _cliente(rol: str, usuario_id: str = "super-1") -> TestClient:
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: UsuarioPerfil(id=usuario_id, drogueria_id=None, rol=rol)
    return TestClient(app)


def test_la_capacidad_es_solo_del_superadmin():
    assert roles_con("formatos_sin_clasificar.gestionar") == frozenset({"superadmin"})


def test_el_superadmin_lista_los_avisos_abiertos_de_todas_las_droguerias_del_mas_viejo_al_mas_nuevo(tabla):
    respuesta = _cliente("superadmin").get(URL)

    assert respuesta.status_code == 200, respuesta.text
    cuerpo = respuesta.json()
    assert [a["id"] for a in cuerpo] == [VIEJO, NUEVO]
    assert {a["drogueria_id"] for a in cuerpo} == {"d-a", "d-b"}
    assert set(cuerpo[0]) >= {
        "id", "drogueria_id", "contador", "huellas", "claves_ejes",
        "primera_sesion_at", "ultima_sesion_at", "created_at",
    }
    assert cuerpo[0]["contador"] == 3
    assert cuerpo[0]["huellas"] == ["huella-1111"]
    assert cuerpo[0]["claves_ejes"] == ['{"layout":"mixto"}']
    assert tabla.clientes == [SERVICE_CLIENT]


def test_el_superadmin_cierra_un_aviso_abierto_y_queda_como_quien_lo_cerro(tabla):
    antes = datetime.now(UTC)

    respuesta = _cliente("superadmin", usuario_id="super-7").patch(f"{URL}/{VIEJO}/cerrar")

    assert respuesta.status_code == 200, respuesta.text
    cuerpo = respuesta.json()
    assert cuerpo["id"] == VIEJO
    assert cuerpo["estado"] == "cerrado"
    assert cuerpo["cerrado_por"] == "super-7"
    cerrado_at = datetime.fromisoformat(cuerpo["cerrado_at"])
    assert cerrado_at.tzinfo is not None and cerrado_at >= antes
    assert tabla.filas[VIEJO]["estado"] == "cerrado"
    assert tabla.filas[VIEJO]["cerrado_por"] == "super-7"
    assert tabla.clientes == [SERVICE_CLIENT]
    # A closed notice leaves the list.
    assert [a["id"] for a in _cliente("superadmin").get(URL).json()] == [NUEVO]


@pytest.mark.parametrize("aviso_id", [CERRADO, INEXISTENTE])
def test_cerrar_un_aviso_que_no_esta_abierto_da_404_y_no_cambia_nada(tabla, aviso_id):
    antes = {k: dict(v) for k, v in tabla.filas.items()}

    respuesta = _cliente("superadmin").patch(f"{URL}/{aviso_id}/cerrar")

    assert respuesta.status_code == 404, respuesta.text
    assert tabla.filas == antes


def test_un_id_que_no_es_uuid_da_422_sin_tocar_la_base(tabla):
    respuesta = _cliente("superadmin").patch(f"{URL}/no-es-uuid/cerrar")

    assert respuesta.status_code == 422
    assert tabla.clientes == []


@pytest.mark.parametrize("rol", sorted({"admin", "gerencia", "lider_comercial", "comercial", "compras", "sistema"}))
def test_los_demas_roles_reciben_403_al_listar_y_al_cerrar(tabla, rol):
    cliente = _cliente(rol)
    antes = dict(tabla.filas[VIEJO])

    assert cliente.get(URL).status_code == 403
    assert cliente.patch(f"{URL}/{VIEJO}/cerrar").status_code == 403
    assert tabla.filas[VIEJO] == antes
    assert tabla.clientes == []


class _Consulta:
    def __init__(self, registro: list, paginas: list[list[dict]]):
        self._registro = registro
        self._paginas = paginas

    def __getattr__(self, nombre):
        def _paso(*args, **kwargs):
            self._registro.append((nombre, args, kwargs))
            return self

        return _paso

    def execute(self):
        return type("Respuesta", (), {"data": self._paginas.pop(0)})()


class _ClienteGrabador:
    """Each execute() answers the next page of the queue: the given rows, then an empty page (S2: listar_avisos_abiertos
    reads until an empty page)."""

    def __init__(self, filas: list[dict]):
        self.registro: list = []
        self._paginas = [filas, []]

    def table(self, nombre):
        self.registro.append(("table", (nombre,), {}))
        return _Consulta(self.registro, self._paginas)


def test_el_repositorio_lista_solo_abiertos_ordenados_por_created_at():
    fila = {"id": VIEJO, "created_at": "2026-12-01T10:00:00+00:00"}
    cliente = _ClienteGrabador([fila])

    assert repo.listar_avisos_abiertos(cliente) == [fila]

    pasos = [(n, a) for n, a, _ in cliente.registro]
    assert ("table", ("formatos_sin_clasificar_avisos",)) in pasos
    assert ("eq", ("estado", "abierto")) in pasos
    assert ("order", ("created_at",)) in pasos


def test_el_repositorio_cierra_con_un_update_condicionado_a_abierto():
    ahora = datetime(2026, 12, 22, 15, 0, tzinfo=UTC)
    cliente = _ClienteGrabador([{"id": VIEJO, "estado": "cerrado"}])

    assert repo.cerrar_aviso(cliente, aviso_id=VIEJO, cerrado_por="super-7", ahora=ahora) == {
        "id": VIEJO, "estado": "cerrado"
    }

    [update] = [a for n, a, _ in cliente.registro if n == "update"]
    assert update[0]["estado"] == "cerrado"
    assert update[0]["cerrado_por"] == "super-7"
    assert datetime.fromisoformat(update[0]["cerrado_at"].replace("Z", "+00:00")) == ahora
    pasos = [(n, a) for n, a, _ in cliente.registro]
    assert ("eq", ("id", VIEJO)) in pasos
    assert ("eq", ("estado", "abierto")) in pasos


def test_el_repositorio_devuelve_none_si_el_update_no_toco_filas():
    cliente = _ClienteGrabador([])

    assert repo.cerrar_aviso(
        cliente, aviso_id=INEXISTENTE, cerrado_por="super-7", ahora=datetime.now(UTC)
    ) is None
