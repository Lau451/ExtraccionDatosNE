"""`parse_document_fragmentos`: el documento en fragmentos con procedencia (páginas u hoja)
(openspec comparativas-agente-formatos, tareas 1.3, 1.4, 1.5, 1.5b y 1.6).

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
    monkeypatch.setattr(parsers, "is_scanned_pdf_spread", lambda path: True)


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
    def test_pagina_de_texto_separa_columnas_pegadas(self, tmp_path, pdf_nativo_sin_servicios):
        """F-LPR-034-26 (task 1.19): the item number and the product code sit in adjacent columns
        2.2 pt apart; with pdfplumber's default x_tolerance (3) they came out glued ('1FM0168')."""
        from reportlab.pdfbase.pdfmetrics import stringWidth
        from reportlab.pdfgen import canvas

        pdf = tmp_path / "adjudicacion.pdf"
        lienzo = canvas.Canvas(str(pdf))
        lienzo.setFont("Helvetica", 8)
        lienzo.drawString(72, 750, "12")
        lienzo.drawString(72 + stringWidth("12", "Helvetica", 8) + 2.2, 750, "FM0168 PARACETAMOL 500 MG $ 18.2300")
        lienzo.drawString(72, 730, "Total Proveedor $ 200.000")
        lienzo.showPage()
        lienzo.save()

        texto = parse_document_fragmentos(pdf)[0].texto

        assert texto.splitlines() == ["12 FM0168 PARACETAMOL 500 MG $ 18.2300", "Total Proveedor $ 200.000"]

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
        monkeypatch.setattr(parsers, "is_scanned_pdf_spread", lambda path: False)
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
    def test_excel_un_fragmento_por_hoja_sin_encabezado_numerado_ni_relleno(self, tmp_path):
        """Tarea 1.30 (34-26): las mismas celdas que `parse_document`, sin el encabezado falso
        `| 0 | 1 | ... |` de pandas (queda un encabezado en blanco) y sin el relleno de espacios;
        la celda vacía sigue en su lugar."""
        xlsx = tmp_path / "comparativa.xlsx"
        generar_xlsx(xlsx)

        fragmentos = parse_document_fragmentos(xlsx)

        assert fragmentos[0] == Fragmento(paginas=None, hoja="Comparativa", texto=(
            "| | | | |\n"
            "|---|---|---|---|\n"
            "| Renglon | Descripcion | ALFA | BETA |\n"
            "| 1 | PARACETAMOL 500MG | 100.5 | |\n"
            "| 2 | IBUPROFENO 400MG | | 210 |"
        ))
        assert _filas(fragmentos[0].texto) == _filas(parse_document(xlsx))
        assert [f.hoja for f in fragmentos] == ["Comparativa", "Notas"]
        assert _filas(fragmentos[1].texto) == [["no se lee hoy"]]

    def test_ods_un_fragmento_por_hoja(self, tmp_path):
        import pandas as pd

        ods = tmp_path / "comparativa.ods"
        with pd.ExcelWriter(ods, engine="odf") as escritor:
            pd.DataFrame([["Renglon", "ALFA"], [1, 100]]).to_excel(
                escritor, sheet_name="Precios", header=False, index=False
            )
            pd.DataFrame([["otra"]]).to_excel(escritor, sheet_name="Notas", header=False, index=False)

        fragmentos = parse_document_fragmentos(ods)

        assert fragmentos[0] == Fragmento(paginas=None, hoja="Precios", texto=(
            "| | |\n"
            "|---|---|\n"
            "| Renglon | ALFA |\n"
            "| 1 | 100 |"
        ))
        assert _filas(fragmentos[0].texto) == _filas(parse_document(ods))
        assert [f.hoja for f in fragmentos] == ["Precios", "Notas"]
        assert _filas(fragmentos[1].texto) == [["otra"]]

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


def _filas(texto: str) -> list[list[str]]:
    """Las celdas de cada fila de datos de una tabla Markdown (sin encabezado ni separador)."""
    return [
        [celda.strip() for celda in linea.strip("|").split("|")]
        for linea in texto.split("\n")[2:]
    ]


class TestHojasDeCalculo:
    def test_todas_las_hojas_en_orden_y_sin_las_vacias(self, tmp_path):
        from openpyxl import Workbook

        libro = Workbook()
        libro.active.title = "Precios"
        libro.active.append(["Renglon", "ALFA"])
        libro.active.append([1, 100])
        libro.create_sheet("Vacia")
        libro.create_sheet("Marcas").append(["Renglon", "Marca"])
        libro["Marcas"].append([1, "ELEA"])
        xlsx = tmp_path / "hojas.xlsx"
        libro.save(xlsx)

        fragmentos = parse_document_fragmentos(xlsx)

        assert [f.hoja for f in fragmentos] == ["Precios", "Marcas"]
        assert [f.paginas for f in fragmentos] == [None, None]
        assert _filas(fragmentos[0].texto) == [["Renglon", "ALFA"], ["1", "100"]]
        assert _filas(fragmentos[1].texto) == [["Renglon", "Marca"], ["1", "ELEA"]]

    def test_libro_sin_datos_no_devuelve_fragmentos(self, tmp_path):
        from openpyxl import Workbook

        libro = Workbook()
        libro.create_sheet("Otra")
        xlsx = tmp_path / "vacio.xlsx"
        libro.save(xlsx)

        assert parse_document_fragmentos(xlsx) == []

    def test_primera_hoja_oculta_y_la_comparativa_en_la_segunda(self, tmp_path):
        """El caso de c10150: la primera hoja está oculta y no es la comparativa; los precios
        están en la segunda, con filas y columnas ocultas."""
        from openpyxl import Workbook

        libro = Workbook()
        pedido = libro.active
        pedido.title = "Pedido"
        pedido.sheet_state = "hidden"
        pedido.append(["Renglon", "Descripcion"])
        pedido.append([1, "LAVANDINA X 1L"])
        comparativa = libro.create_sheet("Comparativa")
        comparativa.append(["Renglon", "Descripcion", "ALFA", "BETA"])
        comparativa.append([1, "LAVANDINA X 1L", 150.5, 160])
        comparativa.row_dimensions[2].hidden = True
        comparativa.column_dimensions["C"].hidden = True
        xlsx = tmp_path / "c_oculta.xlsx"
        libro.save(xlsx)

        fragmentos = parse_document_fragmentos(xlsx)

        assert [f.hoja for f in fragmentos] == ["Pedido", "Comparativa"]
        assert _filas(fragmentos[1].texto) == [
            ["Renglon", "Descripcion", "ALFA", "BETA"],
            ["1", "LAVANDINA X 1L", "150.5", "160"],
        ]

    def test_filas_y_columnas_ocultas_o_agrupadas_se_leen(self, tmp_path):
        from openpyxl import Workbook

        libro = Workbook()
        hoja = libro.active
        hoja.title = "Precios"
        hoja.append(["Renglon", "Oculta", "ALFA"])
        hoja.append([1, "X", 100])
        hoja.append([2, "Y", 200])
        hoja.append([3, "Z", 300])
        hoja.column_dimensions["B"].hidden = True
        hoja.row_dimensions[2].hidden = True
        hoja.row_dimensions[3].outlineLevel = 1
        hoja.row_dimensions[3].hidden = True
        hoja.auto_filter.ref = "A1:C4"
        xlsx = tmp_path / "ocultas.xlsx"
        libro.save(xlsx)

        assert _filas(parse_document_fragmentos(xlsx)[0].texto) == [
            ["Renglon", "Oculta", "ALFA"],
            ["1", "X", "100"],
            ["2", "Y", "200"],
            ["3", "Z", "300"],
        ]

    def test_ods_todas_las_hojas_sin_las_vacias(self, tmp_path):
        import pandas as pd

        ods = tmp_path / "hojas.ods"
        with pd.ExcelWriter(ods, engine="odf") as escritor:
            pd.DataFrame([["Renglon", "ALFA"], [1, 100]]).to_excel(
                escritor, sheet_name="Precios", header=False, index=False
            )
            pd.DataFrame().to_excel(escritor, sheet_name="Vacia", header=False, index=False)
            pd.DataFrame([["Renglon", "Marca"], [1, "ELEA"]]).to_excel(
                escritor, sheet_name="Marcas", header=False, index=False
            )

        fragmentos = parse_document_fragmentos(ods)

        assert [f.hoja for f in fragmentos] == ["Precios", "Marcas"]
        assert _filas(fragmentos[1].texto) == [["Renglon", "Marca"], ["1", "ELEA"]]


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


TEXTO_LARGO = "Comparativa de precios: DROGUERIA ALFA, renglon 1, PARACETAMOL 500MG, 100,00"


class TestDeteccionDeEscaneoRepartida:
    """`is_scanned_pdf_spread` mira páginas repartidas; `is_scanned_pdf` sigue con las 3 primeras."""

    @pytest.mark.parametrize(
        ("total", "esperado"),
        [
            (0, []),
            (1, [0]),
            (2, [0, 1]),
            (3, [0, 1, 2]),
            (5, [0, 1, 2, 3, 4]),
            (10, [0, 2, 4, 6, 9]),
            (101, [0, 25, 50, 75, 100]),
        ],
    )
    def test_indices_repartidos_primera_medio_ultima(self, total, esperado):
        assert parsers._spread_page_indices(total, 5) == esperado

    def test_primeras_con_texto_y_resto_escaneado_es_escaneado(self, tmp_path):
        pdf = tmp_path / "anexo_escaneado.pdf"
        _generar_pdf_paginas(pdf, [TEXTO_LARGO] * 3 + [""] * 7)

        assert parsers.is_scanned_pdf_spread(pdf) is True
        assert parsers.is_scanned_pdf(pdf) is False

    def test_primeras_en_blanco_y_resto_con_texto_es_nativo(self, tmp_path):
        pdf = tmp_path / "caratula_escaneada.pdf"
        _generar_pdf_paginas(pdf, [""] * 3 + [TEXTO_LARGO] * 7)

        assert parsers.is_scanned_pdf_spread(pdf) is False
        assert parsers.is_scanned_pdf(pdf) is True

    @pytest.mark.parametrize(
        ("textos", "esperado"),
        [
            ([TEXTO_LARGO], False),
            ([""], True),
            ([TEXTO_LARGO, ""], False),
            (["", ""], True),
        ],
    )
    def test_pdf_de_una_y_dos_paginas(self, tmp_path, textos, esperado):
        pdf = tmp_path / "corto.pdf"
        _generar_pdf_paginas(pdf, textos)

        assert parsers.is_scanned_pdf_spread(pdf) is esperado

    def test_sin_pymupdf_asume_nativo(self, tmp_path, monkeypatch):
        pdf = tmp_path / "escaneado.pdf"
        _generar_pdf_paginas(pdf, ["", "", ""])
        monkeypatch.setattr(parsers, "PYMUPDF_AVAILABLE", False)

        assert parsers.is_scanned_pdf_spread(pdf) is False

    def test_fragmentos_usan_la_deteccion_repartida(self, tmp_path, monkeypatch):
        pdf = tmp_path / "comparativa.pdf"
        _generar_pdf_paginas(pdf, [TEXTO_LARGO])
        llamadas = []
        monkeypatch.setattr(parsers, "DOCLING_AVAILABLE", True)
        monkeypatch.setattr(parsers, "is_scanned_pdf", _no_llamar)
        monkeypatch.setattr(
            parsers, "is_scanned_pdf_spread", lambda path: llamadas.append(path) or False
        )

        assert parse_document_fragmentos(pdf) == [
            Fragmento(paginas=(1, 1), hoja=None, texto=TEXTO_LARGO),
        ]
        assert llamadas == [pdf]


# --- 1.19: filas de tabla que pdfplumber junta en una sola -------------------------------------
#
# Datos inventados. La tabla solo tiene líneas verticales y los bordes de arriba, abajo y bajo el
# encabezado (sin líneas entre filas), así que pdfplumber arma una sola fila con varias líneas de
# texto en cada celda. La descripción de cada oferta sigue en dos líneas más ("Observaciones :" y
# la marca), sin nada en las otras columnas.

COLUMNAS_SIN_LINEAS_ENTRE_FILAS = [40, 80, 120, 260, 440, 520]
OFERTAS_SIN_LINEAS_ENTRE_FILAS = [
    ("1", "1", "DROGUERIA ALFA", "PARACETAMOL 500MG", "100,00", "MARCA UNO"),
    ("1", "2", "DROGUERIA BETA", "PARACETAMOL 500MG", "110,00", "MARCA DOS"),
    ("2", "1", "DROGUERIA GAMMA", "IBUPROFENO 400MG", "200,00", "MARCA TRES"),
]


def _generar_pdf_sin_lineas_entre_filas(destino: Path) -> None:
    from reportlab.pdfgen import canvas

    xs = COLUMNAS_SIN_LINEAS_ENTRE_FILAS
    lienzo = canvas.Canvas(str(destino))
    lienzo.setFont("Helvetica", 9)
    lienzo.drawString(40, 800, "Planilla de prueba - Concurso de precios 99/26")
    for x in xs:
        lienzo.line(x, 780, x, 600)
    for y in (780, 762, 600):
        lienzo.line(xs[0], y, xs[-1], y)
    for x, titulo in zip(xs, ["Item", "Orden", "Proveedor", "Descripcion", "Precio"]):
        lienzo.drawString(x + 3, 767, titulo)
    y = 748
    for item, orden, proveedor, descripcion, precio, marca in OFERTAS_SIN_LINEAS_ENTRE_FILAS:
        for x, texto in zip(xs, [item, orden, proveedor, descripcion, precio]):
            lienzo.drawString(x + 3, y, texto)
        lienzo.drawString(xs[3] + 3, y - 12, "Observaciones :")
        lienzo.drawString(xs[3] + 3, y - 24, marca)
        y -= 36
    lienzo.showPage()
    lienzo.save()


LINEAS_CON_CANTIDAD_EN_RECUADRO = [
    ("1", "PARACETAMOL 500MG", "120", "$ 10.50"),
    ("2", "IBUPROFENO 400MG", "80", "$ 22.00"),
]


def _generar_pdf_con_recuadros_dentro_de_las_lineas(destino: Path) -> None:
    """Texto en líneas con la cantidad dentro de un recuadro: los recuadros no son una tabla."""
    from reportlab.pdfgen import canvas

    lienzo = canvas.Canvas(str(destino))
    lienzo.setFont("Helvetica", 9)
    lienzo.drawString(40, 800, "Adjudicacion de prueba - Procedimiento 99/26")
    lienzo.drawString(40, 780, "DROGUERIA ALFA")
    y = 760
    for renglon, descripcion, cantidad, precio in LINEAS_CON_CANTIDAD_EN_RECUADRO:
        lienzo.drawString(40, y, renglon)
        lienzo.drawString(60, y, descripcion)
        lienzo.rect(245, y - 3, 30, 12)
        lienzo.drawString(250, y, cantidad)
        lienzo.drawString(300, y, precio)
        y -= 12
    lienzo.drawString(40, y - 8, "Total proveedor $ 3,020.00")
    lienzo.showPage()
    lienzo.save()


class TestFilasJuntadasPorPdfplumber:
    def test_cada_fila_de_la_tabla_sale_en_su_propia_fila(self, tmp_path, pdf_nativo_sin_servicios):
        pdf = tmp_path / "sin_lineas_entre_filas.pdf"
        _generar_pdf_sin_lineas_entre_filas(pdf)

        assert parse_document_fragmentos(pdf) == [Fragmento(paginas=(1, 1), hoja=None, texto=(
            "Planilla de prueba - Concurso de precios 99/26\n\n"
            "| Item | Orden | Proveedor | Descripcion | Precio |\n"
            "| --- | --- | --- | --- | --- |\n"
            "| 1 | 1 | DROGUERIA ALFA | PARACETAMOL 500MG Observaciones : MARCA UNO | 100,00 |\n"
            "| 1 | 2 | DROGUERIA BETA | PARACETAMOL 500MG Observaciones : MARCA DOS | 110,00 |\n"
            "| 2 | 1 | DROGUERIA GAMMA | IBUPROFENO 400MG Observaciones : MARCA TRES | 200,00 |"
        ))]

    def test_parse_document_sigue_igual_con_las_filas_juntadas(self, tmp_path):
        pdf = tmp_path / "sin_lineas_entre_filas.pdf"
        _generar_pdf_sin_lineas_entre_filas(pdf)

        filas = [linea for linea in parsers._extract_native_pdf(pdf).split("\n") if linea.startswith("| 1 1 2 ")]
        assert len(filas) == 1

    def test_una_celda_partida_en_dos_lineas_sigue_en_su_fila(self, tmp_path, pdf_nativo_sin_servicios):
        pdf = tmp_path / "celda_partida.pdf"
        from reportlab.lib import colors
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle

        tabla = Table([
            ["Renglon", "Descripcion", "Precio"],
            ["1", "PARACETAMOL 500MG\nCOMPRIMIDOS X 20", "100,00"],
            ["2", "IBUPROFENO 400MG", "200,00"],
        ])
        tabla.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black)]))
        SimpleDocTemplate(str(pdf)).build([tabla])

        assert parse_document_fragmentos(pdf)[0].texto == (
            "| Renglon | Descripcion | Precio |\n"
            "| --- | --- | --- |\n"
            "| 1 | PARACETAMOL 500MG COMPRIMIDOS X 20 | 100,00 |\n"
            "| 2 | IBUPROFENO 400MG | 200,00 |"
        )

    def test_recuadros_dentro_de_las_lineas_de_texto_no_son_tabla(self, tmp_path, pdf_nativo_sin_servicios):
        pdf = tmp_path / "recuadros.pdf"
        _generar_pdf_con_recuadros_dentro_de_las_lineas(pdf)

        assert parse_document_fragmentos(pdf) == [Fragmento(paginas=(1, 1), hoja=None, texto=(
            "Adjudicacion de prueba - Procedimiento 99/26\n"
            "DROGUERIA ALFA\n"
            "1 PARACETAMOL 500MG 120 $ 10.50\n"
            "2 IBUPROFENO 400MG 80 $ 22.00\n"
            "Total proveedor $ 3,020.00"
        ))]

    def test_celdas_partidas_en_varias_lineas_de_una_fila_con_bordes_no_se_parten(
        self, tmp_path, pdf_nativo_sin_servicios
    ):
        """Varias celdas de la misma fila en dos o tres líneas, centradas en vertical: es una sola fila."""
        pdf = tmp_path / "celdas_centradas.pdf"
        from reportlab.lib import colors
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle

        tabla = Table([
            ["N", "Proveedor", "Minimo", "Entrega", "Pago"],
            ["30", "DROGUERIA ALFA SA\nCIUDAD UNO\nventas@alfa.test", "$ 0,00", "4 dias despues\nde la confirmacion",
             "Cuenta corriente\na 60 dias"],
            ["31", "DROGUERIA BETA SRL\nCIUDAD DOS", "$ 150.000,00", "2 dias despues\nde la confirmacion",
             "Cuenta corriente"],
        ])
        tabla.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 1, colors.black),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        SimpleDocTemplate(str(pdf)).build([tabla])

        assert parse_document_fragmentos(pdf)[0].texto == (
            "| N | Proveedor | Minimo | Entrega | Pago |\n"
            "| --- | --- | --- | --- | --- |\n"
            "| 30 | DROGUERIA ALFA SA CIUDAD UNO ventas@alfa.test | $ 0,00 | 4 dias despues de la confirmacion"
            " | Cuenta corriente a 60 dias |\n"
            "| 31 | DROGUERIA BETA SRL CIUDAD DOS | $ 150.000,00 | 2 dias despues de la confirmacion"
            " | Cuenta corriente |"
        )

    def test_columna_con_un_solo_valor_y_continuacion_en_dos_columnas(self, tmp_path, pdf_nativo_sin_servicios):
        """Una alternativa solo en la primera oferta y una observación que se corre a la columna del precio."""
        from reportlab.pdfgen import canvas

        pdf = tmp_path / "columna_rala.pdf"
        xs = [40, 70, 100, 130, 260, 440, 520]
        lienzo = canvas.Canvas(str(pdf))
        lienzo.setFont("Helvetica", 9)
        for x in xs:
            lienzo.line(x, 780, x, 600)
        for y in (780, 762, 600):
            lienzo.line(xs[0], y, xs[-1], y)
        for x, titulo in zip(xs, ["Item", "Alt", "Orden", "Proveedor", "Descripcion", "Precio"]):
            lienzo.drawString(x + 3, 767, titulo)
        filas = [
            ["3", "1", "1", "DROGUERIA ALFA", "IBUPROFENO 400MG", "200,00"],
            [None, None, None, None, "Observaciones : MARCA UNO", None],
            ["3", "", "2", "DROGUERIA BETA", "IBUPROFENO 400MG", "210,00"],
            [None, None, None, None, "Observaciones : MARCA DOS/TRES", "/"],
            ["3", "", "3", "DROGUERIA GAMMA", "IBUPROFENO 400MG", "220,00"],
        ]
        y = 748
        for fila in filas:
            for x, texto in zip(xs, fila):
                if texto:
                    lienzo.drawString(x + 3, y, texto)
            y -= 12
        lienzo.showPage()
        lienzo.save()

        assert parse_document_fragmentos(pdf)[0].texto == (
            "| Item | Alt | Orden | Proveedor | Descripcion | Precio |\n"
            "| --- | --- | --- | --- | --- | --- |\n"
            "| 3 | 1 | 1 | DROGUERIA ALFA | IBUPROFENO 400MG Observaciones : MARCA UNO | 200,00 |\n"
            "| 3 |  | 2 | DROGUERIA BETA | IBUPROFENO 400MG Observaciones : MARCA DOS/TRES | 210,00 / |\n"
            "| 3 |  | 3 | DROGUERIA GAMMA | IBUPROFENO 400MG | 220,00 |"
        )

    def test_recuadro_al_lado_de_un_bloque_de_texto_sigue_siendo_tabla(self, tmp_path, pdf_nativo_sin_servicios):
        """Un recuadro a la izquierda y texto a la derecha en otras alturas: es una tabla, no texto en línea."""
        from reportlab.pdfgen import canvas

        pdf = tmp_path / "recuadro_al_costado.pdf"
        lienzo = canvas.Canvas(str(pdf))
        lienzo.setFont("Helvetica", 9)
        lienzo.rect(40, 700, 120, 60)
        lienzo.line(40, 730, 160, 730)
        lienzo.drawString(44, 745, "Cantidad: 300 Unidades")
        lienzo.drawString(44, 715, "Marca: MARCA UNO")
        for y, texto in [
            (754, "DROGUERIA ALFA SA $ 205,80 $ 61.742,97 MARCA DOS unidades"),
            (739, "DROGUERIA BETA SRL $ 222,95 $ 66.885,00 MARCA TRES unidad"),
            (724, "DROGUERIA GAMMA SA $ 298,01 $ 89.403,00 MARCA CUATRO caja"),
            (709, "DROGUERIA DELTA SRL $ 309,69 $ 92.907,00 MARCA CINCO caja"),
        ]:
            lienzo.drawString(170, y, texto)
        lienzo.showPage()
        lienzo.save()

        texto = parse_document_fragmentos(pdf)[0].texto
        assert "| Cantidad: 300 Unidades Marca: MARCA UNO |\n| --- |" in texto
        assert "DROGUERIA ALFA SA $ 205,80 $ 61.742,97 MARCA DOS unidades" in texto
        assert "DROGUERIA DELTA SRL $ 309,69 $ 92.907,00 MARCA CINCO caja" in texto
