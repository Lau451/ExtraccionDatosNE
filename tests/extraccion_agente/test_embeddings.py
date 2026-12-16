"""Task 3.7 T2 (odd/tasks/comparativas-3-7-similitud.md, S6, L5): the embedding of a profile description with
gemini-embedding-2 at 768 dimensions, the task as an instruction in the text (no task_type), and the pgvector text
literal. A fake client: no test calls Gemini."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.extraccion.comparativas_agente import embeddings


class _FakeModels:
    def __init__(self, valores):
        self.valores = valores
        self.llamadas: list[dict] = []

    def embed_content(self, **kwargs):
        self.llamadas.append(kwargs)
        return SimpleNamespace(embeddings=[SimpleNamespace(values=list(self.valores))])


def _cliente(valores):
    return SimpleNamespace(models=_FakeModels(valores))


def test_constantes_del_modelo():
    assert embeddings.MODELO_EMBEDDING == "gemini-embedding-2"
    assert embeddings.DIMENSION_EMBEDDING == 768


def test_texto_para_embeber_lleva_la_tarea_como_instruccion():
    assert embeddings.texto_para_embeber("layout: mixto") == "task: sentence similarity | query: layout: mixto"


def test_embeber_descripcion_llama_al_modelo_con_768_dimensiones_y_sin_task_type():
    valores = [0.01 * i for i in range(768)]
    cliente = _cliente(valores)

    resultado = embeddings.embeber_descripcion("clase_documento: comparativa\nlayout: mixto", cliente=cliente)

    assert resultado == valores
    [llamada] = cliente.models.llamadas
    assert llamada["model"] == "gemini-embedding-2"
    assert llamada["contents"] == "task: sentence similarity | query: clase_documento: comparativa\nlayout: mixto"
    assert llamada["config"].output_dimensionality == 768
    assert llamada["config"].task_type is None


@pytest.mark.parametrize("largo", [0, 767, 769, 3072])
def test_un_vector_de_otro_largo_es_un_error(largo):
    with pytest.raises(ValueError, match=f"embedding de {largo} dimensiones, se esperaban 768"):
        embeddings.embeber_descripcion("d", cliente=_cliente([0.5] * largo))


def test_sin_cliente_usa_el_siguiente_cliente_de_gemini(monkeypatch):
    from services.extraccion import config

    cliente = _cliente([0.0] * 768)
    monkeypatch.setattr(config, "get_next_client", lambda: cliente)

    assert embeddings.embeber_descripcion("d") == [0.0] * 768
    assert len(cliente.models.llamadas) == 1


def test_vector_literal_es_el_texto_de_entrada_de_pgvector():
    assert embeddings.vector_literal([1, 0.5, -0.25]) == "[1.0,0.5,-0.25]"
    assert embeddings.vector_literal([]) == "[]"
    assert embeddings.vector_literal([1e-07]) == "[1e-07]"
