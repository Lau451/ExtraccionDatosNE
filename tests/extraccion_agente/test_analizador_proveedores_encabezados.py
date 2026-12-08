"""Provider list completed from per-page "OFERENTE Nº n" headers (task 2.2f T12, S28).

Faltas Ocasa: 60 pages, 1-2 bidders per group of 5 pages, each page headed by
"OFERENTE Nº 7 | OFERENTE Nº 8" over "ERCO SRL | AUSTRAL FARMA S.R.L". The analyzer only sees a sample
(first pages, middle and last), so its list held 5 of 18 bidders. The bidders named under those
generic labels anywhere in the document join the list, after the analyzer's names.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

import services.extraccion.comparativas_agente.analizador as an
from services.extraccion.parsers import Fragmento


def _tabla(*filas: list[str]) -> str:
    lineas = ["| " + " | ".join(filas[0]) + " |", "| " + " | ".join(["---"] * len(filas[0])) + " |"]
    lineas += ["| " + " | ".join(fila) + " |" for fila in filas[1:]]
    return "\n".join(lineas)


def _pagina_ocasa(rotulos: list[str], nombres: list[str], precio: str = "$ 10,00") -> str:
    """A Faltas Ocasa page: generic labels, names under them, the column titles, one data row."""
    vacias = [""] * 3
    etiquetas, debajo, titulos, datos = list(vacias), list(vacias), ["R", "CANT", "DETALLE"], ["1", "200", "AGUA"]
    for rotulo, nombre in zip(rotulos, nombres):
        etiquetas += [rotulo, ""]
        debajo += [nombre, ""]
        titulos += ["MARCA", nombre]
        datos += ["DENVER", precio]
    return _tabla(etiquetas, debajo, titulos, datos)


def _paginas(*textos: str) -> list[Fragmento]:
    return [Fragmento(paginas=(i, i), hoja=None, texto=t) for i, t in enumerate(textos, start=1)]


def _perfil_json(proveedores: list[str]) -> dict:
    return {
        "layout": "proveedores_en_columnas",
        "patron_renglon": r"^\d+$",
        "columnas": [{"rol": "renglon", "como_reconocerla": "columna R"}],
        "ubicacion_marca": "columna MARCA",
        "ubicacion_proveedor": "encabezado",
        "proveedores": proveedores,
        "no_cotiza": [],
        "encabezados_repetidos": True,
        "tablas_partidas_entre_paginas": True,
        "numeracion_reinicia_por_seccion": True,
        "ambiguedades": [],
        "confianza": 0.9,
    }


def _respuesta(datos: dict) -> MagicMock:
    respuesta = MagicMock()
    respuesta.text = json.dumps(datos)
    respuesta.candidates = [MagicMock(finish_reason="STOP")]
    return respuesta


@pytest.fixture
def gemini():
    with patch.object(an, "get_next_client", return_value=MagicMock()), \
         patch.object(an, "generate_with_fallback") as gen:
        yield gen


def _analizar(gemini, proveedores: list[str], fragmentos: list[Fragmento]):
    gemini.return_value = _respuesta(_perfil_json(proveedores))
    return an.analizar_estructura(fragmentos)


OCASA = _paginas(
    _pagina_ocasa(["OFERENTE Nº 1", "OFERENTE Nº 2"], ["PHARMAKON DE JUAN ALBERTO FROLA", "MEDICAL PRO S.A."]),
    _pagina_ocasa(["OFERENTE Nº 3"], ["NUEVA ERA ROSARIO SRL"]),
    _pagina_ocasa(["OFERENTE Nº 7", "OFERENTE Nº 8"], ["ERCO SRL", "AUSTRAL FARMA S.R.L"]),
    _pagina_ocasa(["OFERENTE N° 18"], ["STARICCO MULLER LEONARDO"]),
)


def test_los_oferentes_de_los_encabezados_por_pagina_se_suman_a_la_lista(gemini):
    resultado = _analizar(gemini, ["PHARMAKON DE JUAN ALBERTO FROLA", "MEDICAL PRO S.A.", "STARICCO MULLER LEONARDO"],
                          OCASA)

    assert resultado.perfil.proveedores == [
        "PHARMAKON DE JUAN ALBERTO FROLA", "MEDICAL PRO S.A.", "STARICCO MULLER LEONARDO",
        "NUEVA ERA ROSARIO SRL", "ERCO SRL", "AUSTRAL FARMA S.R.L",
    ]
    # The fingerprint is computed over the completed list (its names are left out of the headers).
    assert resultado.huella == an.huella_estructural(resultado.perfil, OCASA)


def test_un_oferente_ya_listado_escrito_distinto_no_se_repite(gemini):
    """The analyzer wrote 'DROGUERIA KELLERHOF'; the header 'DROGUERIA KELLERHOFF SA' is the same
    provider (claves_parecidas), and it is enough to anchor the labels."""
    fragmentos = _paginas(
        _pagina_ocasa(["OFERENTE Nº 1"], ["DROGUERIA KELLERHOFF SA"]),
        _pagina_ocasa(["OFERENTE Nº 2"], ["MEDICAL PRO S.A."]),
    )
    resultado = _analizar(gemini, ["DROGUERIA KELLERHOF"], fragmentos)

    assert resultado.perfil.proveedores == ["DROGUERIA KELLERHOF", "MEDICAL PRO S.A."]


def test_bajo_el_rotulo_una_fila_de_titulos_no_aporta_proveedores(gemini):
    """5.1 - 2026-222: the row under the labels is the column titles (R | CANT | ... | MARCA): no names."""
    fragmentos = _paginas(_tabla(
        ["", "", "", "OFERENTE Nº1", "", "OFERENTE Nº3"],
        ["R", "CANT", "DETALLE", "MARCA", "NUEVA ERA", "MARCA"],
        ["1", "10", "AGUA", "DENVER", "$ 10,00", ""],
    ))
    resultado = _analizar(gemini, ["NUEVA ERA", "PHARMAKON"], fragmentos)

    assert resultado.perfil.proveedores == ["NUEVA ERA", "PHARMAKON"]


def test_sin_ningun_oferente_del_encabezado_en_la_lista_no_se_suma_nada(gemini):
    """The labels must name at least one provider the analyzer listed: otherwise they are not
    read as this document's provider headers, and an empty list (open mode) stays empty."""
    for proveedores in (["DROGUERIA ALFA", "DROGUERIA BETA"], []):
        resultado = _analizar(gemini, proveedores, OCASA)
        assert resultado.perfil.proveedores == proveedores


def test_sin_rotulos_de_oferente_la_lista_queda_como_la_dio_el_analizador(gemini):
    """Pin: a document with provider names straight in the column titles keeps the analyzer's list."""
    fragmentos = _paginas(_tabla(["R", "DETALLE", "ALFA SA", "BETA SRL"], ["1", "AGUA", "10,00", "11,00"]),
                          _tabla(["R", "DETALLE", "GAMMA SA"], ["2", "SAL", "5,00"]))
    resultado = _analizar(gemini, ["ALFA SA", "BETA SRL"], fragmentos)

    assert resultado.perfil.proveedores == ["ALFA SA", "BETA SRL"]
    assert resultado.huella == an.huella_estructural(resultado.perfil, fragmentos)


def test_el_pedido_al_modelo_no_cambia(gemini):
    """The analyzer's prompt (and so its cache key) is the same: the list is completed after the call."""
    _analizar(gemini, ["PHARMAKON DE JUAN ALBERTO FROLA"], OCASA)
    contenido = gemini.call_args.args[1]
    muestra = an.seleccionar_muestra(OCASA)
    assert contenido == an._armar_contenido(muestra, an.calcular_senales(OCASA), len(OCASA))
