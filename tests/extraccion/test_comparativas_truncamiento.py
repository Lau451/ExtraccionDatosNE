"""A truncated Gemini answer splits the block recursively down to one renglón, in both the
markdown flow and the page flow, and every part keeps the table headers and the provider list
(task 0.5 of comparativas-agente-formatos)."""
from pathlib import Path
from unittest.mock import patch

import pytest

from services.extraccion import robot_comparativas as rc
from services.extraccion.gemini_errors import GeminiTruncationError

_ENCABEZADO = "| Renglon | Descripcion | Cantidad |\n|---|---|---|"
_PROVEEDORES = "| Proveedores | Prov A | Prov B |"


def _renglon(n: int) -> str:
    return f"| {n} | Prod {n} | 10 |\n| | Prov A | {n},00 |"


def _bloque(*numeros: int) -> str:
    """Markdown block with the headers, the provider list and the given renglones."""
    return "\n".join([_ENCABEZADO, _PROVEEDORES] + [_renglon(n) for n in numeros])


def _datos(*numeros: int, proveedores=("Prov A",)) -> dict:
    return {
        "proveedores": list(proveedores),
        "renglones": [
            {"renglon": n, "descripcion": f"Prod {n}", "proveedores_precios": {}} for n in numeros
        ],
    }


def _gemini_por_chunk(respuestas: dict, llamadas: list):
    """Answers per chunk text (chunks run in parallel, so call order is not fixed)."""
    def llamar(prompt, chunk):
        llamadas.append(chunk)
        respuesta = respuestas[chunk]
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta
    return llamar


def test_truncated_block_is_split_recursively_and_merged_in_order():
    truncado = GeminiTruncationError("MAX_TOKENS")
    respuestas = {
        _bloque(1, 2, 3, 4): truncado,
        _bloque(1, 2): truncado,
        _bloque(1): _datos(1, proveedores=("Prov A",)),
        _bloque(2): _datos(2, proveedores=("Prov B", "Prov A")),
        _bloque(3, 4): _datos(3, 4, proveedores=("Prov B",)),
    }
    llamadas: list = []
    with patch.object(rc, "_llamar_gemini_json", side_effect=_gemini_por_chunk(respuestas, llamadas)):
        resultado = rc._process_chunk("prompt", _bloque(1, 2, 3, 4), 1, 1)

    assert [r["renglon"] for r in resultado["renglones"]] == [1, 2, 3, 4]
    assert resultado["proveedores"] == ["Prov A", "Prov B"]
    assert sorted(llamadas) == sorted(respuestas)


def test_each_half_keeps_the_headers_and_the_provider_list():
    assert rc._split_chunk_in_half(_bloque(1, 2, 3, 4)) == [_bloque(1, 2), _bloque(3, 4)]
    assert rc._split_chunk_in_half(_bloque(1, 2, 3)) == [_bloque(1), _bloque(2, 3)]


def test_part_with_one_renglon_that_still_truncates_keeps_the_sibling_parts():
    truncado = GeminiTruncationError("MAX_TOKENS")
    respuestas = {
        _bloque(1, 2, 3): truncado,
        _bloque(1): _datos(1),
        _bloque(2, 3): truncado,
        _bloque(2): truncado,
        _bloque(3): _datos(3, proveedores=("Prov B",)),
    }
    llamadas: list = []
    with patch.object(rc, "_llamar_gemini_json", side_effect=_gemini_por_chunk(respuestas, llamadas)):
        resultado = rc._process_chunk("prompt", _bloque(1, 2, 3), 1, 1)

    assert [r["renglon"] for r in resultado["renglones"]] == [1, 3]
    assert resultado["proveedores"] == ["Prov A", "Prov B"]
    assert resultado["partes_fallidas"] == 1
    assert sorted(llamadas) == sorted(respuestas)


def test_block_whose_parts_all_truncate_is_reraised():
    truncado = GeminiTruncationError("MAX_TOKENS")
    respuestas = {_bloque(1, 2): truncado, _bloque(1): truncado, _bloque(2): truncado}
    llamadas: list = []
    with patch.object(rc, "_llamar_gemini_json", side_effect=_gemini_por_chunk(respuestas, llamadas)), \
         pytest.raises(GeminiTruncationError):
        rc._process_chunk("prompt", _bloque(1, 2), 1, 1)

    assert sorted(llamadas) == sorted(respuestas)


def test_unsplittable_truncated_block_is_reraised_after_one_call():
    llamadas: list = []
    respuestas = {_bloque(1): GeminiTruncationError("MAX_TOKENS")}
    with patch.object(rc, "_llamar_gemini_json", side_effect=_gemini_por_chunk(respuestas, llamadas)), \
         pytest.raises(GeminiTruncationError):
        rc._process_chunk("prompt", _bloque(1), 1, 1)

    assert llamadas == [_bloque(1)]


def test_page_chunk_is_split_recursively_on_truncation(tmp_path):
    truncado = GeminiTruncationError("MAX_TOKENS")
    respuestas = {
        _bloque(1, 2, 3, 4): truncado,
        _bloque(1, 2): _datos(1, 2),
        _bloque(3, 4): truncado,
        _bloque(3): _datos(3, proveedores=("Prov B",)),
        _bloque(4): _datos(4),
    }
    llamadas: list = []
    with patch("services.extraccion.parsers.parse_document", return_value=_bloque(1, 2, 3, 4)), \
         patch.object(rc, "_llamar_gemini_json", side_effect=_gemini_por_chunk(respuestas, llamadas)):
        resultado = rc._procesar_chunk_pdf(tmp_path / "chunk.pdf", 1, 1, "prompt")

    assert [r["renglon"] for r in resultado["renglones"]] == [1, 2, 3, 4]
    assert resultado["proveedores"] == ["Prov A", "Prov B"]
    assert sorted(llamadas) == sorted(respuestas)


def test_block_without_truncation_calls_gemini_once():
    llamadas: list = []
    respuestas = {_bloque(1, 2): _datos(1, 2)}
    with patch.object(rc, "_llamar_gemini_json", side_effect=_gemini_por_chunk(respuestas, llamadas)):
        resultado = rc._process_chunk("prompt", _bloque(1, 2), 1, 1)

    assert resultado == _datos(1, 2)
    assert llamadas == [_bloque(1, 2)]


def test_page_chunk_without_truncation_calls_gemini_once(tmp_path):
    llamadas: list = []
    respuestas = {_bloque(1, 2): _datos(1, 2)}
    with patch("services.extraccion.parsers.parse_document", return_value=_bloque(1, 2)), \
         patch.object(rc, "_llamar_gemini_json", side_effect=_gemini_por_chunk(respuestas, llamadas)):
        resultado = rc._procesar_chunk_pdf(tmp_path / "chunk.pdf", 1, 1, "prompt")

    assert resultado == _datos(1, 2)
    assert llamadas == [_bloque(1, 2)]


def _extraer_markdown(respuestas: dict, bloques: list[str], session_id=None) -> dict:
    with patch.object(rc, "_split_markdown_chunks", return_value=bloques), \
         patch.object(rc, "_llamar_gemini_json", side_effect=_gemini_por_chunk(respuestas, [])):
        return rc._extraer_comparativa(
            "x" * (rc._CHUNK_THRESHOLD + 1), Path("doc.pdf"),
            session_id=session_id, drogueria_id="d1" if session_id else None,
        )


def test_markdown_extraction_keeps_partial_block_and_warns():
    truncado = GeminiTruncationError("MAX_TOKENS")
    respuestas = {
        _bloque(1): _datos(1),
        _bloque(2, 3): truncado,
        _bloque(2): _datos(2),
        _bloque(3): truncado,
    }
    with patch.object(rc, "guardar_chunk") as guardar:
        resultado = _extraer_markdown(respuestas, [_bloque(1), _bloque(2, 3)], session_id="s1")

    assert [r["renglon"] for r in resultado["renglones"]] == [1, 2]
    assert resultado["proveedores"] == ["Prov A"]
    assert resultado["advertencias"] == ["Se extrajo solo parte del bloque 2 de 2."]
    guardados = {c.kwargs["chunk_num"]: c.kwargs["resultado_json"] for c in guardar.call_args_list}
    assert guardados == {0: _datos(1), 1: _datos(2)}


def test_markdown_extraction_reports_block_with_no_part_extracted():
    truncado = GeminiTruncationError("MAX_TOKENS")
    respuestas = {_bloque(1): _datos(1), _bloque(2, 3): truncado, _bloque(2): truncado, _bloque(3): truncado}
    resultado = _extraer_markdown(respuestas, [_bloque(1), _bloque(2, 3)])

    assert [r["renglon"] for r in resultado["renglones"]] == [1]
    assert resultado["advertencias"] == ["No se pudo extraer el bloque 2 de 2."]


def _extraer_paginas(tmp_path, respuestas: dict) -> dict:
    """Page flow with two page-chunks: p1 parses to _bloque(1), p2 to _bloque(2, 3)."""
    p1, p2 = tmp_path / "p1.pdf", tmp_path / "p2.pdf"
    markdown = {p1: _bloque(1), p2: _bloque(2, 3)}
    with patch.object(rc, "_split_pdf_by_pages", return_value=[(p1, 1, 15), (p2, 14, 28)]), \
         patch("services.extraccion.parsers.parse_document", side_effect=lambda ruta: markdown[ruta]), \
         patch.object(rc, "_llamar_gemini_json", side_effect=_gemini_por_chunk(respuestas, [])):
        return rc._extraer_comparativa_por_paginas(Path("grande.pdf"))


def test_page_extraction_keeps_partial_page_chunk_and_warns(tmp_path):
    truncado = GeminiTruncationError("MAX_TOKENS")
    respuestas = {
        _bloque(1): _datos(1),
        _bloque(2, 3): truncado,
        _bloque(2): truncado,
        _bloque(3): _datos(3),
    }
    resultado = _extraer_paginas(tmp_path, respuestas)

    assert [r["renglon"] for r in resultado["renglones"]] == [1, 3]
    assert resultado["proveedores"] == ["Prov A"]
    assert resultado["advertencias"] == ["Se extrajo solo parte de las páginas 14 a 28."]


def test_page_extraction_reports_page_chunk_with_no_part_extracted(tmp_path):
    truncado = GeminiTruncationError("MAX_TOKENS")
    respuestas = {_bloque(1): _datos(1), _bloque(2, 3): truncado, _bloque(2): truncado, _bloque(3): truncado}
    resultado = _extraer_paginas(tmp_path, respuestas)

    assert [r["renglon"] for r in resultado["renglones"]] == [1]
    assert resultado["advertencias"] == ["No se pudieron extraer las páginas 14 a 28."]
