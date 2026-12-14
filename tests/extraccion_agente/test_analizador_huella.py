"""Structural fingerprint from the real header row (odd comparativas-3-5b-huella T1, S2, S3).

The fragments copy the shapes measured in odd/mediciones/huella-comparativas-3-6.md: a sheet whose first row
is blank or holds column numbers (pandas reads it with header=None), a first row of provider names (624.26),
a PDF read as plain text (F-LPR adjudications, OCTUBRE), a header row with a description or a "label: value"
cell glued in by the PDF reader (Comparativa (3), Bionexo). No model is called: huella_estructural is code only.
"""

from unittest.mock import MagicMock, patch

import json

import pytest

import services.extraccion.comparativas_agente.analizador as an
from services.extraccion.comparativas_agente.modelos import PerfilEstructura
from services.extraccion.parsers import Fragmento


def _tabla(*filas: list[str]) -> str:
    """A pipe table whose first row is filas[0], as the parsers write it."""
    lineas = ["| " + " | ".join(filas[0]) + " |", "| " + " | ".join(["---"] * len(filas[0])) + " |"]
    lineas += ["| " + " | ".join(fila) + " |" for fila in filas[1:]]
    return "\n".join(lineas)


def _hoja(*filas: list[str]) -> list[Fragmento]:
    """A sheet as pandas.to_markdown(header=None) writes it: a first row of column numbers, then the rows."""
    return [Fragmento(paginas=None, hoja="Hoja1", texto=_tabla([str(i) for i in range(len(filas[0]))], *filas))]


def _paginas(*textos: str) -> list[Fragmento]:
    return [Fragmento(paginas=(i, i), hoja=None, texto=t) for i, t in enumerate(textos, start=1)]


def _perfil(layout="proveedores_en_filas", proveedores=()) -> PerfilEstructura:
    return PerfilEstructura(
        layout=layout, patron_renglon=r"^\d+$", columnas={}, ubicacion_marca="", ubicacion_proveedor="",
        proveedores=list(proveedores), no_cotiza=[], encabezados_repetidos=False,
        tablas_partidas_entre_paginas=False, numeracion_reinicia_por_seccion=False, confianza=0.9,
    )


ENCABEZADO = ["Item", "Producto", "Cantidad", "Precio", "Observaciones"]
VACIA = [""] * 5


# --- S3: the real header row, not the first row ------------------------------------------------------


def test_una_primera_fila_vacia_no_es_el_encabezado():
    # Comparativa med.xlsx: a blank row before 'Item | Producto | ...'.
    hoja = _hoja(VACIA, ENCABEZADO, ["1", "ACEMUK 600MG", "250", "719.5", "BETA"])
    sin_vacia = _paginas(_tabla(ENCABEZADO, ["1", "ACEMUK 600MG", "250", "719.5", "BETA"]))

    huella = an.huella_estructural(_perfil(), hoja)

    assert huella is not None
    assert huella == an.huella_estructural(_perfil(), sin_vacia)


def test_filas_de_numeros_de_columna_no_son_el_encabezado():
    # 06-26 FARMACIA: two numbering rows over the column titles.
    hoja = _hoja(VACIA, ["", "", "1", "2", "3"], ["", "1", "2", "3", "4"], ENCABEZADO,
                 ["1", "Aciclovir 800 mg", "450", "615.12", ""])

    assert an.encabezados_de_huella(_perfil(), hoja) == ["cantidad", "item", "observaciones", "precio", "producto"]
    assert an.huella_estructural(_perfil(), hoja) == an.huella_estructural(_perfil(), _paginas(_tabla(ENCABEZADO)))


def test_una_primera_fila_de_proveedores_no_es_el_encabezado():
    # 624.26.html: the providers' row opens the table and the column titles come under it.
    def documento(proveedor: str, articulo: str) -> list[Fragmento]:
        return _paginas(_tabla(["", "", "", proveedor, proveedor],
                               ["Item", "Cant.", "Artículo", "Cant.", "Precio, marca y comentario"],
                               ["1", "1000", articulo, "900", "103,3168 ROSPAW"]))

    uno = an.huella_estructural(_perfil("proveedores_en_columnas", ["Drog. del Litoral SA"]),
                                documento("Drog. del Litoral SA", "ESCITALOPRAM 20 MG"))
    otro = an.huella_estructural(_perfil("proveedores_en_columnas", ["MACROPHARMA S.A."]),
                                 documento("MACROPHARMA S.A.", "LORAZEPAM 2,5 mg"))
    otra_plantilla = an.huella_estructural(
        _perfil("proveedores_en_columnas", ["MACROPHARMA S.A."]),
        _paginas(_tabla(["", "", "MACROPHARMA S.A."], ["Renglón", "Detalle", "P. Unitario"], ["1", "X", "1,00"])),
    )

    assert uno is not None
    assert uno == otro
    assert uno != otra_plantilla


F_LPR = """Adjudicación
Procedimiento:F-LPR-{numero}-26 Objeto: Compra de Medicamentos
N° Código Descripción Producto C.Adj P.U.s/Iva %IVA P.U.c/Iva Sub-Total
{proveedor}
32 FM0125 19873X1 {producto} 1,200 $ 43.25000 0.0 $ 43.2500 $ 51,900.000
Total Proveedor $ 451,400.000
Página 1 de 4"""

OCTUBRE = """Compra medicamentos 02/10/2026 - Comparativa
Nombre genérico Forma farmacéutica Cantidad
ACICLOVIR 800 mg Comprimido | Cápsula 297 - $ 598,00 $ 499,00 $ 615,00"""


def test_un_pdf_de_texto_sin_tablas_toma_la_firma_de_su_linea_de_encabezado():
    perfil = _perfil("bloque_por_proveedor", ["BIOMED SA", "MERALD SRL"])
    uno = an.huella_estructural(perfil, _paginas(F_LPR.format(numero="034", proveedor="BIOMED SA",
                                                              producto="KETOROLAC 10 MG COMP. - Microsules")))
    otro = an.huella_estructural(perfil, _paginas(F_LPR.format(numero="037", proveedor="MERALD SRL",
                                                               producto="AMIODARONA 200 MG COMP - Klonal")))

    assert uno is not None
    assert uno == otro
    assert uno != an.huella_estructural(perfil, _paginas(OCTUBRE))
    assert an.encabezados_de_huella(_perfil(), _paginas(OCTUBRE)) == ["nombre generico forma farmaceutica cantidad"]


def test_dos_plantillas_distintas_con_el_mismo_layout_dan_huellas_distintas():
    # Comparativa med.xlsx and Precios_minimos_noviembre.xlsx: both fell in the empty-header bucket 642cd5d8.
    med = _hoja(VACIA, ENCABEZADO, ["1", "ACEMUK", "250", "719.5", "BETA"])
    minimos = _hoja(VACIA, ["N.º de ítem", "Producto / presentación", "Precio más bajo", "Marca", "Proveedor"],
                    ["1", "ABOCATH 24", "250", "No informada", "DNE"])

    assert an.huella_estructural(_perfil(), med) != an.huella_estructural(_perfil(), minimos)


def test_una_celda_de_descripcion_o_rotulo_con_valor_no_entra_en_la_firma():
    # Comparativa (3): a page whose header row has a description glued in; Bionexo: 'ABBOCATH N 24 Código: 90003'.
    limpio = _paginas(_tabla(["Proveedor", "Item", "Cant", "Descripción", "PU", "Importe"]))
    pegado = _paginas(
        _tabla(["Proveedor", "Item", "Cant", "Descripción", "PU", "Importe"]),
        _tabla(["Proveedor", "Item", "Cant", "CANULA DE TRAQUEOSTOMIA AJUSTABLE CON BALON N° 7-", "PU", "Importe"]),
    )
    bionexo = _paginas(_tabla(["1", "ABBOCATH N 24 Código: 90003", "Proveedor", "Precio Unitario", "Valor Total",
                               "Marca"]))

    assert an.encabezados_de_huella(_perfil(), pegado) == ["cant", "descripcion", "importe", "item", "proveedor", "pu"]
    assert an.huella_estructural(_perfil(), pegado) == an.huella_estructural(_perfil(), limpio)
    assert an.encabezados_de_huella(_perfil(), bionexo) == ["marca", "precio unitario", "proveedor", "valor total"]


def test_los_nombres_de_proveedores_nunca_entran_en_la_huella():
    # 5.1 - Comparativa 2026-217: provider names glued to the MARCA titles; a provider whose name is made of
    # column words ("LABORATORIO CENTRAL") heads its own column.
    proveedores = ["PHARMAKON", "DROGUERIA DE LA CIUDAD", "LABORATORIO CENTRAL"]
    documento = _paginas(_tabla(
        ["R", "CANT", "DETALLE", "Marca", "Menor", "Proveedor", "Total", "MARCA PHARMAKON", "",
         "DROGUERIA MARCA DE LA CIUDAD", "", "LABORATORIO CENTRAL"],
        ["1", "20", "SALBUTAMOL", "CASSARA", "20.937,00", "GAMMA", "418.740,00", "", "", "", "", "31062"],
    ))
    otros = _paginas(_tabla(
        ["R", "CANT", "DETALLE", "Marca", "Menor", "Proveedor", "Total", "MARCA", "NUEVA ERA", "MARCA", "OPTICA"],
        ["1", "20", "ALGODON", "DONCELLA", "2.500,00", "AROSSA", "250.000,00", "EJEMPLAR", "3931", "", ""],
    ))

    encabezados = an.encabezados_de_huella(_perfil("proveedores_en_columnas", proveedores), documento)

    assert encabezados == ["cant", "detalle", "marca", "menor", "proveedor", "r", "total"]
    palabras = {palabra for encabezado in encabezados for palabra in encabezado.split()}
    assert not palabras & {"pharmakon", "drogueria", "ciudad", "laboratorio", "central"}
    assert (an.huella_estructural(_perfil("proveedores_en_columnas", proveedores), documento)
            == an.huella_estructural(_perfil("proveedores_en_columnas", ["NUEVA ERA", "OPTICA"]), otros))


def test_la_huella_es_determinista_y_no_llama_al_modelo():
    documento = _hoja(VACIA, ENCABEZADO, ["1", "ACEMUK", "250", "719.5", "BETA"])
    with patch.object(an, "generate_with_fallback") as modelo, patch.object(an, "get_next_client") as cliente:
        primera = an.huella_estructural(_perfil(), documento)
        segunda = an.huella_estructural(_perfil(), list(documento))

    assert primera == segunda
    assert len(primera) == 64 and all(c in "0123456789abcdef" for c in primera)
    modelo.assert_not_called()
    cliente.assert_not_called()


def test_el_layout_sigue_en_la_huella():
    documento = _paginas(_tabla(ENCABEZADO))
    assert an.huella_estructural(_perfil(), documento) != an.huella_estructural(_perfil("mixto"), documento)


# --- S2: a document without any header has no huella ---------------------------------------------------


@pytest.mark.parametrize("fragmentos", [
    # compa Muni Rivadavia c1449: a blank row, the providers' row, then data; no column titles at all.
    _hoja([""] * 3, ["", "DINAMED", "GF SUR"], ["ALPRAZOLAM 2 MG COMP.", "46.5", "42"]),
    # Comparativa Pliego (Paraná): the whole page in one cell, no header line that can be told apart.
    _paginas(_tabla(['MINISTERIO DE SALUD DE E.R. PARANA , 19/05/2026 HOSPITAL CENTRAL "SAN MARTIN" LICITACION '
                     'PRIVADA Nº: 461 / 2026 Sección FARMACIA Renglón Descripción Item Cantidad 1 DIAZEPAN 10 MG '
                     'COMP. 3.000 1 1 DISTRIBUIDORA GAMMA $9,9200 $29.760,0000', ""],
                    ["Página: 1", ""]),
             _tabla(["TOTAL DEL ITEM", "$29.752,0000"])),
    _paginas("Sin graficas (charts vacio o no se crearon por config/columnas)."),
    _paginas(""),
])
def test_sin_ningun_encabezado_no_hay_huella(fragmentos):
    perfil = _perfil("proveedores_en_columnas", ["DINAMED", "GF SUR", "DISTRIBUIDORA GAMMA"])
    assert an.encabezados_de_huella(perfil, fragmentos) == []
    assert an.huella_estructural(perfil, fragmentos) is None


def test_el_analisis_de_un_documento_sin_encabezados_no_tiene_huella():
    perfil_json = json.loads(_perfil().model_dump_json())
    respuesta = MagicMock(text=json.dumps(perfil_json), candidates=[MagicMock(finish_reason="STOP")])
    with patch.object(an, "get_next_client", return_value=MagicMock()), \
         patch.object(an, "generate_with_fallback", return_value=respuesta):
        sin_encabezado = an.analizar_estructura(_hoja([""] * 3, ["", "DINAMED", "GF SUR"], ["X", "46.5", "42"]))
        con_encabezado = an.analizar_estructura(_hoja(VACIA, ENCABEZADO, ["1", "ACEMUK", "250", "719.5", "BETA"]))

    assert sin_encabezado.huella is None
    assert con_encabezado.huella is not None
