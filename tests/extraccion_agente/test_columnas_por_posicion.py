"""Shifted columns of a sheet without provider names (task 2.2f T13, S29-S30).

PEDIDO 2099 Hoja2 has 14 provider column pairs (unit price, total) and no names: its providers are
positional ("Proveedor N", task 1.33d). In a sparse row the model counted one pair short (renglones 11
and 61: Proveedor 10's 163.00 and 4303.00 read as Proveedor 9). The 2.2d check and correction need a
header naming the providers; here the sheet's own column pairs give each "Proveedor N" its cells, so an
offer whose price is not in its own pair but is in exactly one other pair moves there, as in 2.2d.

Blocks come from cortar_en_bloques over parsed-like fragments; results are built directly: no Gemini.
"""

from __future__ import annotations

from services.extraccion.comparativas_agente.bloques import cortar_en_bloques
from services.extraccion.comparativas_agente.correccion_columnas import corregir_columnas
from services.extraccion.comparativas_agente.modelos import (
    Bloque,
    OfertaExtraida,
    PerfilEstructura,
    ResultadoBloque,
)
from services.extraccion.comparativas_agente.prompt_builder import construir_prompt
from services.extraccion.comparativas_agente.validadores import columnas_corridas, validar_columnas_corridas
from services.extraccion.parsers import Fragmento

NOMBRES = ["BOSCH", "MILENIUM", "MECANICA SUR"]


def _fila(*celdas: str) -> str:
    return "| " + " | ".join(celdas) + " |"


def _hoja(nombre: str, encabezado: list[str], *filas: list[str]) -> Fragmento:
    lineas = [_fila(*encabezado), _fila(*["---"] * len(encabezado)), *(_fila(*f) for f in filas)]
    return Fragmento(paginas=None, hoja=nombre, texto="\n".join(lineas))


# Hoja2: Nº | CANT. | ITEMS, then 5 providers with a unit price and a total (cantidad x unit) each.
FILAS_SIN_NOMBRES = [
    ["1", "20", "Algodon x 500 grs", "10", "200", "11", "220", "12", "240", "13", "260", "14", "280"],
    ["3", "10", "Gasa", "5", "50", "5", "50", "", "", "", "", "", ""],
    # Renglon 11 as in PEDIDO 2099: a sparse row, the price 163 in the 4th pair.
    ["11", "300", "Botas descartables", "350", "105000", "", "", "", "", "163", "48900", "", ""],
]


def _fragmentos() -> list[Fragmento]:
    return [
        _hoja("Hoja2", ["Nº", "CANT.", "ITEMS", *[""] * 10], *FILAS_SIN_NOMBRES),
        _hoja("Hoja1", ["Item", "Producto", *NOMBRES], ["1", "Taladro", "5,00", "6,00", "7,00"]),
    ]


def _perfil(proveedores: list[str]) -> PerfilEstructura:
    return PerfilEstructura(
        layout="proveedores_en_columnas", patron_renglon=r"^\d+$", columnas={"renglon": "Nº"},
        ubicacion_marca="descripcion", ubicacion_proveedor="encabezado de columna", proveedores=proveedores,
        no_cotiza=[], encabezados_repetidos=False, tablas_partidas_entre_paginas=False,
        numeracion_reinicia_por_seccion=False, confianza=0.9,
    )


def _o(renglon: str, proveedor: str, precio: str, hoja: str = "Hoja2") -> OfertaExtraida:
    return OfertaExtraida(renglon=renglon, proveedor=proveedor, precio=precio, marca="", hoja=hoja)


def _bloque_de(bloques: list[Bloque], renglon: str, hoja: str = "Hoja2") -> Bloque:
    return next(b for b in bloques if b.hoja == hoja and renglon in (b.renglones or []))


def _ofertas(resultado: ResultadoBloque) -> list[tuple[str, str, str]]:
    return [(o.renglon, o.proveedor, o.precio) for o in resultado.ofertas]


def test_renglon_11_de_2099_pasa_al_proveedor_de_su_par_de_columnas():
    perfil = _perfil(NOMBRES)
    bloques = cortar_en_bloques(_fragmentos(), perfil)
    bloque = _bloque_de(bloques, "11")
    assert bloque.proveedores == [""] * 5
    leido = ResultadoBloque(bloque=bloque.indice, ofertas=[
        _o("11", "Proveedor 1", "350"), _o("11", "Proveedor 3", "163"),
    ])

    regla = validar_columnas_corridas(bloque, leido, perfil)
    correccion = corregir_columnas(bloque, leido, perfil)

    assert [(p.tipo, p.severidad, p.renglon, p.detalle) for p in regla.problemas] == [(
        "columna_corrida", "error", "11",
        f"El precio 163 del proveedor Proveedor 3 en el renglón 11 no está en su columna del bloque "
        f"{bloque.indice} (celda vacía); ese precio está en la columna de Proveedor 4",
    )]
    assert _ofertas(correccion.resultado) == [("11", "Proveedor 1", "350"), ("11", "Proveedor 4", "163")]
    assert correccion.resultado.ofertas[1].hoja == "Hoja2"
    assert [(p.tipo, p.severidad, p.bloque, p.renglon, p.detalle) for p in correccion.problemas] == [(
        "columna_corrida", "advertencia", bloque.indice, "11",
        f"Columna corrida en el renglón 11 del bloque {bloque.indice}: el precio 163 se leyó en Proveedor 3 y "
        f"está en la columna de Proveedor 4; la oferta pasó a Proveedor 4",
    )]
    assert columnas_corridas(bloque, correccion.resultado, perfil) == []


def test_un_bloque_con_pocas_columnas_llenas_usa_los_pares_de_toda_la_hoja():
    """2099's last Hoja2 block has amounts in 6 of the 14 pairs: the positions come from the whole sheet."""
    perfil = _perfil(NOMBRES)
    bloques = cortar_en_bloques(_fragmentos(), perfil, max_ofertas_por_bloque=5)
    bloque = _bloque_de(bloques, "11")
    assert bloque.renglones == ["11"]
    leido = ResultadoBloque(bloque=bloque.indice, ofertas=[_o("11", "Proveedor 3", "163")])

    correccion = corregir_columnas(bloque, leido, perfil)

    assert _ofertas(correccion.resultado) == [("11", "Proveedor 4", "163")]


def test_el_precio_en_su_propio_par_no_se_marca_aunque_sea_el_total():
    perfil = _perfil(NOMBRES)
    bloque = _bloque_de(cortar_en_bloques(_fragmentos(), perfil), "1")
    leido = ResultadoBloque(bloque=bloque.indice, ofertas=[
        _o("1", "Proveedor 1", "10"), _o("1", "Proveedor 2", "220"), _o("1", "Proveedor 5", "14.00"),
    ])

    assert columnas_corridas(bloque, leido, perfil) == []
    assert corregir_columnas(bloque, leido, perfil).resultado is leido


def test_sin_un_unico_par_con_ese_precio_la_oferta_queda_con_un_aviso():
    perfil = _perfil(NOMBRES)
    bloque = _bloque_de(cortar_en_bloques(_fragmentos(), perfil), "3")
    leido = ResultadoBloque(bloque=bloque.indice, ofertas=[_o("3", "Proveedor 3", "5")])

    correccion = corregir_columnas(bloque, leido, perfil)

    assert correccion.resultado is leido
    assert [(p.severidad, p.renglon, p.detalle) for p in correccion.problemas] == [(
        "advertencia", "3",
        f"El precio 5 del proveedor Proveedor 3 en el renglón 3 no está en su columna del bloque "
        f"{bloque.indice} (celda vacía); no hay un único proveedor con ese precio en el renglón: la oferta "
        f"queda como se leyó",
    )]


def test_el_pedido_al_modelo_no_cambia():
    """The positions travel with the block but never reach the prompt (cache keys unchanged)."""
    perfil = _perfil(NOMBRES)
    for bloque in cortar_en_bloques(_fragmentos(), perfil):
        hoja = perfil if bloque.proveedores is None else perfil.model_copy(update={"proveedores": bloque.proveedores})
        sin_posiciones = Bloque(**{k: v for k, v in bloque.model_dump().items() if k != "columnas_por_posicion"})
        assert construir_prompt(hoja, bloque).texto == construir_prompt(hoja, sin_posiciones).texto


def test_una_hoja_con_nombres_sigue_sin_mapa_por_posicion():
    """Pin: a sheet whose header names the providers keeps the 2.2d header map (Hoja1 names all three)."""
    perfil = _perfil(NOMBRES)
    bloque = _bloque_de(cortar_en_bloques(_fragmentos(), perfil), "1", hoja="Hoja1")
    leido = ResultadoBloque(bloque=bloque.indice, ofertas=[_o("1", "MILENIUM", "7,00", hoja="Hoja1")])

    corridas = columnas_corridas(bloque, leido, perfil)

    assert [(c.proveedor, c.destino) for c in corridas] == [("MILENIUM", "MECANICA SUR")]


def test_una_hoja_con_un_solo_proveedor_sin_nombre_no_tiene_mapa():
    """Pin (c10150's sheet with one unnamed provider): no column map, the check is skipped as before."""
    hoja = _hoja("Unica", ["Nº", "CANT.", "ITEMS", ""], ["1", "20", "Algodon", "10"], ["2", "5", "Gasa", "3"])
    perfil = _perfil([""])
    bloque = cortar_en_bloques([hoja], perfil)[0]
    leido = ResultadoBloque(bloque=bloque.indice, ofertas=[_o("1", "Proveedor 1", "99", hoja="Unica")])

    assert columnas_corridas(bloque, leido, perfil) is None
    assert validar_columnas_corridas(bloque, leido, perfil).problemas == []


def test_un_pdf_sin_nombres_de_proveedor_no_tiene_mapa_por_posicion():
    """Pin (medicamentos OCTUBRE): only spreadsheets get the positional pairs."""
    pagina = Fragmento(paginas=(1, 1), hoja=None, texto="\n".join([
        _fila("Nº", "CANT.", "ITEMS", "", "", "", ""), _fila(*["---"] * 7),
        _fila("1", "20", "Algodon", "10", "200", "11", "220"),
        _fila("2", "10", "Gasa", "5", "50", "", ""),
    ]))
    perfil = _perfil(["", ""])
    bloque = cortar_en_bloques([pagina], perfil)[0]
    leido = ResultadoBloque(bloque=bloque.indice, ofertas=[_o("1", "Proveedor 1", "11", hoja=None)])

    assert columnas_corridas(bloque, leido, perfil) is None
