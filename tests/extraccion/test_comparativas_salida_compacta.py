"""Compact model output for comparativas (task 0.6): providers by index, only the ones
that quote, response_schema, temperature=0 and an explicit thinking budget. The compact
response is expanded back to the internal shape right after each Gemini call."""

import json
import logging
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import services.extraccion.robot_comparativas as rc


def _respuesta(datos: dict) -> MagicMock:
    respuesta = MagicMock()
    respuesta.text = json.dumps(datos)
    respuesta.candidates = []
    return respuesta


@pytest.fixture
def gemini():
    with patch.object(rc, "get_next_client", return_value=MagicMock()), \
         patch.object(rc, "generate_with_fallback") as gen:
        yield gen


def test_respuesta_compacta_se_expande_al_formato_interno(gemini):
    gemini.return_value = _respuesta({
        "proveedores": ["Farmex", "Droguería Sur", "Kellerhoff"],
        "renglones": [
            {"renglon": "12", "ofertas": [
                {"p": 0, "precio": "12.50", "marca": "ELEA"},
                {"p": 2, "precio": "11.00", "marca": "sin marca"},
            ]},
            {"renglon": "13", "ofertas": [{"p": 1, "precio": "3.10", "marca": "KLONAL"}]},
        ],
    })

    assert rc._llamar_gemini_json("prompt", "markdown") == {
        "proveedores": ["Farmex", "Droguería Sur", "Kellerhoff"],
        "renglones": [
            {"renglon": "12", "proveedores_precios": {
                "Farmex": {"precio": "12.50", "marca": "ELEA"},
                "Kellerhoff": {"precio": "11.00", "marca": "sin marca"},
            }},
            {"renglon": "13", "proveedores_precios": {
                "Droguería Sur": {"precio": "3.10", "marca": "KLONAL"},
            }},
        ],
    }


@pytest.mark.parametrize("p", [2, -1, "0", None, 1.5, True])
def test_oferta_con_indice_invalido_se_descarta_con_aviso(gemini, caplog, p):
    gemini.return_value = _respuesta({
        "proveedores": ["A", "B"],
        "renglones": [{"renglon": "1", "ofertas": [
            {"p": p, "precio": "9.00", "marca": "X"},
            {"p": 1, "precio": "8.00", "marca": "Y"},
        ]}],
    })

    with caplog.at_level(logging.WARNING, logger=rc.logger.name):
        resultado = rc._llamar_gemini_json("prompt", "markdown")

    assert resultado["renglones"] == [
        {"renglon": "1", "proveedores_precios": {"B": {"precio": "8.00", "marca": "Y"}}}
    ]
    avisos = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(avisos) == 1
    assert "renglon 1" in avisos[0].getMessage()


def test_renglon_sin_ofertas_queda_con_proveedores_precios_vacio(gemini):
    gemini.return_value = _respuesta({
        "proveedores": ["A"],
        "renglones": [
            {"renglon": "1", "ofertas": []},
            {"renglon": "2", "ofertas": [{"p": 0, "precio": "5.00", "marca": "ELEA"}]},
        ],
    })

    resultado = rc._llamar_gemini_json("prompt", "markdown")

    assert resultado["renglones"][0] == {"renglon": "1", "proveedores_precios": {}}
    # As today when nobody quotes: the renglón produces no CSV rows.
    assert [f["renglon"] for f in rc._filas_csv(resultado, "CLI")] == ["2"]


def test_config_lleva_schema_temperatura_cero_y_thinking_explicito(gemini):
    from google.genai import types

    gemini.return_value = _respuesta({"proveedores": [], "renglones": []})
    rc._llamar_gemini_json("prompt", "markdown")

    config = gemini.call_args.kwargs["config"]
    assert config.response_mime_type == "application/json"
    assert config.max_output_tokens == 65_536
    assert config.temperature == 0
    assert config.thinking_config.thinking_budget == 0
    # Sending thinking_level together with thinking_budget is a 400 error; 2.5 only takes the budget.
    assert config.thinking_config.thinking_level is None

    schema = config.response_schema
    assert schema.type == types.Type.OBJECT
    assert set(schema.required) == {"proveedores", "renglones"}
    assert schema.properties["proveedores"].items.type == types.Type.STRING
    renglon = schema.properties["renglones"].items
    assert set(renglon.properties) == {"renglon", "ofertas"}
    assert renglon.properties["renglon"].type == types.Type.STRING
    oferta = renglon.properties["ofertas"].items
    assert set(oferta.properties) == {"p", "precio", "marca"}
    assert set(oferta.required) == {"p", "precio", "marca"}
    assert oferta.properties["p"].type == types.Type.INTEGER


def test_fallback_recibe_config_propio_sin_temperatura_y_thinking_minimal(gemini):
    from google.genai import types

    gemini.return_value = _respuesta({"proveedores": [], "renglones": []})
    rc._llamar_gemini_json("prompt", "markdown")

    primario = gemini.call_args.kwargs["config"]
    fallback = gemini.call_args.kwargs["fallback_config"]
    assert primario is rc._JSON_CONFIG
    assert fallback is rc._JSON_CONFIG_FALLBACK
    assert fallback.response_mime_type == "application/json"
    assert fallback.response_schema is primario.response_schema
    assert fallback.max_output_tokens == 65_536
    # Gemini 3 docs: keep the default temperature (1.0); below it may loop.
    assert fallback.temperature is None
    assert fallback.thinking_config.thinking_level == types.ThinkingLevel.MINIMAL
    assert fallback.thinking_config.thinking_budget is None


def test_prompt_pide_formato_compacto_solo_con_los_que_cotizan():
    assert "Include ALL providers" not in rc._PROMPT_UNIFIED
    assert '"ofertas"' in rc._PROMPT_UNIFIED
    assert "proveedores_precios" not in rc._PROMPT_UNIFIED
    # Brand rules stay.
    assert 'Use "sin marca" if no brand is found' in rc._PROMPT_UNIFIED


def test_dos_bloques_con_listas_locales_distintas_se_unen(gemini):
    respuestas = {
        "c1": {"proveedores": ["A", "B"], "renglones": [{"renglon": "1", "ofertas": [
            {"p": 1, "precio": "2.00", "marca": "M1"},
            {"p": 0, "precio": "1.00", "marca": "M2"},
        ]}]},
        # Same index 0 means a different provider here: indices are local to each response.
        "c2": {"proveedores": ["B", "C"], "renglones": [{"renglon": "2", "ofertas": [
            {"p": 0, "precio": "3.00", "marca": "M3"},
            {"p": 1, "precio": "4.00", "marca": "M4"},
        ]}]},
    }
    gemini.side_effect = lambda _client, contents, **_configs: _respuesta(
        respuestas[contents.rsplit("\n\n", 1)[1]]
    )

    with patch.object(rc, "_split_markdown_chunks", return_value=["c1", "c2"]):
        resultado = rc._extraer_comparativa("x" * (rc._CHUNK_THRESHOLD + 1), Path("doc.pdf"))

    assert resultado == {
        "proveedores": ["A", "B", "C"],
        "renglones": [
            {"renglon": "1", "proveedores_precios": {
                "B": {"precio": "2.00", "marca": "M1"},
                "A": {"precio": "1.00", "marca": "M2"},
            }},
            {"renglon": "2", "proveedores_precios": {
                "B": {"precio": "3.00", "marca": "M3"},
                "C": {"precio": "4.00", "marca": "M4"},
            }},
        ],
        "advertencias": [],
    }


def test_renglon_with_surrounding_spaces_is_the_same_renglon():
    datos = rc._expandir_ofertas({
        "proveedores": ["Farmex"],
        "renglones": [{"renglon": " 12 ", "ofertas": [{"p": 0, "precio": "10", "marca": "KLONAL"}]}],
    })
    assert datos["renglones"][0]["renglon"] == "12"


def test_overlap_keeps_the_offer_the_first_chunk_did_not_see(gemini):
    respuestas = {
        "c1": {"proveedores": ["Farmex", "Sur"], "renglones": [
            {"renglon": "12", "ofertas": [{"p": 0, "precio": "10,00", "marca": "KLONAL"}]}]},
        "c2": {"proveedores": ["Sur", "Farmex"], "renglones": [
            {"renglon": "12 ", "ofertas": [{"p": 0, "precio": "9.50", "marca": "BAGO"},
                                           {"p": 1, "precio": "99", "marca": "OTRA"}]}]},
    }
    gemini.side_effect = lambda _c, contents, **_k: _respuesta(respuestas[contents.rsplit("\n\n", 1)[1]])
    with patch.object(rc, "_split_markdown_chunks", return_value=["c1", "c2"]):
        datos = rc._extraer_comparativa("x" * (rc._CHUNK_THRESHOLD + 1), Path("d.pdf"))
    filas = rc._filas_csv(datos, "CLI")
    assert [(f["renglon"], f["proveedor"], f["precio"]) for f in filas] == [
        ("12", "Sur", "9.50"), ("12", "Farmex", "10.00")]


def test_configs_serialize_for_the_sdk():
    from google.genai import types
    for config in (rc._JSON_CONFIG, rc._JSON_CONFIG_FALLBACK):
        types.GenerateContentConfig.model_validate(config.model_dump(mode="json", exclude_none=True))


def test_prompt_example_matches_the_schema():
    import re
    ejemplo = json.loads(
        re.search(r"Return ONLY valid JSON:\n(\{.*?\n\})\n", rc._PROMPT_UNIFIED, re.S).group(1)
    )
    renglon = rc._RESPONSE_SCHEMA.properties["renglones"].items
    assert set(ejemplo) == set(rc._RESPONSE_SCHEMA.properties)
    assert set(ejemplo["renglones"][0]) == set(renglon.properties)
    assert set(ejemplo["renglones"][0]["ofertas"][0]) == set(renglon.properties["ofertas"].items.properties)


def test_prompt_asks_for_empty_renglon_when_the_document_has_no_item_numbers():
    """A document without item numbers (Muni Rivadavia c1449) made the model put the
    product description in "renglon"; the pipeline numbers empty renglones by position."""
    assert 'If the document has no item numbers, use an empty string ""' in rc._PROMPT_UNIFIED


def test_empty_renglones_are_numbered_by_position_across_chunks(gemini):
    respuestas = {
        "c1": {"proveedores": ["Farmex"], "renglones": [
            {"renglon": "", "ofertas": [{"p": 0, "precio": "10", "marca": "A"}]}]},
        "c2": {"proveedores": ["Farmex"], "renglones": [
            {"renglon": "", "ofertas": [{"p": 0, "precio": "20", "marca": "B"}]}]},
    }
    gemini.side_effect = lambda _c, contents, **_k: _respuesta(respuestas[contents.rsplit("\n\n", 1)[1]])
    with patch.object(rc, "_split_markdown_chunks", return_value=["c1", "c2"]):
        datos = rc._extraer_comparativa("x" * (rc._CHUNK_THRESHOLD + 1), Path("d.pdf"))
    filas = rc._filas_csv(datos, "CLI")
    assert [(f["renglon"], f["precio"]) for f in filas] == [(1, "10.00"), (2, "20.00")]


@pytest.mark.parametrize("crudo, esperado", [
    ("12", "12"), (" 12 ", "12"), ("3.1", "3.1"), ("12-A", "12-A"), ("1108", "1108"),
    ("Renglón 12", "12"), ("Item 4", "4"), ("N° 7", "7"), ("Nº 7", "7"), ("R12", "12"),
    ("ALPRAZOLAM 2 MG COMP.", ""), ("AMIODARONA  150 MG/3ML AMPOLLA", ""),
    ("PARACETAMOL 500", ""), ("", ""),
])
def test_renglon_keeps_only_an_item_number(crudo, esperado):
    """Live run on Muni Rivadavia c1449 (no item numbers): the model wrote the product
    description as renglon even when told not to. Anything that is not an item number
    becomes "" so the pipeline numbers it by position."""
    datos = rc._expandir_ofertas({
        "proveedores": ["Farmex"],
        "renglones": [{"renglon": crudo, "ofertas": [{"p": 0, "precio": "10", "marca": "A"}]}],
    })
    assert datos["renglones"][0]["renglon"] == esperado


def test_unnamed_providers_keep_their_offers_named_by_position():
    """Live run of 0.12 on PEDIDO 725: four provider columns without a name all came
    back as "sin proveedor" and collapsed into one, losing their offers."""
    datos = rc._expandir_ofertas({
        "proveedores": ["", "sin proveedor", "Sin Proveedor ", "NUEVA ERA", "  "],
        "renglones": [{"renglon": "1", "ofertas": [
            {"p": 0, "precio": "2598", "marca": "sin marca"},
            {"p": 1, "precio": "2550", "marca": "sin marca"},
            {"p": 2, "precio": "7399.08", "marca": "sin marca"},
            {"p": 3, "precio": "2489", "marca": "sin marca"},
            {"p": 4, "precio": "2550", "marca": "sin marca"},
        ]}],
    })
    assert datos["proveedores"] == [
        "Proveedor 1", "Proveedor 2", "Proveedor 3", "NUEVA ERA", "Proveedor 5"]
    assert [(p, o["precio"]) for p, o in datos["renglones"][0]["proveedores_precios"].items()] == [
        ("Proveedor 1", "2598"), ("Proveedor 2", "2550"), ("Proveedor 3", "7399.08"),
        ("NUEVA ERA", "2489"), ("Proveedor 5", "2550"),
    ]


@pytest.mark.parametrize("crudo, esperado", [
    ("9", "Proveedor 9"), (" 5455 ", "Proveedor 5455"), ("Proveedor 12206", "Proveedor 12206"),
    ("Drog. 20 de Junio", "Drog. 20 de Junio"), ("3M", "3M"),
])
def test_provider_that_is_only_a_number_is_named_proveedor_n(crudo, esperado):
    """Live run of 0.12 on medicamentos_nov_26: the document identifies providers by
    vendor id ("9", "5455"); the expected results name them "Proveedor 9"."""
    datos = rc._expandir_ofertas({
        "proveedores": [crudo],
        "renglones": [{"renglon": "1", "ofertas": [{"p": 0, "precio": "10", "marca": "A"}]}],
    })
    assert datos["proveedores"] == [esperado]
    assert list(datos["renglones"][0]["proveedores_precios"]) == [esperado]


def test_prompt_asks_for_empty_name_and_kept_position_for_unnamed_providers():
    assert 'Use "sin proveedor"' not in rc._PROMPT_UNIFIED
    assert ('If a provider has no name, use an empty string "" and keep it in its '
            'column position') in rc._PROMPT_UNIFIED
