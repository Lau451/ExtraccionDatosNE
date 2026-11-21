"""Clase "caracteres dentro del recuadro de la tabla y fuera de toda celda"
(openspec comparativas-agente-formatos, tarea 1.33b).

Solo `parse_document_fragmentos` (PDF nativo, `_page_text_and_tables`). Cuando una columna tiene bordes
verticales pero no horizontales, `find_tables()` no arma sus celdas: `extract()` da `None` y el texto
queda dentro del recuadro de la tabla, fuera de toda celda. Esos caracteres:
- si caen en una sola fila y una sola columna y esa celda está vacía, van a esa celda;
- si no (una sub-tabla que abarca varias filas), van como texto después de la tabla.
Las tablas sin caracteres sueltos salen igual que antes.
"""

from collections import Counter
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


def _generar_pdf_subtabla_en_celda_combinada(destino: Path, tamano: float = 9) -> None:
    """Formato Bionexo: la columna "Respuestas" es una sub-tabla dentro de una celda combinada (sin
    borde inferior en esa columna); el renglón también abarca varias filas de "Producto".

    Con `tamano` 6 (como en Bionexo) el espacio entre palabras mide 1,67 pt: sin el carácter de
    espacio, el hueco queda por debajo de la tolerancia de 2 pt y las palabras se pegan."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    lienzo = canvas.Canvas(str(destino), pagesize=A4)
    lienzo.setFont("Helvetica", tamano)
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


def _generar_pdf_suelto_en_celda_con_texto(destino: Path) -> None:
    """La celda de "ALFA" es más baja que su fila y debajo no hay borde: el precio de abajo cae en
    la franja de esa fila y esa columna, cuya celda ya tiene texto."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    lienzo = canvas.Canvas(str(destino), pagesize=A4)
    lienzo.setFont("Helvetica", 9)
    lienzo.drawString(60, 780, "Comparativa de precios - Licitacion 12/26")
    _lineas(lienzo, [(760, 60, 260), (740, 160, 260), (720, 60, 160)], [(x, 720, 760) for x in (60, 160, 260)])
    for x, y, texto in [(64, 746, "PARACETAMOL"), (164, 746, "$ 100,00"), (164, 726, "$ 5,00")]:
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


    def test_subtabla_con_letra_chica_conserva_los_espacios(self, tmp_path, sin_servicios):
        # 1.33b2: "Pharmasur S.A." salía "PharmasurS.A." en Bionexo (letra de 6 pt)
        pdf = tmp_path / "subtabla_6pt.pdf"
        _generar_pdf_subtabla_en_celda_combinada(pdf, tamano=6)
        (fragmento,) = parse_document_fragmentos(pdf)
        assert fragmento.texto.split("\n\n")[1] == (
            "Proveedor Precio Unitario Valor Total\n"
            "Pharmasur S.A. $ 8.481,00 $ 169.620,00\n"
            "DNM Farma S.A. $ 9.895,00 $ 197.900,00"
        )
        assert fragmento.precios_perdidos == 0

    def test_suelto_en_celda_con_texto_va_despues_y_la_celda_no_cambia(self, tmp_path, sin_servicios):
        import pdfplumber

        pdf = tmp_path / "celda_llena.pdf"
        _generar_pdf_suelto_en_celda_con_texto(pdf)
        with pdfplumber.open(str(pdf)) as abierto:
            (tabla,) = abierto.pages[0].find_tables()
            assert tabla.extract() == [["PARACETAMOL", "$ 100,00"]]
        assert parse_document_fragmentos(pdf) == [Fragmento(paginas=(1, 1), hoja=None, texto=(
            "Comparativa de precios - Licitacion 12/26\n\n"
            "| PARACETAMOL | $ 100,00 |\n"
            "| --- | --- |\n\n"
            "$ 5,00"
        ), precios_perdidos=0)]

    @pytest.mark.parametrize("generar", [
        _generar_pdf_columna_sin_horizontales,
        _generar_pdf_subtabla_en_celda_combinada,
        lambda destino: _generar_pdf_subtabla_en_celda_combinada(destino, tamano=6),
        _generar_pdf_suelto_en_celda_con_texto,
    ])
    def test_cada_caracter_suelto_va_una_sola_vez(self, tmp_path, generar):
        import pdfplumber

        pdf = tmp_path / "doc.pdf"
        generar(pdf)
        with pdfplumber.open(str(pdf)) as abierto:
            pagina = abierto.pages[0]
            tablas = pagina.find_tables()
            celdas = [celda for tabla in tablas for celda in tabla.cells]

            def en(c, caja, abierto_der=False):
                cx, cy = (c["x0"] + c["x1"]) / 2, (c["top"] + c["bottom"]) / 2
                if abierto_der:
                    return caja[0] <= cx < caja[2] and caja[1] <= cy < caja[3]
                return caja[0] <= cx <= caja[2] and caja[1] <= cy <= caja[3]

            esperados = Counter(
                c["text"] for c in pagina.chars
                if c["text"].strip()
                and any(en(c, tabla.bbox) for tabla in tablas)
                and not any(en(c, celda, abierto_der=True) for celda in celdas)
            )
            assert esperados
            obtenidos: Counter = Counter()
            for ubicados, resto in parsers._caracteres_sueltos(pagina, tablas):
                for texto, _ in ubicados.values():
                    obtenidos.update(texto.replace(" ", "").replace("\n", ""))
                obtenidos.update(
                    pdfplumber.utils.extract_text(resto).replace(" ", "").replace("\n", "")
                )
            assert obtenidos == esperados

    def test_split_merged_rows_sin_sueltos_es_el_camino_por_defecto(self, tmp_path):
        import pdfplumber

        pdf = tmp_path / "normal.pdf"
        _generar_pdf_tabla_normal(pdf)
        with pdfplumber.open(str(pdf)) as abierto:
            pagina = abierto.pages[0]
            (tabla,) = pagina.find_tables()
            assert parsers._split_merged_rows(pagina, tabla) == parsers._split_merged_rows(pagina, tabla, {})
            assert parsers._split_merged_rows(pagina, tabla) == tabla.extract()

    def test_espacio_de_otra_linea_no_parte_una_palabra(self):
        # ANAULA pág. 58: un espacio de la línea de arriba (top 3,4 pt más arriba) partía "prell ena"
        def char(texto, x0, x1, top):
            return {"text": texto, "x0": x0, "x1": x1, "top": top}

        palabra = [char("a", 10, 14, 100), char("b", 14, 18, 100), char("c", 22, 26, 100)]
        entre_palabras = char(" ", 18, 22, 100)
        dentro_de_palabra = char(" ", 13, 16, 100)
        de_otra_linea = char(" ", 18, 22, 96.6)
        al_final = char(" ", 26, 30, 100)
        assert parsers._espacios_entre(
            [entre_palabras, dentro_de_palabra, de_otra_linea, al_final], palabra,
        ) == [entre_palabras]
