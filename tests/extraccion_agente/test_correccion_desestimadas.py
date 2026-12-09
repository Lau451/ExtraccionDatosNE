"""Desestimada without a note (odd/tasks/comparativas-2-2e-desestimada-sin-nota.md, T1, S3-S5): a `desestimada`
offer whose renglón has no desestimación text in the block loses the flag; one desestimada_sin_nota warning per
corrected renglón. Blocks and results are built directly: no files, no Gemini.
"""

import pytest

from services.extraccion.comparativas_agente.correccion_desestimadas import corregir_desestimadas
from services.extraccion.comparativas_agente.modelos import Bloque, OfertaExtraida, ResultadoBloque

# FARMACIA shape (task 1.30): OBSERVACIONES column left of the providers.
ENCABEZADO = "| R | CANT | DETALLE | OBSERVACIONES | COMARSA | CENTENARIO | RIGONI |\n|---|---|---|---|---|---|---|\n"
FILAS = (
    "| 6 | 10 | Gasa | SE DESESTIMA POR PROVISION CENTRAL | 100 | 110 | |\n"
    "| 18 | 15 | Budesonide | PRIMERAS OFERTAS NO CUMPLEN CON LAS ESPECIFICACIONES | 14000.82 | 11815 | |\n"
    "| 159 | 60 | Formula | 1° OFERTA NO CUMPLE CON LAS ESPECIFICACIONES | | | 6184.5 |\n"
)


def _o(renglon, proveedor, precio, desestimada=False, **otros) -> OfertaExtraida:
    return OfertaExtraida(renglon=renglon, proveedor=proveedor, precio=precio, marca="sin marca",
                          desestimada=desestimada, hoja="Hoja 1", **otros)


def _bloque(texto=FILAS, contexto=ENCABEZADO, indice=2) -> Bloque:
    return Bloque(indice=indice, hoja="Hoja 1", texto=texto, contexto=contexto)


def _res(ofertas, bloque=2) -> ResultadoBloque:
    return ResultadoBloque(bloque=bloque, ofertas=ofertas)


def _campos(problemas):
    return [(p.tipo, p.severidad, p.bloque, p.renglon) for p in problemas]


def test_sin_nota_en_su_fila_la_oferta_pierde_desestimada_y_queda_un_aviso_por_renglon():
    leido = _res([
        _o("18", "COMARSA", "14000.82", True), _o("18", "CENTENARIO", "11815", True),
        _o("159", "RIGONI", "6184.5", True, nota="1° OFERTA NO CUMPLE"),
    ])

    correccion = corregir_desestimadas(_bloque(), leido)

    assert [(o.renglon, o.proveedor, o.desestimada) for o in correccion.resultado.ofertas] == [
        ("18", "COMARSA", False), ("18", "CENTENARIO", False), ("159", "RIGONI", False)]
    # Every other field stays as read.
    assert correccion.resultado.ofertas[2] == leido.ofertas[2].model_copy(update={"desestimada": False})
    assert correccion.resultado.model_copy(update={"ofertas": leido.ofertas}) == leido
    assert _campos(correccion.problemas) == [
        ("desestimada_sin_nota", "advertencia", 2, "18"), ("desestimada_sin_nota", "advertencia", 2, "159")]
    assert [p.detalle for p in correccion.problemas] == [
        "Renglón 18 del bloque 2: 2 ofertas marcadas desestimadas (COMARSA, CENTENARIO) sin nota de "
        "desestimación en el documento; se incluyen",
        "Renglón 159 del bloque 2: 1 oferta marcada desestimada (RIGONI) sin nota de desestimación en el "
        "documento; se incluye",
    ]


def test_con_la_nota_en_su_fila_la_oferta_sigue_desestimada():
    leido = _res([_o("6", "COMARSA", "100", True), _o("6", "CENTENARIO", "110", True)])

    correccion = corregir_desestimadas(_bloque(), leido)

    assert correccion.resultado is leido
    assert correccion.problemas == []


@pytest.mark.parametrize("nota", ["Se desestima", "RECHAZADA por precio", "Oferta descalificada", "DESESTIMÁNDOSE"])
def test_cada_palabra_del_prompt_ancla_su_renglon_sin_importar_acentos_ni_mayusculas(nota):
    texto = f"| 7 | 1 | Gasa | {nota} | 100 | | |\n"
    leido = _res([_o("7", "COMARSA", "100", True)])

    assert corregir_desestimadas(_bloque(texto=texto), leido).resultado is leido


def test_la_nota_de_otro_renglon_no_ancla():
    leido = _res([_o("18", "COMARSA", "14000.82", True)])

    correccion = corregir_desestimadas(_bloque(), leido)   # only renglón 6 says SE DESESTIMA

    assert [o.desestimada for o in correccion.resultado.ofertas] == [False]


def test_una_nota_fuera_de_las_filas_ancla_todo_el_bloque():
    texto = FILAS + "\nObservaciones: se desestiman las ofertas de COMARSA del renglón 18 por vencimiento.\n"
    leido = _res([_o("18", "COMARSA", "14000.82", True), _o("159", "RIGONI", "6184.5", True)])

    assert corregir_desestimadas(_bloque(texto=texto), leido).resultado is leido


def test_un_bloque_sin_tablas_con_la_palabra_conserva_y_sin_ella_corrige():
    pdf = "Renglón 4 Gasa estéril\nALFA 120,00 BETA 130,00\n"
    leido = _res([_o("4", "ALFA", "120,00", True)])

    assert corregir_desestimadas(_bloque(texto=pdf + "BETA: oferta rechazada\n", contexto=""), leido).resultado is leido
    correccion = corregir_desestimadas(_bloque(texto=pdf, contexto=""), leido)
    assert [o.desestimada for o in correccion.resultado.ofertas] == [False]
    assert _campos(correccion.problemas) == [("desestimada_sin_nota", "advertencia", 2, "4")]


def test_la_palabra_en_el_encabezado_de_pagina_ancla_todo_el_bloque():
    contexto = "Comparativa - ofertas desestimadas marcadas en rojo\n" + ENCABEZADO
    leido = _res([_o("18", "COMARSA", "14000.82", True)])

    assert corregir_desestimadas(_bloque(contexto=contexto), leido).resultado is leido


def test_un_bloque_sin_texto_fuente_no_cambia():
    leido = _res([_o("18", "COMARSA", "14000.82", True)])

    correccion = corregir_desestimadas(_bloque(texto="  ", contexto=""), leido)

    assert correccion.resultado is leido
    assert correccion.problemas == []


def test_sin_ofertas_desestimadas_nada_cambia():
    leido = _res([_o("18", "COMARSA", "14000.82"), _o("159", "RIGONI", "6184.5")])

    correccion = corregir_desestimadas(_bloque(), leido)

    assert correccion.resultado is leido
    assert correccion.problemas == []


def test_solo_cambian_las_desestimadas_sin_nota_y_las_demas_son_los_mismos_objetos():
    leido = _res([
        _o("6", "COMARSA", "100", True), _o("18", "COMARSA", "14000.82"), _o("18", "CENTENARIO", "11815", True),
    ])

    correccion = corregir_desestimadas(_bloque(), leido)

    assert [o.desestimada for o in correccion.resultado.ofertas] == [True, False, False]
    assert correccion.resultado.ofertas[0] is leido.ofertas[0]
    assert correccion.resultado.ofertas[1] is leido.ofertas[1]
    assert _campos(correccion.problemas) == [("desestimada_sin_nota", "advertencia", 2, "18")]


def test_el_renglon_se_compara_normalizado():
    texto = "| 07 | 1 | Gasa | SE DESESTIMA | 100 | | |\n"
    leido = _res([_o("7", "COMARSA", "100", True)])

    assert corregir_desestimadas(_bloque(texto=texto), leido).resultado is leido


def test_una_oferta_sin_renglon_se_corrige_con_un_aviso_sin_renglon():
    leido = _res([_o("", "COMARSA", "100", True)])

    correccion = corregir_desestimadas(_bloque(), leido)

    assert [o.desestimada for o in correccion.resultado.ofertas] == [False]
    assert _campos(correccion.problemas) == [("desestimada_sin_nota", "advertencia", 2, None)]
    assert correccion.problemas[0].detalle.startswith("Un renglón sin número del bloque 2: 1 oferta marcada")


@pytest.mark.parametrize("texto,renglon,cambia", [
    ("| 7 | Amox | 10 | SE DESESTIMA |", "07", False),                                   # own row, normalized
    ("| 7 | Amox | 10 | |\n| 8 | Ibu | 10 | SE DESESTIMA |", "7", True),                # another row's note
    ("| Renglon | Desc | ALFA | Rechazos |\n| 7 | Amox | 10 | |", "7", False),           # header row anchors all
    ("| 7 | Amox | 10 | NO CUMPLE |\n| | | | SE DESESTIMA POR PRECIO |", "7", False),   # free continuation
    ("| 7 | Amox | 10 | |\n| | 500 mg | | SE DESESTIMA |", "7", False),                # continuation with a digit
    ("| 7 | Amox | | |\n| | 100 | BETA | 12 | DESESTIMADA |", "7", False),              # merged renglón cell
    ("| 7 | Amox | 10 | Rechazó |", "7", False),                                       # accents
])
def test_anclaje_por_fila(texto, renglon, cambia):
    """Verifier 2026-12-08 (findings 2): a row whose first cell is empty continues the renglón above it, so its
    note anchors the whole block instead of a digit cell such as "500 mg"."""
    leido = _res([_o(renglon, "ALFA", "10", True)])

    assert (corregir_desestimadas(_bloque(texto=texto, contexto=""), leido).resultado is not leido) == cambia
