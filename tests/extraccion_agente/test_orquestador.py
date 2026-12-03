"""Minimal orchestrator (openspec comparativas-agente-formatos, task 1.11, design 1 and 3.8):
parse -> analyze -> cut -> extract -> post-process, with the trace. No validators, reprocessing
or memory yet (stages 2 and 3).

Every collaborator is mocked: no test parses a real file or calls Gemini.
"""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import services.extraccion.comparativas_agente as agente
import services.extraccion.comparativas_agente.analizador as analizador
import services.extraccion.comparativas_agente.orquestador as orq
from services.extraccion.comparativas_agente.analizador import AnalisisEstructuraError, ResultadoAnalisis, SenalesParser
from services.extraccion.comparativas_agente.extractor import ResultadoExtraccion
from services.extraccion.comparativas_agente.modelos import (
    Adjudicacion,
    Bloque,
    OfertaExtraida,
    PerfilEstructura,
    Precio5,
    Problema,
    ResultadoBloque,
    Traza,
)
from services.extraccion.comparativas_agente.postproceso import CRITERIOS_OFERTA_VERSION, MARCAS_TIPEO_VERSION
from services.extraccion.parsers import Fragmento

RUTA = Path("CLI_comparativa.pdf")
FRAGMENTOS = [Fragmento(paginas=(1, 1), hoja=None, texto="| 1 | Producto | 10 |")]
PERFIL = PerfilEstructura(
    layout="proveedores_en_columnas",
    patron_renglon=r"^\d+$",
    columnas={"renglon": "columna Renglon", "marca": "columna Marca"},
    ubicacion_marca="columna propia",
    ubicacion_proveedor="encabezado de columna",
    proveedores=["ALFA", "BETA"],
    no_cotiza=["NO COTIZA"],
    encabezados_repetidos=False,
    tablas_partidas_entre_paginas=False,
    numeracion_reinicia_por_seccion=False,
    confianza=0.9,
)
ANALISIS = ResultadoAnalisis(
    perfil=PERFIL, huella="abc123",
    senales=SenalesParser(columnas_por_tabla={}, encabezado_repetido=False, fragmentos_sin_tabla=[]),
)
BLOQUES = [Bloque(indice=0, paginas=(1, 1), texto="| 1 |", contexto="ctx"),
           Bloque(indice=1, paginas=(2, 2), texto="| 2 |", contexto="ctx")]
PERDIDO = Problema(tipo="bloque_sin_extraer", severidad="error", bloque=1,
                   detalle="No se pudo extraer (página 2): respuesta truncada")


def _o(renglon="1", proveedor="ALFA", precio="10", **extra) -> OfertaExtraida:
    return OfertaExtraida(renglon=renglon, proveedor=proveedor, precio=precio, marca="ELEA", **extra)


def _extraccion(ofertas, problemas=()) -> ResultadoExtraccion:
    return ResultadoExtraccion(
        resultados=[ResultadoBloque(bloque=0, ofertas=list(ofertas)), ResultadoBloque(bloque=1, problemas=list(problemas))],
        ofertas=list(ofertas),
        problemas=list(problemas),
        capas=(1, 2, 3),
        version_prompt="PROMPT_BASE_V1",
    )


@pytest.fixture
def pasos():
    """Every collaborator mocked; the post-process is the real one (pure code)."""
    llamadas = MagicMock()
    with patch("services.extraccion.parsers.parse_document_fragmentos", return_value=FRAGMENTOS) as parsear, \
         patch.object(orq, "analizar_estructura", return_value=ANALISIS) as analizar, \
         patch.object(orq, "cortar_en_bloques", return_value=BLOQUES) as cortar, \
         patch.object(orq, "extraer_bloques", return_value=_extraccion([_o()])) as extraer, \
         patch.object(orq, "aplicar_postproceso", wraps=orq.aplicar_postproceso) as postprocesar:
        for nombre, simulado in [("parsear", parsear), ("analizar", analizar), ("cortar", cortar),
                                 ("extraer", extraer), ("postprocesar", postprocesar)]:
            llamadas.attach_mock(simulado, nombre)
        yield llamadas


def test_the_package_exposes_only_ejecutar():
    assert agente.__all__ == ["ejecutar"]
    assert agente.ejecutar is orq.ejecutar


def test_steps_run_in_order_each_with_the_previous_output(pasos):
    ofertas = [_o()]
    pasos.extraer.return_value = _extraccion(ofertas)

    agente.ejecutar(RUTA, instrucciones_cliente="Usar precio unitario")

    assert [llamada[0] for llamada in pasos.mock_calls] == [
        "parsear", "analizar", "cortar", "extraer", "postprocesar"]
    pasos.parsear.assert_called_once_with(RUTA)
    pasos.analizar.assert_called_once_with(FRAGMENTOS)
    pasos.cortar.assert_called_once_with(FRAGMENTOS, PERFIL)
    pasos.extraer.assert_called_once_with(BLOQUES, PERFIL, "Usar precio unitario")
    pasos.postprocesar.assert_called_once_with(ofertas, PERFIL, columna_de_marca=False, adjudicaciones=[],
                                               precios_5=[])


def test_instructions_default_to_none(pasos):
    agente.ejecutar(RUTA)

    pasos.extraer.assert_called_once_with(BLOQUES, PERFIL, None)


def test_result_carries_every_processed_offer_providers_and_trace(pasos):
    pasos.extraer.return_value = _extraccion([
        _o(precio="57*"), _o(proveedor="BETA", precio="9", alt=True), _o(renglon="2", precio="12,5"),
    ])

    resultado = agente.ejecutar(RUTA)

    assert [(o.renglon, o.proveedor, o.precio_normalizado, o.incluida, o.motivo_exclusion) for o in resultado.ofertas] == [
        ("1", "ALFA", "57.00", False, "vencimiento"),
        ("1", "BETA", "9.00", False, "alt"),
        ("2", "ALFA", "12.50", True, None),
    ]
    assert resultado.proveedores == ["ALFA", "BETA"]
    assert resultado.advertencias == []
    assert resultado.traza == Traza(
        prompt_base="PROMPT_BASE_V1", criterios=CRITERIOS_OFERTA_VERSION, capas=[1, 2, 3], problemas=[],
        columna_de_marca=False,
    )
    assert resultado.marcas_tipeo == MARCAS_TIPEO_VERSION
    assert resultado.huella == "abc123"


def test_a_lost_block_is_a_warning_in_the_result_and_the_trace(pasos):
    pasos.extraer.return_value = _extraccion([_o()], problemas=[PERDIDO])

    resultado = agente.ejecutar(RUTA)

    assert resultado.advertencias == ["No se pudo extraer (página 2): respuesta truncada"]
    assert resultado.traza.problemas == [PERDIDO]
    assert [o.incluida for o in resultado.ofertas] == [True]


def test_pages_that_lost_prices_in_the_parser_go_to_the_trace_only(pasos):
    """Task 1.33a: the parser's control marks a page whose raw-text prices are missing from its
    fragment; the trace keeps page -> lost prices. No warning (the extraction does not end in
    partial for it) and no reprocessing."""
    pasos.parsear.return_value = [
        Fragmento(paginas=(1, 1), hoja=None, texto="| 1 | Producto | 10 |"),
        Fragmento(paginas=(2, 2), hoja=None, texto="| 2 |", precios_perdidos=10),
        Fragmento(paginas=(5, 5), hoja=None, texto="| 3 |", precios_perdidos=3),
    ]

    resultado = agente.ejecutar(RUTA)

    assert resultado.traza.precios_perdidos == {2: 10, 5: 3}
    assert resultado.advertencias == []
    assert [o.incluida for o in resultado.ofertas] == [True]


def test_no_lost_prices_leave_the_trace_empty(pasos):
    pasos.parsear.return_value = [Fragmento(paginas=None, hoja="Hoja1", texto="| 1 | 10 |"),
                                  Fragmento(paginas=(1, 1), hoja=None, texto="| 1 |")]

    resultado = agente.ejecutar(RUTA)

    assert resultado.traza.precios_perdidos == {}


def test_lost_prices_survive_the_json_of_the_stored_result():
    traza = Traza(prompt_base="PROMPT_BASE_V1", criterios=CRITERIOS_OFERTA_VERSION, precios_perdidos={2: 10})

    guardada = json.loads(json.dumps(traza.model_dump(mode="json")))

    assert guardada["precios_perdidos"] == {"2": 10}
    assert Traza.model_validate(guardada) == traza
    # A result stored before task 1.33a has no such key.
    del guardada["precios_perdidos"]
    assert Traza.model_validate(guardada).precios_perdidos == {}


@pytest.mark.parametrize("ofertas", [
    [],
    [_o(precio="no cotiza")],
    [_o(precio="10", desestimada=True), _o(proveedor="BETA", precio="8", nota="Vto 4/27")],
])
def test_no_included_offer_fails_as_before(pasos, ofertas):
    pasos.extraer.return_value = _extraccion(ofertas, problemas=[PERDIDO])

    with pytest.raises(json.JSONDecodeError, match="No offer with a valid price in the document"):
        agente.ejecutar(RUTA)


PERFIL_SIN_ROL_DE_MARCA = PERFIL.model_copy(update={"columnas": {"renglon": "columna Renglon"}})


@pytest.mark.parametrize("columna_de_marca, marca", [(True, "ELEA"), (False, "sin marca")])
def test_the_parsers_brand_column_signal_reaches_the_post_process(pasos, columna_de_marca, marca):
    """Task 1.21: the profile has no marca role; the brand follows the document's headers."""
    senales = SenalesParser(columnas_por_tabla={}, encabezado_repetido=False, fragmentos_sin_tabla=[],
                            columna_de_marca=columna_de_marca)
    pasos.analizar.return_value = ResultadoAnalisis(perfil=PERFIL_SIN_ROL_DE_MARCA, huella="abc123", senales=senales)

    resultado = agente.ejecutar(RUTA)

    pasos.postprocesar.assert_called_once_with([_o()], PERFIL_SIN_ROL_DE_MARCA, columna_de_marca=columna_de_marca,
                                               adjudicaciones=[], precios_5=[])
    assert [o.marca_normalizada for o in resultado.ofertas] == [marca]
    assert resultado.traza.columna_de_marca is columna_de_marca  # task 1.29: stored for re-applying


@pytest.mark.parametrize("columna_de_marca, marca", [(True, "ELEA"), (False, "sin marca")])
def test_a_marca_role_in_the_profile_does_not_decide_the_brand(pasos, columna_de_marca, marca):
    """Task 1.29: PERFIL has a "marca" role; only the parser's header signal decides."""
    senales = SenalesParser(columnas_por_tabla={}, encabezado_repetido=False, fragmentos_sin_tabla=[],
                            columna_de_marca=columna_de_marca)
    pasos.analizar.return_value = ResultadoAnalisis(perfil=PERFIL, huella="abc123", senales=senales)

    resultado = agente.ejecutar(RUTA)

    assert [o.marca_normalizada for o in resultado.ofertas] == [marca]
    assert resultado.traza.columna_de_marca is columna_de_marca


def test_end_to_end_a_marca_header_cell_keeps_the_brands(pasos):
    """Real analyzer signals (only Gemini mocked): a MARCA header cell, a profile without the role."""
    fragmentos = [Fragmento(paginas=(1, 1), hoja=None,
                            texto="| Renglon | MARCA | ALFA |\n| --- | --- | --- |\n| 1 | ELEA | 10 |")]
    pasos.parsear.return_value = fragmentos
    perfil_json = {**PERFIL_SIN_ROL_DE_MARCA.model_dump(), "ambiguedades": [],
                   "columnas": [{"rol": "renglon", "como_reconocerla": "columna Renglon"}]}
    respuesta = MagicMock(text=json.dumps(perfil_json), candidates=[MagicMock(finish_reason="STOP")])
    with patch("services.extraccion.comparativas_agente.analizador.get_next_client", return_value=MagicMock()), \
         patch("services.extraccion.comparativas_agente.analizador.generate_with_fallback", return_value=respuesta):
        pasos.analizar.side_effect = analizador.analizar_estructura
        resultado = agente.ejecutar(RUTA)

    assert [o.marca_normalizada for o in resultado.ofertas] == ["ELEA"]


ADJUDICACION = Adjudicacion(hoja="Hoja 1", renglon="1", proveedor="BETA", marca="LAFEDAR", precio="9.00")


def test_the_adjudication_block_reaches_the_post_process_and_the_trace(pasos):
    """Task 1.31: the parser's adjudication block gives its brand only to the awarded offer, and
    the trace keeps it so re-applying the post-process decides the same."""
    ofertas = [_o(hoja="Hoja 1"), _o(proveedor="BETA", precio="9", hoja="Hoja 1")]
    pasos.extraer.return_value = _extraccion(ofertas)
    senales = SenalesParser(columnas_por_tabla={}, encabezado_repetido=False, fragmentos_sin_tabla=[],
                            columna_de_marca=True, adjudicaciones=(ADJUDICACION,))
    pasos.analizar.return_value = ResultadoAnalisis(perfil=PERFIL, huella="abc123", senales=senales)

    resultado = agente.ejecutar(RUTA)

    pasos.postprocesar.assert_called_once_with(ofertas, PERFIL, columna_de_marca=True, adjudicaciones=[ADJUDICACION],
                                               precios_5=[])
    assert [(o.proveedor, o.marca_normalizada) for o in resultado.ofertas] == [("ALFA", "sin marca"), ("BETA", "LAFEDAR")]
    assert resultado.traza.adjudicaciones == [ADJUDICACION]


def test_without_adjudication_block_the_trace_has_none(pasos):
    assert agente.ejecutar(RUTA).traza.adjudicaciones == []


def test_end_to_end_a_sheet_with_an_adjudication_block(pasos):
    """Real analyzer signals (only Gemini mocked): FARMACIA-like sheet, the model copied the block's
    brand onto both providers."""
    texto = "\n".join([
        "| | | | | | | |", "|---|---|---|---|---|---|---|",
        "| | DESCRIPCION | ALFA | BETA | PROVEEDOR | MARCA | PRECIO UNITARIO |",
        "| 1 | Aciclovir | 10 | 9 | BETA | LAFEDAR | 9 |",
        "| 2 | Acido | 12 | 13 | ALFA | ELEA | 12 |",
    ])
    pasos.parsear.return_value = [Fragmento(paginas=None, hoja="Hoja 1", texto=texto)]
    pasos.extraer.return_value = _extraccion([
        _o(hoja="Hoja 1"), _o(proveedor="BETA", precio="9", hoja="Hoja 1"),
        _o(renglon="2", precio="12", hoja="Hoja 1"), _o(renglon="2", proveedor="BETA", precio="13", hoja="Hoja 1"),
    ])
    respuesta = MagicMock(text=json.dumps({**PERFIL.model_dump(), "columnas": []}),
                          candidates=[MagicMock(finish_reason="STOP")])
    with patch("services.extraccion.comparativas_agente.analizador.get_next_client", return_value=MagicMock()), \
         patch("services.extraccion.comparativas_agente.analizador.generate_with_fallback", return_value=respuesta):
        pasos.analizar.side_effect = analizador.analizar_estructura
        resultado = agente.ejecutar(RUTA)

    assert [(o.renglon, o.proveedor, o.marca_normalizada) for o in resultado.ofertas] == [
        ("1", "ALFA", "sin marca"), ("1", "BETA", "LAFEDAR"), ("2", "ALFA", "ELEA"), ("2", "BETA", "sin marca")]
    assert [(a.renglon, a.proveedor) for a in resultado.traza.adjudicaciones] == [("1", "BETA"), ("2", "ALFA")]


PRECIO_5 = Precio5(hoja="Hoja 1", renglon="1", proveedor="BETA", precio="9.45")


def test_the_5_prices_reach_the_post_process_and_the_trace(pasos):
    """Task 2.0e: a provider with a 5% column keeps one offer at its 5% price, and the trace keeps
    the 5% prices so re-applying the post-process decides the same."""
    ofertas = [_o(hoja="Hoja 1"), _o(proveedor="BETA", precio="9", hoja="Hoja 1"),
               _o(proveedor="BETA 5%", precio="9.45", hoja="Hoja 1")]
    pasos.extraer.return_value = _extraccion(ofertas)
    senales = SenalesParser(columnas_por_tabla={}, encabezado_repetido=False, fragmentos_sin_tabla=[],
                            precios_5=(PRECIO_5,))
    pasos.analizar.return_value = ResultadoAnalisis(perfil=PERFIL, huella="abc123", senales=senales)

    resultado = agente.ejecutar(RUTA)

    pasos.postprocesar.assert_called_once_with(ofertas, PERFIL, columna_de_marca=False, adjudicaciones=[],
                                               precios_5=[PRECIO_5])
    assert [(o.proveedor, o.precio_normalizado) for o in resultado.ofertas] == [("ALFA", "10.00"), ("BETA", "9.45")]
    assert resultado.traza.precios_5 == [PRECIO_5]
    assert agente.ejecutar(RUTA).traza.precios_5 == [PRECIO_5]


def test_without_5_columns_the_trace_has_no_5_prices(pasos):
    assert agente.ejecutar(RUTA).traza.precios_5 == []


def test_end_to_end_a_sheet_with_a_generic_5_column(pasos):
    """Real analyzer signals (only Gemini mocked): 34-26-like sheet, the model read the 5% column
    as one more provider."""
    texto = "\n".join([
        "| | | | | |", "|---|---|---|---|---|",
        "| R | DESCRIPCION | ALFA | BETA | 5% (NO ADHIERE LEY COMPRE SANTAFESINO) |",
        "| 1 | Aguja | 10 | 9 | 9.450000000000001 |",
    ])
    pasos.parsear.return_value = [Fragmento(paginas=None, hoja="Hoja 1", texto=texto)]
    pasos.extraer.return_value = _extraccion([
        _o(hoja="Hoja 1"), _o(proveedor="BETA", precio="9", hoja="Hoja 1"),
        _o(proveedor="5% (NO ADHIERE LEY COMPRE SANTAFESINO)", precio="9.45", hoja="Hoja 1"),
    ])
    respuesta = MagicMock(text=json.dumps({**PERFIL.model_dump(), "columnas": []}),
                          candidates=[MagicMock(finish_reason="STOP")])
    with patch("services.extraccion.comparativas_agente.analizador.get_next_client", return_value=MagicMock()),          patch("services.extraccion.comparativas_agente.analizador.generate_with_fallback", return_value=respuesta):
        pasos.analizar.side_effect = analizador.analizar_estructura
        resultado = agente.ejecutar(RUTA)

    assert [(o.proveedor, o.precio_normalizado) for o in resultado.ofertas] == [("ALFA", "10.00"), ("BETA", "9.45")]
    assert resultado.traza.precios_5 == [PRECIO_5]


def test_an_analysis_failure_propagates(pasos):
    pasos.analizar.side_effect = AnalisisEstructuraError("documento sin fragmentos")

    with pytest.raises(AnalisisEstructuraError):
        agente.ejecutar(RUTA)
    pasos.extraer.assert_not_called()
