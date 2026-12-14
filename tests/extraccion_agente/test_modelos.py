"""Data models of the comparativas agent (openspec comparativas-agente-formatos, task 1.1)."""

import pytest
from pydantic import ValidationError

from services.extraccion.comparativas_agente.modelos import (
    Bloque,
    OfertaExtraida,
    OfertaProcesada,
    PerfilEstructura,
    Problema,
    ResultadoBloque,
    Traza,
)


def _perfil(**cambios) -> PerfilEstructura:
    datos = {
        "layout": "proveedores_en_columnas",
        "patron_renglon": r"^\d+$",
        "columnas": {"renglon": "ITEM", "precio_unitario": "P. UNIT"},
        "ubicacion_marca": "columna propia",
        "ubicacion_proveedor": "encabezado de columna",
        "proveedores": ["NUEVA ERA", ""],
        "no_cotiza": ["NO COTIZA", "-"],
        "encabezados_repetidos": True,
        "tablas_partidas_entre_paginas": False,
        "numeracion_reinicia_por_seccion": False,
        "ambiguedades": [],
        "confianza": 0.8,
    }
    return PerfilEstructura(**{**datos, **cambios})


def test_perfil_without_clase_documento_loads_as_comparativa():
    # A profile cached before the axis existed (odd comparativas-presupuestos-sueltos T1): every such
    # document went through the comparativa path, so it keeps it.
    assert _perfil().clase_documento == "comparativa"
    assert PerfilEstructura.model_validate(_perfil().model_dump(exclude={"clase_documento"})).clase_documento == "comparativa"


def test_perfil_rejects_an_unknown_clase_documento():
    with pytest.raises(ValidationError):
        _perfil(clase_documento="cotizacion")


def test_perfil_without_marca_en_and_hojas_loads_as_otro_and_una():
    # Comparativas 3.0 (S4): a profile cached before the axes existed.
    assert (_perfil().marca_en, _perfil().hojas) == ("otro", "una")
    viejo = _perfil().model_dump(exclude={"marca_en", "hojas"})
    assert "marca_en" not in viejo and "hojas" not in viejo
    cargado = PerfilEstructura.model_validate(viejo)
    assert (cargado.marca_en, cargado.hojas) == ("otro", "una")


@pytest.mark.parametrize("cambio", [{"marca_en": "encabezado"}, {"hojas": "otro"}, {"hojas": "dos"}])
def test_perfil_rejects_an_unknown_marca_en_or_hojas(cambio):
    with pytest.raises(ValidationError):
        _perfil(**cambio)


def test_perfil_rejects_an_unknown_layout():
    with pytest.raises(ValidationError):
        _perfil(layout="tabla_libre")


@pytest.mark.parametrize("confianza", [-0.1, 1.1])
def test_perfil_confidence_is_between_0_and_1(confianza):
    with pytest.raises(ValidationError):
        _perfil(confianza=confianza)


def test_bloque_keeps_its_origin_and_context():
    bloque = Bloque(indice=0, paginas=(1, 3), texto="| 1 | ... |", contexto="| ITEM | NUEVA ERA |")
    assert (bloque.paginas, bloque.hoja, bloque.renglon_desde) == ((1, 3), None, None)


def test_bloque_rejects_a_page_range_that_goes_backwards():
    with pytest.raises(ValidationError):
        Bloque(indice=0, paginas=(3, 1), texto="x", contexto="")


@pytest.mark.parametrize("tipo", ["otro", ""])
def test_problema_rejects_an_unknown_type(tipo):
    with pytest.raises(ValidationError):
        Problema(tipo=tipo, severidad="error", detalle="x")


def test_problema_rejects_an_unknown_severity():
    with pytest.raises(ValidationError):
        Problema(tipo="cobertura", severidad="grave", detalle="x")


def test_oferta_defaults_reflect_a_plain_offer():
    oferta = OfertaExtraida(renglon="12", proveedor="NUEVA ERA", precio="12.50", marca="ELEA")
    assert (oferta.nota, oferta.alt, oferta.desestimada, oferta.adjudicada) == ("", False, False, False)


def _procesada(**cambios) -> OfertaProcesada:
    datos = {"renglon": "1", "proveedor": "NUEVA ERA", "precio": "12,5", "marca": "Elea S.A.",
             "precio_normalizado": "12.50", "marca_normalizada": "Elea", "incluida": True}
    return OfertaProcesada(**{**datos, **cambios})


def test_oferta_procesada_keeps_the_raw_offer_next_to_the_normalized_values():
    oferta = _procesada()
    assert isinstance(oferta, OfertaExtraida)
    assert (oferta.precio, oferta.marca, oferta.precio_normalizado, oferta.marca_normalizada) == (
        "12,5", "Elea S.A.", "12.50", "Elea")
    assert oferta.motivo_exclusion is None


@pytest.mark.parametrize("motivo", ["alt", "desestimada", "vencimiento", "duplicada"])
def test_oferta_procesada_excluded_carries_its_reason(motivo):
    assert _procesada(incluida=False, motivo_exclusion=motivo).motivo_exclusion == motivo


@pytest.mark.parametrize("cambios", [
    {"incluida": False},                                   # excluded without a reason
    {"incluida": True, "motivo_exclusion": "alt"},         # included with a reason
    {"incluida": False, "motivo_exclusion": "no_cotiza"},  # unknown reason
    {"marca_normalizada": ""},                             # never an empty brand
])
def test_oferta_procesada_rejects_inconsistent_values(cambios):
    with pytest.raises(ValidationError):
        _procesada(**cambios)


def test_resultado_de_bloque_without_offers_still_carries_its_problem():
    resultado = ResultadoBloque(
        bloque=2, ronda=1,
        problemas=[Problema(tipo="bloque_sin_extraer", severidad="error", bloque=2, detalle="truncado")],
    )
    assert resultado.ofertas == []
    assert resultado.problemas[0].bloque == 2


@pytest.mark.parametrize("ronda", [0, 3])
def test_resultado_de_bloque_allows_the_first_pass_and_at_most_2_reprocessing_rounds(ronda):
    """Design 3.8: at most 2 reprocessing rounds per block; ronda 0 is the first pass."""
    if ronda == 0:
        assert ResultadoBloque(bloque=0, ronda=0).ronda == 0
    else:
        with pytest.raises(ValidationError):
            ResultadoBloque(bloque=0, ronda=ronda)


def test_stored_bloque_and_resultado_without_the_validator_inputs_still_load():
    """Task 2.1: the validator inputs are optional, so JSON stored before them still loads."""
    bloque = Bloque.model_validate_json('{"indice": 1, "texto": "t", "contexto": "c"}')
    resultado = ResultadoBloque.model_validate_json(
        '{"bloque": 1, "ofertas": [{"renglon": "1", "proveedor": "A", "precio": "1", "marca": "X"}]}')

    assert bloque.renglones is None
    assert (resultado.renglones, resultado.precios_ilegibles) == (None, [])


def test_validator_inputs_round_trip_through_json():
    bloque = Bloque(indice=0, texto="t", contexto="c", renglones=["R1", "R2"])
    resultado = ResultadoBloque(
        bloque=0, renglones=["1", ""],
        precios_ilegibles=[OfertaExtraida(renglon="1", proveedor="A", precio="abc", marca="X")],
    )

    assert Bloque.model_validate_json(bloque.model_dump_json()) == bloque
    assert ResultadoBloque.model_validate_json(resultado.model_dump_json()) == resultado


def test_traza_round_trips_through_json():
    """The trace is stored in processing_sessions.traza (JSONB)."""
    traza = Traza(
        prompt_base="PROMPT_BASE_V1",
        criterios="CRITERIOS_OFERTA_V1",
        capas=[1, 2, 6],
        lecciones=[{"id": "7f1c", "version": 1, "nivel": "formato"}],
        problemas=[Problema(tipo="anclaje", severidad="advertencia", bloque=0, renglon="3",
                            detalle="precio 99.00 no aparece en el bloque")],
        rondas={0: 1},
    )
    assert Traza.model_validate_json(traza.model_dump_json()) == traza


def test_traza_rejects_a_layer_outside_1_to_6():
    with pytest.raises(ValidationError):
        Traza(prompt_base="PROMPT_BASE_V1", criterios="CRITERIOS_OFERTA_V1", capas=[7])
