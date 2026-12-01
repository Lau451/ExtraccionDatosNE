"""HTML tables as markdown tables for the agent (openspec comparativas-agente-formatos, task 1.30,
624.26, user decision "A: tablas HTML como tablas markdown").

`parse_document_fragmentos` writes each data table of an HTML file as a markdown table in the PDF
path's format (`_rows_to_markdown`: first row as header, then the separator): every cell is kept,
also the empty ones, a cell with colspan=n is repeated in its n columns and one with rowspan=n
fills the cells below. Cell text has its whitespace and line breaks collapsed to one space and a
'|' becomes '/'. Text outside tables stays as `_parse_html` writes it, in document order. Layout
tables (one column, or fewer than two rows with two or more filled cells) and tables holding
other tables stay text; a table inside another is read on its own. `parse_document` and
`parse_document_orden_compra` do not change.

Synthetic HTML in tmp_path: no real files, no Gemini.
"""

from pathlib import Path

from services.extraccion.comparativas_agente.analizador import calcular_senales
from services.extraccion.comparativas_agente.bloques import cortar_en_bloques
from services.extraccion.comparativas_agente.modelos import PerfilEstructura
from services.extraccion.parsers import (
    Fragmento,
    parse_document,
    parse_document_fragmentos,
    parse_document_orden_compra,
)


def _html(tmp_path: Path, cuerpo: str, nombre: str = "comparativa.html") -> Path:
    ruta = tmp_path / nombre
    ruta.write_text(f"<html><head><title>Comparativa</title></head><body>{cuerpo}</body></html>", encoding="utf-8")
    return ruta


def _texto(ruta: Path) -> str:
    fragmentos = parse_document_fragmentos(ruta)
    assert len(fragmentos) == 1 and fragmentos[0].paginas is None and fragmentos[0].hoja is None
    return fragmentos[0].texto


# Two providers over two sub-columns each (624.26's shape).
TABLA_PROVEEDORES = (
    "<table><thead>"
    "<tr><th></th><th></th><th colspan='2'>DROGUERIA ALFA</th><th colspan='2'>DROGUERIA BETA</th></tr>"
    "<tr><th>Item</th><th>Artículo</th><th>Cant.</th><th>Precio, marca y comentario</th>"
    "<th>Cant.</th><th>Precio, marca y comentario</th></tr>"
    "</thead><tbody>"
    "<tr><td>1</td><td>PARACETAMOL 500 MG</td><td></td><td></td><td>1000</td><td>95,09 ELEA</td></tr>"
    "<tr><td>2</td><td>IBUPROFENO 400 MG</td><td>900</td><td>103,31 BAGO</td><td></td><td></td></tr>"
    "</tbody></table>"
)

MARKDOWN_PROVEEDORES = "\n".join([
    "|  |  | DROGUERIA ALFA | DROGUERIA ALFA | DROGUERIA BETA | DROGUERIA BETA |",
    "| --- | --- | --- | --- | --- | --- |",
    "| Item | Artículo | Cant. | Precio, marca y comentario | Cant. | Precio, marca y comentario |",
    "| 1 | PARACETAMOL 500 MG |  |  | 1000 | 95,09 ELEA |",
    "| 2 | IBUPROFENO 400 MG | 900 | 103,31 BAGO |  |  |",
])


class TestTablaComoMarkdown:
    def test_colspan_repite_el_proveedor_y_guarda_las_celdas_vacias(self, tmp_path):
        assert _texto(_html(tmp_path, TABLA_PROVEEDORES)) == "Comparativa\n\n" + MARKDOWN_PROVEEDORES

    def test_rowspan_rellena_las_celdas_de_abajo(self, tmp_path):
        cuerpo = (
            "<table>"
            "<tr><th>Item</th><th>Proveedor</th><th>Precio</th></tr>"
            "<tr><td rowspan='2'>1</td><td>ALFA</td><td>10,00</td></tr>"
            "<tr><td>BETA</td><td>11,00</td></tr>"
            "<tr><td>2</td><td rowspan='2'>ALFA</td><td>20,00</td></tr>"
            "<tr><td>3</td><td>30,00</td></tr>"
            "</table>"
        )
        assert _texto(_html(tmp_path, cuerpo)) == "\n".join([
            "Comparativa",
            "",
            "| Item | Proveedor | Precio |",
            "| --- | --- | --- |",
            "| 1 | ALFA | 10,00 |",
            "| 1 | BETA | 11,00 |",
            "| 2 | ALFA | 20,00 |",
            "| 3 | ALFA | 30,00 |",
        ])

    def test_texto_fuera_de_las_tablas_en_orden(self, tmp_path):
        cuerpo = (
            "<p>Expediente 12/26</p>"
            "<table><tr><th>Item</th><th>Precio</th></tr><tr><td>1</td><td>10,00</td></tr></table>"
            "<p>Observaciones</p><p>Validez 30 dias</p>"
            "<table><tr><th>Item</th><th>Precio</th></tr><tr><td>2</td><td>20,00</td></tr></table>"
            "<p>Firma</p>"
        )
        assert _texto(_html(tmp_path, cuerpo)) == "\n".join([
            "Comparativa",
            "Expediente 12/26",
            "",
            "| Item | Precio |",
            "| --- | --- |",
            "| 1 | 10,00 |",
            "",
            "Observaciones",
            "Validez 30 dias",
            "",
            "| Item | Precio |",
            "| --- | --- |",
            "| 2 | 20,00 |",
            "",
            "Firma",
        ])

    def test_barra_y_saltos_de_linea_en_una_celda(self, tmp_path):
        cuerpo = (
            "<table><tr><th>Item</th><th>Oferta</th></tr>"
            "<tr><td>1</td><td>103,31 ROSPAW | C57774<br>Present x   900 u\n  Entrega 24 hs</td></tr></table>"
        )
        assert _texto(_html(tmp_path, cuerpo)) == "\n".join([
            "Comparativa",
            "",
            "| Item | Oferta |",
            "| --- | --- |",
            "| 1 | 103,31 ROSPAW / C57774 Present x 900 u Entrega 24 hs |",
        ])

    def test_encabezado_sin_tr_en_thead(self, tmp_path):
        # Comparativa (2): the header cells sit right inside <thead>, without a <tr>.
        cuerpo = (
            "<table><thead><th>Proveedor</th><th>Item</th><th>PU</th></thead>"
            "<tbody><tr><td></td><td>1</td><td></td></tr>"
            "<tr><td>ALFA</td><td></td><td>2.925,0000</td></tr></tbody></table>"
        )
        assert _texto(_html(tmp_path, cuerpo)) == "\n".join([
            "Comparativa",
            "",
            "| Proveedor | Item | PU |",
            "| --- | --- | --- |",
            "|  | 1 |  |",
            "| ALFA |  | 2.925,0000 |",
        ])

    def test_filas_vacias_se_omiten(self, tmp_path):
        cuerpo = (
            "<table><tr><td></td><td></td></tr><tr><th>Item</th><th>Precio</th></tr>"
            "<tr><td>1</td><td>10,00</td></tr><tr><td> </td><td></td></tr></table>"
        )
        assert _texto(_html(tmp_path, cuerpo)) == "\n".join([
            "Comparativa",
            "",
            "| Item | Precio |",
            "| --- | --- |",
            "| 1 | 10,00 |",
        ])


class TestTablasDeDiagramacion:
    def test_tabla_de_una_fila_queda_texto(self, tmp_path):
        cuerpo = (
            "<table><tr><td><b>Tipo de Compra:</b> LICITACION</td><td><b>Nro. Gestión:</b> 675/2026</td></tr></table>"
        )
        ruta = _html(tmp_path, cuerpo)
        assert _texto(ruta) == "Comparativa\nTipo de Compra:\nLICITACION\nNro. Gestión:\n675/2026"
        assert _texto(ruta) == parse_document(ruta)

    def test_spans_que_inflan_la_grilla_dejan_la_tabla_como_texto(self, tmp_path):
        # A few bytes of colspan/rowspan must not build a huge grid: past the cell limit the
        # table stays as text, as parse_document reads it.
        filas = "".join(f'<tr><td colspan="1000">{i}</td><td>x</td></tr>' for i in range(300))
        ruta = _html(tmp_path, f"<table>{filas}</table>")
        assert _texto(ruta) == parse_document(ruta)

    def test_tabla_de_una_columna_queda_texto(self, tmp_path):
        cuerpo = "<table><tr><td>Comentario general</td></tr><tr><td>Sin observaciones</td></tr></table>"
        ruta = _html(tmp_path, cuerpo)
        assert _texto(ruta) == "Comparativa\nComentario general\nSin observaciones"
        assert _texto(ruta) == parse_document(ruta)

    def test_tabla_con_tablas_adentro_queda_texto_y_la_de_adentro_es_tabla(self, tmp_path):
        cuerpo = (
            "<table><tr><td>Encabezado del hospital</td><td>Logo</td></tr>"
            "<tr><td>Detalle</td><td>"
            "<table><tr><th>Item</th><th>Precio</th></tr><tr><td>1</td><td>10,00</td></tr></table>"
            "</td></tr></table>"
        )
        assert _texto(_html(tmp_path, cuerpo)) == "\n".join([
            "Comparativa",
            "Encabezado del hospital",
            "Logo",
            "Detalle",
            "",
            "| Item | Precio |",
            "| --- | --- |",
            "| 1 | 10,00 |",
        ])


class TestParseDocumentSinCambios:
    def test_parse_document_y_orden_de_compra_aplanan_como_antes(self, tmp_path):
        ruta = _html(tmp_path, TABLA_PROVEEDORES)
        antes = "\n".join([
            "Comparativa",
            "DROGUERIA ALFA",
            "DROGUERIA BETA",
            "Item",
            "Artículo",
            "Cant.",
            "Precio, marca y comentario",
            "Cant.",
            "Precio, marca y comentario",
            "1",
            "PARACETAMOL 500 MG",
            "1000",
            "95,09 ELEA",
            "2",
            "IBUPROFENO 400 MG",
            "900",
            "103,31 BAGO",
        ])
        assert parse_document(ruta) == antes
        assert parse_document_orden_compra(ruta) == antes

    def test_html_sin_tablas_igual_que_parse_document(self, tmp_path):
        ruta = _html(tmp_path, "<h1>Lista</h1><p>PARACETAMOL $100</p><br><p>IBUPROFENO $200</p>")
        assert parse_document_fragmentos(ruta) == [Fragmento(paginas=None, hoja=None, texto=parse_document(ruta))]


def _perfil() -> PerfilEstructura:
    return PerfilEstructura(
        layout="proveedores_en_columnas",
        patron_renglon=r"^\d+$",
        columnas={"renglon": "columna Item"},
        ubicacion_marca="?",
        ubicacion_proveedor="encabezado de columna",
        proveedores=["DROGUERIA ALFA", "DROGUERIA BETA"],
        no_cotiza=[],
        encabezados_repetidos=False,
        tablas_partidas_entre_paginas=False,
        numeracion_reinicia_por_seccion=False,
        confianza=0.5,
    )


class TestAgente:
    def test_senal_de_marca_por_la_subcolumna(self, tmp_path):
        senales = calcular_senales(parse_document_fragmentos(_html(tmp_path, TABLA_PROVEEDORES)))
        assert senales.columna_de_marca is True
        assert senales.columnas_por_tabla == {6: 1}
        assert senales.fragmentos_sin_tabla == []

    def test_cada_bloque_ve_los_proveedores_y_las_subcolumnas(self, tmp_path):
        bloques = cortar_en_bloques(
            parse_document_fragmentos(_html(tmp_path, TABLA_PROVEEDORES)), _perfil(), max_ofertas_por_bloque=1,
        )
        assert [(b.renglon_desde, b.renglon_hasta) for b in bloques] == [("1", "1"), ("2", "2")]
        for bloque in bloques:
            lineas = bloque.contexto.splitlines()
            assert MARKDOWN_PROVEEDORES.splitlines()[0] in lineas
            assert MARKDOWN_PROVEEDORES.splitlines()[2] in lineas
            assert "Item" not in bloque.texto
