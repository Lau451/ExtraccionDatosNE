"""COMPARATIVAS_AGENTE switches the comparativas flow to the new agent (off|on, default off)."""
import logging

import pytest

from services.extraccion import config


def test_agent_is_off_when_the_variable_is_not_set(monkeypatch):
    monkeypatch.delenv("COMPARATIVAS_AGENTE", raising=False)
    assert config.comparativas_agente_activo() is False


@pytest.mark.parametrize("valor", ["on", "ON", " On "])
def test_agent_is_on_when_the_variable_says_on(monkeypatch, valor):
    monkeypatch.setenv("COMPARATIVAS_AGENTE", valor)
    assert config.comparativas_agente_activo() is True


@pytest.mark.parametrize("valor", ["off", "OFF", ""])
def test_agent_is_off_when_the_variable_says_off(monkeypatch, valor, caplog):
    monkeypatch.setenv("COMPARATIVAS_AGENTE", valor)
    with caplog.at_level(logging.WARNING, logger="services.extraccion.config"):
        assert config.comparativas_agente_activo() is False
    assert caplog.records == []


@pytest.mark.parametrize("valor", ["true", "1", "si"])
def test_unknown_value_keeps_the_agent_off_and_warns(monkeypatch, valor, caplog):
    monkeypatch.setenv("COMPARATIVAS_AGENTE", valor)
    with caplog.at_level(logging.WARNING, logger="services.extraccion.config"):
        assert config.comparativas_agente_activo() is False
    assert any("COMPARATIVAS_AGENTE" in r.getMessage() for r in caplog.records)
