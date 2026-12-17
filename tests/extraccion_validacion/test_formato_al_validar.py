"""comparativas 3.3 T2 (odd/tasks/comparativas-3-3-formato-conocido.md S5-S7): validating a comparativa
whose result trace carries `huella` and `perfil` saves its format in `formatos_documento` (insert ignoring
duplicates, never overwriting, every query filtered by drogueria_id) and writes the format id to the
correction only when the format is active. Without huella/perfil, or when saving the format fails, the
correction is stored as before with `formato_id` None and the validation is unchanged."""

import csv
import json
import logging
from typing import Any

from services.presupuestacion.extraccion import repository as repo
from services.presupuestacion.extraccion import service
from services.presupuestacion.extraccion.service import validar_extraccion

_COLUMNAS = ["renglon", "proveedor", "marca", "precio", "cliente"]
_CSV = [
    {"renglon": "1", "proveedor": "Alfa SA", "marca": "JELCO", "precio": "10", "cliente": "H"},
    {"renglon": "2", "proveedor": "Beta", "marca": "", "precio": "5.5", "cliente": "H"},
]

# PerfilEstructura dump without proveedores (the T1 trace contract, L4).
_PERFIL = {
    "layout": "proveedores_en_columnas",
    "patron_renglon": "^\\d+$",
    "columnas": {"renglon": "Reng.", "precio": "P. Unit."},
    "ubicacion_marca": "columna propia",
    "ubicacion_proveedor": "encabezado",
    "no_cotiza": ["N/C", "-"],
    "encabezados_repetidos": True,
    "tablas_partidas_entre_paginas": False,
    "numeracion_reinicia_por_seccion": False,
    "ambiguedades": [],
    "confianza": 0.9,
    "clase_documento": "comparativa",
    "marca_en": "columna_propia",
    "hojas": "una",
}

_DESCRIPCION = "\n".join(
    [
        "clase_documento: comparativa",
        "layout: proveedores_en_columnas",
        "marca_en: columna_propia",
        "hojas: una",
        "patron_renglon: ^\\d+$",
        "columnas: precio: P. Unit., renglon: Reng.",
        "ubicacion_marca: columna propia",
        "ubicacion_proveedor: encabezado",
        "no_cotiza: N/C, -",
        "encabezados_repetidos: True",
        "tablas_partidas_entre_paginas: False",
        "numeracion_reinicia_por_seccion: False",
    ]
)


class _Respuesta:
    def __init__(self, data):
        self.data = data


class _Consulta:
    def __init__(self, cliente: "_ClienteFalso", tabla: str):
        self.cliente = cliente
        self.registro: dict[str, Any] = {"tabla": tabla, "op": None, "filtros": []}

    def select(self, columnas):
        self.registro.update(op="select", columnas=columnas)
        return self

    def upsert(self, fila, *, on_conflict=None, ignore_duplicates=False):
        self.registro.update(
            op="upsert", fila=fila, on_conflict=on_conflict, ignore_duplicates=ignore_duplicates
        )
        return self

    def update(self, campos):
        self.registro.update(op="update", campos=campos)
        return self

    def insert(self, fila):
        self.registro.update(op="insert", fila=fila)
        return self

    def delete(self):
        self.registro.update(op="delete")
        return self

    def eq(self, columna, valor):
        self.registro["filtros"].append((columna, valor))
        return self

    def limit(self, _n):
        return self

    def execute(self):
        return self.cliente.ejecutar(self.registro)


class _ClienteFalso:
    """formatos_documento in memory: records every query; the upsert ignores a (drogueria_id, doc_type,
    huella) that already exists, as PostgREST with ignore_duplicates."""

    def __init__(self, formatos=None, falla: Exception | None = None):
        self.formatos: list[dict[str, Any]] = list(formatos or [])
        self.consultas: list[dict[str, Any]] = []
        self.falla = falla

    def table(self, nombre):
        return _Consulta(self, nombre)

    def ejecutar(self, registro):
        self.consultas.append(registro)
        if self.falla is not None:
            raise self.falla
        assert registro["tabla"] == "formatos_documento"
        if registro["op"] == "select":
            filas = [
                f for f in self.formatos if all(f.get(c) == v for c, v in registro["filtros"])
            ]
            return _Respuesta([{"id": f["id"], "activo": f["activo"]} for f in filas])
        if registro["op"] == "upsert":
            fila = registro["fila"]
            clave = ("drogueria_id", "doc_type", "huella")
            if not any(all(f[c] == fila[c] for c in clave) for f in self.formatos):
                self.formatos.append({"id": "formato-nuevo", "activo": True, **fila})
            return _Respuesta([])
        return _Respuesta([])


def _escribir_csv(tmp_path) -> str:
    path = tmp_path / "extraccion.csv"
    with open(path, "w", newline="", encoding="utf-8") as archivo:
        writer = csv.DictWriter(archivo, fieldnames=_COLUMNAS, delimiter=";")
        writer.writeheader()
        writer.writerows(_CSV)
    return str(path)


def _escribir_resultado(tmp_path, traza: dict[str, Any] | None) -> str:
    path = tmp_path / "resultado.json"
    contenido: dict[str, Any] = {"filas": []}
    if traza is not None:
        contenido["traza"] = traza
    path.write_text(json.dumps(contenido), encoding="utf-8")
    return str(path)


class _Entorno:
    """validar_extraccion with the repository mocked except the format functions, which run against
    the fake client."""

    def __init__(self, monkeypatch, tmp_path, traza: dict[str, Any] | None, document_type="comparativa"):
        self.extraccion: dict[str, Any] = {
            "id": "extraction-1",
            "drogueria_id": "drogueria-1",
            "document_type": document_type,
            "csv_disk_path": _escribir_csv(tmp_path),
            "resultado_path": _escribir_resultado(tmp_path, traza),
            "source_filename": "Comparativa Hospital Norte.xlsx",
            "validado": False,
            "status": "completed",
        }
        self.actualizaciones: list[dict[str, Any]] = []
        self.correcciones: list[dict[str, Any]] = []
        monkeypatch.setattr(repo, "buscar_extraction_result", lambda *a, **k: self.extraccion)
        monkeypatch.setattr(service, "_resolver_proceso_comercial_id", lambda *a, **k: "proceso-1")
        monkeypatch.setattr(
            repo, "buscar_proceso_comercial", lambda *a, **k: {"id": "proceso-1", "cliente_id": "c-1"}
        )
        monkeypatch.setattr(
            service, "_materializar_comparativa", lambda *a, **k: ("comparativa-1", 2, False)
        )
        monkeypatch.setattr(service, "_materializar_licitacion", lambda *a, **k: 2)
        monkeypatch.setattr(repo, "actualizar_extraction_result", self._actualizar)
        monkeypatch.setattr(repo, "insertar_extraccion_correccion", self._insertar_correccion)
        # The unclassified-format detector (comparativas 3.9b) also runs on validation; its queries are not
        # part of what this file pins (tests/extraccion/test_formatos_sin_clasificar_al_validar.py covers it).
        monkeypatch.setattr(service, "detectar_formatos_sin_clasificar", lambda *a, **k: [])

    def _actualizar(self, _client, *, extraction_id, campos):
        self.actualizaciones.append({"extraction_id": extraction_id, **campos})
        return {"id": extraction_id, **campos}

    def _insertar_correccion(self, _client, fila):
        self.correcciones.append(fila)
        return {"id": "correccion-1", **fila}


def _validar(cliente):
    return validar_extraccion(
        cliente,
        extraction_id="extraction-1",
        usuario_id="usuario-1",
        proceso_comercial_id="proceso-1",
    )


def _resultado_esperado(filas_creadas=2, document_type="comparativa", comparativa_id="comparativa-1"):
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


def _formato(id_: str, activo: bool, drogueria_id="drogueria-1", huella="huella-1") -> dict[str, Any]:
    return {
        "id": id_,
        "drogueria_id": drogueria_id,
        "doc_type": "comparativa",
        "huella": huella,
        "activo": activo,
        "nombre": "Otro nombre",
        "perfil": {"layout": "mixto"},
    }


_TRAZA = {"huella": "huella-1", "perfil": _PERFIL, "problemas": []}


def _sin_cambios(formato_id):
    return {
        "drogueria_id": "drogueria-1",
        "extraction_id": "extraction-1",
        "formato_id": formato_id,
        "filas_agregadas": [],
        "filas_eliminadas": [],
        "filas_modificadas": [],
        "clases_error": [],
        "sin_cambios": True,
        "validado_por": "usuario-1",
    }


def _operaciones(cliente) -> list[str]:
    return [c["op"] for c in cliente.consultas]


def test_formato_nuevo_se_inserta_y_su_id_va_a_la_correccion(tmp_path, monkeypatch):  # S5, S6
    entorno = _Entorno(monkeypatch, tmp_path, _TRAZA)
    # Another droguería already has the same huella: it is not this droguería's format.
    cliente = _ClienteFalso([_formato("formato-ajeno", True, drogueria_id="drogueria-2")])

    resultado = _validar(cliente)

    assert resultado.model_dump() == _resultado_esperado()
    assert entorno.correcciones == [_sin_cambios("formato-nuevo")]
    [upsert] = [c for c in cliente.consultas if c["op"] == "upsert"]
    assert upsert["on_conflict"] == "drogueria_id,doc_type,huella"
    assert upsert["ignore_duplicates"] is True
    assert upsert["fila"] == {
        "drogueria_id": "drogueria-1",
        "doc_type": "comparativa",
        "nombre": "Comparativa Hospital Norte",
        "huella": "huella-1",
        "clase_documento": "comparativa",
        "marca_en": "columna_propia",
        "hojas": "una",
        "perfil": _PERFIL,
        "descripcion": _DESCRIPCION,
    }
    assert _operaciones(cliente) == ["select", "upsert", "select"]
    assert cliente.formatos[0] == _formato("formato-ajeno", True, drogueria_id="drogueria-2")


def test_toda_consulta_de_formatos_filtra_por_drogueria(tmp_path, monkeypatch):  # S6
    _Entorno(monkeypatch, tmp_path, _TRAZA)
    cliente = _ClienteFalso()

    _validar(cliente)

    selects = [c for c in cliente.consultas if c["op"] == "select"]
    assert selects, "the format is looked up"
    for consulta in selects:
        assert consulta["tabla"] == "formatos_documento"
        assert ("drogueria_id", "drogueria-1") in consulta["filtros"]
        assert ("doc_type", "comparativa") in consulta["filtros"]
        assert ("huella", "huella-1") in consulta["filtros"]
    assert all(c["fila"]["drogueria_id"] == "drogueria-1" for c in cliente.consultas if c["op"] == "upsert")


def test_formato_activo_existente_se_reusa_sin_tocarlo(tmp_path, monkeypatch):  # S6
    entorno = _Entorno(monkeypatch, tmp_path, _TRAZA)
    existente = _formato("formato-1", True)
    cliente = _ClienteFalso([dict(existente)])

    resultado = _validar(cliente)

    assert resultado.model_dump() == _resultado_esperado()
    assert entorno.correcciones == [_sin_cambios("formato-1")]
    assert _operaciones(cliente) == ["select"]
    assert cliente.formatos == [existente]


def test_formato_inactivo_no_se_reactiva_ni_se_anota(tmp_path, monkeypatch):  # S7
    entorno = _Entorno(monkeypatch, tmp_path, _TRAZA)
    existente = _formato("formato-1", False)
    cliente = _ClienteFalso([dict(existente)])

    resultado = _validar(cliente)

    assert resultado.model_dump() == _resultado_esperado()
    assert entorno.correcciones == [_sin_cambios(None)]
    assert _operaciones(cliente) == ["select"]
    assert cliente.formatos == [existente]


def test_traza_sin_perfil_deja_formato_id_none_sin_consultar(tmp_path, monkeypatch):  # S6 (pre-T1)
    entorno = _Entorno(monkeypatch, tmp_path, {"huella": "huella-1", "problemas": []})
    cliente = _ClienteFalso()

    resultado = _validar(cliente)

    assert resultado.model_dump() == _resultado_esperado()
    assert entorno.correcciones == [_sin_cambios(None)]
    assert cliente.consultas == []


def test_traza_con_huella_nula_no_guarda_formato_sin_consultar(tmp_path, monkeypatch):
    # odd comparativas-3-5b-huella S2: a document without headers has "huella": null; no format is saved.
    entorno = _Entorno(monkeypatch, tmp_path, {"huella": None, "perfil": _PERFIL, "problemas": []})
    cliente = _ClienteFalso()

    resultado = _validar(cliente)

    assert resultado.model_dump() == _resultado_esperado()
    assert entorno.correcciones == [_sin_cambios(None)]
    assert cliente.consultas == []
    assert cliente.formatos == []


def test_resultado_sin_traza_o_sin_archivo_deja_formato_id_none(tmp_path, monkeypatch):  # S6 (pre-T1)
    entorno = _Entorno(monkeypatch, tmp_path, None)
    cliente = _ClienteFalso()
    _validar(cliente)

    entorno.extraccion.update(validado=False, resultado_path=None)
    _validar(cliente)

    assert entorno.correcciones == [_sin_cambios(None), _sin_cambios(None)]
    assert cliente.consultas == []


def test_si_guardar_el_formato_falla_la_correccion_se_guarda_igual(tmp_path, monkeypatch, caplog):  # S6
    entorno = _Entorno(monkeypatch, tmp_path, _TRAZA)
    cliente = _ClienteFalso(falla=RuntimeError("PostgREST caído"))

    with caplog.at_level(logging.WARNING, logger=service.logger.name):
        resultado = _validar(cliente)

    assert resultado.model_dump() == _resultado_esperado()
    assert entorno.correcciones == [_sin_cambios(None)]
    assert len(entorno.actualizaciones) == 1
    assert entorno.actualizaciones[0]["validado"] is True
    [registro] = [r for r in caplog.records if "extraction_id=extraction-1" in r.getMessage()]
    assert registro.levelno == logging.WARNING
    assert "PostgREST caído" in registro.getMessage()


def test_licitacion_no_guarda_formato(tmp_path, monkeypatch):  # S6 (comparativa only)
    entorno = _Entorno(monkeypatch, tmp_path, _TRAZA, document_type="licitacion")
    cliente = _ClienteFalso()

    resultado = _validar(cliente)

    assert resultado.model_dump() == _resultado_esperado(
        document_type="licitacion", comparativa_id=None
    )
    assert entorno.correcciones == []
    assert cliente.consultas == []


# --- Review suggestions of commit c2c9914 (L5) ---------------------------------------------------


class _ClienteConEscrituraConcurrente(_ClienteFalso):
    """Another validation saves the same (drogueria_id, 'comparativa', huella) between this save's
    first lookup and its upsert (R3-001)."""

    def ejecutar(self, registro):
        if registro["op"] == "upsert":
            fila = registro["fila"]
            self.formatos.append(
                {
                    "id": "formato-del-otro",
                    "activo": True,
                    "drogueria_id": fila["drogueria_id"],
                    "doc_type": fila["doc_type"],
                    "huella": fila["huella"],
                    "nombre": "Guardado por la otra validación",
                }
            )
        return super().ejecutar(registro)


class _ClienteQuePierdeLaFila(_ClienteFalso):
    """The upsert reports success but the read-back finds nothing (the row vanished, R3-001)."""

    def ejecutar(self, registro):
        if registro["op"] == "upsert":
            self.consultas.append(registro)
            return _Respuesta([])
        return super().ejecutar(registro)


def test_guardado_concurrente_reusa_la_fila_del_otro(tmp_path, monkeypatch):  # R3-001, S6
    entorno = _Entorno(monkeypatch, tmp_path, _TRAZA)
    cliente = _ClienteConEscrituraConcurrente()

    resultado = _validar(cliente)

    assert resultado.model_dump() == _resultado_esperado()
    assert entorno.correcciones == [_sin_cambios("formato-del-otro")]
    assert [f["id"] for f in cliente.formatos] == ["formato-del-otro"]
    assert cliente.formatos[0]["nombre"] == "Guardado por la otra validación"
    assert _operaciones(cliente) == ["select", "upsert", "select"]
    assert "update" not in _operaciones(cliente)


def test_fila_desaparecida_tras_guardar_deja_formato_id_none(tmp_path, monkeypatch, caplog):  # R3-001
    entorno = _Entorno(monkeypatch, tmp_path, _TRAZA)
    cliente = _ClienteQuePierdeLaFila()

    with caplog.at_level(logging.WARNING, logger=service.logger.name):
        resultado = _validar(cliente)

    assert resultado.model_dump() == _resultado_esperado()
    assert entorno.correcciones == [_sin_cambios(None)]
    assert entorno.actualizaciones[0]["validado"] is True
    assert cliente.formatos == []
    assert _operaciones(cliente) == ["select", "upsert", "select"]
    [registro] = [r for r in caplog.records if "extraction_id=extraction-1" in r.getMessage()]
    assert registro.levelno == logging.WARNING
    assert "RuntimeError" in registro.getMessage()
    assert "no encontrado después de guardarlo" in registro.getMessage()


def test_guardar_formato_documento_sin_fila_tras_upsert_lanza(monkeypatch):  # R3-001
    cliente = _ClienteQuePierdeLaFila()
    fila = {"drogueria_id": "drogueria-1", "doc_type": "comparativa", "huella": "huella-1"}

    try:
        repo.guardar_formato_documento(cliente, fila)
    except RuntimeError as exc:
        assert "huella-1" in str(exc)
    else:
        raise AssertionError("guardar_formato_documento must raise when the read-back finds nothing")


_PERFILES_COMPARADOS = [
    _PERFIL,
    {
        **_PERFIL,
        "layout": "mixto",
        "columnas": {},
        "no_cotiza": [],
        "encabezados_repetidos": False,
        "clase_documento": "acta_adjudicacion",
        "marca_en": "celda_del_precio",
        "hojas": "varias_validas",
    },
]


def test_describir_perfil_igual_que_el_de_la_extraccion():  # R3-002
    # Tests may import both services; production code does not cross imports (S5).
    from services.extraccion.comparativas_agente import memoria
    from services.extraccion.comparativas_agente.modelos import PerfilEstructura

    for perfil_dict in _PERFILES_COMPARADOS:
        perfil = PerfilEstructura(**perfil_dict, proveedores=["Alfa SA", "Beta"])
        traza_perfil = memoria.perfil_sin_proveedores(perfil)
        assert traza_perfil == perfil_dict
        assert service._describir_perfil(traza_perfil) == memoria.describir_perfil(perfil)
    assert service._describir_perfil(_PERFIL) == _DESCRIPCION


def _resultado_ilegible(tmp_path, caso: str) -> str:
    if caso == "inexistente":
        return str(tmp_path / "no-existe.json")
    path = tmp_path / f"{caso}.json"
    path.write_text("{no es json" if caso == "malformado" else json.dumps([{"traza": _TRAZA}]), encoding="utf-8")
    return str(path)


def test_resultado_ilegible_deja_formato_id_none_con_advertencia(tmp_path, monkeypatch, caplog):  # R3-003
    for caso in ("inexistente", "malformado", "no_es_objeto"):
        directorio = tmp_path / caso
        directorio.mkdir()
        entorno = _Entorno(monkeypatch, directorio, _TRAZA)
        entorno.extraccion["resultado_path"] = _resultado_ilegible(directorio, caso)
        cliente = _ClienteFalso()
        caplog.clear()

        with caplog.at_level(logging.WARNING, logger=service.logger.name):
            resultado = _validar(cliente)

        assert resultado.model_dump() == _resultado_esperado(), caso
        assert entorno.correcciones == [_sin_cambios(None)], caso
        assert entorno.actualizaciones[0]["validado"] is True, caso
        assert cliente.consultas == [], caso
        registros = [r for r in caplog.records if "extraction_id=extraction-1" in r.getMessage()]
        assert len(registros) == 1, caso
        assert registros[0].levelno == logging.WARNING, caso


# --- comparativas 3.7 T3 (odd/tasks/comparativas-3-7-similitud.md S5, S7): the trace's embedding -------------

_VECTOR = [((i % 7) - 3) / 10 for i in range(768)]
_MODELO = "gemini-embedding-2"


def _traza_con_embedding(**claves) -> dict[str, Any]:
    return {**_TRAZA, **claves}


def _upsert(cliente) -> dict[str, Any]:
    [upsert] = [c for c in cliente.consultas if c["op"] == "upsert"]
    return upsert["fila"]


def _advertencias(caplog) -> list[logging.LogRecord]:
    return [
        r for r in caplog.records
        if r.levelno == logging.WARNING and "extraction_id=extraction-1" in r.getMessage()
    ]


def test_formato_nuevo_copia_el_embedding_de_la_traza(tmp_path, monkeypatch, caplog):  # S5, S7
    from services.extraccion.comparativas_agente.embeddings import vector_literal

    entorno = _Entorno(
        monkeypatch, tmp_path, _traza_con_embedding(embedding=_VECTOR, embedding_modelo=_MODELO)
    )
    cliente = _ClienteFalso()

    with caplog.at_level(logging.WARNING, logger=service.logger.name):
        resultado = _validar(cliente)

    assert resultado.model_dump() == _resultado_esperado()
    assert entorno.correcciones == [_sin_cambios("formato-nuevo")]
    fila = _upsert(cliente)
    assert fila["embedding"] == vector_literal(_VECTOR)
    assert fila["embedding_modelo"] == _MODELO
    assert fila["descripcion"] == _DESCRIPCION
    assert _operaciones(cliente) == ["select", "upsert", "select"]
    assert _advertencias(caplog) == []


def test_traza_sin_embedding_inserta_sin_los_dos_y_sin_advertencia(tmp_path, monkeypatch, caplog):  # S7
    for indice, traza in enumerate(
        (_TRAZA, _traza_con_embedding(embedding=None, embedding_modelo=None))
    ):
        directorio = tmp_path / str(indice)
        directorio.mkdir()
        entorno = _Entorno(monkeypatch, directorio, traza)
        cliente = _ClienteFalso()
        caplog.clear()

        with caplog.at_level(logging.WARNING, logger=service.logger.name):
            resultado = _validar(cliente)

        assert resultado.model_dump() == _resultado_esperado()
        assert entorno.correcciones == [_sin_cambios("formato-nuevo")]
        fila = _upsert(cliente)
        assert "embedding" not in fila and "embedding_modelo" not in fila
        assert _advertencias(caplog) == []


_EMBEDDINGS_INVALIDOS = {
    "longitud": {"embedding": _VECTOR[:767], "embedding_modelo": _MODELO},
    "no_numero": {"embedding": [*_VECTOR[:767], "x"], "embedding_modelo": _MODELO},
    "booleano": {"embedding": [*_VECTOR[:767], True], "embedding_modelo": _MODELO},
    "no_finito": {"embedding": [*_VECTOR[:767], float("nan")], "embedding_modelo": _MODELO},
    "no_lista": {"embedding": "[0.1,0.2]", "embedding_modelo": _MODELO},
    "modelo_vacio": {"embedding": _VECTOR, "embedding_modelo": ""},
    "modelo_no_texto": {"embedding": _VECTOR, "embedding_modelo": 2},
    "sin_modelo": {"embedding": _VECTOR},
    "sin_vector": {"embedding_modelo": _MODELO},
}


def test_embedding_invalido_inserta_sin_los_dos_con_advertencia(tmp_path, monkeypatch, caplog):  # S5, S7
    for caso, claves in _EMBEDDINGS_INVALIDOS.items():
        directorio = tmp_path / caso
        directorio.mkdir()
        entorno = _Entorno(monkeypatch, directorio, _traza_con_embedding(**claves))
        cliente = _ClienteFalso()
        caplog.clear()

        with caplog.at_level(logging.WARNING, logger=service.logger.name):
            resultado = _validar(cliente)

        assert resultado.model_dump() == _resultado_esperado(), caso
        assert entorno.correcciones == [_sin_cambios("formato-nuevo")], caso
        assert entorno.actualizaciones[0]["validado"] is True, caso
        fila = _upsert(cliente)
        assert "embedding" not in fila and "embedding_modelo" not in fila, caso
        assert fila["descripcion"] == _DESCRIPCION, caso
        [registro] = _advertencias(caplog)
        assert "embedding" in registro.getMessage(), caso


def test_formato_existente_no_recibe_el_embedding_de_la_traza(tmp_path, monkeypatch, caplog):  # S7
    for activo in (True, False):
        directorio = tmp_path / str(activo)
        directorio.mkdir()
        entorno = _Entorno(
            monkeypatch, directorio, _traza_con_embedding(embedding=_VECTOR, embedding_modelo=_MODELO)
        )
        existente = _formato("formato-1", activo)
        cliente = _ClienteFalso([dict(existente)])

        resultado = _validar(cliente)

        assert resultado.model_dump() == _resultado_esperado()
        assert entorno.correcciones == [_sin_cambios("formato-1" if activo else None)]
        assert _operaciones(cliente) == ["select"]
        assert cliente.formatos == [existente]


def test_vector_literal_igual_que_el_de_la_extraccion():  # S7: same pgvector text on both sides
    from services.extraccion.comparativas_agente.embeddings import vector_literal

    for valores in (_VECTOR, [1, 0.1, -2.5e-07, 1e20, 0], [0.30000000000000004, -0.0]):
        assert service._vector_literal(valores) == vector_literal(valores)
