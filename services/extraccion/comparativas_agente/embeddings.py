"""Embedding of a format's profile description (comparativas-agente-formatos task 3.7, odd
comparativas-3-7-similitud S6, L5): gemini-embedding-2 at DIMENSION_EMBEDDING dimensions (truncated dimensions come
normalized), no task_type: the task goes as an instruction in the text, the same symmetric prefix on the stored and
on the query side. formatos_documento.embedding_modelo names MODELO_EMBEDDING; only rows of the current model are
compared (the spaces of two models are incompatible).

vector_literal is the text input of pgvector ("[v1,v2,...]"), for the RPC parameter and the column.
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

from google.genai import types

MODELO_EMBEDDING = "gemini-embedding-2"
DIMENSION_EMBEDDING = 768


def texto_para_embeber(descripcion: str) -> str:
    """The text the model embeds: the sentence similarity task as an instruction, then the description."""
    return f"task: sentence similarity | query: {descripcion}"


def embeber_descripcion(descripcion: str, *, cliente: Optional[Any] = None) -> list[float]:
    """The embedding of a profile description (memoria.describir_perfil). cliente defaults to the next Gemini
    client of the rotation. Raises ValueError when the vector does not have DIMENSION_EMBEDDING values; Gemini
    errors propagate (the caller degrades)."""
    if cliente is None:
        # Lazy import: config builds the Gemini clients from the settings.
        from services.extraccion.config import get_next_client  # noqa: PLC0415

        cliente = get_next_client()
    resultado = cliente.models.embed_content(
        model=MODELO_EMBEDDING,
        contents=texto_para_embeber(descripcion),
        config=types.EmbedContentConfig(output_dimensionality=DIMENSION_EMBEDDING),
    )
    valores = [float(valor) for valor in resultado.embeddings[0].values]
    if len(valores) != DIMENSION_EMBEDDING:
        raise ValueError(f"embedding de {len(valores)} dimensiones, se esperaban {DIMENSION_EMBEDDING}")
    return valores


def vector_literal(valores: Iterable[float]) -> str:
    """pgvector's text input: "[v1,v2,...]" with each value as Python's shortest float repr."""
    return "[" + ",".join(repr(float(valor)) for valor in valores) + "]"
