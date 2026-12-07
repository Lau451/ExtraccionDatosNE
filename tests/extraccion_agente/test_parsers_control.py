"""Control del parser y clase "texto girado o superpuesto" (openspec comparativas-agente-formatos, 1.33a).

Solo `parse_document_fragmentos` (PDF nativo, `_extract_native_pdf_fragmentos`):
- los caracteres con giro que no es múltiplo de 90° (sellos de firma, marcas de agua) se descartan antes
  de extraer; el texto girado 90° se conserva;
- cada página se controla: los precios (`$`) del texto crudo tienen que estar en el fragmento; si faltan,
  el fragmento queda marcado con la cantidad perdida (`precios_perdidos`) y se registra un aviso.
"""

import logging
from pathlib import Path

import pytest

from services.extraccion import parsers
from services.extraccion.parsers import Fragmento, parse_document_fragmentos, precios_perdidos

FILAS = [
    ["Renglon", "Proveedor", "Descripcion", "Precio"],
    ["1", "DROGUERIA ALFA", "PARACETAMOL 500MG", "$ 4.087,97"],
    ["2", "DROGUERIA BETA", "IBUPROFENO 400MG", "$ 161,53"],
    ["3", "DROGUERIA GAMA", "AMOXICILINA 500MG", "$ 1.625.000,00"],
]

# Fragmento de la página sin sello, el mismo que daba el parser antes de 1.33a.
TEXTO_TABLA = (
    "Comparativa de precios - Licitacion 12/26\n\n"
    "| Renglon | Proveedor | Descripcion | Precio |\n"
    "| --- | --- | --- | --- |\n"
    "| 1 | DROGUERIA ALFA | PARACETAMOL 500MG | $ 4.087,97 |\n"
    "| 2 | DROGUERIA BETA | IBUPROFENO 400MG | $ 161,53 |\n"
    "| 3 | DROGUERIA GAMA | AMOXICILINA 500MG | $ 1.625.000,00 |"
)


def _generar_pdf_tabla(destino: Path, sello: bool = False, giro_encabezado: int | None = None) -> None:
    """Título y tabla con precios; opcionalmente un sello girado 45° encima de la tabla
    o un encabezado girado `giro_encabezado` grados en el margen izquierdo."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

    def dibujar(lienzo, _doc):
        if sello:
            lienzo.saveState()
            lienzo.translate(150, 600)
            lienzo.rotate(45)
            lienzo.setFont("Helvetica-Bold", 14)
            lienzo.drawString(0, 0, "FIRMADO DIGITALMENTE POR XYZ QWERTY")
            lienzo.restoreState()
        if giro_encabezado is not None:
            lienzo.saveState()
            lienzo.translate(30, 400)
            lienzo.rotate(giro_encabezado)
            lienzo.setFont("Helvetica", 10)
            lienzo.drawString(0, 0, "ANEXO VERTICAL")
            lienzo.restoreState()

    tabla = Table(FILAS)
    tabla.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black)]))
    doc = SimpleDocTemplate(str(destino), pagesize=A4)
    estilos = getSampleStyleSheet()
    doc.build(
        [Paragraph("Comparativa de precios - Licitacion 12/26", estilos["Normal"]), tabla],
        onFirstPage=dibujar,
    )


@pytest.fixture
def sin_servicios(monkeypatch):
    def no_llamar(*args, **kwargs):
        raise AssertionError("no debe llamar a Docling ni a Gemini")

    monkeypatch.setattr(parsers, "_docling_convert", no_llamar)
    monkeypatch.setattr(parsers, "_parse_image", no_llamar)


class TestTextoGirado:
    def test_pagina_sin_sello_da_el_mismo_fragmento_que_antes(self, tmp_path, sin_servicios):
        pdf = tmp_path / "limpio.pdf"
        _generar_pdf_tabla(pdf)
        assert parse_document_fragmentos(pdf) == [Fragmento(paginas=(1, 1), hoja=None, texto=TEXTO_TABLA)]

    def test_sello_a_45_grados_se_descarta(self, tmp_path, sin_servicios):
        pdf = tmp_path / "sellado.pdf"
        _generar_pdf_tabla(pdf, sello=True)
        import pdfplumber

        with pdfplumber.open(str(pdf)) as abierto:  # el sello está en la capa de texto
            assert "Q" in {c["text"] for c in abierto.pages[0].chars}
        fragmentos = parse_document_fragmentos(pdf)
        assert fragmentos == [Fragmento(paginas=(1, 1), hoja=None, texto=TEXTO_TABLA)]
        assert not set("QWYZ") & set(fragmentos[0].texto)

    # el texto vertical sale como lo daba el parser antes de 1.33a
    @pytest.mark.parametrize("giro, vertical", [(90, "LACITREV\nOXENA"), (270, "ANEXO\nVERTICAL")])
    def test_texto_girado_90_grados_se_conserva(self, tmp_path, sin_servicios, giro, vertical):
        pdf = tmp_path / "vertical.pdf"
        _generar_pdf_tabla(pdf, giro_encabezado=giro)
        assert parse_document_fragmentos(pdf)[0].texto == f"{TEXTO_TABLA}\n\n{vertical}"


class TestControlDePrecios:
    def test_precios_perdidos_cuenta_los_que_faltan_como_multiconjunto(self):
        crudo = "Item 1 $ 4 .087,97 TEVA $ 1 61,53 otro $ 161,53 total $1.625.000,00"
        assert precios_perdidos(crudo, crudo) == 0
        assert precios_perdidos(crudo, "| $ 4.087,97 | $ 161,53 | $ 1.625.000,00 |") == 1
        assert precios_perdidos(crudo, "| TEVA | |") == 4
        assert precios_perdidos(crudo, "") == 4
        assert precios_perdidos("sin precios 8000 8000 364,78", "") == 0

    def test_pagina_limpia_no_queda_marcada(self, tmp_path, sin_servicios, caplog):
        pdf = tmp_path / "limpio.pdf"
        _generar_pdf_tabla(pdf)
        with caplog.at_level(logging.WARNING, logger=parsers.logger.name):
            fragmentos = parse_document_fragmentos(pdf)
        assert [f.precios_perdidos for f in fragmentos] == [0]
        assert "precios" not in caplog.text

    def test_pagina_que_pierde_precios_queda_marcada(self, tmp_path, sin_servicios, monkeypatch, caplog):
        pdf = tmp_path / "pierde.pdf"
        _generar_pdf_tabla(pdf)
        original = parsers._page_text_and_tables

        def sin_una_columna(page, found_tables, *args, **kwargs):
            return original(page, found_tables, *args, **kwargs).replace("$ 161,53", "").replace("$ 4.087,97", "")

        monkeypatch.setattr(parsers, "_page_text_and_tables", sin_una_columna)
        with caplog.at_level(logging.WARNING, logger=parsers.logger.name):
            fragmentos = parse_document_fragmentos(pdf)
        assert [f.precios_perdidos for f in fragmentos] == [2]
        assert "page=1" in caplog.text and "lost=2" in caplog.text and "raw=3" in caplog.text
