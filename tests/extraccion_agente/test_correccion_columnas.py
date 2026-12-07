"""Shifted-column correction (odd/tasks/comparativas-2-2d-columnas-corridas.md, T5, S9): every offer
columnas_corridas flags with exactly one destination provider moves there, price unchanged; the others
stay as read. Each one leaves a columna_corrida warning (never an error).

Blocks and results are built directly: no files, no Gemini.
"""

from services.extraccion.comparativas_agente.correccion_columnas import corregir_columnas
from services.extraccion.comparativas_agente.modelos import Bloque, ResultadoBloque
from services.extraccion.comparativas_agente.validadores import columnas_corridas
from tests.extraccion_agente.test_columnas_corridas import (
    PROVEEDORES_FARMACIA,
    _bloque_farmacia,
    _o,
    _perfil,
    _resultado_farmacia,
)


def _ofertas(resultado: ResultadoBloque) -> list[tuple[str, str, str]]:
    return [(o.renglon, o.proveedor, o.precio) for o in resultado.ofertas]


def test_farmacia_r66_las_cinco_ofertas_corridas_pasan_juntas_a_su_proveedor():
    perfil = _perfil(PROVEEDORES_FARMACIA)
    bloque, leido = _bloque_farmacia(), _resultado_farmacia()

    correccion = corregir_columnas(bloque, leido, perfil)

    assert _ofertas(correccion.resultado) == [
        ("66", "COMARSA", "350.79"), ("66", "CENTENARIO", "319.8"), ("66", "REGIONAL MED", "295.5"),
        ("66", "COMPAÑIA MEDICA", "334.3"), ("66", "NUEVA ERA", "257.82"), ("66", "BOSCH", "279.87"),
        ("66", "DROG DEL LITORAL", "286.13"),
    ]
    # The rest of each offer stays as read (brand, sheet), and the correct offers are the same objects.
    assert {(o.marca, o.hoja, o.alt) for o in correccion.resultado.ofertas} == {("ROEMMERS", "Hoja 1", False)}
    assert correccion.resultado.ofertas[:2] == leido.ofertas[:2]
    assert all(a is b for a, b in zip(correccion.resultado.ofertas[:2], leido.ofertas[:2]))
    assert correccion.resultado.model_copy(update={"ofertas": leido.ofertas}) == leido
    assert [(p.tipo, p.severidad, p.bloque, p.renglon) for p in correccion.problemas] == [
        ("columna_corrida", "advertencia", 1, "66")] * 5
    assert [p.detalle for p in correccion.problemas] == [
        "Columna corrida en el renglón 66 del bloque 1: el precio 295.5 se leyó en NUTRI CARE 5% y está en "
        "la columna de REGIONAL MED; la oferta pasó a REGIONAL MED",
        "Columna corrida en el renglón 66 del bloque 1: el precio 334.3 se leyó en REGIONAL MED y está en "
        "la columna de COMPAÑIA MEDICA; la oferta pasó a COMPAÑIA MEDICA",
        "Columna corrida en el renglón 66 del bloque 1: el precio 257.82 se leyó en LIDER y está en "
        "la columna de NUEVA ERA; la oferta pasó a NUEVA ERA",
        "Columna corrida en el renglón 66 del bloque 1: el precio 279.87 se leyó en COMPAÑIA FARMACEUTICA y "
        "está en la columna de BOSCH; la oferta pasó a BOSCH",
        "Columna corrida en el renglón 66 del bloque 1: el precio 286.13 se leyó en BOSCH y está en "
        "la columna de DROG DEL LITORAL; la oferta pasó a DROG DEL LITORAL",
    ]
    # The corrected reading is not flagged again.
    assert columnas_corridas(bloque, correccion.resultado, perfil) == []


def test_sin_un_unico_destino_la_oferta_queda_como_se_leyo_con_un_aviso():
    texto = "| R | DETALLE | ALFA | BETA | GAMA |\n| 1 | Gasa | 10 | 20 | 20 |\n"
    bloque = Bloque(indice=2, texto=texto, contexto="", proveedores=["ALFA", "BETA", "GAMA"])
    leido = ResultadoBloque(bloque=2, ofertas=[_o("1", "ALFA", "20"), _o("1", "BETA", "99")])

    correccion = corregir_columnas(bloque, leido)

    assert correccion.resultado is leido
    assert [(p.tipo, p.severidad, p.bloque, p.renglon) for p in correccion.problemas] == [
        ("columna_corrida", "advertencia", 2, "1")] * 2
    assert [p.detalle for p in correccion.problemas] == [
        "El precio 20 del proveedor ALFA en el renglón 1 no está en su columna del bloque 2 (la celda tiene 10); "
        "no hay un único proveedor con ese precio en el renglón: la oferta queda como se leyó",
        "El precio 99 del proveedor BETA en el renglón 1 no está en su columna del bloque 2 (la celda tiene 20); "
        "no hay un único proveedor con ese precio en el renglón: la oferta queda como se leyó",
    ]


def test_si_el_destino_ya_tiene_ese_precio_en_el_renglon_queda_una_sola_oferta():
    texto = "| R | DETALLE | ALFA | BETA |\n| 1 | Gasa | | 20 |\n| 2 | Venda | 5 | 6 |\n"
    bloque = Bloque(indice=0, texto=texto, contexto="", proveedores=["ALFA", "BETA"])
    leido = ResultadoBloque(bloque=0, ofertas=[
        _o("1", "ALFA", "20"), _o("1", "BETA", "20.00"), _o("2", "ALFA", "5"), _o("2", "BETA", "6"),
    ])

    correccion = corregir_columnas(bloque, leido)

    assert _ofertas(correccion.resultado) == [("1", "BETA", "20.00"), ("2", "ALFA", "5"), ("2", "BETA", "6")]
    assert correccion.resultado.ofertas[0] is leido.ofertas[1]   # the offer read under BETA is the one kept
    [problema] = correccion.problemas
    assert (problema.tipo, problema.severidad, problema.renglon) == ("columna_corrida", "advertencia", "1")
    assert problema.detalle == (
        "Columna corrida en el renglón 1 del bloque 0: el precio 20 se leyó en ALFA y está en la columna de "
        "BETA; la oferta pasó a BETA, que ya tenía ese precio: queda una sola oferta")


def test_sin_mapa_de_columnas_nada_cambia():
    bloque = Bloque(indice=0, texto="| 1 | Gasa | 10 |", contexto="", proveedores=["ALFA", "BETA"])
    leido = ResultadoBloque(bloque=0, ofertas=[_o("1", "ALFA", "99")])

    correccion = corregir_columnas(bloque, leido)

    assert correccion.resultado is leido
    assert correccion.problemas == []


def test_un_bloque_sin_ofertas_corridas_no_cambia():
    texto = "| R | DETALLE | ALFA | BETA |\n| 1 | Gasa | 10 | 20 |\n"
    bloque = Bloque(indice=0, texto=texto, contexto="", proveedores=["ALFA", "BETA"])
    leido = ResultadoBloque(bloque=0, ofertas=[_o("1", "ALFA", "10"), _o("1", "BETA", "20")])

    correccion = corregir_columnas(bloque, leido)

    assert correccion.resultado is leido
    assert correccion.problemas == []


# ---------------------------------------------------------------------------
# Moves into a destination that holds another price (task 2.2d T6, S13: R3-001 + R3-005)
# ---------------------------------------------------------------------------


def test_dos_ofertas_corridas_al_mismo_destino_con_el_mismo_precio_dejan_una_sola():
    texto = "| R | DETALLE | ALFA | BETA | GAMA |\n| 1 | Gasa | | 20 | |\n"
    bloque = Bloque(indice=0, texto=texto, contexto="", proveedores=["ALFA", "BETA", "GAMA"])
    leido = ResultadoBloque(bloque=0, ofertas=[_o("1", "ALFA", "20"), _o("1", "GAMA", "20.00")])

    correccion = corregir_columnas(bloque, leido)

    assert _ofertas(correccion.resultado) == [("1", "BETA", "20")]
    assert [p.detalle for p in correccion.problemas] == [
        "Columna corrida en el renglón 1 del bloque 0: el precio 20 se leyó en ALFA y está en la columna de "
        "BETA; la oferta pasó a BETA",
        "Columna corrida en el renglón 1 del bloque 0: el precio 20.00 se leyó en GAMA y está en la columna de "
        "BETA; la oferta pasó a BETA, que ya tenía ese precio: queda una sola oferta",
    ]
    assert columnas_corridas(bloque, correccion.resultado) == []


def test_no_pasa_a_un_destino_que_conserva_otra_oferta_con_un_precio_que_no_esta_en_sus_celdas():
    texto = "| R | DETALLE | ALFA | BETA |\n| 1 | Gasa | | 20 |\n| 2 | Venda | 5 | 6 |\n"
    bloque = Bloque(indice=0, texto=texto, contexto="", proveedores=["ALFA", "BETA"])
    leido = ResultadoBloque(bloque=0, ofertas=[
        _o("1", "ALFA", "20"), _o("1", "BETA", "30"), _o("2", "ALFA", "5"), _o("2", "BETA", "6"),
    ])

    correccion = corregir_columnas(bloque, leido)

    assert correccion.resultado is leido
    assert [(p.tipo, p.severidad, p.bloque, p.renglon) for p in correccion.problemas] == [
        ("columna_corrida", "advertencia", 0, "1")] * 2
    assert [p.detalle for p in correccion.problemas] == [
        "El precio 20 del proveedor ALFA en el renglón 1 no está en su columna del bloque 0 (celda vacía); "
        "ese precio está en la columna de BETA; BETA ya tiene en el renglón otra oferta de 30, que no está en "
        "sus celdas: la oferta queda como se leyó",
        "El precio 30 del proveedor BETA en el renglón 1 no está en su columna del bloque 0 (la celda tiene 20); "
        "no hay un único proveedor con ese precio en el renglón: la oferta queda como se leyó",
    ]


def test_pasa_a_un_destino_cuya_otra_oferta_es_su_celda_del_5():
    texto = "| R | DETALLE | ALFA | BETA | 5% |\n| 1 | Gasa | | 20 | 19 |\n"
    bloque = Bloque(indice=0, texto=texto, contexto="", proveedores=["ALFA", "BETA"])
    leido = ResultadoBloque(bloque=0, ofertas=[_o("1", "ALFA", "20"), _o("1", "BETA", "19")])

    correccion = corregir_columnas(bloque, leido)

    # Both stay under BETA: the post-process (CO-12) decides between the base and the 5% price.
    assert _ofertas(correccion.resultado) == [("1", "BETA", "20"), ("1", "BETA", "19")]
    assert [p.detalle for p in correccion.problemas] == [
        "Columna corrida en el renglón 1 del bloque 0: el precio 20 se leyó en ALFA y está en la columna de "
        "BETA; la oferta pasó a BETA"]


def test_un_movimiento_bloqueado_bloquea_en_cascada_el_que_entra_a_su_origen():
    """S17 (R3-001): ALFA->BETA and BETA->GAMA in one renglon; GAMA keeps a foreign price, so BETA->GAMA is
    blocked, BETA stays, and ALFA->BETA is blocked in turn: the whole run stays as read."""
    texto = "| R | DETALLE | ALFA | BETA | GAMA |\n| 1 | Gasa | | 10 | 20 |\n"
    bloque = Bloque(indice=0, texto=texto, contexto="", proveedores=["ALFA", "BETA", "GAMA"])
    leido = ResultadoBloque(bloque=0, ofertas=[_o("1", "ALFA", "10"), _o("1", "BETA", "20"), _o("1", "GAMA", "30")])

    correccion = corregir_columnas(bloque, leido)

    assert correccion.resultado is leido
    assert [(p.tipo, p.severidad, p.bloque, p.renglon) for p in correccion.problemas] == [
        ("columna_corrida", "advertencia", 0, "1")] * 3
    assert [p.detalle for p in correccion.problemas] == [
        "El precio 10 del proveedor ALFA en el renglón 1 no está en su columna del bloque 0 (celda vacía); "
        "ese precio está en la columna de BETA; BETA ya tiene en el renglón otra oferta de 20, que no está en "
        "sus celdas: la oferta queda como se leyó",
        "El precio 20 del proveedor BETA en el renglón 1 no está en su columna del bloque 0 (la celda tiene 10); "
        "ese precio está en la columna de GAMA; GAMA ya tiene en el renglón otra oferta de 30, que no está en "
        "sus celdas: la oferta queda como se leyó",
        "El precio 30 del proveedor GAMA en el renglón 1 no está en su columna del bloque 0 (la celda tiene 20); "
        "no hay un único proveedor con ese precio en el renglón: la oferta queda como se leyó",
    ]
