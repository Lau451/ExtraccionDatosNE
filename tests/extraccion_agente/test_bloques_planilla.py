"""Spreadsheet headers in the block cut (openspec comparativas-agente-formatos, task 1.30, 34-26).

A sheet read with header=None used to open with pandas' column numbers "| 0 | 1 | ... |" as the
markdown header. With patron_renglon "^\\d+$" that row opened renglon "0", which swallowed the
numbering row, the provider names and the section title: no block but the first saw which
columns were which provider. Now a header made only of 0..n-1, or blank (the parser's new
spreadsheet text), is absent: the rows before the first renglon are the sheet's preamble and go
in the contexto of every block, the provider names row kept whole within the contexto limit.

Fragments and profiles are built directly: no files, no Gemini.
"""

from services.extraccion.comparativas_agente.bloques import (
    MAX_CARACTERES_CONTEXTO,
    cortar_en_bloques,
    dividir_bloque,
)
from services.extraccion.comparativas_agente.modelos import PerfilEstructura
from services.extraccion.parsers import Fragmento

PROVEEDORES = ["DROGUERIA ALFA", "DROGUERIA BETA", "DROGUERIA GAMMA"]
CINCO = "5% (NO ADHIERE LEY COMPRE SANTAFESINO)"
NUMERACION = ["", "", "1", "2", "", "3"]
NOMBRES = ["R", "INSUMOS", "DROGUERIA ALFA", "DROGUERIA BETA", CINCO, "DROGUERIA GAMMA"]
SECCION = ["", "MATERIAL DESCARTABLE", "", "", "", ""]


def _fila(*celdas: str) -> str:
    return "|" + "|".join(f" {c} " if c else " " for c in celdas) + "|"


def _perfil(proveedores=None) -> PerfilEstructura:
    return PerfilEstructura(
        layout="proveedores_en_columnas",
        patron_renglon=r"^\d+$",
        columnas={"renglon": "columna R"},
        ubicacion_marca="no informada",
        ubicacion_proveedor="encabezado de columna",
        proveedores=PROVEEDORES if proveedores is None else proveedores,
        no_cotiza=[],
        encabezados_repetidos=False,
        tablas_partidas_entre_paginas=False,
        numeracion_reinicia_por_seccion=False,
        confianza=0.9,
    )


def _hoja(encabezado: list[str], *filas: list[str], ancho: int = 6) -> Fragmento:
    lineas = [_fila(*encabezado), "|" + "---|" * ancho, *(_fila(*f) for f in filas)]
    return Fragmento(paginas=None, hoja="Hoja1", texto="\n".join(lineas))


def _renglones(cantidad: int) -> list[list[str]]:
    return [[str(n), f"PRODUCTO {n}", "10.5", "11", "11.55", "12"] for n in range(1, cantidad + 1)]


def _numerada(cantidad: int) -> Fragmento:
    """The text stored before task 1.30: pandas' 0..n-1 header over the sheet's rows."""
    return _hoja([str(i) for i in range(6)], NUMERACION, NOMBRES, SECCION, *_renglones(cantidad))


def _en_blanco(cantidad: int) -> Fragmento:
    """The parser's spreadsheet text since task 1.30: a blank header over the sheet's rows."""
    return _hoja([""] * 6, NUMERACION, NOMBRES, SECCION, *_renglones(cantidad))


def test_numbered_header_never_opens_renglon_zero():
    bloques = cortar_en_bloques([_numerada(6)], _perfil(), max_ofertas_por_bloque=6)

    assert [(b.renglon_desde, b.renglon_hasta) for b in bloques] == [("1", "2"), ("3", "4"), ("5", "6")]
    assert all("| 0 | 1 |" not in b.texto and "| 0 | 1 |" not in b.contexto for b in bloques)


def test_rows_before_the_first_renglon_are_in_the_contexto_of_every_block():
    bloques = cortar_en_bloques([_numerada(6)], _perfil(), max_ofertas_por_bloque=6)

    assert len(bloques) == 3
    assert len({b.contexto for b in bloques}) == 1
    for bloque in bloques:
        assert _fila(*NOMBRES) in bloque.contexto
        assert _fila(*NUMERACION) in bloque.contexto
        assert _fila(*SECCION) in bloque.contexto
    # Also in the first block's texto (task 1.30, verifier B1), only there.
    assert bloques[0].texto.splitlines()[:4] == [
        _fila(*NUMERACION), _fila(*NOMBRES), _fila(*SECCION), _fila(*_renglones(1)[0]),
    ]
    assert all(_fila(*NOMBRES) not in b.texto for b in bloques[1:])


def test_blank_header_is_absent_like_the_numbered_one():
    numerada = cortar_en_bloques([_numerada(6)], _perfil(), max_ofertas_por_bloque=6)
    en_blanco = cortar_en_bloques([_en_blanco(6)], _perfil(), max_ofertas_por_bloque=6)

    assert [(b.renglon_desde, b.renglon_hasta, b.texto, b.contexto) for b in en_blanco] == [
        (b.renglon_desde, b.renglon_hasta, b.texto, b.contexto) for b in numerada
    ]
    assert all(_fila(*[""] * 6) not in b.texto + b.contexto for b in en_blanco)


def test_a_numbered_first_row_that_is_not_0_to_n_stays_data():
    """Only exactly 0..n-1 is pandas' header: '1 | 2 | 3' is the document's own first row."""
    fragmento = _hoja(["1", "PRODUCTO 1", "10.5"], ["2", "PRODUCTO 2", "11"], ancho=3)

    bloques = cortar_en_bloques([fragmento], _perfil(), max_ofertas_por_bloque=1)

    assert [(b.renglon_desde, b.renglon_hasta) for b in bloques] == [("1", "1"), ("2", "2")]


def test_long_preamble_keeps_the_provider_names_row_whole_within_the_limit():
    """34-26: each header row is ~950 characters. When the preamble does not fit, the row naming
    the providers is kept whole; numbering and title rows go first."""
    proveedores = [f"DROGUERIA NUMERO {n} DE LA PROVINCIA DE SANTA FE" for n in range(40)]
    ancho = len(proveedores) + 2
    nombres = ["R", "INSUMOS", *proveedores]
    titulos = [[f"TITULO {k} " + "x" * 900] + [""] * (ancho - 1) for k in range(3)]
    numeracion = ["", "", *[str(n) for n in range(1, len(proveedores) + 1)]]
    filas = [[str(n), f"PRODUCTO {n}", *["1.5"] * len(proveedores)] for n in (1, 2, 3)]
    fragmento = _hoja([str(i) for i in range(ancho)], *titulos, numeracion, nombres, *filas, ancho=ancho)

    bloques = cortar_en_bloques([fragmento], _perfil(proveedores), max_ofertas_por_bloque=40)

    assert len(_fila(*nombres)) > 1_900
    assert len(bloques) == 3
    for bloque in bloques:
        assert len(bloque.contexto) <= MAX_CARACTERES_CONTEXTO
        assert _fila(*nombres) in bloque.contexto
    assert _fila(*titulos[0]) not in bloques[0].contexto or _fila(*titulos[2]) not in bloques[0].contexto


def test_long_preamble_without_provider_names_is_cut_as_before():
    """A preamble that names no provider keeps the head-and-tail cut (PDF titles)."""
    titulo = "\n".join(f"Linea de titulo {n} " + "x" * 80 for n in range(200))
    fragmento = Fragmento(paginas=(1, 1), hoja=None, texto=titulo + "\n" + "\n".join([
        _fila("Renglon", "Descripcion", "ALFA"), "|---|---|---|", _fila("1", "A", "1,00"),
    ]))

    contexto = cortar_en_bloques([fragmento], _perfil())[0].contexto

    assert len(contexto) <= MAX_CARACTERES_CONTEXTO
    assert contexto.startswith("Linea de titulo 0 ")
    assert "\n[...]\n" in contexto
    assert "Linea de titulo 199 " in contexto
    assert "Linea de titulo" not in cortar_en_bloques([fragmento], _perfil())[0].texto


def test_sheet_preamble_that_does_not_fit_in_contexto_also_opens_the_first_block():
    """No row of a sheet is lost: before task 1.30 renglon "0" kept every row before the first
    renglon in texto (11-26 with a pattern that only matches late in the sheet)."""
    previas = [["", f"Proveedor {n}", f"PRECIO {n}" + "x" * 60, "", "", ""] for n in range(80)]
    fragmento = _hoja([""] * 6, *previas, *_renglones(4))

    bloques = cortar_en_bloques([fragmento], _perfil(), max_ofertas_por_bloque=6)

    assert [(b.renglon_desde, b.renglon_hasta) for b in bloques] == [("1", "2"), ("3", "4")]
    assert bloques[0].texto.splitlines()[:80] == [_fila(*f) for f in previas]
    assert bloques[0].texto.splitlines()[80] == _fila(*_renglones(1)[0])
    assert all(_fila(*previas[0]) not in b.texto for b in bloques[1:])
    assert all(len(b.contexto) <= MAX_CARACTERES_CONTEXTO for b in bloques)
    mitades = dividir_bloque(bloques[0], _perfil())
    assert mitades is not None and mitades[0].texto.splitlines()[0] == _fila(*previas[0])


def test_split_of_a_spreadsheet_block_keeps_the_preamble_in_contexto():
    bloque = cortar_en_bloques([_en_blanco(4)], _perfil())[0]

    mitades = dividir_bloque(bloque, _perfil())

    assert mitades is not None
    assert [(m.renglon_desde, m.renglon_hasta) for m in mitades] == [("1", "2"), ("3", "4")]
    assert all(_fila(*NOMBRES) in m.contexto for m in mitades)


def test_sheet_preamble_that_fits_also_opens_the_first_block_texto():
    """The rows before the first renglon of a sheet are always in the first block's texto (HEAD
    kept them inside renglon "0"; a pattern that opens late must not lose offers), and they are
    still repeated in the contexto of every block."""
    bloques = cortar_en_bloques([_en_blanco(6)], _perfil(), max_ofertas_por_bloque=6)

    assert [(b.renglon_desde, b.renglon_hasta) for b in bloques] == [("1", "2"), ("3", "4"), ("5", "6")]
    assert bloques[0].texto.splitlines()[:4] == [
        _fila(*NUMERACION), _fila(*NOMBRES), _fila(*SECCION), _fila(*_renglones(1)[0]),
    ]
    assert all(_fila(*NOMBRES) not in b.texto for b in bloques[1:])
    assert all(_fila(*NOMBRES) in b.contexto for b in bloques)


def test_numbered_header_of_a_pdf_page_stays_as_at_head():
    """The absent-header rule is for sheets only: a PDF table whose header row is '0 | 1' keeps it."""
    fragmento = Fragmento(paginas=(1, 1), hoja=None, texto="| 0 | 1 |\n|---|---|\n| 5 | x |")

    bloques = cortar_en_bloques([fragmento], _perfil())

    assert any("| 0 | 1 |" in b.texto for b in bloques)
    assert [(b.renglon_desde, b.renglon_hasta) for b in bloques] == [("0", "5")]


def test_blank_header_of_a_pdf_page_stays_as_at_head():
    fragmento = Fragmento(paginas=(1, 1), hoja=None, texto="| | |\n|---|---|\n| 5 | x |")

    bloques = cortar_en_bloques([fragmento], _perfil())

    # As observed at HEAD: the blank row is read as data before the first renglon (preamble).
    assert [(b.renglon_desde, b.texto) for b in bloques] == [("5", "| 5 | x |")]
    assert bloques[0].contexto.startswith("| | |\n\nProveedores: ")


def test_contexto_of_a_sheet_is_built_once_for_all_its_blocks(monkeypatch):
    """The preamble cut (quadratic when it keeps lines by priority) runs once per sheet and header."""
    from services.extraccion.comparativas_agente import bloques as modulo

    llamadas = []
    original = modulo._contexto
    monkeypatch.setattr(modulo, "_contexto", lambda *a: llamadas.append(a) or original(*a))

    bloques = cortar_en_bloques([_en_blanco(6)], _perfil(), max_ofertas_por_bloque=6)

    assert len(bloques) == 3
    assert len(llamadas) == 1


# --- Native review findings R3-002 / R4-001: the priority cut was quadratic in preamble lines. ---

def _por_prioridad_de_referencia(lineas, disponible, claves):
    """The original quadratic algorithm, kept here as the specification of the result."""
    from services.extraccion.comparativas_agente.bloques import _prioridad

    def unir(elegidas):
        partes = []
        for i, linea in enumerate(lineas):
            if i in elegidas:
                partes.append(linea)
            elif not partes or partes[-1] != "[...]":
                partes.append("[...]")
        return "\n".join(partes)

    elegidas = set()
    for i in sorted(range(len(lineas)), key=lambda i: (_prioridad(lineas[i], claves), i)):
        if len(unir(elegidas | {i})) <= disponible:
            elegidas.add(i)
    return unir(elegidas)


def test_priority_cut_gives_the_same_text_as_the_original_algorithm():
    import random

    from services.extraccion.comparativas_agente.bloques import _por_prioridad

    claves = ["drogueria alfa", "drogueria beta"]
    azar = random.Random(130)
    candidatas = [_fila("DROGUERIA ALFA", "DROGUERIA BETA"), _fila("R", "INSUMOS", "CANT"),
                  _fila("", "1", "2"), "MATERIAL DESCARTABLE", _fila("ALGO", "12,50", "3")]
    for _ in range(300):
        lineas = [azar.choice(candidatas) + "x" * azar.randrange(0, 40) for _ in range(azar.randrange(0, 25))]
        disponible = azar.randrange(0, 400)
        assert _por_prioridad(lineas, disponible, claves) == _por_prioridad_de_referencia(lineas, disponible, claves)


def test_priority_cut_of_a_long_preamble_is_fast():
    import time

    from services.extraccion.comparativas_agente.bloques import _por_prioridad

    lineas = [_fila(f"FILA {i}", "texto", "mas texto") for i in range(8000)]
    lineas[4000] = _fila("R", "DROGUERIA ALFA", "DROGUERIA BETA")
    inicio = time.perf_counter()
    texto = _por_prioridad(lineas, MAX_CARACTERES_CONTEXTO, ["drogueria alfa", "drogueria beta"])
    assert time.perf_counter() - inicio < 0.5  # the quadratic version took ~4 s on 8000 lines
    assert lineas[4000] in texto and len(texto) <= MAX_CARACTERES_CONTEXTO
