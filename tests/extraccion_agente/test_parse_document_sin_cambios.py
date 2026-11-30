"""`parse_document` y `parse_document_orden_compra` devuelven exactamente lo mismo que antes de
agregar `parse_document_fragmentos` (openspec comparativas-agente-formatos, tarea 1.3).

Fijan la salida actual para licitaciones y directas (`parse_document`) y órdenes de compra
(`parse_document_orden_compra`) con documentos chicos generados en `tmp_path`. Los PDF son
nativos: Docling y Gemini Vision quedan reemplazados por funciones que fallan, así que ninguna
prueba llama a servicios externos.
"""

from pathlib import Path

import pytest

from services.extraccion import parsers
from services.extraccion.parsers import parse_document, parse_document_orden_compra

ENCABEZADO = ["Proveedor", "Item", "Cant", "Descripcion", "Marca", "P.Unit"]


def generar_pdf_nativo(destino: Path) -> None:
    """PDF de 3 páginas: tabla con encabezado en las páginas 1 y 2 (el encabezado se repite) y
    solo texto en la página 3."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle

    estilos = getSampleStyleSheet()

    def tabla(filas):
        t = Table([ENCABEZADO] + filas)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black)]))
        return t

    doc = SimpleDocTemplate(str(destino), pagesize=A4)
    doc.build([
        Paragraph("Comparativa de precios - Licitacion 12/26 - Hospital de prueba", estilos["Normal"]),
        tabla([
            ["DROGUERIA ALFA", "1", "10", "PARACETAMOL 500MG", "ELEA", "100,00"],
            ["DROGUERIA BETA", "1", "10", "PARACETAMOL 500MG", "BAGO", "110,00"],
        ]),
        PageBreak(),
        Paragraph("Comparativa de precios - continuacion de la pagina anterior", estilos["Normal"]),
        tabla([
            ["DROGUERIA ALFA", "2", "5", "IBUPROFENO 400MG", "ROEMMERS", "200,00"],
            ["DROGUERIA BETA", "2", "5", "IBUPROFENO 400MG", "GADOR", "210,00"],
        ]),
        PageBreak(),
        Paragraph("Observaciones: los precios incluyen IVA. Validez de la oferta 30 dias.", estilos["Normal"]),
    ])


def generar_xlsx(destino: Path) -> None:
    """Libro con dos hojas; hoy solo se lee la primera."""
    from openpyxl import Workbook

    libro = Workbook()
    hoja = libro.active
    hoja.title = "Comparativa"
    hoja.append(["Renglon", "Descripcion", "ALFA", "BETA"])
    hoja.append([1, "PARACETAMOL 500MG", 100.5, None])
    hoja.append([2, "IBUPROFENO 400MG", None, 210])
    otra = libro.create_sheet("Notas")
    otra.append(["no se lee hoy"])
    libro.save(destino)


def generar_ods(destino: Path) -> None:
    """La misma planilla que `generar_xlsx` en .ods (tarea 1.30: el parser del agente cambia la
    planilla; `parse_document` no)."""
    import pandas as pd

    with pd.ExcelWriter(destino, engine="odf") as escritor:
        pd.DataFrame([
            ["Renglon", "Descripcion", "ALFA", "BETA"],
            [1, "PARACETAMOL 500MG", 100.5, None],
            [2, "IBUPROFENO 400MG", None, 210],
        ]).to_excel(escritor, sheet_name="Comparativa", header=False, index=False)
        pd.DataFrame([["no se lee hoy"]]).to_excel(escritor, sheet_name="Notas", header=False, index=False)


def generar_html(destino: Path) -> None:
    destino.write_text(
        "<html><head><style>p {color: red}</style><script>var x = 1;</script></head>\r\n"
        "<body><h1>Lista de precios</h1>\r\n<p>PARACETAMOL 500MG   $100</p>\r\n\r\n\r\n\r\n"
        "<p>IBUPROFENO 400MG $200</p></body></html>",
        encoding="utf-8",
    )


@pytest.fixture
def sin_servicios_externos(monkeypatch):
    """Docling disponible pero sin uso: si un PDF nativo cayera a Docling o Vision, falla."""

    def no_llamar(*args, **kwargs):
        raise AssertionError("no debe llamarse en un PDF nativo")

    monkeypatch.setattr(parsers, "DOCLING_AVAILABLE", True)
    monkeypatch.setattr(parsers, "_docling_convert", no_llamar)
    monkeypatch.setattr(parsers, "_parse_image", no_llamar)


ESPERADO_PDF_LICITACION = (
    "| Proveedor | Item | Cant | Descripcion | Marca | P.Unit |\n"
    "| --- | --- | --- | --- | --- | --- |\n"
    "| DROGUERIA ALFA | 1 | 10 | PARACETAMOL 500MG | ELEA | 100,00 |\n"
    "| DROGUERIA BETA | 1 | 10 | PARACETAMOL 500MG | BAGO | 110,00 |\n"
    "| DROGUERIA ALFA | 2 | 5 | IBUPROFENO 400MG | ROEMMERS | 200,00 |\n"
    "| DROGUERIA BETA | 2 | 5 | IBUPROFENO 400MG | GADOR | 210,00 |\n"
    "\n"
    "Observaciones: los precios incluyen IVA. Validez de la oferta 30 dias."
)

ESPERADO_PDF_ORDEN_COMPRA = (
    "Comparativa de precios - Licitacion 12/26 - Hospital de prueba\n"
    "Proveedor Item Cant Descripcion Marca P.Unit\n"
    "DROGUERIA ALFA 1 10 PARACETAMOL 500MG ELEA 100,00\n"
    "DROGUERIA BETA 1 10 PARACETAMOL 500MG BAGO 110,00\n"
    "\n"
    "| Proveedor | Item | Cant | Descripcion | Marca | P.Unit |\n"
    "| --- | --- | --- | --- | --- | --- |\n"
    "| DROGUERIA ALFA | 1 | 10 | PARACETAMOL 500MG | ELEA | 100,00 |\n"
    "| DROGUERIA BETA | 1 | 10 | PARACETAMOL 500MG | BAGO | 110,00 |\n"
    "\n"
    "Comparativa de precios - continuacion de la pagina anterior\n"
    "Proveedor Item Cant Descripcion Marca P.Unit\n"
    "DROGUERIA ALFA 2 5 IBUPROFENO 400MG ROEMMERS 200,00\n"
    "DROGUERIA BETA 2 5 IBUPROFENO 400MG GADOR 210,00\n"
    "\n"
    "| Proveedor | Item | Cant | Descripcion | Marca | P.Unit |\n"
    "| --- | --- | --- | --- | --- | --- |\n"
    "| DROGUERIA ALFA | 2 | 5 | IBUPROFENO 400MG | ROEMMERS | 200,00 |\n"
    "| DROGUERIA BETA | 2 | 5 | IBUPROFENO 400MG | GADOR | 210,00 |\n"
    "\n"
    "Observaciones: los precios incluyen IVA. Validez de la oferta 30 dias."
)

ESPERADO_XLSX = (
    "| 0       | 1                 | 2     | 3    |\n"
    "|:--------|:------------------|:------|:-----|\n"
    "| Renglon | Descripcion       | ALFA  | BETA |\n"
    "| 1       | PARACETAMOL 500MG | 100.5 |      |\n"
    "| 2       | IBUPROFENO 400MG  |       | 210  |"
)

ESPERADO_HTML = "Lista de precios\n\nPARACETAMOL 500MG   $100\n\nIBUPROFENO 400MG $200"


class TestParseDocument:
    def test_pdf_nativo(self, tmp_path, sin_servicios_externos):
        pdf = tmp_path / "comparativa.pdf"
        generar_pdf_nativo(pdf)

        assert parse_document(pdf) == ESPERADO_PDF_LICITACION

    def test_xlsx(self, tmp_path):
        xlsx = tmp_path / "comparativa.xlsx"
        generar_xlsx(xlsx)

        assert parse_document(xlsx) == ESPERADO_XLSX

    def test_ods(self, tmp_path):
        ods = tmp_path / "comparativa.ods"
        generar_ods(ods)

        assert parse_document(ods) == ESPERADO_XLSX

    def test_html(self, tmp_path):
        html = tmp_path / "lista.html"
        generar_html(html)

        assert parse_document(html) == ESPERADO_HTML


class TestParseDocumentOrdenCompra:
    def test_pdf_nativo(self, tmp_path, sin_servicios_externos):
        pdf = tmp_path / "orden.pdf"
        generar_pdf_nativo(pdf)

        assert parse_document_orden_compra(pdf) == ESPERADO_PDF_ORDEN_COMPRA

    def test_xlsx(self, tmp_path):
        xlsx = tmp_path / "orden.xlsx"
        generar_xlsx(xlsx)

        assert parse_document_orden_compra(xlsx) == ESPERADO_XLSX

    def test_ods(self, tmp_path):
        ods = tmp_path / "orden.ods"
        generar_ods(ods)

        assert parse_document_orden_compra(ods) == ESPERADO_XLSX

    def test_html(self, tmp_path):
        html = tmp_path / "orden.html"
        generar_html(html)

        assert parse_document_orden_compra(html) == ESPERADO_HTML
