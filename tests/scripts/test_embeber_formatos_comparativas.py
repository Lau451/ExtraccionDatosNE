"""Tests for scripts/embeber_formatos_comparativas.py (odd comparativas-3-7-similitud T3, S5, S6): the backfill
of formatos_documento.embedding. A fake Supabase client and a fake embedder: never Gemini, never a database."""

from typing import Any

import pytest

from scripts import embeber_formatos_comparativas as ef
from services.extraccion.comparativas_agente.embeddings import MODELO_EMBEDDING, vector_literal

_SELECCION = f"embedding.is.null,embedding_modelo.neq.{MODELO_EMBEDDING}"


class _Respuesta:
    def __init__(self, data):
        self.data = data


class _Consulta:
    def __init__(self, cliente: "_ClienteFalso", tabla: str):
        self.cliente = cliente
        self.registro: dict[str, Any] = {"tabla": tabla, "op": None, "filtros": [], "or": None, "rango": None}

    def select(self, columnas):
        self.registro.update(op="select", columnas=columnas)
        return self

    def update(self, campos):
        self.registro.update(op="update", campos=campos)
        return self

    def eq(self, columna, valor):
        self.registro["filtros"].append((columna, valor))
        return self

    def or_(self, filtro):
        self.registro["or"] = filtro
        return self

    def order(self, columna):
        self.registro["orden"] = columna
        return self

    def range(self, desde, hasta):
        self.registro["rango"] = (desde, hasta)
        return self

    def execute(self):
        return self.cliente.ejecutar(self.registro)


class _ClienteFalso:
    """formatos_documento in memory. The select applies the drogueria_id filter and the or_ the script
    sends (embedding null or another model), ordered by id and paged by range."""

    def __init__(self, formatos):
        self.formatos = [dict(f) for f in formatos]
        self.consultas: list[dict[str, Any]] = []

    def table(self, nombre):
        return _Consulta(self, nombre)

    def ejecutar(self, registro):
        self.consultas.append(registro)
        assert registro["tabla"] == "formatos_documento"
        filas = [f for f in self.formatos if all(f.get(c) == v for c, v in registro["filtros"])]
        if registro["op"] == "select":
            assert registro["or"] == _SELECCION
            filas = [
                f for f in filas if f["embedding"] is None or f["embedding_modelo"] != MODELO_EMBEDDING
            ]
            filas.sort(key=lambda f: f["id"])
            desde, hasta = registro["rango"]
            columnas = [c.strip() for c in registro["columnas"].split(",")]
            return _Respuesta([{c: f[c] for c in columnas} for f in filas[desde : hasta + 1]])
        if registro["op"] == "update":
            for fila in filas:
                fila.update(registro["campos"])
            return _Respuesta([dict(f) for f in filas])
        raise AssertionError(f"operación inesperada: {registro['op']}")


def _formato(id_, drogueria_id="drogueria-1", embedding=None, modelo=None, descripcion=None):
    return {
        "id": id_,
        "drogueria_id": drogueria_id,
        "descripcion": descripcion or f"descripcion {id_}",
        "embedding": embedding,
        "embedding_modelo": modelo,
    }


_FORMATOS = [
    _formato("f1"),  # never embedded
    _formato("f2", embedding="[0.5]", modelo=MODELO_EMBEDDING),  # already current: not selected
    _formato("f3", embedding="[0.1]", modelo="gemini-embedding-001"),  # another model: re-embedded
    _formato("f4", drogueria_id="drogueria-2"),  # another droguería
]


class _EmbebedorFalso:
    def __init__(self, fallan=()):
        self.llamadas: list[str] = []
        self.fallan = set(fallan)

    def __call__(self, descripcion):
        self.llamadas.append(descripcion)
        if descripcion in self.fallan:
            raise RuntimeError("Gemini caído")
        return [float(len(self.llamadas)), 0.25]


def _updates(cliente):
    return [c for c in cliente.consultas if c["op"] == "update"]


def test_embebe_las_filas_sin_embedding_o_de_otro_modelo(capsys):
    cliente = _ClienteFalso(_FORMATOS)
    embeber = _EmbebedorFalso()

    codigo = ef.main([], client=cliente, embeber=embeber)

    assert codigo == 0
    assert embeber.llamadas == ["descripcion f1", "descripcion f3", "descripcion f4"]
    [select, *_] = cliente.consultas
    assert select["op"] == "select"
    assert select["columnas"] == "id, drogueria_id, descripcion"
    assert select["filtros"] == []
    actualizados = {f["id"]: f for f in cliente.formatos}
    assert actualizados["f1"]["embedding"] == vector_literal([1.0, 0.25])
    assert actualizados["f3"]["embedding"] == vector_literal([2.0, 0.25])
    assert actualizados["f4"]["embedding"] == vector_literal([3.0, 0.25])
    assert all(actualizados[i]["embedding_modelo"] == MODELO_EMBEDDING for i in ("f1", "f3", "f4"))
    assert actualizados["f2"] == _formato("f2", embedding="[0.5]", modelo=MODELO_EMBEDDING)
    salida = capsys.readouterr().out
    assert "pendientes: 3" in salida
    assert "embebidos: 3" in salida
    assert "fallidos: 0" in salida


def test_update_lleva_los_dos_campos_y_filtra_por_id_y_drogueria():
    cliente = _ClienteFalso([_formato("f1")])

    ef.main([], client=cliente, embeber=_EmbebedorFalso())

    [update] = _updates(cliente)
    assert update["campos"] == {"embedding": vector_literal([1.0, 0.25]), "embedding_modelo": MODELO_EMBEDDING}
    assert update["filtros"] == [("id", "f1"), ("drogueria_id", "drogueria-1")]


def test_una_fila_que_falla_se_salta_y_se_cuenta(capsys):
    cliente = _ClienteFalso(_FORMATOS)
    embeber = _EmbebedorFalso(fallan={"descripcion f3"})

    codigo = ef.main([], client=cliente, embeber=embeber)

    assert codigo == 0
    assert embeber.llamadas == ["descripcion f1", "descripcion f3", "descripcion f4"]
    assert [u["filtros"][0] for u in _updates(cliente)] == [("id", "f1"), ("id", "f4")]
    f3 = next(f for f in cliente.formatos if f["id"] == "f3")
    assert f3 == _formato("f3", embedding="[0.1]", modelo="gemini-embedding-001")
    salida = capsys.readouterr().out
    assert "pendientes: 3" in salida
    assert "embebidos: 2" in salida
    assert "fallidos: 1" in salida
    assert "f3" in salida and "RuntimeError" in salida


def test_dry_run_no_embebe_ni_escribe(capsys):
    cliente = _ClienteFalso(_FORMATOS)
    embeber = _EmbebedorFalso()

    codigo = ef.main(["--dry-run"], client=cliente, embeber=embeber)

    assert codigo == 0
    assert embeber.llamadas == []
    assert _updates(cliente) == []
    assert cliente.formatos == _FORMATOS
    salida = capsys.readouterr().out
    for id_ in ("f1", "f3", "f4"):
        assert id_ in salida
    assert "f2" not in salida
    assert "pendientes: 3" in salida
    assert "embebidos: 0" in salida
    assert "fallidos: 0" in salida


def test_filtro_por_drogueria():
    cliente = _ClienteFalso(_FORMATOS)
    embeber = _EmbebedorFalso()

    ef.main(["--drogueria", "drogueria-2"], client=cliente, embeber=embeber)

    assert all(("drogueria_id", "drogueria-2") in c["filtros"] for c in cliente.consultas)
    assert embeber.llamadas == ["descripcion f4"]
    assert [u["filtros"] for u in _updates(cliente)] == [[("id", "f4"), ("drogueria_id", "drogueria-2")]]


def test_lee_todas_las_paginas_antes_de_escribir(monkeypatch):
    monkeypatch.setattr(ef, "TAMANO_PAGINA", 2)
    cliente = _ClienteFalso([_formato(f"f{i}") for i in range(5)])
    embeber = _EmbebedorFalso()

    ef.main([], client=cliente, embeber=embeber)

    ops = [c["op"] for c in cliente.consultas]
    assert ops == ["select", "select", "select", "update", "update", "update", "update", "update"]
    assert [c["rango"] for c in cliente.consultas if c["op"] == "select"] == [(0, 1), (2, 3), (4, 5)]
    assert len(embeber.llamadas) == 5


def test_sin_pendientes_no_embebe_nada(capsys):
    cliente = _ClienteFalso([_formato("f2", embedding="[0.5]", modelo=MODELO_EMBEDDING)])
    embeber = _EmbebedorFalso()

    assert ef.main([], client=cliente, embeber=embeber) == 0

    assert embeber.llamadas == []
    assert _updates(cliente) == []
    assert "pendientes: 0" in capsys.readouterr().out


def test_drogueria_sin_valor_es_error_de_uso():
    with pytest.raises(SystemExit) as exc:
        ef.main(["--drogueria"], client=_ClienteFalso([]), embeber=_EmbebedorFalso())
    assert exc.value.code == 2
