"""Warning validators anclaje, proveedor fuera de lista, escala de precio and desplazamiento
(openspec comparativas-agente-formatos, task 2.2, design 3.6). Spec: odd/tasks/comparativas-2-2-validadores-advertencia.md.

Blocks, results and post-processed offers are built directly: no files, no Gemini.
"""

import pytest

from services.extraccion.comparativas_agente.modelos import (
    Bloque,
    OfertaExtraida,
    OfertaProcesada,
    PerfilEstructura,
    Problema,
    ResultadoBloque,
)
from services.extraccion.comparativas_agente.postproceso import SIN_MARCA
from services.extraccion.comparativas_agente.validadores import (
    ResultadoRegla,
    validar_advertencias_bloque,
    validar_advertencias_ofertas,
    validar_anclaje,
    validar_bloque,
    validar_desplazamiento,
    validar_escala_precio,
    validar_proveedor_fuera_de_lista,
)


def _perfil(**cambios) -> PerfilEstructura:
    datos = {
        "layout": "proveedores_en_columnas",
        "patron_renglon": r"^\d+$",
        "columnas": {"renglon": "ITEM", "precio_unitario": "P. UNIT", "marca": "MARCA"},
        "ubicacion_marca": "columna propia",
        "ubicacion_proveedor": "encabezado de columna",
        "proveedores": ["ALFA", "BETA", "GAMA"],
        "no_cotiza": ["N/C"],
        "encabezados_repetidos": False,
        "tablas_partidas_entre_paginas": False,
        "numeracion_reinicia_por_seccion": False,
        "confianza": 0.9,
    }
    return PerfilEstructura(**{**datos, **cambios})


def _bloque(texto, contexto="", indice=3, **cambios) -> Bloque:
    return Bloque(indice=indice, texto=texto, contexto=contexto, **cambios)


def _o(renglon="1", proveedor="ALFA", precio="10.00", marca="", **cambios) -> OfertaExtraida:
    return OfertaExtraida(renglon=renglon, proveedor=proveedor, precio=precio, marca=marca, **cambios)


def _res(ofertas, indice=3) -> ResultadoBloque:
    return ResultadoBloque(bloque=indice, ofertas=ofertas)


def _p(renglon="1", proveedor="ALFA", precio="10.00", marca=SIN_MARCA, incluida=True, **cambios) -> OfertaProcesada:
    motivo = None if incluida else "vencimiento"
    return OfertaProcesada(
        renglon=renglon, proveedor=proveedor, precio=precio, marca=marca, precio_normalizado=precio,
        marca_normalizada=marca or SIN_MARCA, incluida=incluida, motivo_exclusion=motivo, **cambios,
    )


def _campos(problemas: list[Problema]) -> list[tuple]:
    return [(p.tipo, p.severidad, p.bloque, p.renglon) for p in problemas]


# ---------------------------------------------------------------------------
# Rule results and helpers (S4, S10)
# ---------------------------------------------------------------------------


def test_block_warning_helper_runs_anclaje_then_proveedor_with_advertencia_severity():
    bloque = _bloque("| 1 | ALFA | 10,00 |")

    resultados = validar_advertencias_bloque(bloque, _res([_o()]), _perfil())

    assert [(r.regla, r.estado, r.severidad, r.problemas, r.motivo_skip) for r in resultados] == [
        ("anclaje", "pass", "advertencia", [], None),
        ("proveedor_fuera_de_lista", "pass", "advertencia", [], None),
    ]
    assert all(isinstance(r, ResultadoRegla) for r in resultados)


def test_offer_warning_helper_runs_escala_then_desplazamiento_with_advertencia_severity():
    ofertas = [_p("1", "ALFA", "10.00"), _p("1", "BETA", "11.00"), _p("1", "GAMA", "12.00")]

    resultados = validar_advertencias_ofertas(ofertas, _perfil(), {})

    assert [(r.regla, r.estado, r.severidad, r.problemas, r.motivo_skip) for r in resultados] == [
        ("escala_precio", "pass", "advertencia", [], None),
        ("desplazamiento", "pass", "advertencia", [], None),
    ]


def test_error_helper_keeps_its_three_error_rules():
    bloque = Bloque(indice=3, texto="tabla", contexto="", renglones=["1"])
    resultado = ResultadoBloque(bloque=3, ofertas=[_o()], renglones=["1"])

    assert [(r.regla, r.severidad) for r in validar_bloque(bloque, resultado, _perfil())] == [
        ("cobertura", "error"), ("duplicados", "error"), ("esquema", "error"),
    ]


# ---------------------------------------------------------------------------
# Anclaje (S5)
# ---------------------------------------------------------------------------


def test_price_missing_from_block_text_is_one_warning_naming_renglon_and_provider():
    bloque = _bloque("| 17 | ALFA | 1.234,56 |")

    resultado = validar_anclaje(bloque, _res([_o("17", "ALFA", "999.00")]))

    assert resultado.estado == "fail"
    assert _campos(resultado.problemas) == [("anclaje", "advertencia", 3, "17")]
    assert "999.00" in resultado.problemas[0].detalle
    assert "ALFA" in resultado.problemas[0].detalle
    assert "17" in resultado.problemas[0].detalle


@pytest.mark.parametrize("texto, precio", [
    ("| 1.234,56 |", "1234.56"),
    ("| 1234.56 |", "1.234,56"),
    ("| $ 1.234 |", "1234.00"),
    ("| $ 1.234 |", "1.234"),
    ("| 1,234 |", "1234"),
    ("| 1,5 |", "1.50"),
    ("| 1 234,56 |", "1234.56"),
    ("| 1.234.567,00 |", "1234567"),
    ("| $1.234,56 |", "$ 1.234,56"),
    ("| 57 |", "57*"),
])
def test_price_anchors_in_any_argentine_reading(texto, precio):
    resultado = validar_anclaje(_bloque(f"ALFA {texto}"), _res([_o(precio=precio)]))

    assert (resultado.estado, resultado.problemas) == ("pass", [])


@pytest.mark.parametrize("texto, precio", [
    ("| 1.234,56 |", "1.23"),      # unambiguous thousands + decimal: not 1.23
    ("| 1.234,56 |", "123456"),
    ("| 10 20 |", "1020"),         # two columns separated by a space are not one number
    ("| 12,5 |", "125"),
])
def test_price_does_not_anchor_on_another_reading(texto, precio):
    resultado = validar_anclaje(_bloque(f"ALFA {texto}"), _res([_o(precio=precio)]))

    assert _campos(resultado.problemas) == [("anclaje", "advertencia", 3, "1")]


def test_unreadable_price_is_not_an_anclaje_warning():
    resultado = validar_anclaje(_bloque("ALFA | consultar |"), _res([_o(precio="consultar")]))

    assert (resultado.estado, resultado.problemas) == ("pass", [])


def test_brand_and_provider_anchor_on_normalized_text():
    bloque = _bloque("| 1 | Droguería  Alfa | 10,00 | Laboratorio ÉLEA S.A. |")
    oferta = _o(proveedor="DROGUERIA ALFA", marca="elea")

    assert validar_anclaje(bloque, _res([oferta])).problemas == []


def test_provider_anchors_on_block_context():
    bloque = _bloque("| 1 | 10,00 |", contexto="Proveedores: ALFA")

    assert validar_anclaje(bloque, _res([_o(proveedor="ALFA")])).problemas == []


def test_brand_and_provider_missing_from_text_are_one_warning_each():
    bloque = _bloque("| 1 | 10,00 | ELEA |")
    resultado = validar_anclaje(bloque, _res([_o(proveedor="DELTA", marca="BAGO")]))

    assert _campos(resultado.problemas) == [("anclaje", "advertencia", 3, "1")] * 2
    detalles = " ".join(p.detalle for p in resultado.problemas)
    assert "BAGO" in detalles and "DELTA" in detalles


def test_words_in_another_order_anchor_inside_one_window():
    bloque = _bloque("| 1 | ALFA | 10,00 | elea laboratorio |")

    assert validar_anclaje(bloque, _res([_o(marca="LABORATORIO ELEA")])).problemas == []


def test_brand_anchors_with_85_percent_of_its_words_in_one_window():
    # 6 of 7 words (85.7%) in a 7-word window
    bloque = _bloque("ALFA 10,00 | amoxicilina clavulanico 875 125 mg comprimidos recubiertos |")
    marca = "amoxicilina clavulanico 875 125 mg comprimidos ranurados"

    assert validar_anclaje(bloque, _res([_o(marca=marca)])).problemas == []


def test_brand_with_less_than_85_percent_of_its_words_in_one_window_is_a_warning():
    # 5 of 7 words (71.4%)
    bloque = _bloque("ALFA 10,00 | amoxicilina clavulanico 875 125 mg tabletas recubiertas |")
    marca = "amoxicilina clavulanico 875 125 mg comprimidos ranurados"

    assert _campos(validar_anclaje(bloque, _res([_o(marca=marca)])).problemas) == [("anclaje", "advertencia", 3, "1")]


def test_words_spread_over_the_text_do_not_anchor():
    bloque = _bloque("ALFA 10,00 | laboratorio | " + "x " * 20 + "| elea |")

    assert len(validar_anclaje(bloque, _res([_o(marca="LABORATORIO ELEA")])).problemas) == 1


@pytest.mark.parametrize("marca", ["", "  ", "-", "/"])
def test_empty_or_symbol_only_brand_is_not_checked(marca):
    assert validar_anclaje(_bloque("ALFA 10,00"), _res([_o(marca=marca)])).problemas == []


def test_alternative_offers_are_anchored_too():
    bloque = _bloque("ALFA 10,00")
    resultado = validar_anclaje(bloque, _res([_o(precio="20.00", alt=True)]))

    assert _campos(resultado.problemas) == [("anclaje", "advertencia", 3, "1")]


@pytest.mark.parametrize("marca", ["sin marca", "SIN MARCA", "S/M", " Sin  Marca "])
def test_s4_a_brand_read_as_sin_marca_is_not_checked(marca):
    """Task 2.8 S4: most of the 4,127 brand false positives of 2.2c were "sin marca"."""
    resultado = validar_anclaje(_bloque("| 1 | ALFA | 10,00 |"), _res([_o(marca=marca)]))

    assert (resultado.estado, resultado.problemas) == ("pass", [])


def test_s4_a_brand_not_read_as_sin_marca_is_still_checked():
    resultado = validar_anclaje(_bloque("| 1 | ALFA | 10,00 |"), _res([_o(marca="sin marca BAGO")]))

    assert _campos(resultado.problemas) == [("anclaje", "advertencia", 3, "1")]


@pytest.mark.parametrize("proveedor", ["Proveedor 3", "Proveedor 12206"])
def test_s5_an_anonymous_provider_is_not_anchored(proveedor):
    """Task 2.8 S5: names extractor._nombre_de_proveedor generates (position + 1, or a vendor id)."""
    resultado = validar_anclaje(_bloque("| 1 | 10,00 |"), _res([_o(proveedor=proveedor)]))

    assert (resultado.estado, resultado.problemas) == ("pass", [])


@pytest.mark.parametrize("proveedor", ["Proveedor 3", "Proveedor 12206"])
def test_s5_an_anonymous_provider_is_not_out_of_the_list(proveedor):
    """Task 2.8 S5: PEDIDO 2099 and PEDIDO 725, nov_26 "Proveedor 12206"."""
    resultado = validar_proveedor_fuera_de_lista(_bloque("t"), _res([_o(proveedor=proveedor)]), _perfil())

    assert (resultado.estado, resultado.problemas) == ("pass", [])


@pytest.mark.parametrize("proveedor", ["Proveedor Delta", "proveedor 3", "Proveedor 3 SRL"])
def test_s5_a_provider_name_the_extractor_does_not_generate_is_still_checked(proveedor):
    bloque = _bloque("| 1 | 10,00 |")

    assert _campos(validar_anclaje(bloque, _res([_o(proveedor=proveedor)])).problemas) == [
        ("anclaje", "advertencia", 3, "1")]
    assert _campos(validar_proveedor_fuera_de_lista(bloque, _res([_o(proveedor=proveedor)]), _perfil()).problemas) == [
        ("proveedor_fuera_de_lista", "advertencia", 3, "1")]


@pytest.mark.parametrize("texto, precio", [
    ("| 3 .210,00 |", "3 .210,00"),      # Faltas Ocasa
    ("| 5 99,00 |", "5 99,00"),
    ("| 6 5,00 |", "6 5,00"),
    ("| 5   99,00 |", "5 99,00*"),     # whitespace collapsed, * dropped
    ("| 3 .210,00* |", "3  .210,00"),
])
def test_s6_a_price_anchors_as_written(texto, precio):
    resultado = validar_anclaje(_bloque(f"ALFA {texto}"), _res([_o(precio=precio)]))

    assert (resultado.estado, resultado.problemas) == ("pass", [])


@pytest.mark.parametrize("texto, precio", [
    ("| 15 99,00 |", "5 99,00"),        # inside a longer number
    ("| 5 99,001 |", "5 99,00"),
])
def test_s6_a_price_written_inside_a_longer_number_does_not_anchor(texto, precio):
    resultado = validar_anclaje(_bloque(f"ALFA {texto}"), _res([_o(precio=precio)]))

    assert _campos(resultado.problemas) == [("anclaje", "advertencia", 3, "1")]


def test_anclaje_skips_a_block_without_text():
    resultado = validar_anclaje(_bloque("  ", contexto="ALFA"), _res([_o()]))

    assert (resultado.estado, resultado.severidad, resultado.problemas) == ("skip", "advertencia", [])
    assert resultado.motivo_skip


# ---------------------------------------------------------------------------
# Proveedor fuera de lista (S6)
# ---------------------------------------------------------------------------


def test_provider_not_in_profile_is_one_warning_per_renglon():
    ofertas = [_o("1", "DELTA"), _o("1", "DELTA", alt=True), _o("2", "DELTA"), _o("1", "ALFA")]

    resultado = validar_proveedor_fuera_de_lista(_bloque("t"), _res(ofertas), _perfil())

    assert resultado.estado == "fail"
    assert _campos(resultado.problemas) == [
        ("proveedor_fuera_de_lista", "advertencia", 3, "1"),
        ("proveedor_fuera_de_lista", "advertencia", 3, "2"),
    ]
    assert all("DELTA" in p.detalle for p in resultado.problemas)


def test_provider_written_differently_is_in_the_list():
    ofertas = [_o(proveedor="Alfa S.A."), _o(proveedor="béta")]

    assert validar_proveedor_fuera_de_lista(_bloque("t"), _res(ofertas), _perfil()).problemas == []


def test_provider_of_the_block_list_is_in_the_list():
    bloque = _bloque("t", proveedores=["DELTA", ""])

    assert validar_proveedor_fuera_de_lista(bloque, _res([_o(proveedor="DELTA")]), _perfil()).problemas == []


def test_proveedor_skips_without_provider_lists():
    resultado = validar_proveedor_fuera_de_lista(_bloque("t"), _res([_o(proveedor="DELTA")]), _perfil(proveedores=[]))

    assert (resultado.estado, resultado.severidad, resultado.problemas) == ("skip", "advertencia", [])
    assert resultado.motivo_skip


# ---------------------------------------------------------------------------
# Escala de precio (S7, S9)
# ---------------------------------------------------------------------------


def test_price_ten_times_the_median_or_a_tenth_is_a_warning():
    ofertas = [
        _p("1", "ALFA", "100.00"), _p("1", "BETA", "110.00"), _p("1", "GAMA", "1100.00"),   # 10x exactly
        _p("2", "ALFA", "11.00"), _p("2", "BETA", "110.00"), _p("2", "GAMA", "120.00"),     # 1/10 exactly
        _p("3", "ALFA", "100.00"), _p("3", "BETA", "110.00"), _p("3", "GAMA", "1099.00"),   # below 10x
    ]

    resultado = validar_escala_precio(ofertas, {(None, "1"): 4, (None, "2"): 5})

    assert resultado.estado == "fail"
    assert _campos(resultado.problemas) == [
        ("escala_precio", "advertencia", 4, "1"),
        ("escala_precio", "advertencia", 5, "2"),
    ]
    assert "GAMA" in resultado.problemas[0].detalle and "1100.00" in resultado.problemas[0].detalle
    assert "ALFA" in resultado.problemas[1].detalle


def test_escala_names_no_block_when_the_mapping_lacks_the_renglon():
    ofertas = [_p("1", "ALFA", "1.00"), _p("1", "BETA", "100.00"), _p("1", "GAMA", "110.00")]

    assert _campos(validar_escala_precio(ofertas, {}).problemas) == [("escala_precio", "advertencia", None, "1")]


def test_escala_counts_only_included_non_alternative_offers():
    ofertas = [
        _p("1", "ALFA", "100.00"), _p("1", "BETA", "110.00"), _p("1", "GAMA", "120.00"),
        _p("1", "ALFA", "9000.00", alt=True), _p("1", "BETA", "9000.00", incluida=False),
    ]

    assert validar_escala_precio(ofertas, {}).estado == "pass"


def test_escala_groups_by_sheet_and_renglon():
    ofertas = [
        _p("1", "ALFA", "100.00", hoja="A"), _p("1", "BETA", "110.00", hoja="A"), _p("1", "GAMA", "120.00", hoja="A"),
        _p("1", "ALFA", "5000.00", hoja="B"), _p("1", "BETA", "5100.00", hoja="B"), _p("1", "GAMA", "5200.00", hoja="B"),
    ]

    assert validar_escala_precio(ofertas, {}).estado == "pass"


def test_escala_skips_without_a_renglon_of_three_offers():
    ofertas = [_p("1", "ALFA", "1.00"), _p("1", "BETA", "1000.00")]

    resultado = validar_escala_precio(ofertas, {})

    assert (resultado.estado, resultado.severidad, resultado.problemas) == ("skip", "advertencia", [])
    assert resultado.motivo_skip


# ---------------------------------------------------------------------------
# Desplazamiento (S8, S9)
# ---------------------------------------------------------------------------


def _pares(iguales: int, distintos: int, a="ALFA", b="BETA") -> list[OfertaProcesada]:
    ofertas = []
    for n in range(1, iguales + distintos + 1):
        precio_b = "10.00" if n <= iguales else f"{10 + n}.00"
        ofertas += [_p(str(n), a, "10.00"), _p(str(n), b, precio_b)]
    return ofertas


def test_contiguous_pair_with_equal_prices_in_three_of_four_renglones_warns_each_renglon():
    resultado = validar_desplazamiento(_pares(3, 1), _perfil(), {(None, "2"): 7})

    assert resultado.estado == "fail"
    assert _campos(resultado.problemas) == [
        ("desplazamiento", "advertencia", None, "1"),
        ("desplazamiento", "advertencia", 7, "2"),
        ("desplazamiento", "advertencia", None, "3"),
    ]
    assert all("ALFA" in p.detalle and "BETA" in p.detalle for p in resultado.problemas)


@pytest.mark.parametrize("iguales, distintos", [(2, 0), (3, 4)])
def test_pair_below_three_renglones_or_half_of_the_shared_ones_passes(iguales, distintos):
    assert validar_desplazamiento(_pares(iguales, distintos), _perfil(), {}).estado == "pass"


def test_non_contiguous_providers_with_equal_prices_pass():
    assert validar_desplazamiento(_pares(3, 0, "ALFA", "GAMA"), _perfil(), {}).estado == "pass"


def test_pair_check_only_runs_with_providers_in_columns():
    for layout, estado in [("proveedores_en_columnas", "fail"), ("mixto", "fail"),
                           ("proveedores_en_filas", "pass"), ("bloque_por_proveedor", "pass")]:
        assert validar_desplazamiento(_pares(3, 0), _perfil(layout=layout), {}).estado == estado, layout


def test_s13_a_brand_equal_to_another_provider_name_is_not_checked():
    """Task 2.8 S13 (user L5, "Sacar esta verificación"): replaces the 2.2 test
    test_brand_equal_to_another_provider_name_is_a_warning_per_offer (a lab can bid too)."""
    ofertas = [_p("1", "ALFA", "10.00", marca="Beta S.A."), _p("2", "GAMA", "12.00", marca="GAMA")]

    resultado = validar_desplazamiento(ofertas, _perfil(layout="proveedores_en_filas"), {(None, "1"): 2})

    assert (resultado.estado, resultado.problemas) == ("pass", [])


def test_s13_the_same_brand_in_three_providers_of_a_renglon_is_not_checked():
    """Task 2.8 S13 (user L5, "Sacarla"): replaces the 2.2 test
    test_same_brand_in_three_providers_of_a_renglon_is_one_warning (same-lab offers are legit)."""
    ofertas = [_p("3", "ALFA", "10.00", marca="IVAX"), _p("3", "BETA", "11.00", marca="ivax"),
               _p("3", "GAMA", "12.00", marca="IVAX")]

    resultado = validar_desplazamiento(ofertas, _perfil(), {})

    assert (resultado.estado, resultado.problemas) == ("pass", [])


def test_desplazamiento_skips_without_offers():
    resultado = validar_desplazamiento([], _perfil(), {})

    assert (resultado.estado, resultado.severidad, resultado.problemas) == ("skip", "advertencia", [])
    assert resultado.motivo_skip


# ---------------------------------------------------------------------------
# Round 2 (task 2.8 S11, S12)
# ---------------------------------------------------------------------------

from services.extraccion.comparativas_agente.validadores import (  # noqa: E402
    REGLAS_INFORMATIVAS,
    ContextoDocumento,
)


def _proc(renglon, proveedor, precio, marca="", motivo=None, **cambios) -> OfertaProcesada:
    return OfertaProcesada(
        renglon=renglon, proveedor=proveedor, precio=precio, marca=marca, precio_normalizado=precio,
        marca_normalizada=marca or SIN_MARCA, incluida=motivo is None, motivo_exclusion=motivo, **cambios,
    )


@pytest.mark.parametrize("motivo", ["vencimiento", "alt", "duplicada", "desestimada"])
def test_s11_an_offer_the_post_process_excludes_is_not_anchored(motivo):
    """JUNIO r1 Comarsa, excluded for vencimiento."""
    bloque = _bloque("| 1 | ALFA | 10,00 |")
    resultado = _res([_o("01", "COMARSA", "99,00", "BAGO")])
    documento = ContextoDocumento(procesadas=(_proc("1", "Comarsa", "99,00", "BAGO", motivo=motivo),))

    assert len(validar_anclaje(bloque, resultado).problemas) == 3
    assert validar_anclaje(bloque, resultado, documento=documento).problemas == []


def test_s11_an_included_offer_is_still_anchored_with_the_document_context():
    bloque = _bloque("| 1 | ALFA | 10,00 |")
    resultado = _res([_o("1", "ALFA", "99,00")])
    documento = ContextoDocumento(procesadas=(_proc("1", "ALFA", "99,00"),))

    assert _campos(validar_anclaje(bloque, resultado, documento=documento).problemas) == [
        ("anclaje", "advertencia", 3, "1")]


def test_s11_a_provider_whose_key_is_in_the_profile_list_anchors_with_the_document_context():
    """Pliego 461 "DISTRIBUIDORA URQUIZA DE ARRIAS ALEJANDRO"."""
    bloque = _bloque("| 1 | 10,00 |")
    resultado = _res([_o("1", "DISTRIBUIDORA URQUIZA DE ARRIAS ALEJANDRO", "10,00")])
    documento = ContextoDocumento(proveedores=("ALFA", "Distribuidora Urquiza de Arrias Alejandro S.R.L."))

    assert _campos(validar_anclaje(bloque, resultado).problemas) == [("anclaje", "advertencia", 3, "1")]
    assert validar_anclaje(bloque, resultado, documento=documento).problemas == []
    otro = _res([_o("1", "DELTA", "10,00")])
    assert _campos(validar_anclaje(bloque, otro, documento=documento).problemas) == [("anclaje", "advertencia", 3, "1")]


@pytest.mark.parametrize("texto, precio", [
    ("| 19 | 2000 | FENOBARBITAL | ROSPAW | $ 2 95,00 |  |  |", "295,00"),            # Faltas Ocasa ERCO r19
    ("| 26 | 150 | HIDROCORTISONA | CELTYC | $ 2 .690,00 |  |  |", "2.690,00"),       # r26
    ("| 28 | 140 | IOPAMIDOL | GOBBI/ BAYER | $ 4 9.900,00 | GOBBI |", "49.900,00"),  # r28
    ("| 28 | GOBBI | $ 3 6.145,00 |", "36145.00"),
])
def test_s11_a_price_split_by_a_space_inside_a_dollar_cell_anchors(texto, precio):
    """Faltas Ocasa: the PDF text splits digits of a "$" cell ("$ 2 95,00"); the model reads 295,00."""
    resultado = validar_anclaje(_bloque(texto), _res([_o(precio=precio, proveedor="ERCO SRL")]),
                                documento=ContextoDocumento(proveedores=("ERCO SRL",)))

    assert (resultado.estado, resultado.problemas) == ("pass", [])


@pytest.mark.parametrize("texto, precio", [
    ("| $ 10 20 |", "1020"),            # no decimals: two numbers
    ("| 10 20,00 |", "1020,00"),        # no "$": a quantity and a price
    ("| $ 2 95,00 |", "2,95"),
])
def test_s11_a_split_price_only_joins_inside_a_dollar_cell_with_decimals(texto, precio):
    resultado = validar_anclaje(_bloque(f"ALFA {texto}"), _res([_o(precio=precio)]))

    assert _campos(resultado.problemas) == [("anclaje", "advertencia", 3, "1")]


def test_s11_validar_advertencias_bloque_passes_the_document_context():
    bloque = _bloque("| 1 | 10,00 |")
    resultado = _res([_o("1", "DELTA S.A.", "10,00")])
    documento = ContextoDocumento(proveedores=("ALFA", "Delta"))

    reglas = validar_advertencias_bloque(bloque, resultado, _perfil(), documento=documento)

    assert [(r.regla, r.estado) for r in reglas] == [("anclaje", "pass"), ("proveedor_fuera_de_lista", "fail")]
    assert [r.estado for r in validar_advertencias_bloque(bloque, resultado, _perfil())] == ["fail", "fail"]


def test_s12_escala_de_precio_is_the_only_informative_rule():
    """User L5: escala warns without reprocessing; 2.3 reads this constant."""
    assert REGLAS_INFORMATIVAS == frozenset({"escala_precio"})
