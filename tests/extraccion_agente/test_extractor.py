"""Block extractor and union (openspec comparativas-agente-formatos, task 1.10, design 3.5 and
3.8): one Gemini call per block with the response_schema of the layer 1 example, recursive split
on truncation, unextracted parts as problems, and the union across blocks.

Gemini is replaced with patch.object: no test calls the real service.
"""

import json
import logging
import re
import threading
from unittest.mock import MagicMock, patch

import pytest
from google.genai import types

import services.extraccion.comparativas_agente.extractor as ex
from services.extraccion.comparativas_agente.bloques import cortar_en_bloques
from services.extraccion.comparativas_agente.modelos import (
    Bloque,
    OfertaExtraida,
    PerfilEstructura,
    ResultadoBloque,
)
from services.extraccion.comparativas_agente.prompt_builder import EJEMPLO_SALIDA, TITULO_TEXTO
from services.extraccion.gemini_errors import GeminiTruncationError
from services.extraccion.parsers import Fragmento

PROVEEDORES = ["DROGUERIA ALFA S.A.", "Beta SRL", "", "9"]
ENCABEZADO = ["Renglon", "Descripcion", "ALFA", "BETA", "SIN NOMBRE", "9"]


def _perfil(proveedores=None, reinicia: bool = False) -> PerfilEstructura:
    return PerfilEstructura(
        layout="proveedores_en_columnas",
        patron_renglon=r"^\d+$",
        columnas={"renglon": "columna Renglon"},
        ubicacion_marca="columna propia",
        ubicacion_proveedor="encabezado de columna",
        proveedores=PROVEEDORES if proveedores is None else proveedores,
        no_cotiza=["NO COTIZA"],
        encabezados_repetidos=False,
        tablas_partidas_entre_paginas=False,
        numeracion_reinicia_por_seccion=reinicia,
        confianza=0.9,
    )


def _fila(*celdas: str) -> str:
    return "| " + " | ".join(celdas) + " |"


def _tabla(*numeros: int) -> str:
    lineas = [_fila(*ENCABEZADO), _fila(*["---"] * len(ENCABEZADO))]
    return "\n".join(lineas + [_fila(str(n), f"Producto {n}", "1,00", "2,00", "", "") for n in numeros])


def _bloque(indice: int = 0, *numeros: int, hoja=None, paginas=(1, 1)) -> Bloque:
    """A block cut by cortar_en_bloques, so dividir_bloque sees the real shape."""
    fragmento = Fragmento(paginas=None if hoja else paginas, hoja=hoja, texto="Titulo\n" + _tabla(*(numeros or (1,))))
    (bloque,) = cortar_en_bloques([fragmento], _perfil(), max_ofertas_por_bloque=10_000)
    return bloque.model_copy(update={"indice": indice})


def _respuesta(datos, finish_reason: str = "STOP") -> MagicMock:
    respuesta = MagicMock()
    respuesta.text = datos if isinstance(datos, str) else json.dumps(datos)
    respuesta.candidates = [MagicMock(finish_reason=finish_reason)]
    return respuesta


def _oferta(p=0, precio="12.50", marca="ELEA", **extra) -> dict:
    return {
        "p": p, "precio": precio, "marca": marca, "nota": "", "alt": False, "desestimada": False,
        "adjudicada": False, **extra,
    }


def _renglones_del_prompt(prompt: str) -> list[str]:
    """Renglon numbers in the BLOCK TEXT part of a prompt."""
    texto = prompt.split(TITULO_TEXTO, 1)[1]
    return re.findall(r"^\| (\d+) \| Producto", texto, flags=re.MULTILINE)


def _por_renglon(prompt: str) -> MagicMock:
    """A response with one ALFA offer per renglon of the block (price = renglon number)."""
    return _respuesta({"renglones": [
        {"renglon": n, "ofertas": [_oferta(0, f"{n},00")]} for n in _renglones_del_prompt(prompt)
    ]})


@pytest.fixture
def gemini():
    with patch.object(ex, "get_next_client", return_value=MagicMock()), \
         patch.object(ex, "generate_with_fallback") as gen, \
         patch("services.extraccion.gemini_errors.time.sleep"):
        yield gen


def _prompts(gemini) -> list[str]:
    return [llamada.args[1] for llamada in gemini.call_args_list]


# --- Schema and configs ----------------------------------------------------------------------


def _forma(schema: types.Schema):
    if schema.type == types.Type.OBJECT:
        return {clave: _forma(valor) for clave, valor in schema.properties.items()}
    if schema.type == types.Type.ARRAY:
        return [_forma(schema.items)]
    return schema.type


def _opcionales(schema: types.Schema, ruta: str = "") -> set[str]:
    """Paths of the object keys left out of required."""
    if schema.type == types.Type.OBJECT:
        fuera = {f"{ruta}{clave}" for clave in schema.properties if clave not in (schema.required or [])}
        for clave, valor in schema.properties.items():
            fuera |= _opcionales(valor, f"{ruta}{clave}.")
        return fuera
    if schema.type == types.Type.ARRAY:
        return _opcionales(schema.items, ruta)
    return set()


def _forma_ejemplo(valor):
    if isinstance(valor, dict):
        return {clave: _forma_ejemplo(v) for clave, v in valor.items()}
    if isinstance(valor, list):
        return [_forma_ejemplo(valor[0])]
    if isinstance(valor, bool):
        return types.Type.BOOLEAN
    if isinstance(valor, int):
        return types.Type.INTEGER
    return types.Type.STRING


def test_schema_matches_the_layer_1_example():
    forma = _forma_ejemplo(EJEMPLO_SALIDA)
    forma["renglones"][0]["ofertas"][0]["proveedor"] = types.Type.STRING   # task 1.25
    assert _forma(ex.RESPONSE_SCHEMA) == forma
    oferta = ex.RESPONSE_SCHEMA.properties["renglones"].items.properties["ofertas"].items.properties
    assert oferta["p"].type == types.Type.INTEGER
    assert oferta["alt"].type == oferta["desestimada"].type == oferta["adjudicada"].type == types.Type.BOOLEAN


def test_index_schema_lets_p_be_null_and_adds_an_optional_proveedor():
    # Task 1.25: an offer of a provider not in the list has no "p" and its name in "proveedor".
    oferta = ex.RESPONSE_SCHEMA.properties["renglones"].items.properties["ofertas"].items
    assert oferta.properties["p"].nullable is True
    assert oferta.properties["proveedor"].type == types.Type.STRING
    assert _opcionales(ex.RESPONSE_SCHEMA) == {"renglones.ofertas.p", "renglones.ofertas.proveedor"}
    # Every other key stays required and not nullable.
    assert all(not v.nullable for k, v in oferta.properties.items() if k != "p")


def test_configs_serialize_for_the_sdk():
    for config in (ex._JSON_CONFIG, ex._JSON_CONFIG_FALLBACK):
        types.GenerateContentConfig.model_validate(config.model_dump(mode="json", exclude_none=True))


def test_call_uses_schema_thinking_low_and_minimal_fallback(gemini):
    # Task 1.27: both models are Gemini 3, so neither gets thinking_budget=0 / temperature=0.
    gemini.return_value = _respuesta({"renglones": []})
    bloque = _bloque(0, 1)
    ex.extraer_bloques([bloque], _perfil(), instrucciones_cliente="Usar precio unitario")

    config = gemini.call_args.kwargs["config"]
    fallback = gemini.call_args.kwargs["fallback_config"]
    assert config.response_mime_type == fallback.response_mime_type == "application/json"
    assert config.response_schema is fallback.response_schema is ex.RESPONSE_SCHEMA
    assert config.max_output_tokens == fallback.max_output_tokens == 65_536
    assert config.temperature is None and fallback.temperature is None
    assert config.thinking_config.thinking_budget is None
    assert config.thinking_config.thinking_level == types.ThinkingLevel.LOW
    assert fallback.thinking_config.thinking_budget is None
    assert fallback.thinking_config.thinking_level == types.ThinkingLevel.MINIMAL
    # The whole input is the layered prompt of the block.
    prompt = gemini.call_args.args[1]
    assert prompt == ex.construir_prompt(_perfil(), bloque, "Usar precio unitario").texto


@pytest.mark.parametrize("proveedores", [None, []], ids=["indice", "abierto"])
def test_the_extractor_calls_gemini_3_8_flash_low_and_falls_back_to_3_flash_preview_minimal(proveedores):
    """Task 1.27: the agent's own models reach the client in both schema modes; the first call
    fails, the second is the fallback."""
    cliente = MagicMock()
    cliente.models.generate_content.side_effect = [Exception("503"), _respuesta({"renglones": []})]
    perfil = _perfil(proveedores=proveedores)
    with patch.object(ex, "get_next_client", return_value=cliente):
        ex.extraer_bloques([_bloque(0, 1)], perfil)

    primaria, respaldo = cliente.models.generate_content.call_args_list
    assert primaria.kwargs["model"] == "gemini-3.8-flash"
    assert primaria.kwargs["config"].thinking_config.thinking_level == types.ThinkingLevel.LOW
    assert respaldo.kwargs["model"] == "gemini-3-flash-preview"
    assert respaldo.kwargs["config"].thinking_config.thinking_level == types.ThinkingLevel.MINIMAL
    assert primaria.kwargs["config"].response_schema is respaldo.kwargs["config"].response_schema


# --- One block ---------------------------------------------------------------------------------


def test_offers_get_provider_names_from_the_profile(gemini, caplog):
    gemini.return_value = _respuesta({"renglones": [{"renglon": "1", "ofertas": [
        _oferta(0, "12,50", "ELEA", nota="Vto 4/27"),
        _oferta(1, "$1.234,56", "KLONAL", alt=True),
        _oferta(2, "3.00", "sin marca", desestimada=True, adjudicada=True),
        _oferta(3, " 4 ", ""),
        _oferta(4, "5"), _oferta(-1, "5"), _oferta(True, "5"), _oferta("0", "5"), _oferta(1.0, "5"),
    ]}]})

    with caplog.at_level(logging.WARNING, logger=ex.logger.name):
        resultado = ex.extraer_bloques([_bloque(0, 1)], _perfil())

    # The price stays as written (the post-process normalizes it, design 3.7).
    assert resultado.resultados[0].ofertas == [
        OfertaExtraida(renglon="1", proveedor="DROGUERIA ALFA S.A.", precio="12,50", marca="ELEA", nota="Vto 4/27"),
        OfertaExtraida(renglon="1", proveedor="Beta SRL", precio="$1.234,56", marca="KLONAL", alt=True),
        OfertaExtraida(
            renglon="1", proveedor="Proveedor 3", precio="3.00", marca="sin marca", desestimada=True, adjudicada=True,
        ),
        OfertaExtraida(renglon="1", proveedor="Proveedor 9", precio="4", marca=""),
    ]
    assert "5 ofertas con proveedor fuera de la lista" in caplog.text


@pytest.mark.parametrize("crudo, esperado", [
    ("12", "12"), ("Renglón 7", "7"), ("R12", "12"), ("3.1", "3.1"), (" 4 ", "4"), (5, "5"), (1.0, "1"),
])
def test_renglon_keeps_only_the_item_number(gemini, crudo, esperado):
    gemini.return_value = _respuesta({"renglones": [{"renglon": crudo, "ofertas": [_oferta()]}]})

    resultado = ex.extraer_bloques([_bloque(0, 1)], _perfil())

    assert [o.renglon for o in resultado.resultados[0].ofertas] == [esperado]


def test_offers_without_a_valid_price_are_dropped_and_counted(gemini, caplog):
    gemini.return_value = _respuesta({"renglones": [{"renglon": "1", "ofertas": [
        _oferta(0, "no cotiza"), _oferta(1, ""), _oferta(2, "abc"), _oferta(3, "7,5"),
        _oferta(0, "0"), _oferta(1, "NO COTIZA "), _oferta(2, "57*"),
    ]}]})

    with caplog.at_level(logging.WARNING, logger=ex.logger.name):
        resultado = ex.extraer_bloques([_bloque(0, 1)], _perfil())

    # CO-1: no price, price 0 or "no cotiza" is no offer. "57*" is one: its * reaches CO-6.
    assert [(o.proveedor, o.precio) for o in resultado.ofertas] == [("Proveedor 9", "7,5"), ("Proveedor 3", "57*")]
    assert "5 ofertas sin precio válido" in caplog.text
    assert resultado.problemas == []


def test_result_carries_layers_and_prompt_version(gemini):
    gemini.return_value = _respuesta({"renglones": []})

    resultado = ex.extraer_bloques([_bloque(0, 1)], _perfil(), instrucciones_cliente="Algo")

    assert resultado.capas == (1, 2, 3)
    assert resultado.version_prompt == "PROMPT_BASE_V1"
    # Task 2.1: a block the model answered with no renglones has an empty list, not None.
    assert resultado.resultados == [ResultadoBloque(bloque=0, renglones=[])]


# --- Truncation and failures -----------------------------------------------------------------


def test_truncation_splits_recursively_keeping_contexto_in_both_halves(gemini):
    def responder(cliente, prompt, **kwargs):
        if len(_renglones_del_prompt(prompt)) > 1:
            return _respuesta('{"renglones": [{"renglon": "1", "ofer', finish_reason="FinishReason.MAX_TOKENS")
        return _por_renglon(prompt)

    gemini.side_effect = responder
    bloque = _bloque(0, 1, 2, 3)

    resultado = ex.extraer_bloques([bloque], _perfil())

    assert [_renglones_del_prompt(p) for p in _prompts(gemini)] == [
        ["1", "2", "3"], ["1"], ["2", "3"], ["2"], ["3"]]
    assert all(bloque.contexto in p and "Titulo" in p and "DROGUERIA ALFA" in p for p in _prompts(gemini))
    assert [(o.renglon, o.precio) for o in resultado.ofertas] == [("1", "1,00"), ("2", "2,00"), ("3", "3,00")]
    assert resultado.problemas == []


def test_invalid_json_counts_as_truncation(gemini):
    def responder(cliente, prompt, **kwargs):
        if len(_renglones_del_prompt(prompt)) > 1:
            return _respuesta('{"renglones": [')
        return _por_renglon(prompt)

    gemini.side_effect = responder

    resultado = ex.extraer_bloques([_bloque(0, 1, 2)], _perfil())

    assert [o.renglon for o in resultado.ofertas] == ["1", "2"]


def test_a_one_renglon_part_still_truncated_keeps_its_siblings_and_is_a_problem(gemini):
    def responder(cliente, prompt, **kwargs):
        renglones = _renglones_del_prompt(prompt)
        if len(renglones) > 1 or renglones == ["2"]:
            return _respuesta("{", finish_reason="FinishReason.MAX_TOKENS")
        return _por_renglon(prompt)

    gemini.side_effect = responder

    resultado = ex.extraer_bloques([_bloque(3, 1, 2, 3)], _perfil())

    assert [o.renglon for o in resultado.ofertas] == ["1", "3"]
    (problema,) = resultado.problemas
    assert (problema.tipo, problema.severidad, problema.bloque, problema.renglon) == (
        "bloque_sin_extraer", "error", 3, "2")
    assert resultado.resultados[0].problemas == [problema]


def test_a_block_where_every_part_truncates_is_one_problem_without_offers(gemini):
    gemini.return_value = _respuesta("{", finish_reason="FinishReason.MAX_TOKENS")

    resultado = ex.extraer_bloques([_bloque(0, 1, 2)], _perfil())

    (bloque,) = resultado.resultados
    assert bloque.ofertas == []
    (problema,) = bloque.problemas
    assert (problema.tipo, problema.severidad, problema.bloque, problema.renglon) == (
        "bloque_sin_extraer", "error", 0, None)
    assert "renglones 1 a 2" in problema.detalle


def test_an_api_failure_is_a_problem_and_other_blocks_are_unaffected(gemini):
    def responder(cliente, prompt, **kwargs):
        if _renglones_del_prompt(prompt) == ["2"]:
            raise RuntimeError("servidor caido")
        return _por_renglon(prompt)

    gemini.side_effect = responder
    bloques = [_bloque(0, 1), _bloque(1, 2), _bloque(2, 3)]

    resultado = ex.extraer_bloques(bloques, _perfil())

    assert [r.bloque for r in resultado.resultados] == [0, 1, 2]
    assert resultado.resultados[1].ofertas == []
    (problema,) = resultado.problemas
    assert (problema.tipo, problema.bloque) == ("bloque_sin_extraer", 1)
    assert "servidor caido" in problema.detalle
    assert [o.renglon for o in resultado.ofertas] == ["1", "3"]
    assert [_renglones_del_prompt(p) for p in _prompts(gemini)].count(["2"]) == 4   # retried


@pytest.mark.parametrize("texto", [
    json.dumps([{"renglon": "1", "ofertas": []}]),
    json.dumps({"otra": []}),
    json.dumps({"renglones": "1"}),
    json.dumps({"renglones": ["1"]}),
    json.dumps({"renglones": [{"renglon": "1", "ofertas": "ninguna"}]}),
])
def test_a_bad_shape_is_not_retried_and_is_a_problem(gemini, texto):
    gemini.return_value = _respuesta(texto)

    resultado = ex.extraer_bloques([_bloque(0, 1, 2)], _perfil())

    assert gemini.call_count == 1
    (problema,) = resultado.problemas
    assert problema.tipo == "bloque_sin_extraer" and problema.bloque == 0
    assert resultado.ofertas == []


def test_blocks_keep_their_order_when_they_finish_out_of_order(gemini):
    ultimo_listo = threading.Event()

    def responder(cliente, prompt, **kwargs):
        renglones = _renglones_del_prompt(prompt)
        if renglones == ["1"]:
            assert ultimo_listo.wait(timeout=5)
        if renglones == ["3"]:
            ultimo_listo.set()
        return _por_renglon(prompt)

    gemini.side_effect = responder

    resultado = ex.extraer_bloques([_bloque(0, 1), _bloque(1, 2), _bloque(2, 3)], _perfil())

    assert [r.bloque for r in resultado.resultados] == [0, 1, 2]
    assert [o.renglon for o in resultado.ofertas] == ["1", "2", "3"]


def test_no_blocks_gives_an_empty_result(gemini):
    resultado = ex.extraer_bloques([], _perfil())

    assert (resultado.resultados, resultado.ofertas, resultado.problemas) == ([], [], [])
    gemini.assert_not_called()


def test_empty_renglones_are_numbered_by_position_across_blocks(gemini):
    respuestas = {
        "1": {"renglones": [
            {"renglon": "", "ofertas": [_oferta(0, "1")]},
            {"renglon": "Paracetamol 500 mg", "ofertas": []},      # nobody quotes: still a position
            {"renglon": "", "ofertas": [_oferta(1, "3")]},
        ]},
        "2": {"renglones": [{"renglon": "", "ofertas": [_oferta(0, "4"), _oferta(1, "5")]}]},
    }
    gemini.side_effect = lambda cliente, prompt, **kw: _respuesta(respuestas[_renglones_del_prompt(prompt)[0]])

    resultado = ex.extraer_bloques([_bloque(0, 1), _bloque(1, 2)], _perfil())

    assert [(o.renglon, o.precio) for o in resultado.ofertas] == [
        ("1", "1"), ("3", "3"), ("4", "4"), ("4", "5")]
    # Task 2.1: the validators see the numbers the model returned, before the positional numbering.
    assert [r.renglones for r in resultado.resultados] == [["", "", ""], [""]]


# --- Validator inputs (task 2.1) ----------------------------------------------------------------


def test_result_records_every_renglon_number_the_model_returned_also_without_offers(gemini):
    gemini.return_value = _respuesta({"renglones": [
        {"renglon": "R1", "ofertas": [_oferta(0, "1")]},
        {"renglon": "02", "ofertas": []},
        {"renglon": "Paracetamol", "ofertas": [_oferta(1, "3")]},
    ]})

    resultado = ex.extraer_bloques([_bloque(0, 1, 2, 3)], _perfil())

    (bloque,) = resultado.resultados
    assert bloque.renglones == ["1", "02", ""]
    assert [(o.renglon, o.precio) for o in bloque.ofertas] == [("1", "1"), ("3", "3")]
    assert bloque.precios_ilegibles == []


def test_unreadable_prices_are_kept_apart_and_still_dropped_from_the_offers(gemini, caplog):
    gemini.return_value = _respuesta({"renglones": [{"renglon": "1", "ofertas": [
        _oferta(0, "no cotiza"), _oferta(1, ""), _oferta(2, "abc", marca="KLONAL"), _oferta(3, "7,5"),
        _oferta(0, "0"), _oferta(1, "NO COTIZA "), _oferta(2, "57*"), _oferta(3, "s/n"),
    ]}]})

    with caplog.at_level(logging.WARNING, logger=ex.logger.name):
        resultado = ex.extraer_bloques([_bloque(0, 1, hoja="Precios")], _perfil())

    (bloque,) = resultado.resultados
    assert [(o.proveedor, o.precio) for o in resultado.ofertas] == [("Proveedor 9", "7,5"), ("Proveedor 3", "57*")]
    # No cotiza, empty and 0 are no offer, not an unreadable price.
    assert [(o.renglon, o.proveedor, o.precio, o.marca, o.hoja) for o in bloque.precios_ilegibles] == [
        ("1", "Proveedor 3", "abc", "KLONAL", "Precios"), ("1", "Proveedor 9", "s/n", "ELEA", "Precios")]
    assert "6 ofertas sin precio válido" in caplog.text
    assert resultado.problemas == []


def test_truncation_halves_join_their_renglones_and_unreadable_prices(gemini):
    def responder(cliente, prompt, **kwargs):
        renglones = _renglones_del_prompt(prompt)
        if len(renglones) > 1:
            return _respuesta("{", finish_reason="FinishReason.MAX_TOKENS")
        (n,) = renglones
        return _respuesta({"renglones": [{"renglon": n, "ofertas": [_oferta(0, f"{n},00"), _oferta(1, f"x{n}")]}]})

    gemini.side_effect = responder

    resultado = ex.extraer_bloques([_bloque(0, 1, 2, 3, hoja="Precios")], _perfil())

    (bloque,) = resultado.resultados
    assert bloque.renglones == ["1", "2", "3"]
    assert [(o.renglon, o.precio, o.hoja) for o in bloque.precios_ilegibles] == [
        ("1", "x1", "Precios"), ("2", "x2", "Precios"), ("3", "x3", "Precios")]
    assert [o.renglon for o in bloque.ofertas] == ["1", "2", "3"]


def test_a_block_without_any_extracted_part_has_no_result_renglones(gemini):
    gemini.return_value = _respuesta("{", finish_reason="FinishReason.MAX_TOKENS")

    resultado = ex.extraer_bloques([_bloque(0, 1, 2)], _perfil())

    (bloque,) = resultado.resultados
    assert (bloque.renglones, bloque.precios_ilegibles) == (None, [])


# --- Union -------------------------------------------------------------------------------------


def _o(renglon, proveedor, precio="1.00", marca="X") -> OfertaExtraida:
    return OfertaExtraida(renglon=renglon, proveedor=proveedor, precio=precio, marca=marca)


def _res(indice, *ofertas) -> ResultadoBloque:
    return ResultadoBloque(bloque=indice, ofertas=list(ofertas))


def test_union_normalizes_providers_to_the_profile_names():
    perfil = _perfil(proveedores=["Droguería Alfa S.A.", "BETA SRL"])
    resultados = [_res(0,
        _o("1", "drogueria  alfa"), _o("1", "DROGUERIA ALFA SA"), _o("2", "Beta S.R.L."),
        _o("2", "Gamma"), _o("3", " Droguería   Alfa S.A. "),
    )]

    ofertas = ex.unir_resultados(resultados, [_bloque(0)], perfil)

    assert [(o.renglon, o.proveedor) for o in ofertas] == [
        ("1", "Droguería Alfa S.A."), ("1", "Droguería Alfa S.A."), ("2", "BETA SRL"),
        ("2", "Gamma"), ("3", "Droguería Alfa S.A."),
    ]


def test_union_normalizes_the_renglon_key():
    resultados = [
        _res(0, _o("1", "Beta SRL", "1.00"), _o("01", "Beta SRL", "9.00")),
        _res(1, _o("1.0", "Beta SRL", "2.00"), _o(" 1 ", "DROGUERIA ALFA S.A.", "3.00"), _o("3.1", "Beta SRL")),
    ]

    ofertas = ex.unir_resultados(resultados, [_bloque(0), _bloque(1)], _perfil())

    assert [(o.renglon, o.proveedor, o.precio) for o in ofertas] == [
        ("1", "Beta SRL", "1.00"), ("1", "Beta SRL", "9.00"),
        ("1", "DROGUERIA ALFA S.A.", "3.00"), ("3.1", "Beta SRL", "1.00"),
    ]


def test_union_keeps_the_first_block_offer_for_the_same_renglon_and_provider():
    resultados = [
        _res(0, _o("5", "Beta SRL", "1.00"), _o("5", "Beta SRL", "1.50")),   # same block: both stay (CO-3)
        _res(1, _o("5", "beta s.r.l.", "2.00"), _o("6", "Beta SRL", "3.00")),
    ]

    ofertas = ex.unir_resultados(resultados, [_bloque(0), _bloque(1)], _perfil())

    assert [(o.renglon, o.precio) for o in ofertas] == [("5", "1.00"), ("5", "1.50"), ("6", "3.00")]


def test_union_orders_by_block_then_reading_order():
    resultados = [_res(1, _o("3", "Beta SRL")), _res(0, _o("2", "Beta SRL"), _o("1", "Beta SRL"))]

    ofertas = ex.unir_resultados(resultados, [_bloque(0), _bloque(1)], _perfil())

    assert [o.renglon for o in ofertas] == ["2", "1", "3"]


def test_union_with_restarting_numbering_keeps_each_sheet_apart():
    perfil = _perfil(reinicia=True)
    bloques = [_bloque(0, hoja="Seccion A"), _bloque(1, hoja="Seccion B")]
    resultados = [_res(0, _o("1", "Beta SRL", "1.00")), _res(1, _o("1", "Beta SRL", "2.00"))]

    # The output renglon carries the section ordinal, so the CSV does not merge the two "1".
    assert [(o.renglon, o.precio) for o in ex.unir_resultados(resultados, bloques, perfil)] == [
        ("1-1", "1.00"), ("2-1", "2.00")]
    assert [(o.renglon, o.precio) for o in ex.unir_resultados(resultados, bloques, _perfil())] == [("1", "1.00")]


def test_union_with_restarting_numbering_opens_a_section_when_a_number_repeats():
    perfil = _perfil(reinicia=True)
    bloques = [_bloque(0), _bloque(1)]
    resultados = [
        _res(0, _o("1", "Beta SRL", "1.00"), _o("2", "Beta SRL", "2.00"),
             _o("1", "Beta SRL", "3.00")),                                 # section B starts
        _res(1, _o("1", "Beta SRL", "4.00"), _o("2", "Beta SRL", "5.00")),  # 1 continues the open renglon
    ]

    ofertas = ex.unir_resultados(resultados, bloques, perfil)

    assert [(o.renglon, o.precio) for o in ofertas] == [
        ("1-1", "1.00"), ("1-2", "2.00"), ("2-1", "3.00"), ("2-2", "5.00")]


def test_union_with_restarting_numbering_labels_the_first_section_too():
    perfil = _perfil(reinicia=True)
    resultados = [_res(0, _o("01", "Beta SRL"), _o("3.1", "Beta SRL"), _o("1", "Beta SRL", "9.00"))]

    assert [o.renglon for o in ex.unir_resultados(resultados, [_bloque(0)], perfil)] == ["1-1", "1-3.1", "2-1"]


def test_union_with_restarting_numbering_but_a_single_section_keeps_plain_renglones():
    # Pliego 461-2026: the analyzer said numbering restarts, the document has one section.
    perfil = _perfil(reinicia=True)
    bloques = [_bloque(0, hoja="Hoja1"), _bloque(1, hoja="Hoja1")]
    resultados = [_res(0, _o("01", "Beta SRL"), _o("2", "Beta SRL")), _res(1, _o("3.1", "Beta SRL"))]

    assert [o.renglon for o in ex.unir_resultados(resultados, bloques, perfil)] == ["1", "2", "3.1"]


# --- Open provider (tasks 1.17 and 1.20) -------------------------------------------------------


def _perfil_layout(layout: str, proveedores) -> PerfilEstructura:
    return _perfil(proveedores=proveedores).model_copy(update={"layout": layout})


def _abierta(proveedor, precio="12.50", marca="ELEA", **extra) -> dict:
    oferta = _oferta(0, precio, marca, **extra)
    del oferta["p"]
    return {"proveedor": proveedor, **oferta}


def _schema_usado(gemini):
    return gemini.call_args.kwargs["config"].response_schema, gemini.call_args.kwargs["fallback_config"].response_schema


def test_open_schema_has_proveedor_as_a_string_instead_of_p():
    oferta = ex.RESPONSE_SCHEMA_ABIERTO.properties["renglones"].items.properties["ofertas"].items
    assert oferta.properties["proveedor"].type == types.Type.STRING
    assert "p" not in oferta.properties
    assert _forma(ex.RESPONSE_SCHEMA_ABIERTO) == _forma_ejemplo(ex.EJEMPLO_SALIDA_ABIERTO)
    assert _opcionales(ex.RESPONSE_SCHEMA_ABIERTO) == set()   # unchanged by task 1.25
    assert not any(v.nullable for v in oferta.properties.values())
    for config in (ex._JSON_CONFIG_ABIERTO, ex._JSON_CONFIG_FALLBACK_ABIERTO):
        assert config.response_schema is ex.RESPONSE_SCHEMA_ABIERTO
        types.GenerateContentConfig.model_validate(config.model_dump(mode="json", exclude_none=True))


@pytest.mark.parametrize("proveedores", [[], ["9", "5455"], ["9", ""]])
def test_row_layout_without_names_keeps_offers_with_the_provider_as_written(gemini, caplog, proveedores):
    # nov_26: vendor codes in the row, 0 providers in the profile (1085 offers dropped before 1.17);
    # a list of codes only is open too (1.20).
    gemini.return_value = _respuesta({"renglones": [{"renglon": "1", "ofertas": [
        _abierta("9", "12,50"), _abierta(" 5455 ", "13,00"), _abierta("Drogueria Alfa SA", "14,00"),
        _abierta("Gamma", "no cotiza"),
    ]}]})

    with caplog.at_level(logging.WARNING, logger=ex.logger.name):
        resultado = ex.extraer_bloques([_bloque(0, 1)], _perfil_layout("proveedores_en_filas", proveedores))

    assert [(o.renglon, o.proveedor, o.precio) for o in resultado.ofertas] == [
        ("1", "Proveedor 9", "12,50"), ("1", "Proveedor 5455", "13,00"), ("1", "Drogueria Alfa SA", "14,00")]
    assert "fuera de la lista" not in caplog.text
    assert "1 ofertas sin precio válido" in caplog.text
    assert _schema_usado(gemini) == (ex.RESPONSE_SCHEMA_ABIERTO, ex.RESPONSE_SCHEMA_ABIERTO)
    assert "PROVIDER MODE: open. Do not use" in gemini.call_args.args[1]


def test_offers_without_a_provider_are_numbered_within_each_renglon(gemini):
    gemini.return_value = _respuesta({"renglones": [
        {"renglon": "1", "ofertas": [
            _abierta("", "1"), _abierta("9", "2"), _abierta(None, "3"), _abierta("", "no cotiza"),
            _abierta("Sin proveedor", "4"),
        ]},
        {"renglon": "2", "ofertas": [_abierta("  ", "5")]},
    ]})

    resultado = ex.extraer_bloques([_bloque(0, 1, 2)], _perfil_layout("proveedores_en_filas", []))

    assert [(o.renglon, o.proveedor, o.precio) for o in resultado.ofertas] == [
        ("1", "Sin proveedor 1", "1"), ("1", "Proveedor 9", "2"), ("1", "Sin proveedor 2", "3"),
        ("1", "Sin proveedor 3", "4"), ("2", "Sin proveedor 1", "5")]


def test_empty_provider_list_with_a_columns_layout_is_open_too(gemini, caplog):
    gemini.return_value = _respuesta({"renglones": [{"renglon": "1", "ofertas": [
        _abierta("DROGUERIA DELTA", "1"), _abierta("", "2"),
    ]}]})

    with caplog.at_level(logging.WARNING, logger=ex.logger.name):
        resultado = ex.extraer_bloques([_bloque(0, 1)], _perfil_layout("proveedores_en_columnas", []))

    assert [(o.proveedor, o.precio) for o in resultado.ofertas] == [("DROGUERIA DELTA", "1"), ("Sin proveedor 1", "2")]
    assert "fuera de la lista" not in caplog.text
    assert _schema_usado(gemini) == (ex.RESPONSE_SCHEMA_ABIERTO, ex.RESPONSE_SCHEMA_ABIERTO)


@pytest.mark.parametrize("layout", ["proveedores_en_columnas", "bloque_por_proveedor", "mixto", "proveedores_en_filas"])
def test_a_list_with_names_keeps_the_index_and_drops_out_of_list(gemini, caplog, layout):
    # Rows too (CP 30-26, 1.20): open mode wrote "2982 PROVIMED LA PLATA SRL", not the listed name.
    gemini.return_value = _respuesta({"renglones": [{"renglon": "1", "ofertas": [
        _oferta(2, "1"), {**_oferta(9, "2"), "proveedor": "Gamma"}, {**_abierta("Gamma", "3")},
        _oferta(9, "4"), _oferta(None, "5"),
    ]}]})

    with caplog.at_level(logging.WARNING, logger=ex.logger.name):
        resultado = ex.extraer_bloques([_bloque(0, 1)], _perfil_layout(layout, PROVEEDORES))

    # The unnamed column keeps "Proveedor N" by position (0.6); a provider written instead of a
    # valid "p" is read (1.25); without one the offer is out of the list.
    assert [(o.proveedor, o.precio) for o in resultado.ofertas] == [
        ("Proveedor 3", "1"), ("Gamma", "2"), ("Gamma", "3")]
    assert "2 ofertas con proveedor fuera de la lista" in caplog.text
    assert _schema_usado(gemini) == (ex.RESPONSE_SCHEMA, ex.RESPONSE_SCHEMA)
    assert "PROVIDER MODE: open. Do not use" not in gemini.call_args.args[1]
    assert 'PROVIDERS (use the number as "p"):\n0: DROGUERIA ALFA S.A.\n1: Beta SRL\n' in gemini.call_args.args[1]


def test_union_in_open_mode_numbers_unnamed_offers_across_blocks_without_collapsing():
    perfil = _perfil_layout("proveedores_en_filas", [])
    resultados = [
        _res(0, _o("1", "Sin proveedor 1", "1.00"), _o("1", "Sin proveedor 2", "2.00"), _o("1", "Proveedor 9")),
        _res(1, _o("1", "Sin proveedor 1", "3.00"), _o("1", "Proveedor 9", "4.00"), _o("2", "Sin proveedor 1", "5.00")),
    ]

    ofertas = ex.unir_resultados(resultados, [_bloque(0), _bloque(1)], perfil)

    # The first block still wins for a named provider; unnamed offers are never the same provider.
    assert [(o.renglon, o.proveedor, o.precio) for o in ofertas] == [
        ("1", "Sin proveedor 1", "1.00"), ("1", "Sin proveedor 2", "2.00"), ("1", "Proveedor 9", "1.00"),
        ("1", "Sin proveedor 3", "3.00"), ("2", "Sin proveedor 1", "5.00")]


@pytest.mark.parametrize("crudo, nombre", [
    ("2982 PROVIMED LA PLATA SRL", "PROVIMED LA PLATA SRL"),   # CP 30-26: vendor code before the name
    ("50096 BIASUCCI SRL", "BIASUCCI SRL"),
    ("3M ARGENTINA", "3M ARGENTINA"),
    ("9 DE JULIO SRL", "9 DE JULIO SRL"),
    ("5455", "Proveedor 5455"),
])
def test_provider_name_drops_a_leading_vendor_code(crudo, nombre):
    assert ex._nombre_de_proveedor(crudo, 0) == nombre


@pytest.mark.parametrize("crudo", [None, "", "  ", "sin proveedor", "Sin Proveedor", "12206"])
def test_generated_provider_names_are_recognized(crudo):
    """Task 2.8 S5: the validators skip exactly the names _nombre_de_proveedor generates."""
    assert ex.es_proveedor_generado(ex._nombre_de_proveedor(crudo, 2))


@pytest.mark.parametrize("nombre", ["PROVIMED LA PLATA SRL", "Proveedor Delta", "proveedor 3", "Proveedor 3 SRL",
                                    "Proveedor ", "Proveedor 3a", ""])
def test_written_provider_names_are_not_generated(nombre):
    assert not ex.es_proveedor_generado(nombre)


# --- Provider out of the list in the index mode (task 1.25) ------------------------------------


def _sin_p(proveedor=None, precio="12.50", p="falta") -> dict:
    """An index-mode offer with "p" missing (default), null or out of range, maybe with "proveedor"."""
    oferta = _oferta(0, precio)
    if p == "falta":
        del oferta["p"]
    else:
        oferta["p"] = p
    return oferta if proveedor is None else {**oferta, "proveedor": proveedor}


@pytest.mark.parametrize("p", ["falta", None, 4, -1, True, "0", 1.0])
def test_index_mode_keeps_an_unlisted_provider_written_in_proveedor(gemini, caplog, p):
    # Faltas Ocasa: each table has its own providers in its header; the profile lists 5 of 18.
    gemini.return_value = _respuesta({"renglones": [{"renglon": "1", "ofertas": [
        _sin_p("DROGUERIA DELTA", "1", p=p),
        _sin_p("2982 PROVIMED LA PLATA SRL", "2", p=p),   # vendor code dropped (1.23)
        _sin_p(" 5455 ", "3", p=p),                        # a code -> "Proveedor <code>" (1.17)
        _sin_p("Gamma", "no cotiza", p=p),                 # still no offer (CO-1)
    ]}]})

    with caplog.at_level(logging.WARNING, logger=ex.logger.name):
        resultado = ex.extraer_bloques([_bloque(0, 1)], _perfil())

    assert [(o.renglon, o.proveedor, o.precio) for o in resultado.ofertas] == [
        ("1", "DROGUERIA DELTA", "1"), ("1", "PROVIMED LA PLATA SRL", "2"), ("1", "Proveedor 5455", "3")]
    assert "fuera de la lista" not in caplog.text
    assert "1 ofertas sin precio válido" in caplog.text
    assert _schema_usado(gemini) == (ex.RESPONSE_SCHEMA, ex.RESPONSE_SCHEMA)


def test_index_mode_ignores_proveedor_when_p_is_valid(gemini):
    gemini.return_value = _respuesta({"renglones": [{"renglon": "1", "ofertas": [
        {**_oferta(1, "1"), "proveedor": "DROGUERIA DELTA"}, {**_oferta(0, "2"), "proveedor": ""},
        {**_oferta(2, "3"), "proveedor": None},
    ]}]})

    resultado = ex.extraer_bloques([_bloque(0, 1)], _perfil())

    assert [(o.proveedor, o.precio) for o in resultado.ofertas] == [
        ("Beta SRL", "1"), ("DROGUERIA ALFA S.A.", "2"), ("Proveedor 3", "3")]


@pytest.mark.parametrize("proveedor", ["falta", None, "", "   ", "Sin proveedor"])
def test_index_mode_without_a_valid_p_nor_a_written_provider_is_out_of_the_list(gemini, caplog, proveedor):
    escrito = {} if proveedor == "falta" else {"proveedor": proveedor}
    gemini.return_value = _respuesta({"renglones": [{"renglon": "1", "ofertas": [
        {**_sin_p(p="falta"), **escrito}, {**_sin_p(p=None), **escrito}, {**_sin_p(p=9), **escrito},
        _oferta(0, "4"),
    ]}]})

    with caplog.at_level(logging.WARNING, logger=ex.logger.name):
        resultado = ex.extraer_bloques([_bloque(0, 1)], _perfil())

    assert [(o.proveedor, o.precio) for o in resultado.ofertas] == [("DROGUERIA ALFA S.A.", "4")]
    assert "3 ofertas con proveedor fuera de la lista" in caplog.text


def test_a_written_provider_goes_through_the_union_like_any_other_name(gemini):
    respuestas = {
        "1": {"renglones": [{"renglon": "1", "ofertas": [
            _oferta(1, "1.00"), _sin_p("Delta S.A.", "2.00", p=None), _sin_p("beta s.r.l.", "3.00", p=None),
        ]}]},
        "2": {"renglones": [{"renglon": "1", "ofertas": [
            _sin_p("DELTA", "4.00", p=None), _sin_p("Epsilon", "5.00"), _sin_p("BETA SRL", "6.00"),
        ]}]},
    }
    gemini.side_effect = lambda cliente, prompt, **kw: _respuesta(respuestas[_renglones_del_prompt(prompt)[0]])

    resultado = ex.extraer_bloques([_bloque(0, 1), _bloque(1, 2)], _perfil())

    # Listed names are canonical; the first block wins for the same renglon and provider.
    assert [(o.renglon, o.proveedor, o.precio) for o in resultado.ofertas] == [
        ("1", "Beta SRL", "1.00"), ("1", "Delta S.A.", "2.00"), ("1", "Beta SRL", "3.00"),
        ("1", "Epsilon", "5.00")]


# --- Provider names of a sheet come from that sheet (task 1.32) --------------------------------

# PEDIDO 2099: the comparison sheet has blank provider headers; another sheet names them.
NOMBRES_OTRA_HOJA = ["BOSCH", "MILENIUM", "Mécánica Sur"]


def _hoja(nombre: str, encabezado: list[str], *filas: list[str]) -> Fragmento:
    lineas = [_fila(*encabezado), _fila(*["---"] * len(encabezado)), *(_fila(*f) for f in filas)]
    return Fragmento(paginas=None, hoja=nombre, texto="\n".join(lineas))


def _sin_nombres_y_con_nombres() -> list[Fragmento]:
    return [
        _hoja("Hoja2", ["Renglon", "Descripcion", "", "", ""], ["1", "Tornillo", "10,00", "20,00", "3655,00"]),
        _hoja("Hoja1", ["Item", "Producto", "Bosch", "MILENIUM", "MECANICA SUR"], ["1", "Taladro", "5,00", "6,00", "7,00"]),
    ]


def _segun_hoja(cliente, prompt, **kw) -> MagicMock:
    p, precio = (2, "3655,00") if "Tornillo" in prompt else (1, "6,00")
    return _respuesta({"renglones": [{"renglon": "1", "ofertas": [_oferta(p, precio)]}]})


def test_a_sheet_without_provider_names_takes_none_from_another_sheet(gemini):
    gemini.side_effect = _segun_hoja
    perfil = _perfil(proveedores=NOMBRES_OTRA_HOJA)
    bloques = cortar_en_bloques(_sin_nombres_y_con_nombres(), perfil)

    resultado = ex.extraer_bloques(bloques, perfil)

    (prompt_hoja2,) = [p for p in _prompts(gemini) if "Tornillo" in p]
    assert not any(nombre in prompt_hoja2 for nombre in NOMBRES_OTRA_HOJA)
    assert "2: (no name, position 3)" in prompt_hoja2
    # The unnamed column stays "Proveedor N" by position (task 1.17), never the other sheet's name.
    assert [(o.renglon, o.proveedor, o.precio) for o in resultado.resultados[0].ofertas] == [
        ("1", "Proveedor 3", "3655,00")]


def test_a_sheet_with_its_provider_names_keeps_them(gemini):
    gemini.side_effect = _segun_hoja
    perfil = _perfil(proveedores=NOMBRES_OTRA_HOJA)
    bloques = cortar_en_bloques(_sin_nombres_y_con_nombres(), perfil)

    resultado = ex.extraer_bloques(bloques, perfil)

    # Case and accents do not matter ("Mécánica Sur" is the sheet's "MECANICA SUR").
    (prompt_hoja1,) = [p for p in _prompts(gemini) if "Taladro" in p]
    assert "0: BOSCH\n1: MILENIUM\n2: Mécánica Sur" in prompt_hoja1
    assert "Proveedores: BOSCH; MILENIUM; Mécánica Sur" in bloques[1].contexto
    assert [(o.proveedor, o.precio) for o in resultado.resultados[1].ofertas] == [("MILENIUM", "6,00")]


def test_pdf_pages_keep_the_names_of_the_first_page(gemini):
    gemini.return_value = _respuesta({"renglones": [{"renglon": "1", "ofertas": [_oferta(1, "6,00")]}]})
    perfil = _perfil(proveedores=NOMBRES_OTRA_HOJA)
    pagina1 = Fragmento(paginas=(1, 1), hoja=None, texto="\n".join([
        _fila("Renglon", "Descripcion", "BOSCH", "MILENIUM", "MECANICA SUR"), _fila(*["---"] * 5),
        _fila("1", "Taladro", "5,00", "6,00", "7,00")]))
    pagina2 = Fragmento(paginas=(2, 2), hoja=None, texto="\n".join([
        _fila("Renglon", "Descripcion", "", "", ""), _fila(*["---"] * 5),
        _fila("2", "Tornillo", "10,00", "20,00", "30,00")]))
    bloques = cortar_en_bloques([pagina1, pagina2], perfil, max_ofertas_por_bloque=3)

    resultado = ex.extraer_bloques(bloques, perfil)

    assert len(bloques) == 2
    assert all("0: BOSCH\n1: MILENIUM\n2: Mécánica Sur" in p for p in _prompts(gemini))
    assert [o.proveedor for r in resultado.resultados for o in r.ofertas] == ["MILENIUM", "MILENIUM"]


def test_a_name_found_in_no_sheet_is_kept_and_a_single_sheet_is_never_filtered():
    perfil = _perfil(proveedores=[*NOMBRES_OTRA_HOJA, "Drogueria Delta"])
    hoja2, hoja1 = _sin_nombres_y_con_nombres()

    bloques = cortar_en_bloques([hoja2, hoja1], perfil)

    assert bloques[0].proveedores == ["", "", "", "Drogueria Delta"]
    assert bloques[1].proveedores is None
    assert cortar_en_bloques([hoja2], perfil)[0].proveedores is None


# --- A sheet left without names counts its own provider columns (task 1.33d) -------------------

# PEDIDO 2099 Hoja2: blank provider headers, a unit price and a total (cantidad x unit) per provider.
def _hoja_con_totales() -> Fragmento:
    return _hoja(
        "Hoja2", ["Nº", "CANT.", "ITEMS", *[""] * 10],
        ["1", "20", "Algodon x 500 grs", "3655", "73100", "", "", "4067", "81340", "4096.82", "81936.4",
         "3146", "62920"],
        ["2", "100", "Adrenalina ampollas", "680", "68000", "433.2", "43320", "345", "34500", "", "",
         "497.9", "49790"],
        ["3", "25", "Agujas 25x8", "2575", "64375", "1838.25", "45956.2", "", "", "21.16", "529", "", ""],
    )


def _hoja_con_nombres() -> Fragmento:
    return _hoja("Hoja1", ["Item", "Producto", "Bosch", "MILENIUM", "MECANICA SUR"],
                 ["1", "Taladro", "5,00", "6,00", "7,00"])


def test_a_sheet_left_without_names_counts_its_own_provider_columns(gemini):
    def responder(cliente, prompt, **kw):
        p, precio = (4, "3146") if "Algodon" in prompt else (1, "6,00")
        return _respuesta({"renglones": [{"renglon": "1", "ofertas": [_oferta(p, precio)]}]})

    gemini.side_effect = responder
    perfil = _perfil(proveedores=NOMBRES_OTRA_HOJA)
    bloques = cortar_en_bloques([_hoja_con_totales(), _hoja_con_nombres()], perfil)

    resultado = ex.extraer_bloques(bloques, perfil)

    # 10 amount columns after the description, 5 of them totals: 5 providers, not the profile's 3.
    assert bloques[0].proveedores == [""] * 5
    (prompt_hoja2,) = [p for p in _prompts(gemini) if "Algodon" in p]
    assert "4: (no name, position 5)" in prompt_hoja2
    assert [(o.renglon, o.proveedor, o.precio) for o in resultado.resultados[0].ofertas] == [
        ("1", "Proveedor 5", "3146")]
    # The named sheet keeps the profile's list.
    assert bloques[1].proveedores is None


def test_a_sheet_with_one_amount_per_provider_counts_every_amount_column():
    hoja2 = _hoja("Hoja2", ["Renglon", "Descripcion", "", "", "", ""],
                  ["1", "Tornillo", "10,00", "20,00", "3655,00", ""],
                  ["2", "Tuerca", "1.234,50", "", "5,00", "7,50"])

    bloques = cortar_en_bloques([hoja2, _hoja_con_nombres()], _perfil(proveedores=NOMBRES_OTRA_HOJA))

    assert bloques[0].proveedores == [""] * 4


def test_the_block_size_of_a_sheet_follows_its_own_provider_count():
    perfil = _perfil(proveedores=NOMBRES_OTRA_HOJA)

    bloques = cortar_en_bloques([_hoja_con_totales(), _hoja_con_nombres()], perfil, max_ofertas_por_bloque=8)

    # Up to 5 offers per renglon in Hoja2 (not 3): renglones 1 and 2 no longer fit one block of 8.
    assert [(b.hoja, b.renglon_desde, b.renglon_hasta) for b in bloques] == [
        ("Hoja2", "1", "1"), ("Hoja2", "2", "2"), ("Hoja2", "3", "3"), ("Hoja1", "1", "1")]


def test_every_offer_carries_the_sheet_of_its_block_also_after_a_split(gemini):
    def responder(cliente, prompt, **kw):
        if len(_renglones_del_prompt(prompt)) > 1:
            return _respuesta("{", finish_reason="FinishReason.MAX_TOKENS")
        return _por_renglon(prompt)

    gemini.side_effect = responder

    resultado = ex.extraer_bloques([_bloque(0, 1, 2, hoja="Hoja2"), _bloque(1, 3)], _perfil())

    assert gemini.call_count == 4   # the sheet block truncated and was split in halves
    assert [(o.renglon, o.hoja) for o in resultado.ofertas] == [("1", "Hoja2"), ("2", "Hoja2"), ("3", None)]
    assert [o.hoja for r in resultado.resultados for o in r.ofertas] == ["Hoja2", "Hoja2", None]


# --- Reprocess (task 2.3, odd/tasks/comparativas-2-3-reproceso.md S4, S5) ------------------------

from services.extraccion.comparativas_agente.modelos import Problema  # noqa: E402
from services.extraccion.comparativas_agente.prompt_builder import construir_prompt  # noqa: E402

FALTA_2 = Problema(tipo="cobertura", severidad="error", bloque=1, renglon="2",
                   detalle="Falta el renglón 2 del bloque 1 en el resultado")


def test_without_problems_the_request_text_is_the_first_pass_prompt(gemini):
    gemini.side_effect = lambda cliente, prompt, **kw: _por_renglon(prompt)
    bloques = [_bloque(0, 1), _bloque(1, 2)]

    resultado = ex.extraer_bloques(bloques, _perfil(), "Algo")

    assert sorted(_prompts(gemini)) == sorted(construir_prompt(_perfil(), b, "Algo").texto for b in bloques)
    assert [r.ronda for r in resultado.resultados] == [0, 0]


def test_a_re_extraction_sends_each_blocks_problems_in_layer_6_and_sets_the_round(gemini):
    gemini.side_effect = lambda cliente, prompt, **kw: _por_renglon(prompt)
    bloque = _bloque(1, 2)

    resultado = ex.extraer_bloques([bloque], _perfil(), None, problemas={1: [FALTA_2]}, ronda=1)

    (prompt,) = _prompts(gemini)
    assert prompt == construir_prompt(_perfil(), bloque, None, [FALTA_2]).texto
    assert "- Previous attempt, cobertura (error), renglon 2: Falta el renglón 2" in prompt
    assert resultado.capas == (1, 2, 6)
    assert [(r.bloque, r.ronda) for r in resultado.resultados] == [(1, 1)]
    assert [o.renglon for o in resultado.ofertas] == ["2"]


def test_a_truncated_re_extraction_keeps_the_problems_in_both_halves(gemini):
    def responder(cliente, prompt, **kwargs):
        if len(_renglones_del_prompt(prompt)) > 1:
            return _respuesta('{"renglones": [', finish_reason="FinishReason.MAX_TOKENS")
        return _por_renglon(prompt)

    gemini.side_effect = responder

    ex.extraer_bloques([_bloque(1, 2, 3)], _perfil(), None, problemas={1: [FALTA_2]}, ronda=2)

    assert len(_prompts(gemini)) == 3
    assert all("Previous attempt, cobertura (error), renglon 2" in p for p in _prompts(gemini))


def test_a_re_extracted_block_numbers_its_empty_renglones_from_its_document_position(gemini):
    gemini.return_value = _respuesta({"renglones": [{"renglon": "", "ofertas": [_oferta(0, "4")]}]})

    resultado = ex.extraer_bloques([_bloque(1, 2)], _perfil(), None, problemas={1: [FALTA_2]}, ronda=1,
                                   posiciones={1: 3})

    assert [o.renglon for o in resultado.ofertas] == ["4"]
    assert [r.renglones for r in resultado.resultados] == [[""]]


# --- Task 3.4 (odd comparativas-3-4-capas-memoria T1): the format memory in every block prompt ----

from services.extraccion.comparativas_agente.memoria import (  # noqa: E402
    EjemploRecuperado,
    LeccionRecuperada,
    MemoriaRecuperada,
)

MEMORIA = MemoriaRecuperada(
    formato_id="fmt-1",
    lecciones=[LeccionRecuperada(id="l1", version=2, nivel="formato", instruccion="Read the brand after the price.",
                                 contenido_hash="h1")],
    ejemplos=[EjemploRecuperado(id="e1", fragmento_entrada="| 9 | GASA | 3,00 |",
                                salida_esperada={"renglones": []}, version_reglas="V1")],
)


def test_the_memory_reaches_every_block_prompt(gemini):
    # S1: layers 4 and 5 in each block's request.
    gemini.side_effect = lambda cliente, prompt, **kw: _por_renglon(prompt)
    bloques = [_bloque(0, 1), _bloque(1, 2)]

    resultado = ex.extraer_bloques(bloques, _perfil(), "Algo", memoria=MEMORIA)

    assert sorted(_prompts(gemini)) == sorted(
        construir_prompt(_perfil(), b, "Algo", memoria=MEMORIA).texto for b in bloques)
    assert resultado.capas == (1, 2, 3, 4, 5)
    assert [o.renglon for o in resultado.ofertas] == ["1", "2"]


def test_the_memory_reaches_both_halves_of_a_truncated_block(gemini):
    def responder(cliente, prompt, **kwargs):
        if len(_renglones_del_prompt(prompt)) > 1:
            return _respuesta('{"renglones": [', finish_reason="FinishReason.MAX_TOKENS")
        return _por_renglon(prompt)

    gemini.side_effect = responder

    resultado = ex.extraer_bloques([_bloque(0, 1, 2)], _perfil(), None, memoria=MEMORIA)

    assert len(_prompts(gemini)) == 3
    assert all("- [format] Read the brand after the price." in p and "| 9 | GASA | 3,00 |" in p
               for p in _prompts(gemini))
    assert [o.renglon for o in resultado.ofertas] == ["1", "2"]


def test_a_re_extraction_uses_the_same_memory_layers_as_the_first_pass(gemini):
    # S5: the reprocessing rounds keep layers 4 and 5 next to the problems of layer 6.
    gemini.side_effect = lambda cliente, prompt, **kw: _por_renglon(prompt)
    bloque = _bloque(1, 2)

    resultado = ex.extraer_bloques([bloque], _perfil(), None, problemas={1: [FALTA_2]}, ronda=1, memoria=MEMORIA)

    (prompt,) = _prompts(gemini)
    assert prompt == construir_prompt(_perfil(), bloque, None, [FALTA_2], memoria=MEMORIA).texto
    assert resultado.capas == (1, 2, 4, 5, 6)


def test_without_memory_the_block_prompts_are_byte_identical(gemini):
    # S4: an empty memory changes no request.
    gemini.side_effect = lambda cliente, prompt, **kw: _por_renglon(prompt)
    bloques = [_bloque(0, 1), _bloque(1, 2)]

    ex.extraer_bloques(bloques, _perfil(), "Algo", memoria=MemoriaRecuperada(formato_id="fmt-1"))

    assert sorted(_prompts(gemini)) == sorted(construir_prompt(_perfil(), b, "Algo").texto for b in bloques)
