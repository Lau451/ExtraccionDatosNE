"""Shifted columns (odd/tasks/comparativas-2-2d-columnas-corridas.md, T1): the column -> provider map of
a block's pipe table (analizador.mapa_de_columnas, S4) and the columna_corrida validator (S5), not wired
into the orchestrator.

Blocks and results are built directly: no files, no Gemini. The FARMACIA r66 shape comes from the Log L2
of the task (two numbering rows over the header, five prices read under the provider on their left).
"""

from services.extraccion.comparativas_agente.analizador import mapa_de_columnas
from services.extraccion.comparativas_agente.modelos import (
    Bloque,
    OfertaExtraida,
    PerfilEstructura,
    ResultadoBloque,
)
from services.extraccion.comparativas_agente.validadores import (
    validar_advertencias_bloque,
    validar_bloque,
    validar_columnas_corridas,
)

# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------

PROVEEDORES_FARMACIA = [
    "COMARSA", "CENTENARIO", "NUTRI CARE", "NUTRI CARE 5%", "REGIONAL MED", "COMPAÑIA MEDICA", "LIDER",
    "NUEVA ERA", "COMPAÑIA FARMACEUTICA", "BOSCH", "DROG DEL LITORAL",
]
ENCABEZADO_FARMACIA = (
    "| | | | 1 | 2 | 3 | | 4 | 5 | 6 | 7 | 8 | 9 | 10 | | | |\n"
    "| | | | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | | | |\n"
    "| | 1ª entrega | MEDICAMENTOS | COMARSA | CENTENARIO | NUTRI CARE | NUTRI CARE 5% | REGIONAL MED "
    "| COMPAÑIA MEDICA | LIDER | NUEVA ERA | COMPAÑIA FARMACEUTICA | BOSCH | DROG DEL LITORAL | PROVEEDOR "
    "| MARCA | PRECIO UNITARIO |\n"
)
FILA_66 = ("| 66 | 600 | Isosorbide mononitrato 20 mg comp | 350.79 | 319.8 | | | 295.5 | 334.3 | | 257.82 | "
           "| 279.87 | 286.13 | NUEVA ERA | ROEMMERS | 257.82 |\n")


def _perfil(proveedores) -> PerfilEstructura:
    return PerfilEstructura(
        layout="proveedores_en_columnas", patron_renglon=r"^\d+$", columnas={"renglon": "R"},
        ubicacion_marca="columna propia", ubicacion_proveedor="encabezado de columna", proveedores=proveedores,
        no_cotiza=[], encabezados_repetidos=False, tablas_partidas_entre_paginas=False,
        numeracion_reinicia_por_seccion=False, confianza=0.9,
    )


def _o(renglon, proveedor, precio) -> OfertaExtraida:
    return OfertaExtraida(renglon=renglon, proveedor=proveedor, precio=precio, marca="ROEMMERS", hoja="Hoja 1")


def _bloque_farmacia() -> Bloque:
    """A block after the first one: the header lives in contexto, the data rows in texto."""
    contexto = ENCABEZADO_FARMACIA + "\nProveedores: " + "; ".join(PROVEEDORES_FARMACIA)
    return Bloque(indice=1, hoja="Hoja 1", texto=FILA_66, contexto=contexto, renglones=["66"])


def _resultado_farmacia() -> ResultadoBloque:
    """What the model read in r66: COMARSA and CENTENARIO right, the other five under the provider on
    the left of the one whose cell holds the price."""
    return ResultadoBloque(bloque=1, renglones=["66"], ofertas=[
        _o("66", "COMARSA", "350.79"), _o("66", "CENTENARIO", "319.8"), _o("66", "NUTRI CARE 5%", "295.5"),
        _o("66", "REGIONAL MED", "334.3"), _o("66", "LIDER", "257.82"), _o("66", "COMPAÑIA FARMACEUTICA", "279.87"),
        _o("66", "BOSCH", "286.13"),
    ])


# 34-26 shape: generic 5% columns after a provider and an ALT row of the renglon above.
TABLA_34_26 = (
    "| R | 1ER ENTREGA | INSUMOS | GALENO´S | GASTROTEX | 5% (NO ADHIERE LEY COMPRE SANTAFESINO) | SEISEME |\n"
    "|---|---|---|---|---|---|---|\n"
    "| | | MATERIAL DESCARTABLE | | | | |\n"
    "| 38 | 1000 | ELECTRODO ADULTO | 99 | 100 | 105 | |\n"
    "| | | ALT1 | | 189.29 | | 187.02 |\n"
    "| 85 | 10 | GASA | 1318.9999 | | | 1500 |\n"
)
PROVEEDORES_34_26 = ["GALENO´S", "GASTROTEX", "SEISEME"]


# ---------------------------------------------------------------------------
# Column map (S4)
# ---------------------------------------------------------------------------


def test_mapa_farmacia_dos_filas_de_numeracion_sobre_el_encabezado_y_columna_5():
    mapa = mapa_de_columnas(ENCABEZADO_FARMACIA + FILA_66, PROVEEDORES_FARMACIA)

    assert mapa == {"66": {
        "COMARSA": ["350.79"],
        "CENTENARIO": ["319.8"],
        "NUTRI CARE": ["", ""],          # its own cell and its 5% column
        "NUTRI CARE 5%": ["", ""],       # the 5% column and its base provider's
        "REGIONAL MED": ["295.5"],
        "COMPAÑIA MEDICA": ["334.3"],
        "LIDER": [""],
        "NUEVA ERA": ["257.82"],
        "COMPAÑIA FARMACEUTICA": [""],
        "BOSCH": ["279.87"],
        "DROG DEL LITORAL": ["286.13"],
    }}


def test_mapa_fila_alt_va_al_renglon_de_arriba_y_columna_5_generica_al_proveedor_de_su_izquierda():
    mapa = mapa_de_columnas(TABLA_34_26, PROVEEDORES_34_26)

    assert mapa == {
        "38": {"GALENO´S": ["99", ""], "GASTROTEX": ["100", "105", "189.29", ""], "SEISEME": ["", "187.02"]},
        "85": {"GALENO´S": ["1318.9999"], "GASTROTEX": ["", ""], "SEISEME": ["1500"]},
    }


def test_mapa_proveedor_en_dos_columnas_queda_afuera():
    texto = "| R | DETALLE | ALFA | BETA | ALFA | GAMA |\n| 1 | Gasa | 10 | 20 | 30 | 40 |\n"

    assert mapa_de_columnas(texto, ["ALFA", "BETA", "GAMA"]) == {"1": {"BETA": ["20"], "GAMA": ["40"]}}


def test_mapa_nombre_escrito_distinto_y_encabezado_nuevo_empieza_otra_region():
    """KELLERHOFF names the KELLERHOF column (claves_parecidas); a PDF page with other providers repeats
    a header with them."""
    texto = (
        "| R | DETALLE | KELLERHOF | BETA |\n| 1 | Gasa | 10 | 20 |\n\nPágina 2\n\n"
        "| R | DETALLE | GAMA | DELTA | BETA |\n| 2 | Venda | 5 | 6 | 7 |\n"
    )

    assert mapa_de_columnas(texto, ["KELLERHOFF", "BETA", "GAMA", "DELTA"]) == {
        "1": {"KELLERHOFF": ["10"], "BETA": ["20"]},
        "2": {"BETA": ["7"], "GAMA": ["5"], "DELTA": ["6"]},
    }


def test_mapa_nombre_en_celda_combinada_abarca_las_columnas_vacias_que_le_siguen():
    """05 2026 shape: the provider's name heads its brand and price columns (merged cell)."""
    texto = (
        "| ITEM | GAMMA | | NEA | | VELIBO | |\n"
        "| | MARCA | PRECIO UNITARIO | MARCA | PRECIO UNITARIO | MARCA | PRECIO UNITARIO |\n"
        "| 1 | KLONAL | 30138.04 | | | MICROSULES | 450 |\n"
    )

    assert mapa_de_columnas(texto, ["GAMMA", "NEA", "VELIBO"]) == {
        "1": {"GAMMA": ["KLONAL", "30138.04"], "NEA": ["", ""], "VELIBO": ["MICROSULES", "450"]},
    }


def test_mapa_renglon_de_la_columna_rotulada_r_antes_que_la_primera_celda():
    """066 MED shape: a row counter left of the R column."""
    texto = ("| | R | CANT | Menor | MARCA | ERCO | MARCA | NUEVA ERA |\n"
             "| 5 | 3 | 40 | 40941 | JAYOR | 46890 | JAYOR | 40941 |\n")

    assert mapa_de_columnas(texto, ["ERCO", "NUEVA ERA"]) == {"3": {"ERCO": ["46890"], "NUEVA ERA": ["40941"]}}


# c10150_sept shape (T4, S8): the DROG NUEVA ERA name cell sits one column right of its prices ("prov 8"),
# over the empty "Total" column; NEA's merged name covers its price, brand and that price column.
TABLA_C10150 = (
    "| | GAMMA | | NEA | | | DROG NUEVA ERA | | | SORRENTINO |\n"
    "| renglon | prov 4 | INDICAR | prov 7 | MARCA | prov 8 | | OBSERVACIONES | MARCA | prov 9 |\n"
    "| | Unit | | Unit | | Unit | Total | | | Unit |\n"
    "| 2 | 4069.08 | GOBBI | | | 4548.5 | | | GOBBI | 6527 |\n"
    "| 26 | 990.2 | CELTYC | 1073.8 | DRAWER | 948.5 | | VTO 04/27 | DRAWER | 1213 |\n"
)
PROVEEDORES_C10150 = ["GAMMA", "NEA", "DROG NUEVA ERA", "SORRENTINO"]


def test_mapa_c10150_nombre_corrido_una_columna_a_la_derecha_de_sus_precios():
    """S8: the price column right before a name cell goes to that provider when its own columns hold no
    price in the region and the provider on its left has another price column."""
    mapa = mapa_de_columnas(TABLA_C10150, PROVEEDORES_C10150)

    assert mapa == {
        "2": {"GAMMA": ["4069.08", "GOBBI"], "NEA": ["", ""], "DROG NUEVA ERA": ["4548.5", "", "", "GOBBI"],
              "SORRENTINO": ["6527"]},
        "26": {"GAMMA": ["990.2", "CELTYC"], "NEA": ["1073.8", "DRAWER"],
               "DROG NUEVA ERA": ["948.5", "", "VTO 04/27", "DRAWER"], "SORRENTINO": ["1213"]},
    }


def test_validador_c10150_precio_bajo_el_nombre_corrido_no_es_problema():
    bloque = Bloque(indice=1, texto=TABLA_C10150, contexto="", proveedores=PROVEEDORES_C10150)
    resultado = ResultadoBloque(bloque=1, ofertas=[
        _o("2", "GAMMA", "4069.08"), _o("2", "DROG NUEVA ERA", "4548.5"), _o("2", "SORRENTINO", "6527"),
        _o("26", "NEA", "1073.8"), _o("26", "DROG NUEVA ERA", "948.5"),
    ])

    regla = validar_columnas_corridas(bloque, resultado)

    assert (regla.estado, regla.problemas) == ("pass", [])


def test_mapa_columna_vacia_del_encabezado_sigue_con_el_proveedor_de_su_izquierda_si_el_siguiente_tiene_precios():
    """S8 guard: the provider right of the price column holds prices of its own, so nothing moves."""
    texto = ("| R | NEA | | | NUEVA ERA |\n"
             "| 1 | 10 | X | 11 | 12 |\n")

    assert mapa_de_columnas(texto, ["NEA", "NUEVA ERA"]) == {"1": {"NEA": ["10", "X", "11"], "NUEVA ERA": ["12"]}}


def test_mapa_sin_encabezado_de_proveedores_es_vacio():
    texto = "| Nº | CANT. | ITEMS | | |\n| 37 | 30 | Guantes | 9100 | 273000 |\n"

    assert mapa_de_columnas(texto, ["ALFA", "BETA"]) == {}
    assert mapa_de_columnas(texto, ["", ""]) == {}
    assert mapa_de_columnas("sin tablas", ["ALFA"]) == {}


# ---------------------------------------------------------------------------
# Validator (S5)
# ---------------------------------------------------------------------------


def test_validador_farmacia_r66_cinco_ofertas_corridas():
    regla = validar_columnas_corridas(_bloque_farmacia(), _resultado_farmacia(), _perfil(PROVEEDORES_FARMACIA))

    assert (regla.regla, regla.estado, regla.severidad, regla.motivo_skip) == (
        "columna_corrida", "fail", "error", None)
    assert [(p.tipo, p.severidad, p.bloque, p.renglon) for p in regla.problemas] == [
        ("columna_corrida", "error", 1, "66")] * 5
    assert [p.detalle for p in regla.problemas] == [
        "El precio 295.5 del proveedor NUTRI CARE 5% en el renglón 66 no está en su columna del bloque 1 "
        "(celda vacía); ese precio está en la columna de REGIONAL MED",
        "El precio 334.3 del proveedor REGIONAL MED en el renglón 66 no está en su columna del bloque 1 "
        "(la celda tiene 295.5); ese precio está en la columna de COMPAÑIA MEDICA",
        "El precio 257.82 del proveedor LIDER en el renglón 66 no está en su columna del bloque 1 "
        "(celda vacía); ese precio está en la columna de NUEVA ERA",
        "El precio 279.87 del proveedor COMPAÑIA FARMACEUTICA en el renglón 66 no está en su columna del "
        "bloque 1 (celda vacía); ese precio está en la columna de BOSCH",
        "El precio 286.13 del proveedor BOSCH en el renglón 66 no está en su columna del bloque 1 "
        "(la celda tiene 279.87); ese precio está en la columna de DROG DEL LITORAL",
    ]


def test_validador_usa_la_lista_del_bloque_antes_que_la_del_perfil():
    bloque = _bloque_farmacia().model_copy(update={"proveedores": PROVEEDORES_FARMACIA})

    regla = validar_columnas_corridas(bloque, _resultado_farmacia(), _perfil(["OTRO", "NINGUNO"]))

    assert len(regla.problemas) == 5


def test_validador_oferta_correcta_columna_5_y_redondeo_no_son_problema():
    bloque = Bloque(indice=0, texto=TABLA_34_26, contexto="", proveedores=PROVEEDORES_34_26)
    resultado = ResultadoBloque(bloque=0, ofertas=[
        _o("38", "GALENO´S", "99"), _o("38", "GASTROTEX", "105.00"), _o("38", "GASTROTEX", "189.29"),
        _o("85", "GALENO´S", "1319.00"), _o("85", "SEISEME", "1.500,00"),
    ])

    regla = validar_columnas_corridas(bloque, resultado)

    assert (regla.estado, regla.problemas) == ("pass", [])


def test_validador_precio_en_la_columna_5_generica_nombra_a_su_proveedor():
    bloque = Bloque(indice=0, texto=TABLA_34_26, contexto="", proveedores=PROVEEDORES_34_26)
    resultado = ResultadoBloque(bloque=0, ofertas=[_o("38", "GALENO´S", "105")])

    [problema] = validar_columnas_corridas(bloque, resultado).problemas

    assert problema.detalle == ("El precio 105 del proveedor GALENO´S en el renglón 38 no está en su columna del "
                                "bloque 0 (la celda tiene 99); ese precio está en la columna de GASTROTEX")


def test_validador_sin_otra_columna_con_el_precio_o_con_varias_no_nombra_ninguna():
    texto = "| R | DETALLE | ALFA | BETA | GAMA |\n| 1 | Gasa | 10 | 20 | 20 |\n"
    bloque = Bloque(indice=2, texto=texto, contexto="", proveedores=["ALFA", "BETA", "GAMA"])
    resultado = ResultadoBloque(bloque=2, ofertas=[_o("1", "ALFA", "20"), _o("1", "BETA", "99")])

    problemas = validar_columnas_corridas(bloque, resultado).problemas

    assert [p.detalle for p in problemas] == [
        "El precio 20 del proveedor ALFA en el renglón 1 no está en su columna del bloque 2 (la celda tiene 10)",
        "El precio 99 del proveedor BETA en el renglón 1 no está en su columna del bloque 2 (la celda tiene 20)",
    ]


def test_validador_proveedor_sin_columna_renglon_sin_fila_o_precio_ilegible_no_son_problema():
    bloque = Bloque(indice=0, texto=TABLA_34_26, contexto="", proveedores=PROVEEDORES_34_26)
    resultado = ResultadoBloque(bloque=0, ofertas=[
        _o("38", "ZETA", "1"), _o("99", "GALENO´S", "1"), _o("38", "SEISEME", "consultar"),
    ])

    regla = validar_columnas_corridas(bloque, resultado)

    assert (regla.estado, regla.problemas) == ("pass", [])


def test_validador_sin_mapa_es_skip():
    bloque = Bloque(indice=0, texto="| 1 | Gasa | 10 |", contexto="", proveedores=["ALFA", "BETA"])
    resultado = ResultadoBloque(bloque=0, ofertas=[_o("1", "ALFA", "99")])

    regla = validar_columnas_corridas(bloque, resultado)

    assert (regla.regla, regla.estado, regla.severidad, regla.problemas) == ("columna_corrida", "skip", "error", [])
    assert regla.motivo_skip == "el bloque no tiene una tabla con encabezado de sus proveedores"


def test_validar_bloque_y_advertencias_no_corren_columna_corrida():
    """S5: until the user's decision (T3) the rule is not wired into the per-block rule sets."""
    perfil = _perfil(PROVEEDORES_FARMACIA)
    bloque, resultado = _bloque_farmacia(), _resultado_farmacia()

    reglas = validar_bloque(bloque, resultado, perfil) + validar_advertencias_bloque(bloque, resultado, perfil)

    assert "columna_corrida" not in {r.regla for r in reglas}
    assert all(p.tipo != "columna_corrida" for r in reglas for p in r.problemas)
