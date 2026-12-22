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


class _ClienteSinFuncion:
    """rpc fails as PostgREST does when tomar_turno_aviso_formato (0058) is not applied yet; records the fallback."""

    def __init__(self, filas_actualizadas):
        self.filas, self.llamadas = filas_actualizadas, []

    def rpc(self, nombre, params):
        from postgrest.exceptions import APIError

        cliente = self

        class _Falla:
            def execute(self):
                cliente.llamadas.append(("rpc", nombre))
                raise APIError({"code": "PGRST202", "message": "Could not find the function"})

        return _Falla()

    def table(self, nombre):
        cliente = self

        class _Update:
            def __init__(self):
                self.pasos = [("table", nombre)]

            def update(self, campos):
                self.pasos.append(("update", tuple(sorted(campos))))
                return self

            def eq(self, columna, valor):
                self.pasos.append(("eq", columna, valor))
                return self

            def is_(self, columna, valor):
                self.pasos.append(("is", columna, valor))
                return self

            def or_(self, expresion):
                self.pasos.append(("or", expresion.split(",")[0]))
                return self

            def execute(self):
                cliente.llamadas.append(tuple(self.pasos))
                return type("R", (), {"data": cliente.filas})()

        return _Update()


def test_sin_la_0058_el_turno_cae_al_update_con_el_reloj_de_la_app(caplog):
    # Review R3-001/R4-001 of 09aafaa: code deployed before 0058 still delivers, with the 0057 behavior, and warns.
    import logging
    from datetime import timedelta

    cliente = _ClienteSinFuncion([{"id": "av-1"}])

    with caplog.at_level(logging.WARNING, logger=repo.logger.name):
        tomado = repo.tomar_turno_notificacion(cliente, aviso_id="av-1", plazo=timedelta(minutes=10))

    assert tomado is True
    assert cliente.llamadas[0] == ("rpc", "tomar_turno_aviso_formato")
    assert cliente.llamadas[1] == (
        ("table", "formatos_sin_clasificar_avisos"), ("update", ("notificando_desde",)), ("eq", "id", "av-1"),
        ("is", "notificado_at", "null"), ("eq", "estado", "abierto"), ("or", "notificando_desde.is.null"),
    )
    assert "0058" in caplog.text


def test_sin_la_0058_y_sin_filas_no_toma_el_turno():
    from datetime import timedelta

    assert repo.tomar_turno_notificacion(_ClienteSinFuncion([]), aviso_id="av-1", plazo=timedelta(minutes=10)) is False


def test_otro_error_del_rpc_no_cae_al_respaldo():
    from datetime import timedelta

    import pytest
    from postgrest.exceptions import APIError

    class _Cliente(_ClienteSinFuncion):
        def rpc(self, nombre, params):
            class _Falla:
                def execute(self):
                    raise APIError({"code": "57014", "message": "statement timeout"})

            return _Falla()

    cliente = _Cliente([{"id": "av-1"}])
    with pytest.raises(APIError):
        repo.tomar_turno_notificacion(cliente, aviso_id="av-1", plazo=timedelta(minutes=10))
    assert cliente.llamadas == []
