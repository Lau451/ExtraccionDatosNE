"""Deterministic post-process: valid-offer criteria CO-1 to CO-12 and normalizations
(openspec comparativas-agente-formatos, spec "criterios de oferta válida", design 3.7, task 1.10b)."""

import json

import pytest

from services.extraccion.comparativas_agente.modelos import (
    Adjudicacion,
    OfertaExtraida,
    OfertaProcesada,
    PerfilEstructura,
    Precio5,
    Traza,
)
from services.extraccion.comparativas_agente.postproceso import (
    CRITERIOS_OFERTA_V1,
    CRITERIOS_OFERTA_V2,
    CRITERIOS_OFERTA_V3,
    CRITERIOS_OFERTA_V4,
    CRITERIOS_OFERTA_V5,
    CRITERIOS_OFERTA_VERSION,
    MARCAS_TIPEO_VERSION,
    SIN_MARCA,
    aplicar_postproceso,
    columna_de_marca_guardada,
    es_oferta,
    mapa_de_marcas,
    normalizar_marca,
    reaplicar_postproceso,
)

_SIN_ROL_DE_MARCA = {"renglon": "ITEM", "descripcion": "DESCRIPCION", "precio_unitario": "P. UNIT"}


def _perfil(columnas=None, **cambios) -> PerfilEstructura:
    datos = {
        "layout": "proveedores_en_columnas",
        "patron_renglon": r"^\d+$",
        "columnas": {"renglon": "ITEM", "precio_unitario": "P. UNIT", "marca": "MARCA"} if columnas is None else columnas,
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


def _o(renglon="1", proveedor="ALFA", precio="10.00", marca="ELEA", **cambios) -> OfertaExtraida:
    return OfertaExtraida(renglon=renglon, proveedor=proveedor, precio=precio, marca=marca, **cambios)


def _decision(oferta, perfil=None):
    (procesada,) = aplicar_postproceso([oferta], perfil or _perfil(), columna_de_marca=True)
    return procesada.incluida, procesada.motivo_exclusion


# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------

def test_criteria_and_typo_map_are_versioned_for_the_trace():
    assert list(CRITERIOS_OFERTA_V1) == [f"CO-{n}" for n in range(1, 12)]
    # Task 1.31: V2 adds the adjudication-block brand rule to the V1 criteria.
    assert list(CRITERIOS_OFERTA_V2) == [*CRITERIOS_OFERTA_V1, "MARCA-ADJUDICACION"]
    assert {k: CRITERIOS_OFERTA_V2[k] for k in CRITERIOS_OFERTA_V1} == CRITERIOS_OFERTA_V1
    # Task 1.30 (FARMACIA): V3 adds CO-4b, a renglon note that rejects every offer rejects none.
    assert list(CRITERIOS_OFERTA_V3) == [*CRITERIOS_OFERTA_V2, "CO-4b"]
    assert {k: CRITERIOS_OFERTA_V3[k] for k in CRITERIOS_OFERTA_V2} == CRITERIOS_OFERTA_V2
    # Task 2.0e: V4 adds CO-12, a provider with a 5% column has one offer at its 5% price.
    assert list(CRITERIOS_OFERTA_V4) == [*CRITERIOS_OFERTA_V3, "CO-12"]
    assert {k: CRITERIOS_OFERTA_V4[k] for k in CRITERIOS_OFERTA_V3} == CRITERIOS_OFERTA_V3
    # Comparativas CO-3 (2026-12-04): V5 rewrites CO-3, two brands of one provider keep the cheapest.
    assert list(CRITERIOS_OFERTA_V5) == list(CRITERIOS_OFERTA_V4)
    assert {k: v for k, v in CRITERIOS_OFERTA_V5.items() if k != "CO-3"} == {
        k: v for k, v in CRITERIOS_OFERTA_V4.items() if k != "CO-3"}
    assert CRITERIOS_OFERTA_V5["CO-3"] != CRITERIOS_OFERTA_V4["CO-3"]
    assert CRITERIOS_OFERTA_VERSION == "CRITERIOS_OFERTA_V5"
    assert MARCAS_TIPEO_VERSION == "MARCAS_TIPEO_V2"
    assert Traza(prompt_base="PROMPT_BASE_V1", criterios=CRITERIOS_OFERTA_VERSION).criterios == "CRITERIOS_OFERTA_V5"


# ---------------------------------------------------------------------------
# CO-1 to CO-11
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("precio", ["", "0", "0,00", "NO COTIZA", "no cotiza", "-", "N/C", "abc"])
def test_co1_a_cell_without_price_with_price_0_or_no_cotiza_is_not_an_offer(precio):
    ofertas = [_o(precio="12,50"), _o(proveedor="BETA", precio=precio), _o(proveedor="GAMA", precio="13")]
    salida = aplicar_postproceso(ofertas, _perfil(), columna_de_marca=True)
    assert [(o.proveedor, o.precio_normalizado) for o in salida] == [("ALFA", "12.50"), ("GAMA", "13.00")]
    assert es_oferta(precio, _perfil()) is False


@pytest.mark.parametrize("precio", ["12,50", "$1.234,56", "57*", " 7 "])
def test_co1_the_extractor_reads_a_price_as_the_post_process_does(precio):
    assert es_oferta(precio, _perfil()) is True


def test_co2_an_alternative_offer_is_excluded_as_alt():
    assert _decision(_o(alt=True)) == (False, "alt")
    assert _decision(_o()) == (True, None)


def test_co2_the_adjudicated_alternative_of_a_preadjudication_sheet_is_included():
    assert _decision(_o(alt=True, adjudicada=True)) == (True, None)


def test_co3_the_adjudicated_price_is_the_providers_offer_in_its_row():
    salida = aplicar_postproceso([_o(precio="10"), _o(precio="9", marca="KLONAL", adjudicada=True)], _perfil(),
                                 columna_de_marca=True)
    assert [(o.incluida, o.motivo_exclusion) for o in salida] == [(False, "alt"), (True, None)]


def _co3(ofertas, columna_de_marca=True):
    salida = aplicar_postproceso(ofertas, _perfil(), columna_de_marca=columna_de_marca)
    return [(o.marca_normalizada, o.precio_normalizado, o.incluida, o.motivo_exclusion) for o in salida]


def test_co3_two_prices_with_two_brands_of_one_provider_in_one_row_keep_the_cheapest():
    # User 2026-12-04: "EN EL CASO QUE COTICEN DOS MARCAR Y NO SE REFIERA A UNA ALTERNATIVA VA LA MAS BARATA".
    # 624.26 r15, Drog. del Litoral SA.
    assert _co3([
        _o(renglon="15", proveedor="Drog. del Litoral SA", precio="345,60", marca="MEGALABS"),
        _o(renglon="15", proveedor="Drog. del Litoral SA", precio="304,75", marca="LAFEDAR"),
        _o(renglon="15", proveedor="BETA", precio="300"),
    ]) == [
        ("MEGALABS", "345.60", False, "alt"), ("LAFEDAR", "304.75", True, None), ("ELEA", "300.00", True, None)]
    # ANAULA r248, DNM FARMA.
    assert _co3([
        _o(renglon="248", proveedor="DNM FARMA", precio="301935", marca="ABBVIE"),
        _o(renglon="248", proveedor="DNM FARMA", precio="243997", marca="SEVOCRIS IMA"),
    ]) == [("ABBVIE", "301935.00", False, "alt"), ("IMA", "243997.00", True, None)]  # typo map


def test_co3_the_cheapest_of_two_brands_is_kept_when_it_comes_first_too():
    assert _co3([_o(precio="9", marca="KLONAL"), _o(precio="10", marca="ELEA")]) == [
        ("KLONAL", "9.00", True, None), ("ELEA", "10.00", False, "alt")]


def test_co3_two_prices_with_the_same_brand_keep_the_first():
    # tasks.md 1.x "CO-3 vale también con la misma marca": brands compared without case.
    assert _co3([_o(precio="10", marca="ELEA"), _o(precio="9", marca="elea")]) == [
        ("ELEA", "10.00", True, None), ("elea", "9.00", False, "alt")]


def test_co3_two_prices_with_one_brand_and_sin_marca_keep_the_first():
    assert _co3([_o(precio="10", marca="ELEA"), _o(precio="9", marca="")]) == [
        ("ELEA", "10.00", True, None), (SIN_MARCA, "9.00", False, "alt")]


def test_co3_ui_is_no_brand_so_the_first_price_is_kept():
    # ANAULA r108 DROGUERIA MONUMENTO: "UI" (international units) is no brand (user, 2026-12-04).
    assert normalizar_marca("UI") == SIN_MARCA
    assert _co3([_o(precio="1414980", marca="BIOFACTOR PM48140"), _o(precio="1300000", marca="UI")]) == [
        ("BIOFACTOR PM48140", "1414980.00", True, None), (SIN_MARCA, "1300000.00", False, "alt")]


def test_co3_without_a_brand_column_two_prices_keep_the_first():
    assert _co3([_o(precio="10", marca="ELEA"), _o(precio="9", marca="KLONAL")], columna_de_marca=False) == [
        (SIN_MARCA, "10.00", True, None), (SIN_MARCA, "9.00", False, "alt")]


def test_co3_the_adjudicated_price_wins_over_a_cheaper_brand():
    assert _co3([_o(precio="9", marca="KLONAL"), _o(precio="10", marca="ELEA", adjudicada=True)]) == [
        ("KLONAL", "9.00", False, "alt"), ("ELEA", "10.00", True, None)]


def test_co3_reapplying_keeps_the_cheapest_brand():
    ofertas = [_o(precio="345,60", marca="MEGALABS"), _o(precio="304,75", marca="LAFEDAR")]
    procesadas = aplicar_postproceso(ofertas, _perfil(), columna_de_marca=True)
    guardadas = [OfertaProcesada.model_validate(o.model_dump(mode="json")) for o in procesadas]
    salida = reaplicar_postproceso(guardadas, _perfil(), _traza(columna_de_marca=True))
    assert salida == procesadas
    assert [(o.marca_normalizada, o.incluida, o.motivo_exclusion) for o in salida] == [
        ("MEGALABS", False, "alt"), ("LAFEDAR", True, None)]


def test_co3_the_same_provider_in_another_renglon_is_not_a_second_price():
    salida = aplicar_postproceso([_o(renglon="1"), _o(renglon="2", precio="20")], _perfil(), columna_de_marca=True)
    assert [o.incluida for o in salida] == [True, True]


def test_co3_the_same_provider_and_renglon_in_another_sheet_is_not_a_second_price():
    # Task 1.30: CO-3 groups by sheet too; renglon numbers restart in each sheet of a workbook.
    salida = aplicar_postproceso(
        [_o(precio="10", hoja="Hoja1"), _o(precio="20", marca="KLONAL", hoja="Hoja2")], _perfil(),
        columna_de_marca=True)
    assert [(o.hoja, o.incluida, o.motivo_exclusion) for o in salida] == [
        ("Hoja1", True, None), ("Hoja2", True, None)]


def test_co4_an_offer_rejected_in_the_document_is_excluded_as_desestimada():
    assert _decision(_o(desestimada=True)) == (False, "desestimada")


@pytest.mark.parametrize("marca, nota", [
    ("ELEA", "Vto 4/27"),
    ("ELEA", "VTO"),
    ("ELEA", "V.T.O. 12/2026"),
    ("ELEA", "VCTO 11/26"),
    ("ELEA", "vencimiento 30/06/2026"),
    ("ELEA", "VENC. 5/27"),
    ("ELEA", "CORTO VENCIMIENTO"),
    ("ELEA", "SIN CANJE"),
    ("ELEA", "S/CANJE"),
    ("ELEA", "SIN DEVOLUCION"),
    ("ELEA", "sin devolución"),
    ("KLONAL VTO 12/26", ""),
])
def test_co5_the_offers_own_text_mentioning_expiry_excludes_it(marca, nota):
    """Spec example: "Vto 4/27" next to the price -> incluida = false, motivo vencimiento."""
    assert _decision(_o(marca=marca, nota=nota)) == (False, "vencimiento")


@pytest.mark.parametrize("marca, nota", [
    ("ELEA", ""),
    ("VANNIER", "Entrega inmediata"),
    ("ELEA", "Envase x 10 comp"),
    ("VENTAFAR", "Venta libre"),
])
def test_co5_an_offer_text_without_an_expiry_keeps_it(marca, nota):
    assert _decision(_o(marca=marca, nota=nota)) == (True, None)


@pytest.mark.parametrize("nota", ["31/7/2027.", "v. 7/26", "10/26"])
def test_co6_a_loose_date_in_the_providers_remark_excludes_it(nota):
    assert _decision(_o(nota=nota)) == (False, "vencimiento")


def test_co6_a_price_marked_with_an_asterisk_is_short_expiry():
    (procesada,) = aplicar_postproceso([_o(precio="57*")], _perfil(), columna_de_marca=True)
    assert (procesada.incluida, procesada.motivo_exclusion, procesada.precio_normalizado) == (
        False, "vencimiento", "57.00")


@pytest.mark.parametrize("nota", ["x 10 comp", "2 x 1", "Presentación 1/2 litro", "500 mg"])
def test_co6_numbers_that_are_not_a_date_keep_the_offer(nota):
    assert _decision(_o(nota=nota)) == (True, None)


@pytest.mark.parametrize("nota", ["+ de 1 año", "VTO + de 1 año", "Vto: +de 1 ano"])
def test_co7_more_than_one_year_does_not_count_as_expiry(nota):
    """Spec example: an offer with remark "+ de 1 año" stays included."""
    assert _decision(_o(nota=nota)) == (True, None)


def test_co7_only_the_offers_own_text_counts():
    """Renglon notes, the buyer's description and document headers never reach the offer: the
    post-process only reads marca and nota (design 3.4), so a description with a date is no expiry."""
    assert _decision(_o(marca="ELEA", nota="")) == (True, None)


def test_co8_after_a_first_price_excluded_for_expiry_the_second_one_is_the_offer():
    salida = aplicar_postproceso(
        [_o(precio="8", marca="ELEA", nota="Vto 4/27"), _o(precio="10", marca="KLONAL")], _perfil(),
        columna_de_marca=True)
    assert [(o.incluida, o.motivo_exclusion) for o in salida] == [(False, "vencimiento"), (True, None)]


def test_co9_a_repeated_provider_row_that_copies_the_neighbor_renglon_is_duplicada():
    salida = aplicar_postproceso(
        [
            _o(renglon="1", precio="10.00"),
            _o(renglon="2", precio="20.00"),
            _o(renglon="2", precio="10.00", marca="KLONAL"),
            _o(renglon="3", proveedor="BETA", precio="5"),
        ],
        _perfil(),
        columna_de_marca=True,
    )
    assert [(o.renglon, o.incluida, o.motivo_exclusion) for o in salida] == [
        ("1", True, None), ("2", True, None), ("2", False, "duplicada"), ("3", True, None)]


def test_co9_a_copy_from_the_next_renglon_is_duplicada_too():
    salida = aplicar_postproceso(
        [_o(renglon="1", precio="30"), _o(renglon="1", precio="10"), _o(renglon="2", precio="30")], _perfil(),
        columna_de_marca=True)
    assert [(o.incluida, o.motivo_exclusion) for o in salida] == [(False, "duplicada"), (True, None), (True, None)]


def test_co9_a_renglon_of_another_sheet_is_not_a_neighbor():
    # Task 1.30: the last renglon of Hoja1 is not the neighbor of the first renglon of Hoja2.
    salida = aplicar_postproceso(
        [
            _o(renglon="5", precio="10", hoja="Hoja1"),
            _o(renglon="1", precio="20", hoja="Hoja2"),
            _o(renglon="1", precio="10", marca="KLONAL", hoja="Hoja2"),
        ],
        _perfil(),
        columna_de_marca=True,
    )
    # The 10 of Hoja2 is not duplicada; with two brands CO-3 keeps it as the cheapest (V5).
    assert [(o.hoja, o.renglon, o.incluida, o.motivo_exclusion) for o in salida] == [
        ("Hoja1", "5", True, None), ("Hoja2", "1", False, "alt"), ("Hoja2", "1", True, None)]


def test_co9_the_same_price_in_a_neighbor_renglon_without_a_repeated_row_is_kept():
    salida = aplicar_postproceso([_o(renglon="1", precio="10"), _o(renglon="2", precio="10")], _perfil(),
                                 columna_de_marca=True)
    assert [o.incluida for o in salida] == [True, True]


def test_co10_offers_of_a_renglon_with_quantity_0_or_not_bought_are_included():
    assert _decision(_o(nota="NO SE COMPRA")) == (True, None)


def test_co11_a_price_far_from_the_rest_is_included_as_is():
    salida = aplicar_postproceso(
        [_o(precio="10"), _o(proveedor="BETA", precio="11"), _o(proveedor="GAMA", precio="1.000,00")], _perfil(),
        columna_de_marca=True)
    assert [(o.incluida, o.precio_normalizado) for o in salida] == [
        (True, "10.00"), (True, "11.00"), (True, "1000.00")]


# ---------------------------------------------------------------------------
# Normalizations
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("precio, esperado", [
    ("12,345", "12.35"),
    ("12.344", "12.34"),
    ("1.234,565", "1234.57"),
    ("$ 1.234,56", "1234.56"),
    ("1,234.5", "1234.50"),
    ("0.005", "0.01"),
])
def test_price_as_in_the_document_with_2_decimals_half_up(precio, esperado):
    (procesada,) = aplicar_postproceso([_o(precio=precio)], _perfil(), columna_de_marca=True)
    assert (procesada.precio, procesada.precio_normalizado) == (precio, esperado)


def test_provider_and_renglon_are_kept_as_given():
    (procesada,) = aplicar_postproceso([_o(proveedor="DROGUERIA ALFA S.A.", renglon="12")], _perfil(),
                                       columna_de_marca=True)
    assert (procesada.proveedor, procesada.renglon) == ("DROGUERIA ALFA S.A.", "12")


@pytest.mark.parametrize("cruda, esperada", [
    # Task 1.33e, decision "Copiar la celda tal cual": the whole cell, whitespace collapsed only.
    ("CATETER INTRAV TEFLON N 24 JELCO", "CATETER INTRAV TEFLON N 24 JELCO"),
    ("ATROPINA 1 MG AMP. BIOL C:3938", "ATROPINA 1 MG AMP. BIOL C:3938"),
    ("GUANTE  LATEX\nT 7  ACME", "GUANTE LATEX T 7 ACME"),
    ("LAFEDAR S.A.", "LAFEDAR S.A."),              # no company suffix removed
    ("ACME FARMA", "ACME FARMA"),
    ("DENVER FARMA", "DENVER"),                    # whole-cell map entry (forma_corta)
    ("KLONAL/DENVER/VANNIER", "KLONAL/DENVER/VANNIER"),  # several brands: not the first
    ("JERINGA 5 ML C/AGUJA - ACME", "JERINGA 5 ML C/AGUJA - ACME"),
    ("DENVAER JERINGA 5 ML", "DENVAER JERINGA 5 ML"),  # a map key inside a longer cell: untouched
    # The versioned map (PA-6) still rewrites a whole-cell match.
    ("QUIMICA LUAR", "LUAR"),
    ("DENVAER", "DENVER"),
    ("Denvaer", "DENVER"),
    (" DENVAER ", "DENVER"),
    ("VENT-3", "VENT 3"),
    ("NEXADRON KLONAL", "KLONAL"),
    ("Lafedar", "Lafedar"),                        # case kept as written (task 0.1c)
    ("V-CARE", "V-CARE"),
    ("  elea  ", "elea"),
    ("", SIN_MARCA),                               # never an empty field
    ("   ", SIN_MARCA),
    ("S/M", SIN_MARCA),
    ("sin marca", SIN_MARCA),
])
def test_brand_normalization(cruda, esperada):
    assert normalizar_marca(cruda) == esperada


def test_a_list_of_laboratories_is_copied_as_written():
    """Task 1.33e: the cell is copied as written; the 10-laboratories rule of 0.1c no longer applies."""
    labs = ["KLONAL", "DENVER", "VANNIER", "ELEA", "BAGO", "GADOR", "ROEMMERS", "SIDUS", "CASASCO", "RICHET"]
    assert normalizar_marca("/".join(labs)) == "/".join(labs)
    assert normalizar_marca("/".join(labs[:9])) == "/".join(labs[:9])


def test_every_brand_in_the_typo_map_is_already_normalized():
    """Re-applying the map never changes a corrected brand (idempotence)."""
    for destino in set(mapa_de_marcas().values()):
        assert normalizar_marca(destino) == destino, destino


def test_brand_from_the_marca_column_is_normalized_next_to_the_raw_one():
    (procesada,) = aplicar_postproceso([_o(marca="DENVAER")], _perfil(), columna_de_marca=True)
    assert (procesada.marca, procesada.marca_normalizada) == ("DENVAER", "DENVER")


_ROLES = ["marca", "laboratorio", "Marca/Laboratorio", "observaciones", "descripcion"]


@pytest.mark.parametrize("rol", _ROLES)
def test_the_header_signal_keeps_the_brands_whatever_the_profile_roles(rol):
    """Task 1.29: the decision comes from the document headers (parser signal of 1.21), never from
    how the model names the roles of perfil.columnas."""
    (procesada,) = aplicar_postproceso([_o(marca="ELEA")], _perfil(columnas={"renglon": "ITEM", rol: "x"}),
                                       columna_de_marca=True)
    assert procesada.marca_normalizada == "ELEA"


@pytest.mark.parametrize("rol", _ROLES)
def test_without_the_header_signal_every_offer_is_sin_marca_whatever_the_profile_roles(rol):
    """Task 1.29, decision 1.16 (strict): a "marca" role the model wrote for the end of the Detalle
    cell (COMPARA CP 30-26 with gemini-2.5-flash) is no brand column."""
    salida = aplicar_postproceso([_o(marca="ELEA"), _o(proveedor="BETA", marca="CORONET")],
                                 _perfil(columnas={"renglon": "ITEM", rol: "x"}), columna_de_marca=False)
    assert [o.marca_normalizada for o in salida] == [SIN_MARCA, SIN_MARCA]


def test_brand_cell_is_copied_and_typo_map_still_applies_with_the_header_signal():
    """Task 1.33e: the brand cell as written; the typo map only for a whole-cell match."""
    salida = aplicar_postproceso(
        [_o(marca="DENVAER"), _o(proveedor="BETA", marca="LAFEDAR S.A."), _o(proveedor="GAMA", marca="KLONAL/DENVER"),
         _o(proveedor="DELTA", marca="CATETER INTRAV TEFLON N 24 JELCO")],
        _perfil(columnas=_SIN_ROL_DE_MARCA), columna_de_marca=True)
    assert [(o.marca, o.marca_normalizada) for o in salida] == [
        ("DENVAER", "DENVER"), ("LAFEDAR S.A.", "LAFEDAR S.A."), ("KLONAL/DENVER", "KLONAL/DENVER"),
        ("CATETER INTRAV TEFLON N 24 JELCO", "CATETER INTRAV TEFLON N 24 JELCO")]


def test_without_the_header_signal_a_brand_cell_is_still_sin_marca():
    """Task 1.33e keeps 1.16/1.29: without a brand column, sin marca, however long the cell."""
    (procesada,) = aplicar_postproceso([_o(marca="CATETER INTRAV TEFLON N 24 JELCO")],
                                       _perfil(columnas=_SIN_ROL_DE_MARCA), columna_de_marca=False)
    assert procesada.marca_normalizada == SIN_MARCA


def test_without_marca_nor_observaciones_column_every_offer_is_sin_marca():
    """Spec example: a document without Marca nor Observaciones -> every offer carries sin marca."""
    perfil = _perfil(columnas={"renglon": "ITEM", "descripcion": "DESCRIPCION", "precio_unitario": "P. UNIT"})
    salida = aplicar_postproceso([_o(marca="ELEA"), _o(proveedor="BETA", marca="KLONAL")], perfil,
                                 columna_de_marca=False)
    assert [o.marca_normalizada for o in salida] == [SIN_MARCA, SIN_MARCA]


def test_a_brand_column_in_the_document_headers_keeps_the_brands_without_a_marca_role():
    """Task 1.21: the analyzer may omit the marca role; the parser saw a Marca header cell."""
    salida = aplicar_postproceso([_o(marca="DENVAER"), _o(proveedor="BETA", marca="KLONAL")],
                                 _perfil(columnas=_SIN_ROL_DE_MARCA), columna_de_marca=True)
    assert [o.marca_normalizada for o in salida] == ["DENVER", "KLONAL"]


def test_without_a_brand_header_nor_role_every_offer_stays_sin_marca():
    """Decision 1.16: "Observaciones : X" inside a description is no column (the signal is False)."""
    (procesada,) = aplicar_postproceso([_o(marca="VANNIER")], _perfil(columnas=_SIN_ROL_DE_MARCA),
                                       columna_de_marca=False)
    assert procesada.marca_normalizada == SIN_MARCA


def test_the_brand_decision_is_a_required_argument():
    """No silent default: the caller passes the parser signal or the stored decision."""
    with pytest.raises(TypeError):
        aplicar_postproceso([_o()], _perfil())


# ---------------------------------------------------------------------------
# Re-applying on a stored result (task 1.29)
# ---------------------------------------------------------------------------

def _guardadas(columna_de_marca):
    """Offers as a stored result keeps them (JSON round trip)."""
    procesadas = aplicar_postproceso(_mezcla(), _perfil(columnas=_SIN_ROL_DE_MARCA), columna_de_marca=columna_de_marca)
    return [OfertaProcesada.model_validate(o.model_dump(mode="json")) for o in procesadas]


def _traza(**cambios):
    return Traza.model_validate({"prompt_base": "PROMPT_BASE_V1", "criterios": CRITERIOS_OFERTA_VERSION, **cambios})


@pytest.mark.parametrize("columna_de_marca", [True, False])
def test_the_trace_stores_the_brand_decision(columna_de_marca):
    traza = _traza(columna_de_marca=columna_de_marca)
    assert Traza.model_validate(traza.model_dump(mode="json")).columna_de_marca is columna_de_marca


def test_a_trace_stored_before_task_1_29_has_no_brand_decision():
    assert _traza().columna_de_marca is None


@pytest.mark.parametrize("columna_de_marca, perfil, marca", [
    (True, _perfil(columnas=_SIN_ROL_DE_MARCA), "DENVER"),   # no role: the stored decision keeps the brands
    (False, _perfil(), SIN_MARCA),                          # a marca role: the stored decision drops them
])
def test_reapplying_uses_the_decision_stored_in_the_trace(columna_de_marca, perfil, marca):
    salida = reaplicar_postproceso(_guardadas(columna_de_marca), perfil, _traza(columna_de_marca=columna_de_marca))
    assert [o.marca_normalizada for o in salida if o.incluida] == [marca]
    assert columna_de_marca_guardada(_traza(columna_de_marca=columna_de_marca), []) is columna_de_marca


@pytest.mark.parametrize("columna_de_marca", [True, False])
def test_reapplying_an_old_result_without_the_decision_keeps_its_stored_brands(columna_de_marca):
    """No columna_de_marca in the trace: the decision is the one the stored brands show (any brand
    other than sin marca), whatever the profile's roles, so re-applying does not change them."""
    guardadas = _guardadas(columna_de_marca)
    for perfil in (_perfil(), _perfil(columnas=_SIN_ROL_DE_MARCA)):
        assert reaplicar_postproceso(guardadas, perfil, _traza()) == guardadas
    assert columna_de_marca_guardada(_traza(), guardadas) is columna_de_marca


# ---------------------------------------------------------------------------
# Brand of an adjudication block (task 1.31, decision "Post-proceso determinístico")
# ---------------------------------------------------------------------------

def _adj(renglon="1", proveedor="BETA", marca="LAFEDAR", precio="9.00", hoja="Hoja 1") -> Adjudicacion:
    return Adjudicacion(hoja=hoja, renglon=renglon, proveedor=proveedor, marca=marca, precio=precio)


def _renglon_copiado(renglon="1", hoja="Hoja 1", **precios):
    """The model copied the block's brand onto every provider of the renglon."""
    precios = precios or {"ALFA": "10", "BETA": "9", "GAMA": "11"}
    return [_o(renglon=renglon, proveedor=p, precio=v, marca="ELEA", hoja=hoja) for p, v in precios.items()]


def _marcas(ofertas, adjudicaciones):
    salida = aplicar_postproceso(ofertas, _perfil(), columna_de_marca=True, adjudicaciones=adjudicaciones)
    return [(o.renglon, o.proveedor, o.marca_normalizada) for o in salida]


def test_the_brand_of_an_adjudication_block_goes_only_to_the_awarded_offer():
    ofertas = _renglon_copiado() + _renglon_copiado("2")
    assert _marcas(ofertas, [_adj("1", "BETA", "LAFEDAR "), _adj("2", "ALFA S.A.", "DENVAER", "10.00")]) == [
        ("1", "ALFA", SIN_MARCA), ("1", "BETA", "LAFEDAR"), ("1", "GAMA", SIN_MARCA),
        ("2", "ALFA", "DENVER"), ("2", "BETA", SIN_MARCA), ("2", "GAMA", SIN_MARCA),
    ]


@pytest.mark.parametrize("adjudicado, oferente", [
    ("KELLERHOFF", "KELLERHOF"),                          # one letter more
    ("COMPAÑÍA FARMAC", "COMPAÑIA FARMACEUTICA"),         # cut name
    ("RIGONI", "RIGONI (LABELEC)"),                       # fewer words
])
def test_the_awarded_provider_is_found_with_its_name_written_differently(adjudicado, oferente):
    ofertas = _renglon_copiado(**{"COMPAÑIA MEDICA": "10", oferente: "9", "GAMA": "11"})
    assert _marcas(ofertas, [_adj(proveedor=adjudicado, precio="7.00")]) == [
        ("1", "COMPAÑIA MEDICA", SIN_MARCA), ("1", oferente, "LAFEDAR"), ("1", "GAMA", SIN_MARCA)]


def test_an_awarded_provider_with_another_name_is_found_by_its_unique_price():
    """FARMACIA: FEDERAL PHARMA in the block is the REGIONAL MED column (same unit price)."""
    ofertas = _renglon_copiado(**{"ALFA": "10", "REGIONAL MED": "538,35", "GAMA": "11"})
    assert _marcas(ofertas, [_adj(proveedor="FEDERAL PHARMA", precio="538.35")]) == [
        ("1", "ALFA", SIN_MARCA), ("1", "REGIONAL MED", "LAFEDAR"), ("1", "GAMA", SIN_MARCA)]


@pytest.mark.parametrize("adjudicacion", [
    _adj(proveedor="OMEGA", precio="10.00"),            # no similar name and the price is in two offers
    _adj(proveedor="OMEGA", precio="5.00"),             # no similar name and no offer with the price
    _adj(proveedor="COMPAÑIA", precio="5.00"),          # two similar names, neither with the price
    _adj(renglon="9"),                                   # another renglon
    _adj(hoja="Hoja 2"),                                 # another sheet
])
def test_without_a_unique_awarded_offer_the_renglon_is_left_unchanged(adjudicacion):
    ofertas = _renglon_copiado(**{"COMPAÑIA MEDICA": "10", "COMPAÑIA FARMACEUTICA": "10", "GAMA": "11"})
    assert _marcas(ofertas, [adjudicacion]) == _marcas(ofertas, [])
    assert {marca for _, _, marca in _marcas(ofertas, [adjudicacion])} == {"ELEA"}


def test_two_similar_names_are_told_apart_by_the_price():
    ofertas = _renglon_copiado(**{"COMPAÑIA MEDICA": "10", "COMPAÑIA FARMACEUTICA": "9", "GAMA": "11"})
    assert _marcas(ofertas, [_adj(proveedor="COMPAÑIA", precio="9.00")]) == [
        ("1", "COMPAÑIA MEDICA", SIN_MARCA), ("1", "COMPAÑIA FARMACEUTICA", "LAFEDAR"), ("1", "GAMA", SIN_MARCA)]


def test_without_adjudication_block_the_brands_are_as_before():
    ofertas = _renglon_copiado()
    sin_bloque = aplicar_postproceso(ofertas, _perfil(), columna_de_marca=True)
    assert sin_bloque == aplicar_postproceso(ofertas, _perfil(), columna_de_marca=True, adjudicaciones=[])
    assert [o.marca_normalizada for o in sin_bloque] == ["ELEA"] * 3


def test_the_adjudication_rule_keeps_prices_and_exclusions():
    ofertas = _renglon_copiado() + [_o(renglon="1", proveedor="BETA", precio="8", marca="ELEA", hoja="Hoja 1", alt=True)]
    con = aplicar_postproceso(ofertas, _perfil(), columna_de_marca=True, adjudicaciones=[_adj(precio="9.00")])
    sin = aplicar_postproceso(ofertas, _perfil(), columna_de_marca=True)
    assert [o.model_dump(exclude={"marca_normalizada"}) for o in con] == [o.model_dump(exclude={"marca_normalizada"}) for o in sin]
    assert [o.marca_normalizada for o in con] == [SIN_MARCA, "LAFEDAR", SIN_MARCA, SIN_MARCA]


def test_the_trace_stores_the_adjudication_block():
    traza = _traza(adjudicaciones=[_adj().model_dump()])
    assert Traza.model_validate(json.loads(traza.model_dump_json())) == traza
    assert traza.adjudicaciones == [_adj()]
    assert _traza().adjudicaciones == []   # a result stored before task 1.31


def test_reapplying_uses_the_adjudication_block_stored_in_the_trace():
    procesadas = aplicar_postproceso(_renglon_copiado(), _perfil(), columna_de_marca=True)
    guardadas = [OfertaProcesada.model_validate(o.model_dump(mode="json")) for o in procesadas]

    con = reaplicar_postproceso(guardadas, _perfil(), _traza(columna_de_marca=True, adjudicaciones=[_adj().model_dump()]))
    sin = reaplicar_postproceso(guardadas, _perfil(), _traza(columna_de_marca=True))

    assert [o.marca_normalizada for o in con] == [SIN_MARCA, "LAFEDAR", SIN_MARCA]
    assert sin == guardadas
    assert reaplicar_postproceso(con, _perfil(), _traza(columna_de_marca=True, adjudicaciones=[_adj().model_dump()])) == con


# ---------------------------------------------------------------------------
# CO-12: 5% columns (compre santafesino, task 2.0e, user decision 2026-12-03)
# ---------------------------------------------------------------------------

_GENERICO = "5% (NO ADHIERE LEY COMPRE SANTAFESINO)"


def _p5(renglon="1", proveedor="VI FARMA", precio="548.10", hoja="Hoja 1", alt=False) -> Precio5:
    return Precio5(hoja=hoja, renglon=renglon, proveedor=proveedor, precio=precio, alt=alt)


def _co12(ofertas, precios_5):
    salida = aplicar_postproceso(ofertas, _perfil(), columna_de_marca=True, precios_5=precios_5)
    return [(o.renglon, o.proveedor, o.precio_normalizado, o.marca_normalizada, o.incluida, o.motivo_exclusion)
            for o in salida]


def test_co12_named_5_column_one_offer_at_the_5_price_with_the_base_brand():
    """FARMACIA renglon 1: VI FARMA 522 and its column 'VI FARMA 5%' 548.1 are one offer at 548.10."""
    ofertas = [_o(proveedor="COMARSA", precio="615.12", hoja="Hoja 1"),
               _o(proveedor="VI FARMA", precio="522", marca="ELEA", hoja="Hoja 1"),
               _o(proveedor="VI FARMA 5%", precio="548.1", marca="", hoja="Hoja 1")]
    assert _co12(ofertas, [_p5()]) == [
        ("1", "COMARSA", "615.12", "ELEA", True, None),
        ("1", "VI FARMA", "548.10", "ELEA", True, None),
    ]


def test_co12_generic_5_column_is_merged_into_its_provider_by_the_price():
    """34-26: the model named the offer after the generic title of the column."""
    ofertas = [_o(proveedor="SEISEME", precio="18.66", marca="DONG", hoja="Hoja 1"),
               _o(proveedor=_GENERICO, precio="19.593", marca="", hoja="Hoja 1"),
               _o(proveedor="DROG. COMARSA", precio="20.53", hoja="Hoja 1")]
    assert _co12(ofertas, [_p5(proveedor="SEISEME", precio="19.59")]) == [
        ("1", "SEISEME", "19.59", "DONG", True, None),
        ("1", "DROG. COMARSA", "20.53", "ELEA", True, None),
    ]


def test_co12_the_5_price_is_the_cell_not_the_base_times_1_05():
    """34-26 AB31 (=AA31*105): the cell as shown, 1696275, not 16155 x 1.05 (user decision)."""
    ofertas = [_o(renglon="20", proveedor="MEDICAL FARMA", precio="16155", hoja="Hoja 1")]
    assert _co12(ofertas, [_p5("20", "MEDICAL FARMA", "1696275.00")]) == [
        ("20", "MEDICAL FARMA", "1696275.00", "ELEA", True, None)]


def test_co12_only_the_5_offer_read_becomes_the_providers_offer():
    ofertas = [_o(proveedor="VI FARMA 5%", precio="548.1", marca="IVAX", hoja="Hoja 1")]
    assert _co12(ofertas, [_p5()]) == [("1", "VI FARMA", "548.10", "IVAX", True, None)]


def test_co12_the_5_price_read_under_the_providers_own_name_is_not_a_second_offer():
    ofertas = [_o(proveedor="VI FARMA", precio="522", hoja="Hoja 1"),
               _o(proveedor="VI FARMA", precio="548.1", marca="", hoja="Hoja 1")]
    assert _co12(ofertas, [_p5()]) == [("1", "VI FARMA", "548.10", "ELEA", True, None)]


def test_co12_the_5_column_of_an_alt_row_is_never_an_offer():
    """34-26 AG99: LABELEC ING. ALT 1 with its 5% cell. The ALT stays excluded as alt, its 5% cell
    is no extra offer and the main row keeps its own 5% price."""
    ofertas = [_o(renglon="67", proveedor="LABELEC ING.", precio="1016230", hoja="Hoja 1"),
               _o(renglon="67", proveedor="LABELEC ING.", precio="932560", hoja="Hoja 1", alt=True),
               _o(renglon="67", proveedor=_GENERICO, precio="979188", hoja="Hoja 1", alt=True),
               _o(renglon="67", proveedor=_GENERICO, precio="979188", hoja="Hoja 1")]
    precios = [_p5("67", "LABELEC ING.", "1067041.50"), _p5("67", "LABELEC ING.", "979188.00", alt=True)]
    assert _co12(ofertas, precios) == [
        ("67", "LABELEC ING.", "1067041.50", "ELEA", True, None),
        ("67", "LABELEC ING.", "932560.00", "ELEA", False, "alt"),
    ]


def test_co12_keeps_the_other_exclusions_of_the_base_offer():
    ofertas = [_o(proveedor="VI FARMA", precio="522", nota="Vto 4/27", hoja="Hoja 1"),
               _o(proveedor="VI FARMA 5%", precio="548.1", hoja="Hoja 1"),
               _o(renglon="2", proveedor="VI FARMA", precio="10", desestimada=True, hoja="Hoja 1"),
               _o(renglon="2", proveedor="BETA", precio="11", hoja="Hoja 1")]
    assert _co12(ofertas, [_p5(), _p5("2", precio="10.50")]) == [
        ("1", "VI FARMA", "548.10", "ELEA", False, "vencimiento"),
        ("2", "VI FARMA", "10.50", "ELEA", False, "desestimada"),
        ("2", "BETA", "11.00", "ELEA", True, None),
    ]


@pytest.mark.parametrize("precios_5", [
    [_p5(proveedor="KELLERHOF")],          # another provider has the 5% column
    [_p5(renglon="9")],                    # another renglon
    [_p5(hoja="Hoja 2")],                  # another sheet
])
def test_co12_a_provider_without_a_5_column_is_unchanged(precios_5):
    ofertas = [_o(proveedor="VI FARMA", precio="522", hoja="Hoja 1"), _o(proveedor="BETA", precio="11", hoja="Hoja 1"),
               _o(proveedor="BETA", precio="12", hoja="Hoja 1")]
    assert _co12(ofertas, precios_5) == _co12(ofertas, [])


def test_co12_without_5_columns_the_output_is_as_before():
    ofertas = _mezcla() + [_o(renglon="3", proveedor="BETA 5%", precio="10.5")]
    sin = aplicar_postproceso(ofertas, _perfil(), columna_de_marca=True)
    assert aplicar_postproceso(ofertas, _perfil(), columna_de_marca=True, precios_5=[]) == sin
    assert [o.proveedor for o in sin][-1] == "BETA 5%"


def test_the_trace_stores_the_5_prices():
    traza = _traza(precios_5=[_p5(alt=True).model_dump()])
    assert Traza.model_validate(json.loads(traza.model_dump_json())) == traza
    assert traza.precios_5 == [_p5(alt=True)]
    assert _traza().precios_5 == []   # a result stored before task 2.0e


def test_reapplying_uses_the_5_prices_stored_in_the_trace():
    ofertas = [_o(proveedor="VI FARMA", precio="522", hoja="Hoja 1"), _o(proveedor="VI FARMA 5%", precio="548.1", hoja="Hoja 1")]
    traza = _traza(columna_de_marca=True, precios_5=[_p5().model_dump()])
    primera = aplicar_postproceso(ofertas, _perfil(), columna_de_marca=True, precios_5=[_p5()])
    guardadas = [OfertaProcesada.model_validate(o.model_dump(mode="json")) for o in primera]

    assert reaplicar_postproceso(guardadas, _perfil(), traza) == primera
    assert [o.precio_normalizado for o in reaplicar_postproceso(guardadas, _perfil(), _traza(columna_de_marca=True))] == ["522.00"]


# ---------------------------------------------------------------------------
# Output contract
# ---------------------------------------------------------------------------

def _mezcla():
    return [
        _o(renglon="1", precio="10", nota="Vto 4/27"),
        _o(renglon="1", proveedor="BETA", precio="0"),
        _o(renglon="1", proveedor="GAMA", precio="12", alt=True),
        _o(renglon="2", precio="10", marca="DENVAER"),
        _o(renglon="2", proveedor="BETA", precio="9", desestimada=True),
        _o(renglon="2", proveedor="GAMA", precio="57*"),
    ]


def test_excluded_offers_stay_in_the_output_with_their_reason_in_input_order():
    salida = aplicar_postproceso(_mezcla(), _perfil(), columna_de_marca=True)
    assert [(o.renglon, o.proveedor, o.incluida, o.motivo_exclusion) for o in salida] == [
        ("1", "ALFA", False, "vencimiento"),
        ("1", "GAMA", False, "alt"),
        ("2", "ALFA", True, None),
        ("2", "BETA", False, "desestimada"),
        ("2", "GAMA", False, "vencimiento"),
    ]


def test_reapplying_the_post_process_on_its_output_gives_the_same_result():
    perfil = _perfil()
    primera = aplicar_postproceso(_mezcla(), perfil, columna_de_marca=True)
    assert aplicar_postproceso(primera, perfil, columna_de_marca=True) == primera
    desde_json = [OfertaExtraida.model_validate(o.model_dump()) for o in primera]
    assert aplicar_postproceso(desde_json, perfil, columna_de_marca=True) == primera


def test_the_sheet_of_an_offer_goes_through_the_post_process():
    salida = aplicar_postproceso([_o(precio="10", hoja="Hoja2"), _o(proveedor="BETA", precio="11")], _perfil(),
                                 columna_de_marca=True)
    assert [o.hoja for o in salida] == ["Hoja2", None]


def test_an_offer_stored_before_task_1_32_has_no_sheet_and_can_be_reapplied():
    """Results stored before task 1.32 have no "hoja": they load with None and re-apply as before."""
    guardadas = _guardadas(True)
    antiguas = []
    for oferta in guardadas:
        datos = oferta.model_dump(mode="json")
        datos.pop("hoja", None)
        antiguas.append(OfertaProcesada.model_validate(datos))

    assert all(o.hoja is None for o in antiguas)
    assert reaplicar_postproceso(antiguas, _perfil(columnas=_SIN_ROL_DE_MARCA), _traza()) == guardadas


def test_the_input_offers_are_not_modified():
    ofertas = _mezcla()
    copia = [o.model_copy(deep=True) for o in ofertas]
    aplicar_postproceso(ofertas, _perfil(), columna_de_marca=True)
    assert ofertas == copia


# ---------------------------------------------------------------------------
# CO-4b: a renglon note that "rejects" every offer rejects none (task 1.30, FARMACIA;
# user decision "Sí, salen como ofertas normales", fix "Post-proceso")
# ---------------------------------------------------------------------------

def _decisiones(ofertas):
    salida = aplicar_postproceso(ofertas, _perfil(), columna_de_marca=True)
    return [(o.hoja, o.renglon, o.proveedor, o.incluida, o.motivo_exclusion) for o in salida]


def test_co4b_every_offer_of_the_renglon_desestimada_means_a_renglon_note_and_they_are_included():
    # FARMACIA renglon 88: "SE DESESTIMA POR PROVISION CENTRAL" in OBSERVACIONES, model marks all.
    assert _decisiones([
        _o(renglon="88", proveedor="ALFA", precio="254.10", desestimada=True),
        _o(renglon="88", proveedor="BETA", precio="209", desestimada=True),
        _o(renglon="88", proveedor="GAMA", precio="230", desestimada=True),
        _o(renglon="89", proveedor="ALFA", precio="10"),
    ]) == [
        (None, "88", "ALFA", True, None),
        (None, "88", "BETA", True, None),
        (None, "88", "GAMA", True, None),
        (None, "89", "ALFA", True, None),
    ]


def test_co4b_a_rejection_of_some_offers_of_the_renglon_stays_excluded():
    # 066 MED: "R13 SE DESESTIMA PRECIO NUEVA ERA" rejects one provider's offer.
    assert _decisiones([
        _o(renglon="13", proveedor="ALFA", precio="10", desestimada=True),
        _o(renglon="13", proveedor="BETA", precio="11"),
    ]) == [
        (None, "13", "ALFA", False, "desestimada"),
        (None, "13", "BETA", True, None),
    ]


def test_co4b_a_renglon_with_a_single_provider_keeps_its_rejection():
    assert _decisiones([
        _o(renglon="5", proveedor="ALFA", precio="10", desestimada=True),
        _o(renglon="5", proveedor="ALFA", precio="12", desestimada=True, alt=True),
    ]) == [
        (None, "5", "ALFA", False, "desestimada"),
        (None, "5", "ALFA", False, "desestimada"),
    ]


def test_co4b_the_other_exclusions_still_apply_to_the_included_offers():
    assert _decisiones([
        _o(renglon="7", proveedor="ALFA", precio="10", desestimada=True),
        _o(renglon="7", proveedor="BETA", precio="11", desestimada=True, alt=True),
        _o(renglon="7", proveedor="GAMA", precio="12", desestimada=True, nota="Vto 4/27"),
    ]) == [
        (None, "7", "ALFA", True, None),
        (None, "7", "BETA", False, "alt"),
        (None, "7", "GAMA", False, "vencimiento"),
    ]


def test_co4b_the_renglon_is_counted_per_sheet():
    assert _decisiones([
        _o(renglon="1", proveedor="ALFA", precio="10", desestimada=True, hoja="Hoja1"),
        _o(renglon="1", proveedor="BETA", precio="11", desestimada=True, hoja="Hoja1"),
        _o(renglon="1", proveedor="GAMA", precio="20", desestimada=True, hoja="Hoja2"),
        _o(renglon="1", proveedor="DELTA", precio="21", hoja="Hoja2"),
    ]) == [
        ("Hoja1", "1", "ALFA", True, None),
        ("Hoja1", "1", "BETA", True, None),
        ("Hoja2", "1", "GAMA", False, "desestimada"),
        ("Hoja2", "1", "DELTA", True, None),
    ]


def test_co4b_offers_without_a_price_do_not_count_against_the_renglon():
    # N/C is no offer (CO-1): the renglon's offers are the two priced ones, both desestimada.
    assert _decisiones([
        _o(renglon="3", proveedor="ALFA", precio="10", desestimada=True),
        _o(renglon="3", proveedor="BETA", precio="N/C"),
        _o(renglon="3", proveedor="GAMA", precio="12", desestimada=True),
    ]) == [
        (None, "3", "ALFA", True, None),
        (None, "3", "GAMA", True, None),
    ]
