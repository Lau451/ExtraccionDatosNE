"""Tablas de comparativas en PDF con encabezado apilado (openspec comparativas-agente-formatos, tarea 2.2f).

Solo el camino de comparativas (`parse_document_fragmentos` -> `_page_text_and_tables`). Formato
PEDIDO 1924: el encabezado ocupa varias filas escalonadas (un fragmento del nombre del proveedor por
fila, "Cant. Precio, marca y comentario" debajo) y cada renglón ocupa varias filas, con el precio y el
comienzo de la descripción por encima de la fila que tiene el número de renglón. Se rearma por
geometría: un renglón es la franja entre dos reglas horizontales que cruzan más del 90 % del ancho de
la tabla; cada palabra va a su (franja, columna) y cada celda se une de arriba hacia abajo. Si algo
no encaja (menos de 2 franjas, una franja con 0 o 2+ números de renglón), la tabla sale como antes.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from services.extraccion import parsers
from services.extraccion.parsers import _extract_native_pdf_fragmentos

PEDIDO_1924 = Path(
    "C:/Users/LAUREANO/OneDrive/Escritorio/nuevas compas/"
    "Comparativa de Precios correspondiente al Expediente 001791 PEDIDO 1924.pdf"
)

# columnas: 0 Item, 1 Cant., 2 Articulo, 3-4 proveedor A (cant | precio y comentario), 5-6 proveedor B
BORDES = [0, 10, 30, 60, 70, 90, 100, 120]
# celdas combinadas del encabezado (pdfplumber numera la columna por el borde izquierdo de la celda)
CELDAS = [(60, 0, 90, 40), (60, 40, 90, 47), (90, 0, 120, 40)]
# encabezado 0-40, subencabezado 40-52, renglones 52-80, 80-110, 110-140
REGLAS = [0, 40, 52, 80, 110, 140]


def _p(texto: str, x0: float, top: float, ancho: float = 6, alto: float = 3.6) -> dict:
    return {"text": texto, "x0": x0, "x1": x0 + ancho, "top": top, "bottom": top + alto}


def _encabezado_apilado() -> list[dict]:
    return [
        # nombres escalonados: A en las filas 2 y 8, B en 5, 11 y 17; colas "S.C." y "S.R.L."
        _p("DROGUERIA", 62, 2, 20), _p("CENTENARIO", 62, 8, 20), _p("S.C.", 66, 33),
        _p("DNM", 91, 5), _p("FARMA", 98, 11), _p("S.A.", 92, 17),
        # subencabezado: la cola de B queda sobre la línea de "Cant.", que va algo más abajo que "Precio,"
        _p("S.R.L.", 92, 40.5),
        _p("Item", 1, 45), _p("Cant.", 11, 45), _p("Articulo", 31, 45),
        _p("Cant.", 61, 45), _p("Precio,", 72, 43.6), _p("comentario", 72, 48.2),
        _p("Cant.", 91, 45), _p("Precio,", 102, 43.6), _p("comentario", 102, 48.2),
    ]


def _renglones() -> list[dict]:
    return [
        # renglón 1: precio y descripción arriba de la fila del número
        _p("1.040,7300", 71, 54, 15), _p("GENOZYM", 71, 58.8), _p("998,0000", 101, 60, 15),
        _p("CLOMIFENO,", 31, 62), _p("1", 1, 64), _p("60", 11, 64), _p("60", 61, 64), _p("mg", 31, 66.4),
        # renglón 2: solo B cotiza
        _p("398,7900", 101, 82, 15), _p("SOFIA", 101, 86.8), _p("DESOGESTREL", 31, 88),
        _p("2", 1, 90), _p("1680", 11, 90), _p("1680", 91, 90),
        # renglón 3
        _p("12,5000", 71, 112, 15), _p("3", 1, 120), _p("10", 11, 120), _p("IBUPROFENO", 31, 120),
    ]


def test_filas_por_bandas_une_encabezado_apilado_y_renglones_de_varias_filas():
    filas = parsers._filas_por_bandas(_encabezado_apilado() + _renglones(), REGLAS, BORDES, CELDAS)

    assert filas == [
        ["Item", "Cant.", "Articulo", "DROGUERIA CENTENARIO S.C.", "", "DNM FARMA S.A. S.R.L.", ""],
        ["1", "60", "CLOMIFENO, mg", "60", "1.040,7300 GENOZYM", "", "998,0000"],
        ["2", "1680", "DESOGESTREL", "", "", "1680", "398,7900 SOFIA"],
        ["3", "10", "IBUPROFENO", "", "12,5000", "", ""],
    ]


def test_filas_por_bandas_la_franja_entre_el_encabezado_y_el_primer_renglon_es_una_fila_sin_numero():
    # tarea 2.2f T4: la página sigue el último renglón de la anterior (PEDIDO 1924 página 3, el resto
    # de la celda Unidad del renglón 21): esa franja no es encabezado
    reglas = [0, 40, 52, 60, 80, 110, 140]
    renglones = [dict(p, top=p["top"] + 8, bottom=p["bottom"] + 8) for p in _renglones()]
    resto = [_p("mg+", 31, 53), _p("B12", 31, 56)]

    filas = parsers._filas_por_bandas(_encabezado_apilado() + resto + renglones, reglas, BORDES, CELDAS)

    assert filas[0] == ["Item", "Cant.", "Articulo", "DROGUERIA CENTENARIO S.C.", "", "DNM FARMA S.A. S.R.L.", ""]
    assert filas[1] == ["", "", "mg+ B12", "", "", "", ""]
    assert [f[0] for f in filas[2:]] == ["1", "2", "3"]


def test_filas_por_bandas_vuelve_a_la_tabla_de_hoy_si_las_franjas_no_encajan():
    palabras = _encabezado_apilado() + _renglones()

    # una franja con dos números de renglón (dos renglones sin regla entre ellos)
    assert parsers._filas_por_bandas(palabras, [0, 40, 52, 110, 140], BORDES, CELDAS) is None
    # una franja de datos sin número de renglón
    sin_numero = [p for p in palabras if p["text"] != "2"]
    assert parsers._filas_por_bandas(sin_numero, REGLAS, BORDES, CELDAS) is None
    # menos de 2 franjas
    assert parsers._filas_por_bandas(palabras, [0, 140], BORDES, CELDAS) is None
    # sin columna "Item" en el encabezado
    sin_item = [p for p in palabras if p["text"] != "Item"]
    assert parsers._filas_por_bandas(sin_item, REGLAS, BORDES, CELDAS) is None
    # pdfplumber leyó en la columna de renglón otra cantidad de números que franjas
    assert parsers._filas_por_bandas(palabras, REGLAS, BORDES, CELDAS, renglones=[4, 3, 0, 0, 0, 0, 0]) is None
    assert parsers._filas_por_bandas(palabras, REGLAS, BORDES, CELDAS, renglones=[3, 4, 0, 0, 0, 0, 0]) is not None


def _h(y: float, x0: float, x1: float) -> dict:
    return {"orientation": "h", "top": y, "x0": x0, "x1": x1}


def test_reglas_anchas_solo_las_que_cruzan_la_tabla():
    bordes = [
        _h(0, 0, 120),
        _h(20, 0, 50),                    # regla parcial (entre fragmentos del encabezado)
        _h(40, 0, 60), _h(40, 60, 120),   # dos tramos que juntos cruzan la tabla
        _h(51.5, 0, 120), _h(52.5, 0, 120),  # regla gruesa: una sola
        {"orientation": "v", "top": 0, "x0": 60, "x1": 60},
    ]

    assert parsers._reglas_anchas(bordes, (0, 0, 120, 140)) == [0, 40, 52.0, 140]


def _tabla(filas: list[tuple[tuple[float, float], list]]):
    return SimpleNamespace(
        rows=[SimpleNamespace(bbox=(0, top, 100, bottom)) for (top, bottom), _ in filas],
        extract=lambda: [celdas for _, celdas in filas],
    )


def test_encabezado_apilado_por_filas_escalonadas():
    apilado = _tabla([
        ((0, 30), ["Item", "Cant.", "Droguería", None]),
        ((4, 11), [None, None, None, "Drogueria"]),
        ((8, 15), [None, None, "BOSCH -", None]),
        ((12, 19), [None, None, None, "Biomedic"]),
        ((30, 60), ["1", "60", "1.040,7300", None]),
    ])
    una_fila = _tabla([
        ((0, 20), ["Item", "Cant.", "DROGUERIA\nALFA", "DROGUERIA\nBETA"]),
        ((20, 40), ["1", "60", "10,00", "11,00"]),
        ((40, 60), ["2", "70", "12,00", "13,00"]),
    ])

    assert parsers._encabezado_apilado(apilado) is True
    assert parsers._encabezado_apilado(una_fila) is False


def test_tabla_de_encabezado_de_una_fila_sale_igual_que_antes(tmp_path):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle

    destino = tmp_path / "una_fila.pdf"
    tabla = Table([
        ["Item", "Cant.", "Articulo", "DROGUERIA\nALFA S.A.", "DROGUERIA\nBETA SRL"],
        ["1", "60", "CLOMIFENO 50 mg\nComp.", "1.040,7300\nLAB: GENOZYM", "998,0000"],
        ["2", "1680", "DESOGESTREL 75 mcg", "", "398,7900\nSOFIA"],
    ])
    tabla.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black)]))
    SimpleDocTemplate(str(destino), pagesize=A4).build([tabla])

    fragmentos = _extract_native_pdf_fragmentos(destino)
    # ninguna tabla rearmada por franjas (tarea 2.2f T4, S9)
    assert [f.encabezados_por_bandas for f in fragmentos] == [()]
    # salida de la versión anterior a la tarea 2.2f, byte a byte
    assert [f.texto for f in fragmentos] == [
        "| Item | Cant. | Articulo | DROGUERIA ALFA S.A. | DROGUERIA BETA SRL |\n"
        "| --- | --- | --- | --- | --- |\n"
        "| 1 | 60 | CLOMIFENO 50 mg Comp. | 1.040,7300 LAB: GENOZYM | 998,0000 |\n"
        "| 2 | 1680 | DESOGESTREL 75 mcg |  | 398,7900 SOFIA |"
    ]


def _tabla_md(texto: str) -> list[list[str]]:
    lineas = [linea for linea in texto.splitlines() if linea.startswith("| ")]
    return [[c.strip() for c in linea[2:-2].split(" | ")] for linea in lineas if not linea.startswith("| ---")]


@pytest.mark.skipif(not PEDIDO_1924.exists(), reason="PDF local de PEDIDO 1924 no disponible")
def test_pedido_1924_cada_renglon_con_sus_precios_bajo_su_proveedor():
    fragmentos = _extract_native_pdf_fragmentos(PEDIDO_1924)
    filas = _tabla_md(fragmentos[0].texto)
    encabezado = filas[0]
    columna = {nombre: k for k, nombre in enumerate(encabezado) if nombre}

    assert encabezado[:4] == ["Item", "Cant.", "Artículo", "Unidad"]
    assert columna["Droguería BOSCH - GRUPO BOSCH S.C."] == 6
    assert columna["DROGUERIA CENTENARIO S.A."] == 8
    assert columna["DROGUERIA FEDERALPHARMA de REGIONAL MED SRL"] == 16
    assert columna["DROGUERIA NUEVA ERA ROSARIO S.R.L."] == 26
    assert encabezado[7] == "" and encabezado[9] == ""

    def precio(renglon: str, proveedor: str, orden: int = 0) -> str:
        datos = [f for f in filas[1:] if f[0] == renglon][orden]
        return datos[columna[proveedor] + 1].split(" ")[0]

    bosch, centenario = "Droguería BOSCH - GRUPO BOSCH S.C.", "DROGUERIA CENTENARIO S.A."
    comarsa, litoral = "DROGUERIA COMARSA S.A.", "DROGUERIA DEL LITORAL S.A."
    assert precio("1", bosch) == "1.040,7300"
    assert precio("2", bosch) == "398,7900"
    assert precio("2", litoral) == "417,4629"
    assert precio("2", "DROGUERIA CIAFARMA") == "333,0600"
    assert precio("3", litoral) == "96,7600"
    assert precio("3", "DROGUERIA FEDERALPHARMA de REGIONAL MED SRL") == "121,2000"
    assert precio("4", bosch) == "124,3400"
    assert precio("4", comarsa) == "120,5200"
    assert precio("4", "DROGUERIA NUEVA ERA ROSARIO S.R.L.") == "210,2340"
    assert precio("4", "DROGUERIA FEDERALPHARMA de REGIONAL MED SRL", orden=1) == "163,6000"
    assert precio("5", bosch) == "210,0900"
    assert precio("5", centenario) == "259,0000"
    assert precio("5", comarsa) == "333,7200"
    assert precio("5", litoral) == "256,7040"

    # el encabezado repetido en la página 2 es el mismo encabezado, no datos
    pagina_2 = _tabla_md(fragmentos[1].texto)
    assert pagina_2[0] == encabezado
    # tarea 2.2f T4: primero el resto del renglón 8 de la página 1, una fila sin número (antes se perdía
    # en el encabezado)
    assert pagina_2[1][0] == "" and "COMP. X 1 CAJA X 1000" in pagina_2[1]
    assert all(f[0].isdigit() for f in pagina_2[2:])


@pytest.mark.skipif(not PEDIDO_1924.exists(), reason="PDF local de PEDIDO 1924 no disponible")
def test_pedido_1924_cada_fragmento_nombra_el_encabezado_de_su_tabla_rearmada():
    # tarea 2.2f T4, S9: el encabezado de cada tabla rearmada, tal como sale en el texto
    fragmentos = _extract_native_pdf_fragmentos(PEDIDO_1924)
    encabezado = next(linea for linea in fragmentos[0].texto.splitlines() if linea.startswith("| Item |"))

    assert [f.encabezados_por_bandas for f in fragmentos] == [(encabezado,)] * 4 + [()]


@pytest.mark.skipif(not PEDIDO_1924.exists(), reason="PDF local de PEDIDO 1924 no disponible")
def test_pedido_1924_pagina_3_cortada_dentro_del_renglon_31_se_rearma_completa():
    # tarea 2.2f T4, S10: la tabla de pdfplumber termina en y 526 dentro del renglón 31 (su número en
    # 532): la última franja se completa hasta la regla ancha siguiente (y 552)
    fragmentos = _extract_native_pdf_fragmentos(PEDIDO_1924)
    filas = _tabla_md(fragmentos[2].texto)
    encabezado = _tabla_md(fragmentos[0].texto)[0]
    columna = {nombre: k for k, nombre in enumerate(encabezado) if nombre}

    assert filas[0] == encabezado
    # primero el resto del renglón 21 de la página 2 (celda Unidad), una fila sin número
    assert filas[1][:4] == ["", "", "", "mg+ Vit B12 0,1 mg)"] and not any(filas[1][4:])
    assert [f[0] for f in filas[2:]] == [str(n) for n in range(21, 32)]

    def precio(renglon: str, proveedor: str) -> str:
        datos = next(f for f in filas[1:] if f[0] == renglon)
        return datos[columna[proveedor] + 1].split(" ")[0]

    bosch, comarsa, litoral = "Droguería BOSCH - GRUPO BOSCH S.C.", "DROGUERIA COMARSA S.A.", "DROGUERIA DEL LITORAL S.A."
    nueva_era = "DROGUERIA NUEVA ERA ROSARIO S.R.L."
    assert precio("30", bosch) == "463,7600"
    assert precio("30", comarsa) == "816,5400"
    assert precio("30", litoral) == "612,5000"
    assert precio("30", nueva_era) == "606,8000"
    assert precio("30", "DROGUERIA MG") == "590,0000"
    assert precio("31", bosch) == "25.939,9800"
    assert precio("31", comarsa) == "32.369,9400"
    assert precio("31", litoral) == "27.128,2000"
    assert precio("31", "MACROPHARMA SA") == "33.718,6700"
    assert precio("31", nueva_era) == "24.750,0000"
    assert precio("31", "DROGUERIA KELLERHOFF SA") == "24.105,0200"
    assert precio("31", "LABORATORIOS RICHET SA") == "25.200,0000"
    # las palabras del renglón 31 que pasan a la tabla no se repiten como texto suelto
    assert fragmentos[2].texto.count("25.939,9800") == 1
    assert fragmentos[2].texto.count("33.718,6700") == 1
