"""
Tests para generate_with_fallback: si gemini-2.5-flash falla,
debe redirigir automáticamente a gemini-3-flash-preview.
"""

import pytest
from unittest.mock import MagicMock, call, patch

from services.extraccion.config import generate_with_fallback, PRIMARY_MODEL, FALLBACK_MODEL


def _mock_client(side_effects):
    client = MagicMock()
    client.models.generate_content.side_effect = side_effects
    return client


def test_usa_modelo_primario_cuando_funciona():
    respuesta = MagicMock()
    client = _mock_client([respuesta])

    resultado = generate_with_fallback(client, "contenido")

    assert resultado is respuesta
    client.models.generate_content.assert_called_once_with(
        model=PRIMARY_MODEL, contents="contenido"
    )


def test_usa_fallback_cuando_primario_falla():
    respuesta_fallback = MagicMock()
    client = _mock_client([Exception("503 Service Unavailable"), respuesta_fallback])

    resultado = generate_with_fallback(client, "contenido")

    assert resultado is respuesta_fallback
    assert client.models.generate_content.call_count == 2
    assert client.models.generate_content.call_args_list == [
        call(model=PRIMARY_MODEL, contents="contenido"),
        call(model=FALLBACK_MODEL, contents="contenido"),
    ]


def test_fallback_con_rate_limit():
    respuesta_fallback = MagicMock()
    client = _mock_client([Exception("429 Resource exhausted"), respuesta_fallback])

    resultado = generate_with_fallback(client, "contenido")

    assert resultado is respuesta_fallback
    assert client.models.generate_content.call_args_list[1] == call(
        model=FALLBACK_MODEL, contents="contenido"
    )


def test_fallback_con_timeout():
    respuesta_fallback = MagicMock()
    client = _mock_client([TimeoutError("deadline exceeded"), respuesta_fallback])

    resultado = generate_with_fallback(client, "contenido")

    assert resultado is respuesta_fallback


def test_loguea_warning_cuando_usa_fallback(caplog):
    import logging
    respuesta_fallback = MagicMock()
    client = _mock_client([Exception("503 Service Unavailable"), respuesta_fallback])

    with caplog.at_level(logging.WARNING, logger="services.extraccion.config"):
        generate_with_fallback(client, "contenido")

    assert any(PRIMARY_MODEL in msg for msg in caplog.messages)
    assert any(FALLBACK_MODEL in msg for msg in caplog.messages)


def test_no_usa_fallback_si_primario_funciona():
    respuesta = MagicMock()
    client = _mock_client([respuesta])

    generate_with_fallback(client, "contenido")

    assert client.models.generate_content.call_count == 1


@pytest.mark.parametrize("contents", [
    "texto simple",
    ["prompt", MagicMock()],
    "prompt\n\nmarkdown largo",
])
def test_pasa_contents_correctamente_al_fallback(contents):
    respuesta_fallback = MagicMock()
    client = _mock_client([Exception("fallo"), respuesta_fallback])

    generate_with_fallback(client, contents)

    _, kwargs = client.models.generate_content.call_args_list[1]
    assert kwargs["contents"] is contents


def test_sin_fallback_config_el_fallback_recibe_el_mismo_config():
    config = MagicMock()
    respuesta_fallback = MagicMock()
    client = _mock_client([Exception("503"), respuesta_fallback])

    resultado = generate_with_fallback(client, "contenido", config=config)

    assert resultado is respuesta_fallback
    assert client.models.generate_content.call_args_list == [
        call(model=PRIMARY_MODEL, contents="contenido", config=config),
        call(model=FALLBACK_MODEL, contents="contenido", config=config),
    ]


def test_fallback_config_se_usa_solo_en_el_fallback():
    config = MagicMock()
    fallback_config = MagicMock()
    respuesta_fallback = MagicMock()
    client = _mock_client([Exception("503"), respuesta_fallback])

    resultado = generate_with_fallback(
        client, "contenido", config=config, fallback_config=fallback_config
    )

    assert resultado is respuesta_fallback
    assert client.models.generate_content.call_args_list == [
        call(model=PRIMARY_MODEL, contents="contenido", config=config),
        call(model=FALLBACK_MODEL, contents="contenido", config=fallback_config),
    ]


def test_fallback_config_no_cambia_la_llamada_primaria():
    config = MagicMock()
    respuesta = MagicMock()
    client = _mock_client([respuesta])

    generate_with_fallback(client, "contenido", config=config, fallback_config=MagicMock())

    client.models.generate_content.assert_called_once_with(
        model=PRIMARY_MODEL, contents="contenido", config=config
    )


def test_llamada_posicional_sin_config_como_parsers():
    """parsers.py llama generate_with_fallback(client, [prompt, archivo]) sin config: el
    fallback recibe exactamente los mismos argumentos que antes de fallback_config."""
    respuesta = MagicMock()
    client = _mock_client([Exception("503"), respuesta])
    assert generate_with_fallback(client, ["prompt", "archivo"]) is respuesta
    assert client.models.generate_content.call_args_list == [
        call(model=PRIMARY_MODEL, contents=["prompt", "archivo"]),
        call(model=FALLBACK_MODEL, contents=["prompt", "archivo"]),
    ]


def test_un_llamador_que_no_es_el_agente_sigue_con_gemini_2_5_flash_y_su_config():
    """Task 1.27 cambia solo el agente de comparativas: los demas llamadores (robot clasico,
    ordenes de compra, parsers) siguen con gemini-2.5-flash y el config que pasan."""
    config = MagicMock()
    fallback_config = MagicMock()
    client = _mock_client([Exception("503"), MagicMock()])

    generate_with_fallback(client, "contenido", config=config, fallback_config=fallback_config)

    assert PRIMARY_MODEL == "gemini-2.5-flash"
    assert FALLBACK_MODEL == "gemini-3-flash-preview"
    assert client.models.generate_content.call_args_list == [
        call(model="gemini-2.5-flash", contents="contenido", config=config),
        call(model="gemini-3-flash-preview", contents="contenido", config=fallback_config),
    ]


def test_modelos_propios_reemplazan_a_los_de_config_en_ambas_llamadas(caplog):
    """Task 1.27: primary_model/fallback_model (los usa el agente) eligen los modelos de esa
    llamada; el warning nombra los modelos realmente usados."""
    import logging
    config = MagicMock()
    fallback_config = MagicMock()
    client = _mock_client([Exception("503"), MagicMock()])

    with caplog.at_level(logging.WARNING, logger="services.extraccion.config"):
        generate_with_fallback(
            client, "contenido", config=config, fallback_config=fallback_config,
            primary_model="modelo-a", fallback_model="modelo-b",
        )

    assert client.models.generate_content.call_args_list == [
        call(model="modelo-a", contents="contenido", config=config),
        call(model="modelo-b", contents="contenido", config=fallback_config),
    ]
    assert any("modelo-a" in m and "modelo-b" in m for m in caplog.messages)
