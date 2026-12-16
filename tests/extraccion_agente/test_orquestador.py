"""Minimal orchestrator (openspec comparativas-agente-formatos, task 1.11, design 1 and 3.8):
parse -> analyze -> cut -> extract -> post-process, with the trace; validators and reprocess of the
blocks with errors (task 2.3, at the end). No memory yet (stage 3).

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
from services.extraccion.comparativas_agente.lector_vision import PROMPT_VISION_VERSION, LecturaPresupuestos
from services.extraccion.comparativas_agente.modelos import (
    Adjudicacion,
    Bloque,
    LecturaVision,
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
# Block 0's text anchors the offers the tests read from it (task 2.3: anclaje warnings reach advertencias).
BLOQUES = [Bloque(indice=0, paginas=(1, 1), texto="| 1 | Producto | 10 | 57* | 9 | ELEA |\n| 2 | Producto | 12,5 |",
                  contexto="| Renglon | Descripcion | ALFA | BETA | Marca |"),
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
    pasos.extraer.assert_called_once_with(BLOQUES, PERFIL, "Usar precio unitario", memoria=None)
    pasos.postprocesar.assert_called_once_with(ofertas, PERFIL, columna_de_marca=False, adjudicaciones=[],
                                               precios_5=[])


def test_instructions_default_to_none(pasos):
    agente.ejecutar(RUTA)

    pasos.extraer.assert_called_once_with(BLOQUES, PERFIL, None, memoria=None)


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
        columna_de_marca=False, clase_documento="comparativa", marca_en="otro", hojas="una",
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


SUELTOS = PERFIL.model_copy(update={"clase_documento": "presupuestos_sueltos", "proveedores": ["Lider regional"]})


def _lectura_vision(ofertas, problemas=()) -> LecturaPresupuestos:
    return LecturaPresupuestos(resultados=[ResultadoBloque(bloque=0, ofertas=list(ofertas))], ofertas=list(ofertas),
                               problemas=list(problemas), traza=LecturaVision(paginas=8, tramos=[(1, 8)]))


@pytest.mark.parametrize("ruta", [Path("Ofertas de LA 48.pdf"), Path("presupuesto.JPG"), Path("scan.tiff")])
def test_a_presupuestos_sueltos_pdf_or_image_is_read_by_vision_and_post_processed(pasos, ruta):
    # odd comparativas-presupuestos-sueltos T2 (S2, S3, S4): only this class, only PDF or image.
    pasos.analizar.return_value = ResultadoAnalisis(perfil=SUELTOS, huella="abc123", senales=ANALISIS.senales)
    leidas = [_o(proveedor="Labelec", nota="VTO 06/27"), _o(renglon="3", proveedor="Litoral", alt=True),
              _o(renglon="2", proveedor="Litoral", precio="8.189,00")]
    with patch.object(orq, "leer_presupuestos", return_value=_lectura_vision(leidas, [PERDIDO])) as leer:
        pasos.attach_mock(leer, "leer")
        resultado = agente.ejecutar(ruta, "instr")

    assert [llamada[0] for llamada in pasos.mock_calls] == ["parsear", "analizar", "leer", "postprocesar"]
    leer.assert_called_once_with(ruta, SUELTOS, "instr", lecciones=())
    assert [(o.renglon, o.proveedor, o.precio_normalizado, o.motivo_exclusion) for o in resultado.ofertas] == [
        ("1", "Labelec", "10.00", "vencimiento"), ("3", "Litoral", "10.00", "alt"), ("2", "Litoral", "8189.00", None)]
    assert resultado.proveedores == ["Labelec", "Litoral"]
    assert resultado.advertencias == [PERDIDO.detalle]
    assert resultado.traza == Traza(
        prompt_base=PROMPT_VISION_VERSION, criterios=CRITERIOS_OFERTA_VERSION, problemas=[PERDIDO],
        columna_de_marca=False, clase_documento="presupuestos_sueltos", marca_en="otro", hojas="una",
        vision=LecturaVision(paginas=8, tramos=[(1, 8)]),
    )


def test_the_trace_carries_marca_en_and_hojas_on_the_block_path(pasos):
    # Comparativas 3.0 (S5): the axes go in the trace like clase_documento.
    perfil = PERFIL.model_copy(update={"marca_en": "columna_propia", "hojas": "varias_validas"})
    pasos.analizar.return_value = ResultadoAnalisis(perfil=perfil, huella="abc123", senales=ANALISIS.senales)

    resultado = agente.ejecutar(RUTA)

    assert (resultado.traza.marca_en, resultado.traza.hojas, resultado.traza.vision) == (
        "columna_propia", "varias_validas", None)


def test_the_trace_carries_marca_en_and_hojas_on_the_vision_path(pasos):
    perfil = SUELTOS.model_copy(update={"marca_en": "celda_del_precio", "hojas": "una"})
    pasos.analizar.return_value = ResultadoAnalisis(perfil=perfil, huella="abc123", senales=ANALISIS.senales)
    with patch.object(orq, "leer_presupuestos", return_value=_lectura_vision([_o(proveedor="Labelec")])):
        resultado = agente.ejecutar(RUTA)

    assert resultado.traza.prompt_base == PROMPT_VISION_VERSION
    assert (resultado.traza.marca_en, resultado.traza.hojas) == ("celda_del_precio", "una")


@pytest.mark.parametrize("clase, ruta", [("comparativa", RUTA), ("otro", RUTA), ("presupuestos_sueltos", Path("a.xlsx"))])
def test_any_other_class_or_a_spreadsheet_keeps_the_block_path(pasos, clase, ruta):
    perfil = PERFIL.model_copy(update={"clase_documento": clase})
    pasos.analizar.return_value = ResultadoAnalisis(perfil=perfil, huella="abc123", senales=ANALISIS.senales)
    with patch.object(orq, "leer_presupuestos") as leer:
        resultado = agente.ejecutar(ruta)

    leer.assert_not_called()
    assert [llamada[0] for llamada in pasos.mock_calls] == [
        "parsear", "analizar", "cortar", "extraer", "postprocesar"]
    pasos.extraer.assert_called_once_with(BLOQUES, perfil, None, memoria=None)
    assert (resultado.traza.clase_documento, resultado.traza.vision, resultado.traza.prompt_base) == (
        clase, None, "PROMPT_BASE_V1")


def test_a_vision_reading_without_included_offers_fails_as_the_block_path(pasos):
    pasos.analizar.return_value = ResultadoAnalisis(perfil=SUELTOS, huella="abc123", senales=ANALISIS.senales)
    with patch.object(orq, "leer_presupuestos", return_value=_lectura_vision([], [PERDIDO])), \
         pytest.raises(json.JSONDecodeError):
        agente.ejecutar(RUTA)


def test_a_failed_vision_reading_names_the_reader_problems_in_the_error(pasos):
    # odd comparativas-presupuestos-sueltos T8 (S13): the cause is not lost when every chunk fails.
    pasos.analizar.return_value = ResultadoAnalisis(perfil=SUELTOS, huella="abc123", senales=ANALISIS.senales)
    cuota = Problema(tipo="bloque_sin_extraer", severidad="error", bloque=0,
                     detalle="No se pudo extraer (páginas 1 a 12): Gemini quota exceeded")
    truncada = Problema(tipo="bloque_sin_extraer", severidad="error", bloque=1,
                        detalle="No se pudo extraer (páginas 13 a 14): Respuesta truncada")
    with patch.object(orq, "leer_presupuestos", return_value=_lectura_vision([], [cuota, truncada])), \
         pytest.raises(json.JSONDecodeError) as error:
        agente.ejecutar(RUTA)

    assert error.value.msg == (
        "No offer with a valid price in the document. Vision reading problems: "
        "No se pudo extraer (páginas 1 a 12): Gemini quota exceeded | "
        "No se pudo extraer (páginas 13 a 14): Respuesta truncada")


def test_a_vision_reading_without_problems_keeps_the_plain_error(pasos):
    # Offers read but all excluded by the post-process: nothing to add to the error.
    pasos.analizar.return_value = ResultadoAnalisis(perfil=SUELTOS, huella="abc123", senales=ANALISIS.senales)
    excluida = _o(proveedor="Litoral", alt=True)
    with patch.object(orq, "leer_presupuestos", return_value=_lectura_vision([excluida])), \
         pytest.raises(json.JSONDecodeError) as error:
        agente.ejecutar(RUTA)

    assert error.value.msg == "No offer with a valid price in the document"


def test_the_vision_reading_survives_the_json_and_an_older_trace_has_none():
    traza = Traza(prompt_base=PROMPT_VISION_VERSION, criterios=CRITERIOS_OFERTA_VERSION,
                  vision=LecturaVision(paginas=12, tramos=[(1, 10), (11, 12)]))

    guardada = json.loads(json.dumps(traza.model_dump(mode="json")))

    assert guardada["vision"] == {"paginas": 12, "tramos": [[1, 10], [11, 12]]}
    assert Traza.model_validate(guardada) == traza
    del guardada["vision"]
    assert Traza.model_validate(guardada).vision is None


def test_the_document_class_survives_the_json_of_the_stored_result():
    traza = Traza(prompt_base="PROMPT_BASE_V1", criterios=CRITERIOS_OFERTA_VERSION, clase_documento="presupuestos_sueltos")

    guardada = json.loads(json.dumps(traza.model_dump(mode="json")))

    assert guardada["clase_documento"] == "presupuestos_sueltos"
    assert Traza.model_validate(guardada) == traza
    # A result stored before the axis existed has no such key.
    del guardada["clase_documento"]
    assert Traza.model_validate(guardada).clase_documento is None


def test_marca_en_and_hojas_survive_the_json_and_an_older_trace_has_none():
    traza = Traza(prompt_base="PROMPT_BASE_V1", criterios=CRITERIOS_OFERTA_VERSION,
                  marca_en="fila_aparte", hojas="varias_una_valida")

    guardada = json.loads(json.dumps(traza.model_dump(mode="json")))

    assert (guardada["marca_en"], guardada["hojas"]) == ("fila_aparte", "varias_una_valida")
    assert Traza.model_validate(guardada) == traza
    # A result stored before the axes existed has no such keys.
    del guardada["marca_en"], guardada["hojas"]
    viejo = Traza.model_validate(guardada)
    assert (viejo.marca_en, viejo.hojas) == (None, None)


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
    # Renglon 1 carries its desestimación note, so the desestimada offer stays excluded (task 2.2e).
    pasos.cortar.return_value = [BLOQUES[0].model_copy(update={
        "texto": BLOQUES[0].texto.replace("| ELEA |", "| ELEA | SE DESESTIMA |", 1)}),
                                 BLOQUES[1]]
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


# ---------------------------------------------------------------------------
# Reprocess (task 2.3, odd/tasks/comparativas-2-3-reproceso.md S1-S6): the validators are the real
# ones; extraer_bloques answers each round from its side_effect.
# ---------------------------------------------------------------------------

from services.extraccion.comparativas_agente.extractor import unir_resultados  # noqa: E402
from services.extraccion.comparativas_agente.modelos import (  # noqa: E402
    MAX_RONDAS_REPROCESO,
    ProblemaRonda,
    RondaBloque,
)


def _bloque_n(indice: int, *renglones: str) -> Bloque:
    """A block whose text anchors ALFA/BETA offers at 10 with brand ELEA on each renglon."""
    renglones = renglones or (str(indice + 1),)
    filas = "\n".join(f"| {r} | Producto {r} | 10 | 10 | ELEA |" for r in renglones)
    return Bloque(indice=indice, paginas=(indice + 1, indice + 1), texto=filas,
                  contexto="| Renglon | Descripcion | ALFA | BETA | Marca |", renglones=list(renglones))


DIEZ = [_bloque_n(i) for i in range(10)]


def _leido(bloque: Bloque, *renglones: str, ronda: int = 0, precio: str = "10", problemas=()) -> ResultadoBloque:
    """The block's reading with one ALFA offer per renglon (all its renglones by default)."""
    renglones = bloque.renglones if not renglones else [r for r in renglones if r]
    return ResultadoBloque(bloque=bloque.indice, ronda=ronda, renglones=list(renglones), problemas=list(problemas),
                           ofertas=[_o(renglon=r, precio=precio) for r in renglones])


def _faltante(bloque: Bloque, ronda: int = 0) -> ResultadoBloque:
    """A reading of the block that missed every renglon (a cobertura error each)."""
    return ResultadoBloque(bloque=bloque.indice, ronda=ronda, renglones=[])


def _ext(resultados, bloques) -> ResultadoExtraccion:
    return ResultadoExtraccion(
        resultados=list(resultados),
        ofertas=unir_resultados(resultados, bloques, PERFIL),
        problemas=[p for r in resultados for p in r.problemas],
        capas=(1, 2) if all(r.ronda == 0 for r in resultados) else (1, 2, 6),
        version_prompt="PROMPT_BASE_V1",
    )


def _ronda(bloques, *resultados) -> ResultadoExtraccion:
    return _ext(resultados, [b for b in bloques if b.indice in {r.bloque for r in resultados}])


def _documento(pasos, bloques, primera, *rondas, perfil=PERFIL):
    pasos.cortar.return_value = bloques
    pasos.analizar.return_value = ResultadoAnalisis(perfil=perfil, huella="abc123", senales=ANALISIS.senales)
    pasos.extraer.return_value = None
    pasos.extraer.side_effect = [_ext(primera, bloques), *rondas]


def _reextraidos(pasos) -> list[list[int]]:
    """Block indices of every extraer_bloques call after the first pass."""
    return [[b.indice for b in llamada.args[0]] for llamada in pasos.extraer.call_args_list[1:]]


def test_spec_example_only_the_block_with_a_coverage_error_is_extracted_again(pasos):
    """spec.md Reproceso: 10 blocks, a cobertura error in block 4 -> only block 4 goes to the model again."""
    primera = [_leido(b) if b.indice != 4 else _faltante(b) for b in DIEZ]
    _documento(pasos, DIEZ, primera, _ronda(DIEZ, _leido(DIEZ[4], ronda=1)))

    resultado = agente.ejecutar(RUTA, "Usar precio unitario")

    assert pasos.extraer.call_count == 2
    pasos.extraer.assert_any_call(DIEZ, PERFIL, "Usar precio unitario", memoria=None)
    llamada = pasos.extraer.call_args_list[1]
    assert llamada.args == ([DIEZ[4]], PERFIL, "Usar precio unitario")
    assert llamada.kwargs["ronda"] == 1
    assert [(p.tipo, p.severidad, p.renglon) for p in llamada.kwargs["problemas"][4]] == [("cobertura", "error", "5")]
    assert list(llamada.kwargs["problemas"]) == [4]
    assert sorted(int(o.renglon) for o in resultado.ofertas) == list(range(1, 11))


def test_a_re_extraction_with_fewer_errors_and_no_new_problem_replaces_the_first(pasos):
    bloques = [_bloque_n(0, "1", "2", "3")]
    _documento(pasos, bloques, [_leido(bloques[0], "1")], _ronda(bloques, _leido(bloques[0], "1", "2", ronda=1)),
               _ronda(bloques, _leido(bloques[0], "1", "2", "3", ronda=2)))

    resultado = agente.ejecutar(RUTA)

    assert [o.renglon for o in resultado.ofertas] == ["1", "2", "3"]
    assert [(r.ronda, r.errores, r.decision) for r in resultado.traza.reprocesos] == [
        (0, 2, None), (1, 1, "reemplaza"), (2, 0, "reemplaza")]


def test_fewer_errors_with_a_new_problem_keeps_the_first_reading(pasos):
    bloques = [_bloque_n(0, "1", "2", "3")]
    # Round 1 finds renglon 2 but with a price not in the text: one error less, one anclaje warning new.
    nueva = _leido(bloques[0], "1", "2", ronda=1).model_copy(update={"ofertas": [
        _o(renglon="1"), _o(renglon="2", precio="99")]})
    _documento(pasos, bloques, [_leido(bloques[0], "1")], _ronda(bloques, nueva))

    resultado = agente.ejecutar(RUTA)

    assert [o.renglon for o in resultado.ofertas] == ["1"]
    assert [(r.ronda, r.errores, r.decision) for r in resultado.traza.reprocesos] == [
        (0, 2, None), (1, 1, "conserva")]
    assert ProblemaRonda(tipo="anclaje", severidad="advertencia", renglon="2") in resultado.traza.reprocesos[1].problemas


def test_a_re_extraction_with_as_many_errors_keeps_the_first_reading(pasos):
    bloques = [_bloque_n(0, "1", "2")]
    otra = _leido(bloques[0], "2", ronda=1)   # renglon 2 instead of 1: one cobertura error, another key
    _documento(pasos, bloques, [_leido(bloques[0], "1")], _ronda(bloques, otra))

    resultado = agente.ejecutar(RUTA)

    assert [o.renglon for o in resultado.ofertas] == ["1"]
    assert [(r.ronda, r.errores, r.decision) for r in resultado.traza.reprocesos] == [
        (0, 1, None), (1, 1, "conserva")]


def test_a_block_whose_round_conserves_is_not_extracted_again(pasos):
    """S8: after a "conserva" round the next request would be identical (same reading, same problems)."""
    bloques = [_bloque_n(0, "1", "2")]
    _documento(pasos, bloques, [_leido(bloques[0], "1")], *[
        _ronda(bloques, _leido(bloques[0], "1", ronda=r)) for r in (1, 2)])

    resultado = agente.ejecutar(RUTA)

    assert pasos.extraer.call_count == 2   # first pass + round 1
    assert _reextraidos(pasos) == [[0]]
    assert resultado.traza.rondas == {0: 1}
    assert [(r.bloque, r.ronda, r.errores, r.decision) for r in resultado.traza.reprocesos] == [
        (0, 0, 1, None), (0, 1, 1, "conserva")]


def test_at_most_two_re_extractions_per_block(pasos):
    """A block that replaces with errors left in both rounds stops after round 2."""
    bloques = [_bloque_n(0, "1", "2", "3", "4")]
    _documento(pasos, bloques, [_leido(bloques[0], "1")],
               _ronda(bloques, _leido(bloques[0], "1", "2", ronda=1)),
               _ronda(bloques, _leido(bloques[0], "1", "2", "3", ronda=2)),
               _ronda(bloques, _leido(bloques[0], ronda=2)))   # a round 3 would get it, never asked

    resultado = agente.ejecutar(RUTA)

    assert MAX_RONDAS_REPROCESO == 2
    assert _reextraidos(pasos) == [[0], [0]]
    assert [llamada.kwargs["ronda"] for llamada in pasos.extraer.call_args_list[1:]] == [1, 2]
    assert resultado.traza.rondas == {0: 2}
    assert [(r.ronda, r.errores, r.decision) for r in resultado.traza.reprocesos] == [
        (0, 3, None), (1, 2, "reemplaza"), (2, 1, "reemplaza")]
    assert [o.renglon for o in resultado.ofertas] == ["1", "2", "3"]


def test_a_block_whose_kept_reading_has_no_errors_stops(pasos):
    bloques = [_bloque_n(i) for i in range(3)] + [_bloque_n(3, "4", "5")]
    primera = [_leido(bloques[0]), _faltante(bloques[1]), _leido(bloques[2]), _faltante(bloques[3])]
    _documento(pasos, bloques, primera,
               _ronda(bloques, _leido(bloques[1], ronda=1), _leido(bloques[3], "4", ronda=1)),
               _ronda(bloques, _leido(bloques[3], ronda=2)))

    resultado = agente.ejecutar(RUTA)

    assert _reextraidos(pasos) == [[1, 3], [3]]
    assert resultado.traza.rondas == {1: 1, 3: 2}
    assert sorted(o.renglon for o in resultado.ofertas) == ["1", "2", "3", "4", "5"]


def test_round_2_calls_the_model_only_for_the_block_that_replaced_with_errors_left(pasos):
    """S8: block 0 conserves in round 1 and stops; block 1 replaces with an error left and goes on."""
    bloques = [_bloque_n(0, "1", "2"), _bloque_n(1, "3", "4", "5")]
    _documento(pasos, bloques, [_leido(bloques[0], "1"), _leido(bloques[1], "3")],
               _ronda(bloques, _leido(bloques[0], "1", ronda=1), _leido(bloques[1], "3", "4", ronda=1)),
               _ronda(bloques, _leido(bloques[1], ronda=2)))

    resultado = agente.ejecutar(RUTA)

    assert _reextraidos(pasos) == [[0, 1], [1]]
    assert list(pasos.extraer.call_args_list[2].kwargs["problemas"]) == [1]
    assert resultado.traza.rondas == {0: 1, 1: 2}
    assert [(r.bloque, r.ronda, r.errores, r.decision) for r in resultado.traza.reprocesos] == [
        (0, 0, 1, None), (0, 1, 1, "conserva"),
        (1, 0, 2, None), (1, 1, 1, "reemplaza"), (1, 2, 0, "reemplaza")]
    assert sorted(o.renglon for o in resultado.ofertas) == ["1", "3", "4", "5"]


def test_an_unextracted_block_is_reprocessed_with_its_problem(pasos):
    bloques = [_bloque_n(0), _bloque_n(1)]
    perdido = PERDIDO.model_copy(update={"detalle": "No se pudo extraer (página 2): respuesta truncada"})
    primera = [_leido(bloques[0]), ResultadoBloque(bloque=1, problemas=[perdido])]
    _documento(pasos, bloques, primera, _ronda(bloques, _leido(bloques[1], ronda=1)))

    resultado = agente.ejecutar(RUTA)

    assert _reextraidos(pasos) == [[1]]
    assert pasos.extraer.call_args_list[1].kwargs["problemas"] == {1: [perdido]}
    assert resultado.advertencias == []
    assert [o.renglon for o in resultado.ofertas] == ["1", "2"]


def test_warnings_alone_never_trigger_a_reprocess_and_go_to_the_trace(pasos):
    bloques = [_bloque_n(0)]
    _documento(pasos, bloques, [_leido(bloques[0], precio="99")])   # anclaje: 99 is not in the text

    resultado = agente.ejecutar(RUTA)

    pasos.extraer.assert_called_once()
    assert resultado.traza.rondas == {}
    assert resultado.traza.reprocesos == []
    # 99 is not in ALFA's column either: a columna_corrida warning without destination (task 2.2d T5).
    assert [p.detalle for p in resultado.traza.problemas] == [
        "El precio '99' del proveedor ALFA en el renglón 1 no aparece en el texto del bloque 0",
        "El precio 99 del proveedor ALFA en el renglón 1 no está en su columna del bloque 0 (la celda tiene 10); "
        "no hay un único proveedor con ese precio en el renglón: la oferta queda como se leyó"]


def test_validator_findings_alone_change_neither_the_advertencias_nor_the_status(pasos):
    """Parent L4: 2.3 keeps the advertencias contract (the extractor's problems; non-empty is partial).
    A cobertura error left after both rounds and an anclaje warning go to the trace only."""
    bloques = [_bloque_n(0, "1", "2")]
    _documento(pasos, bloques, [_leido(bloques[0], "1", precio="99")],
               _ronda(bloques, _leido(bloques[0], "1", ronda=1, precio="99")))

    resultado = agente.ejecutar(RUTA)

    assert resultado.advertencias == []
    assert [(p.tipo, p.severidad, p.renglon) for p in resultado.traza.problemas] == [
        ("cobertura", "error", "2"), ("anclaje", "advertencia", "1"), ("columna_corrida", "advertencia", "1")]
    assert [o.incluida for o in resultado.ofertas] == [True]


def test_a_price_scale_warning_never_triggers_a_reprocess_and_goes_to_the_trace(pasos):
    perfil = PERFIL.model_copy(update={"proveedores": ["ALFA", "BETA", "GAMMA"]})
    bloque = Bloque(indice=0, paginas=(1, 1), texto="| 1 | Producto | 10 | 11 | 1000 | ELEA |",
                    contexto="| Renglon | Descripcion | ALFA | BETA | GAMMA | Marca |", renglones=["1"])
    leido = ResultadoBloque(bloque=0, renglones=["1"], ofertas=[
        _o(), _o(proveedor="BETA", precio="11"), _o(proveedor="GAMMA", precio="1000")])
    _documento(pasos, [bloque], [leido], perfil=perfil)

    resultado = agente.ejecutar(RUTA)

    pasos.extraer.assert_called_once()
    assert resultado.traza.reprocesos == []
    assert resultado.advertencias == []
    [escala] = resultado.traza.problemas
    assert escala.tipo == "escala_precio"
    assert "El precio 1000.00 del proveedor GAMMA" in escala.detalle and "mediana" in escala.detalle


def test_the_trace_keeps_every_reading_and_decision_of_each_reprocessed_block(pasos):
    primera = [_leido(b) if b.indice != 4 else _faltante(b) for b in DIEZ]
    _documento(pasos, DIEZ, primera, _ronda(DIEZ, _leido(DIEZ[4], ronda=1)))

    traza = agente.ejecutar(RUTA).traza

    assert traza.rondas == {4: 1}
    assert traza.reprocesos == [
        RondaBloque(bloque=4, ronda=0, errores=1,
                    problemas=[ProblemaRonda(tipo="cobertura", severidad="error", renglon="5")]),
        RondaBloque(bloque=4, ronda=1, errores=0, problemas=[], decision="reemplaza"),
    ]
    assert traza.capas == [1, 2, 6]
    guardada = json.loads(json.dumps(traza.model_dump(mode="json")))
    assert Traza.model_validate(guardada) == traza
    del guardada["reprocesos"]   # a trace stored before task 2.3
    assert Traza.model_validate(guardada).reprocesos == []


@pytest.mark.parametrize("confianza", [0.0, 1.0])
def test_the_profiles_confidence_does_not_decide_reprocesses(pasos, confianza):
    perfil = PERFIL.model_copy(update={"confianza": confianza})
    bloques = [_bloque_n(0), _bloque_n(1, "2", "3")]
    _documento(pasos, bloques, [_leido(bloques[0]), _leido(bloques[1], "2")],
               _ronda(bloques, _leido(bloques[1], ronda=1)), perfil=perfil)

    resultado = agente.ejecutar(RUTA)

    assert _reextraidos(pasos) == [[1]]
    assert [(r.bloque, r.ronda, r.errores, r.decision) for r in resultado.traza.reprocesos] == [
        (1, 0, 1, None), (1, 1, 0, "reemplaza")]



# ---------------------------------------------------------------------------
# Shifted columns (task 2.2d T5, S9): the correction runs on the final readings, after the reprocess
# decisions; its warnings go to the trace and never trigger a round.
# ---------------------------------------------------------------------------


def _bloque_corrido(indice: int = 0, *renglones: str) -> Bloque:
    """ALFA's cell is empty and BETA's holds 10 on each renglon."""
    renglones = renglones or ("1",)
    filas = "\n".join(f"| {r} | Producto {r} | | 10 | ELEA |" for r in renglones)
    return Bloque(indice=indice, paginas=(1, 1), texto=filas,
                  contexto="| Renglon | Descripcion | ALFA | BETA | Marca |", renglones=list(renglones))


def test_a_shifted_offer_moves_to_its_column_with_a_warning_in_the_trace_and_no_reprocess(pasos):
    bloques = [_bloque_corrido()]
    _documento(pasos, bloques, [_leido(bloques[0])])   # ALFA 10, but 10 is in BETA's column

    resultado = agente.ejecutar(RUTA)

    pasos.extraer.assert_called_once()
    assert resultado.traza.rondas == {}
    assert resultado.traza.reprocesos == []
    assert resultado.advertencias == []
    assert [(o.renglon, o.proveedor, o.precio_normalizado, o.marca, o.incluida) for o in resultado.ofertas] == [
        ("1", "BETA", "10.00", "ELEA", True)]
    # The post-process ran on the corrected offers.
    assert [o.proveedor for o in pasos.postprocesar.call_args.args[0]] == ["BETA"]
    assert [(p.tipo, p.severidad, p.bloque, p.renglon, p.detalle) for p in resultado.traza.problemas] == [
        ("columna_corrida", "advertencia", 0, "1",
         "Columna corrida en el renglón 1 del bloque 0: el precio 10 se leyó en ALFA y está en la columna de "
         "BETA; la oferta pasó a BETA")]


def test_the_reprocess_requests_do_not_carry_the_shift_and_the_correction_runs_on_the_kept_reading(pasos):
    """S9: the model requests stay as before (cache keys unchanged): round 1 gets the cobertura error only."""
    bloques = [_bloque_corrido(0, "1", "2")]
    _documento(pasos, bloques, [_leido(bloques[0], "1")], _ronda(bloques, _leido(bloques[0], "1", "2", ronda=1)))

    resultado = agente.ejecutar(RUTA)

    assert _reextraidos(pasos) == [[0]]
    assert [(p.tipo, p.renglon) for p in pasos.extraer.call_args_list[1].kwargs["problemas"][0]] == [
        ("cobertura", "2")]
    assert [(r.ronda, r.errores, r.decision) for r in resultado.traza.reprocesos] == [
        (0, 1, None), (1, 0, "reemplaza")]
    assert all(p.tipo != "columna_corrida" for r in resultado.traza.reprocesos for p in r.problemas)
    assert [(o.renglon, o.proveedor) for o in resultado.ofertas] == [("1", "BETA"), ("2", "BETA")]
    assert [(p.tipo, p.severidad, p.renglon) for p in resultado.traza.problemas] == [
        ("columna_corrida", "advertencia", "1"), ("columna_corrida", "advertencia", "2")]


def test_a_failure_correcting_one_block_keeps_its_reading_with_a_warning_and_corrects_the_others(pasos, caplog):
    """S12 (R3-004): an unexpected exception in one block's column check never aborts the document."""
    bloques = [_bloque_corrido(0, "1"), _bloque_corrido(1, "2")]
    _documento(pasos, bloques, [_leido(bloques[0]), _leido(bloques[1])])
    real = orq.corregir_columnas

    def corregir(bloque, resultado, perfil=None):
        if bloque.indice == 0:
            raise KeyError("2")
        return real(bloque, resultado, perfil)

    with patch.object(orq, "corregir_columnas", side_effect=corregir), caplog.at_level("ERROR", logger=orq.__name__):
        resultado = agente.ejecutar(RUTA)

    assert [(o.renglon, o.proveedor) for o in resultado.ofertas] == [("1", "ALFA"), ("2", "BETA")]
    assert resultado.traza.reprocesos == []
    assert resultado.advertencias == []
    assert [(p.tipo, p.severidad, p.bloque, p.renglon, p.detalle) for p in resultado.traza.problemas] == [
        ("columna_corrida", "advertencia", 0, None,
         "No se pudo revisar las columnas del bloque 0 (KeyError): las ofertas quedan como se leyeron"),
        ("columna_corrida", "advertencia", 1, "2",
         "Columna corrida en el renglón 2 del bloque 1: el precio 10 se leyó en ALFA y está en la columna de "
         "BETA; la oferta pasó a BETA"),
    ]
    assert "Traceback" not in resultado.traza.problemas[0].detalle
    assert any("bloque 0" in r.getMessage() and r.exc_info for r in caplog.records)


def test_the_warnings_of_a_block_absent_from_the_problems_still_reach_the_trace():
    """S14 (R3-003): the warnings are merged over the union of blocks with problems and with warnings."""
    bloque = Bloque(indice=0, paginas=(1, 1), texto="| 1 | Producto 1 | 10 | 10 | ELEA |",
                    contexto="| Renglon | Descripcion | ALFA | BETA | Marca |", renglones=["1"])
    leido = _leido(bloque, precio="99")   # no destination: a warning, the reading stays
    actual = orq._Evaluacion([leido], [], {})

    final = orq._corregir_lecturas(actual, PERFIL, lambda crudas: [], {0: bloque})

    assert [(p.tipo, p.severidad, p.renglon) for p in final.problemas[0]] == [
        ("columna_corrida", "advertencia", "1")]


def test_a_failure_re_evaluating_the_corrected_readings_keeps_the_uncorrected_result(pasos, caplog):
    """S16 (R3-003): if _rearmar raises on the corrected readings the document keeps the result as before the
    correction; each block that had moves gets the "no se pudo aplicar" warning, the others keep theirs."""
    bloques = [_bloque_corrido(0, "1"), _bloque_n(1, "2")]
    _documento(pasos, bloques, [_leido(bloques[0]), _leido(bloques[1], precio="99")])

    with patch.object(orq, "_rearmar", side_effect=RuntimeError("roto")), \
         caplog.at_level("ERROR", logger=orq.__name__):
        resultado = agente.ejecutar(RUTA)

    assert [(o.renglon, o.proveedor, o.precio_normalizado) for o in resultado.ofertas] == [
        ("1", "ALFA", "10.00"), ("2", "ALFA", "99.00")]
    assert resultado.traza.reprocesos == []
    assert resultado.advertencias == []
    assert [(p.tipo, p.severidad, p.bloque, p.renglon, p.detalle) for p in resultado.traza.problemas] == [
        ("columna_corrida", "advertencia", 0, None,
         "No se pudo aplicar la corrección de columnas del bloque 0 (RuntimeError): las ofertas quedan como "
         "se leyeron"),
        ("anclaje", "advertencia", 1, "2",
         "El precio '99' del proveedor ALFA en el renglón 2 no aparece en el texto del bloque 1"),
        ("columna_corrida", "advertencia", 1, "2",
         "El precio 99 del proveedor ALFA en el renglón 2 no está en su columna del bloque 1 (la celda tiene 10); "
         "no hay un único proveedor con ese precio en el renglón: la oferta queda como se leyó"),
    ]
    assert "Traceback" not in resultado.traza.problemas[0].detalle
    assert any("corrección de columnas" in r.getMessage() and r.exc_info for r in caplog.records)


def test_the_merged_warnings_are_ordered_by_block_index():
    """S18 (R3-002): a warning-only block 0 comes before block 1's problems."""
    bloques = [Bloque(indice=i, paginas=(1, 1), texto=f"| {i + 1} | Producto | 10 | 10 | ELEA |",
                      contexto="| Renglon | Descripcion | ALFA | BETA | Marca |", renglones=[str(i + 1)])
               for i in range(3)]
    leidos = [_leido(bloques[0], precio="99"), _leido(bloques[1]), _leido(bloques[2], precio="99")]
    anclaje = Problema(tipo="anclaje", severidad="advertencia", bloque=1, renglon="2", detalle="otro")
    actual = orq._Evaluacion(leidos, [], {1: [anclaje]})

    final = orq._corregir_lecturas(actual, PERFIL, lambda crudas: [], {b.indice: b for b in bloques})

    assert list(final.problemas) == [0, 1, 2]
    assert [(p.bloque, p.tipo) for indice in final.problemas for p in final.problemas[indice]] == [
        (0, "columna_corrida"), (1, "anclaje"), (2, "columna_corrida")]


def test_the_trace_lists_each_blocks_warnings_in_block_order(pasos):
    """S18: several blocks end to end; block 0 (only a column warning) before block 1's anclaje + warning."""
    bloques = [_bloque_corrido(0, "1"), _bloque_n(1, "2"), _bloque_corrido(2, "3")]
    _documento(pasos, bloques, [_leido(bloques[0]), _leido(bloques[1], precio="99"), _leido(bloques[2])])

    resultado = agente.ejecutar(RUTA)

    assert [(p.bloque, p.tipo, p.renglon) for p in resultado.traza.problemas] == [
        (0, "columna_corrida", "1"), (1, "anclaje", "2"), (1, "columna_corrida", "2"), (2, "columna_corrida", "3")]


# ---------------------------------------------------------------------------
# Desestimada without a note (task 2.2e T2, S6): the correction runs on the final readings next to the
# shifted columns; its warnings go to the trace and never trigger a round.
# ---------------------------------------------------------------------------


def _bloque_desestimada(indice: int = 0, nota: str = "") -> Bloque:
    """ALFA's cell holds 10 on renglon indice + 1; the OBSERVACIONES cell holds nota."""
    r = str(indice + 1)
    return Bloque(indice=indice, paginas=(1, 1), texto=f"| {r} | Producto {r} | {nota} | 10 | ELEA |",
                  contexto="| Renglon | Descripcion | OBSERVACIONES | ALFA | Marca |", renglones=[r])


def _leido_desestimado(bloque: Bloque) -> ResultadoBloque:
    r = bloque.renglones[0]
    return ResultadoBloque(bloque=bloque.indice, renglones=[r], ofertas=[_o(renglon=r, desestimada=True)])


def test_a_desestimada_offer_without_a_note_is_included_with_a_warning_and_no_reprocess(pasos):
    bloques = [_bloque_desestimada(0), _bloque_desestimada(1, "SE DESESTIMA POR PROVISION CENTRAL")]
    _documento(pasos, bloques, [_leido_desestimado(b) for b in bloques])

    resultado = agente.ejecutar(RUTA)

    pasos.extraer.assert_called_once()
    assert resultado.traza.rondas == {}
    assert resultado.traza.reprocesos == []
    assert resultado.advertencias == []
    assert [(o.renglon, o.desestimada, o.incluida, o.motivo_exclusion) for o in resultado.ofertas] == [
        ("1", False, True, None), ("2", True, False, "desestimada")]
    # The post-process ran on the corrected offers.
    assert [o.desestimada for o in pasos.postprocesar.call_args.args[0]] == [False, True]
    assert [(p.tipo, p.severidad, p.bloque, p.renglon, p.detalle) for p in resultado.traza.problemas] == [
        ("desestimada_sin_nota", "advertencia", 0, "1",
         "Renglón 1 del bloque 0: 1 oferta marcada desestimada (ALFA) sin nota de desestimación en el documento; "
         "se incluye")]


def test_a_failure_checking_desestimadas_keeps_the_blocks_reading_and_still_corrects_its_columns(pasos, caplog):
    """S6: an exception in one block's desestimada check keeps that reading with a warning; the shifted-column
    correction of the same block and the other blocks' corrections still run."""
    bloques = [_bloque_corrido(0, "1"), _bloque_desestimada(1)]
    leido = ResultadoBloque(bloque=0, renglones=["1"], ofertas=[_o(desestimada=True)])
    _documento(pasos, bloques, [leido, _leido_desestimado(bloques[1])])
    real = orq.corregir_desestimadas

    def corregir(bloque, resultado):
        if bloque.indice == 0:
            raise KeyError("1")
        return real(bloque, resultado)

    with patch.object(orq, "corregir_desestimadas", side_effect=corregir), \
         caplog.at_level("ERROR", logger=orq.__name__):
        resultado = agente.ejecutar(RUTA)

    assert [(o.renglon, o.proveedor, o.desestimada) for o in resultado.ofertas] == [
        ("1", "BETA", True), ("2", "ALFA", False)]
    assert [(p.tipo, p.bloque, p.renglon, p.detalle) for p in resultado.traza.problemas] == [
        ("desestimada_sin_nota", 0, None,
         "No se pudo revisar las desestimadas del bloque 0 (KeyError): las ofertas quedan como se leyeron"),
        ("columna_corrida", 0, "1",
         "Columna corrida en el renglón 1 del bloque 0: el precio 10 se leyó en ALFA y está en la columna de "
         "BETA; la oferta pasó a BETA"),
        ("desestimada_sin_nota", 1, "2",
         "Renglón 2 del bloque 1: 1 oferta marcada desestimada (ALFA) sin nota de desestimación en el documento; "
         "se incluye"),
    ]
    assert any("desestimadas del bloque 0" in r.getMessage() and r.exc_info for r in caplog.records)


def test_a_failure_re_evaluating_keeps_the_desestimada_flag_with_a_warning(pasos, caplog):
    """S6: if the re-evaluation of the corrected readings raises, the document keeps its uncorrected result and
    the corrected block gets the "no se pudo aplicar" warning of its correction."""
    bloques = [_bloque_desestimada(0), _bloque_n(1, "2")]
    _documento(pasos, bloques, [_leido_desestimado(bloques[0]), _leido(bloques[1])])

    with patch.object(orq, "_rearmar", side_effect=RuntimeError("roto")), \
         caplog.at_level("ERROR", logger=orq.__name__):
        resultado = agente.ejecutar(RUTA)

    assert [(o.renglon, o.desestimada, o.incluida) for o in resultado.ofertas] == [
        ("1", True, False), ("2", False, True)]
    assert [(p.tipo, p.bloque, p.renglon, p.detalle) for p in resultado.traza.problemas] == [
        ("desestimada_sin_nota", 0, None,
         "No se pudo aplicar la corrección de desestimadas del bloque 0 (RuntimeError): las ofertas quedan como "
         "se leyeron")]
    assert any("corrección de desestimadas" in r.getMessage() and r.exc_info for r in caplog.records)


def test_both_corrections_change_a_block_and_a_failed_re_evaluation_keeps_its_reading(pasos, caplog):
    """Verifier 2026-12-08 E2: the offer would move to BETA and lose the flag; _rearmar raises, so the reading
    stays and the block gets one "no se pudo aplicar" warning per correction, in correction order."""
    bloques = [_bloque_corrido(0, "1"), _bloque_n(1, "2")]
    leido = ResultadoBloque(bloque=0, renglones=["1"], ofertas=[_o(desestimada=True)])
    _documento(pasos, bloques, [leido, _leido(bloques[1])])

    with patch.object(orq, "_rearmar", side_effect=RuntimeError("roto")), \
         caplog.at_level("ERROR", logger=orq.__name__):
        resultado = agente.ejecutar(RUTA)

    assert [(o.renglon, o.proveedor, o.desestimada) for o in resultado.ofertas] == [
        ("1", "ALFA", True), ("2", "ALFA", False)]
    assert [(p.tipo, p.bloque, p.detalle) for p in resultado.traza.problemas] == [
        ("desestimada_sin_nota", 0, "No se pudo aplicar la corrección de desestimadas del bloque 0 (RuntimeError): "
                                    "las ofertas quedan como se leyeron"),
        ("columna_corrida", 0, "No se pudo aplicar la corrección de columnas del bloque 0 (RuntimeError): "
                               "las ofertas quedan como se leyeron"),
    ]
    assert any("corrección de desestimadas y columnas" in r.getMessage() for r in caplog.records)


def test_a_failed_check_keeps_its_warning_when_the_re_evaluation_also_fails(pasos):
    """Verifier 2026-12-08 finding 1 (E3): the desestimada check raises, the columns move the offer, then
    _rearmar raises: the block keeps the "no se pudo revisar" warning next to the "no se pudo aplicar" one."""
    bloques = [_bloque_corrido(0, "1"), _bloque_n(1, "2")]
    _documento(pasos, bloques, [_leido(bloques[0]), _leido(bloques[1])])

    with patch.object(orq, "corregir_desestimadas", side_effect=KeyError("1")), \
         patch.object(orq, "_rearmar", side_effect=RuntimeError("roto")):
        resultado = agente.ejecutar(RUTA)

    assert [(o.renglon, o.proveedor) for o in resultado.ofertas] == [("1", "ALFA"), ("2", "ALFA")]
    assert [(p.tipo, p.bloque, p.detalle) for p in resultado.traza.problemas] == [
        ("desestimada_sin_nota", 0, "No se pudo revisar las desestimadas del bloque 0 (KeyError): las ofertas "
                                    "quedan como se leyeron"),
        ("columna_corrida", 0, "No se pudo aplicar la corrección de columnas del bloque 0 (RuntimeError): "
                               "las ofertas quedan como se leyeron"),
        ("desestimada_sin_nota", 1, "No se pudo revisar las desestimadas del bloque 1 (KeyError): las ofertas "
                                    "quedan como se leyeron"),
    ]


def test_a_failed_re_evaluation_keeps_the_warnings_of_a_correction_that_did_not_change_the_block(pasos):
    """Review R3-001 (2026-12-08): block 0 is changed only by the desestimada correction; its column check leaves
    a no-destination warning without changing it. _rearmar raises: that columna_corrida warning stays."""
    bloque = Bloque(indice=0, paginas=(1, 1), texto="| 1 | Producto 1 | 10 | 10 | ELEA |",
                    contexto="| Renglon | Descripcion | ALFA | BETA | Marca |", renglones=["1"])
    leido = ResultadoBloque(bloque=0, renglones=["1"], ofertas=[_o(precio="99", desestimada=True)])
    _documento(pasos, [bloque, _bloque_n(1, "2")], [leido, _leido(_bloque_n(1, "2"))])

    with patch.object(orq, "_rearmar", side_effect=RuntimeError("roto")):
        resultado = agente.ejecutar(RUTA)

    assert [(p.tipo, p.bloque, p.detalle) for p in resultado.traza.problemas if p.bloque == 0][-2:] == [
        ("desestimada_sin_nota", 0, "No se pudo aplicar la corrección de desestimadas del bloque 0 (RuntimeError): "
                                    "las ofertas quedan como se leyeron"),
        ("columna_corrida", 0, "El precio 99 del proveedor ALFA en el renglón 1 no está en su columna del bloque 0 "
                               "(la celda tiene 10); no hay un único proveedor con ese precio en el renglón: la "
                               "oferta queda como se leyó"),
    ]


# --- Task 3.3 (odd comparativas-3-3-formato-conocido T1): known format by huella ----------------

from services.extraccion.comparativas_agente import embeddings as embeddings_mod  # noqa: E402
from services.extraccion.comparativas_agente import memoria as memoria_mod  # noqa: E402
from services.extraccion.comparativas_agente.memoria import MemoriaRecuperada  # noqa: E402

CLIENTE_SUPABASE = object()
MEMORIA = MemoriaRecuperada(formato_id="fmt-1")
CLIENTE_ID = "6f1c2a4e-1b7d-4c3e-9a1f-2d5e8b7c9a01"


@pytest.fixture
def recuperar():
    with patch.object(memoria_mod, "recuperar", return_value=MEMORIA) as simulado:
        yield simulado


def test_with_drogueria_and_client_the_memory_is_looked_up_after_the_analysis(pasos, recuperar):
    # S2, S8: the lookup runs once the huella is known, with the upload's cliente_id as a hint.
    pasos.attach_mock(recuperar, "recuperar")

    resultado = agente.ejecutar(RUTA, drogueria_id="drog-1", cliente_id=CLIENTE_ID, client=CLIENTE_SUPABASE)

    assert [llamada[0] for llamada in pasos.mock_calls][:3] == ["parsear", "analizar", "recuperar"]
    # Task 3.7 T2: the similarity level gets the Gemini embedding of the profile description.
    recuperar.assert_called_once_with(
        CLIENTE_SUPABASE, drogueria_id="drog-1", doc_type="comparativa", huella="abc123", perfil=PERFIL,
        cliente_id=CLIENTE_ID, embeber=None,
    )
    assert resultado.traza.formato_documento_id == "fmt-1"
    assert resultado.memoria is MEMORIA
    assert resultado.perfil == PERFIL
    # S1: the analysis still runs; the memory goes to the extraction (task 3.4: an empty one changes no prompt).
    pasos.analizar.assert_called_once_with(FRAGMENTOS)
    pasos.extraer.assert_called_once_with(BLOQUES, PERFIL, None, memoria=MEMORIA)


def test_an_unknown_or_inactive_format_leaves_the_trace_without_id(pasos, recuperar):
    # S7: recuperar returns no format for an inactive one; the trace and result carry no id.
    recuperar.return_value = MemoriaRecuperada()

    resultado = agente.ejecutar(RUTA, drogueria_id="drog-1", client=CLIENTE_SUPABASE)

    assert recuperar.call_args.kwargs["cliente_id"] is None
    assert resultado.traza.formato_documento_id is None
    assert resultado.memoria == MemoriaRecuperada()


def test_a_failed_lookup_is_a_warning_and_the_extraction_goes_on(pasos, recuperar, caplog):
    # S3: never blocks nor changes the extraction.
    recuperar.side_effect = RuntimeError("supabase caído")

    with caplog.at_level("WARNING"):
        resultado = agente.ejecutar(RUTA, drogueria_id="drog-1", client=CLIENTE_SUPABASE)
    sin_memoria = agente.ejecutar(RUTA)

    assert resultado.traza == sin_memoria.traza
    assert resultado.traza.formato_documento_id is None
    assert resultado.memoria is None
    assert [o.model_dump() for o in resultado.ofertas] == [o.model_dump() for o in sin_memoria.ofertas]
    assert "RuntimeError" in caplog.text and "supabase caído" in caplog.text


@pytest.mark.parametrize("kwargs", [{}, {"drogueria_id": "drog-1"}, {"client": CLIENTE_SUPABASE},
                                    {"cliente_id": "cli-1", "client": CLIENTE_SUPABASE}])
def test_without_drogueria_or_client_the_memory_is_not_looked_up(pasos, recuperar, kwargs):
    # S2: scripts and baseline runs behave exactly as today.
    resultado = agente.ejecutar(RUTA, **kwargs)

    recuperar.assert_not_called()
    assert resultado.traza.formato_documento_id is None
    assert resultado.memoria is None


def test_the_vision_path_also_recognizes_the_format(pasos, recuperar):
    # S2: the presupuestos_sueltos path has an analysis and a huella too.
    pasos.analizar.return_value = ResultadoAnalisis(perfil=SUELTOS, huella="h-vision", senales=ANALISIS.senales)
    with patch.object(orq, "leer_presupuestos", return_value=_lectura_vision([_o(proveedor="Labelec")])):
        resultado = agente.ejecutar(Path("scan.pdf"), drogueria_id="drog-1", client=CLIENTE_SUPABASE)

    assert recuperar.call_args.kwargs["huella"] == "h-vision"
    assert recuperar.call_args.kwargs["perfil"] == SUELTOS
    assert resultado.traza.formato_documento_id == "fmt-1"
    assert resultado.memoria is MEMORIA
    assert resultado.perfil == SUELTOS


def test_a_document_without_headers_looks_up_the_memory_with_no_huella(pasos, recuperar):
    # odd comparativas-3-5b-huella S2: a huella made of the layout alone is no huella. Task 3.7 S4 changes the
    # lookup: recuperar runs with huella None (no format by huella, the similarity can still find one); with an
    # empty memory the extraction is unchanged.
    recuperar.return_value = MemoriaRecuperada()
    pasos.analizar.return_value = ResultadoAnalisis(perfil=PERFIL, huella=None, senales=ANALISIS.senales)

    resultado = agente.ejecutar(RUTA, drogueria_id="drog-1", cliente_id=CLIENTE_ID, client=CLIENTE_SUPABASE)
    sin_memoria = agente.ejecutar(RUTA)

    recuperar.assert_called_once_with(
        CLIENTE_SUPABASE, drogueria_id="drog-1", doc_type="comparativa", huella=None, perfil=PERFIL,
        cliente_id=CLIENTE_ID, embeber=None,
    )
    assert resultado.huella is None
    assert resultado.memoria == MemoriaRecuperada()
    assert resultado.traza.formato_documento_id is None
    assert (resultado.traza.lecciones, resultado.traza.ejemplos) == ([], [])
    assert resultado.traza == sin_memoria.traza
    assert [o.model_dump() for o in resultado.ofertas] == [o.model_dump() for o in sin_memoria.ofertas]
    assert pasos.extraer.call_args_list[0].kwargs["memoria"] == MemoriaRecuperada()


def test_the_vision_path_without_headers_looks_up_the_memory_with_no_huella(pasos, recuperar):
    # Task 3.7 S4 on the presupuestos_sueltos path.
    recuperar.return_value = MemoriaRecuperada()
    pasos.analizar.return_value = ResultadoAnalisis(perfil=SUELTOS, huella=None, senales=ANALISIS.senales)
    with patch.object(orq, "leer_presupuestos", return_value=_lectura_vision([_o(proveedor="Labelec")])) as leer:
        resultado = agente.ejecutar(Path("scan.pdf"), drogueria_id="drog-1", client=CLIENTE_SUPABASE)

    recuperar.assert_called_once()
    assert recuperar.call_args.kwargs["huella"] is None
    assert recuperar.call_args.kwargs["perfil"] == SUELTOS
    assert recuperar.call_args.kwargs["embeber"] is None
    assert list(leer.call_args.kwargs["lecciones"]) == []
    assert resultado.huella is None
    assert resultado.memoria == MemoriaRecuperada()
    assert resultado.traza.formato_documento_id is None
    assert resultado.traza.formato_similar is None


def test_the_profile_dump_without_providers_is_public():
    # S4: the same shape memoria.guardar_formato stores.
    dump = memoria_mod.perfil_sin_proveedores(PERFIL)

    assert "proveedores" not in dump
    assert dump == {k: v for k, v in PERFIL.model_dump(mode="json").items() if k != "proveedores"}


@pytest.mark.parametrize("cliente_id", ["cli-1", "  ", "6f1c2a4e-1b7d-4c3e-9a1f"])
def test_a_cliente_id_that_is_not_a_uuid_is_dropped_as_a_hint_and_the_lookup_still_runs(pasos, recuperar, caplog,
                                                                                         cliente_id):
    # 3.3 verify advisory: cliente_id is a free form string; a non-UUID would make the lookup's
    # .eq("cliente_id", ...) fail in PostgREST and lose the whole format recognition.
    with caplog.at_level("WARNING"):
        resultado = agente.ejecutar(RUTA, drogueria_id="drog-1", cliente_id=cliente_id, client=CLIENTE_SUPABASE)

    recuperar.assert_called_once()
    assert recuperar.call_args.kwargs["cliente_id"] is None
    assert resultado.traza.formato_documento_id == "fmt-1"
    assert "no es un UUID" in caplog.text



# --- Task 3.4 (odd comparativas-3-4-capas-memoria T1): layers 4 and 5 and the used memory on the trace

from services.extraccion.comparativas_agente.memoria import EjemploRecuperado, LeccionRecuperada  # noqa: E402
from services.extraccion.comparativas_agente.modelos import LeccionUsada  # noqa: E402


def _leccion_mem(id_, nivel, instruccion="Rule.", version=1) -> LeccionRecuperada:
    return LeccionRecuperada(id=id_, version=version, nivel=nivel, instruccion=instruccion, contenido_hash=f"h-{id_}")


EJEMPLO_MEM = EjemploRecuperado(id="e1", fragmento_entrada="| 9 | GASA |", salida_esperada={"renglones": []},
                                version_reglas="V1")
# t1 alone exceeds the layer 4 cap: it never reaches the prompt, so it is not recorded as used (S2, S8).
MEMORIA_CON_CAPAS = MemoriaRecuperada(
    formato_id="fmt-1",
    lecciones=[_leccion_mem("f1", "formato", version=3), _leccion_mem("t1", "tipo", "x" * 4_000),
               _leccion_mem("c1", "cliente", version=2)],
    ejemplos=[EJEMPLO_MEM],
)


def _extraccion_con_memoria(capas=(1, 2, 4, 5)) -> ResultadoExtraccion:
    extraccion = _extraccion([_o()])
    return ResultadoExtraccion(resultados=extraccion.resultados, ofertas=extraccion.ofertas,
                               problemas=extraccion.problemas, capas=capas, version_prompt=extraccion.version_prompt)


def test_the_memory_goes_to_the_extraction_and_the_trace_records_what_was_used(pasos, recuperar):
    # S1, S8: the trace keeps id, version and nivel of the lessons in the prompt (cliente first) and the
    # example ids; the lesson that did not fit is not recorded.
    recuperar.return_value = MEMORIA_CON_CAPAS
    pasos.extraer.return_value = _extraccion_con_memoria()

    resultado = agente.ejecutar(RUTA, "instr", drogueria_id="drog-1", client=CLIENTE_SUPABASE)

    pasos.extraer.assert_called_once_with(BLOQUES, PERFIL, "instr", memoria=MEMORIA_CON_CAPAS)
    assert resultado.traza.lecciones == [LeccionUsada(id="c1", version=2, nivel="cliente"),
                                         LeccionUsada(id="f1", version=3, nivel="formato")]
    assert resultado.traza.ejemplos == ["e1"]
    assert resultado.traza.capas == [1, 2, 4, 5]
    guardada = json.loads(resultado.traza.model_dump_json())
    assert guardada["lecciones"] == [{"id": "c1", "version": 2, "nivel": "cliente"},
                                     {"id": "f1", "version": 3, "nivel": "formato"}]
    assert Traza.model_validate(guardada) == resultado.traza


def test_the_reprocess_rounds_get_the_same_memory(pasos, recuperar):
    # S5: every round's extraer_bloques call carries the memory.
    recuperar.return_value = MEMORIA_CON_CAPAS
    bloques = [_bloque_n(0, "1", "2", "3")]
    _documento(pasos, bloques, [_leido(bloques[0], "1")], _ronda(bloques, _leido(bloques[0], "1", "2", ronda=1)),
               _ronda(bloques, _leido(bloques[0], "1", "2", "3", ronda=2)))

    agente.ejecutar(RUTA, drogueria_id="drog-1", client=CLIENTE_SUPABASE)

    assert pasos.extraer.call_count == 3
    assert [llamada.kwargs["memoria"] for llamada in pasos.extraer.call_args_list] == [MEMORIA_CON_CAPAS] * 3


def test_the_vision_path_gets_only_the_lessons_and_records_no_examples(pasos, recuperar):
    # S6, S8: lessons are text instructions and go to vision; examples never do.
    recuperar.return_value = MEMORIA_CON_CAPAS
    pasos.analizar.return_value = ResultadoAnalisis(perfil=SUELTOS, huella="h-vision", senales=ANALISIS.senales)
    with patch.object(orq, "leer_presupuestos", return_value=_lectura_vision([_o(proveedor="Labelec")])) as leer:
        resultado = agente.ejecutar(Path("scan.pdf"), "instr", drogueria_id="drog-1", client=CLIENTE_SUPABASE)

    leer.assert_called_once()
    assert leer.call_args.args == (Path("scan.pdf"), SUELTOS, "instr")
    assert [l.id for l in leer.call_args.kwargs["lecciones"]] == ["c1", "f1"]
    assert resultado.traza.lecciones == [LeccionUsada(id="c1", version=2, nivel="cliente"),
                                         LeccionUsada(id="f1", version=3, nivel="formato")]
    assert resultado.traza.ejemplos == []
    assert resultado.traza.capas == []


@pytest.mark.parametrize("memoria", [None, MemoriaRecuperada(formato_id="fmt-1")])
def test_without_memory_the_trace_has_no_lessons_examples_nor_layers_4_and_5(pasos, recuperar, memoria):
    # S4, S8: both lists empty; the extraction gets no usable memory.
    recuperar.return_value = memoria

    resultado = agente.ejecutar(RUTA, drogueria_id="drog-1", client=CLIENTE_SUPABASE)

    pasos.extraer.assert_called_once_with(BLOQUES, PERFIL, None, memoria=memoria)
    assert (resultado.traza.lecciones, resultado.traza.ejemplos) == ([], [])
    assert not {4, 5} & set(resultado.traza.capas)


def test_the_vision_path_without_lessons_passes_none_and_records_none(pasos, recuperar):
    recuperar.return_value = MemoriaRecuperada(formato_id="fmt-1", ejemplos=[EJEMPLO_MEM])
    pasos.analizar.return_value = ResultadoAnalisis(perfil=SUELTOS, huella="h-vision", senales=ANALISIS.senales)
    with patch.object(orq, "leer_presupuestos", return_value=_lectura_vision([_o(proveedor="Labelec")])) as leer:
        resultado = agente.ejecutar(Path("scan.pdf"), drogueria_id="drog-1", client=CLIENTE_SUPABASE)

    assert list(leer.call_args.kwargs["lecciones"]) == []
    assert (resultado.traza.lecciones, resultado.traza.ejemplos) == ([], [])


# --- Task 3.7 T2 (odd comparativas-3-7-similitud S3, S4, S6): the similar format on the trace ------------------

from services.extraccion.comparativas_agente.modelos import FormatoSimilar  # noqa: E402

SIMILAR = FormatoSimilar(id="fmt-sim", similitud=0.91)
MEMORIA_SIMILAR = MemoriaRecuperada(
    lecciones=[_leccion_mem("c1", "cliente", version=2), _leccion_mem("s1", "similitud", version=4)],
    ejemplos=[EJEMPLO_MEM], formato_similar=SIMILAR,
)


@pytest.mark.parametrize("huella", ["abc123", None])
def test_the_trace_carries_the_similar_format_and_its_lessons_at_nivel_similitud(pasos, recuperar, huella):
    # S6: formato_documento_id stays the huella's (None: the similar format is not the document's).
    recuperar.return_value = MEMORIA_SIMILAR
    pasos.analizar.return_value = ResultadoAnalisis(perfil=PERFIL, huella=huella, senales=ANALISIS.senales)
    pasos.extraer.return_value = _extraccion_con_memoria()

    resultado = agente.ejecutar(RUTA, drogueria_id="drog-1", client=CLIENTE_SUPABASE)

    pasos.extraer.assert_called_once_with(BLOQUES, PERFIL, None, memoria=MEMORIA_SIMILAR)
    assert resultado.traza.formato_documento_id is None
    assert resultado.traza.formato_similar == SIMILAR
    assert resultado.traza.lecciones == [LeccionUsada(id="c1", version=2, nivel="cliente"),
                                         LeccionUsada(id="s1", version=4, nivel="similitud")]
    assert resultado.traza.ejemplos == ["e1"]
    guardada = json.loads(resultado.traza.model_dump_json())
    assert guardada["formato_similar"] == {"id": "fmt-sim", "similitud": 0.91}
    assert Traza.model_validate(guardada) == resultado.traza


def test_the_vision_path_trace_carries_the_similar_format(pasos, recuperar):
    recuperar.return_value = MEMORIA_SIMILAR
    pasos.analizar.return_value = ResultadoAnalisis(perfil=SUELTOS, huella=None, senales=ANALISIS.senales)
    with patch.object(orq, "leer_presupuestos", return_value=_lectura_vision([_o(proveedor="Labelec")])) as leer:
        resultado = agente.ejecutar(Path("scan.pdf"), drogueria_id="drog-1", client=CLIENTE_SUPABASE)

    assert [l.id for l in leer.call_args.kwargs["lecciones"]] == ["c1", "s1"]
    assert resultado.traza.formato_similar == SIMILAR
    assert resultado.traza.lecciones[-1] == LeccionUsada(id="s1", version=4, nivel="similitud")
    assert resultado.traza.ejemplos == []


def test_without_a_similar_format_the_trace_has_none_and_an_older_trace_loads():
    assert Traza(prompt_base="P", criterios="C").formato_similar is None
    assert Traza.model_validate({"prompt_base": "P", "criterios": "C"}).formato_similar is None


# --- Task 3.7 T3b (odd comparativas-3-7-similitud S7): the profile embedding travels on the trace -------------

VECTOR = [0.25, -0.5, 1.0]
MODELO = "gemini-embedding-2"


def _con_embedding(memoria: MemoriaRecuperada, vector=VECTOR, modelo=MODELO) -> MemoriaRecuperada:
    return MemoriaRecuperada(formato_id=memoria.formato_id, lecciones=memoria.lecciones, ejemplos=memoria.ejemplos,
                             formato_similar=memoria.formato_similar, embedding=vector, embedding_modelo=modelo)


@pytest.mark.parametrize("base", [MEMORIA_SIMILAR, MemoriaRecuperada()], ids=["similar-found", "below-threshold"])
def test_the_block_path_trace_carries_the_embedding_and_its_model(pasos, recuperar, base):
    recuperar.return_value = _con_embedding(base)
    pasos.analizar.return_value = ResultadoAnalisis(perfil=PERFIL, huella=None, senales=ANALISIS.senales)

    resultado = agente.ejecutar(RUTA, drogueria_id="drog-1", client=CLIENTE_SUPABASE)

    assert (resultado.traza.embedding, resultado.traza.embedding_modelo) == (VECTOR, MODELO)
    guardada = json.loads(resultado.traza.model_dump_json())
    assert (guardada["embedding"], guardada["embedding_modelo"]) == (VECTOR, MODELO)
    assert Traza.model_validate(guardada) == resultado.traza


@pytest.mark.parametrize("base", [MEMORIA_SIMILAR, MemoriaRecuperada()], ids=["similar-found", "below-threshold"])
def test_the_vision_path_trace_carries_the_embedding_and_its_model(pasos, recuperar, base):
    recuperar.return_value = _con_embedding(base)
    pasos.analizar.return_value = ResultadoAnalisis(perfil=SUELTOS, huella=None, senales=ANALISIS.senales)
    with patch.object(orq, "leer_presupuestos", return_value=_lectura_vision([_o(proveedor="Labelec")])):
        resultado = agente.ejecutar(Path("scan.pdf"), drogueria_id="drog-1", client=CLIENTE_SUPABASE)

    assert (resultado.traza.embedding, resultado.traza.embedding_modelo) == (VECTOR, MODELO)


@pytest.mark.parametrize("memoria", [MemoriaRecuperada(), MEMORIA, None],
                         ids=["embed-failed", "huella-found-format", "lookup-failed"])
@pytest.mark.parametrize("vision", [False, True])
def test_without_an_embedding_in_the_memory_the_trace_has_neither(pasos, recuperar, memoria, vision):
    recuperar.return_value = memoria
    if vision:
        pasos.analizar.return_value = ResultadoAnalisis(perfil=SUELTOS, huella="h", senales=ANALISIS.senales)
        with patch.object(orq, "leer_presupuestos", return_value=_lectura_vision([_o(proveedor="Labelec")])):
            resultado = agente.ejecutar(Path("scan.pdf"), drogueria_id="drog-1", client=CLIENTE_SUPABASE)
    else:
        resultado = agente.ejecutar(RUTA, drogueria_id="drog-1", client=CLIENTE_SUPABASE)

    assert (resultado.traza.embedding, resultado.traza.embedding_modelo) == (None, None)


@pytest.mark.parametrize("kwargs", [{}, {"drogueria_id": "drog-1"}, {"client": CLIENTE_SUPABASE}])
def test_without_drogueria_or_client_the_trace_has_no_embedding(pasos, recuperar, kwargs):
    recuperar.return_value = _con_embedding(MEMORIA_SIMILAR)

    resultado = agente.ejecutar(RUTA, **kwargs)

    recuperar.assert_not_called()
    assert (resultado.traza.embedding, resultado.traza.embedding_modelo) == (None, None)


def test_an_older_trace_without_the_embedding_keys_loads():
    viejo = Traza.model_validate({"prompt_base": "P", "criterios": "C", "formato_similar": None})

    assert (viejo.embedding, viejo.embedding_modelo) == (None, None)
    assert (Traza(prompt_base="P", criterios="C").embedding, Traza(prompt_base="P", criterios="C").embedding_modelo) \
        == (None, None)


def test_with_similarity_off_no_embedding_is_requested_and_on_it_is(pasos, recuperar):
    # odd comparativas-3-8-reconocimiento L5: the 3.8 measurement showed that the profile description does not
    # separate templates (27 of 29 lookups wrong at 0.85), so memoria.SIMILITUD_ACTIVA is off: recuperar gets no
    # embeber (no embedding call, no lookup). Turning it on passes the embedder again.
    assert memoria_mod.SIMILITUD_ACTIVA is False
    agente.ejecutar(RUTA, drogueria_id="drog-1", client=CLIENTE_SUPABASE)
    assert recuperar.call_args.kwargs["embeber"] is None

    with patch.object(memoria_mod, "SIMILITUD_ACTIVA", True):
        agente.ejecutar(RUTA, drogueria_id="drog-1", client=CLIENTE_SUPABASE)
    assert recuperar.call_args.kwargs["embeber"] is embeddings_mod.embeber_descripcion
