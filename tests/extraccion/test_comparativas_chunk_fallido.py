"""A comparativa chunk that fails is reported as a warning instead of being replaced by an
empty result, so the extraction can end in 'partial' (task 0.4 of comparativas-agente-formatos)."""
from pathlib import Path
from unittest.mock import patch

import pytest
from pypdf import PdfWriter

from services.extraccion import robot_comparativas as rc
from services.extraccion.gemini_errors import GeminiTruncationError


def _datos(renglon: int) -> dict:
    return {
        "proveedores": ["Prov A"],
        "renglones": [{"renglon": renglon, "descripcion": f"Prod {renglon}", "proveedores_precios": {}}],
    }


def _gemini_por_chunk(respuestas: dict):
    """Answers per chunk text (chunks run in parallel, so call order is not fixed)."""
    def llamar(prompt, chunk):
        respuesta = respuestas[chunk]
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta
    return llamar


def _markdown_grande() -> str:
    return "x" * (rc._CHUNK_THRESHOLD + 1)


def test_failed_markdown_chunk_is_reported_and_the_other_chunks_are_kept():
    respuestas = {"c1": _datos(1), "c2": RuntimeError("Gemini caido"), "c3": _datos(3)}
    with patch.object(rc, "_split_markdown_chunks", return_value=["c1", "c2", "c3"]), \
         patch.object(rc, "_llamar_gemini_json", side_effect=_gemini_por_chunk(respuestas)):
        resultado = rc._extraer_comparativa(_markdown_grande(), Path("doc.pdf"))

    assert [r["renglon"] for r in resultado["renglones"]] == [1, 3]
    assert resultado["proveedores"] == ["Prov A"]
    assert resultado["advertencias"] == ["No se pudo extraer el bloque 2 de 3."]


def test_markdown_extraction_without_failures_has_no_warnings():
    respuestas = {"c1": _datos(1), "c2": _datos(2)}
    with patch.object(rc, "_split_markdown_chunks", return_value=["c1", "c2"]), \
         patch.object(rc, "_llamar_gemini_json", side_effect=_gemini_por_chunk(respuestas)):
        resultado = rc._extraer_comparativa(_markdown_grande(), Path("doc.pdf"))

    assert [r["renglon"] for r in resultado["renglones"]] == [1, 2]
    assert resultado["advertencias"] == []


def test_truncated_chunk_that_cannot_be_split_counts_as_failed():
    respuestas = {"c1": _datos(1), "c2": GeminiTruncationError("MAX_TOKENS")}
    with patch.object(rc, "_split_markdown_chunks", return_value=["c1", "c2"]), \
         patch.object(rc, "_split_chunk_in_half", return_value=["c2"]), \
         patch.object(rc, "_llamar_gemini_json", side_effect=_gemini_por_chunk(respuestas)):
        resultado = rc._extraer_comparativa(_markdown_grande(), Path("doc.pdf"))

    assert [r["renglon"] for r in resultado["renglones"]] == [1]
    assert resultado["advertencias"] == ["No se pudo extraer el bloque 2 de 2."]


def test_all_chunks_failing_still_fails_as_before():
    respuestas = {"c1": RuntimeError("x"), "c2": RuntimeError("y")}
    with patch.object(rc, "_split_markdown_chunks", return_value=["c1", "c2"]), \
         patch.object(rc, "_llamar_gemini_json", side_effect=_gemini_por_chunk(respuestas)):
        with pytest.raises(rc.NoProvidersDetectedError):
            rc._extraer_comparativa(_markdown_grande(), Path("doc.pdf"))


def test_failed_page_chunk_is_reported_with_its_pages(tmp_path):
    p1, p2, p3 = tmp_path / "p1.pdf", tmp_path / "p2.pdf", tmp_path / "p3.pdf"
    for p in (p1, p2, p3):
        p.write_bytes(b"pdf")
    respuestas = {p1: _datos(1), p2: RuntimeError("Gemini caido"), p3: _datos(3)}

    def procesar(chunk_path, chunk_idx, total, prompt):
        respuesta = respuestas[chunk_path]
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta

    with patch.object(rc, "_split_pdf_by_pages", return_value=[(p1, 1, 15), (p2, 14, 28), (p3, 27, 30)]), \
         patch.object(rc, "_procesar_chunk_pdf", side_effect=procesar):
        resultado = rc._extraer_comparativa_por_paginas(Path("grande.pdf"))

    assert [r["renglon"] for r in resultado["renglones"]] == [1, 3]
    assert resultado["advertencias"] == ["No se pudieron extraer las páginas 14 a 28."]
    assert not any(p.exists() for p in (p1, p2, p3))


def test_split_pdf_by_pages_returns_the_page_range_of_each_chunk(tmp_path):
    writer = PdfWriter()
    for _ in range(25):
        writer.add_blank_page(width=100, height=100)
    pdf = tmp_path / "doc.pdf"
    with open(pdf, "wb") as f:
        writer.write(f)

    chunks = rc._split_pdf_by_pages(pdf, pages_per_chunk=10, overlap=2)
    try:
        assert [(primera, ultima) for _, primera, ultima in chunks] == [(1, 10), (9, 18), (17, 25)]
    finally:
        for ruta, _, _ in chunks:
            ruta.unlink(missing_ok=True)


@pytest.fixture
def pipeline(tmp_path):
    archivo = tmp_path / "CLI_comparativa.pdf"
    archivo.write_bytes(b"fake pdf")
    csv_destino = tmp_path / "CLI_comparativa.csv"
    datos = {
        "proveedores": ["Farmex"],
        "renglones": [{
            "renglon": 1,
            "descripcion": "AMOXICILINA 500MG",
            "proveedores_precios": {"Farmex": {"precio": "15.00", "marca": "BAYER"}},
        }],
        "advertencias": ["No se pudo extraer el bloque 2 de 3."],
    }
    with patch("services.extraccion.parsers.parse_document", return_value="## Markdown"), \
         patch.object(rc, "_guardar_docling_output"), \
         patch.object(rc, "_extraer_comparativa", return_value=datos) as p_extraer, \
         patch.object(rc, "_escribir_csv", return_value=csv_destino), \
         patch.object(rc, "_mover_a_procesados"):
        yield {"archivo": archivo, "csv_destino": csv_destino, "extraer": p_extraer}


def test_procesar_comparativa_returns_the_csv_and_the_warnings(pipeline):
    resultado = rc.procesar_comparativa(pipeline["archivo"], "CLI_comparativa.pdf")

    assert resultado.csv_path == pipeline["csv_destino"]
    assert resultado.advertencias == ["No se pudo extraer el bloque 2 de 3."]


def test_procesar_comparativa_without_failures_returns_no_warnings(pipeline):
    datos = dict(pipeline["extraer"].return_value, advertencias=[])
    pipeline["extraer"].return_value = datos

    resultado = rc.procesar_comparativa(pipeline["archivo"], "CLI_comparativa.pdf")

    assert resultado.advertencias == []
