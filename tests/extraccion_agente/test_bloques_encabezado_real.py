"""Each block carries its real header (task 2.2f T9, S22-S23 of
odd/tasks/comparativas-2-2f-columnas-corridas-pdf.md).

(a) A page header naming other bidders is a new header; a repeat with a stray merged fragment is
still a repeat. (b) A block whose first renglon lies under a page header other than the document's
first carries that header (with its provider-name rows) at the top of its texto. (c) In
bloque_por_proveedor text layouts a provider heading opens the next renglon, and a block that
starts inside a provider section carries that heading.

Fragments and profiles are built directly: no files, no Gemini.
"""

from services.extraccion.comparativas_agente.bloques import cortar_en_bloques, dividir_bloque
from services.extraccion.comparativas_agente.modelos import PerfilEstructura
from services.extraccion.parsers import Fragmento

CUATRO = ["DROGUERIA ALFA", "DROGUERIA BETA", "DROGUERIA GAMMA", "DROGUERIA DELTA"]


def _fila(*celdas: str) -> str:
    return "| " + " | ".join(celdas) + " |"


def _tabla(encabezado: list[str], *filas: list[str]) -> str:
    lineas = [_fila(*encabezado), _fila(*["---"] * len(encabezado))]
    return "\n".join(lineas + [_fila(*f) for f in filas])


def _perfil(layout: str = "proveedores_en_columnas", patron: str = r"^\d+$", proveedores=None) -> PerfilEstructura:
    return PerfilEstructura(
        layout=layout,
        patron_renglon=patron,
        columnas={"renglon": "Encabezado 'R'"},
        ubicacion_marca="columna propia",
        ubicacion_proveedor="encabezado de columna",
        proveedores=CUATRO if proveedores is None else proveedores,
        no_cotiza=[],
        encabezados_repetidos=True,
        tablas_partidas_entre_paginas=True,
        numeracion_reinicia_por_seccion=False,
        confianza=0.9,
    )


def _pagina(numero: int, texto: str) -> Fragmento:
    return Fragmento(paginas=(numero, numero), hoja=None, texto=texto)


# ---------------------------------------------------------------------------
# Faltas Ocasa-like: the page header is three data rows (its first row has "Nº 1", so it is no
# markdown header), and every group of pages lists renglones 1..n again for other bidders.
# ---------------------------------------------------------------------------


def _cabecera(oferentes: tuple[int, int], nombres: tuple[str, str]) -> list[list[str]]:
    return [
        ["", "", "", f"OFERENTE Nº {oferentes[0]}", "", f"OFERENTE Nº {oferentes[1]}", ""],
        ["", "", "", "", nombres[0], "", nombres[1]],
        ["R", "CANT", "DETALLE", "MARCA", nombres[0], "MARCA", nombres[1]],
    ]


def _renglon(numero: int) -> list[str]:
    return [str(numero), "10", f"PRODUCTO {numero}", "ELEA", f"{numero},00", "BAGO", f"{numero},50"]


def _pagina_ocasa(numero: int, cabecera: list[list[str]], renglones: range) -> Fragmento:
    return _pagina(numero, "COMPARATIVA HOSPITAL\n" + _tabla(*cabecera, *[_renglon(n) for n in renglones]))


def _lineas(filas: list[list[str]]) -> list[str]:
    return [_fila(*f) for f in filas]


def _ocasa(segunda: list[list[str]]) -> list:
    primera = _cabecera((1, 2), ("DROGUERIA ALFA", "DROGUERIA BETA"))
    paginas = [_pagina_ocasa(1, primera, range(1, 5)), _pagina_ocasa(2, segunda, range(1, 5))]
    # 3 amounts per renglon (CANT and two prices): two renglones per block.
    return cortar_en_bloques(paginas, _perfil(), max_ofertas_por_bloque=6)


def test_page_header_naming_other_bidders_is_carried_by_the_blocks_under_it():
    segunda = _cabecera((3, 4), ("DROGUERIA GAMMA", "DROGUERIA DELTA"))
    bloques = _ocasa(segunda)

    assert [(b.renglon_desde, b.renglon_hasta, b.paginas) for b in bloques] == [
        ("1", "2", (1, 1)), ("3", "4", (1, 2)), ("1", "2", (2, 2)), ("3", "4", (2, 2)),
    ]
    # Blocks under page 2's header start with it, provider-name rows included: also the one
    # starting mid-table (renglon 3), never with page 1's bidders.
    for bloque in bloques[2:]:
        lineas = bloque.texto.splitlines()
        assert lineas[:3] == _lineas(segunda)
        assert lineas[3] == _fila(*_renglon(int(bloque.renglon_desde)))
        assert "DROGUERIA ALFA" not in bloque.texto
    # Page 1's header stays in contexto (the preamble), as before; its blocks carry nothing.
    primera = _lineas(_cabecera((1, 2), ("DROGUERIA ALFA", "DROGUERIA BETA")))
    assert all(linea in bloques[0].contexto for linea in primera)
    assert bloques[1].texto.splitlines()[0] == _fila(*_renglon(3))
    assert len({b.contexto for b in bloques}) == 1
    # Every renglon row is still in exactly one block.
    filas = [_fila(*_renglon(n)) for n in (1, 2, 3, 4)]
    assert sum(b.texto.splitlines().count(f) for b in bloques for f in filas) == 8


def test_repeated_page_header_with_a_stray_merged_fragment_is_still_a_repetition():
    # pdfplumber merged a piece of text into one name cell of the repeated header.
    segunda = _cabecera((1, 2), ("DROGUERIA ALFA", "DROGUERIA BETA Pedido N° 9-"))
    bloques = _ocasa(segunda)

    assert [b.texto.splitlines()[0] for b in bloques] == [_fila(*_renglon(n)) for n in (1, 3, 1, 3)]
    assert all("Pedido" not in b.contexto for b in bloques)


def test_identical_repeated_page_header_is_not_carried():
    bloques = _ocasa(_cabecera((1, 2), ("DROGUERIA ALFA", "DROGUERIA BETA")))

    assert [b.texto.splitlines()[0] for b in bloques] == [_fila(*_renglon(n)) for n in (1, 3, 1, 3)]


# ---------------------------------------------------------------------------
# Markdown table headers
# ---------------------------------------------------------------------------


def test_markdown_header_naming_other_providers_is_a_new_header_with_its_name_rows():
    primera = ["R", "Descripcion", "Cantidad", "DROGUERIA ALFA", "DROGUERIA BETA"]
    segunda = ["R", "Descripcion", "Cantidad", "DROGUERIA GAMMA", "DROGUERIA DELTA"]
    nombres = ["", "", "", "DROGUERIA GAMMA", "DROGUERIA DELTA"]
    filas = [[str(n), f"P{n}", "", f"{n},00", ""] for n in (1, 2, 3)]
    bloques = cortar_en_bloques(
        [_pagina(1, _tabla(primera, *filas)), _pagina(2, _tabla(segunda, nombres, *filas))],
        _perfil(), max_ofertas_por_bloque=1,
    )

    assert [(b.renglon_desde, b.paginas) for b in bloques] == [
        ("1", (1, 1)), ("2", (1, 1)), ("3", (1, 2)), ("1", (2, 2)), ("2", (2, 2)), ("3", (2, 2)),
    ]
    # Same column count and 3 of 5 cells equal, but other listed providers: page 2's own header.
    assert all(_fila(*primera) in b.contexto for b in bloques[:3])
    assert all(_fila(*segunda) in b.contexto and _fila(*primera) not in b.contexto for b in bloques[3:])
    # Its provider-name row opens every block under it.
    assert all(b.texto.splitlines()[0] == _fila(*nombres) for b in bloques[3:])


def test_header_cell_replaced_by_a_stray_fragment_is_still_a_repetition():
    """Pin (COMPARATIVA ANAULA, Comparativa (3)): pdfplumber puts a brand or a description in place
    of the "Descripcion" title on later pages; that header is the same one."""
    primera = ["Proveedor", "Item", "Cant", "Descripcion", "PU", "Importe"]
    variado = ["Proveedor", "Item", "Cant", "ROEMMERS", "PU", "Importe"]
    bloques = cortar_en_bloques(
        [_pagina(1, _tabla(primera, ["", "1", "3", "A", "", ""], ["DROGUERIA ALFA", "", "3", "", "1,00", "3,00"])),
         _pagina(2, _tabla(variado, ["", "2", "3", "B", "", ""], ["DROGUERIA BETA", "", "3", "", "2,00", "6,00"]))],
        _perfil(layout="proveedores_en_filas"), max_ofertas_por_bloque=1,
    )

    assert [b.renglon_desde for b in bloques] == ["1", "2"]
    assert all(_fila(*primera) in b.contexto and "ROEMMERS" not in b.contexto + b.texto for b in bloques)
    assert bloques[1].texto.splitlines()[0] == _fila("", "2", "3", "B", "", "")


def test_offer_rows_under_a_new_header_are_not_a_page_header():
    """Pin (Comparativa Descartables): rows with amounts before a new table's first renglon stay with
    the renglon above and are never carried to the next block."""
    primera = ["R", "Descripcion", "Proveedor", "Precio"]
    segunda = ["Item", "Detalle", "Oferente", "Unitario"]
    sobrante = ["", "", "DROGUERIA BETA", "$ 29.317,07"]
    bloques = cortar_en_bloques(
        [_pagina(1, _tabla(primera, ["1", "A", "DROGUERIA ALFA", "1,00"])),
         _pagina(2, _tabla(segunda, sobrante, ["2", "B", "DROGUERIA ALFA", "2,00"], ["3", "C", "DROGUERIA ALFA", "3,00"]))],
        _perfil(layout="proveedores_en_filas"), max_ofertas_por_bloque=1,
    )

    assert [b.renglon_desde for b in bloques] == ["1", "2", "3"]
    assert bloques[0].texto.splitlines()[-1] == _fila(*sobrante)
    assert [b.texto.splitlines()[0] for b in bloques[1:]] == [
        _fila("2", "B", "DROGUERIA ALFA", "2,00"), _fila("3", "C", "DROGUERIA ALFA", "3,00"),
    ]


# ---------------------------------------------------------------------------
# F-LPR-034-like: an award report grouped by provider, text only
# ---------------------------------------------------------------------------

_ADJUDICACION = "\n".join([
    "Adjudicación",
    "Nº Código Descripción Producto C.Adj P.U.s/Iva Sub-Total",
    "DROGUERIA ALFA",
    "32 FM0125 KETOROLAC 10 MG COMP. - Microsules 1,200 $ 43.25 $ 51,900.00",
    "57 FM0118 SODIO CLORURO SPRAY - Hypersol 50 $ 7,990.00 $ 399,500.00",
    "Total Proveedor $ 451,400.00",
    "DROGUERIA BETA",
    "11 FM0313 BUPIVACAINA 0.5% - GOBBI 40 $ 2,660.00 $ 106,400.00",
    "15 FM0143 CLARITROMICINA 500 MG - BIOTENK 304 $ 407.00 $ 123,728.00",
    "19 FM0718 COLESTIRAMINA 4G - TEMIS 120 $ 3,139.00 $ 376,680.00",
    "Total Proveedor $ 606,808.00",
])


def _adjudicacion(layout: str = "bloque_por_proveedor", max_ofertas: int = 4):
    perfil = _perfil(layout=layout, patron=r"^\d{1,2}$")
    # Text renglones count the whole provider list (4): one renglon per block.
    return cortar_en_bloques([_pagina(1, _ADJUDICACION)], perfil, max_ofertas_por_bloque=max_ofertas), perfil


def test_provider_heading_opens_the_next_renglon_and_blocks_inside_a_section_carry_it():
    bloques, _ = _adjudicacion()

    assert [b.renglon_desde for b in bloques] == ["32", "57", "11", "15", "19"]
    primeras = [b.texto.splitlines()[0] for b in bloques]
    assert primeras == ["DROGUERIA ALFA", "DROGUERIA ALFA", "DROGUERIA BETA", "DROGUERIA BETA", "DROGUERIA BETA"]
    # The heading is no longer the tail of the previous provider's last renglon, nor the preamble.
    assert bloques[1].texto.splitlines()[-1] == "Total Proveedor $ 451,400.00"
    assert all("DROGUERIA ALFA" not in b.contexto.splitlines() for b in bloques)
    assert all("DROGUERIA ALFA" not in b.texto for b in bloques[2:])
    assert bloques[3].texto.splitlines()[1].startswith("15 FM0143")


def test_provider_heading_is_written_once_in_a_block_holding_its_whole_section():
    bloques, _ = _adjudicacion(max_ofertas=100)

    assert len(bloques) == 1
    assert bloques[0].texto.count("DROGUERIA BETA") == 1
    assert bloques[0].texto.splitlines()[0] == "DROGUERIA ALFA"


def test_halving_a_block_inside_a_provider_section_carries_its_heading():
    bloques, perfil = _adjudicacion(max_ofertas=100)
    seccion = bloques[0].model_copy(update={"texto": "\n".join(_ADJUDICACION.splitlines()[6:])})

    primera, segunda = dividir_bloque(seccion, perfil)

    assert primera.texto.splitlines()[0] == "DROGUERIA BETA"
    assert segunda.renglones == ["15", "19"]
    assert segunda.texto.splitlines()[:2] == [
        "DROGUERIA BETA", "15 FM0143 CLARITROMICINA 500 MG - BIOTENK 304 $ 407.00 $ 123,728.00",
    ]


def test_provider_name_line_in_other_text_layouts_stays_where_it_was():
    """Pin (touched: the text-mode walk): outside bloque_por_proveedor a line naming a provider is
    still part of the renglon above it, and the preamble keeps the lines before the first renglon."""
    bloques, _ = _adjudicacion(layout="proveedores_en_filas")

    assert [b.renglon_desde for b in bloques] == ["32", "57", "11", "15", "19"]
    assert bloques[1].texto.splitlines()[-1] == "DROGUERIA BETA"
    assert bloques[2].texto.splitlines()[0].startswith("11 FM0313")
    assert "DROGUERIA ALFA" in bloques[0].contexto.splitlines()
