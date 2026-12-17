"""Task 3.9b T3 (odd/tasks/comparativas-3-9b-aviso-formatos.md, S4, S6): validating an extraction runs the
unclassified-format detector for its droguería with the same service client, and a detector failure never changes
the validation. Repository mocked as in test_extraccion_correcciones.py, no database."""

import logging

from services.presupuestacion.extraccion import service
from tests.extraccion.test_extraccion_correcciones import _CSV, _Entorno, _escribir_csv, _resultado_esperado, _validar


def test_validar_corre_el_detector_de_la_drogueria_con_el_mismo_cliente(tmp_path, monkeypatch):
    _Entorno(monkeypatch, _escribir_csv(tmp_path, _CSV))
    llamadas = []
    monkeypatch.setattr(service, "detectar_formatos_sin_clasificar",
                        lambda client, **kwargs: llamadas.append((client, kwargs)))

    resultado = _validar()

    assert resultado.model_dump() == _resultado_esperado()
    assert llamadas == [("service-client", {"drogueria_id": "drogueria-1"})]


def test_si_el_detector_falla_la_validacion_no_cambia(tmp_path, monkeypatch, caplog):
    entorno = _Entorno(monkeypatch, _escribir_csv(tmp_path, _CSV))

    def _falla(_client, **_kwargs):
        raise RuntimeError("vista caída")

    monkeypatch.setattr(service, "detectar_formatos_sin_clasificar", _falla)

    with caplog.at_level(logging.ERROR, logger=service.logger.name):
        resultado = _validar()

    assert resultado.model_dump() == _resultado_esperado()
    assert entorno.actualizaciones[0]["validado"] is True
    [registro] = [r for r in caplog.records if "formatos sin clasificar" in r.getMessage()]
    assert registro.levelno == logging.ERROR
    assert "drogueria_id=drogueria-1" in registro.getMessage()
    assert "vista caída" in str(registro.exc_info[1])
