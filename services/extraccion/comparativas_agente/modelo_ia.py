"""Gemini models of the comparativas agent (task 1.27), separate from config.PRIMARY_MODEL /
FALLBACK_MODEL, which the other extractors keep (gemini-2.5-flash).

Chosen in task 1.26 (measurement linea_base/20261119-162906): gemini-3.8-flash with LOW
thinking (it rejects MINIMAL with 400 INVALID_ARGUMENT) and, if it fails, gemini-3-flash-preview
with MINIMAL. Both are Gemini 3: no thinking_budget=0 / temperature=0 (that is the 2.5 config).
"""

from google.genai import types

MODELO_PRINCIPAL = "gemini-3.8-flash"
MODELO_RESPALDO = "gemini-3-flash-preview"

THINKING_PRINCIPAL = types.ThinkingLevel.LOW
THINKING_RESPALDO = types.ThinkingLevel.MINIMAL


def config_json(schema: types.Schema, max_output_tokens: int, *, respaldo: bool = False) -> types.GenerateContentConfig:
    """JSON config for the principal model, or for the fallback with respaldo=True."""
    return types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=schema,
        thinking_config=types.ThinkingConfig(
            thinking_level=THINKING_RESPALDO if respaldo else THINKING_PRINCIPAL
        ),
        max_output_tokens=max_output_tokens,
    )
