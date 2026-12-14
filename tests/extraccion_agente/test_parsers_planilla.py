"""Spreadsheet text for the agent (openspec comparativas-agente-formatos, task 1.30, 34-26).

`parse_document_fragmentos` writes each sheet without pandas' fake header `| 0 | 1 | ... |` (a
blank header row stays, so the text is still a markdown table) and without the space padding;
every cell keeps its column, an empty one as an empty cell. `parse_document` does not change.
The analyzer's parser signals and fingerprint come out as with the old text, and the block cut
repeats the sheet's header rows in every block.

Synthetic workbooks in tmp_path: no real files, no Gemini.
"""

from pathlib import Path

import pandas as pd

from services.extraccion.comparativas_agente.analizador import calcular_senales, huella_estructural
from services.extraccion.comparativas_agente.bloques import cortar_en_bloques
from services.extraccion.comparativas_agente.modelos import PerfilEstructura
from services.extraccion.parsers import Fragmento, parse_document, parse_document_fragmentos

PROVEEDORES = ["DROGUERIA ALFA", "DROGUERIA BETA", "DROGUERIA GAMMA"]
CINCO = "5% (NO ADHIERE LEY COMPRE SANTAFESINO)"


def _perfil() -> PerfilEstructura:
    return PerfilEstructura(
        layout="proveedores_en_columnas",
        patron_renglon=r"^\d+$",
        columnas={"renglon": "columna R"},
        ubicacion_marca="columna propia",
        ubicacion_proveedor="encabezado de columna",
        proveedores=PROVEEDORES,
        no_cotiza=[],
        encabezados_repetidos=False,
        tablas_partidas_entre_paginas=False,
        numeracion_reinicia_por_seccion=False,
        confianza=0.9,
    )


def _libro(destino: Path, renglones: int = 6) -> None:
    """A 34-26 like sheet: title, numbering, provider names with a 5% column, a section title,
    renglones with empty cells, and a long description that pads its whole column."""
    from openpyxl import Workbook

    libro = Workbook()
    hoja = libro.active
    hoja.title = "Hoja1"
    hoja.append(["LICITACION ACELERADA 34-26"])
    hoja.append([None, None, None, 1, 2, None, 3])
    hoja.append(["R", "INSUMOS", "MARCA", "DROGUERIA ALFA", "DROGUERIA BETA", CINCO, "DROGUERIA GAMMA"])
    hoja.append([None, "MATERIAL DESCARTABLE"])
    for n in range(1, renglones + 1):
        descripcion = "AGUJA DESCARTABLE " + "X" * (60 if n == 1 else 1)
        hoja.append([n, descripcion, "ELEA", 10.5, None, 11.025, 12])
    libro.save(destino)


def _celdas(texto: str) -> list[list[str]]:
    return [[c.strip() for c in linea.strip()[1:-1].split("|")] for linea in texto.splitlines()]


def test_planilla_sin_encabezado_numerado_y_sin_relleno(tmp_path):
    xlsx = tmp_path / "planilla.xlsx"
    _libro(xlsx, renglones=2)

    [fragmento] = parse_document_fragmentos(xlsx)

    assert fragmento.hoja == "Hoja1"
    assert fragmento.texto == "\n".join([
        "| | | | | | | |",
        "|---|---|---|---|---|---|---|",
        "| LICITACION ACELERADA 34-26 | | | | | | |",
        "| | | | 1 | 2 | | 3 |",
        f"| R | INSUMOS | MARCA | DROGUERIA ALFA | DROGUERIA BETA | {CINCO} | DROGUERIA GAMMA |",
        "| | MATERIAL DESCARTABLE | | | | | |",
        f"| 1 | AGUJA DESCARTABLE {'X' * 60} | ELEA | 10.5 | | 11.025 | 12 |",
        "| 2 | AGUJA DESCARTABLE X | ELEA | 10.5 | | 11.025 | 12 |",
    ])


def test_planilla_conserva_cada_celda_en_su_columna_y_es_mas_corta(tmp_path):
    xlsx = tmp_path / "planilla.xlsx"
    _libro(xlsx)

    [fragmento] = parse_document_fragmentos(xlsx)
    anterior = parse_document(xlsx)

    assert _celdas(fragmento.texto)[2:] == _celdas(anterior)[2:]
    assert all(len(fila) == 7 for fila in _celdas(fragmento.texto))
    assert len(fragmento.texto) * 2 < len(anterior)


def test_parse_document_de_la_planilla_sigue_con_el_encabezado_de_pandas(tmp_path):
    xlsx = tmp_path / "planilla.xlsx"
    _libro(xlsx, renglones=1)

    texto = parse_document(xlsx)

    assert texto.splitlines()[0].split() == ["|", "0", "|", "1", "|", "2", "|", "3", "|", "4", "|", "5", "|", "6", "|"]
    assert texto == pd.read_excel(xlsx, header=None).fillna("").to_markdown(index=False)


def test_senales_y_huella_del_analizador_iguales_que_con_el_texto_anterior(tmp_path):
    xlsx = tmp_path / "planilla.xlsx"
    _libro(xlsx)

    nuevo = parse_document_fragmentos(xlsx)
    anterior = [Fragmento(paginas=None, hoja="Hoja1", texto=parse_document(xlsx))]

    senales = calcular_senales(nuevo)
    assert senales == calcular_senales(anterior)
    assert senales.columna_de_marca is True
    assert senales.columnas_por_tabla == {7: 1}
    assert senales.encabezado_repetido is False
    assert senales.fragmentos_sin_tabla == []
    assert huella_estructural(_perfil(), nuevo) == huella_estructural(_perfil(), anterior)
    # odd comparativas-3-5b-huella S3: the 'R | INSUMOS | MARCA' row under the numbering is the header.
    assert huella_estructural(_perfil(), nuevo) is not None


def test_ods_sin_encabezado_numerado(tmp_path):
    ods = tmp_path / "planilla.ods"
    with pd.ExcelWriter(ods, engine="odf") as escritor:
        pd.DataFrame([["R", "DROGUERIA ALFA", "DROGUERIA BETA"], [1, 10.5, None]]).to_excel(
            escritor, sheet_name="Precios", header=False, index=False
        )

    [fragmento] = parse_document_fragmentos(ods)

    assert fragmento.texto == "| | | |\n|---|---|---|\n| R | DROGUERIA ALFA | DROGUERIA BETA |\n| 1 | 10.5 | |"
    assert parse_document(ods).splitlines()[0].split() == ["|", "0", "|", "1", "|", "2", "|"]


def test_bloques_de_la_planilla_repiten_los_nombres_de_proveedor_en_cada_bloque(tmp_path):
    xlsx = tmp_path / "planilla.xlsx"
    _libro(xlsx)
    nombres = f"| R | INSUMOS | MARCA | DROGUERIA ALFA | DROGUERIA BETA | {CINCO} | DROGUERIA GAMMA |"

    bloques = cortar_en_bloques(parse_document_fragmentos(xlsx), _perfil(), max_ofertas_por_bloque=6)

    assert [(b.renglon_desde, b.renglon_hasta) for b in bloques] == [("1", "2"), ("3", "4"), ("5", "6")]
    assert all(nombres in b.contexto and CINCO in b.contexto for b in bloques)
    assert nombres in bloques[0].texto
    assert all(nombres not in b.texto for b in bloques[1:])


def test_offer_row_before_the_first_renglon_stays_in_texto(tmp_path):
    """Verifier B1 (c1449): with "^\d+$" the first renglon opens at a price of a later row; the
    first product row has to stay in block texto, the only text the extractor reads offers from."""
    from openpyxl import Workbook

    libro = Workbook()
    hoja = libro.active
    hoja.title = "Hoja1"
    for fila in ([None, "DROGUERIA ALFA", "DROGUERIA BETA"], ["PARACETAMOL 500", 46.5, 42],
                 ["IBUPROFENO 400", 2575, 3012.5], ["AMOXI", 33, None]):
        hoja.append(fila)
    xlsx = tmp_path / "c1449.xlsx"
    libro.save(xlsx)
    perfil = _perfil().model_copy(update={"proveedores": ["DROGUERIA ALFA", "DROGUERIA BETA"]})

    bloques = cortar_en_bloques(parse_document_fragmentos(xlsx), perfil)

    assert any("| PARACETAMOL 500 | 46.5 | 42 |" in b.texto for b in bloques)
    assert all("| | DROGUERIA ALFA | DROGUERIA BETA |" in b.contexto for b in bloques)
