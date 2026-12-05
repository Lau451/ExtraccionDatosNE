"""Renglon column of a table (task 1.33g; user decision: "Un número que se repite en la columna
no es renglón"): a column whose values matching patron_renglon repeat is not the renglon column,
counted over the tables of the document with the same header; a table where no column qualifies
opens no renglones. A table's first column is never excluded (second verification; user decision:
"La primera columna como antes; tu regla en las demás").

Fragments and profiles are built directly: no files, no Gemini.
"""

from services.extraccion.comparativas_agente.bloques import cortar_en_bloques
from services.extraccion.comparativas_agente.modelos import PerfilEstructura
from services.extraccion.parsers import Fragmento

SUBTABLA = ["Proveedor", "Precio Unitario", "Valor Total", "Marca", "Embalaje", "Comentario", "Estado"]


def _fila(*celdas: str) -> str:
    return "| " + " | ".join(celdas) + " |"


def _tabla(encabezado: list[str], *filas: list[str]) -> str:
    lineas = [_fila(*encabezado), _fila(*["---"] * len(encabezado))]
    return "\n".join(lineas + [_fila(*f) for f in filas])


def _perfil(layout: str = "proveedores_en_filas") -> PerfilEstructura:
    return PerfilEstructura(
        layout=layout,
        patron_renglon=r"^\d+$",
        columnas={"renglon": "columna Renglon"},
        ubicacion_marca="columna Marca",
        ubicacion_proveedor="columna Proveedor",
        proveedores=[],
        no_cotiza=[],
        encabezados_repetidos=True,
        tablas_partidas_entre_paginas=True,
        numeracion_reinicia_por_seccion=False,
        confianza=0.9,
    )


def _pagina(numero: int, texto: str) -> Fragmento:
    return Fragmento(paginas=(numero, numero), hoja=None, texto=texto)


def _renglones(bloques) -> list[tuple[str, str]]:
    return [(b.renglon_desde, b.renglon_hasta) for b in bloques]


def _item(numero: int, descripcion: str) -> str:
    """A Bionexo item table: the renglon row lands in the markdown header position."""
    return _tabla([str(numero), f"{descripcion} Código: 10{numero}"], ["", "Cantidad: 120 Unidades"])


def _oferta(proveedor: str, precio: str, embalaje: str) -> list[str]:
    return [proveedor, f"$ {precio}", "$ 1.000,0000", "PORTA", embalaje, "-", "-"]


def _documento_bionexo() -> list[Fragmento]:
    """Items 4, 5 and 6, each followed by its offers sub-table; Embalaje holds "12" and "1"
    repeated across rows and sub-tables, and item 6's sub-table has one row with "12"."""
    pagina1 = "\n\n".join([
        _item(4, "ALCOHOL IODADO x lt"),
        _tabla(SUBTABLA, _oferta("Drogueria Biofar S.A", "20.460,0000", "x1")),
        _item(5, "ALCOHOL PURO 70% x lt"),
        _tabla(
            SUBTABLA,
            _oferta("Euro Swiss S. A.", "1.916,0000", "12"),
            _oferta("Drogueria Biomedic S.R.L", "2.785,3900", "1"),
            _oferta("Drogueria Dem S.R.L.", "2.299,0000", "12"),
            _oferta("Glamamed S.A.", "3.233,0000", "1"),
        ),
    ])
    pagina2 = "\n\n".join([
        _item(6, "ALCOHOL PURO 96% x lt"),
        _tabla(SUBTABLA, _oferta("Drogueria Comarsa S.A.", "2.407,9100", "12")),
    ])
    return [_pagina(1, pagina1), _pagina(2, pagina2)]


def test_repeated_numbers_of_another_column_never_open_renglones():
    bloques = cortar_en_bloques(_documento_bionexo(), _perfil(), max_ofertas_por_bloque=1)

    assert _renglones(bloques) == [("4", "4"), ("5", "5"), ("6", "6")]
    textos = [b.texto for b in bloques]
    assert "Drogueria Biofar S.A" in textos[0]
    for proveedor in ("Euro Swiss S. A.", "Drogueria Biomedic S.R.L", "Drogueria Dem S.R.L.", "Glamamed S.A."):
        assert proveedor in textos[1]
    # The one-row sub-table with Embalaje "12" does not open a renglon either.
    assert "Drogueria Comarsa S.A." in textos[2]
    # Every block starts at its item row: no offer rows before it.
    for numero, texto in zip(("4", "5", "6"), textos):
        assert texto.splitlines()[0].startswith(f"| {numero} | ")


def test_repeated_numbers_keep_offers_with_their_renglon_under_default_limits():
    bloques = cortar_en_bloques(_documento_bionexo(), _perfil())

    assert _renglones(bloques) == [("4", "6")]
    assert bloques[0].texto.splitlines()[0].startswith("| 4 | ")


def test_table_without_a_qualifying_column_opens_no_renglones():
    tabla = _tabla(["Descripcion", "Cantidad", "Precio"], ["Gasa", "1", "10,00"], ["Venda", "2", "5,00"],
                   ["Algodon", "1", "3,00"])
    bloques = cortar_en_bloques([_pagina(1, "Titulo\n" + tabla)], _perfil())

    assert len(bloques) == 1
    assert bloques[0].renglon_desde is None
    assert "Algodon" in bloques[0].texto


def test_a_repeated_column_on_the_left_is_skipped_for_the_unique_one():
    tabla = _tabla(["Codigo", "Cant", "Renglon", "Descripcion", "ALFA"], ["A-7", "1", "10", "Gasa", "10,00"],
                   ["B-3", "2", "11", "Venda", "5,00"], ["C-1", "1", "12", "Algodon", "3,00"])
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil("proveedores_en_columnas"), max_ofertas_por_bloque=1)

    assert _renglones(bloques) == [("10", "10"), ("11", "11"), ("12", "12")]


# ---------------------------------------------------------------------------
# Previous behavior
# ---------------------------------------------------------------------------


def test_unique_renglon_numbers_in_the_first_column_cut_as_before():
    encabezado = ["Renglon", "Descripcion", "ALFA", "BETA"]
    pagina1 = _tabla(encabezado, ["1", "Paracetamol", "10,00", "11,00"], ["", "500 mg", "", ""],
                     ["2", "Ibuprofeno", "5,00", ""])
    pagina2 = _tabla(encabezado, ["3", "Amoxicilina", "", "7,00"])
    bloques = cortar_en_bloques([_pagina(1, pagina1), _pagina(2, pagina2)], _perfil("proveedores_en_columnas"),
                                max_ofertas_por_bloque=2)

    assert _renglones(bloques) == [("1", "1"), ("2", "3")]
    assert "500 mg" in bloques[0].texto
    assert bloques[1].paginas == (1, 2)


def test_provider_rows_repeating_their_renglon_number_are_still_one_renglon():
    tabla = _tabla(["Renglon", "Proveedor", "Precio"], ["1", "ALFA", "10,00"], ["1", "BETA", "11,00"],
                   ["2", "ALFA", "5,00"], ["2", "GAMMA", "6,00"])
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil(), max_ofertas_por_bloque=2)

    assert _renglones(bloques) == [("1", "1"), ("2", "2")]
    assert "BETA" in bloques[0].texto and "GAMMA" in bloques[1].texto


def test_unique_renglon_column_that_is_not_the_first_still_cuts():
    tabla = _tabla(["Codigo", "Renglon", "Descripcion", "ALFA"], ["A-7", "1", "Gasa", "10,00"],
                   ["B-3", "2", "Venda", "5,00"])
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil("proveedores_en_columnas"), max_ofertas_por_bloque=1)

    assert _renglones(bloques) == [("1", "1"), ("2", "2")]


# ---------------------------------------------------------------------------
# Numbering restarting in order, headerless tables (task 1.33g, independent verification)
# ---------------------------------------------------------------------------


def test_numbering_restarting_in_order_inside_one_table_still_opens_renglones():
    tabla = _tabla(["Renglon", "Descripcion", "Precio"], ["1", "Gasa", "10,00"], ["2", "Venda", "5,00"],
                   ["SECCION B", "", ""], ["1", "Algodon", "3,00"], ["2", "Cinta", "4,00"])
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil(), max_ofertas_por_bloque=1)

    assert _renglones(bloques) == [("1", "1"), ("2", "2"), ("1", "1"), ("2", "2")]
    assert "Algodon" in bloques[2].texto and "Cinta" in bloques[3].texto


def test_numbering_restarting_after_three_still_opens_renglones():
    tabla = _tabla(["Renglon", "Descripcion", "Precio"], ["1", "Gasa", "10,00"], ["2", "Venda", "5,00"],
                   ["3", "Pinza", "8,00"], ["1", "Algodon", "3,00"], ["2", "Cinta", "4,00"])
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil(), max_ofertas_por_bloque=1)

    assert _renglones(bloques) == [("1", "1"), ("2", "2"), ("3", "3"), ("1", "1"), ("2", "2")]


def test_numbers_that_do_not_restart_in_order_are_still_repeated():
    for valores in (("12", "1", "12"), ("1", "12", "1")):
        tabla = _tabla(["Descripcion", "Embalaje", "Precio"],
                       *[[f"Producto {i}", v, "1,00"] for i, v in enumerate(valores)])
        bloques = cortar_en_bloques([_pagina(1, "Titulo\n" + tabla)], _perfil())

        assert len(bloques) == 1, valores
        assert bloques[0].renglon_desde is None, valores
        assert "Producto 2" in bloques[0].texto


def test_headerless_tables_do_not_share_the_repeated_column():
    encabezado = ["Renglon", "Descripcion", "ALFA"]
    pagina1 = _tabla(encabezado, ["1", "Paracetamol", "10,00"], ["2", "Ibuprofeno", "5,00"])
    continuacion = "\n".join([_fila("3", "Amoxicilina", "7,00"), _fila("4", "Cefalexina", "8,00")])
    anexo = "\n".join([_fila("1", "Nota uno", "x"), _fila("2", "Nota dos", "y"), _fila("1", "Nota tres", "z")])
    pagina2 = continuacion + "\n\nANEXO I\n\n" + anexo
    bloques = cortar_en_bloques([_pagina(1, pagina1), _pagina(2, pagina2)], _perfil("proveedores_en_columnas"),
                                max_ofertas_por_bloque=1)

    renglones = _renglones(bloques)
    assert ("3", "3") in renglones and ("4", "4") in renglones
    textos = {b.renglon_desde: b.texto for b in bloques}
    assert "Amoxicilina" in textos["3"] and "Cefalexina" in textos["4"]


# ---------------------------------------------------------------------------
# First column as before 1.33g (second independent verification; user decision: "La primera
# columna como antes; tu regla en las demás")
# ---------------------------------------------------------------------------


def test_split_table_restarting_numbering_on_a_later_page_keeps_its_renglones():
    encabezado = ["Renglon", "Descripcion", "ALFA"]
    pagina1 = _tabla(encabezado, *[[str(n), f"Producto {n}", "1,00"] for n in range(1, 9)])
    pagina2 = _tabla(
        encabezado,
        ["9", "Producto 9", "1,00"],
        ["10", "Producto 10", "1,00"],
        ["SECCION B", "", ""],
        *[[str(n), f"Seccion B {n}", "2,00"] for n in range(1, 11)],
    )
    bloques = cortar_en_bloques([_pagina(1, pagina1), _pagina(2, pagina2)], _perfil("proveedores_en_columnas"),
                                max_ofertas_por_bloque=1)

    esperados = [(str(n), str(n)) for n in range(1, 11)] * 2
    assert _renglones(bloques) == esperados
    assert "Seccion B 10" in bloques[-1].texto


def test_summary_with_the_same_header_does_not_erase_the_main_table():
    encabezado = ["Renglon", "Descripcion", "ALFA"]
    principal = _tabla(encabezado, ["1", "Gasa", "10,00"], ["2", "Venda", "5,00"], ["3", "Algodon", "3,00"])
    resumen = _tabla(encabezado, ["1", "Total A", "10,00"], ["3", "Total B", "3,00"], ["1", "Total C", "1,00"])
    bloques = cortar_en_bloques([_pagina(1, principal), _pagina(2, "RESUMEN\n\n" + resumen)],
                                _perfil("proveedores_en_columnas"), max_ofertas_por_bloque=1)

    renglones = _renglones(bloques)
    assert renglones[:3] == [("1", "1"), ("2", "2"), ("3", "3")]
    assert "Gasa" in bloques[0].texto and "Algodon" in bloques[2].texto


def test_repeated_numbers_in_the_first_column_cut_as_before():
    tabla = _tabla(["Renglon", "Descripcion", "Precio"], ["1", "Gasa", "10,00"], ["2", "Venda", "5,00"],
                   ["1", "Algodon", "3,00"])
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil(), max_ofertas_por_bloque=1)

    assert _renglones(bloques) == [("1", "1"), ("2", "2"), ("1", "1")]


# ---------------------------------------------------------------------------
# A leftmost column that is not the renglon column (S1 of odd/tasks/comparativas-parser-columna-co3.md:
# COMP 93-458-011 JUNIO 2 Y N.D. URG, COMPARATIVA 066-2026 MED)
# ---------------------------------------------------------------------------

TITULOS = ["", "R", "CANT", "DETALLE", "ALFA"]


def _hoja(*filas: list[str], hoja: str = "Comparativa") -> Fragmento:
    """A sheet as the parser writes it since task 1.30: a blank header over the sheet's rows."""
    return Fragmento(paginas=None, hoja=hoja, texto=_tabla([""] * len(filas[0]), *filas))


def _claves(bloques) -> list[str]:
    return [clave for b in bloques for clave in b.renglones]


def _primera_fila(bloque) -> list[str]:
    """Cells of the block's first row that opens a renglon (after a sheet's preamble)."""
    for linea in bloque.texto.splitlines():
        celdas = [c.strip() for c in linea.strip()[1:-1].split("|")]
        if len(celdas) > 1 and celdas[1] == bloque.renglon_desde:
            return celdas
    raise AssertionError(f"no row opens {bloque.renglon_desde!r} in {bloque.texto!r}")


def _paginas_93_458(con_titulos: bool = True) -> list[Fragmento]:
    """Excel row numbers merged per page in the leftmost column ("3 4 5 6 7 8 9 10" on the first
    row of a page, then a lone "16", "21"), the real renglon in column R."""
    titulo = ["", "", "", "COTIZACION", ""]
    filas1 = [
        *([TITULOS] if con_titulos else []),
        ["3 4 5 6 7 8 9 10", "1", "750", "AMITRIPTILINA 25 MG", "$ 61,000"],
        ["", "2", "500", "AMLODIPINA 5 MG", "$ 47,000"],
        ["", "3", "30", "ATENOLOL 25 MG", "$ 143,000"],
    ]
    filas2 = [
        *([TITULOS] if con_titulos else []),
        ["16", "14", "90", "CLOMIPRAMINA 75 MG", ""],
        ["17 18 19 20", "15", "0", "CLORPROMAZINA 25 MG", "76*"],
        ["", "16", "0", "CLOTIAPINA 40 MG", "$ 2.385,000"],
        ["21", "17", "50", "DOMPERIDONA 10 MG", "$ 4.120,000"],
    ]
    return [_pagina(1, _tabla(titulo, *filas1)), _pagina(2, "\n".join(_fila(*f) for f in filas2))]


def test_excel_row_numbers_merged_per_page_never_open_renglones():
    bloques = cortar_en_bloques(_paginas_93_458(), _perfil("proveedores_en_columnas"), max_ofertas_por_bloque=1)

    assert _claves(bloques) == ["1", "2", "3", "14", "15", "16", "17"]
    detalles = {b.renglon_desde: _primera_fila(b)[3] for b in bloques}
    assert detalles == {
        "1": "AMITRIPTILINA 25 MG", "2": "AMLODIPINA 5 MG", "3": "ATENOLOL 25 MG", "14": "CLOMIPRAMINA 75 MG",
        "15": "CLORPROMAZINA 25 MG", "16": "CLOTIAPINA 40 MG", "17": "DOMPERIDONA 10 MG",
    }
    textos = {b.renglon_desde: b.texto for b in bloques}
    assert "CLOMIPRAMINA" not in textos["3"] and "DOMPERIDONA" not in textos["16"]


def test_cells_with_several_numbers_skip_the_column_without_a_titles_row():
    bloques = cortar_en_bloques(_paginas_93_458(con_titulos=False), _perfil("proveedores_en_columnas"),
                                max_ofertas_por_bloque=1)

    assert _claves(bloques) == ["1", "2", "3", "14", "15", "16", "17"]
    assert _primera_fila(bloques[-1])[3] == "DOMPERIDONA 10 MG"


def _filas_066(con_titulos: bool = True) -> list[list[str]]:
    """Sheet row numbers 3..8 in the leftmost column next to the real R column 1..6, brand second
    lines in between."""
    filas = [["", "", "", "CD N: 066-2026", ""], *([TITULOS] if con_titulos else [])]
    for renglon in range(1, 7):
        filas.append([str(renglon + 2), str(renglon), "60", f"PRODUCTO {renglon}", f"{renglon}00"])
        filas.append(["", "", "", "", f"/MARCA {renglon}"])
    return filas


def test_sheet_row_numbers_next_to_the_r_column_never_open_renglones():
    bloques = cortar_en_bloques([_hoja(*_filas_066())], _perfil("proveedores_en_columnas"), max_ofertas_por_bloque=1)

    assert _claves(bloques) == ["1", "2", "3", "4", "5", "6"]
    for bloque in bloques:
        assert _primera_fila(bloque)[3] == f"PRODUCTO {bloque.renglon_desde}"
        assert f"/MARCA {bloque.renglon_desde}" in bloque.texto


def test_numbering_shifted_by_a_constant_skips_the_column_without_a_titles_row():
    bloques = cortar_en_bloques([_hoja(*_filas_066(con_titulos=False))], _perfil("proveedores_en_columnas"),
                                max_ofertas_por_bloque=1)

    assert _claves(bloques) == ["1", "2", "3", "4", "5", "6"]
    assert _primera_fila(bloques[2])[3] == "PRODUCTO 3"


def test_a_leftmost_column_of_zeros_never_opens_renglones():
    tabla = _tabla(["", "Renglon", "Descripcion", "ALFA"], ["0", "1", "Gasa", "10,00"], ["0", "2", "Venda", "5,00"],
                   ["0", "3", "Algodon", "3,00"])
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil("proveedores_en_columnas"), max_ofertas_por_bloque=1)

    assert _claves(bloques) == ["1", "2", "3"]
    assert [_primera_fila(b)[2] for b in bloques] == ["Gasa", "Venda", "Algodon"]


def test_a_leftmost_product_code_column_never_opens_renglones():
    tabla = _tabla(["Codigo", "N°", "Descripcion", "ALFA"], ["206001", "1", "Gasa", "10,00"],
                   ["206003", "2", "Venda", "5,00"], ["99001", "3", "Algodon", "3,00"])
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil("proveedores_en_columnas"), max_ofertas_por_bloque=1)

    assert _claves(bloques) == ["1", "2", "3"]
    assert [_primera_fila(b)[2] for b in bloques] == ["Gasa", "Venda", "Algodon"]


def test_the_profile_renglon_column_label_names_the_column():
    perfil = _perfil("proveedores_en_columnas").model_copy(update={"columnas": {"renglon": "Encabezado 'Ref' en fila 3"}})
    tabla = _tabla(["Codigo", "Ref", "Descripcion", "ALFA"], ["5001", "1", "Gasa", "10,00"],
                   ["5002", "2", "Venda", "5,00"])
    bloques = cortar_en_bloques([_pagina(1, tabla)], perfil, max_ofertas_por_bloque=1)

    assert _claves(bloques) == ["1", "2"]


def test_a_repeated_first_column_gives_way_to_a_column_that_qualifies():
    tabla = _tabla(["Grupo", "Descripcion", "Orden", "ALFA"], ["1", "Gasa", "7", "10,00"], ["2", "Venda", "8", "5,00"],
                   ["1", "Algodon", "9", "3,00"])
    bloques = cortar_en_bloques([_pagina(1, tabla)], _perfil("proveedores_en_columnas"), max_ofertas_por_bloque=1)

    assert _claves(bloques) == ["7", "8", "9"]
