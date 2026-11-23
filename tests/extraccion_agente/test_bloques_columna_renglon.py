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
