"""Block cutting (openspec comparativas-agente-formatos, task 1.8, design 3.1): the document is
cut by the profile's patron_renglon, never inside a renglon, sized by expected offers, with the
same contexto (headers, providers, text above the table) in every block.

Fragments and profiles are built directly: no files, no Gemini.
"""

import pytest

from services.extraccion.comparativas_agente import bloques as modulo_bloques
from services.extraccion.comparativas_agente.bloques import (
    MAX_CARACTERES_CONTEXTO,
    MAX_OFERTAS_POR_BLOQUE,
    cortar_en_bloques,
    dividir_bloque,
)
from services.extraccion.comparativas_agente.modelos import PerfilEstructura
from services.extraccion.parsers import Fragmento

PROVEEDORES = ["DROGUERIA ALFA", "DROGUERIA BETA", "DROGUERIA GAMMA"]
ENCABEZADO = ["Renglon", "Descripcion", "ALFA", "BETA", "GAMMA"]


def _fila(*celdas: str) -> str:
    return "| " + " | ".join(celdas) + " |"


def _tabla(encabezado: list[str], *filas: list[str]) -> str:
    lineas = [_fila(*encabezado), _fila(*["---"] * len(encabezado))]
    return "\n".join(lineas + [_fila(*f) for f in filas])


def _perfil(patron: str = r"^\d+$", layout: str = "proveedores_en_columnas", proveedores=None) -> PerfilEstructura:
    return PerfilEstructura(
        layout=layout,
        patron_renglon=patron,
        columnas={"renglon": "columna Renglon"},
        ubicacion_marca="columna propia",
        ubicacion_proveedor="encabezado de columna",
        proveedores=PROVEEDORES if proveedores is None else proveedores,
        no_cotiza=["NO COTIZA"],
        encabezados_repetidos=True,
        tablas_partidas_entre_paginas=True,
        numeracion_reinicia_por_seccion=False,
        confianza=0.9,
    )


def _pagina(numero: int, texto: str) -> Fragmento:
    return Fragmento(paginas=(numero, numero), hoja=None, texto=texto)


def _renglones(bloques) -> list[tuple[str, str]]:
    return [(b.renglon_desde, b.renglon_hasta) for b in bloques]


# ---------------------------------------------------------------------------
# Pattern
# ---------------------------------------------------------------------------


def test_regex_pattern_cuts_at_matching_rows_and_keeps_numbers_as_written():
    tabla = _tabla(ENCABEZADO, ["R1", "Paracetamol", "10,00", "", ""], ["R2", "Ibuprofeno", "5,00", "", ""],
                   ["12", "No es renglon", "", "", ""])
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil(r"^R\d+"), max_ofertas_por_bloque=1)

    assert _renglones(bloques) == [("R1", "R1"), ("R2", "R2")]
    # "12" does not match ^R\d+: it is a continuation row of R2, not dropped.
    assert "No es renglon" in bloques[1].texto


def test_description_pattern_falls_back_to_item_numbers():
    tabla = _tabla(ENCABEZADO, ["Renglón 1", "Paracetamol", "10,00", "", ""], ["2", "Ibuprofeno", "5,00", "", ""])
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil("Renglón N"), max_ofertas_por_bloque=1)

    assert _renglones(bloques) == [("Renglón 1", "Renglón 1"), ("2", "2")]


def test_invalid_regex_falls_back_to_item_numbers():
    tabla = _tabla(ENCABEZADO, ["1", "Paracetamol", "10,00", "", ""], ["2", "Ibuprofeno", "5,00", "", ""])
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil(r"^(\d+"), max_ofertas_por_bloque=1)

    assert _renglones(bloques) == [("1", "1"), ("2", "2")]


def test_regex_without_any_match_falls_back_to_item_numbers():
    tabla = _tabla(ENCABEZADO, ["1", "Paracetamol", "10,00", "", ""], ["2", "Ibuprofeno", "5,00", "", ""])
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil(r"^ITEM-\d+$"), max_ofertas_por_bloque=1)

    assert _renglones(bloques) == [("1", "1"), ("2", "2")]


def test_text_only_document_cuts_at_text_lines():
    texto = "Comparativa de precios\n1 Paracetamol ALFA 10,00\n  marca ELEA\n2 Ibuprofeno BETA 5,00"
    bloques = cortar_en_bloques([_pagina(1, texto)], _perfil(), max_ofertas_por_bloque=1)

    assert _renglones(bloques) == [("1", "1"), ("2", "2")]
    assert "marca ELEA" in bloques[0].texto
    assert "Comparativa de precios" in bloques[0].contexto
    assert "Comparativa de precios" not in bloques[0].texto


def test_text_line_matching_at_its_start_keys_on_the_matched_text():
    texto = "Renglón 1 Paracetamol ALFA 10,00\nRenglón 2 Ibuprofeno BETA 5,00"
    bloques = cortar_en_bloques([_pagina(1, texto)], _perfil(r"^Renglón \d+"), max_ofertas_por_bloque=1)

    assert _renglones(bloques) == [("Renglón 1", "Renglón 1"), ("Renglón 2", "Renglón 2")]


# ---------------------------------------------------------------------------
# A renglon is never cut
# ---------------------------------------------------------------------------


def test_continuation_rows_stay_with_their_renglon():
    tabla = _tabla(
        ENCABEZADO,
        ["1", "Paracetamol 500 mg", "10,00", "11,00", ""],
        ["", "comprimidos x 20", "", "", ""],
        ["", "", "ELEA", "BAGO", ""],
        ["2", "Ibuprofeno", "5,00", "", ""],
    )
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil(), max_ofertas_por_bloque=2)

    assert _renglones(bloques) == [("1", "1"), ("2", "2")]
    assert bloques[0].texto.splitlines() == [
        _fila("1", "Paracetamol 500 mg", "10,00", "11,00", ""),
        _fila("", "comprimidos x 20", "", "", ""),
        _fila("", "", "ELEA", "BAGO", ""),
    ]


def test_provider_rows_layout_keeps_all_providers_of_a_renglon_together():
    encabezado = ["Item", "Descripcion", "Proveedor", "Precio"]
    tabla = _tabla(
        encabezado,
        ["1", "Paracetamol", "DROGUERIA ALFA", "10,00"],
        ["", "", "DROGUERIA BETA", "11,00"],
        ["", "", "DROGUERIA GAMMA", "12,00"],
        ["2", "Ibuprofeno", "DROGUERIA ALFA", "5,00"],
        ["2", "Ibuprofeno", "DROGUERIA BETA", "6,00"],
    )
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil(layout="proveedores_en_filas"), max_ofertas_por_bloque=3)

    assert _renglones(bloques) == [("1", "1"), ("2", "2")]
    assert len(bloques[0].texto.splitlines()) == 3
    # Rows repeating the renglon number are the same renglon, not a new one.
    assert len(bloques[1].texto.splitlines()) == 2


# ---------------------------------------------------------------------------
# Size by expected offers
# ---------------------------------------------------------------------------


def _tabla_de(cantidad: int, precios=("1,00", "2,00", "3,00")) -> str:
    return _tabla(ENCABEZADO, *[[str(n), f"Producto {n}", *precios] for n in range(1, cantidad + 1)])


def test_blocks_close_when_the_next_renglon_would_exceed_the_offer_limit():
    bloques = cortar_en_bloques([_pagina(1, _tabla_de(5))], _perfil(), max_ofertas_por_bloque=6)

    # 3 offers per renglon: 2 renglones per block.
    assert _renglones(bloques) == [("1", "2"), ("3", "4"), ("5", "5")]


def test_offers_count_only_providers_that_quote():
    bloques = cortar_en_bloques(
        [_pagina(1, _tabla_de(6, precios=("1,00", "", "NO COTIZA")))], _perfil(), max_ofertas_por_bloque=3
    )

    assert _renglones(bloques) == [("1", "3"), ("4", "6")]


def test_offer_estimate_is_capped_by_the_provider_list():
    # Unit and total price per provider: 6 amounts, but only 3 providers.
    encabezado = ["Renglon", "Descripcion", "ALFA unit", "ALFA total", "BETA unit", "BETA total", "GAMMA unit", "GAMMA total"]
    tabla = _tabla(encabezado, *[[str(n), "Prod", "1", "2", "1", "2", "1", "2"] for n in (1, 2)])
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil(), max_ofertas_por_bloque=6)

    assert _renglones(bloques) == [("1", "2")]


def test_renglon_larger_than_the_limit_forms_its_own_block():
    tabla = _tabla(ENCABEZADO, ["1", "A", "1,00", "", ""], ["2", "B", "1,00", "2,00", "3,00"], ["3", "C", "1,00", "", ""])
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil(), max_ofertas_por_bloque=2)

    assert _renglones(bloques) == [("1", "1"), ("2", "2"), ("3", "3")]


def test_default_limit_is_used_when_not_given():
    bloques = cortar_en_bloques([_pagina(1, _tabla_de(MAX_OFERTAS_POR_BLOQUE // 3 + 1))], _perfil())

    assert len(bloques) == 2
    assert bloques[0].renglon_hasta == str(MAX_OFERTAS_POR_BLOQUE // 3)


# ---------------------------------------------------------------------------
# Contexto
# ---------------------------------------------------------------------------


def test_contexto_is_the_same_in_every_block_with_header_providers_and_title():
    texto = "COMPARATIVA DE OFERTAS - Hospital X\nProveedores: ALFA, BETA, GAMMA\n" + _tabla_de(4)
    bloques = cortar_en_bloques([_pagina(1, texto)], _perfil(), max_ofertas_por_bloque=3)

    assert len(bloques) == 4
    assert len({b.contexto for b in bloques}) == 1
    contexto = bloques[0].contexto
    assert "COMPARATIVA DE OFERTAS - Hospital X" in contexto
    assert _fila(*ENCABEZADO) in contexto
    assert _fila(*["---"] * len(ENCABEZADO)) in contexto
    assert all(nombre in contexto for nombre in PROVEEDORES)
    # The header lives in contexto, not in texto.
    assert all(_fila(*ENCABEZADO) not in b.texto and "COMPARATIVA" not in b.texto for b in bloques)


def test_contexto_is_bounded():
    titulo = "\n".join(f"Linea de titulo {n} " + "x" * 80 for n in range(200))
    bloques = cortar_en_bloques([_pagina(1, titulo + "\n" + _tabla_de(2))], _perfil(), max_ofertas_por_bloque=3)

    assert all(len(b.contexto) <= MAX_CARACTERES_CONTEXTO for b in bloques)
    assert _fila(*ENCABEZADO) in bloques[0].contexto
    assert all(nombre in bloques[0].contexto for nombre in PROVEEDORES)


# ---------------------------------------------------------------------------
# Tables across pages, sheets, text-only fragments
# ---------------------------------------------------------------------------


def test_table_across_pages_with_repeated_header():
    pagina1 = _tabla(ENCABEZADO, ["1", "A", "1,00", "", ""], ["2", "B", "1,00", "", ""], ["3", "C parte 1", "1,00", "", ""])
    pagina2 = _tabla(ENCABEZADO, ["", "C parte 2", "", "", ""], ["4", "D", "1,00", "", ""])
    pagina3 = _tabla(ENCABEZADO, ["5", "E", "1,00", "", ""])
    bloques = cortar_en_bloques(
        [_pagina(1, pagina1), _pagina(2, pagina2), _pagina(3, pagina3)], _perfil(), max_ofertas_por_bloque=1
    )

    assert _renglones(bloques) == [("1", "1"), ("2", "2"), ("3", "3"), ("4", "4"), ("5", "5")]
    assert [b.paginas for b in bloques] == [(1, 1), (1, 1), (1, 2), (2, 2), (3, 3)]
    assert bloques[2].texto.splitlines() == [_fila("3", "C parte 1", "1,00", "", ""), _fila("", "C parte 2", "", "", "")]
    assert all(_fila(*ENCABEZADO) not in b.texto for b in bloques)
    assert len({b.contexto for b in bloques}) == 1


def test_block_spanning_pages_has_the_min_max_page_range_and_no_duplicate_header():
    pagina1 = _tabla(ENCABEZADO, ["1", "A", "1,00", "", ""])
    pagina2 = _tabla(ENCABEZADO, ["2", "B", "1,00", "", ""])
    bloques = cortar_en_bloques([_pagina(1, pagina1), _pagina(2, pagina2)], _perfil(), max_ofertas_por_bloque=10)

    assert len(bloques) == 1
    assert bloques[0].paginas == (1, 2)
    assert bloques[0].texto.count("Descripcion") == 0
    assert bloques[0].contexto.count(_fila(*ENCABEZADO)) == 1


def _sin_encabezado(*filas: list[str]) -> str:
    """A continuation page as pdfplumber gives it: no header, so the first data row takes the
    markdown header position."""
    return _tabla(filas[0], *filas[1:])


def _numeros_en_bloques(bloques) -> list[str]:
    """Renglon numbers opening a row in the blocks' texto (first cell), in order."""
    return [c[0] for b in bloques for c in (l.strip()[1:-1].split("|") for l in b.texto.splitlines()) if c[0].strip()]


def test_data_row_in_header_position_on_a_continuation_page_is_a_renglon():
    pagina1 = _tabla(ENCABEZADO, *[[str(n), f"P{n}", "1,00", "", ""] for n in range(1, 4)])
    pagina2 = _sin_encabezado(*[[str(n), f"P{n}", "1,00", "", ""] for n in range(4, 7)])
    bloques = cortar_en_bloques([_pagina(1, pagina1), _pagina(2, pagina2)], _perfil(), max_ofertas_por_bloque=100)

    # Under the limit: one block across the page break, header from page 1.
    assert [(b.renglon_desde, b.renglon_hasta, b.paginas) for b in bloques] == [("1", "6", (1, 2))]
    assert [n.strip() for n in _numeros_en_bloques(bloques)] == [str(n) for n in range(1, 7)]
    assert _fila("4", "P4", "1,00", "", "") in bloques[0].texto
    assert "---" not in bloques[0].texto
    assert _fila(*ENCABEZADO) in bloques[0].contexto and "P4" not in bloques[0].contexto


def test_single_continuation_row_in_header_position_stays_with_its_renglon():
    pagina1 = _tabla(ENCABEZADO, ["1", "A", "1,00", "", ""], ["2", "B parte 1", "1,00", "", ""])
    pagina2 = _sin_encabezado(["", "B parte 2", "", "", ""])
    pagina3 = _sin_encabezado(["3", "C", "1,00", "", ""])
    bloques = cortar_en_bloques(
        [_pagina(1, pagina1), _pagina(2, pagina2), _pagina(3, pagina3)], _perfil(), max_ofertas_por_bloque=1
    )

    assert [(b.renglon_desde, b.renglon_hasta, b.paginas) for b in bloques] == [
        ("1", "1", (1, 1)), ("2", "2", (1, 2)), ("3", "3", (3, 3)),
    ]
    assert bloques[1].texto.splitlines() == [_fila("2", "B parte 1", "1,00", "", ""), _fila("", "B parte 2", "", "", "")]
    assert len({b.contexto for b in bloques}) == 1


def test_repeated_header_with_one_merged_cell_is_still_a_repetition():
    variado = ["Renglon", "Descripcion", "ALFA", "BETA Pedido N° 9-", "GAMMA"]
    pagina1 = _tabla(ENCABEZADO, ["1", "A", "1,00", "", ""])
    pagina2 = _tabla(variado, ["2", "B", "1,00", "", ""])
    pagina3 = _tabla(ENCABEZADO, ["3", "C", "1,00", "", ""])
    bloques = cortar_en_bloques(
        [_pagina(1, pagina1), _pagina(2, pagina2), _pagina(3, pagina3)], _perfil(), max_ofertas_por_bloque=100
    )

    assert [(b.renglon_desde, b.renglon_hasta, b.paginas) for b in bloques] == [("1", "3", (1, 3))]
    assert "Pedido" not in bloques[0].texto and "Pedido" not in bloques[0].contexto


def test_every_renglon_start_of_a_multi_page_document_is_in_exactly_one_block():
    paginas, numero = [], 1
    for pagina in range(1, 7):
        filas = []
        for _ in range(5):
            filas.append([str(numero), f"P{numero}", "1,00", "2,00", ""])
            numero += 1
        filas.append(["", "marca", "ELEA", "", ""])
        texto = _tabla(ENCABEZADO, *filas) if pagina % 2 else _sin_encabezado(*filas)
        paginas.append(_pagina(pagina, texto))
    esperados = [str(n) for n in range(1, numero)]

    for limite in (1, 4, 7, 1000):
        bloques = cortar_en_bloques(paginas, _perfil(), max_ofertas_por_bloque=limite)
        assert [n.strip() for n in _numeros_en_bloques(bloques)] == esperados
        assert bloques[0].renglon_desde == "1" and bloques[-1].renglon_hasta == esperados[-1]
        assert [b.indice for b in bloques] == list(range(len(bloques)))
    assert len(cortar_en_bloques(paginas, _perfil(), max_ofertas_por_bloque=1000)) == 1


def test_excel_sheets_are_never_mixed():
    hoja1 = Fragmento(paginas=None, hoja="Medicamentos", texto="Titulo hoja 1\n" + _tabla_de(2))
    otro = ["Item", "Producto", "ALFA", "BETA", "GAMMA"]
    hoja2 = Fragmento(paginas=None, hoja="Descartables", texto=_tabla(otro, ["1", "Jeringa", "1,00", "", ""]))
    bloques = cortar_en_bloques([hoja1, hoja2], _perfil(), max_ofertas_por_bloque=100)

    assert [(b.hoja, b.renglon_desde, b.renglon_hasta) for b in bloques] == [
        ("Medicamentos", "1", "2"),
        ("Descartables", "1", "1"),
    ]
    assert all(b.paginas is None for b in bloques)
    assert _fila(*ENCABEZADO) in bloques[0].contexto and "Titulo hoja 1" in bloques[0].contexto
    assert _fila(*otro) in bloques[1].contexto and "Titulo hoja 1" not in bloques[1].contexto


def test_text_only_fragments_are_kept():
    portada = _pagina(1, "PORTADA\nLicitacion 12/2026")
    tabla = _pagina(2, _tabla_de(2))
    notas = _pagina(3, "Observaciones: precios con IVA")
    bloques = cortar_en_bloques([portada, tabla, notas], _perfil(), max_ofertas_por_bloque=3)

    assert _renglones(bloques) == [("1", "1"), ("2", "2")]
    assert all("PORTADA" in b.contexto and "Licitacion 12/2026" in b.contexto for b in bloques)
    assert "Observaciones: precios con IVA" in bloques[-1].texto
    assert bloques[-1].paginas == (2, 3)


def test_sheet_without_renglones_becomes_its_own_block():
    hoja1 = Fragmento(paginas=None, hoja="Precios", texto=_tabla_de(1))
    hoja2 = Fragmento(paginas=None, hoja="Notas", texto="Condiciones de pago a 30 dias")
    bloques = cortar_en_bloques([hoja1, hoja2], _perfil())

    assert [(b.hoja, b.renglon_desde) for b in bloques] == [("Precios", "1"), ("Notas", None)]
    assert bloques[1].texto == "Condiciones de pago a 30 dias"
    # Task 2.1: a block without renglones has no parsed keys for the validators.
    assert [b.renglones for b in bloques] == [["1"], None]


def test_every_block_carries_its_parsed_renglon_keys_in_order_as_written():
    """Task 2.1: the validators' input (cobertura), the keys as the parser wrote them."""
    filas = [[f"R{n}", f"Producto {n}", "1,00", "", ""] for n in range(1, 6)]
    filas.insert(1, ["", "continuacion", "", "", ""])
    bloques = cortar_en_bloques([_pagina(1, _tabla(ENCABEZADO, *filas))], _perfil(r"^R\d+"), max_ofertas_por_bloque=2)

    assert [b.renglones for b in bloques] == [["R1", "R2"], ["R3", "R4"], ["R5"]]
    assert [(b.renglones[0], b.renglones[-1]) for b in bloques] == _renglones(bloques)


def test_indices_are_sequential():
    bloques = cortar_en_bloques([_pagina(1, _tabla_de(7))], _perfil(), max_ofertas_por_bloque=3)

    assert [b.indice for b in bloques] == list(range(len(bloques))) == list(range(7))


def test_numbering_restarting_by_section_is_kept_as_written():
    seccion1 = "Seccion A\n" + _tabla_de(2)
    seccion2 = "Seccion B\n" + _tabla_de(2)
    bloques = cortar_en_bloques([_pagina(1, seccion1), _pagina(2, seccion2)], _perfil(), max_ofertas_por_bloque=6)

    assert _renglones(bloques) == [("1", "2"), ("1", "2")]
    # Text between sections stays with the preceding renglon.
    assert "Seccion B" in bloques[0].texto


# ---------------------------------------------------------------------------
# Labeled renglon rows of one cell (task 1.24, COMPARA CP 30-26)
# ---------------------------------------------------------------------------

_ITEM = r"Item: - (\d+) -"


def _encabezado_de_pagina(numero: int) -> str:
    """The page header tables of CP 30-26: municipal title and the column header, no rows."""
    titulo = _tabla(["Municipalidad de Chascomus", "", f"Hoja: {numero} de 3 Fecha: 21/05/2026"],
                    ["Tipo Concurso de precios", "N°/Año 30/2026", "Hora 09:30"])
    columnas = _tabla(["Alt", "Proveedor", "Detalle", "U.Medida", "Cantidad", "Precio", "Costo Total", "E.T."])
    return titulo + "\n\n" + columnas + "\n\n"


def _item(numero: int) -> str:
    return f"Item: - {numero} - AGUJA {numero} PRESENTACION POR UNIDAD Cantidad: 3,500.000 - Costo Estimado: 55.755,00"


def _oferta(codigo: int, proveedor: str, precio: str) -> str:
    return f"{codigo} {proveedor} AGUJA UNIDAD 3,500.000 {precio} 54.460,00 C. QUIRURGICO--CORONET"


def _documento_de_items() -> list[Fragmento]:
    """Three pages as pdfplumber reads CP 30-26: every table has one column; the renglon row
    lands in the markdown header position, alone (item 1) or after the last provider of the
    previous renglon merged into the same cell (item 2), or among the rows (item 3)."""
    pagina1 = _encabezado_de_pagina(1) + _tabla([_item(1)], [_oferta(4853, "SEISEME SA", "15,56000")])
    pagina2 = _encabezado_de_pagina(2) + _tabla(
        [_oferta(3277, "NUEVA ERA ROSARIO SRL", "16,00000") + " " + _item(2)],
        [_oferta(3017, "DROGUERIA CUENCA SRL", "14,80000")],
        [_item(3)],
        [_oferta(4031, "PROPATO HNOS SAIC", "16,20000")],
    )
    pagina3 = _encabezado_de_pagina(3) + _tabla([_oferta(2982, "PROVIMED LA PLATA SRL", "18,00000")])
    return [_pagina(1, pagina1), _pagina(2, pagina2), _pagina(3, pagina3)]


def test_labeled_pattern_opens_renglones_in_single_cell_rows_keyed_by_item_number():
    bloques = cortar_en_bloques(_documento_de_items(), _perfil(_ITEM, layout="proveedores_en_filas"),
                                max_ofertas_por_bloque=1)

    assert [(b.renglon_desde, b.renglon_hasta, b.paginas) for b in bloques] == [
        ("1", "1", (1, 2)), ("2", "2", (2, 2)), ("3", "3", (2, 3)),
    ]
    # The provider merged before "Item: - 2 -" is the last offer of renglon 1.
    assert "SEISEME SA" in bloques[0].texto and "NUEVA ERA ROSARIO SRL" in bloques[0].texto
    assert "Item: - 2 -" not in bloques[0].texto
    assert bloques[1].texto.splitlines()[0] == _fila(_item(2))
    assert "DROGUERIA CUENCA SRL" in bloques[1].texto and "PROPATO" not in bloques[1].texto
    assert "PROPATO HNOS SAIC" in bloques[2].texto and "PROVIMED LA PLATA SRL" in bloques[2].texto


def test_block_of_labeled_renglones_splits_again_by_item_number():
    perfil = _perfil(_ITEM, layout="proveedores_en_filas")
    bloque = _bloque_de(*_documento_de_items(), perfil=perfil)

    assert _renglones([bloque]) == [("1", "3")]
    assert _renglones(dividir_bloque(bloque, perfil)) == [("1", "1"), ("2", "3")]


def test_unlabeled_pattern_never_opens_a_renglon_inside_a_cell():
    # "^\d+$" and "\d+" only match a cell from its start: a number inside a one-cell row
    # (a page title, a merged description) is not a renglon.
    pagina1 = _tabla(ENCABEZADO, ["1", "A", "1,00", "", ""])
    pagina2 = _tabla(["Hoja 2 de 3"], ["Paracetamol 500 mg 20 comprimidos"]) + "\n\n" + _tabla(ENCABEZADO, ["2", "B", "1,00", "", ""])
    for patron in (r"^\d+$", r"\d+"):
        bloques = cortar_en_bloques([_pagina(1, pagina1), _pagina(2, pagina2)], _perfil(patron), max_ofertas_por_bloque=1)

        assert _renglones(bloques) == [("1", "1"), ("2", "2")]
        assert "Hoja 2 de 3" in bloques[0].texto and "Paracetamol 500 mg 20 comprimidos" in bloques[0].texto


# ---------------------------------------------------------------------------
# Character cap (task 1.24)
# ---------------------------------------------------------------------------


def _tabla_larga(cantidad: int, largo: int) -> str:
    return _tabla(ENCABEZADO, *[[str(n), f"Producto {n} " + "x" * largo, "1,00", "", ""] for n in range(1, cantidad + 1)])


def test_blocks_close_before_exceeding_the_character_cap():
    bloques = cortar_en_bloques([_pagina(1, _tabla_larga(10, 980))], _perfil(), max_ofertas_por_bloque=10_000,
                                max_caracteres_por_bloque=3_000)

    # Each row is ~1,020 characters: two renglones per block.
    assert _renglones(bloques) == [("1", "2"), ("3", "4"), ("5", "6"), ("7", "8"), ("9", "10")]
    assert all(len(b.texto) <= 3_000 for b in bloques)
    assert [n.strip() for n in _numeros_en_bloques(bloques)] == [str(n) for n in range(1, 11)]


def test_renglon_larger_than_the_character_cap_forms_its_own_block():
    tabla = _tabla(ENCABEZADO, ["1", "A", "1,00", "", ""], ["2", "B " + "x" * 5_000, "1,00", "", ""],
                   ["", "marca " + "y" * 5_000, "", "", ""], ["3", "C", "1,00", "", ""])
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil(), max_ofertas_por_bloque=10_000,
                                max_caracteres_por_bloque=3_000)

    # Renglon 2 is never cut: its two rows stay together in a block over the cap.
    assert _renglones(bloques) == [("1", "1"), ("2", "2"), ("3", "3")]
    assert len(bloques[1].texto) > 3_000 and len(bloques[1].texto.splitlines()) == 2


def test_default_character_cap_is_used_when_not_given():
    tope = modulo_bloques.MAX_CARACTERES_POR_BLOQUE
    bloques = cortar_en_bloques([_pagina(1, _tabla_larga(2 * tope // 1_000, 980))], _perfil(), max_ofertas_por_bloque=10_000)

    assert len(bloques) > 1
    assert all(len(b.texto) <= tope for b in bloques)


@pytest.mark.parametrize("limite", [0, -1])
def test_character_cap_must_be_positive(limite):
    with pytest.raises(ValueError):
        cortar_en_bloques([_pagina(1, _tabla_de(1))], _perfil(), max_caracteres_por_bloque=limite)


def test_no_fragments_gives_no_blocks():
    assert cortar_en_bloques([], _perfil()) == []


@pytest.mark.parametrize("limite", [0, -1])
def test_limit_must_be_positive(limite):
    with pytest.raises(ValueError):
        cortar_en_bloques([_pagina(1, _tabla_de(1))], _perfil(), max_ofertas_por_bloque=limite)


# ---------------------------------------------------------------------------
# Splitting a block on truncation (task 1.10, design 3.5)
# ---------------------------------------------------------------------------


def _bloque_de(*fragmentos: Fragmento, perfil=None):
    bloques = cortar_en_bloques(list(fragmentos), perfil or _perfil(), max_ofertas_por_bloque=10_000)
    assert len(bloques) == 1
    return bloques[0]


def test_split_halves_the_renglones_keeping_contexto_and_provenance():
    bloque = _bloque_de(_pagina(3, "Titulo\n" + _tabla_de(5)))
    bloque = bloque.model_copy(update={"indice": 4})

    mitades = dividir_bloque(bloque, _perfil())

    assert mitades is not None
    primera, segunda = mitades
    assert _renglones(mitades) == [("1", "2"), ("3", "5")]
    assert primera.contexto == segunda.contexto == bloque.contexto
    assert "Titulo" in primera.contexto and "DROGUERIA ALFA" in segunda.contexto
    assert (primera.indice, segunda.indice) == (4, 4)
    assert primera.paginas == segunda.paginas == (3, 3)
    assert primera.texto + "\n" + segunda.texto == bloque.texto
    # Task 2.1: each half carries its own parsed keys, never the whole block's.
    assert bloque.renglones == ["1", "2", "3", "4", "5"]
    assert (primera.renglones, segunda.renglones) == (["1", "2"], ["3", "4", "5"])


def test_split_never_cuts_a_renglon_between_its_rows():
    filas = [
        ["1", "Producto 1", "1,00", "", ""], ["", "marca ELEA", "", "", ""],
        ["2", "Producto 2", "2,00", "", ""], ["", "marca KLONAL", "", "", ""],
    ]
    bloque = _bloque_de(_pagina(1, _tabla(ENCABEZADO, *filas)))

    primera, segunda = dividir_bloque(bloque, _perfil())

    assert "marca ELEA" in primera.texto and "marca ELEA" not in segunda.texto
    assert segunda.texto.startswith(_fila(*filas[2])) and "marca KLONAL" in segunda.texto


def test_split_keeps_the_sheet():
    bloque = _bloque_de(Fragmento(paginas=None, hoja="Precios", texto=_tabla_de(2)))

    primera, segunda = dividir_bloque(bloque, _perfil())

    assert (primera.hoja, segunda.hoja) == ("Precios", "Precios")
    assert (primera.paginas, segunda.paginas) == (None, None)


def test_split_follows_the_profile_pattern():
    filas = [["R1", "Producto 1", "1,00", "", ""], ["R2", "Producto 2", "2,00", "", ""]]
    perfil = _perfil(patron=r"^R\d+$")
    bloque = _bloque_de(_pagina(1, _tabla(ENCABEZADO, *filas)), perfil=perfil)

    mitades = dividir_bloque(bloque, perfil)
    assert _renglones(mitades) == [("R1", "R1"), ("R2", "R2")]
    assert [m.renglones for m in mitades] == [["R1"], ["R2"]]


def test_a_single_renglon_or_a_text_only_block_cannot_be_split():
    un_renglon = _bloque_de(_pagina(1, _tabla(ENCABEZADO, ["1", "A", "1,00", "", ""], ["1", "A", "", "2,00", ""])))
    solo_texto = _bloque_de(Fragmento(paginas=None, hoja="Notas", texto="Condiciones de pago"))

    assert dividir_bloque(un_renglon, _perfil()) is None
    assert dividir_bloque(solo_texto, _perfil()) is None
