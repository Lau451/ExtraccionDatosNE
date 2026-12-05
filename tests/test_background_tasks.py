"""
Tests para services/extraccion/background_tasks.py — Retry 3x con backoff exponencial.

Verifica:
- schedule_persist_output: registra la tarea sin error
- _retry_persist: primer intento OK → sin retry
- _retry_persist: todos fallan → log ERROR x3, sin propagación de excepción
- _retry_persist: backoff exponencial de 2^1, 2^2, 2^3 segundos (mock asyncio.sleep)
- _retry_persist: falla 2 veces, tercer intento OK → retorna UUID
"""

import uuid
from pathlib import Path
from uuid import UUID
from unittest.mock import AsyncMock, MagicMock, patch, call

import pytest
from fastapi import BackgroundTasks

from services.extraccion import background_tasks
from services.extraccion.background_tasks import _retry_persist, schedule_persist_output


# ---------------------------------------------------------------------------
# Fixtures compartidas
# ---------------------------------------------------------------------------

@pytest.fixture
def kwargs_base(tmp_path):
    """
    Kwargs comunes para todas las llamadas a _retry_persist /
    schedule_persist_output.
    """
    csv_path = tmp_path / "resultado.csv"
    csv_path.touch()
    return {
        "extraction_id": UUID("87654321-4321-8765-4321-876543218765"),
        "session_id": UUID("12345678-1234-5678-1234-567812345678"),
        "doc_type": "comparativa",
        "rows": [{"proveedor": "ACME", "precio": "100"}],
        "csv_path": csv_path,
        "client_id": "cliente_a",
        "source_filename": "comparativa.xlsx",
        "source_sha256": "a" * 64,
        "drogueria_id": "drogueria-1",
    }


# ---------------------------------------------------------------------------
# Tests de schedule_persist_output
# ---------------------------------------------------------------------------

class TestSchedulePersistOutput:
    """Tests para schedule_persist_output()."""

    @pytest.mark.asyncio
    async def test_schedule_persist_output_success(self, kwargs_base):
        """
        schedule_persist_output registra la background task correctamente
        sin lanzar excepción.
        """
        bg_mock = MagicMock(spec=BackgroundTasks)

        # No debe lanzar excepción
        await schedule_persist_output(bg_mock, **kwargs_base)

        # Verificamos que se llamó a add_task exactamente una vez
        bg_mock.add_task.assert_called_once()
        # El primer argumento debe ser la función _retry_persist
        primer_arg = bg_mock.add_task.call_args[0][0]
        assert primer_arg is background_tasks._retry_persist


# ---------------------------------------------------------------------------
# Tests de _retry_persist
# ---------------------------------------------------------------------------

class TestRetryPersist:
    """Tests para _retry_persist() directamente."""

    @pytest.mark.asyncio
    async def test_retry_persist_first_attempt_success(self, kwargs_base, mocker):
        """
        Cuando persistir_output_final tiene éxito en el primer intento →
        no hay sleeps, termina sin error.
        """
        extraction_uuid = uuid.uuid4()
        mock_persistir = mocker.patch(
            "services.extraccion.background_tasks.persistir_output_final",
            new_callable=AsyncMock,
            return_value=extraction_uuid,
        )
        mock_sleep = mocker.patch("services.extraccion.background_tasks.asyncio.sleep", new_callable=AsyncMock)

        await _retry_persist(**kwargs_base, attempt=0, max_attempts=3)

        mock_persistir.assert_awaited_once()
        mock_sleep.assert_not_awaited()  # Sin backoff si primer intento OK

    @pytest.mark.asyncio
    async def test_retry_persist_fails_3_times(self, kwargs_base, mocker, caplog):
        """
        Cuando los 3 intentos fallan → se logea ERROR, y NO se propaga
        excepción al caller (la función retorna silenciosamente).
        """
        import logging

        mocker.patch(
            "services.extraccion.background_tasks.persistir_output_final",
            new_callable=AsyncMock,
            side_effect=RuntimeError("Error de BD simulado"),
        )
        mocker.patch("services.extraccion.background_tasks.asyncio.sleep", new_callable=AsyncMock)

        with caplog.at_level(logging.ERROR, logger="services.extraccion.background_tasks"):
            # No debe lanzar excepción
            await _retry_persist(**kwargs_base, attempt=0, max_attempts=3)

        # Debe existir al menos un mensaje de ERROR en los logs
        assert any(
            "definitivamente" in msg or "fallida" in msg
            for msg in caplog.messages
        ), f"Se esperaba ERROR de persistencia definitiva. Mensajes: {caplog.messages}"

    @pytest.mark.asyncio
    async def test_retry_persist_fails_3_times_marca_extraccion_fallida(self, kwargs_base, mocker):
        """
        carga-asincrona (T1): agotados los 3 intentos, la fila de
        extraction_results (creada en 'processing' antes del robot) debe
        marcarse 'failed' -- nunca debe quedar en 'processing' para siempre.
        """
        mocker.patch(
            "services.extraccion.background_tasks.persistir_output_final",
            new_callable=AsyncMock,
            side_effect=RuntimeError("Error de BD simulado"),
        )
        mocker.patch("services.extraccion.background_tasks.asyncio.sleep", new_callable=AsyncMock)
        mock_marcar_fallida = mocker.patch(
            "services.extraccion.background_tasks.marcar_extraccion_fallida",
            new_callable=AsyncMock,
        )
        mock_cerrar_sesion = mocker.patch(
            "services.extraccion.background_tasks.cerrar_sesion",
            new_callable=AsyncMock,
        )

        await _retry_persist(**kwargs_base, attempt=0, max_attempts=3)

        mock_marcar_fallida.assert_awaited_once()
        assert mock_marcar_fallida.await_args.kwargs["extraction_id"] == kwargs_base["extraction_id"]
        assert mock_marcar_fallida.await_args.kwargs["drogueria_id"] == kwargs_base["drogueria_id"]
        mock_cerrar_sesion.assert_awaited_once()
        assert mock_cerrar_sesion.await_args.kwargs["status"] == "failed"

    @pytest.mark.asyncio
    async def test_retry_persist_first_attempt_success_no_marca_fallida(self, kwargs_base, mocker):
        """Éxito en el primer intento -> marcar_extraccion_fallida nunca se llama."""
        mocker.patch(
            "services.extraccion.background_tasks.persistir_output_final",
            new_callable=AsyncMock,
            return_value=kwargs_base["extraction_id"],
        )
        mock_marcar_fallida = mocker.patch(
            "services.extraccion.background_tasks.marcar_extraccion_fallida",
            new_callable=AsyncMock,
        )

        await _retry_persist(**kwargs_base, attempt=0, max_attempts=3)

        mock_marcar_fallida.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_retry_persist_backoff_exponencial(self, kwargs_base, mocker):
        """
        Los sleeps deben ser 2^1=2s y 2^2=4s entre intentos fallidos.

        Esquema con max_attempts=3:
          intento 0 → falla → sleep(2)
          intento 1 → falla → sleep(4)
          intento 2 → falla → ERROR (no sleep)
        """
        mocker.patch(
            "services.extraccion.background_tasks.persistir_output_final",
            new_callable=AsyncMock,
            side_effect=RuntimeError("Error"),
        )
        mock_sleep = mocker.patch(
            "services.extraccion.background_tasks.asyncio.sleep",
            new_callable=AsyncMock,
        )

        await _retry_persist(**kwargs_base, attempt=0, max_attempts=3)

        # Debe haberse llamado a sleep exactamente 2 veces: 2s y 4s
        assert mock_sleep.await_count == 2
        sleep_args = [c.args[0] for c in mock_sleep.await_args_list]
        assert sleep_args == [2, 4], (
            f"Se esperaba [2, 4] segundos de backoff, se obtuvo: {sleep_args}"
        )

    @pytest.mark.asyncio
    async def test_retry_persist_attempt_mayor_a_cero_propaga_drogueria_id(self, kwargs_base, mocker):
        """
        Cuando _retry_persist se invoca como reintento (attempt > 0 — el caso
        de la llamada recursiva tras un fallo), drogueria_id debe seguir
        llegando a persistir_output_final. Un reintento que perdiera el
        tenant terminaría persistiendo (o fallando a persistir) para la
        droguería equivocada.
        """
        extraction_uuid = uuid.uuid4()
        mock_persistir = mocker.patch(
            "services.extraccion.background_tasks.persistir_output_final",
            new_callable=AsyncMock,
            return_value=extraction_uuid,
        )
        mocker.patch("services.extraccion.background_tasks.asyncio.sleep", new_callable=AsyncMock)

        await _retry_persist(**kwargs_base, attempt=1, max_attempts=3)

        mock_persistir.assert_awaited_once()
        _, llamada_kwargs = mock_persistir.call_args
        assert llamada_kwargs["drogueria_id"] == kwargs_base["drogueria_id"]

    @pytest.mark.asyncio
    async def test_retry_persist_partial_failure(self, kwargs_base, mocker):
        """
        persistir_output_final falla 2 veces y luego tiene éxito en el
        tercer intento → retorna sin error.
        """
        extraction_uuid = uuid.uuid4()
        falla = RuntimeError("Error temporal")

        mock_persistir = mocker.patch(
            "services.extraccion.background_tasks.persistir_output_final",
            new_callable=AsyncMock,
            side_effect=[falla, falla, extraction_uuid],
        )
        mock_sleep = mocker.patch(
            "services.extraccion.background_tasks.asyncio.sleep",
            new_callable=AsyncMock,
        )

        # No debe lanzar excepción
        await _retry_persist(**kwargs_base, attempt=0, max_attempts=3)

        # Se llamó 3 veces (2 fallos + 1 éxito)
        assert mock_persistir.await_count == 3
        # Se durmió 2 veces antes de reintentar
        assert mock_sleep.await_count == 2

    @pytest.mark.asyncio
    async def test_retry_persist_con_advertencias_cierra_la_sesion_en_partial(self, kwargs_base, mocker):
        """Comparativa con bloques sin extraer (tarea 0.4): las advertencias llegan a
        persistir_output_final y la sesión se cierra en 'partial' con el mismo mensaje."""
        advertencias = ["No se pudo extraer el bloque 2 de 3."]
        mock_persistir = mocker.patch(
            "services.extraccion.background_tasks.persistir_output_final",
            new_callable=AsyncMock,
            return_value=kwargs_base["extraction_id"],
        )
        mock_cerrar_sesion = mocker.patch(
            "services.extraccion.background_tasks.cerrar_sesion",
            new_callable=AsyncMock,
        )

        await _retry_persist(**kwargs_base, advertencias=advertencias, attempt=0, max_attempts=3)

        assert mock_persistir.await_args.kwargs["advertencias"] == advertencias
        mock_cerrar_sesion.assert_awaited_once()
        assert mock_cerrar_sesion.await_args.kwargs["status"] == "partial"
        assert mock_cerrar_sesion.await_args.kwargs["error_msg"] == (
            "Extracción incompleta. No se pudo extraer el bloque 2 de 3."
        )

    @pytest.mark.asyncio
    async def test_retry_persist_sin_advertencias_cierra_la_sesion_en_completed(self, kwargs_base, mocker):
        mocker.patch(
            "services.extraccion.background_tasks.persistir_output_final",
            new_callable=AsyncMock,
            return_value=kwargs_base["extraction_id"],
        )
        mock_cerrar_sesion = mocker.patch(
            "services.extraccion.background_tasks.cerrar_sesion",
            new_callable=AsyncMock,
        )

        await _retry_persist(**kwargs_base, attempt=0, max_attempts=3)

        mock_cerrar_sesion.assert_awaited_once()
        assert mock_cerrar_sesion.await_args.kwargs == {
            "session_id": kwargs_base["session_id"], "status": "completed",
        }

    @pytest.mark.asyncio
    async def test_retry_persist_reintento_conserva_las_advertencias(self, kwargs_base, mocker):
        advertencias = ["No se pudieron extraer las páginas 14 a 28."]
        mock_persistir = mocker.patch(
            "services.extraccion.background_tasks.persistir_output_final",
            new_callable=AsyncMock,
            side_effect=[RuntimeError("temporal"), kwargs_base["extraction_id"]],
        )
        mocker.patch("services.extraccion.background_tasks.asyncio.sleep", new_callable=AsyncMock)
        mocker.patch("services.extraccion.background_tasks.cerrar_sesion", new_callable=AsyncMock)

        await _retry_persist(**kwargs_base, advertencias=advertencias, attempt=0, max_attempts=3)

        assert [c.kwargs["advertencias"] for c in mock_persistir.await_args_list] == [advertencias] * 2


class TestSchedulePersistOutputAdvertencias:
    @pytest.mark.asyncio
    async def test_schedule_persist_output_pasa_las_advertencias(self, kwargs_base):
        bg_mock = MagicMock(spec=BackgroundTasks)
        advertencias = ["No se pudo extraer el bloque 1 de 2."]

        await schedule_persist_output(bg_mock, **kwargs_base, advertencias=advertencias)

        assert bg_mock.add_task.call_args.kwargs["advertencias"] == advertencias


class TestResultadoPath:
    """La ruta del JSON de resultado completo de la comparativa (tarea 0.8) llega a
    persistir_output_final y se conserva en los reintentos."""

    @pytest.mark.asyncio
    async def test_schedule_persist_output_pasa_el_resultado_path(self, kwargs_base, tmp_path):
        bg_mock = MagicMock(spec=BackgroundTasks)
        resultado_path = tmp_path / "resultado.json"

        await schedule_persist_output(bg_mock, **kwargs_base, resultado_path=resultado_path)

        assert bg_mock.add_task.call_args.kwargs["resultado_path"] == resultado_path

    @pytest.mark.asyncio
    async def test_schedule_persist_output_sin_resultado_path_pasa_none(self, kwargs_base):
        bg_mock = MagicMock(spec=BackgroundTasks)

        await schedule_persist_output(bg_mock, **kwargs_base)

        assert bg_mock.add_task.call_args.kwargs["resultado_path"] is None

    @pytest.mark.asyncio
    async def test_retry_persist_reintento_conserva_el_resultado_path(self, kwargs_base, tmp_path, mocker):
        resultado_path = tmp_path / "resultado.json"
        mock_persistir = mocker.patch(
            "services.extraccion.background_tasks.persistir_output_final",
            new_callable=AsyncMock,
            side_effect=[RuntimeError("temporal"), kwargs_base["extraction_id"]],
        )
        mocker.patch("services.extraccion.background_tasks.asyncio.sleep", new_callable=AsyncMock)
        mocker.patch("services.extraccion.background_tasks.cerrar_sesion", new_callable=AsyncMock)

        await _retry_persist(**kwargs_base, resultado_path=resultado_path, attempt=0, max_attempts=3)

        assert [c.kwargs["resultado_path"] for c in mock_persistir.await_args_list] == [resultado_path] * 2


class TestTraza:
    """Tarea 2.5 (comparativas-agente-formatos): la traza del agente viaja con el resultado
    hasta cerrar_sesion (completed, partial y failed tras fallar la persistencia), también en
    los reintentos. Sin traza, cerrar_sesion no recibe la clave."""

    _TRAZA = {"prompt_base": "PROMPT_BASE_V1", "capas": [1, 2, 3], "rondas": {"1": 2}}

    def _mockear(self, mocker, kwargs_base, side_effect=None):
        persistir = mocker.patch(
            "services.extraccion.background_tasks.persistir_output_final",
            new_callable=AsyncMock,
            return_value=kwargs_base["extraction_id"],
            side_effect=side_effect,
        )
        mocker.patch("services.extraccion.background_tasks.asyncio.sleep", new_callable=AsyncMock)
        mocker.patch("services.extraccion.background_tasks.marcar_extraccion_fallida", new_callable=AsyncMock)
        cerrar = mocker.patch("services.extraccion.background_tasks.cerrar_sesion", new_callable=AsyncMock)
        return persistir, cerrar

    @pytest.mark.asyncio
    async def test_schedule_persist_output_pasa_la_traza(self, kwargs_base):
        bg_mock = MagicMock(spec=BackgroundTasks)

        await schedule_persist_output(bg_mock, **kwargs_base, traza=self._TRAZA)

        assert bg_mock.add_task.call_args.kwargs["traza"] == self._TRAZA

    @pytest.mark.asyncio
    async def test_schedule_persist_output_sin_traza_pasa_none(self, kwargs_base):
        bg_mock = MagicMock(spec=BackgroundTasks)

        await schedule_persist_output(bg_mock, **kwargs_base)

        assert bg_mock.add_task.call_args.kwargs["traza"] is None

    @pytest.mark.asyncio
    async def test_completed_cierra_con_la_traza(self, kwargs_base, mocker):
        _persistir, cerrar = self._mockear(mocker, kwargs_base)

        await _retry_persist(**kwargs_base, traza=self._TRAZA, attempt=0, max_attempts=3)

        cerrar.assert_awaited_once()
        assert cerrar.await_args.kwargs == {
            "session_id": kwargs_base["session_id"], "status": "completed", "traza": self._TRAZA,
        }

    @pytest.mark.asyncio
    async def test_partial_cierra_con_la_traza(self, kwargs_base, mocker):
        _persistir, cerrar = self._mockear(mocker, kwargs_base)
        advertencias = ["No se pudo extraer el bloque 2 de 3."]

        await _retry_persist(**kwargs_base, advertencias=advertencias, traza=self._TRAZA, attempt=0, max_attempts=3)

        assert cerrar.await_args.kwargs == {
            "session_id": kwargs_base["session_id"],
            "status": "partial",
            "error_msg": "Extracción incompleta. No se pudo extraer el bloque 2 de 3.",
            "traza": self._TRAZA,
        }

    @pytest.mark.asyncio
    async def test_failed_tras_agotar_reintentos_cierra_con_la_traza(self, kwargs_base, mocker):
        persistir, cerrar = self._mockear(mocker, kwargs_base, side_effect=RuntimeError("Error de BD"))

        await _retry_persist(**kwargs_base, traza=self._TRAZA, attempt=0, max_attempts=3)

        assert persistir.await_count == 3
        cerrar.assert_awaited_once()
        assert cerrar.await_args.kwargs == {
            "session_id": kwargs_base["session_id"], "status": "failed", "error_msg": "Error de BD",
            "traza": self._TRAZA,
        }

    @pytest.mark.asyncio
    async def test_persistir_none_tras_reintentos_cierra_failed_con_la_traza(self, kwargs_base, mocker):
        persistir, cerrar = self._mockear(mocker, kwargs_base)
        persistir.return_value = None

        await _retry_persist(**kwargs_base, traza=self._TRAZA, attempt=0, max_attempts=3)

        assert persistir.await_count == 3
        assert "traza" not in persistir.await_args.kwargs
        cerrar.assert_awaited_once()
        assert cerrar.await_args.kwargs == {
            "session_id": kwargs_base["session_id"], "status": "failed",
            "error_msg": "persistir_output_final retorno None sin excepcion", "traza": self._TRAZA,
        }

    @pytest.mark.asyncio
    async def test_reintento_conserva_la_traza(self, kwargs_base, mocker):
        persistir, cerrar = self._mockear(
            mocker, kwargs_base, side_effect=[RuntimeError("temporal"), kwargs_base["extraction_id"]],
        )

        await _retry_persist(**kwargs_base, traza=self._TRAZA, attempt=0, max_attempts=3)

        assert persistir.await_count == 2
        assert cerrar.await_args.kwargs["status"] == "completed"
        assert cerrar.await_args.kwargs["traza"] == self._TRAZA

    @pytest.mark.asyncio
    async def test_failed_sin_traza_no_manda_la_clave(self, kwargs_base, mocker):
        _persistir, cerrar = self._mockear(mocker, kwargs_base, side_effect=RuntimeError("Error de BD"))

        await _retry_persist(**kwargs_base, attempt=0, max_attempts=3)

        assert cerrar.await_args.kwargs == {
            "session_id": kwargs_base["session_id"], "status": "failed", "error_msg": "Error de BD",
        }

    @pytest.mark.asyncio
    async def test_la_traza_no_llega_a_persistir_output_final(self, kwargs_base, mocker):
        persistir, _cerrar = self._mockear(mocker, kwargs_base)

        await _retry_persist(**kwargs_base, traza=self._TRAZA, attempt=0, max_attempts=3)

        assert "traza" not in persistir.await_args.kwargs
