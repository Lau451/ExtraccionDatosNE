"""`parse_document_fragmentos`: el documento en fragmentos con procedencia (páginas u hoja)
(openspec comparativas-agente-formatos, tareas 1.3 y 1.4).

Docling y Gemini Vision se reemplazan con monkeypatch: ninguna prueba llama a servicios externos.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from services.extraccion import parsers
from services.extraccion.parsers import (
    Fragmento,
    ParserError,
    UnsupportedFormatError,
    parse_document,
    parse_document_fragmentos,
)
from tests.extraccion_agente.test_parse_document_sin_cambios import (
    generar_html,
    generar_pdf_nativo,
    generar_xlsx,
)

TABLA_PAGINA_1 = (
    "| Proveedor | Item | Cant | Descripcion | Marca | P.Unit |\n"
    "| --- | --- | --- | --- | --- | --- |\n"
    "| DROGUERIA ALFA | 1 | 10 | PARACETAMOL 500MG | ELEA | 100,00 |\n"
    "| DROGUERIA BETA | 1 | 10 | PARACETAMOL 500MG | BAGO | 110,00 |"
)
TABLA_PAGINA_2 = (
    "| Proveedor | Item | Cant | Descripcion | Marca | P.Unit |\n"
    "| --- | --- | --- | --- | --- | --- |\n"
    "| DROGUERIA ALFA | 2 | 5 | IBUPROFENO 400MG | ROEMMERS | 200,00 |\n"
    "| DROGUERIA BETA | 2 | 5 | IBUPROFENO 400MG | GADOR | 210,00 |"
)
TITULO_PAGINA_1 = "Comparativa de precios - Licitacion 12/26 - Hospital de prueba"
TITULO_PAGINA_2 = "Comparativa de precios - continuacion de la pagina anterior"
TEXTO_PAGINA_3 = "Observaciones: los precios incluyen IVA. Validez de la oferta 30 dias."


def _generar_pdf_paginas(destino: Path, textos: list[str]) -> None:
    """Un PDF con una página por texto; un texto vacío deja la página en blanco."""
    from reportlab.pdfgen import canvas

    lienzo = canvas.Canvas(str(destino))
    for texto in textos:
        if texto:
            lienzo.drawString(72, 750, texto)
        lienzo.showPage()
    lienzo.save()


def _generar_pdf_con_texto_y_tablas(destino: Path) -> None:
    """Página 1: título, tabla y nota. Página 2: dos tablas separadas por una línea de texto."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle

    estilos = getSampleStyleSheet()

    def tabla(filas):
        t = Table(filas)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black)]))
        return t

    doc = SimpleDocTemplate(str(destino), pagesize=A4)
    doc.build([
        Paragraph("Proveedor: DROGUERIA ALFA SA", estilos["Normal"]),
        tabla([["Renglon", "Descripcion", "Precio"], ["1", "PARACETAMOL 500MG", "100,00"]]),
        Paragraph("Nota: precios con IVA incluido", estilos["Normal"]),
        PageBreak(),
        tabla([["Renglon", "Marca"], ["1", "ELEA"]]),
        Paragraph("Segundo cuadro: alternativas", estilos["Normal"]),
        tabla([["Renglon", "Alternativa"], ["1", "BAGO"]]),
    ])


def _no_llamar(*args, **kwargs):
    raise AssertionError("no debe llamarse")


@pytest.fixture
def pdf_nativo_sin_servicios(monkeypatch):
    monkeypatch.setattr(parsers, "DOCLING_AVAILABLE", True)
    monkeypatch.setattr(parsers, "_docling_convert", _no_llamar)
    monkeypatch.setattr(parsers, "_parse_image", _no_llamar)


@pytest.fixture
def pdf_escaneado(monkeypatch):
    monkeypatch.setattr(parsers, "DOCLING_AVAILABLE", True)
    monkeypatch.setattr(parsers, "is_scanned_pdf", lambda path: True)


def _docling_falso(fallan: set[str] = frozenset()):
    def convertir(path: Path, lightweight: bool = False):
        assert lightweight is True
        if path.name in fallan:
            raise RuntimeError("docling roto")
        return SimpleNamespace(
            document=SimpleNamespace(export_to_markdown=lambda: f"docling de {path.name}")
        )

    return convertir


class TestPdfNativo:
    def test_un_fragmento_por_pagina_con_su_numero(self, tmp_path, pdf_nativo_sin_servicios):
        pdf = tmp_path / "comparativa.pdf"
        generar_pdf_nativo(pdf)

        assert parse_document_fragmentos(pdf) == [
            Fragmento(paginas=(1, 1), hoja=None, texto=f"{TITULO_PAGINA_1}\n\n{TABLA_PAGINA_1}"),
            Fragmento(paginas=(2, 2), hoja=None, texto=f"{TITULO_PAGINA_2}\n\n{TABLA_PAGINA_2}"),
            Fragmento(paginas=(3, 3), hoja=None, texto=TEXTO_PAGINA_3),
        ]

    def test_texto_fuera_de_la_tabla_en_orden_de_lectura(self, tmp_path, pdf_nativo_sin_servicios):
        pdf = tmp_path / "con_texto.pdf"
        _generar_pdf_con_texto_y_tablas(pdf)

        fragmentos = parse_document_fragmentos(pdf)

        assert fragmentos[0] == Fragmento(paginas=(1, 1), hoja=None, texto=(
            "Proveedor: DROGUERIA ALFA SA\n\n"
            "| Renglon | Descripcion | Precio |\n"
            "| --- | --- | --- |\n"
            "| 1 | PARACETAMOL 500MG | 100,00 |\n\n"
            "Nota: precios con IVA incluido"
        ))
        assert fragmentos[0].texto.count("PARACETAMOL") == 1

    def test_dos_tablas_separadas_por_texto(self, tmp_path, pdf_nativo_sin_servicios):
        pdf = tmp_path / "con_texto.pdf"
        _generar_pdf_con_texto_y_tablas(pdf)

        fragmentos = parse_document_fragmentos(pdf)

        assert fragmentos[1] == Fragmento(paginas=(2, 2), hoja=None, texto=(
            "| Renglon | Marca |\n"
            "| --- | --- |\n"
            "| 1 | ELEA |\n\n"
            "Segundo cuadro: alternativas\n\n"
            "| Renglon | Alternativa |\n"
            "| --- | --- |\n"
            "| 1 | BAGO |"
        ))
        assert fragmentos[1].texto.count("ELEA") == 1
        assert fragmentos[1].texto.count("BAGO") == 1

    def test_saltea_paginas_vacias(self, tmp_path, pdf_nativo_sin_servicios):
        pdf = tmp_path / "con_blanco.pdf"
        _generar_pdf_paginas(pdf, [
            "Pagina uno con texto suficiente para que el PDF se considere nativo y no escaneado",
            "",
            "Pagina tres con texto suficiente para que el PDF se considere nativo y no escaneado",
            "Pagina cuatro",
        ])

        fragmentos = parse_document_fragmentos(pdf)

        assert [f.paginas for f in fragmentos] == [(1, 1), (3, 3), (4, 4)]
        assert fragmentos[2].texto == "Pagina cuatro"

    def test_las_filas_son_las_mismas_que_en_parse_document(self, tmp_path, pdf_nativo_sin_servicios):
        pdf = tmp_path / "comparativa.pdf"
        generar_pdf_nativo(pdf)

        def filas(texto: str) -> list[str]:
            return [linea for linea in texto.split("\n") if linea.startswith("| DROGUERIA")]

        unido = "\n\n".join(f.texto for f in parse_document_fragmentos(pdf))
        assert filas(unido) == filas(parse_document(pdf))
        assert len(filas(unido)) == 4

    def test_pdf_nativo_sin_texto_cae_a_docling(self, tmp_path, monkeypatch):
        pdf = tmp_path / "vacio.pdf"
        _generar_pdf_paginas(pdf, ["", ""])
        monkeypatch.setattr(parsers, "DOCLING_AVAILABLE", True)
        monkeypatch.setattr(parsers, "is_scanned_pdf", lambda path: False)
        monkeypatch.setattr(parsers, "_split_pdf_by_pages", lambda path, pages_per_chunk: [])
        monkeypatch.setattr(parsers, "_docling_convert", _docling_falso())

        assert parse_document_fragmentos(pdf) == [
            Fragmento(paginas=(1, 2), hoja=None, texto="docling de vacio.pdf"),
        ]


class TestPdfEscaneado:
    def test_hasta_15_paginas_es_un_fragmento(self, tmp_path, pdf_escaneado, monkeypatch):
        pdf = tmp_path / "escaneado.pdf"
        _generar_pdf_paginas(pdf, [""] * 3)
        monkeypatch.setattr(parsers, "_docling_convert", _docling_falso())
        monkeypatch.setattr(parsers, "_parse_image", _no_llamar)

        assert parse_document_fragmentos(pdf) == [
            Fragmento(paginas=(1, 3), hoja=None, texto="docling de escaneado.pdf"),
        ]

    def test_tramos_reales_de_31_paginas_y_sin_temporales(self, tmp_path, pdf_escaneado, monkeypatch):
        """With the real _split_pdf_by_pages: ranges follow the 15-page chunks and the
        temporary chunk files are removed."""
        import tempfile

        pdf = tmp_path / "largo.pdf"
        _generar_pdf_paginas(pdf, [""] * 31)
        temporales = tmp_path / "tmp"
        temporales.mkdir()
        monkeypatch.setattr(tempfile, "tempdir", str(temporales))
        monkeypatch.setattr(parsers, "_docling_convert", _docling_falso())
        monkeypatch.setattr(parsers, "_parse_image", _no_llamar)

        fragmentos = parse_document_fragmentos(pdf)

        assert [f.paginas for f in fragmentos] == [(1, 15), (16, 30), (31, 31)]
        assert list(temporales.iterdir()) == []

    def test_un_fragmento_por_tramo_y_vision_conserva_el_rango(self, tmp_path, pdf_escaneado, monkeypatch):
        pdf = tmp_path / "largo.pdf"
        _generar_pdf_paginas(pdf, [""] * 20)
        tramos = [tmp_path / "tramo_0.pdf", tmp_path / "tramo_1.pdf"]
        for tramo in tramos:
            tramo.write_bytes(b"%PDF")

        def dividir(path: Path, pages_per_chunk: int) -> list[Path]:
            assert pages_per_chunk == 15
            return tramos

        monkeypatch.setattr(parsers, "_split_pdf_by_pages", dividir)
        monkeypatch.setattr(parsers, "_docling_convert", _docling_falso({"tramo_1.pdf"}))
        monkeypatch.setattr(parsers, "_parse_image", lambda path: f"vision de {path.name}")

        assert parse_document_fragmentos(pdf) == [
            Fragmento(paginas=(1, 15), hoja=None, texto="docling de tramo_0.pdf"),
            Fragmento(paginas=(16, 20), hoja=None, texto="vision de tramo_1.pdf"),
        ]
        assert not any(tramo.exists() for tramo in tramos)

    def test_si_docling_falla_entero_vision_cubre_todo_el_documento(self, tmp_path, pdf_escaneado, monkeypatch):
        pdf = tmp_path / "escaneado.pdf"
        _generar_pdf_paginas(pdf, [""] * 4)

        def dividir_roto(path: Path, pages_per_chunk: int) -> list[Path]:
            raise RuntimeError("pypdf roto")

        monkeypatch.setattr(parsers, "_split_pdf_by_pages", dividir_roto)
        monkeypatch.setattr(parsers, "_parse_image", lambda path: f"vision de {path.name}")

        assert parse_document_fragmentos(pdf) == [
            Fragmento(paginas=(1, 4), hoja=None, texto="vision de escaneado.pdf"),
        ]

    def test_sin_docling_vision_cubre_todo_el_documento(self, tmp_path, monkeypatch):
        pdf = tmp_path / "escaneado.pdf"
        _generar_pdf_paginas(pdf, [""] * 2)
        monkeypatch.setattr(parsers, "DOCLING_AVAILABLE", False)
        monkeypatch.setattr(parsers, "_parse_image", lambda path: f"vision de {path.name}")

        assert parse_document_fragmentos(pdf) == [
            Fragmento(paginas=(1, 2), hoja=None, texto="vision de escaneado.pdf"),
        ]


class TestOtrosFormatos:
    def test_excel_lleva_el_nombre_de_la_hoja_y_el_mismo_texto(self, tmp_path):
        xlsx = tmp_path / "comparativa.xlsx"
        generar_xlsx(xlsx)

        assert parse_document_fragmentos(xlsx) == [
            Fragmento(paginas=None, hoja="Comparativa", texto=parse_document(xlsx)),
        ]

    def test_ods_lleva_el_nombre_de_la_hoja_y_el_mismo_texto(self, tmp_path):
        import pandas as pd

        ods = tmp_path / "comparativa.ods"
        with pd.ExcelWriter(ods, engine="odf") as escritor:
            pd.DataFrame([["Renglon", "ALFA"], [1, 100]]).to_excel(
                escritor, sheet_name="Precios", header=False, index=False
            )
            pd.DataFrame([["otra"]]).to_excel(escritor, sheet_name="Notas", header=False, index=False)

        assert parse_document_fragmentos(ods) == [
            Fragmento(paginas=None, hoja="Precios", texto=parse_document(ods)),
        ]

    def test_html_sin_procedencia(self, tmp_path):
        html = tmp_path / "lista.html"
        generar_html(html)

        assert parse_document_fragmentos(html) == [
            Fragmento(paginas=None, hoja=None, texto=parse_document(html)),
        ]

    def test_imagen_sin_procedencia_y_finales_de_linea_unix(self, tmp_path, monkeypatch):
        imagen = tmp_path / "foto.PNG"
        imagen.write_bytes(b"png")
        monkeypatch.setattr(parsers, "_parse_image", lambda path: "linea 1\r\nlinea 2")

        assert parse_document_fragmentos(imagen) == [
            Fragmento(paginas=None, hoja=None, texto="linea 1\nlinea 2"),
        ]


class TestErrores:
    def test_archivo_inexistente(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            parse_document_fragmentos(tmp_path / "no_existe.pdf")

    def test_extension_no_soportada(self, tmp_path):
        archivo = tmp_path / "notas.txt"
        archivo.write_text("hola", encoding="utf-8")

        with pytest.raises(UnsupportedFormatError) as error:
            parse_document_fragmentos(archivo)
        assert error.value.extension == ".txt"

    def test_falla_del_parser_se_envuelve(self, tmp_path):
        roto = tmp_path / "roto.xlsx"
        roto.write_bytes(b"no es un excel")

        with pytest.raises(ParserError) as error:
            parse_document_fragmentos(roto)
        assert error.value.filepath == roto
        assert error.value.__cause__ is error.value.cause
