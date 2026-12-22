"""Task 3.9b T3b (odd/tasks/comparativas-3-9b-aviso-formatos.md, S1, S2, S4; review of T3, R3-001..R4-004):
detectar_formatos_sin_clasificar's orchestration with the repository and crear_notificacion replaced by an in-memory
fake, no database.

What it pins: only sessions in no notice are read; a pattern below the minimum is registered only when it shares a
key with an open notice; one pattern's registration failure does not stop the others; every open notice not yet
notified is delivered to each active admin once, under a lease, skipping admins who already have it; a failed
delivery releases the lease (and a failed release does not hide the delivery error)."""

import logging
from datetime import UTC, datetime, timedelta

import pytest

from services.presupuestacion.notificaciones import formatos_sin_clasificar as modulo
from services.presupuestacion.notificaciones.formatos_sin_clasificar import (
    LEASE_NOTIFICACION,
    MINIMO_SESIONES,
    VENTANA,
    detectar_formatos_sin_clasificar,
)

AHORA = datetime(2026, 12, 16, 12, tzinfo=UTC)


def _fila(sesion: str, huella: str | None = None, clave: dict | None = None) -> dict:
    return {"session_id": sesion, "created_at": "2026-12-10T10:00:00+00:00", "huella": huella, "clave_ejes": clave}


class _Repo:
    def __init__(self, *, filas=(), abiertos=(), pendientes=(), admins=("admin-1", "admin-2")):
        self.filas = list(filas)
        self.abiertos = list(abiertos)
        self.pendientes = list(pendientes)
        self.admins = [{"id": a} for a in admins]
        self.lecturas: list[dict] = []
        self.registros: list[dict] = []
        self.turnos: list[str] = []
        self.marcados: list[str] = []
        self.soltados: list[str] = []
        self.enviadas: list[tuple[str, str]] = []
        self.ya_notificados: set[tuple[str, str]] = set()
        self.falla_registro: set[str] = set()
        self.falla_envio: set[str] = set()
        self.falla_soltar = False
        self.turno_ocupado = False
        self.fusionados: dict[str, list[str]] = {}

    def instalar(self, monkeypatch):
        for nombre in ("listar_sesiones_sin_aviso", "claves_de_avisos_abiertos", "registrar_aviso_formato",
                       "avisos_pendientes_de_notificar", "tomar_turno_notificacion", "marcar_aviso_notificado",
                       "soltar_turno_notificacion", "admin_ya_notificado", "listar_admins_activos",
                       "avisos_fusionados_en"):
            monkeypatch.setattr(modulo.repo, nombre, getattr(self, nombre))
        monkeypatch.setattr(modulo, "crear_notificacion", self.crear_notificacion)
        return self

    def listar_sesiones_sin_aviso(self, _client, *, drogueria_id, desde):
        self.lecturas.append({"drogueria_id": drogueria_id, "desde": desde})
        return self.filas

    def claves_de_avisos_abiertos(self, _client, *, drogueria_id):
        return self.abiertos

    def registrar_aviso_formato(self, _client, **kwargs):
        self.registros.append(kwargs)
        if self.falla_registro.intersection(kwargs["huellas"]):
            raise RuntimeError("lock timeout")
        return {"aviso_id": f"aviso-{len(self.registros)}", "creado": True, "contador": len(kwargs["sesiones"]),
                "notificado": False}

    def avisos_pendientes_de_notificar(self, _client, *, drogueria_id):
        return [a for a in self.pendientes if a["id"] not in self.marcados]

    def tomar_turno_notificacion(self, _client, *, aviso_id, plazo):
        # Verifier advisory 3: the lease is taken with the database clock, the app passes only the duration.
        assert plazo == LEASE_NOTIFICACION
        if self.turno_ocupado:
            return False
        self.turnos.append(aviso_id)
        return True

    def marcar_aviso_notificado(self, _client, *, aviso_id, ahora):
        self.marcados.append(aviso_id)

    def soltar_turno_notificacion(self, _client, *, aviso_id):
        if self.falla_soltar:
            raise RuntimeError("base caída")
        self.soltados.append(aviso_id)

    def avisos_fusionados_en(self, _client, *, aviso_id):
        return self.fusionados.get(aviso_id, [])

    def admin_ya_notificado(self, _client, *, drogueria_id, destinatario_id, aviso_ids):
        return any((destinatario_id, aviso_id) in self.ya_notificados for aviso_id in aviso_ids)

    def listar_admins_activos(self, _client, *, drogueria_id):
        return self.admins

    def crear_notificacion(self, _client, *, destinatario_id, metadata, mensaje, tipo, **_kwargs):
        if destinatario_id in self.falla_envio:
            raise RuntimeError("canal caído")
        assert tipo == "formato_sin_clasificar"
        self.enviadas.append((destinatario_id, metadata["aviso_id"]))
        self.ya_notificados.add((destinatario_id, metadata["aviso_id"]))
        return {"id": "n", "mensaje": mensaje}


def _detectar():
    return detectar_formatos_sin_clasificar("cliente", drogueria_id="drog-1", ahora=AHORA)


def test_sin_sesiones_nuevas_ni_pendientes_no_registra_nada(monkeypatch):
    repo = _Repo().instalar(monkeypatch)

    assert _detectar() == []
    assert repo.lecturas == [{"drogueria_id": "drog-1", "desde": AHORA - VENTANA}]
    assert repo.registros == []
    assert repo.turnos == []


def test_tres_sesiones_nuevas_registran_un_patron_con_el_minimo(monkeypatch):
    repo = _Repo(filas=[_fila("s2", "h1"), _fila("s1", "h1"), _fila("s3", "h1")]).instalar(monkeypatch)

    [aviso] = _detectar()

    assert aviso["aviso_id"] == "aviso-1"
    [registro] = repo.registros
    assert registro["sesiones"] == ["s1", "s2", "s3"]
    assert registro["huellas"] == ["h1"]
    assert registro["minimo"] == MINIMO_SESIONES


def test_un_patron_chico_solo_se_registra_si_comparte_clave_con_un_aviso_abierto(monkeypatch):
    # Review R3-002 of T3: a new session of an open notice's pattern still counts after the window moved on.
    repo = _Repo(
        filas=[_fila("s1", "h-abierta"), _fila("s2", "h-suelta"), _fila("s3", None, {"hojas": "una"})],
        abiertos=[{"huellas": ["h-abierta"], "claves_ejes": ['{"hojas":"una"}']}],
    ).instalar(monkeypatch)

    _detectar()

    assert [r["sesiones"] for r in repo.registros] == [["s1"], ["s3"]]


def test_si_registrar_un_patron_falla_los_otros_siguen(monkeypatch, caplog):
    # Review R4-004 of T3.
    filas = [_fila(f"a{i}", "h-falla") for i in range(3)] + [_fila(f"b{i}", "h-ok") for i in range(3)]
    repo = _Repo(filas=filas).instalar(monkeypatch)
    repo.falla_registro = {"h-falla"}

    with caplog.at_level(logging.ERROR, logger=modulo.logger.name):
        avisos = _detectar()

    assert [r["huellas"] for r in repo.registros] == [["h-falla"], ["h-ok"]]
    assert [a["aviso_id"] for a in avisos] == ["aviso-2"]
    assert "lock timeout" in caplog.text


def test_un_aviso_pendiente_se_entrega_a_cada_admin_y_se_marca(monkeypatch):
    repo = _Repo(pendientes=[{"id": "av-1", "contador": 4, "huellas": ["h1"]}]).instalar(monkeypatch)

    _detectar()

    assert repo.turnos == ["av-1"]
    assert repo.enviadas == [("admin-1", "av-1"), ("admin-2", "av-1")]
    assert repo.marcados == ["av-1"]
    assert repo.soltados == []


def test_sin_admins_queda_pendiente_sin_tomar_el_turno(monkeypatch):
    repo = _Repo(pendientes=[{"id": "av-1", "contador": 3, "huellas": []}], admins=()).instalar(monkeypatch)

    _detectar()

    assert (repo.turnos, repo.marcados, repo.enviadas) == ([], [], [])


def test_si_otro_tiene_el_turno_no_entrega(monkeypatch):
    repo = _Repo(pendientes=[{"id": "av-1", "contador": 3, "huellas": []}]).instalar(monkeypatch)
    repo.turno_ocupado = True

    _detectar()

    assert (repo.enviadas, repo.marcados) == ([], [])


def test_una_entrega_parcial_no_duplica_al_reintentar(monkeypatch, caplog):
    # Reviews R3-001 / R4-001 of T3: admin-1 got it, admin-2 failed; the retry sends only to admin-2.
    repo = _Repo(pendientes=[{"id": "av-1", "contador": 3, "huellas": []}]).instalar(monkeypatch)
    repo.falla_envio = {"admin-2"}

    with caplog.at_level(logging.ERROR, logger=modulo.logger.name):
        _detectar()

    assert repo.enviadas == [("admin-1", "av-1")]
    assert (repo.soltados, repo.marcados) == (["av-1"], [])
    assert "canal caído" in caplog.text

    repo.falla_envio = set()
    _detectar()

    assert repo.enviadas == [("admin-1", "av-1"), ("admin-2", "av-1")]
    assert repo.marcados == ["av-1"]


def test_si_soltar_el_turno_falla_se_registra_el_error_de_entrega(monkeypatch, caplog):
    # Review R4-002 of T3: the release failure does not hide the delivery error; the lease expires on its own.
    repo = _Repo(pendientes=[{"id": "av-1", "contador": 3, "huellas": []}]).instalar(monkeypatch)
    repo.falla_envio = {"admin-1"}
    repo.falla_soltar = True

    with caplog.at_level(logging.ERROR, logger=modulo.logger.name):
        _detectar()

    assert "canal caído" in caplog.text
    assert "base caída" in caplog.text
    assert repo.marcados == []


def test_la_falla_de_un_aviso_no_frena_la_entrega_de_otro(monkeypatch):
    repo = _Repo(pendientes=[{"id": "av-1", "contador": 3, "huellas": []}, {"id": "av-2", "contador": 5, "huellas": []}],
                 admins=("admin-1",)).instalar(monkeypatch)

    def _falla_solo_av1(_client, *, destinatario_id, metadata, **_kwargs):
        if metadata["aviso_id"] == "av-1":
            raise RuntimeError("canal caído")
        repo.enviadas.append((destinatario_id, metadata["aviso_id"]))

    monkeypatch.setattr(modulo, "crear_notificacion", _falla_solo_av1)

    _detectar()

    assert repo.enviadas == [("admin-1", "av-2")]
    assert repo.marcados == ["av-2"]


def test_el_mensaje_lleva_el_contador_del_aviso(monkeypatch):
    repo = _Repo(pendientes=[{"id": "av-1", "contador": 7, "huellas": ["h1"]}], admins=("admin-1",))
    repo.instalar(monkeypatch)
    mensajes = []
    monkeypatch.setattr(modulo, "crear_notificacion",
                        lambda _c, *, mensaje, metadata, **_k: mensajes.append((mensaje, metadata)))

    _detectar()

    [(mensaje, metadata)] = mensajes
    assert mensaje.startswith("7 documentos tienen un formato que no encaja")
    assert metadata == {"aviso_id": "av-1", "contador": 7, "huellas": ["h1"]}


def test_el_plazo_del_turno_es_de_10_minutos():
    assert LEASE_NOTIFICACION == timedelta(minutes=10)


@pytest.mark.parametrize("ahora", [None])
def test_sin_ahora_usa_la_hora_actual(monkeypatch, ahora):
    repo = _Repo().instalar(monkeypatch)

    detectar_formatos_sin_clasificar("cliente", drogueria_id="drog-1", ahora=ahora)

    [lectura] = repo.lecturas
    assert abs((datetime.now(UTC) - VENTANA) - lectura["desde"]) < timedelta(minutes=1)


def test_si_leer_las_sesiones_falla_igual_se_entregan_los_pendientes(monkeypatch, caplog):
    # Review R4-002 of 6623b7c: delivery does not depend on the read of new sessions.
    repo = _Repo(pendientes=[{"id": "av-1", "contador": 3, "huellas": []}], admins=("admin-1",)).instalar(monkeypatch)

    def _falla(_client, **_kwargs):
        raise RuntimeError("statement timeout")

    monkeypatch.setattr(modulo.repo, "listar_sesiones_sin_aviso", _falla)

    with caplog.at_level(logging.ERROR, logger=modulo.logger.name):
        assert _detectar() == []

    assert repo.enviadas == [("admin-1", "av-1")]
    assert repo.marcados == ["av-1"]
    assert "statement timeout" in caplog.text
    assert "drogueria_id=drog-1" in caplog.text


def test_un_admin_que_recibio_un_aviso_fusionado_no_recibe_otro(monkeypatch):
    # Verifier advisory 2: av-2 reached admin-1 only, then a pattern merged av-2 (and av-3, merged into av-2 before)
    # into av-1, never notified; admin-1 is skipped, admin-2 gets av-1.
    repo = _Repo(pendientes=[{"id": "av-1", "contador": 9, "huellas": []}]).instalar(monkeypatch)
    repo.fusionados = {"av-1": ["av-2", "av-3"]}
    repo.ya_notificados = {("admin-1", "av-3")}

    _detectar()

    assert repo.enviadas == [("admin-2", "av-1")]
    assert repo.marcados == ["av-1"]
