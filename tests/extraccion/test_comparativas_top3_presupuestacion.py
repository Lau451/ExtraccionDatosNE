"""0.10 (comparativas-agente-formatos, PA-1 opción B): el CSV de comparativa trae
todas las ofertas; `GET /extracciones/{id}/filas` y la materialización en
`ofertas_items` usan las 3 más baratas por renglón. Los CSV viejos (solo top 3)
siguen dando lo mismo que antes, y los otros tipos de documento no cambian."""

import csv
from typing import Any

import pytest

from services.presupuestacion.core.exceptions import ValidationError
from services.presupuestacion.extraccion import repository as repo
from services.presupuestacion.extraccion import service
from services.presupuestacion.extraccion.service import (
    _computar_posiciones,
    _leer_filas_csv,
    _materializar_comparativa,
    _materializar_licitacion,
    _validar_filas_override,
    leer_filas_extraccion,
)

_COLUMNAS_COMPARATIVA = ["renglon", "proveedor", "marca", "precio", "cliente"]


def _escribir_csv(tmp_path, columnas: list[str], filas: list[dict[str, str]]) -> str:
    csv_path = tmp_path / "extraccion.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as archivo:
        writer = csv.DictWriter(archivo, fieldnames=columnas, delimiter=";")
        writer.writeheader()
        writer.writerows(filas)
    return str(csv_path)


def _oferta(renglon: str, proveedor: str, precio: str, marca: str = "M") -> dict[str, str]:
    return {
        "renglon": renglon,
        "proveedor": proveedor,
        "marca": marca,
        "precio": precio,
        "cliente": "X",
    }


def _extraccion(csv_path: str, document_type: str = "comparativa", **extra) -> dict[str, Any]:
    return {
        "id": "extraction-1",
        "document_type": document_type,
        "csv_disk_path": csv_path,
        "row_count": 0,
        "status": "completed",
        **extra,
    }


# Renglones en el orden del documento ("12" antes que "3"); precios que como texto
# se ordenan mal ("100.5" < "9.00"); el proveedor E solo cotiza en 4° lugar.
_TODAS_LAS_OFERTAS = [
    _oferta("12", "A", "100.5"),
    _oferta("12", "B", "9.00"),
    _oferta("12", "E", "250"),
    _oferta("12", "C", "10.00"),
    _oferta("12", "D", "99"),
    _oferta("3", "A", "5"),
    _oferta("3", "B", "4.5"),
]

_TOP_3_ESPERADO = [
    _oferta("12", "B", "9.00"),
    _oferta("12", "C", "10.00"),
    _oferta("12", "D", "99"),
    _oferta("3", "B", "4.5"),
    _oferta("3", "A", "5"),
]


# -- GET /extracciones/{id}/filas ---------------------------------------------


def test_filas_comparativa_muestra_las_3_mas_baratas_por_renglon(tmp_path):
    csv_path = _escribir_csv(tmp_path, _COLUMNAS_COMPARATIVA, _TODAS_LAS_OFERTAS)

    resultado = leer_filas_extraccion(_extraccion(csv_path, row_count=7))

    assert resultado.filas == _TOP_3_ESPERADO
    assert resultado.filas_leidas == 5
    assert resultado.editable is True
    assert resultado.columnas == _COLUMNAS_COMPARATIVA
    assert resultado.row_count == 7


def test_filas_comparativa_empate_en_el_corte_queda_la_primera_leida(tmp_path):
    csv_path = _escribir_csv(
        tmp_path,
        _COLUMNAS_COMPARATIVA,
        [
            _oferta("1", "A", "10"),
            _oferta("1", "B", "5"),
            _oferta("1", "C", "10.00"),
            _oferta("1", "D", "10"),
        ],
    )

    resultado = leer_filas_extraccion(_extraccion(csv_path))

    assert [f["proveedor"] for f in resultado.filas] == ["B", "A", "C"]


def test_filas_comparativa_el_tope_de_500_mira_el_top_3_no_todas_las_ofertas(tmp_path):
    # 160 renglones x 4 ofertas = 640 en el CSV, pero solo 480 se muestran.
    filas = [
        _oferta(str(renglon), proveedor, precio)
        for renglon in range(1, 161)
        for proveedor, precio in (("A", "4"), ("B", "1"), ("C", "3"), ("D", "2"))
    ]
    csv_path = _escribir_csv(tmp_path, _COLUMNAS_COMPARATIVA, filas)

    resultado = leer_filas_extraccion(_extraccion(csv_path, row_count=640))

    assert resultado.editable is True
    assert resultado.filas_leidas == 480
    assert len(resultado.filas) == 480
    assert [f["proveedor"] for f in resultado.filas[:3]] == ["B", "D", "C"]


def test_filas_comparativa_top_3_de_mas_de_500_sigue_editable_y_manda_todas(tmp_path):
    # 0.11: la pantalla agrupa por renglón y pagina; el tope no bloquea comparativas.
    filas = [
        _oferta(str(renglon), proveedor, precio)
        for renglon in range(1, 168)
        for proveedor, precio in (("A", "1"), ("B", "2"), ("C", "3"), ("D", "4"))
    ]
    csv_path = _escribir_csv(tmp_path, _COLUMNAS_COMPARATIVA, filas)

    resultado = leer_filas_extraccion(_extraccion(csv_path, row_count=668))

    assert resultado.filas_leidas == 501
    assert resultado.editable is True
    assert len(resultado.filas) == 501
    assert resultado.filas[-1] == _oferta("167", "C", "3")
    assert resultado.columnas == _COLUMNAS_COMPARATIVA
    assert resultado.row_count == 668


@pytest.mark.parametrize("document_type", ["licitacion", "cotizacion"])
def test_filas_licitacion_y_cotizacion_de_mas_de_500_siguen_sin_ser_editables(
    tmp_path, document_type
):
    filas = [
        {"item": str(item), "cantidad": "1", "descripcion": f"Item {item}"}
        for item in range(1, 502)
    ]
    csv_path = _escribir_csv(tmp_path, ["item", "cantidad", "descripcion"], filas)

    resultado = leer_filas_extraccion(_extraccion(csv_path, document_type=document_type))

    assert resultado.filas_leidas == 501
    assert resultado.editable is False
    assert resultado.filas == []


def test_filas_orden_compra_de_mas_de_500_sigue_sin_ser_editable(tmp_path):
    filas = [
        {"numero_renglon": str(n), "descripcion": f"Item {n}", "cantidad": "1", "precio_unitario": "1"}
        for n in range(1, 502)
    ]
    csv_path = _escribir_csv(
        tmp_path, ["numero_renglon", "descripcion", "cantidad", "precio_unitario"], filas
    )

    resultado = leer_filas_extraccion(
        _extraccion(
            csv_path, document_type="orden_compra", source_filename="oc.pdf", grupo_id=None
        )
    )

    assert resultado.filas_leidas == 501
    assert resultado.editable is False
    assert resultado.filas == []


def test_filas_comparativa_csv_viejo_con_top_3_da_lo_mismo_que_antes(tmp_path):
    csv_path = _escribir_csv(tmp_path, _COLUMNAS_COMPARATIVA, _TOP_3_ESPERADO)

    resultado = leer_filas_extraccion(_extraccion(csv_path, row_count=5))

    # Antes de 0.10 GET .../filas devolvía el CSV tal cual.
    assert resultado.filas == _leer_filas_csv(csv_path)
    assert resultado.filas_leidas == 5
    assert resultado.editable is True


@pytest.mark.parametrize("document_type", ["licitacion", "cotizacion"])
def test_filas_licitacion_y_cotizacion_no_se_recortan(tmp_path, document_type):
    filas = [
        {"item": str(item), "cantidad": "1", "descripcion": f"Item {item}"}
        for item in (1, 1, 1, 1, 2)
    ]
    csv_path = _escribir_csv(tmp_path, ["item", "cantidad", "descripcion"], filas)

    resultado = leer_filas_extraccion(_extraccion(csv_path, document_type=document_type))

    assert resultado.filas == filas
    assert resultado.filas_leidas == 5


def test_filas_orden_compra_no_se_recorta(tmp_path):
    filas = [
        {"numero_renglon": "1", "descripcion": f"Item {n}", "cantidad": "1", "precio_unitario": str(n)}
        for n in (4, 3, 2, 1)
    ]
    csv_path = _escribir_csv(
        tmp_path, ["numero_renglon", "descripcion", "cantidad", "precio_unitario"], filas
    )

    resultado = leer_filas_extraccion(
        _extraccion(
            csv_path, document_type="orden_compra", source_filename="oc.pdf", grupo_id=None
        )
    )

    assert [f["descripcion"] for f in resultado.filas] == ["Item 4", "Item 3", "Item 2", "Item 1"]
    assert resultado.filas_leidas == 4


# -- Validar con filas editadas -----------------------------------------------


def test_validar_filas_override_comparativa_de_mas_de_500_se_acepta():
    filas = [
        {"renglon": str(renglon), "proveedor": proveedor, "marca": "", "precio": "1"}
        for renglon in range(1, 168)
        for proveedor in ("A", "B", "C")
    ]

    assert len(filas) == 501
    assert _validar_filas_override(filas, document_type="comparativa") is None


def test_validar_filas_override_comparativa_de_mas_de_500_sigue_validando_celdas():
    filas = [
        {"renglon": str(n), "proveedor": "A", "marca": "", "precio": "1"} for n in range(1, 502)
    ]
    filas[500]["precio"] = "abc"

    with pytest.raises(ValidationError, match="fila 501: 'precio' no es un número válido"):
        _validar_filas_override(filas, document_type="comparativa")


@pytest.mark.parametrize("document_type", ["licitacion", "cotizacion"])
def test_validar_filas_override_licitacion_y_cotizacion_de_mas_de_500_se_rechaza(document_type):
    filas = [
        {"item": str(i), "descripcion": f"Item {i}", "cantidad": "1"} for i in range(1, 502)
    ]

    with pytest.raises(
        ValidationError,
        match=r"No se pueden editar más de 500 filas en una validación \(recibidas 501\)",
    ):
        _validar_filas_override(filas, document_type=document_type)


# -- Materialización en ofertas_items ----------------------------------------


class _RepoFalso:
    """Registra lo que la materialización escribe, sin DB."""

    def __init__(self, monkeypatch):
        self.comparativa: dict[str, Any] | None = None
        self.ofertas: list[dict[str, Any]] = []
        self.posiciones: dict[str, dict[str, Any]] = {}
        self.items_proceso: list[dict[str, Any]] = []
        monkeypatch.setattr(repo, "listar_items_proceso_por_proceso", lambda *a, **k: [])
        monkeypatch.setattr(repo, "buscar_comparativa_vigente", lambda *a, **k: None)
        monkeypatch.setattr(repo, "crear_comparativa", self._crear_comparativa)
        monkeypatch.setattr(repo, "insertar_ofertas_items", self._insertar_ofertas)
        monkeypatch.setattr(repo, "actualizar_oferta_item", self._actualizar_oferta)
        monkeypatch.setattr(repo, "insertar_items_proceso", self._insertar_items)
        monkeypatch.setattr(service, "registrar_evento_ciclo_vida", lambda *a, **k: None)

    def _crear_comparativa(self, _client, fila):
        self.comparativa = fila
        return {"id": "comparativa-1", **fila}

    def _insertar_ofertas(self, _client, filas):
        self.ofertas = [{"id": f"oferta-{n}", **fila} for n, fila in enumerate(filas)]
        return self.ofertas

    def _actualizar_oferta(self, _client, *, oferta_item_id, campos):
        self.posiciones[oferta_item_id] = campos

    def _insertar_items(self, _client, filas):
        self.items_proceso = [{"id": f"item-{n}", **fila} for n, fila in enumerate(filas)]
        return self.items_proceso

    def ofertas_con_posicion(self) -> list[tuple[str, str, str, int, bool]]:
        return [
            (
                o["renglon_id"],
                o["proveedor"],
                o["precio_unitario"],
                self.posiciones[o["id"]]["posicion_precio"],
                self.posiciones[o["id"]]["adjudicacion_estimada"],
            )
            for o in self.ofertas
        ]


def _materializar(extraction, filas_override=None):
    return _materializar_comparativa(
        None,
        extraction=extraction,
        proceso_comercial_id="proceso-1",
        drogueria_id="drogueria-1",
        usuario_id="usuario-1",
        filas_override=filas_override,
    )


def test_materializar_desde_el_csv_inserta_el_top_3_por_renglon(tmp_path, monkeypatch):
    falso = _RepoFalso(monkeypatch)
    csv_path = _escribir_csv(tmp_path, _COLUMNAS_COMPARATIVA, _TODAS_LAS_OFERTAS)

    comparativa_id, filas_creadas, reemplazo = _materializar(_extraccion(csv_path))

    assert (comparativa_id, filas_creadas, reemplazo) == ("comparativa-1", 5, False)
    assert falso.ofertas_con_posicion() == [
        ("12", "B", "9.00", 1, True),
        ("12", "C", "10.00", 2, False),
        ("12", "D", "99", 3, False),
        ("3", "B", "4.5", 1, True),
        ("3", "A", "5", 2, False),
    ]
    # E solo cotiza en 4° lugar: no cuenta como proveedor de la comparativa (A, B, C, D).
    assert falso.comparativa["cantidad_proveedores"] == 4
    assert falso.comparativa["items_analizados"] == 2


def test_materializar_con_filas_editadas_inserta_lo_que_mando_el_usuario(tmp_path, monkeypatch):
    falso = _RepoFalso(monkeypatch)
    # Si se leyera el CSV, reventaría: las filas editadas tienen prioridad.
    extraccion = _extraccion("/no/existe/este/path.csv")
    editadas = [
        {"renglon": "1", "proveedor": "A", "marca": "", "precio": "4"},
        {"renglon": "1", "proveedor": "B", "marca": "", "precio": "3"},
        {"renglon": "1", "proveedor": "C", "marca": "", "precio": "2"},
        {"renglon": "1", "proveedor": "D", "marca": "", "precio": "1"},
    ]

    _comparativa_id, filas_creadas, _reemplazo = _materializar(extraccion, editadas)

    assert filas_creadas == 4
    assert [(o[1], o[3]) for o in falso.ofertas_con_posicion()] == [
        ("A", 4), ("B", 3), ("C", 2), ("D", 1),
    ]
    assert falso.comparativa["cantidad_proveedores"] == 4


def test_materializar_csv_viejo_con_top_3_inserta_lo_mismo_que_antes(tmp_path, monkeypatch):
    falso = _RepoFalso(monkeypatch)
    csv_path = _escribir_csv(tmp_path, _COLUMNAS_COMPARATIVA, _TOP_3_ESPERADO)

    _comparativa_id, filas_creadas, _reemplazo = _materializar(_extraccion(csv_path))

    # Antes de 0.10 se insertaba cada fila del CSV, en orden.
    assert filas_creadas == 5
    assert [
        (o["renglon_id"], o["proveedor"], o["descripcion"], o["precio_unitario"])
        for o in falso.ofertas
    ] == [(f["renglon"], f["proveedor"], f["marca"], f["precio"]) for f in _TOP_3_ESPERADO]
    assert falso.comparativa["cantidad_proveedores"] == 4
    assert falso.comparativa["items_analizados"] == 2


def test_materializar_licitacion_no_se_recorta(tmp_path, monkeypatch):
    falso = _RepoFalso(monkeypatch)

    class _Resuelto:
        def campos(self):
            return {}

    monkeypatch.setattr(
        service, "resolver_matching", lambda *a, descripciones, **k: [_Resuelto() for _ in descripciones]
    )
    monkeypatch.setattr(service, "registrar_matching", lambda *a, **k: [])
    filas = [
        {"item": str(item), "cantidad": "1", "descripcion": f"Item {item}"} for item in range(1, 6)
    ]
    csv_path = _escribir_csv(tmp_path, ["item", "cantidad", "descripcion"], filas)

    creados = _materializar_licitacion(
        None,
        extraction=_extraccion(csv_path, document_type="licitacion"),
        proceso_comercial_id="proceso-1",
        drogueria_id="drogueria-1",
        cliente_id=None,
        filas_override=None,
    )

    assert creados == 5
    assert [i["numero_renglon"] for i in falso.items_proceso] == [1, 2, 3, 4, 5]


# -- _computar_posiciones sobre el top 3 --------------------------------------


def test_computar_posiciones_sobre_top_3_numera_1_a_3_y_gana_el_mas_barato():
    ofertas = [
        {"id": "a", "renglon_id": "1", "precio_unitario": "10.00"},
        {"id": "b", "renglon_id": "1", "precio_unitario": "9.5"},
        {"id": "c", "renglon_id": "1", "precio_unitario": "100"},
        {"id": "d", "renglon_id": "2", "precio_unitario": "7"},
    ]

    assert sorted(_computar_posiciones(ofertas)) == [
        ("a", 2, False),
        ("b", 1, True),
        ("c", 3, False),
        ("d", 1, True),
    ]


def test_computar_posiciones_empate_gana_la_primera_y_hay_un_solo_ganador():
    ofertas = [
        {"id": "a", "renglon_id": "1", "precio_unitario": "5"},
        {"id": "b", "renglon_id": "1", "precio_unitario": "5.00"},
        {"id": "c", "renglon_id": "1", "precio_unitario": "6"},
    ]

    assert _computar_posiciones(ofertas) == [("a", 1, True), ("b", 2, False), ("c", 3, False)]
