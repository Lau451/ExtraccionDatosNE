"""
Tests para services/extraccion/persistent_chunking.py — CRUD de sesiones y chunks.

Verifica:
- crear_sesion: retorna UUID válida o None según disponibilidad del client
- guardar_chunk: retorna True/False según éxito, y hace upsert idempotente
- cargar_chunks_existentes: retorna dict vacío o poblado
- cerrar_sesion: actualiza status sin propagar errores
"""

import uuid
from uuid import UUID
from unittest.mock import MagicMock

import pytest
from postgrest.exceptions import APIError

import services.extraccion.supabase_client as sc_module
from services.extraccion import persistent_chunking


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def reset_singleton():
    """Resetea el singleton de Supabase antes de cada test."""
    sc_module.reset_client_for_testing()
    yield
    sc_module.reset_client_for_testing()


@pytest.fixture
def mock_supabase_client(mocker):
    """
    Mock de supabase.Client completo.

    drogueria_id ya no se resuelve acá -- lo enhebra explícito el caller (ver
    services/extraccion/auth.py::get_drogueria_id_actual), así que este mock no
    necesita distinguir la tabla "droguerias" del resto.

    Estructura del mock:
      client.table(nombre).insert(payload).execute() → MagicMock con .data
      client.table(nombre).upsert(...).execute()     → MagicMock
      client.table(nombre).select(...).eq(...).execute() → MagicMock con .data
      client.table(nombre).update(...).eq(...).execute() → MagicMock
    """
    mock = MagicMock()
    session_uuid = str(uuid.uuid4())
    tablas: dict[str, MagicMock] = {}

    def _table(nombre):
        if nombre not in tablas:
            tabla_mock = MagicMock()
            tabla_mock.insert.return_value.execute.return_value.data = [{"id": session_uuid}]
            tablas[nombre] = tabla_mock
        return tablas[nombre]

    mock.table.side_effect = _table
    # Patch del módulo para que get_client() retorne nuestro mock
    mocker.patch("services.extraccion.persistent_chunking.get_client", return_value=mock)
    return mock, session_uuid, tablas


# ---------------------------------------------------------------------------
# Tests de crear_sesion
# ---------------------------------------------------------------------------

class TestCrearSesion:
    """Tests para la función crear_sesion()."""

    @pytest.mark.asyncio
    async def test_crear_sesion_success(self, mock_supabase_client):
        """
        crear_sesion con client disponible → retorna UUID válida que
        corresponde al id retornado por Supabase.
        """
        _, session_uuid, _tablas = mock_supabase_client

        resultado = await persistent_chunking.crear_sesion(
            doc_name="comparativa_mayo.xlsx",
            client_id="cliente_a",
            total_chunks=5,
            doc_type="comparativa",
            drogueria_id="drogueria-1",
        )

        assert resultado is not None
        assert isinstance(resultado, UUID)
        assert str(resultado) == session_uuid

    @pytest.mark.asyncio
    async def test_crear_sesion_client_none(self, mocker):
        """
        Cuando get_client() retorna None → crear_sesion retorna None
        sin lanzar excepción (no crash).
        """
        mocker.patch("services.extraccion.persistent_chunking.get_client", return_value=None)

        resultado = await persistent_chunking.crear_sesion(
            doc_name="documento.pdf",
            client_id="cliente_b",
            total_chunks=0,
            doc_type="licitacion",
            drogueria_id="drogueria-1",
        )

        assert resultado is None

    @pytest.mark.asyncio
    async def test_crear_sesion_payload_no_incluye_client_id_e_incluye_drogueria_id(
        self, mock_supabase_client
    ):
        """
        Regresión: processing_sessions no tiene columna client_id (schema nuevo de
        presupuestacion/) y sí exige drogueria_id NOT NULL. El INSERT real a
        processing_sessions no debe mandar "client_id" y SÍ debe mandar el
        "drogueria_id" enhebrado explícitamente por el caller (sin fallback).
        """
        mock, _, _tablas = mock_supabase_client

        await persistent_chunking.crear_sesion(
            doc_name="comparativa_mayo.xlsx",
            client_id="cliente_a",
            total_chunks=5,
            doc_type="comparativa",
            drogueria_id="drogueria-explicita",
            formato_usado_id="formato-1",
        )

        payload = _tablas["processing_sessions"].insert.call_args[0][0]
        assert "client_id" not in payload
        assert payload["drogueria_id"] == "drogueria-explicita"
        assert payload["formato_usado_id"] == "formato-1"


# ---------------------------------------------------------------------------
# Tests de guardar_chunk
# ---------------------------------------------------------------------------

class TestGuardarChunk:
    """Tests para la función guardar_chunk()."""

    def test_guardar_chunk_success(self, mock_supabase_client):
        """
        guardar_chunk con client disponible → retorna True y
        verifica que se invocó upsert en 'chunk_results'.
        """
        mock, _, _tablas = mock_supabase_client
        session_id = UUID("12345678-1234-5678-1234-567812345678")

        resultado = persistent_chunking.guardar_chunk(
            session_id=session_id,
            chunk_num=0,
            resultado_json={"proveedor": "ACME", "precio": 100.0},
            drogueria_id="drogueria-1",
        )

        assert resultado is True
        # Verificamos que se llamó a upsert en la tabla correcta
        mock.table.assert_called_with("chunk_results")
        _tablas["chunk_results"].upsert.assert_called_once()

    def test_guardar_chunk_upsert_idempotente(self, mock_supabase_client):
        """
        Guardar el mismo chunk_num + session_id dos veces no debe
        lanzar error (upsert con ON CONFLICT es idempotente).
        """
        mock, _, _tablas = mock_supabase_client
        session_id = UUID("12345678-1234-5678-1234-567812345678")
        payload = {"proveedor": "ACME", "precio": 100.0}

        resultado_1 = persistent_chunking.guardar_chunk(
            session_id=session_id,
            chunk_num=1,
            resultado_json=payload,
            drogueria_id="drogueria-1",
        )
        resultado_2 = persistent_chunking.guardar_chunk(
            session_id=session_id,
            chunk_num=1,
            resultado_json=payload,
            drogueria_id="drogueria-1",
        )

        assert resultado_1 is True
        assert resultado_2 is True
        # Se llamó dos veces a upsert
        assert _tablas["chunk_results"].upsert.call_count == 2

    def test_guardar_chunk_client_none(self, mocker):
        """
        Cuando get_client() retorna None → guardar_chunk retorna False
        sin lanzar excepción.
        """
        mocker.patch("services.extraccion.persistent_chunking.get_client", return_value=None)
        session_id = UUID("12345678-1234-5678-1234-567812345678")

        resultado = persistent_chunking.guardar_chunk(
            session_id=session_id,
            chunk_num=0,
            resultado_json={"dato": "valor"},
            drogueria_id="drogueria-1",
        )

        assert resultado is False

    def test_guardar_chunk_payload_incluye_drogueria_id(self, mock_supabase_client):
        """
        Regresión: chunk_results también exige drogueria_id NOT NULL. El upsert real
        debe incluir el drogueria_id enhebrado explícitamente por el caller (sin
        fallback).
        """
        mock, _, _tablas = mock_supabase_client
        session_id = UUID("12345678-1234-5678-1234-567812345678")

        persistent_chunking.guardar_chunk(
            session_id=session_id,
            chunk_num=0,
            resultado_json={"proveedor": "ACME", "precio": 100.0},
            drogueria_id="drogueria-explicita",
        )

        payload = _tablas["chunk_results"].upsert.call_args[0][0]
        assert payload["drogueria_id"] == "drogueria-explicita"

    def test_guardar_chunk_exception_retorna_false(self, mock_supabase_client):
        """
        Si la operación Supabase lanza una excepción → guardar_chunk
        la atrapa y retorna False (sin propagar).
        """
        mock, _, _tablas = mock_supabase_client
        # Pre-poblamos la entrada de "chunk_results" en el mock (side_effect la crea
        # perezosamente) para poder configurar el error ANTES de que guardar_chunk
        # la llame de verdad.
        mock.table("chunk_results").upsert.return_value.execute.side_effect = RuntimeError(
            "DB error simulado"
        )
        session_id = UUID("12345678-1234-5678-1234-567812345678")

        resultado = persistent_chunking.guardar_chunk(
            session_id=session_id,
            chunk_num=2,
            resultado_json={"dato": "valor"},
            drogueria_id="drogueria-1",
        )

        assert resultado is False


# ---------------------------------------------------------------------------
# Tests de cargar_chunks_existentes
# ---------------------------------------------------------------------------

class TestCargarChunksExistentes:
    """Tests para cargar_chunks_existentes()."""

    def test_cargar_chunks_existentes_empty(self, mock_supabase_client):
        """
        Cuando la sesión no tiene chunks guardados → retorna dict vacío.
        """
        mock, _, _tablas = mock_supabase_client
        mock.table("chunk_results").select.return_value.eq.return_value.eq.return_value.execute.return_value.data = []

        session_id = UUID("12345678-1234-5678-1234-567812345678")

        resultado = persistent_chunking.cargar_chunks_existentes(session_id=session_id)

        assert resultado == {}

    def test_cargar_chunks_existentes_populated(self, mock_supabase_client):
        """
        Con chunks existentes → retorna {chunk_number: resultado_json}.
        """
        mock, _, _tablas = mock_supabase_client
        mock.table("chunk_results").select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [
            {"chunk_number": 0, "resultado": {"proveedor": "ACME", "precio": 100.0}},
            {"chunk_number": 1, "resultado": {"proveedor": "XYZ", "precio": 200.0}},
        ]

        session_id = UUID("12345678-1234-5678-1234-567812345678")

        resultado = persistent_chunking.cargar_chunks_existentes(session_id=session_id)

        assert len(resultado) == 2
        assert resultado[0] == {"proveedor": "ACME", "precio": 100.0}
        assert resultado[1] == {"proveedor": "XYZ", "precio": 200.0}

    def test_cargar_chunks_existentes_client_none(self, mocker):
        """
        Cuando get_client() retorna None → retorna dict vacío sin crash.
        """
        mocker.patch("services.extraccion.persistent_chunking.get_client", return_value=None)
        session_id = UUID("12345678-1234-5678-1234-567812345678")

        resultado = persistent_chunking.cargar_chunks_existentes(session_id=session_id)

        assert resultado == {}


# ---------------------------------------------------------------------------
# Tests de cerrar_sesion
# ---------------------------------------------------------------------------

class TestCerrarSesion:
    """Tests para cerrar_sesion()."""

    @pytest.mark.asyncio
    async def test_cerrar_sesion_success(self, mock_supabase_client):
        """
        cerrar_sesion llama a update con status='completed' y
        no lanza excepción.
        """
        mock, _, _tablas = mock_supabase_client
        session_id = UUID("12345678-1234-5678-1234-567812345678")

        # No debe lanzar excepción
        await persistent_chunking.cerrar_sesion(
            session_id=session_id,
            status="completed",
        )

        # Verificamos que se llamó a update en processing_sessions
        mock.table.assert_called_with("processing_sessions")
        _tablas["processing_sessions"].update.assert_called_once()
        # El payload de update debe incluir el status
        update_call_kwargs = _tablas["processing_sessions"].update.call_args[0][0]
        assert update_call_kwargs["status"] == "completed"

    @pytest.mark.asyncio
    async def test_cerrar_sesion_client_none(self, mocker):
        """
        Cuando get_client() retorna None → cerrar_sesion retorna
        silenciosamente sin crash.
        """
        mocker.patch("services.extraccion.persistent_chunking.get_client", return_value=None)
        session_id = UUID("12345678-1234-5678-1234-567812345678")

        # No debe lanzar excepción
        await persistent_chunking.cerrar_sesion(
            session_id=session_id,
            status="failed",
            error_msg="Error de prueba",
        )


class TestCerrarSesionTraza:
    """Tarea 2.5 (comparativas-agente-formatos): la traza del agente va en el mismo UPDATE
    que cierra la sesión, solo cuando hay una."""

    _SESSION_ID = UUID("12345678-1234-5678-1234-567812345678")

    @pytest.mark.asyncio
    async def test_con_traza_la_manda_en_el_update_de_cierre(self, mock_supabase_client, mocker):
        _mock, _, tablas = mock_supabase_client
        traza = {"prompt_base": "PROMPT_BASE_V1", "rondas": {"1": 2}, "precios_perdidos": {"3": 4}}

        await persistent_chunking.cerrar_sesion(
            session_id=self._SESSION_ID, status="partial", error_msg="Extracción incompleta.", traza=traza,
        )

        tabla = tablas["processing_sessions"]
        tabla.update.assert_called_once()
        payload = tabla.update.call_args[0][0]
        assert payload == {
            "status": "partial",
            "completed_at": mocker.ANY,
            "error_msg": "Extracción incompleta.",
            "traza": traza,
        }
        tabla.update.return_value.eq.assert_called_once_with("id", str(self._SESSION_ID))

    @pytest.mark.asyncio
    async def test_sin_traza_el_payload_queda_como_antes(self, mock_supabase_client, mocker):
        _mock, _, tablas = mock_supabase_client

        await persistent_chunking.cerrar_sesion(session_id=self._SESSION_ID, status="completed")

        payload = tablas["processing_sessions"].update.call_args[0][0]
        assert payload == {"status": "completed", "completed_at": mocker.ANY}
        assert "traza" not in payload

    @pytest.mark.asyncio
    async def test_traza_none_no_agrega_la_clave(self, mock_supabase_client, mocker):
        _mock, _, tablas = mock_supabase_client

        await persistent_chunking.cerrar_sesion(
            session_id=self._SESSION_ID, status="failed", error_msg="x", traza=None,
        )

        payload = tablas["processing_sessions"].update.call_args[0][0]
        assert payload == {"status": "failed", "completed_at": mocker.ANY, "error_msg": "x"}

    @staticmethod
    def _cliente(mocker, *resultados):
        """A client whose processing_sessions UPDATE runs execute() with these side effects in order."""
        cliente = MagicMock()
        tabla = cliente.table.return_value
        tabla.update.return_value.eq.return_value.execute.side_effect = list(resultados)
        mocker.patch("services.extraccion.persistent_chunking.get_client", return_value=cliente)
        return cliente, tabla

    @staticmethod
    def _rechazo(mensaje="invalid input syntax for type json"):
        """A server-side rejection, as postgrest raises it for a non-2xx response."""
        return APIError({"message": mensaje, "code": "22P02", "hint": None, "details": None})

    @pytest.mark.asyncio
    async def test_si_el_update_con_traza_falla_cierra_igual_sin_la_traza(self, mocker, caplog):
        # Review R3-001/R4-001: a rejected traza must never leave the session open.
        cliente, tabla = self._cliente(mocker, self._rechazo(), MagicMock())

        with caplog.at_level("INFO"):
            await persistent_chunking.cerrar_sesion(
                session_id=self._SESSION_ID, status="partial", error_msg="x", traza={"capas": [1]},
            )

        cliente.table.assert_called_with("processing_sessions")
        assert tabla.update.call_count == 2
        primero, segundo = (c.args[0] for c in tabla.update.call_args_list)
        assert primero == {"status": "partial", "completed_at": mocker.ANY, "error_msg": "x", "traza": {"capas": [1]}}
        assert segundo == {"status": "partial", "completed_at": primero["completed_at"], "error_msg": "x"}
        assert tabla.update.return_value.eq.return_value.execute.call_count == 2
        assert "sin la traza" in caplog.text
        assert "APIError" in caplog.text
        # Review of 2.5 (R3-002): the retry closes the session.
        assert "Sesion cerrada" in caplog.text
        assert "error al cerrar" not in caplog.text

    @pytest.mark.asyncio
    async def test_un_error_de_transporte_con_traza_no_reintenta_sin_la_traza(self, mocker, caplog):
        # Review of 2.5 (R3-001/R4-001 follow-up): only a server-side rejection is about the
        # traza; a transport error keeps the previous behavior (one attempt, logged, swallowed).
        _cliente, tabla = self._cliente(mocker, TimeoutError("read timed out"))

        with caplog.at_level("INFO"):
            await persistent_chunking.cerrar_sesion(
                session_id=self._SESSION_ID, status="completed", traza={"capas": [1]},
            )

        assert tabla.update.call_count == 1
        assert "traza" in tabla.update.call_args[0][0]
        assert "sin la traza" not in caplog.text
        assert "Sesion cerrada" not in caplog.text
        assert "error al cerrar" in caplog.text
        assert "TimeoutError" in caplog.text

    @pytest.mark.asyncio
    async def test_si_tambien_falla_el_cierre_sin_traza_no_se_propaga(self, mocker, caplog):
        _cliente, tabla = self._cliente(mocker, self._rechazo(), RuntimeError("boom 2"))

        with caplog.at_level("WARNING"):
            await persistent_chunking.cerrar_sesion(
                session_id=self._SESSION_ID, status="completed", traza={"capas": [1]},
            )

        assert tabla.update.return_value.eq.return_value.execute.call_count == 2
        assert "error al cerrar" in caplog.text
        assert "RuntimeError" in caplog.text

    @pytest.mark.asyncio
    async def test_sin_cliente_con_traza_no_hace_nada(self, mocker):
        get_client = mocker.patch("services.extraccion.persistent_chunking.get_client", return_value=None)

        await persistent_chunking.cerrar_sesion(session_id=self._SESSION_ID, status="completed", traza={"a": 1})

        get_client.assert_called_once_with()

    @pytest.mark.asyncio
    async def test_sin_traza_un_error_no_reintenta(self, mocker, caplog):
        # Previous behavior: one attempt, the error is logged and swallowed.
        _cliente, tabla = self._cliente(mocker, RuntimeError("boom"))

        with caplog.at_level("WARNING"):
            await persistent_chunking.cerrar_sesion(session_id=self._SESSION_ID, status="failed", error_msg="x")

        assert tabla.update.call_count == 1
        assert "error al cerrar" in caplog.text
