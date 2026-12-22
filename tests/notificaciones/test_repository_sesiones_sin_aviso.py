"""Task 3.9b (odd/tasks/comparativas-3-9b-aviso-formatos.md; review R3-003 of 6623b7c): listar_sesiones_sin_aviso
pages sesiones_sin_aviso by its (created_at, session_id) key, not by offset, so sessions absorbed into a notice by a
concurrent validation between two pages cannot shift the remaining rows out of this read. Fake client, no database."""

from datetime import UTC, datetime

from services.presupuestacion.notificaciones import repository as repo


class _Rpc:
    def __init__(self, cliente, nombre, params):
        self.cliente, self.llamada = cliente, {"nombre": nombre, "params": params, "filtro": None, "orden": [],
                                                "limite": None}

    def or_(self, expresion):
        self.llamada["filtro"] = expresion
        return self

    def order(self, columna):
        self.llamada["orden"].append(columna)
        return self

    def limit(self, n):
        self.llamada["limite"] = n
        return self

    def execute(self):
        self.cliente.llamadas.append(self.llamada)
        return type("R", (), {"data": self.cliente.paginas.pop(0)})()


class _Cliente:
    def __init__(self, paginas):
        self.paginas, self.llamadas = list(paginas), []

    def rpc(self, nombre, params):
        return _Rpc(self, nombre, params)


def _fila(sesion, creada):
    return {"session_id": sesion, "created_at": creada, "huella": None, "clave_ejes": None}


def test_pagina_por_clave_hasta_una_pagina_vacia(monkeypatch):
    monkeypatch.setattr(repo, "_PAGINA_SIN_AVISO", 2)
    primera = [_fila("s1", "2026-12-01T10:00:00+00:00"), _fila("s2", "2026-12-02T10:00:00.5+00:00")]
    segunda = [_fila("s3", "2026-12-03T10:00:00+00:00")]
    cliente = _Cliente([primera, segunda, []])

    filas = repo.listar_sesiones_sin_aviso(cliente, drogueria_id="drog-1", desde=datetime(2026, 9, 17, tzinfo=UTC))

    assert [f["session_id"] for f in filas] == ["s1", "s2", "s3"]
    params = {"p_drogueria_id": "drog-1", "p_desde": "2026-09-17T00:00:00.000000Z"}
    assert cliente.llamadas == [
        {"nombre": "sesiones_sin_aviso", "params": params, "filtro": None,
         "orden": ["created_at", "session_id"], "limite": 2},
        {"nombre": "sesiones_sin_aviso", "params": params,
         "filtro": "created_at.gt.2026-12-02T10:00:00.500000Z,"
                   "and(created_at.eq.2026-12-02T10:00:00.500000Z,session_id.gt.s2)",
         "orden": ["created_at", "session_id"], "limite": 2},
        {"nombre": "sesiones_sin_aviso", "params": params,
         "filtro": "created_at.gt.2026-12-03T10:00:00.000000Z,"
                   "and(created_at.eq.2026-12-03T10:00:00.000000Z,session_id.gt.s3)",
         "orden": ["created_at", "session_id"], "limite": 2},
    ]


def test_sin_filas_lee_una_sola_vez():
    cliente = _Cliente([[]])

    assert repo.listar_sesiones_sin_aviso(cliente, drogueria_id="d", desde=datetime(2026, 1, 1, tzinfo=UTC)) == []
    assert len(cliente.llamadas) == 1
