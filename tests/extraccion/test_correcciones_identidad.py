"""comparativas stage 3a (odd/tasks/comparativas-etapa-3a-correcciones.md S5, S6, S3):
row identity of a comparativa (the measurement rules, moved to a services module that
scripts/medir_comparativas.py imports) and the pure difference between the extracted
rows shown and the rows the user confirmed, classified without AI."""

import pytest

from scripts import medir_comparativas as mc
from services.presupuestacion.extraccion.correcciones import calcular_correcciones
from services.presupuestacion.extraccion import comparativas_identidad as ci


# -- S5: identity -------------------------------------------------------------


def test_el_script_de_medicion_usa_las_funciones_del_modulo_de_services():
    assert mc.norm_renglon is ci.norm_renglon
    assert mc.norm_proveedor is ci.norm_proveedor
    assert mc.norm_marca is ci.norm_marca
    assert mc.precio_centavos is ci.precio_centavos
    assert mc.FORMAS_SOCIETARIAS is ci.FORMAS_SOCIETARIAS


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [("1", "1"), (" 01 ", "1"), ("1.0", "1"), ("1,00", "1"), ("3.1", "3.1"), ("12-a", "12-A")],
)
def test_norm_renglon(valor, esperado):
    assert ci.norm_renglon(valor) == esperado


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("Droguería Ñandú S.A.", "drogueria nandu"),
        ("DROGUERIA NANDU SA", "drogueria nandu"),
        ("Pharma S.R.L.", "pharma"),
        ("SA", "sa"),
        ("Gómez-Pérez  y Cía", "gomez perez y cia"),
    ],
)
def test_norm_proveedor(valor, esperado):
    assert ci.norm_proveedor(valor) == esperado


@pytest.mark.parametrize(
    ("valor", "esperado"), [("  Jelcó  X ", "jelco x"), ("Sin Marca", ""), ("", "")]
)
def test_norm_marca(valor, esperado):
    assert ci.norm_marca(valor) == esperado


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("46600.72", 4660072),
        ("46600,7", 4660070),
        ("1.234,56", 123456),
        ("1,234.56", 123456),
        ("$ 10", 1000),
        ("0.005", 1),
        ("abc", None),
    ],
)
def test_precio_centavos(valor, esperado):
    assert ci.precio_centavos(valor) == esperado


# -- S6 + S3: difference and classes -----------------------------------------


def _fila(renglon, proveedor, precio, marca=""):
    return {"renglon": renglon, "proveedor": proveedor, "precio": precio, "marca": marca}


_EXTRAIDAS = [
    _fila("1", "Droguería Alfa S.A.", "100.00", "JELCO"),
    _fila("1", "Beta SRL", "120.50", "ELEA"),
    _fila("2", "Gamma", "46600.72", ""),
]


def _sin_cambios_esperado():
    return {
        "filas_agregadas": [],
        "filas_eliminadas": [],
        "filas_modificadas": [],
        "clases_error": [],
        "sin_cambios": True,
    }


def test_sin_cambios_listas_vacias():
    assert calcular_correcciones(_EXTRAIDAS, [dict(f) for f in _EXTRAIDAS]) == _sin_cambios_esperado()


def test_proveedor_que_difiere_solo_en_mayusculas_acentos_o_forma_societaria_no_es_cambio():
    confirmadas = [
        _fila("01", "DROGUERIA ALFA", "100", "jelco"),
        _fila("1", "beta s.r.l.", "120,50", "Elea"),
        _fila("2.0", "GAMMA SA", "46600.720", "Sin marca"),
    ]

    assert calcular_correcciones(_EXTRAIDAS, confirmadas) == _sin_cambios_esperado()


def test_precio_distinto_por_un_centavo_es_cambio():
    confirmadas = [*_EXTRAIDAS[:2], _fila("2", "Gamma", "46600.7", "")]

    resultado = calcular_correcciones(_EXTRAIDAS, confirmadas)

    assert resultado == {
        "filas_agregadas": [],
        "filas_eliminadas": [],
        "filas_modificadas": [
            {
                "clave": {"renglon": "2", "proveedor": "gamma"},
                "campo": "precio",
                "antes": "46600.72",
                "despues": "46600.7",
            }
        ],
        "clases_error": ["precio_distinto"],
        "sin_cambios": False,
    }


def test_marca_distinta_con_mismo_precio():
    confirmadas = [_fila("1", "Droguería Alfa S.A.", "100.00", "BD"), *_EXTRAIDAS[1:]]

    resultado = calcular_correcciones(_EXTRAIDAS, confirmadas)

    assert resultado["filas_modificadas"] == [
        {
            "clave": {"renglon": "1", "proveedor": "drogueria alfa"},
            "campo": "marca",
            "antes": "JELCO",
            "despues": "BD",
        }
    ]
    assert resultado["clases_error"] == ["marca"]
    assert resultado["filas_agregadas"] == [] and resultado["filas_eliminadas"] == []
    assert resultado["sin_cambios"] is False


def test_fila_eliminada_es_oferta_inventada():
    resultado = calcular_correcciones(_EXTRAIDAS, _EXTRAIDAS[:2])

    assert resultado == {
        "filas_agregadas": [],
        "filas_eliminadas": [_fila("2", "Gamma", "46600.72", "")],
        "filas_modificadas": [],
        "clases_error": ["oferta_inventada"],
        "sin_cambios": False,
    }


def test_fila_agregada_es_oferta_faltante():
    nueva = _fila("3", "Delta", "5", "X")

    resultado = calcular_correcciones(_EXTRAIDAS, [*_EXTRAIDAS, nueva])

    assert resultado == {
        "filas_agregadas": [nueva],
        "filas_eliminadas": [],
        "filas_modificadas": [],
        "clases_error": ["oferta_faltante"],
        "sin_cambios": False,
    }


def test_mismo_renglon_y_precio_con_otro_proveedor_del_documento_es_columna_corrida():
    # El precio 46600.72 era de Beta (que cotiza en el documento), no de Gamma.
    confirmadas = [*_EXTRAIDAS[:2], _fila("2", "Beta S.R.L.", "46600.72", "")]

    resultado = calcular_correcciones(_EXTRAIDAS, confirmadas)

    assert resultado == {
        "filas_agregadas": [],
        "filas_eliminadas": [],
        "filas_modificadas": [
            {
                "clave": {"renglon": "2", "proveedor": "gamma"},
                "campo": "proveedor",
                "antes": "Gamma",
                "despues": "Beta S.R.L.",
            }
        ],
        "clases_error": ["columna_corrida"],
        "sin_cambios": False,
    }


def test_mismo_renglon_y_precio_con_un_proveedor_que_no_esta_en_el_documento_es_proveedor_distinto():
    confirmadas = [*_EXTRAIDAS[:2], _fila("2", "Gama Farma", "46600.72", "")]

    resultado = calcular_correcciones(_EXTRAIDAS, confirmadas)

    assert resultado["filas_modificadas"] == [
        {
            "clave": {"renglon": "2", "proveedor": "gamma"},
            "campo": "proveedor",
            "antes": "Gamma",
            "despues": "Gama Farma",
        }
    ]
    assert resultado["clases_error"] == ["proveedor_distinto"]
    assert resultado["filas_agregadas"] == [] and resultado["filas_eliminadas"] == []


def test_proveedores_del_documento_explicitos_deciden_columna_corrida():
    confirmadas = [*_EXTRAIDAS[:2], _fila("2", "Omega", "46600.72", "")]

    corrida = calcular_correcciones(
        _EXTRAIDAS, confirmadas, proveedores_documento=["Gamma", "OMEGA S.A."]
    )
    distinto = calcular_correcciones(_EXTRAIDAS, confirmadas)

    assert corrida["clases_error"] == ["columna_corrida"]
    assert distinto["clases_error"] == ["proveedor_distinto"]


def test_otro_proveedor_con_otro_precio_es_eliminada_mas_agregada():
    confirmadas = [*_EXTRAIDAS[:2], _fila("2", "Delta", "1", "")]

    resultado = calcular_correcciones(_EXTRAIDAS, confirmadas)

    assert resultado["filas_eliminadas"] == [_fila("2", "Gamma", "46600.72", "")]
    assert resultado["filas_agregadas"] == [_fila("2", "Delta", "1", "")]
    assert resultado["filas_modificadas"] == []
    assert resultado["clases_error"] == ["oferta_faltante", "oferta_inventada"]


def test_varias_clases_quedan_ordenadas_y_sin_repetir():
    confirmadas = [
        _fila("1", "Droguería Alfa S.A.", "101", "JELCO"),  # precio_distinto
        _fila("1", "Beta SRL", "120.50", "OTRA"),  # marca
        _fila("4", "Delta", "1", ""),  # oferta_faltante
        _fila("4", "Épsilon", "2", ""),  # oferta_faltante
    ]  # renglón 2 (Gamma) eliminado: oferta_inventada

    resultado = calcular_correcciones(_EXTRAIDAS, confirmadas)

    assert resultado["clases_error"] == [
        "marca", "oferta_faltante", "oferta_inventada", "precio_distinto",
    ]
    assert [m["campo"] for m in resultado["filas_modificadas"]] == ["precio", "marca"]
    assert len(resultado["filas_agregadas"]) == 2
    assert resultado["sin_cambios"] is False


def test_las_filas_registradas_solo_llevan_las_cuatro_columnas():
    nueva = {**_fila("3", " Delta ", "5", "X"), "cliente": "Hospital", "otra": "1"}

    resultado = calcular_correcciones(_EXTRAIDAS, [*_EXTRAIDAS, nueva])

    assert resultado["filas_agregadas"] == [_fila("3", "Delta", "5", "X")]


@pytest.mark.parametrize("extraidas, confirmadas, clases", [
    # S6 boundaries (verify of T2): formatting and "sin marca" are not changes.
    ([_fila("1", "A", "46.600,72")], [_fila("1", "A", "46600.72")], []),
    ([_fila("1", "A", "10", "Sin Marca")], [_fila("1", "A", "10", "")], []),
    # Renamed provider with another brand; another provider of the document with another brand.
    ([_fila("1", "A", "10", "X")], [_fila("1", "Zeta", "10", "Y")], ["marca", "proveedor_distinto"]),
    ([_fila("1", "A", "10", "X"), _fila("2", "B", "5")], [_fila("1", "B", "10", "Y"), _fila("2", "B", "5")],
     ["columna_corrida", "marca"]),
    # A duplicated extracted row removed; a row moved to another renglón.
    ([_fila("1", "A", "10"), _fila("1", "A", "10")], [_fila("1", "A", "10")], ["oferta_inventada"]),
    ([_fila("1", "A", "10")], [_fila("2", "A", "10")], ["oferta_faltante", "oferta_inventada"]),
])
def test_classification_boundaries(extraidas, confirmadas, clases):
    assert calcular_correcciones(extraidas, confirmadas)["clases_error"] == clases
