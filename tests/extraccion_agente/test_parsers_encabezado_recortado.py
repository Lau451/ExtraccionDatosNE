"""Encabezado de una fila que pierde una celda por el ajuste de bordes (openspec comparativas-agente-formatos, tarea 1.33i).

Solo `parse_document_fragmentos` (PDF nativo). `page.find_tables()` junta en cadena los bordes
verticales a menos de 3 pt: en Medicamentos JUNIO página 3 dos bordes de más (143.17 y 144.45, del
recuadro "Producto | Respuestas") unen el borde derecho de la tabla del renglón (141.89 / 142.53) con
el borde izquierdo del encabezado (146.37), que pasa a ~142.9 y queda fuera de la tolerancia de
unión: el encabezado sale sin la celda Proveedor y los nombres quedan como texto suelto.

Decisión del usuario ("Opción 1"): cada encabezado de una fila se vuelve a detectar en el recorte de
su propia franja y se usa ese resultado solo si tiene más celdas con los mismos bordes.
"""

from pathlib import Path

import pytest

from services.extraccion import parsers
from services.extraccion.parsers import parse_document_fragmentos

COLUMNAS = [146.37, 204.7, 254.0, 303.3, 355.9, 391.3, 428.7, 461.3]
ENCABEZADO = ["Proveedor", "Precio Unitario", "Valor Total", "Marca", "Embalaje", "Comentario", "Estado"]
TABLA_MD = (
    "| Proveedor | Precio Unitario | Valor Total | Marca | Embalaje | Comentario | Estado |\n"
    "| --- | --- | --- | --- | --- | --- | --- |\n"
)
OFERTAS = [
    ("Suizo Argentina S.A.", "$ 647,2000", "$ 6.472,0000"),
    ("Capdevila", "$ 2.210,5000", "$ 22.105,0000"),
]
FILAS_MD = (
    "| Suizo Argentina S.A. | $ 647,2000 | $ 6.472,0000 | SANICOL | 1 | - | - |\n"
    "| Capdevila | $ 2.210,5000 | $ 22.105,0000 | SANICOL | 1 | - | - |"
)


def _pagina_con_encabezado(lienzo, alto_pagina: float, bordes_de_mas: bool, filas: bool = True) -> None:
    """Formato Bionexo: tabla del renglón a la izquierda (bordes como rectángulos finos rellenos, el
    derecho en 141.89-142.53), encabezado de una fila desde 146.37 y respuestas debajo sin líneas.
    `bordes_de_mas`: el separador del recuadro "Producto | Respuestas" (143.17-144.45), más arriba."""
    H = alto_pagina
    lienzo.setFont("Helvetica", 6)
    lienzo.setFillGray(0.75)
    if bordes_de_mas:
        lienzo.rect(143.17, H - 280, 1.28, 30, stroke=0, fill=1)
    for k in range(4):
        top = H - 322 - k * 20
        lienzo.rect(34.2, top - 20, 0.64, 20, stroke=0, fill=1)
        lienzo.rect(141.89, top - 20, 0.64, 20, stroke=0, fill=1)
        lienzo.rect(34.2, top - 0.64, 108.33, 0.64, stroke=0, fill=1)
    lienzo.rect(34.2, H - 402.64, 108.33, 0.64, stroke=0, fill=1)
    lienzo.setFillGray(0)
    lienzo.drawString(40, H - 335, "3")
    lienzo.setLineWidth(0.64)
    for x0, x1, texto in zip(COLUMNAS, COLUMNAS[1:], ENCABEZADO):
        lienzo.rect(x0, H - 332, x1 - x0, 9, stroke=1, fill=0)
        lienzo.drawString(x0 + 1, H - 329.5, texto)
    if filas:
        _ofertas(lienzo, H - 345)


def _ofertas(lienzo, y: float) -> None:
    for proveedor, unitario, total in OFERTAS:
        lienzo.drawString(COLUMNAS[0] + 1, y, proveedor)
        lienzo.drawRightString(COLUMNAS[2] - 1, y, unitario)
        lienzo.drawRightString(COLUMNAS[3] - 1, y, total)
        for columna, texto in ((3, "SANICOL"), (4, "1"), (5, "-"), (6, "-")):
            lienzo.drawString(COLUMNAS[columna] + 1, y, texto)
        y -= 14


def _generar_pdf(destino: Path, bordes_de_mas: bool) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    lienzo = canvas.Canvas(str(destino), pagesize=A4)
    _pagina_con_encabezado(lienzo, A4[1], bordes_de_mas)
    lienzo.showPage()
    lienzo.save()


def _generar_con_continuacion(destino: Path, bordes_de_mas: bool) -> None:
    """Página 1: encabezado sin filas debajo (pasa a la página siguiente); página 2: cabecera de
    página a la izquierda de la tabla y las respuestas sin líneas."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    lienzo = canvas.Canvas(str(destino), pagesize=A4)
    _pagina_con_encabezado(lienzo, A4[1], bordes_de_mas, filas=False)
    lienzo.showPage()
    lienzo.setFont("Helvetica", 6)
    lienzo.drawString(40, A4[1] - 30, "1/6/26, 9:50 a.m. Bionexo")
    _ofertas(lienzo, A4[1] - 60)
    lienzo.showPage()
    lienzo.save()


@pytest.fixture
def sin_servicios(monkeypatch):
    def no_llamar(*args, **kwargs):
        raise AssertionError("no debe llamar a Docling ni a Gemini")

    monkeypatch.setattr(parsers, "_docling_convert", no_llamar)
    monkeypatch.setattr(parsers, "_parse_image", no_llamar)


def _bloques(pdf: Path) -> list[list[str]]:
    fragmentos = parse_document_fragmentos(pdf)
    assert [f.precios_perdidos for f in fragmentos] == [0] * len(fragmentos)
    return [f.texto.split("\n\n") for f in fragmentos]


class TestEncabezadoRecortado:
    def test_el_pdf_reproduce_el_ajuste_de_bordes(self, tmp_path):
        import pdfplumber

        for bordes_de_mas, celdas in ((True, ENCABEZADO[1:]), (False, ENCABEZADO)):
            pdf = tmp_path / f"bordes_{bordes_de_mas}.pdf"
            _generar_pdf(pdf, bordes_de_mas)
            with pdfplumber.open(str(pdf)) as abierto:
                encabezados = [t.extract()[0] for t in abierto.pages[0].find_tables() if len(t.rows) == 1]
            assert encabezados == [celdas]

    def test_el_encabezado_recupera_la_celda_proveedor(self, tmp_path, sin_servicios):
        pdf = tmp_path / "junio_p3.pdf"
        _generar_pdf(pdf, bordes_de_mas=True)
        assert _bloques(pdf) == [["| 3 |\n| --- |", TABLA_MD + FILAS_MD]]

    def test_sin_bordes_de_mas_sale_igual(self, tmp_path, sin_servicios):
        pdf = tmp_path / "junio_p4.pdf"
        _generar_pdf(pdf, bordes_de_mas=False)
        assert _bloques(pdf) == [["| 3 |\n| --- |", TABLA_MD + FILAS_MD]]

    def test_el_encabezado_recuperado_pasa_a_la_pagina_siguiente(self, tmp_path, sin_servicios):
        pdf = tmp_path / "junio_p3_p4.pdf"
        _generar_con_continuacion(pdf, bordes_de_mas=True)
        assert _bloques(pdf) == [
            ["| 3 |\n| --- |", TABLA_MD.rstrip("\n")],
            ["1/6/26, 9:50 a.m. Bionexo", TABLA_MD + FILAS_MD],
        ]

    def test_continuacion_sin_bordes_de_mas_sale_igual(self, tmp_path, sin_servicios):
        pdf = tmp_path / "junio_p4_p5.pdf"
        _generar_con_continuacion(pdf, bordes_de_mas=False)
        assert _bloques(pdf) == [
            ["| 3 |\n| --- |", TABLA_MD.rstrip("\n")],
            ["1/6/26, 9:50 a.m. Bionexo", TABLA_MD + FILAS_MD],
        ]
