"""Task comparativas-3-9-pendientes T1 (S2; review R3-003 of review-10985f51079d9b90): listar_avisos_abiertos pages the
open notices by their (created_at, id) key, oldest first, until an empty page, like listar_sesiones_sin_aviso, so a
PostgREST max-rows limit cannot silently truncate the superadmin screen. Fake client, no database."""

from services.presupuestacion.notificaciones import repository as repo


class _Consulta:
    def __init__(self, cliente, tabla):
        self.cliente = cliente
        self.llamada = {"tabla": tabla, "campos": None, "eq": [], "filtro": None, "orden": [], "limite": None}

    def select(self, campos):
        self.llamada["campos"] = campos
        return self

    def eq(self, columna, valor):
        self.llamada["eq"].append((columna, valor))
        return self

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

    def table(self, nombre):
        return _Consulta(self, nombre)


def _aviso(aviso_id, creado):
    return {"id": aviso_id, "estado": "abierto", "created_at": creado}


def _llamada(filtro, limite):
    return {"tabla": "formatos_sin_clasificar_avisos", "campos": repo._CAMPOS_AVISO, "eq": [("estado", "abierto")],
            "filtro": filtro, "orden": ["created_at", "id"], "limite": limite}


def test_pagina_por_clave_hasta_una_pagina_vacia(monkeypatch):
    monkeypatch.setattr(repo, "_PAGINA_SIN_AVISO", 2)
    primera = [_aviso("a1", "2026-12-01T10:00:00+00:00"), _aviso("a2", "2026-12-02T10:00:00.5+00:00")]
    segunda = [_aviso("a3", "2026-12-03T10:00:00+00:00")]
    cliente = _Cliente([primera, segunda, []])

    avisos = repo.listar_avisos_abiertos(cliente)

    assert [a["id"] for a in avisos] == ["a1", "a2", "a3"]
    assert cliente.llamadas == [
        _llamada(None, 2),
        _llamada("created_at.gt.2026-12-02T10:00:00.500000Z,and(created_at.eq.2026-12-02T10:00:00.500000Z,id.gt.a2)",
                 2),
        _llamada("created_at.gt.2026-12-03T10:00:00.000000Z,and(created_at.eq.2026-12-03T10:00:00.000000Z,id.gt.a3)",
                 2),
    ]
    assert cliente.paginas == []


def test_una_pagina_llena_sigue_leyendo(monkeypatch):
    # A full page is not the end: PostgREST's max-rows may cut a page below the requested size.
    monkeypatch.setattr(repo, "_PAGINA_SIN_AVISO", 1)
    cliente = _Cliente([[_aviso("a1", "2026-12-01T10:00:00+00:00")], [_aviso("a2", "2026-12-01T10:00:00+00:00")], []])

    assert [a["id"] for a in repo.listar_avisos_abiertos(cliente)] == ["a1", "a2"]
    assert len(cliente.llamadas) == 3
    assert cliente.llamadas[2]["filtro"] == (
        "created_at.gt.2026-12-01T10:00:00.000000Z,and(created_at.eq.2026-12-01T10:00:00.000000Z,id.gt.a2)"
    )


def test_sin_filas_lee_una_sola_vez():
    cliente = _Cliente([[]])

    assert repo.listar_avisos_abiertos(cliente) == []
    assert cliente.llamadas == [_llamada(None, repo._PAGINA_SIN_AVISO)]
