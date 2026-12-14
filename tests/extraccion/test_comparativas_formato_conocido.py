"""Task 3.3 of comparativas-agente-formatos (odd comparativas-3-3-formato-conocido T1): the droguería, the
upload's cliente_id and the Supabase client reach the agent; the result trace carries the profile without
providers; the session close writes processing_sessions.formato_documento_id.

Parser, Gemini, the agent and Supabase are mocked: no test calls a real service.
"""
import json
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest

from services.extraccion import persistent_chunking
from services.extraccion import robot_comparativas as rc
from services.extraccion.comparativas_agente.memoria import perfil_sin_proveedores
from services.extraccion.comparativas_agente.modelos import PerfilEstructura
from tests.extraccion.test_comparativas_agente_fachada import _resultado_agente, anterior  # noqa: F401

PERFIL = PerfilEstructura(
    layout="proveedores_en_columnas", patron_renglon=r"^\d+$", columnas={"renglon": "columna Renglon"},
    ubicacion_marca="columna propia", ubicacion_proveedor="encabezado de columna", proveedores=["Farmex", "Sur"],
    no_cotiza=["NO COTIZA"], encabezados_repetidos=False, tablas_partidas_entre_paginas=False,
    numeracion_reinicia_por_seccion=False, confianza=0.9, marca_en="columna_propia",
)


@pytest.fixture
def agente(anterior, monkeypatch):  # noqa: F811
    monkeypatch.setenv("COMPARATIVAS_AGENTE", "on")
    resultado = _resultado_agente()
    resultado.traza.formato_documento_id = "fmt-1"
    with patch("services.extraccion.comparativas_agente.ejecutar") as ejecutar:
        ejecutar.return_value = type(resultado)(**{**resultado.__dict__, "perfil": PERFIL})
        yield {**anterior, "ejecutar": ejecutar}


# --- S2, S8: threading into the agent ---------------------------------------------------------


def test_the_ids_and_client_reach_the_agent(agente):
    cliente = object()

    rc.procesar_comparativa(agente["archivo"], "CLI_comparativa.pdf", drogueria_id="drog-1", cliente_id="cli-1",
                            client=cliente, instrucciones_extra="instr")

    agente["ejecutar"].assert_called_once_with(
        agente["archivo"], instrucciones_cliente="instr", drogueria_id="drog-1", cliente_id="cli-1", client=cliente,
    )


def test_without_ids_the_agent_is_called_as_before(agente):
    rc.procesar_comparativa(agente["archivo"], "CLI_comparativa.pdf")

    agente["ejecutar"].assert_called_once_with(agente["archivo"], instrucciones_cliente=None)


# --- S4: the trace carries what validation needs ----------------------------------------------


def test_the_trace_carries_the_huella_the_profile_without_providers_and_the_format_id(agente):
    resultado = rc.procesar_comparativa(agente["archivo"], "CLI_comparativa.pdf", drogueria_id="drog-1",
                                        client=object())

    en_json = json.loads(resultado.resultado_path.read_text(encoding="utf-8"))["traza"]
    assert resultado.traza == en_json
    assert en_json["huella"] == "abc123"
    assert en_json["perfil"] == perfil_sin_proveedores(PERFIL)
    assert "proveedores" not in en_json["perfil"]
    assert en_json["perfil"]["marca_en"] == "columna_propia"
    assert en_json["formato_documento_id"] == "fmt-1"


def test_a_document_without_headers_has_a_null_huella_in_the_trace(agente):
    # odd comparativas-3-5b-huella S2: the trace keeps its "huella" key, with no value, and the profile.
    sin_huella = agente["ejecutar"].return_value
    agente["ejecutar"].return_value = type(sin_huella)(**{**sin_huella.__dict__, "huella": None})

    resultado = rc.procesar_comparativa(agente["archivo"], "CLI_comparativa.pdf", drogueria_id="drog-1",
                                        client=object())

    en_json = json.loads(resultado.resultado_path.read_text(encoding="utf-8"))["traza"]
    assert resultado.traza == en_json
    assert "huella" in en_json and en_json["huella"] is None
    assert en_json["perfil"] == perfil_sin_proveedores(PERFIL)


# --- S2: the session column -------------------------------------------------------------------

_SESSION_ID = UUID("12345678-1234-5678-1234-567812345678")


def _cliente(mocker, *resultados):
    cliente = MagicMock()
    tabla = cliente.table.return_value
    if resultados:
        tabla.update.return_value.eq.return_value.execute.side_effect = list(resultados)
    mocker.patch("services.extraccion.persistent_chunking.get_client", return_value=cliente)
    return cliente, tabla


@pytest.mark.asyncio
@pytest.mark.parametrize("formato_id", ["fmt-1", None])
async def test_the_session_close_writes_the_format_id_of_the_trace(mocker, formato_id):
    cliente, tabla = _cliente(mocker)
    traza = {"prompt_base": "PROMPT_BASE_V1", "formato_documento_id": formato_id, "huella": "abc"}

    await persistent_chunking.cerrar_sesion(session_id=_SESSION_ID, status="completed", traza=traza)

    cliente.table.assert_called_once_with("processing_sessions")
    assert tabla.update.call_args[0][0] == {
        "status": "completed", "completed_at": mocker.ANY, "traza": traza, "formato_documento_id": formato_id,
    }
    tabla.update.return_value.eq.assert_called_once_with("id", str(_SESSION_ID))


def _rechazo_fk():
    from postgrest.exceptions import APIError  # noqa: PLC0415

    return APIError({"message": "violates foreign key constraint", "code": "23503", "hint": None, "details": None})


@pytest.mark.asyncio
async def test_a_rejected_close_retries_first_without_the_format_id_and_keeps_the_trace(mocker, caplog):
    # Review R4-001 of 3.3: a rejection caused by the format id alone must not lose the trace.
    _cliente_mock, tabla = _cliente(mocker, _rechazo_fk(), MagicMock())
    traza = {"huella": "abc", "formato_documento_id": "fmt-1"}

    with caplog.at_level("INFO"):
        await persistent_chunking.cerrar_sesion(session_id=_SESSION_ID, status="completed", traza=traza)

    assert tabla.update.call_count == 2
    primero, segundo = (c.args[0] for c in tabla.update.call_args_list)
    assert primero["formato_documento_id"] == "fmt-1"
    assert segundo == {"status": "completed", "completed_at": primero["completed_at"], "traza": traza}
    assert "sin el formato" in caplog.text
    assert "Sesion cerrada" in caplog.text
    assert "error al cerrar" not in caplog.text


@pytest.mark.asyncio
async def test_if_the_trace_is_also_rejected_the_session_closes_without_both(mocker, caplog):
    _cliente_mock, tabla = _cliente(mocker, _rechazo_fk(), _rechazo_fk(), MagicMock())

    with caplog.at_level("INFO"):
        await persistent_chunking.cerrar_sesion(
            session_id=_SESSION_ID, status="completed", traza={"formato_documento_id": "fmt-1"},
        )

    assert tabla.update.call_count == 3
    primero, segundo, tercero = (c.args[0] for c in tabla.update.call_args_list)
    assert "formato_documento_id" not in segundo and "traza" in segundo
    assert tercero == {"status": "completed", "completed_at": primero["completed_at"]}
    assert "sin la traza" in caplog.text
    assert "Sesion cerrada" in caplog.text
