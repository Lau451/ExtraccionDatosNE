"""comparativas stage 3a (odd/tasks/comparativas-etapa-3a-correcciones.md S3, S4): validating a
comparativa stores the difference between the extracted rows shown (top 3 per renglón of the
CSV) and the confirmed rows in `extraccion_correcciones`; saving it never makes the validation
fail, and other document types store nothing."""

import csv
import logging
from typing import Any

import pytest

from services.presupuestacion.extraccion import repository as repo
from services.presupuestacion.extraccion import service
from services.presupuestacion.extraccion.service import validar_extraccion

_COLUMNAS = ["renglon", "proveedor", "marca", "precio", "cliente"]

# B is 4th in renglón 1: it is not shown, so it is not part of the extracted rows.
_CSV = [
    {"renglon": "1", "proveedor": "Alfa SA", "marca": "JELCO", "precio": "10", "cliente": "H"},
    {"renglon": "1", "proveedor": "Beta", "marca": "", "precio": "40", "cliente": "H"},
    {"renglon": "1", "proveedor": "Gamma", "marca": "", "precio": "20", "cliente": "H"},
    {"renglon": "1", "proveedor": "Delta", "marca": "", "precio": "30", "cliente": "H"},
    {"renglon": "2", "proveedor": "Alfa SA", "marca": "", "precio": "5.5", "cliente": "H"},
]


def _escribir_csv(tmp_path, filas, columnas=_COLUMNAS) -> str:
    path = tmp_path / "extraccion.csv"
    with open(path, "w", newline="", encoding="utf-8") as archivo:
        writer = csv.DictWriter(archivo, fieldnames=columnas, delimiter=";")
        writer.writeheader()
        writer.writerows(filas)
    return str(path)


class _Entorno:
    """validar_extraccion with the repository mocked: records what it writes, no DB."""

    def __init__(self, monkeypatch, csv_path: str, document_type: str = "comparativa"):
        self.extraccion: dict[str, Any] = {
            "id": "extraction-1",
            "drogueria_id": "drogueria-1",
            "document_type": document_type,
            "csv_disk_path": csv_path,
            "validado": False,
            "status": "completed",
        }
        self.actualizaciones: list[dict[str, Any]] = []
        self.correcciones: list[dict[str, Any]] = []
        self.materializadas: list[Any] = []
        monkeypatch.setattr(repo, "buscar_extraction_result", lambda *a, **k: self.extraccion)
        monkeypatch.setattr(service, "_resolver_proceso_comercial_id", lambda *a, **k: "proceso-1")
        monkeypatch.setattr(
            repo, "buscar_proceso_comercial", lambda *a, **k: {"id": "proceso-1", "cliente_id": "c-1"}
        )
        monkeypatch.setattr(service, "_materializar_comparativa", self._materializar_comparativa)
        monkeypatch.setattr(service, "_materializar_licitacion", self._materializar_licitacion)
        monkeypatch.setattr(repo, "actualizar_extraction_result", self._actualizar)
        monkeypatch.setattr(repo, "insertar_extraccion_correccion", self._insertar_correccion)

    def _materializar_comparativa(self, _client, *, filas_override, **_):
        self.materializadas.append(filas_override)
        return "comparativa-1", 3, False

    def _materializar_licitacion(self, _client, **_):
        return 2

    def _actualizar(self, _client, *, extraction_id, campos):
        self.actualizaciones.append({"extraction_id": extraction_id, **campos})
        return {"id": extraction_id, **campos}

    def _insertar_correccion(self, _client, fila):
        self.correcciones.append(fila)
        return {"id": "correccion-1", **fila}


def _validar(filas_override=None):
    return validar_extraccion(
        "service-client",
        extraction_id="extraction-1",
        usuario_id="usuario-1",
        proceso_comercial_id="proceso-1",
        filas_override=filas_override,
    )


def _resultado_esperado(filas_creadas=3, document_type="comparativa", comparativa_id="comparativa-1"):
    return {
        "extraction_id": "extraction-1",
        "document_type": document_type,
        "proceso_comercial_id": "proceso-1",
        "filas_creadas": filas_creadas,
        "comparativa_id": comparativa_id,
        "reemplazo_version_anterior": False,
        "orden_compra_id": None,
        "entregas_creadas": 0,
        "renglones_sin_producto": 0,
        "extracciones_validadas": 1,
    }


def test_validar_comparativa_con_filas_editadas_guarda_la_diferencia(tmp_path, monkeypatch):
    entorno = _Entorno(monkeypatch, _escribir_csv(tmp_path, _CSV))
    editadas = [
        {"renglon": "1", "proveedor": "Alfa SA", "marca": "JELCO", "precio": "10"},
        {"renglon": "1", "proveedor": "Gamma", "marca": "", "precio": "21"},
        # Delta (renglón 1) removed by the user.
        {"renglon": "2", "proveedor": "Alfa SA", "marca": "", "precio": "5.5"},
        {"renglon": "3", "proveedor": "Beta", "marca": "", "precio": "7"},
    ]

    resultado = _validar(editadas)

    assert resultado.model_dump() == _resultado_esperado()
    assert entorno.correcciones == [
        {
            "drogueria_id": "drogueria-1",
            "extraction_id": "extraction-1",
            "formato_id": None,
            "filas_agregadas": [
                {"renglon": "3", "proveedor": "Beta", "precio": "7", "marca": ""}
            ],
            "filas_eliminadas": [
                {"renglon": "1", "proveedor": "Delta", "precio": "30", "marca": ""}
            ],
            "filas_modificadas": [
                {
                    "clave": {"renglon": "1", "proveedor": "gamma"},
                    "campo": "precio",
                    "antes": "20",
                    "despues": "21",
                }
            ],
            "clases_error": ["oferta_faltante", "oferta_inventada", "precio_distinto"],
            "sin_cambios": False,
            "validado_por": "usuario-1",
        }
    ]


def test_validar_comparativa_sin_filas_editadas_guarda_sin_cambios(tmp_path, monkeypatch):
    entorno = _Entorno(monkeypatch, _escribir_csv(tmp_path, _CSV))

    resultado = _validar()

    assert resultado.model_dump() == _resultado_esperado()
    assert entorno.materializadas == [None]
    assert entorno.correcciones == [
        {
            "drogueria_id": "drogueria-1",
            "extraction_id": "extraction-1",
            "formato_id": None,
            "filas_agregadas": [],
            "filas_eliminadas": [],
            "filas_modificadas": [],
            "clases_error": [],
            "sin_cambios": True,
            "validado_por": "usuario-1",
        }
    ]


def test_validar_comparativa_con_las_mismas_filas_enviadas_guarda_sin_cambios(tmp_path, monkeypatch):
    entorno = _Entorno(monkeypatch, _escribir_csv(tmp_path, _CSV))
    # The top 3 shown, sent back untouched (Beta, 4th in renglón 1, was never shown).
    mostradas = [
        {k: v for k, v in fila.items() if k != "cliente"}
        for fila in (_CSV[0], _CSV[2], _CSV[3], _CSV[4])
    ]

    _validar(mostradas)

    assert [c["sin_cambios"] for c in entorno.correcciones] == [True]
    assert entorno.correcciones[0]["clases_error"] == []


def test_proveedor_que_cotiza_fuera_del_top_3_cuenta_como_del_documento(tmp_path, monkeypatch):
    # Beta only quotes 4th in renglón 1 (not shown), but it quotes in the document.
    entorno = _Entorno(monkeypatch, _escribir_csv(tmp_path, _CSV))
    editadas = [
        {k: v for k, v in fila.items() if k != "cliente"} for fila in (_CSV[0], _CSV[2], _CSV[3])
    ] + [{"renglon": "2", "proveedor": "Beta", "marca": "", "precio": "5.50"}]

    _validar(editadas)

    [correccion] = entorno.correcciones
    assert correccion["filas_modificadas"] == [
        {
            "clave": {"renglon": "2", "proveedor": "alfa"},
            "campo": "proveedor",
            "antes": "Alfa SA",
            "despues": "Beta",
        }
    ]
    assert correccion["clases_error"] == ["columna_corrida"]


@pytest.mark.parametrize("document_type", ["licitacion", "cotizacion"])
def test_validar_licitacion_o_cotizacion_no_guarda_correcciones(tmp_path, monkeypatch, document_type):
    filas = [{"item": "1", "cantidad": "1", "descripcion": "Gasa"}]
    entorno = _Entorno(
        monkeypatch,
        _escribir_csv(tmp_path, filas, ["item", "cantidad", "descripcion"]),
        document_type=document_type,
    )

    resultado = _validar()

    assert resultado.model_dump() == _resultado_esperado(
        filas_creadas=2, document_type=document_type, comparativa_id=None
    )
    assert entorno.correcciones == []


def test_si_guardar_la_correccion_falla_la_validacion_no_cambia(tmp_path, monkeypatch, caplog):
    entorno = _Entorno(monkeypatch, _escribir_csv(tmp_path, _CSV))

    def _falla(_client, fila):
        raise RuntimeError("PostgREST caído")

    monkeypatch.setattr(repo, "insertar_extraccion_correccion", _falla)

    with caplog.at_level(logging.ERROR, logger=service.logger.name):
        resultado = _validar()

    assert resultado.model_dump() == _resultado_esperado()
    assert len(entorno.actualizaciones) == 1
    assert entorno.actualizaciones[0]["validado"] is True
    assert entorno.actualizaciones[0]["validado_por"] == "usuario-1"
    [registro] = [r for r in caplog.records if "extraction_id=extraction-1" in r.getMessage()]
    assert registro.levelno == logging.ERROR
    assert registro.exc_info is not None
    assert "PostgREST caído" in str(registro.exc_info[1])


def test_si_el_csv_no_se_puede_leer_la_validacion_con_filas_editadas_no_cambia(
    tmp_path, monkeypatch, caplog
):
    entorno = _Entorno(monkeypatch, str(tmp_path / "no-existe.csv"))
    editadas = [{"renglon": "1", "proveedor": "Alfa", "marca": "", "precio": "1"}]

    with caplog.at_level(logging.ERROR, logger=service.logger.name):
        resultado = _validar(editadas)

    assert resultado.model_dump() == _resultado_esperado()
    assert entorno.correcciones == []
    assert entorno.actualizaciones[0]["validado"] is True
    assert any(r.exc_info for r in caplog.records)


def test_repositorio_inserta_en_extraccion_correcciones():
    class _Consulta:
        def __init__(self):
            self.tabla = None
            self.fila = None

        def table(self, nombre):
            self.tabla = nombre
            return self

        def insert(self, fila):
            self.fila = fila
            return self

        def execute(self):
            return type("R", (), {"data": [{"id": "c-1", **self.fila}]})()

    cliente = _Consulta()

    creada = repo.insertar_extraccion_correccion(cliente, {"sin_cambios": True})

    assert cliente.tabla == "extraccion_correcciones"
    assert creada == {"id": "c-1", "sin_cambios": True}
