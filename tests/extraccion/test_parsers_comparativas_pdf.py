"""Tablas de comparativas en PDF con encabezado apilado (openspec comparativas-agente-formatos, tarea 2.2f).

Solo el camino de comparativas (`parse_document_fragmentos` -> `_page_text_and_tables`). Formato
PEDIDO 1924: el encabezado ocupa varias filas escalonadas (un fragmento del nombre del proveedor por
fila, "Cant. Precio, marca y comentario" debajo) y cada renglón ocupa varias filas, con el precio y el
comienzo de la descripción por encima de la fila que tiene el número de renglón. Se rearma por
geometría: un renglón es la franja entre dos reglas horizontales que cruzan más del 90 % del ancho de
la tabla; cada palabra va a su (franja, columna) y cada celda se une de arriba hacia abajo. Si algo
no encaja (menos de 2 franjas, una franja con 0 o 2+ números de renglón), la tabla sale como antes.
"""

import logging
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.extraccion import parsers
from services.extraccion.parsers import _extract_native_pdf_fragmentos

# tarea 2.2f T6 (S16): el PDF real se indica por variable de entorno; sin ella (o si no existe) se saltea
_RUTA_1924 = os.environ.get("COMPARATIVAS_PDF_PEDIDO_1924", "").strip()
PEDIDO_1924 = Path(_RUTA_1924) if _RUTA_1924 else None
_SIN_1924 = pytest.mark.skipif(
    PEDIDO_1924 is None or not PEDIDO_1924.is_file(),
    reason="PDF de PEDIDO 1924 no disponible (variable COMPARATIVAS_PDF_PEDIDO_1924)",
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


@_SIN_1924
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


@_SIN_1924
def test_pedido_1924_cada_fragmento_nombra_el_encabezado_de_su_tabla_rearmada():
    # tarea 2.2f T4, S9: el encabezado de cada tabla rearmada, tal como sale en el texto
    fragmentos = _extract_native_pdf_fragmentos(PEDIDO_1924)
    encabezado = next(linea for linea in fragmentos[0].texto.splitlines() if linea.startswith("| Item |"))

    assert [f.encabezados_por_bandas for f in fragmentos] == [(encabezado,)] * 4 + [()]


@_SIN_1924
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
    # tarea 2.2f T7 (S19): también el renglón 32, entero debajo del 31
    assert [f[0] for f in filas[2:]] == [str(n) for n in range(21, 33)]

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


# --- tarea 2.2f T6 -------------------------------------------------------------------------------------


def _v(x: float, top: float, bottom: float) -> dict:
    return {"orientation": "v", "x0": x, "x1": x, "top": top, "bottom": bottom}


def _corte(columnas_debajo: bool):
    """Tabla 0-100 de 3 columnas cuyo borde inferior (y 100) no es una regla ancha; regla ancha en y 130."""
    bordes_x = [0, 40, 80, 120]
    edges = [_h(0, 0, 120), _h(52, 0, 120), _h(80, 0, 120), _h(100, 0, 50), _h(130, 0, 120)]
    hasta = 130 if columnas_debajo else 100
    edges += [_v(x, 0, hasta) for x in bordes_x]
    page = SimpleNamespace(edges=edges, height=800)
    table = SimpleNamespace(
        bbox=(0, 0, 120, 100), cells=[(a, 0, b, 100) for a, b in zip(bordes_x, bordes_x[1:])],
    )
    return page, table


def test_la_franja_cortada_se_extiende_solo_si_las_columnas_siguen_debajo():
    # S13: renglón cortado por el borde de la tabla (PEDIDO 1924 páginas 1 y 3): las reglas de las
    # columnas siguen hasta la regla ancha de abajo -> la última franja llega hasta ella
    assert parsers._regla_bajo_el_corte(*_corte(columnas_debajo=True)) == 130
    # tabla cerrada con una nota o firma debajo y sin reglas de columna allí: no se extiende
    assert parsers._regla_bajo_el_corte(*_corte(columnas_debajo=False)) is None


# Tabla sintética con encabezado apilado y reglas (formato PEDIDO 1924 en chico), generada con reportlab.
# columnas: Item | Cant. | Articulo | ALFA cant | ALFA precio | BETA cant | BETA precio
_X = [40, 70, 100, 200, 230, 300, 330, 400]


def _pdf_apilado(destino: Path, sin_numero_2: bool = False) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    alto = A4[1]
    c = canvas.Canvas(str(destino), pagesize=A4)
    c.setLineWidth(0.5)

    def h(y, x0=_X[0], x1=_X[-1]):
        c.line(x0, alto - y, x1, alto - y)

    def v(x, top=100, bottom=208):
        c.line(x, alto - top, x, alto - bottom)

    def t(texto, x, top):
        c.setFont("Helvetica", 7)
        c.drawString(x, alto - top - 6, texto)

    # reglas anchas: encabezado 100-152, renglones 152-180 y 180-208
    for y in (100, 152, 180, 208):
        h(y)
    # reglas parciales del encabezado apilado (nombre de ALFA en 2 filas, de BETA en 2 filas
    # escalonadas, subencabezado "Cant. / Precio" desde 140) y dentro del renglón 1 (precio arriba)
    h(115, 200, 300)
    h(120, 300, 400)
    h(140, 200, 400)
    h(166, 230, 400)
    for x in (40, 70, 100, 200, 300, 400):
        v(x)
    for x in (230, 330):
        v(x, top=140)

    t("DROGUERIA", 203, 103), t("ALFA S.A.", 203, 125)
    t("DROGUERIA", 303, 105), t("BETA SRL", 303, 128)
    t("Item", 42, 143), t("Cant.", 72, 143), t("Articulo", 102, 143)
    t("Cant.", 202, 143), t("Precio", 232, 143), t("Cant.", 302, 143), t("Precio", 332, 143)
    # renglón 1: el precio de ALFA arriba de la regla parcial, la marca y el número abajo
    t("1.040,7300", 232, 155), t("GENOZYM", 232, 169)
    t("1", 42, 169), t("60", 72, 169), t("CLOMIFENO", 102, 169), t("60", 202, 169), t("998,0000", 332, 169)
    # renglón 2: solo BETA cotiza
    if not sin_numero_2:
        t("2", 42, 190)
    t("1680", 72, 190), t("DESOGESTREL", 102, 190), t("1680", 302, 190), t("398,7900", 332, 190)
    t("Firma: Comisión de preadjudicación", 40, 260)
    c.showPage()
    c.save()
    return destino


_ENCABEZADO_SINTETICO = ["Item", "Cant.", "Articulo", "DROGUERIA ALFA S.A.", "", "DROGUERIA BETA SRL", ""]


def test_tabla_sintetica_de_encabezado_apilado_se_rearma_hasta_el_fragmento(tmp_path):
    # S16 (R3-001): un rearmado exitoso llega al texto del fragmento y a encabezados_por_bandas
    fragmentos = _extract_native_pdf_fragmentos(_pdf_apilado(tmp_path / "apilado.pdf"))

    assert len(fragmentos) == 1
    assert _tabla_md(fragmentos[0].texto) == [
        _ENCABEZADO_SINTETICO,
        ["1", "60", "CLOMIFENO", "60", "1.040,7300 GENOZYM", "", "998,0000"],
        ["2", "1680", "DESOGESTREL", "", "", "1680", "398,7900"],
    ]
    encabezado = fragmentos[0].texto.splitlines()[0]
    assert encabezado == "| " + " | ".join(_ENCABEZADO_SINTETICO) + " |"
    assert fragmentos[0].encabezados_por_bandas == (encabezado,)
    assert fragmentos[0].texto.endswith("Firma: Comisión de preadjudicación")


def _como_antes(monkeypatch, pdf: Path) -> list:
    """Fragmentos con la tabla leída como antes de la tarea 2.2f (sin detectar el encabezado apilado)."""
    with monkeypatch.context() as m:
        m.setattr(parsers, "_encabezado_apilado", lambda table: False)
        return [(f.texto, f.encabezados_por_bandas) for f in _extract_native_pdf_fragmentos(pdf)]


def _avisos(caplog) -> list[str]:
    """Mensajes del parser sobre tablas con encabezado apilado (no los de pipeline=...)."""
    return [r.getMessage() for r in caplog.records
            if r.name == parsers.__name__ and r.getMessage().startswith("comparativas PDF")]


def test_un_error_al_rearmar_por_franjas_deja_la_tabla_como_antes(tmp_path, monkeypatch, caplog):
    # S14 (R3-003): la excepción se atrapa y se registra; esa tabla sale como antes, sin encabezado
    # por franjas, y el resto del documento se lee igual
    pdf = _pdf_apilado(tmp_path / "apilado.pdf")
    antes = _como_antes(monkeypatch, pdf)

    def falla(*args, **kwargs):
        raise ValueError("geometría rota")

    monkeypatch.setattr(parsers, "_filas_por_bandas_y_motivo", falla)
    with caplog.at_level(logging.INFO, logger=parsers.__name__):
        fragmentos = _extract_native_pdf_fragmentos(pdf)

    assert [(f.texto, f.encabezados_por_bandas) for f in fragmentos] == antes
    assert antes[0][1] == () and "Firma: Comisión de preadjudicación" in antes[0][0]
    mensajes = _avisos(caplog)
    assert mensajes == [
        "comparativas PDF, página 1: encabezado apilado leído como antes (error: ValueError: geometría rota)"
    ]


def test_un_encabezado_apilado_que_vuelve_a_la_tabla_de_hoy_lo_registra(tmp_path, monkeypatch, caplog):
    # S15 (R4-001): el renglón 2 sin número -> una franja con 0 números de renglón
    pdf = _pdf_apilado(tmp_path / "sin_numero.pdf", sin_numero_2=True)
    antes = _como_antes(monkeypatch, pdf)

    with caplog.at_level(logging.INFO, logger=parsers.__name__):
        fragmentos = _extract_native_pdf_fragmentos(pdf)

    assert [(f.texto, f.encabezados_por_bandas) for f in fragmentos] == antes
    mensajes = _avisos(caplog)
    assert mensajes == [
        "comparativas PDF, página 1: encabezado apilado leído como antes (una franja con 0 números de renglón)"
    ]


def test_el_rearmado_exitoso_no_registra_nada(tmp_path, caplog):
    with caplog.at_level(logging.INFO, logger=parsers.__name__):
        _extract_native_pdf_fragmentos(_pdf_apilado(tmp_path / "apilado.pdf"))

    assert _avisos(caplog) == []


@pytest.mark.parametrize(("reglas", "quitar", "renglones", "motivo"), [
    ([0, 40, 52, 110, 140], None, None, "una franja con 2 números de renglón"),
    (REGLAS, "2", None, "una franja con 0 números de renglón"),
    ([0, 140], None, None, "menos de 2 columnas o franjas"),
    (REGLAS, "Item", None, "sin columna de renglón"),
    (REGLAS, None, [4, 3, 0, 0, 0, 0, 0], "4 renglones leídos y 3 franjas de renglón"),
])
def test_filas_por_bandas_dice_por_que_vuelve_a_la_tabla_de_hoy(reglas, quitar, renglones, motivo):
    # S15: el motivo de cada vuelta atrás (lo que devuelve _filas_por_bandas no cambia)
    palabras = [p for p in _encabezado_apilado() + _renglones() if p["text"] != quitar]

    assert parsers._filas_por_bandas_y_motivo(palabras, reglas, BORDES, CELDAS, renglones) == (None, motivo)
    assert parsers._filas_por_bandas(palabras, reglas, BORDES, CELDAS, renglones) is None


def test_filas_por_bandas_sin_franja_numerada_lo_dice():
    sin_numeros = [p for p in _encabezado_apilado() + _renglones() if p["text"] not in {"1", "2", "3"}]

    assert parsers._filas_por_bandas_y_motivo(sin_numeros, REGLAS, BORDES, CELDAS) == (
        None, "sin franja con número de renglón",
    )


# --- tarea 2.2f T7 (S19) -------------------------------------------------------------------------------
# PEDIDO 1924 páginas 1 y 3: la tabla de pdfplumber termina dentro de un renglón (7 / 31) y el renglón
# siguiente (8 / 32) queda entero debajo, entre dos reglas anchas, con las reglas de todas las columnas
# siguiendo hasta abajo. Antes solo se completaba el renglón cortado y el siguiente quedaba como texto
# suelto. En el PDF sintético la tabla de pdfplumber se corta igual: find_tables lee la página recortada
# en y 200, dentro del renglón 2 (su regla parcial en 194 es el borde inferior de la tabla).

_CORTE_Y = 200


def _pdf_cortado(destino: Path, columnas_siguen: bool = True) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    alto = A4[1]
    c = canvas.Canvas(str(destino), pagesize=A4)
    c.setLineWidth(0.5)
    fin = 236 if columnas_siguen else 208

    def h(y, x0=_X[0], x1=_X[-1]):
        c.line(x0, alto - y, x1, alto - y)

    def v(x, top, bottom):
        c.line(x, alto - top, x, alto - bottom)

    def t(texto, x, top):
        c.setFont("Helvetica", 7)
        c.drawString(x, alto - top - 6, texto)

    # reglas anchas: encabezado 100-152, renglones 152-180, 180-208 y 208-236
    for y in (100, 152, 180, 208, 236):
        h(y)
    h(115, 200, 300)
    h(120, 300, 400)
    h(140, 200, 400)
    h(166, 230, 400)
    h(194, 230, 400)  # regla parcial dentro del renglón 2: ahí termina la tabla de pdfplumber
    for x in (40, 70, 100, 200, 300, 400):
        v(x, 100, fin)
    for x in (230, 330):
        v(x, 140, fin)

    t("DROGUERIA", 203, 103), t("ALFA S.A.", 203, 125)
    t("DROGUERIA", 303, 105), t("BETA SRL", 303, 128)
    t("Item", 42, 143), t("Cant.", 72, 143), t("Articulo", 102, 143)
    t("Cant.", 202, 143), t("Precio", 232, 143), t("Cant.", 302, 143), t("Precio", 332, 143)
    t("1.040,7300", 232, 155), t("GENOZYM", 232, 169)
    t("1", 42, 169), t("60", 72, 169), t("CLOMIFENO", 102, 169), t("60", 202, 169), t("998,0000", 332, 169)
    # renglón 2: el precio arriba de la regla parcial, el número debajo (fuera de la tabla de pdfplumber)
    t("398,7900", 332, 183)
    t("2", 42, 197), t("1680", 72, 197), t("DESOGESTREL", 102, 197), t("1680", 302, 197)
    # renglón 3: entero debajo del renglón cortado
    t("3", 42, 218), t("10", 72, 218), t("IBUPROFENO", 102, 218), t("10", 202, 218), t("12,5000", 232, 218)
    t("Firma: Comisión de preadjudicación", 40, 260)
    c.showPage()
    c.save()
    return destino


def _tabla_cortada(monkeypatch) -> None:
    """pdfplumber encuentra la tabla solo hasta y `_CORTE_Y`, como en PEDIDO 1924 páginas 1 y 3."""
    import pdfplumber

    original = pdfplumber.page.Page.find_tables

    def cortada(self, *args, **kwargs):
        return original(self.crop((0, 0, self.width, _CORTE_Y)), *args, **kwargs)

    monkeypatch.setattr(pdfplumber.page.Page, "find_tables", cortada)


def test_el_renglon_entero_debajo_del_cortado_tambien_se_rearma(tmp_path, monkeypatch, caplog):
    _tabla_cortada(monkeypatch)
    with caplog.at_level(logging.INFO, logger=parsers.__name__):
        fragmentos = _extract_native_pdf_fragmentos(_pdf_cortado(tmp_path / "cortado.pdf"))

    assert len(fragmentos) == 1
    texto = fragmentos[0].texto
    assert _tabla_md(texto) == [
        _ENCABEZADO_SINTETICO,
        ["1", "60", "CLOMIFENO", "60", "1.040,7300 GENOZYM", "", "998,0000"],
        ["2", "1680", "DESOGESTREL", "", "", "1680", "398,7900"],
        ["3", "10", "IBUPROFENO", "10", "12,5000", "", ""],
    ]
    # las palabras del renglón 3 no se repiten como texto suelto; la firma sigue suelta
    assert texto.count("IBUPROFENO") == 1 and texto.count("12,5000") == 1
    assert texto.endswith("Firma: Comisión de preadjudicación")
    assert fragmentos[0].encabezados_por_bandas == (texto.splitlines()[0],)
    assert _avisos(caplog) == []


def test_sin_reglas_de_columna_debajo_del_renglon_cortado_lo_de_abajo_sigue_suelto(tmp_path, monkeypatch):
    # S13 se mantiene: debajo de la regla que cierra el renglón cortado las columnas ya no siguen, así
    # que el renglón 3 no se absorbe (queda como texto suelto, como antes de la tarea T7)
    _tabla_cortada(monkeypatch)
    fragmentos = _extract_native_pdf_fragmentos(_pdf_cortado(tmp_path / "cortado.pdf", columnas_siguen=False))

    texto = fragmentos[0].texto
    assert _tabla_md(texto) == [
        _ENCABEZADO_SINTETICO,
        ["1", "60", "CLOMIFENO", "60", "1.040,7300 GENOZYM", "", "998,0000"],
        ["2", "1680", "DESOGESTREL", "", "", "1680", "398,7900"],
    ]
    sueltas = [linea for linea in texto.splitlines() if not linea.startswith("|")]
    assert sueltas == ["", "3 10 IBUPROFENO 10 12,5000", "Firma: Comisión de preadjudicación"]


def test_reglas_bajo_el_corte_sigue_mientras_las_columnas_siguen():
    # cadena de reglas anchas bajo el corte: 130 (cierra el renglón cortado) y 160 (renglón entero
    # debajo); la regla gruesa 130-131.5 cuenta una vez; en 190 las columnas ya no siguen
    page, table = _corte(columnas_debajo=True)
    bordes_x = [0, 40, 80, 120]
    page.edges += [_h(131.5, 0, 120), _h(160, 0, 120), _h(190, 0, 120)]
    page.edges += [_v(x, 130, 160) for x in bordes_x]

    assert parsers._reglas_bajo_el_corte(page, table) == [130, 160]
    assert parsers._regla_bajo_el_corte(page, table) == 130
    assert parsers._reglas_bajo_el_corte(*_corte(columnas_debajo=False)) == []


@_SIN_1924
def test_pedido_1924_renglones_8_y_32_entran_en_su_tabla():
    # S19: el renglón 8 (página 1) y el 32 (página 3) quedaban como texto suelto debajo del renglón
    # cortado; ahora son una fila numerada con sus precios bajo cada proveedor
    fragmentos = _extract_native_pdf_fragmentos(PEDIDO_1924)
    encabezado = _tabla_md(fragmentos[0].texto)[0]
    columna = {nombre: k for k, nombre in enumerate(encabezado) if nombre}
    pagina_1, pagina_3 = _tabla_md(fragmentos[0].texto), _tabla_md(fragmentos[2].texto)

    assert [f[0] for f in pagina_1[1:]] == ["1", "2", "3", "4", "4", "5", "6", "7", "8"]
    assert [f[0] for f in pagina_3[2:]] == [str(n) for n in range(21, 33)]

    def precio(filas, renglon: str, proveedor: str) -> str:
        datos = next(f for f in filas[1:] if f[0] == renglon)
        return datos[columna[proveedor] + 1].split(" ")[0]

    ocho = next(f for f in pagina_1 if f[0] == "8")
    assert ocho[2].startswith("AMLODIPINA 10 mg")
    precios_8 = [c.split(" ")[0] for c in ocho[4:] if c and c[0].isdigit() and "," in c.split(" ")[0]]
    assert "41,7100" in precios_8 and "43,4000" in precios_8 and "58,8400" in precios_8
    treinta_y_dos = next(f for f in pagina_3 if f[0] == "32")
    assert treinta_y_dos[2].startswith("PIPERACILINA 4 g")
    precios_32 = [c.split(" ")[0] for c in treinta_y_dos[4:] if c and c[0].isdigit() and "," in c.split(" ")[0]]
    assert "3.400,0000" in precios_32 and "5.732,9800" in precios_32 and "3.217,0000" in precios_32
    # no se repiten como texto suelto
    for texto, valor in ((fragmentos[0].texto, "41,7100"), (fragmentos[2].texto, "5.732,9800")):
        assert texto.count(valor) == 1
        assert not any(valor in linea for linea in texto.splitlines() if not linea.startswith("|"))
    # los renglones ya rearmados siguen igual; las páginas 2 y 4 empiezan con el resto del 8 y del 32
    assert precio(pagina_1, "5", "DROGUERIA CENTENARIO S.A.") == "259,0000"
    pagina_2, pagina_4 = _tabla_md(fragmentos[1].texto), _tabla_md(fragmentos[3].texto)
    assert [f[0] for f in pagina_2[1:]] == [""] + [str(n) for n in range(9, 22)]
    assert [f[0] for f in pagina_4[1:]] == [""] + [str(n) for n in range(33, 43)]
    assert precio(pagina_3, "31", "Droguería BOSCH - GRUPO BOSCH S.C.") == "25.939,9800"


# --- tarea 2.2f T11 (S27, observación R3-004) ----------------------------------------------------------
@pytest.mark.parametrize("palabra", ["Item", "ITEM", "Renglón", "Reng.", "R", "Nº", "N°", "No.", "Nro", "Nro."])
def test_palabra_de_columna_renglon_reconocida(palabra):
    assert parsers._es_item_encabezado(palabra)


@pytest.mark.parametrize("palabra", ["NO", "no", "No", "Nota", "Rx"])
def test_no_suelto_no_es_columna_renglon(palabra):
    """Una palabra de descripción como el "NO" de "NO DEVOLUCIÓN" (PEDIDO 1924) no marca la columna de renglón."""
    assert not parsers._es_item_encabezado(palabra)
