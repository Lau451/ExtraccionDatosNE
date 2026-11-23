"""Clase "palabra cortada por el borde de la celda"
(openspec comparativas-agente-formatos, tarea 1.33h).

Solo `parse_document_fragmentos` (PDF nativo, `_page_text_and_tables`). Una palabra de la última columna
que pasa el borde derecho de la tabla queda cortada: la celda tiene solo las letras que caen dentro
("Drog Centenar") y el resto ("io") sale como una línea de texto suelta. Decisión del usuario: completar
la palabra con las letras que no caen en ninguna celda, sin duplicar texto de celdas vecinas.
- la cola va a la celda de la letra que continúa (celda de `extract()` o celda armada con los
  caracteres sueltos de 1.33b), en la misma línea de esa celda, y deja el texto libre;
- el texto a la derecha de la tabla que no toca la palabra sigue como texto libre;
- las tablas sin palabras cortadas salen igual que antes.
"""

from pathlib import Path

import pytest

from services.extraccion import parsers
from services.extraccion.parsers import Fragmento, parse_document_fragmentos


def _lineas(lienzo, horizontales, verticales) -> None:
    for y, x0, x1 in horizontales:
        lienzo.line(x0, y, x1, y)
    for x, y0, y1 in verticales:
        lienzo.line(x, y0, x, y1)


XS = [60, 110, 260, 360, 460]


def _generar_pdf(destino: Path, horizontales, textos) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    lienzo = canvas.Canvas(str(destino), pagesize=A4)
    lienzo.setFont("Helvetica", 9)
    lienzo.drawString(60, 780, "Comparativa de precios - Licitacion 12/26")
    _lineas(lienzo, horizontales, [(x, 700, 760) for x in XS])
    for x, y, texto in textos:
        lienzo.drawString(x, y, texto)
    lienzo.showPage()
    lienzo.save()


FILAS = [
    (726, ["1", "PARACETAMOL 500MG", "$ 100,00", "$ 4.087,97"]),
    (706, ["2", "IBUPROFENO 400MG", "$ 200,00", "$ 161,53"]),
]


def _textos(encabezado_beta: str, x_beta: float = 404) -> list:
    textos = [(x + 4, 746, t) for x, t in zip(XS, ["Renglon", "Descripcion", "ALFA"])]
    textos.append((x_beta, 746, encabezado_beta))
    for y, fila in FILAS:
        textos.extend((x + 4, y, t) for x, t in zip(XS, fila))
    return textos


def _generar_pdf_sin_horizontales(destino: Path) -> None:
    """La última columna no tiene líneas horizontales arriba (como LIC PRIV): su encabezado sale de
    los caracteres sueltos (1.33b) y "Drog Centenario" pasa el borde derecho (x 460)."""
    _generar_pdf(
        destino,
        [(760, 60, 360), (740, 60, 360), (720, 60, 460), (700, 60, 460)],
        _textos("Drog Centenario"),
    )


def _generar_pdf_con_bordes(destino: Path, encabezado: str = "Drog Centenario", extra=()) -> None:
    """Tabla con todos los bordes; el encabezado de la última columna puede pasar el borde derecho."""
    _generar_pdf(
        destino,
        [(760, 60, 460), (740, 60, 460), (720, 60, 460), (700, 60, 460)],
        _textos(encabezado) + list(extra),
    )


def _generar_pdf_dos_lineas(destino: Path) -> None:
    """El encabezado de la última columna tiene dos líneas; la segunda pasa el borde derecho."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    lienzo = canvas.Canvas(str(destino), pagesize=A4)
    lienzo.setFont("Helvetica", 9)
    lienzo.drawString(60, 780, "Comparativa de precios - Licitacion 12/26")
    _lineas(
        lienzo,
        [(770, 60, 460), (740, 60, 460), (720, 60, 460), (700, 60, 460)],
        [(x, 700, 770) for x in XS],
    )
    textos = [(x + 4, 746, t) for x, t in zip(XS, ["Renglon", "Descripcion", "ALFA"])]
    textos += [(364, 758, "Drogueria"), (404, 746, "Drog Centenario")]
    for y, fila in FILAS:
        textos.extend((x + 4, y, t) for x, t in zip(XS, fila))
    for x, y, texto in textos:
        lienzo.drawString(x, y, texto)
    lienzo.showPage()
    lienzo.save()


def _generar_pdf_libre(destino: Path, textos, derechos=(), vecina: bool = False) -> None:
    """Tabla con todos los bordes y textos a medida; `derechos` se dibujan alineados a la derecha y
    `vecina` agrega otra tabla con bordes en x 470-570, a la derecha de la primera."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    lienzo = canvas.Canvas(str(destino), pagesize=A4)
    lienzo.setFont("Helvetica", 9)
    lienzo.drawString(60, 780, "Comparativa de precios - Licitacion 12/26")
    ys = [760, 740, 720, 700]
    _lineas(lienzo, [(y, 60, 460) for y in ys], [(x, 700, 760) for x in XS])
    if vecina:
        _lineas(lienzo, [(y, 470, 570) for y in ys], [(x, 700, 760) for x in (470, 570)])
    for x, y, texto in textos:
        lienzo.drawString(x, y, texto)
    for x, y, texto in derechos:
        lienzo.drawRightString(x, y, texto)
    lienzo.showPage()
    lienzo.save()


def _textos_base(beta: list) -> list:
    """Las tres primeras columnas de siempre; `beta` son los textos (x, y, texto) de la última."""
    textos = [(x + 4, 746, t) for x, t in zip(XS, ["Renglon", "Descripcion", "ALFA"])]
    for y, fila in FILAS:
        textos.extend((x + 4, y, t) for x, t in zip(XS, fila[:3]))
    return textos + list(beta)


@pytest.fixture
def sin_servicios(monkeypatch):
    def no_llamar(*args, **kwargs):
        raise AssertionError("no debe llamar a Docling ni a Gemini")

    monkeypatch.setattr(parsers, "_docling_convert", no_llamar)
    monkeypatch.setattr(parsers, "_parse_image", no_llamar)


def _fragmento(encabezado_beta: str, despues: str = "") -> list[Fragmento]:
    return [Fragmento(paginas=(1, 1), hoja=None, texto=(
        "Comparativa de precios - Licitacion 12/26\n\n"
        f"| Renglon | Descripcion | ALFA | {encabezado_beta} |\n"
        "| --- | --- | --- | --- |\n"
        "| 1 | PARACETAMOL 500MG | $ 100,00 | $ 4.087,97 |\n"
        "| 2 | IBUPROFENO 400MG | $ 200,00 | $ 161,53 |"
        f"{despues}"
    ), precios_perdidos=0)]


class TestPalabraCortadaPorElBorde:
    def test_el_pdf_reproduce_la_celda_sin_borde(self, tmp_path):
        import pdfplumber

        pdf = tmp_path / "sin_horizontales.pdf"
        _generar_pdf_sin_horizontales(pdf)
        with pdfplumber.open(str(pdf)) as abierto:
            (tabla,) = abierto.pages[0].find_tables()
            assert [fila[3] for fila in tabla.extract()] == [None, None, "$ 161,53"]
            assert tabla.bbox[2] == pytest.approx(460, abs=1)

    def test_celda_armada_con_sueltos_tiene_la_palabra_entera(self, tmp_path, sin_servicios):
        pdf = tmp_path / "sin_horizontales.pdf"
        _generar_pdf_sin_horizontales(pdf)
        assert parse_document_fragmentos(pdf) == _fragmento("Drog Centenario")

    def test_el_pdf_reproduce_la_celda_cortada(self, tmp_path):
        import pdfplumber

        pdf = tmp_path / "con_bordes.pdf"
        _generar_pdf_con_bordes(pdf)
        with pdfplumber.open(str(pdf)) as abierto:
            (tabla,) = abierto.pages[0].find_tables()
            encabezado = tabla.extract()[0][3]
            assert encabezado.startswith("Drog Centena") and encabezado != "Drog Centenario"

    def test_celda_con_bordes_tiene_la_palabra_entera(self, tmp_path, sin_servicios):
        pdf = tmp_path / "con_bordes.pdf"
        _generar_pdf_con_bordes(pdf)
        assert parse_document_fragmentos(pdf) == _fragmento("Drog Centenario")

    def test_la_cola_va_a_su_linea_de_la_celda(self, tmp_path, sin_servicios):
        import pdfplumber

        pdf = tmp_path / "dos_lineas.pdf"
        _generar_pdf_dos_lineas(pdf)
        with pdfplumber.open(str(pdf)) as abierto:
            (tabla,) = abierto.pages[0].find_tables()
            assert tabla.extract()[0][3].split("\n")[0] == "Drogueria"
        assert parse_document_fragmentos(pdf) == _fragmento("Drogueria Drog Centenario")

    def test_texto_a_la_derecha_que_no_toca_la_palabra_sigue_suelto(self, tmp_path, sin_servicios):
        pdf = tmp_path / "nota.pdf"
        _generar_pdf_con_bordes(pdf, encabezado="BETA", extra=[(463, 726, "(*)")])
        assert parse_document_fragmentos(pdf) == [Fragmento(paginas=(1, 1), hoja=None, texto=(
            "Comparativa de precios - Licitacion 12/26\n\n"
            "| Renglon | Descripcion | ALFA | BETA |\n"
            "| --- | --- | --- | --- |\n"
            "| 1 | PARACETAMOL 500MG | $ 100,00 | $ 4.087,97 |\n"
            "| 2 | IBUPROFENO 400MG | $ 200,00 | $ 161,53 |\n\n"
            "(*)"
        ), precios_perdidos=0)]

    def test_tabla_vecina_a_la_derecha_no_cambia(self, tmp_path, sin_servicios):
        import pdfplumber

        pdf = tmp_path / "vecina.pdf"
        _generar_pdf_libre(pdf, _textos("Drog Centenario") + [
            (474, 746, "GAMA"), (474, 726, "$ 9,00"), (474, 706, "$ 8,00"),
        ], vecina=True)
        with pdfplumber.open(str(pdf)) as abierto:
            assert len(abierto.pages[0].find_tables()) == 2
        (fragmento,) = parse_document_fragmentos(pdf)
        # la tabla vecina sale como texto libre, igual que en HEAD antes de 1.33h
        assert fragmento == _fragmento("Drog Centenario", "\n\nGAMA\n$ 9,00\n$ 8,00")[0]
        assert "rio" not in fragmento.texto.replace("Centenario", "")

    def test_hueco_apenas_mayor_que_la_tolerancia_no_es_cola(self, tmp_path, sin_servicios):
        pdf = tmp_path / "tolerancia.pdf"
        _generar_pdf_libre(
            pdf,
            _textos_base([(368, 746, "BETA"), (368, 706, "$ 161,53"), (459.6 + 1.05, 726, "(*)")]),
            derechos=[(459.6, 726, "$ 4.087,97")],
        )
        assert parse_document_fragmentos(pdf) == _fragmento("BETA", "\n\n(*)")

    def test_dos_filas_cortadas(self, tmp_path, sin_servicios):
        pdf = tmp_path / "dos_filas.pdf"
        _generar_pdf_libre(pdf, _textos_base([
            (368, 746, "BETA"), (404, 726, "Drog Centenario"), (404, 706, "Drog del Litoral (1)"),
        ]))
        assert parse_document_fragmentos(pdf) == [Fragmento(paginas=(1, 1), hoja=None, texto=(
            "Comparativa de precios - Licitacion 12/26\n\n"
            "| Renglon | Descripcion | ALFA | BETA |\n"
            "| --- | --- | --- | --- |\n"
            "| 1 | PARACETAMOL 500MG | $ 100,00 | Drog Centenario |\n"
            "| 2 | IBUPROFENO 400MG | $ 200,00 | Drog del Litoral |\n\n"
            "(1)"
        ), precios_perdidos=0)]

    def test_tabla_sin_palabra_cortada_sale_igual_que_antes(self, tmp_path, sin_servicios):
        pdf = tmp_path / "normal.pdf"
        _generar_pdf_con_bordes(pdf, encabezado="BETA")
        # el mismo fragmento que daba el parser antes de 1.33h
        assert parse_document_fragmentos(pdf) == _fragmento("BETA")
