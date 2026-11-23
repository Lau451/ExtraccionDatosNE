"""Clase "sub-tabla sin líneas leída como texto" (openspec comparativas-agente-formatos, tarea 1.33f).

Solo `parse_document_fragmentos` (PDF nativo, `_page_text_and_tables`). Formato Bionexo: el encabezado
de las respuestas ("Proveedor | Precio Unitario | ...") es una tabla con bordes de una sola fila y las
filas van debajo sin líneas, con celdas de varias líneas centradas en vertical. Sin esta clase llegaban
al modelo como líneas sueltas mezcladas y el modelo decidía qué líneas eran la celda de marca.

Se reconoce por la estructura, no por el cliente: cada palabra va a la columna del encabezado en cuya
franja empieza; cada línea de una celda está alineada a la izquierda o a la derecha de su columna; las
filas salen de la columna ancla (una línea por celda) y cada bloque de líneas de otra columna va a la
fila de ancla más cercana a su centro. Si algo no encaja, el texto queda como antes.
"""

from pathlib import Path

import pytest

from services.extraccion import parsers
from services.extraccion.parsers import parse_document_fragmentos

# franjas de columna del encabezado (x en puntos)
COLUMNAS = [150, 220, 270, 320, 375, 410, 455, 500]
ENCABEZADO = ["Proveedor", "Precio Unitario", "Valor Total", "Marca", "Embalaje", "Comentario", "Estado"]
TABLA_MD = (
    "| Proveedor | Precio Unitario | Valor Total | Marca | Embalaje | Comentario | Estado |\n"
    "| --- | --- | --- | --- | --- | --- | --- |\n"
)


def _encabezado(lienzo, y_abajo: float = 700, alto: float = 12) -> None:
    """Una fila con bordes: un rectángulo por celda, como en Bionexo."""
    for x0, x1, texto in zip(COLUMNAS, COLUMNAS[1:], ENCABEZADO):
        lienzo.rect(x0, y_abajo, x1 - x0, alto, stroke=1, fill=0)
        lienzo.drawString(x0 + 1, y_abajo + 4, texto)


def _celda(lienzo, columna: int, y_centro: float, lineas: list[str], derecha: bool = False) -> None:
    """Celda sin bordes: sus líneas (paso 7 pt) centradas en `y_centro`; "" es una línea en blanco."""
    y = y_centro + (len(lineas) - 1) * 7 / 2
    for linea in lineas:
        if linea:
            if derecha:
                lienzo.drawRightString(COLUMNAS[columna + 1] - 1, y, linea)
            else:
                lienzo.drawString(COLUMNAS[columna] + 1, y, linea)
        y -= 7


def _generar_pdf(destino: Path, filas, pie: str | None = "p/RelatPDC/relat_geral_pdc.jsp") -> None:
    """Página Bionexo: título, encabezado de respuestas y sus filas sin líneas. `filas` es una lista de (y_centro, {columna: [líneas]}); las columnas 1 y 2 (precios)
    van alineadas a la derecha."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    lienzo = canvas.Canvas(str(destino), pagesize=A4)
    lienzo.setFont("Helvetica", 6)
    lienzo.drawString(40, 800, "1/6/26, 9:50 a.m. Bionexo")
    _encabezado(lienzo)
    for y_centro, celdas in filas:
        for columna, lineas in celdas.items():
            _celda(lienzo, columna, y_centro, lineas, derecha=columna in (1, 2))
    if pie:
        lienzo.drawString(40, 60, pie)
    lienzo.showPage()
    lienzo.save()


FILAS_BIONEXO = [
    (680, {
        0: ["Pharmasur S.A."], 1: ["$ 8.481,00"], 2: ["$ 169.620,00"],
        3: ["CATETER I.V. N24", "DC TEFLON", "PM:661-116"], 4: ["x 1"], 5: ["-"], 6: ["-"],
    }),
    (640, {
        0: ["Drogueria y", "distribuidora Soldini"], 1: ["$ 1.928,40"], 2: ["$ 231.408,00"],
        3: ["PORTA"], 4: ["12"],
        5: ["Alcohol al", "70% x 1000", "ml. IBATIN", "Vto:", "30/10/2026"],
        # "Confirmado" va separado por una línea en blanco: su bloque solo queda más cerca de esta fila
        6: ["Confirmado", "", "Paola", "Mendieta", "29/05/2026"],
    }),
]


@pytest.fixture
def sin_servicios(monkeypatch):
    def no_llamar(*args, **kwargs):
        raise AssertionError("no debe llamar a Docling ni a Gemini")

    monkeypatch.setattr(parsers, "_docling_convert", no_llamar)
    monkeypatch.setattr(parsers, "_parse_image", no_llamar)


def _bloques(pdf: Path) -> list[str]:
    (fragmento,) = parse_document_fragmentos(pdf)
    assert fragmento.precios_perdidos == 0
    return fragmento.texto.split("\n\n")


class TestSubtablaSinLineas:
    def test_el_pdf_reproduce_el_encabezado_de_una_fila(self, tmp_path):
        import pdfplumber

        pdf = tmp_path / "bionexo.pdf"
        _generar_pdf(pdf, FILAS_BIONEXO)
        with pdfplumber.open(str(pdf)) as abierto:
            tablas = abierto.pages[0].find_tables()
            assert [tabla.extract() for tabla in tablas] == [[ENCABEZADO]]

    def test_filas_sin_lineas_salen_como_tabla_bajo_su_encabezado(self, tmp_path, sin_servicios):
        pdf = tmp_path / "bionexo.pdf"
        _generar_pdf(pdf, FILAS_BIONEXO)
        assert _bloques(pdf) == [
            "1/6/26, 9:50 a.m. Bionexo",
            TABLA_MD
            + "| Pharmasur S.A. | $ 8.481,00 | $ 169.620,00 | CATETER I.V. N24 DC TEFLON PM:661-116 | x 1 | - | - |\n"
            "| Drogueria y distribuidora Soldini | $ 1.928,40 | $ 231.408,00 | PORTA | 12"
            " | Alcohol al 70% x 1000 ml. IBATIN Vto: 30/10/2026 | Confirmado Paola Mendieta 29/05/2026 |",
            # la primera palabra que empieza a la izquierda de la tabla cierra la sub-tabla
            "p/RelatPDC/relat_geral_pdc.jsp",
        ]

    def test_una_sola_fila_tambien_es_sub_tabla(self, tmp_path, sin_servicios):
        pdf = tmp_path / "una_fila.pdf"
        _generar_pdf(pdf, FILAS_BIONEXO[:1], pie=None)
        assert _bloques(pdf)[1:] == [
            TABLA_MD
            + "| Pharmasur S.A. | $ 8.481,00 | $ 169.620,00 | CATETER I.V. N24 DC TEFLON PM:661-116 | x 1 | - | - |",
        ]

    def test_palabra_que_pisa_la_columna_siguiente_deja_el_texto_como_antes(self, tmp_path, sin_servicios):
        pdf = tmp_path / "pisa.pdf"
        filas = [(680, {0: ["Pharmasur S.A. Distribuidora Oficial"], 2: ["$ 8.481,00"], 3: ["PORTA"]})]
        _generar_pdf(pdf, filas, pie=None)
        # el mismo texto que antes de 1.33f
        assert _bloques(pdf)[1:] == [
            TABLA_MD.rstrip("\n"),
            "Pharmasur S.A. Distribuidora Oficial $ 8.481,00PORTA",
        ]

    def test_texto_corrido_bajo_el_encabezado_queda_como_antes(self, tmp_path, sin_servicios):
        # un párrafo: sus líneas no están alineadas a las columnas
        pdf = tmp_path / "parrafo.pdf"
        filas = [(680, {0: ["Las ofertas se evaluan segun el pliego y los precios incluyen IVA y flete."]})]
        _generar_pdf(pdf, filas, pie=None)
        assert _bloques(pdf)[1:] == [
            TABLA_MD.rstrip("\n"),
            "Las ofertas se evaluan segun el pliego y los precios incluyen IVA y flete.",
        ]

    def test_bloque_que_abarca_dos_filas_deja_el_texto_como_antes(self, tmp_path, sin_servicios):
        # el comentario no tiene huecos entre las dos filas: no se sabe de cuál es
        pdf = tmp_path / "ambiguo.pdf"
        filas = [
            (680, {0: ["Pharmasur S.A."], 1: ["$ 8.481,00"]}),
            (659, {0: ["DNM Farma S.A."], 1: ["$ 9.895,00"]}),
            (669.5, {5: ["linea 1", "linea 2", "linea 3", "linea 4"]}),
        ]
        _generar_pdf(pdf, filas, pie=None)
        assert _bloques(pdf)[1:] == [
            TABLA_MD.rstrip("\n"),
            "Pharmasur S.A. $ 8.481,00 linea 1\nlinea 2\nlinea 3\nDNM Farma S.A. $ 9.895,00 linea 4",
        ]


# --- tarea 1.33f b: continuación en la página siguiente con el encabezado de la página anterior ---

CABECERA = [("texto", 24, 800, "1/6/26, 9:50 a.m."), ("texto", 300, 800, "Bionexo")]
PIE = ("texto", 24, 15, "p/RelatPDC/relat_geral_pdc.jsp")
# filas de la página 1; la última llega al final de la página (su marca sigue en la página 2)
FILAS_PAGINA_1 = [
    (680, {0: ["Pharmasur S.A."], 1: ["$ 8.481,00"], 2: ["$ 169.620,00"], 3: ["PORTA"], 4: ["x 1"]}),
    (40, {0: ["DNM Farma S.A."], 1: ["$ 1.000,00"], 2: ["$ 20.000,00"], 3: ["ALCOHOL ETILICO"], 4: ["12"]}),
]
# resto de la celda de marca de la última fila de la página 1: sin ancla propia
RESTO_DE_CELDA = (780, {3: ["ALCOHOL AL 96°", "PURO X 1 LT", "BIALCOHOL"]})
FILAS_CONTINUACION = [
    (750, {0: ["Soldini S.A."], 1: ["$ 2.500,00"], 2: ["$ 50.000,00"], 3: ["IBATIN"], 4: ["1"]}),
    (720, {0: ["Gador S.A."], 1: ["$ 3.100,50"], 2: ["$ 62.010,00"], 3: ["GADOR", "X 10"], 4: ["10"]}),
]
FILA_NUEVA = (665, {0: ["Rigoni S.A."], 1: ["$ 4.200,00"], 2: ["$ 84.000,00"], 3: ["RIGONI"], 4: ["5"]})
FILAS_MD_CONTINUACION = (
    "| Soldini S.A. | $ 2.500,00 | $ 50.000,00 | IBATIN | 1 |  |  |\n"
    "| Gador S.A. | $ 3.100,50 | $ 62.010,00 | GADOR X 10 | 10 |  |  |"
)
FILA_MD_NUEVA = "| Rigoni S.A. | $ 4.200,00 | $ 84.000,00 | RIGONI | 5 |  |  |"


def _tabla_dos_filas(lienzo, y_abajo: float) -> None:
    """Tabla con bordes de dos filas y dos columnas (no es un encabezado de una fila)."""
    for fila, y in enumerate((y_abajo + 12, y_abajo)):
        for x0, x1 in ((150, 320), (320, 500)):
            lienzo.rect(x0, y, x1 - x0, 12, stroke=1, fill=0)
            lienzo.drawString(x0 + 1, y + 4, f"Nota {fila + 1} {x0}")


def _generar_paginas(destino: Path, paginas: list[list[tuple]]) -> None:
    """Un PDF de varias páginas; cada página es una lista de elementos:
    ("texto", x, y, texto), ("encabezado", y_abajo), ("filas", filas) o ("tabla", y_abajo)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    lienzo = canvas.Canvas(str(destino), pagesize=A4)
    for pagina in paginas:
        lienzo.setFont("Helvetica", 6)
        for elemento, *args in pagina:
            if elemento == "texto":
                x, y, texto = args
                lienzo.drawString(x, y, texto)
            elif elemento == "encabezado":
                _encabezado(lienzo, args[0])
            elif elemento == "filas":
                for y_centro, celdas in args[0]:
                    for columna, lineas in celdas.items():
                        _celda(lienzo, columna, y_centro, lineas, derecha=columna in (1, 2))
            elif elemento == "tabla":
                _tabla_dos_filas(lienzo, args[0])
        lienzo.showPage()
    lienzo.save()


def _paginas(pdf: Path) -> list[list[str]]:
    fragmentos = parse_document_fragmentos(pdf)
    assert [f.precios_perdidos for f in fragmentos] == [0] * len(fragmentos)
    return [f.texto.split("\n\n") for f in fragmentos]


PAGINA_1 = [*CABECERA, ("encabezado", 700), ("filas", FILAS_PAGINA_1), PIE]
PAGINA_2 = [
    *CABECERA, ("filas", [RESTO_DE_CELDA, *FILAS_CONTINUACION]),
    ("encabezado", 680), ("filas", [FILA_NUEVA]), PIE,
]


class TestContinuacionEnLaPaginaSiguiente:
    def test_continuacion_se_arma_con_el_encabezado_de_la_pagina_anterior(self, tmp_path, sin_servicios):
        pdf = tmp_path / "continuacion.pdf"
        _generar_paginas(pdf, [PAGINA_1, PAGINA_2])
        assert _paginas(pdf)[1] == [
            "1/6/26, 9:50 a.m. Bionexo",
            # resto de la celda de la página anterior: texto antes de la tabla
            "ALCOHOL AL 96°\nPURO X 1 LT\nBIALCOHOL",
            TABLA_MD + FILAS_MD_CONTINUACION,
            TABLA_MD + FILA_MD_NUEVA,
            "p/RelatPDC/relat_geral_pdc.jsp",
        ]

    def test_sin_arrastre_si_la_region_termina_en_una_tabla(self, tmp_path, sin_servicios):
        pdf = tmp_path / "sin_arrastre.pdf"
        pagina_1 = [*CABECERA, ("encabezado", 700), ("filas", FILAS_PAGINA_1[:1]), ("tabla", 100), PIE]
        _generar_paginas(pdf, [pagina_1, PAGINA_2])
        # la página 2 sale como antes de 1.33f b
        assert _paginas(pdf)[1] == PAGINA_2_COMO_ANTES

    def test_pagina_sin_tablas_toda_continuacion_y_el_encabezado_sigue(self, tmp_path, sin_servicios):
        pdf = tmp_path / "sin_tablas.pdf"
        pagina_2 = [*CABECERA, ("filas", [RESTO_DE_CELDA, *FILAS_CONTINUACION]), PIE]
        pagina_3 = [*CABECERA, ("filas", [FILA_NUEVA]), PIE]
        _generar_paginas(pdf, [PAGINA_1, pagina_2, pagina_3])
        paginas = _paginas(pdf)
        assert paginas[1] == [
            "1/6/26, 9:50 a.m. Bionexo",
            "ALCOHOL AL 96°\nPURO X 1 LT\nBIALCOHOL",
            TABLA_MD + FILAS_MD_CONTINUACION,
            "p/RelatPDC/relat_geral_pdc.jsp",
        ]
        assert paginas[2] == [
            "1/6/26, 9:50 a.m. Bionexo",
            TABLA_MD + FILA_MD_NUEVA,
            "p/RelatPDC/relat_geral_pdc.jsp",
        ]

    def test_texto_corrido_arriba_de_la_pagina_queda_como_antes(self, tmp_path, sin_servicios):
        pdf = tmp_path / "parrafo.pdf"
        parrafo = ("texto", 151, 760, "Las ofertas se evaluan segun el pliego y los precios incluyen IVA y flete.")
        pagina_2 = [*CABECERA, parrafo, ("encabezado", 680), ("filas", [FILA_NUEVA]), PIE]
        pagina_3 = [*CABECERA, parrafo, PIE]
        _generar_paginas(pdf, [PAGINA_1, pagina_2])
        assert _paginas(pdf)[1] == PARRAFO_COMO_ANTES
        _generar_paginas(pdf, [PAGINA_1, pagina_3])
        assert _paginas(pdf)[1] == PARRAFO_SIN_TABLAS_COMO_ANTES


# salidas antes de 1.33f b (registradas con el parser de 060c3a6)
PAGINA_2_COMO_ANTES = [
    "1/6/26, 9:50 a.m. Bionexo\nALCOHOL AL 96°\nPURO X 1 LT\nBIALCOHOL\n"
    "Soldini S.A. $ 2.500,00 $ 50.000,00IBATIN 1\nGADOR\nGador S.A. $ 3.100,50 $ 62.010,00 10\nX 10",
    TABLA_MD + FILA_MD_NUEVA,
    "p/RelatPDC/relat_geral_pdc.jsp",
]
PARRAFO_COMO_ANTES = [
    "1/6/26, 9:50 a.m. Bionexo\nLas ofertas se evaluan segun el pliego y los precios incluyen IVA y flete.",
    TABLA_MD + FILA_MD_NUEVA,
    "p/RelatPDC/relat_geral_pdc.jsp",
]
PARRAFO_SIN_TABLAS_COMO_ANTES = [
    "1/6/26, 9:50 a.m. Bionexo\nLas ofertas se evaluan segun el pliego y los precios incluyen IVA y flete.\n"
    "p/RelatPDC/relat_geral_pdc.jsp",
]
