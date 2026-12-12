"""Structure analyzer (openspec comparativas-agente-formatos, task 1.7, design 3.2): document
sample, parser signals, one Gemini call with response_schema and the structural fingerprint.

Gemini is replaced with patch.object: no test calls the real service.
"""

import json
from unittest.mock import MagicMock, patch

import pytest
from google.genai import types

import services.extraccion.comparativas_agente.analizador as an
from services.extraccion.comparativas_agente.analizador import SenalesParser
from services.extraccion.comparativas_agente.modelos import Adjudicacion, PerfilEstructura, Precio5
from services.extraccion.gemini_errors import GeminiTruncationError
from services.extraccion.parsers import Fragmento


def _tabla(encabezado: list[str], *filas: list[str]) -> str:
    lineas = ["| " + " | ".join(encabezado) + " |", "| " + " | ".join(["---"] * len(encabezado)) + " |"]
    lineas += ["| " + " | ".join(fila) + " |" for fila in filas]
    return "\n".join(lineas)


def _paginas(*textos: str) -> list[Fragmento]:
    return [Fragmento(paginas=(i, i), hoja=None, texto=t) for i, t in enumerate(textos, start=1)]


PERFIL_JSON = {
    "layout": "proveedores_en_filas",
    "patron_renglon": r"^\d+$",
    "columnas": [
        {"rol": "renglon", "como_reconocerla": "columna Item"},
        {"rol": "precio_unitario", "como_reconocerla": "columna P.Unit"},
    ],
    "ubicacion_marca": "columna propia",
    "ubicacion_proveedor": "primera celda de la fila",
    "proveedores": ["DROGUERIA ALFA", "DROGUERIA BETA"],
    "no_cotiza": ["NO COTIZA"],
    "encabezados_repetidos": True,
    "tablas_partidas_entre_paginas": False,
    "numeracion_reinicia_por_seccion": False,
    "ambiguedades": [],
    "confianza": 0.9,
}


def _respuesta(texto: str, finish_reason: str = "STOP") -> MagicMock:
    respuesta = MagicMock()
    respuesta.text = texto
    respuesta.candidates = [MagicMock(finish_reason=finish_reason)]
    return respuesta


@pytest.fixture
def gemini():
    with patch.object(an, "get_next_client", return_value=MagicMock()), \
         patch.object(an, "generate_with_fallback") as gen:
        yield gen


# --- Sample --------------------------------------------------------------------------------

def test_muestra_de_un_fragmento_corto_es_el_fragmento_entero():
    fragmentos = [Fragmento(paginas=None, hoja="Comparativa", texto="hola")]
    muestra = an.seleccionar_muestra(fragmentos)
    assert [(m.indice, m.texto) for m in muestra] == [(0, "hola")]
    assert "Comparativa" in muestra[0].etiqueta


def test_muestra_de_un_fragmento_largo_conserva_principio_y_final_dentro_del_tope():
    texto = "INICIO" + "x" * (an.MAX_CARACTERES_MUESTRA * 2) + "FINAL"
    muestra = an.seleccionar_muestra([Fragmento(paginas=None, hoja=None, texto=texto)])
    assert len(muestra) == 1
    assert muestra[0].texto.startswith("INICIO")
    assert muestra[0].texto.endswith("FINAL")
    assert len(muestra[0].texto) <= an.MAX_CARACTERES_MUESTRA


def test_muestra_de_dos_y_tres_fragmentos_los_toma_a_todos_en_orden_sin_repetir():
    assert [m.indice for m in an.seleccionar_muestra(_paginas("a", "b"))] == [0, 1]
    assert [m.indice for m in an.seleccionar_muestra(_paginas("a", "b", "c"))] == [0, 1, 2]


def test_muestra_de_muchos_fragmentos_toma_primeros_medio_y_ultimo_dentro_del_tope():
    largo = "y" * (an.MAX_CARACTERES_MUESTRA // 3)
    fragmentos = _paginas(*[f"pagina {i} {largo}" for i in range(1, 21)])
    muestra = an.seleccionar_muestra(fragmentos)
    indices = [m.indice for m in muestra]
    assert indices[0] == 0
    assert indices[-2:] == [10, 19]
    assert indices == sorted(set(indices))
    assert sum(len(m.texto) for m in muestra) <= an.MAX_CARACTERES_MUESTRA
    assert muestra[-1].etiqueta == "page 20"


def _tabla_rellena(ancho: int, *filas: list[str]) -> str:
    """Pipe table padded like pandas.to_markdown on a wide sheet: every cell to `ancho`."""
    def linea(celdas: list[str]) -> str:
        return "|" + "|".join(f" {c.ljust(ancho)} " for c in celdas) + "|"
    separador = "|" + "|".join(":" + "-" * (ancho + 1) for _ in filas[0]) + "|"
    return "\n".join([linea(filas[0]), separador] + [linea(f) for f in filas[1:]])


def test_muestra_colapsa_el_relleno_de_las_celdas_sin_tocar_su_contenido():
    tabla = _tabla_rellena(
        30,
        ["", "OFERENTE Nº 1", "OFERENTE Nº 2"],
        ["RENGLON", "SIST FARM SA", "ERCO  S.A."],
        ["3", "1", ""],
    )
    texto = "Comparativa  066-2026   MED\n" + tabla + "\nNota:   fin"
    muestra = an.seleccionar_muestra([Fragmento(paginas=None, hoja="Hoja1", texto=texto)])
    assert muestra[0].texto == (
        "Comparativa  066-2026   MED\n"
        "| | OFERENTE Nº 1 | OFERENTE Nº 2 |\n"
        "|:---|:---|:---|\n"
        "| RENGLON | SIST FARM SA | ERCO  S.A. |\n"
        "| 3 | 1 | |\n"
        "Nota:   fin"
    )


def test_muestra_entera_cuando_el_relleno_excede_el_tope_pero_la_tabla_compacta_entra():
    filas = [["RENGLON", "DESCRIPCION", "STARICCO"]] + [[str(i), f"ITEM {i}", "1,00"] for i in range(1, 101)]
    texto = _tabla_rellena(200, *filas)
    assert len(texto) > an.MAX_CARACTERES_MUESTRA
    muestra = an.seleccionar_muestra([Fragmento(paginas=None, hoja="Hoja1", texto=texto)])
    assert len(muestra[0].texto) <= an.MAX_CARACTERES_MUESTRA
    assert an._OMITIDO not in muestra[0].texto
    for fila in filas:
        assert "| " + " | ".join(fila) + " |" in muestra[0].texto


def test_muestra_de_varios_fragmentos_rellenos_mide_el_tope_sobre_el_texto_compacto():
    filas = [["RENGLON", "ESPERONE"]] + [[str(i), "2,00"] for i in range(1, 21)]
    fragmentos = _paginas(*[_tabla_rellena(300, *filas) for _ in range(3)])
    assert len(fragmentos[0].texto) > an._CARACTERES_INICIO
    muestra = an.seleccionar_muestra(fragmentos)
    assert [m.indice for m in muestra] == [0, 1, 2]
    assert all(an._OMITIDO not in m.texto and "| 20 | 2,00 |" in m.texto for m in muestra)


def test_muestra_sin_fragmentos_es_error():
    with pytest.raises(an.AnalisisEstructuraError):
        an.seleccionar_muestra([])


def test_etiquetas_de_procedencia():
    assert an._etiqueta(Fragmento(paginas=(3, 3), hoja=None, texto="")) == "page 3"
    assert an._etiqueta(Fragmento(paginas=(1, 15), hoja=None, texto="")) == "pages 1-15"
    assert an._etiqueta(Fragmento(paginas=None, hoja="Hoja 2", texto="")) == "sheet 'Hoja 2'"
    assert an._etiqueta(Fragmento(paginas=None, hoja=None, texto="")) == "whole document"


# --- Parser signals ------------------------------------------------------------------------

def test_senales_columnas_encabezado_repetido_y_fragmentos_sin_tabla():
    encabezado = ["Proveedor", "Item", "P.Unit"]
    fragmentos = _paginas(
        "Título\n" + _tabla(encabezado, ["ALFA", "1", "10,00"]),
        "solo texto, sin tabla",
        _tabla(encabezado, ["BETA", "2", "11,00"]) + "\n\n" + _tabla(["Nota", "Valor"], ["a", "b"]),
    )
    senales = an.calcular_senales(fragmentos)
    assert senales.columnas_por_tabla == {3: 2, 2: 1}
    assert senales.encabezado_repetido is True
    assert senales.fragmentos_sin_tabla == ["page 2"]


def test_senales_sin_encabezado_repetido():
    fragmentos = _paginas(_tabla(["A", "B"], ["1", "2"]), _tabla(["C", "D"], ["3", "4"]))
    senales = an.calcular_senales(fragmentos)
    assert senales.encabezado_repetido is False
    assert senales.fragmentos_sin_tabla == []


# Tasks 1.21 and 1.29: whether a brand column exists is read from the document's table headers
# (the post-process decides only by this signal, never by the profile's roles).

@pytest.mark.parametrize("nombre", ["MARCA", "Laboratorio", "OBSERVACIONES", "Marca ofrecida", "Marca/Laboratorio",
                                    "Observación",
                                    # PRECIOS LIC 05 2026 (task 1.23): the brand word is not the first one.
                                    "IDENTIFICACIÓN DE MARCA Y/O MODELO, O ESPECIFICACIÓN TÉCNICA"])
def test_senales_columna_de_marca_por_una_celda_de_encabezado(nombre):
    fragmentos = _paginas(_tabla(["Renglón", "Descripción", nombre, "P.Unit"], ["1", "PARACETAMOL", "ELEA", "10,00"]))
    assert an.calcular_senales(fragmentos).columna_de_marca is True


def test_senales_columna_de_marca_en_una_fila_de_encabezado_que_no_abre_la_tabla():
    """A spreadsheet is parsed with header=None: the table opens with the column numbers and
    the document's header is the next row (or a later one, under a title)."""
    fragmentos = [Fragmento(paginas=None, hoja="Hoja1", texto=_tabla(
        ["0", "1", "2", "3"],
        ["LICITACION 05", "", "", ""],
        ["RENGLON", "DESCRIPCION", "MARCA", "PRECIO"],
        ["1", "PARACETAMOL", "ELEA", "10,00"],
    ))]
    assert an.calcular_senales(fragmentos).columna_de_marca is True


def test_senales_observaciones_dentro_de_una_descripcion_no_es_columna():
    """Decision 1.16 (PlanillaPreAdj): "Observaciones : X" inside a description cell is no column."""
    fragmentos = _paginas(
        "Observaciones del pliego: ver anexo\n\n"
        + _tabla(["Renglón", "Descripción", "Proveedor", "P.Unit"],
                 ["1", "GASA ESTERIL Observaciones : VANNIER", "ALFA", "10,00"],
                 ["2", "Observaciones : VANNIER", "BETA", "11,00"]),
    )
    assert an.calcular_senales(fragmentos).columna_de_marca is False


def test_senales_fila_de_continuacion_con_una_sola_celda_no_es_encabezado_de_marca():
    """Task 1.19 (PlanillaPreAdj): with rows rebuilt per offer, a page can open with the rest of the
    previous page's description in one cell. That row has no digits, but a lone sentence that says
    'marca' is no column header."""
    fragmentos = _paginas(_tabla(
        ["", "", "", "", "-SE PREADJUDICA MARCA ALFA O BETA", "", "", ""],
        ["7", "", "1", "DROGUERIA GAMMA", "GASA ESTERIL", "10,00", "100,00", "2"],
    ))
    assert an.calcular_senales(fragmentos).columna_de_marca is False


def test_senales_fila_de_una_celda_que_empieza_por_laboratorio_sigue_contando():
    """ANAULA keeps its signal: a lone 'LABORATORIOS X' row over its products starts with the brand
    word (behavior before task 1.19)."""
    fragmentos = _paginas(_tabla(
        ["LABORATORIOS ALFA", "", "", ""],
        ["1", "GASA ESTERIL", "DROGUERIA GAMMA", "10,00"],
    ))
    assert an.calcular_senales(fragmentos).columna_de_marca is True


def test_senales_sin_celda_de_marca_no_hay_columna_de_marca():
    fragmentos = _paginas(_tabla(["Renglón", "Descripción", "Sin marca", "P.Unit"], ["1", "X", "", "10,00"]))
    assert an.calcular_senales(fragmentos).columna_de_marca is False


# Task 1.31: an adjudication block beside a comparativa with providers in columns (FARMACIA: one
# row per renglon with PROVEEDOR | MARCA | PRECIO UNITARIO | PRECIO TOTAL after the provider
# price columns). Detected from the header cells and the rows, never from client or file names.

_ENCABEZADO_FARMACIA = ["", "1ª entrega", "MEDICAMENTOS", "OBSERVACIONES", "ALFA", "KELLERHOF", "RIGONI (LABELEC)",
                        "REGIONAL MED", "PROVEEDOR", "MARCA", "PRECIO UNITARIO", "PRECIO TOTAL"]


def _hoja_farmacia(hoja="Hoja 1") -> Fragmento:
    # A spreadsheet is parsed with header=None: the table opens with an empty row.
    return Fragmento(paginas=None, hoja=hoja, texto=_tabla(
        [""] * 12,
        ["", "", "", "", "1", "2", "3", "4", "", "", "", ""],
        _ENCABEZADO_FARMACIA,
        ["1", "450", "Aciclovir 800 mg", "", "615.12", "454.43", "", "538.35", "ALFA S.A.", "ELEA", "615.12", "276804"],
        ["2", "100", "Acido fusidico", "", "4918.49", "3699.94", "", "", "KELLERHOFF", "LAFEDAR", "3699.94", "369994"],
        ["5", "0", "Agua destilada", "SE DESESTIMA", "333.12", "354", "", "", "", "", "", ""],
        ["03", "30", "Acitretina", "", "8563.81", "", "29000", "", "RIGONI", "IVAX", "29.000,00", "870000"],
    ))


def test_bloque_de_adjudicacion_una_fila_por_renglon_despues_de_las_columnas_de_proveedor():
    assert an.bloque_de_adjudicacion(_hoja_farmacia()) == [
        Adjudicacion(hoja="Hoja 1", renglon="1", proveedor="ALFA S.A.", marca="ELEA", precio="615.12"),
        Adjudicacion(hoja="Hoja 1", renglon="2", proveedor="KELLERHOFF", marca="LAFEDAR", precio="3699.94"),
        Adjudicacion(hoja="Hoja 1", renglon="3", proveedor="RIGONI", marca="IVAX", precio="29000.00"),
    ]


def test_senales_llevan_el_bloque_de_adjudicacion_de_cada_hoja():
    senales = an.calcular_senales([_hoja_farmacia("Hoja 1"), _hoja_farmacia("Hoja 2")])
    assert [(a.hoja, a.renglon) for a in senales.adjudicaciones] == [
        ("Hoja 1", "1"), ("Hoja 1", "2"), ("Hoja 1", "3"), ("Hoja 2", "1"), ("Hoja 2", "2"), ("Hoja 2", "3")]


def test_senales_sin_bloque_de_adjudicacion_por_defecto():
    assert SenalesParser(columnas_por_tabla={}, encabezado_repetido=False, fragmentos_sin_tabla=[]).adjudicaciones == ()
    assert an.calcular_senales(_paginas(_tabla(["Renglón", "MARCA", "ALFA"], ["1", "ELEA", "10"]))).adjudicaciones == ()


def test_bloque_de_adjudicacion_no_aplica_a_un_pdf():
    """Only spreadsheets (Fragmento.hoja): the same rows in a PDF page are not read."""
    pagina = Fragmento(paginas=(1, 1), hoja=None, texto=_hoja_farmacia().texto)
    assert an.bloque_de_adjudicacion(pagina) == []
    assert an.calcular_senales([pagina]).adjudicaciones == ()


def test_planilla_de_preadjudicacion_con_una_fila_por_oferta_no_es_bloque_de_adjudicacion():
    """LICITACION 05-26 PRE ADJUDICACION: Proveedor | Marca | Precio unitario are the comparativa
    itself (no provider columns before them), one row per offer or per renglon."""
    for filas in (
        [["1", "5", "ACEITE", "", "CENTENARIO", "IVAX", "11125", "55625"],
         ["1", "5", "ACEITE", "", "DROGUERIA LITORAL", "ELEA", "11000", "55000"],
         ["2", "50", "ADHESIVO", "", "DROGUERIA LITORAL", "LA GOTITA", "2787.84", "139392"]],
        [["1", "5", "ACEITE", "", "CENTENARIO", "IVAX", "11125", "55625"],
         ["2", "50", "ADHESIVO", "", "DROGUERIA LITORAL", "LA GOTITA", "2787.84", "139392"]],
    ):
        hoja = Fragmento(paginas=None, hoja="Hoja 1", texto=_tabla(
            [""] * 8,
            ["R", "1ER ENTREGA", "INSUMOS", "", "", "", "", ""],
            ["", "", "", "Observaciones", "Proveedor", "Marca", "Precio unitario", "Precio total"],
            *filas,
        ))
        assert an.bloque_de_adjudicacion(hoja) == []


def test_bloque_de_adjudicacion_con_un_renglon_repetido_no_se_lee():
    """One row per renglon: a repeated renglon is a row per offer, not an adjudication block."""
    fragmento = _hoja_farmacia()
    texto = fragmento.texto + "\n| 1 | 450 | Aciclovir | | 615.12 | 454.43 | | | KELLERHOF | ELEA | 454.43 | 1 |"
    assert an.bloque_de_adjudicacion(Fragmento(paginas=None, hoja="Hoja 1", texto=texto)) == []


# Task 2.0e: 5% columns (compre santafesino). A header cell with "5%" right after a provider column
# is that provider's 5% column: "<PROVEEDOR> 5%" (FARMACIA) or a generic "5% ..." title (34-26). Its
# cell, as shown and half-up to 2 decimals, is the provider's offer price (user decision 2026-12-03).

_GENERICO = "5% (NO ADHIERE LEY COMPRE SANTAFESINO)"


def _hoja_farmacia_5(hoja="Hoja 1") -> Fragmento:
    return Fragmento(paginas=None, hoja=hoja, texto=_tabla(
        [""] * 9,
        ["", "1ª entrega", "MEDICAMENTOS", "OBSERVACIONES", "COMARSA", "RIGONI (LABELEC)", "RIGONI (LABELEC) 5%",
         "VI FARMA", "VI FARMA 5%"],
        ["1", "450", "Aciclovir 800 mg", "", "615.12", "", "", "522", "548.1"],
        ["2", "100", "Acido fusidico", "", "4918.49", "", "", "3714", "3899.7000000000003"],
        ["92", "10", "Dextrosa 5%", "", "", "4782.3", "5021.415", "", ""],
    ))


def _hoja_34_26(hoja="Hoja 1") -> Fragmento:
    return Fragmento(paginas=None, hoja=hoja, texto=_tabla(
        [""] * 10,
        ["R", "1ER ENTREGA", "INSUMOS", "GASTROTEX", _GENERICO, "HS INSTITUCIONAL", "MEDICAL FARMA", _GENERICO,
         "LABELEC ING.", _GENERICO],
        ["", "", "MATERIAL DESCARTABLE", "", "", "", "", "", "", ""],
        ["20", "200", "CANULA NASAL", "697", "731.85", "", "16155", "1696275", "", ""],
        ["21", "200", "CANULA NASAL PEDIATRICA", "", "", "650", "16155", "16962.75", "", ""],
        ["67", "3", "SET TRAQUEOSTOMIA", "", "", "", "", "", "1016230", "1067041.5"],
        ["", "", "ALT 1", "", "", "", "", "", "932560", "979188"],
    ))


def test_columnas_5_con_el_nombre_del_proveedor():
    assert an.precios_de_columnas_5(_hoja_farmacia_5()) == [
        Precio5(hoja="Hoja 1", renglon="1", proveedor="VI FARMA", precio="548.10"),
        Precio5(hoja="Hoja 1", renglon="2", proveedor="VI FARMA", precio="3899.70"),
        Precio5(hoja="Hoja 1", renglon="92", proveedor="RIGONI (LABELEC)", precio="5021.42"),  # half-up
    ]


def test_columnas_5_con_titulo_generico_toman_el_proveedor_de_la_columna_anterior():
    """34-26: every 5% column has the same title. AB31 (=AA31*105) keeps the cell as shown, not
    base x 1.05 (user decision); the ALT row's 5% cell is recorded as alt of the renglon above."""
    assert an.precios_de_columnas_5(_hoja_34_26()) == [
        Precio5(hoja="Hoja 1", renglon="20", proveedor="GASTROTEX", precio="731.85"),
        Precio5(hoja="Hoja 1", renglon="20", proveedor="MEDICAL FARMA", precio="1696275.00"),
        Precio5(hoja="Hoja 1", renglon="21", proveedor="MEDICAL FARMA", precio="16962.75"),
        Precio5(hoja="Hoja 1", renglon="67", proveedor="LABELEC ING.", precio="1067041.50"),
        Precio5(hoja="Hoja 1", renglon="67", proveedor="LABELEC ING.", precio="979188.00", alt=True),
    ]


def test_senales_llevan_los_precios_5_de_cada_hoja():
    senales = an.calcular_senales([_hoja_farmacia_5("Hoja 1"), _hoja_34_26("Hoja 2")])
    assert [(p.hoja, p.renglon, p.proveedor) for p in senales.precios_5] == [
        ("Hoja 1", "1", "VI FARMA"), ("Hoja 1", "2", "VI FARMA"), ("Hoja 1", "92", "RIGONI (LABELEC)"),
        ("Hoja 2", "20", "GASTROTEX"), ("Hoja 2", "20", "MEDICAL FARMA"), ("Hoja 2", "21", "MEDICAL FARMA"),
        ("Hoja 2", "67", "LABELEC ING."), ("Hoja 2", "67", "LABELEC ING.")]


def test_sin_columnas_5_no_hay_precios_5():
    assert SenalesParser(columnas_por_tabla={}, encabezado_repetido=False, fragmentos_sin_tabla=[]).precios_5 == ()
    assert an.calcular_senales([_hoja_farmacia()]).precios_5 == ()


def test_columnas_5_no_aplican_a_un_pdf():
    pagina = Fragmento(paginas=(1, 1), hoja=None, texto=_hoja_farmacia_5().texto)
    assert an.precios_de_columnas_5(pagina) == []
    assert an.calcular_senales([pagina]).precios_5 == ()


@pytest.mark.parametrize("encabezado", [
    ["R", "DESCRIPCION", "", "5%", "BETA"],                    # nothing before the 5% column
    ["R", "DESCRIPCION", "ALFA", "BETA 5%", "BETA"],          # names another provider
    ["R", "DESCRIPCION", "ALFA", "DEXTROSA 5% x 500", "BETA"],  # 5% inside a text
])
def test_un_5_que_no_es_columna_5_de_un_proveedor_no_se_lee(encabezado):
    hoja = Fragmento(paginas=None, hoja="Hoja 1", texto=_tabla(
        [""] * 5, encabezado, ["1", "Dextrosa 5%", "10", "10.5", "11"]))
    assert an.precios_de_columnas_5(hoja) == []


def test_un_producto_al_5_en_una_fila_de_datos_no_es_columna_5():
    """'DEXTROSA 5%' in a data row (mostly numbers) is a description, not a header."""
    hoja = Fragmento(paginas=None, hoja="Hoja 1", texto=_tabla(
        [""] * 5, ["R", "CANT", "DESCRIPCION", "ALFA", "BETA"],
        ["1", "10", "DEXTROSA 5%", "10", "11"], ["2", "5", "AGUA", "3", "4"]))
    assert an.precios_de_columnas_5(hoja) == []


def test_analizar_estructura_devuelve_la_senal_de_marca(gemini):
    gemini.return_value = _respuesta(json.dumps(PERFIL_JSON))
    resultado = an.analizar_estructura(_paginas(_tabla(["Item", "MARCA", "P.Unit"], ["1", "ELEA", "10,00"])))
    assert "marca" not in resultado.perfil.columnas
    assert resultado.senales.columna_de_marca is True


# --- Gemini call ---------------------------------------------------------------------------

def test_respuesta_valida_da_el_perfil_con_columnas_como_dict(gemini):
    gemini.return_value = _respuesta(json.dumps(PERFIL_JSON))
    fragmentos = _paginas(_tabla(["Proveedor", "Item", "P.Unit"], ["DROGUERIA ALFA", "1", "100,00"]))

    resultado = an.analizar_estructura(fragmentos)

    assert isinstance(resultado.perfil, PerfilEstructura)
    assert resultado.perfil.columnas == {"renglon": "columna Item", "precio_unitario": "columna P.Unit"}
    assert resultado.perfil.layout == "proveedores_en_filas"
    assert resultado.huella == an.huella_estructural(resultado.perfil, fragmentos)
    contenido = gemini.call_args.args[1]
    assert "page 1" in contenido and "DROGUERIA ALFA" in contenido
    assert "columns per table" in contenido.lower()


def test_la_llamada_usa_schema_thinking_low_y_fallback_minimal(gemini):
    # Task 1.27: both models are Gemini 3, so neither gets thinking_budget=0 / temperature=0.
    gemini.return_value = _respuesta(json.dumps(PERFIL_JSON))
    an.analizar_estructura(_paginas("texto"))

    config = gemini.call_args.kwargs["config"]
    fallback = gemini.call_args.kwargs["fallback_config"]
    assert config.response_mime_type == fallback.response_mime_type == "application/json"
    assert config.response_schema is fallback.response_schema is an._RESPONSE_SCHEMA
    assert config.max_output_tokens == fallback.max_output_tokens == 8_192
    assert config.temperature is None and fallback.temperature is None
    assert config.thinking_config.thinking_budget is None
    assert config.thinking_config.thinking_level == types.ThinkingLevel.LOW
    assert fallback.thinking_config.thinking_budget is None
    assert fallback.thinking_config.thinking_level == types.ThinkingLevel.MINIMAL


def test_el_analizador_llama_a_gemini_3_8_flash_low_y_cae_a_3_flash_preview_minimal():
    """Task 1.27: the agent's own models reach the client; the first call fails, the second is
    the fallback."""
    cliente = MagicMock()
    cliente.models.generate_content.side_effect = [Exception("503"), _respuesta(json.dumps(PERFIL_JSON))]
    with patch.object(an, "get_next_client", return_value=cliente):
        an.analizar_estructura(_paginas("texto"))

    primaria, respaldo = cliente.models.generate_content.call_args_list
    assert primaria.kwargs["model"] == "gemini-3.8-flash"
    assert primaria.kwargs["config"].thinking_config.thinking_level == types.ThinkingLevel.LOW
    assert respaldo.kwargs["model"] == "gemini-3-flash-preview"
    assert respaldo.kwargs["config"].thinking_config.thinking_level == types.ThinkingLevel.MINIMAL


def test_schema_restringe_layout_y_representa_columnas_como_lista():
    propiedades = an._RESPONSE_SCHEMA.properties
    assert set(propiedades["layout"].enum) == {
        "proveedores_en_columnas", "proveedores_en_filas", "bloque_por_proveedor", "mixto"}
    columnas = propiedades["columnas"]
    assert columnas.type == types.Type.ARRAY
    assert set(columnas.items.properties) == {"rol", "como_reconocerla"}
    assert set(an._RESPONSE_SCHEMA.required) == set(PerfilEstructura.model_fields)


CLASES_DOCUMENTO = {"comparativa", "acta_adjudicacion", "listado_pedido", "presupuestos_sueltos", "otro"}


def test_schema_ofrece_las_cinco_clases_de_documento():
    # odd comparativas-presupuestos-sueltos S2: closed axis clase_documento (design 3.2, DEC-9).
    propiedades = an._RESPONSE_SCHEMA.properties
    assert set(propiedades["clase_documento"].enum) == CLASES_DOCUMENTO
    assert "clase_documento" in an._RESPONSE_SCHEMA.required


def test_prompt_ofrece_las_clases_y_describe_presupuestos_sueltos():
    prompt = an._PROMPT_ANALISIS
    for clase in CLASES_DOCUMENTO:
        assert clase in prompt
    assert ("presupuestos_sueltos (a set of loose quotations, one per provider, each with its own letterhead "
            "or header and its own item table; not a consolidated comparative table)") in " ".join(prompt.split())


def test_respuesta_presupuestos_sueltos_da_esa_clase(gemini):
    gemini.return_value = _respuesta(json.dumps({**PERFIL_JSON, "clase_documento": "presupuestos_sueltos"}))

    perfil = an.analizar_estructura(_paginas("texto")).perfil

    assert perfil.clase_documento == "presupuestos_sueltos"
    assert perfil.layout == "proveedores_en_filas"
    assert gemini.call_count == 1


# Comparativas 3.0 (S2, S3): closed axes marca_en and hojas (design 3.2, DEC-9).
MARCAS_EN = {"columna_propia", "celda_del_precio", "fila_aparte", "no_informada", "otro"}
HOJAS = {"una", "varias_una_valida", "varias_validas"}


@pytest.mark.parametrize("eje, valores", [("marca_en", MARCAS_EN), ("hojas", HOJAS)])
def test_schema_ofrece_los_valores_cerrados_de_marca_en_y_hojas(eje, valores):
    propiedad = an._RESPONSE_SCHEMA.properties[eje]
    assert propiedad.type == types.Type.STRING
    assert set(propiedad.enum) == valores
    assert eje in an._RESPONSE_SCHEMA.required


def test_schema_deja_ubicacion_marca_como_texto_libre():
    propiedad = an._RESPONSE_SCHEMA.properties["ubicacion_marca"]
    assert propiedad.type == types.Type.STRING
    assert propiedad.enum is None


def test_prompt_define_cada_valor_de_marca_en_y_hojas():
    prompt = " ".join(an._PROMPT_ANALISIS.split())
    assert "- marca_en:" in prompt and "- hojas:" in prompt
    # Each axis defines its own values: scope to its line (review R3-003, clase_documento has its own otro).
    marca_en = prompt.split("- marca_en:", 1)[1].split("- hojas:", 1)[0]
    hojas = prompt.split("- hojas:", 1)[1].split(" - ", 1)[0]
    for valor in MARCAS_EN:
        assert f"{valor} (" in marca_en
    for valor in HOJAS:
        assert f"{valor} (" in hojas
    assert "A PDF or an image, which has no sheets, is una" in prompt


_CON_MARCA = _tabla(["Item", "MARCA", "P.Unit"], ["1", "ELEA", "10,00"])


def test_respuesta_con_marca_en_y_hojas_da_esos_valores(gemini):
    gemini.return_value = _respuesta(json.dumps(
        {**PERFIL_JSON, "marca_en": "celda_del_precio", "hojas": "varias_una_valida"}))

    perfil = an.analizar_estructura(_paginas(_CON_MARCA)).perfil

    assert (perfil.marca_en, perfil.hojas) == ("celda_del_precio", "varias_una_valida")
    assert perfil.ubicacion_marca == "columna propia"
    assert gemini.call_count == 1


@pytest.mark.parametrize("del_modelo", ["columna_propia", "celda_del_precio", "fila_aparte", "otro"])
def test_sin_encabezado_de_marca_marca_en_es_no_informada(gemini, del_modelo):
    # User 2026-12-12 (DEC-9 change): the code decides whether there is a brand, as postproceso does.
    gemini.return_value = _respuesta(json.dumps({**PERFIL_JSON, "marca_en": del_modelo}))
    resultado = an.analizar_estructura(_paginas(_tabla(["Item", "Descripción", "P.Unit"],
                                                         ["1", "IBUPROFENO 400 - ELEA", "10,00"])))
    assert resultado.senales.columna_de_marca is False
    assert resultado.perfil.marca_en == "no_informada"


@pytest.mark.parametrize("del_modelo", ["columna_propia", "celda_del_precio", "fila_aparte"])
def test_con_encabezado_de_marca_se_respeta_donde_dice_el_modelo(gemini, del_modelo):
    gemini.return_value = _respuesta(json.dumps({**PERFIL_JSON, "marca_en": del_modelo}))
    assert an.analizar_estructura(_paginas(_CON_MARCA)).perfil.marca_en == del_modelo


@pytest.mark.parametrize("del_modelo", ["otro", "no_informada"])
def test_con_encabezado_de_marca_otro_o_no_informada_es_columna_propia(gemini, del_modelo):
    gemini.return_value = _respuesta(json.dumps({**PERFIL_JSON, "marca_en": del_modelo}))
    assert an.analizar_estructura(_paginas(_CON_MARCA)).perfil.marca_en == "columna_propia"


def test_marca_en_y_hojas_no_cambian_la_huella():
    fragmentos = _paginas(_tabla(["Item", "Descripcion"], ["1", "Gasa"]))
    perfil = PerfilEstructura.model_validate({**PERFIL_JSON, "columnas": {}})
    otro = perfil.model_copy(update={"marca_en": "fila_aparte", "hojas": "varias_validas"})
    assert an.huella_estructural(perfil, fragmentos) == an.huella_estructural(otro, fragmentos)


def test_la_clase_no_cambia_la_huella():
    # The fingerprint stays headers + layout: a known format is recognized as before.
    fragmentos = _paginas(_tabla(["Item", "Descripcion"], ["1", "Gasa"]))
    perfil = PerfilEstructura.model_validate({**PERFIL_JSON, "columnas": {}})
    sueltos = perfil.model_copy(update={"clase_documento": "presupuestos_sueltos"})
    assert an.huella_estructural(perfil, fragmentos) == an.huella_estructural(sueltos, fragmentos)


def test_prompt_pide_solo_estructura_sin_precios():
    assert "do not transcribe prices" in an._PROMPT_ANALISIS.lower()


def test_prompt_dice_que_la_tabla_de_condiciones_de_proveedores_no_es_seccion():
    assert ("A table that only lists the providers and their terms (minimum billing, payment terms, "
            "validity) is not a section and does not restart the numbering") in an._PROMPT_ANALISIS


def test_prompt_pide_proveedores_por_nombre_propio_y_en_orden():
    # 066-2026 MED ("OFERENTE Nº 1" over the name), PEDIDO 725 (unnamed columns), nov_26 (vendor ids).
    prompt = an._PROMPT_ANALISIS
    assert "OFERENTE Nº 3" in prompt
    assert 'give "" for it, keeping its position' in prompt
    assert "one entry per provider column or block, in order" in prompt
    assert "vendor" in prompt and "list those codes" in prompt
    assert "A brand, a laboratory or a note is never a provider" in prompt


@pytest.mark.parametrize("texto", [
    "{no es json",
    json.dumps({**PERFIL_JSON, "layout": "desconocido"}),
    json.dumps({**PERFIL_JSON, "clase_documento": "cotizacion"}),
    json.dumps({**PERFIL_JSON, "marca_en": "encabezado"}),
    json.dumps({**PERFIL_JSON, "hojas": "otro"}),
    json.dumps({**PERFIL_JSON, "confianza": 1.5}),
    json.dumps({k: v for k, v in PERFIL_JSON.items() if k != "proveedores"}),
    json.dumps({**PERFIL_JSON, "columnas": [{"rol": "", "como_reconocerla": "a"}]}),
    json.dumps({**PERFIL_JSON, "columnas": [{"rol": 3, "como_reconocerla": "a"}]}),
    json.dumps([PERFIL_JSON]),
])
def test_respuesta_invalida_es_error_del_analizador_sin_reintentar(gemini, texto):
    gemini.return_value = _respuesta(texto)
    with pytest.raises(an.AnalisisEstructuraError):
        an.analizar_estructura(_paginas("texto"))
    assert gemini.call_count == 1


def test_rol_repetido_une_sus_descripciones_en_una_entrada(gemini):
    # COMP 93-458-011: one marca/precio pair per provider, so the model repeats both roles.
    columnas = [
        {"rol": "renglon", "como_reconocerla": "columna Item"},
        {"rol": "marca", "como_reconocerla": "Marca bajo ALFA"},
        {"rol": "precio_unitario", "como_reconocerla": "P.Unit bajo ALFA"},
        {"rol": "marca", "como_reconocerla": "Marca bajo BETA"},
        {"rol": "precio_unitario", "como_reconocerla": "P.Unit bajo BETA"},
    ]
    gemini.return_value = _respuesta(json.dumps({**PERFIL_JSON, "columnas": columnas}))

    perfil = an.analizar_estructura(_paginas("texto")).perfil

    assert perfil.columnas == {
        "renglon": "columna Item",
        "marca": "Marca bajo ALFA | Marca bajo BETA",
        "precio_unitario": "P.Unit bajo ALFA | P.Unit bajo BETA",
    }
    assert gemini.call_count == 1


def test_respuesta_truncada_es_gemini_truncation_error(gemini):
    gemini.return_value = _respuesta('{"layout": "mix', finish_reason="FinishReason.MAX_TOKENS")
    with pytest.raises(GeminiTruncationError):
        an.analizar_estructura(_paginas("texto"))
    assert gemini.call_count == 1


def test_configs_serialize_for_the_sdk():
    for config in (an._JSON_CONFIG, an._JSON_CONFIG_FALLBACK):
        types.GenerateContentConfig.model_validate(config.model_dump(mode="json", exclude_none=True))


# --- Fingerprint ---------------------------------------------------------------------------

def _perfil(**cambios) -> PerfilEstructura:
    datos = {**PERFIL_JSON, "columnas": {"renglon": "Item"}, **cambios}
    return PerfilEstructura.model_validate(datos)


def test_huella_igual_para_el_mismo_formato_con_otros_datos():
    doc_a = _paginas(
        _tabla(["Renglón", "Descripción", "Cant.", "Precio Unit."], ["1", "PARACETAMOL", "10", "100,00"]),
        _tabla(["Renglón", "Descripción", "Cant.", "Precio Unit."], ["2", "IBUPROFENO", "5", "50,00"]),
    )
    doc_b = _paginas(
        _tabla(["PRECIO UNIT. 2025", "renglon", "descripcion", "cant"], ["7", "AMOXICILINA", "3", "9,99"]),
    )
    huella_a = an.huella_estructural(_perfil(), doc_a)
    assert huella_a == an.huella_estructural(_perfil(), doc_b)
    assert len(huella_a) == 64 and all(c in "0123456789abcdef" for c in huella_a)


def test_huella_ignora_proveedores_y_filas_de_continuacion():
    doc_a = _paginas(
        _tabla(["Renglón", "Descripción", "DROGUERIA ALFA", "DROGUERIA BETA"], ["1", "X", "1,00", "2,00"]),
        _tabla(["15", "PARACETAMOL 500MG", "10,00", "12,00"], ["16", "Y", "1,00", "2,00"]),
    )
    doc_b = _paginas(_tabla(["Renglón", "Descripción", "Farmex", "Kellerhoff"], ["1", "Z", "3,00", "4,00"]))
    perfil_a = _perfil(layout="proveedores_en_columnas", proveedores=["Drogueria Alfa", "Droguería Beta"])
    perfil_b = _perfil(layout="proveedores_en_columnas", proveedores=["FARMEX", "KELLERHOFF"])
    assert an.huella_estructural(perfil_a, doc_a) == an.huella_estructural(perfil_b, doc_b)


def test_huella_igual_para_el_fragmento_relleno_y_el_compacto():
    filas = [["Renglón", "Descripción", "DROGUERIA ALFA"], ["1", "PARACETAMOL", "1,00"]]
    relleno = _paginas(_tabla_rellena(40, *filas))
    compacto = _paginas(_tabla(*filas))
    perfil = _perfil(layout="proveedores_en_columnas", proveedores=["DROGUERIA ALFA"])
    assert an.huella_estructural(perfil, relleno) == an.huella_estructural(perfil, compacto)


def test_huella_cambia_con_un_encabezado_o_con_el_layout():
    doc = _paginas(_tabla(["Renglón", "Descripción", "Precio"], ["1", "X", "1,00"]))
    otro = _paginas(_tabla(["Renglón", "Descripción", "Precio", "Marca"], ["1", "X", "1,00", "M"]))
    base = an.huella_estructural(_perfil(), doc)
    assert base != an.huella_estructural(_perfil(), otro)
    assert base != an.huella_estructural(_perfil(layout="mixto"), doc)


@pytest.mark.parametrize("celda", ["Sin marca", "MARCA: KLONAL - CERTIFICADO: 58743",
                                   "Descripción del producto con la marca que prefiera el oferente y otros datos"])
def test_celda_que_no_nombra_una_columna_de_marca(celda):
    assert an._nombra_columna_de_marca(celda) is False
