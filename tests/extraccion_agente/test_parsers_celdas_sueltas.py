"""Clase "caracteres dentro del recuadro de la tabla y fuera de toda celda"
(openspec comparativas-agente-formatos, tarea 1.33b).

Solo `parse_document_fragmentos` (PDF nativo, `_page_text_and_tables`). Cuando una columna tiene bordes
verticales pero no horizontales, `find_tables()` no arma sus celdas: `extract()` da `None` y el texto
queda dentro del recuadro de la tabla, fuera de toda celda. Esos caracteres:
- si caen en una sola fila y una sola columna y esa celda está vacía, van a esa celda;
- si no (una sub-tabla que abarca varias filas), van como texto después de la tabla.
Las tablas sin caracteres sueltos salen igual que antes.
"""

from pathlib import Path

import pytest

from services.extraccion import parsers
from services.extraccion.parsers import Fragmento, parse_document_fragmentos

ALTO_A4 = 841.89


def _lineas(lienzo, horizontales, verticales) -> None:
    for y, x0, x1 in horizontales:
        lienzo.line(x0, y, x1, y)
    for x, y0, y1 in verticales:
        lienzo.line(x, y0, x, y1)


def _generar_pdf_columna_sin_horizontales(destino: Path) -> None:
    """Tabla con bordes; la última columna (BETA) tiene bordes verticales pero, debajo del encabezado,
    ninguna línea horizontal: pdfplumber no arma esas celdas y sus precios quedan sueltos."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    xs = [60, 110, 260, 360, 460]
    lienzo = canvas.Canvas(str(destino), pagesize=A4)
    lienzo.setFont("Helvetica", 9)
    lienzo.drawString(60, 780, "Comparativa de precios - Licitacion 12/26")
    _lineas(
        lienzo,
        [(760, 60, 460), (740, 60, 460), (720, 60, 360), (700, 60, 360), (680, 60, 360)],
        [(x, 680, 760) for x in xs],
    )
    filas = [
        (746, ["Renglon", "Descripcion", "ALFA", "BETA"]),
        (726, ["1", "PARACETAMOL 500MG", "$ 100,00", "$ 4.087,97"]),
        (706, ["2", "IBUPROFENO 400MG", "$ 200,00", "$ 161,53"]),
        (686, ["3", "AMOXICILINA 500MG", "$ 300,00", "$ 1.625.000,00"]),
    ]
    for y, textos in filas:
        for x, texto in zip(xs, textos):
            lienzo.drawString(x + 4, y, texto)
    lienzo.showPage()
    lienzo.save()


def _generar_pdf_subtabla_en_celda_combinada(destino: Path) -> None:
    """Formato Bionexo: la columna "Respuestas" es una sub-tabla dentro de una celda combinada (sin
    borde inferior en esa columna); el renglón también abarca varias filas de "Producto"."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    lienzo = canvas.Canvas(str(destino), pagesize=A4)
    lienzo.setFont("Helvetica", 9)
    _lineas(
        lienzo,
        [(760, 60, 520), (745, 60, 520), (720, 100, 220), (690, 100, 220), (640, 60, 220)],
        [(60, 640, 760), (100, 640, 760), (220, 640, 760), (520, 640, 760)],
    )
    for x, y, texto in [
        (64, 750, "R"), (104, 750, "Producto"), (224, 750, "Respuestas"),
        (64, 730, "1"), (104, 730, "ACEITE DE SILICONA"), (104, 700, "Cantidad: 20"),
        (104, 660, "Ultima compra"),
        (224, 730, "Proveedor"), (330, 730, "Precio Unitario"), (430, 730, "Valor Total"),
        (224, 712, "Pharmasur S.A."), (330, 712, "$ 8.481,00"), (430, 712, "$ 169.620,00"),
        (224, 695, "DNM Farma S.A."), (330, 695, "$ 9.895,00"), (430, 695, "$ 197.900,00"),
    ]:
        lienzo.drawString(x, y, texto)
    lienzo.showPage()
    lienzo.save()


def _generar_pdf_tabla_normal(destino: Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

    tabla = Table([
        ["Renglon", "Descripcion", "ALFA", "BETA"],
        ["1", "PARACETAMOL 500MG", "$ 100,00", "$ 4.087,97"],
        ["2", "IBUPROFENO 400MG", "$ 200,00", ""],
    ])
    tabla.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black)]))
    SimpleDocTemplate(str(destino), pagesize=A4).build(
        [Paragraph("Comparativa de precios - Licitacion 12/26", getSampleStyleSheet()["Normal"]), tabla]
    )


@pytest.fixture
def sin_servicios(monkeypatch):
    def no_llamar(*args, **kwargs):
        raise AssertionError("no debe llamar a Docling ni a Gemini")

    monkeypatch.setattr(parsers, "_docling_convert", no_llamar)
    monkeypatch.setattr(parsers, "_parse_image", no_llamar)


class TestCaracteresFueraDeCelda:
    def test_el_pdf_reproduce_la_celda_none(self, tmp_path):
        import pdfplumber

        pdf = tmp_path / "sin_horizontales.pdf"
        _generar_pdf_columna_sin_horizontales(pdf)
        with pdfplumber.open(str(pdf)) as abierto:
            (tabla,) = abierto.pages[0].find_tables()
            assert [fila[3] for fila in tabla.extract()] == ["BETA", None, None, None]

    def test_precio_suelto_va_a_su_fila_y_columna(self, tmp_path, sin_servicios):
        pdf = tmp_path / "sin_horizontales.pdf"
        _generar_pdf_columna_sin_horizontales(pdf)
        assert parse_document_fragmentos(pdf) == [Fragmento(paginas=(1, 1), hoja=None, texto=(
            "Comparativa de precios - Licitacion 12/26\n\n"
            "| Renglon | Descripcion | ALFA | BETA |\n"
            "| --- | --- | --- | --- |\n"
            "| 1 | PARACETAMOL 500MG | $ 100,00 | $ 4.087,97 |\n"
            "| 2 | IBUPROFENO 400MG | $ 200,00 | $ 161,53 |\n"
            "| 3 | AMOXICILINA 500MG | $ 300,00 | $ 1.625.000,00 |"
        ), precios_perdidos=0)]

    def test_subtabla_de_varias_filas_va_despues_de_la_tabla(self, tmp_path, sin_servicios):
        pdf = tmp_path / "subtabla.pdf"
        _generar_pdf_subtabla_en_celda_combinada(pdf)
        assert parse_document_fragmentos(pdf) == [Fragmento(paginas=(1, 1), hoja=None, texto=(
            "| R | Producto | Respuestas |\n"
            "| --- | --- | --- |\n"
            "| 1 | ACEITE DE SILICONA |  |\n"
            "|  | Cantidad: 20 |  |\n"
            "|  | Ultima compra |  |\n\n"
            "Proveedor Precio Unitario Valor Total\n"
            "Pharmasur S.A. $ 8.481,00 $ 169.620,00\n"
            "DNM Farma S.A. $ 9.895,00 $ 197.900,00"
        ), precios_perdidos=0)]

    def test_tabla_sin_caracteres_sueltos_sale_igual_que_antes(self, tmp_path, sin_servicios):
        pdf = tmp_path / "normal.pdf"
        _generar_pdf_tabla_normal(pdf)
        # el mismo fragmento que daba el parser antes de 1.33b (la celda vacía sigue vacía)
        assert parse_document_fragmentos(pdf) == [Fragmento(paginas=(1, 1), hoja=None, texto=(
            "Comparativa de precios - Licitacion 12/26\n\n"
            "| Renglon | Descripcion | ALFA | BETA |\n"
            "| --- | --- | --- | --- |\n"
            "| 1 | PARACETAMOL 500MG | $ 100,00 | $ 4.087,97 |\n"
            "| 2 | IBUPROFENO 400MG | $ 200,00 |  |"
        ))]
