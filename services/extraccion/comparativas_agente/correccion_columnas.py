"""Shifted-column correction (task 2.2d T5, odd/tasks/comparativas-2-2d-columnas-corridas.md S9).

On one block's final reading: every offer validadores.columnas_corridas flags with exactly one
destination provider (the only other provider of the column map whose cell in that renglon holds the
offered price) moves to that provider, price unchanged. The flags are computed on the reading as it was,
so the moves of one renglon apply together (a shifted run moves as a whole). The moved offer keeps every
other field as read (brand, note, alt, sheet): the post-process decides the brand afterwards as for any
offer (columna_de_marca, adjudications). When the destination then holds two offers of that renglon with
the same price (same sheet and alt flag), only the first in reading order stays: the one read under the
destination when there is one.

A move is blocked (task 2.2d T6, S13) when, after all the renglon's moves, the destination still holds
another offer of that renglon (same sheet, read under the destination and not moved away) whose price is
none of the destination's own cells for that renglon (analizador.mapa_de_columnas: its column, its 5%
pair, its ALT rows): that offer would stay next to the moved one at a foreign price. The blocked offer
stays as read with the no-destination warning, saying why. Blocking one move keeps that offer under its
source, which may block a move into the source in turn, so the blocked set is computed to a fixed point.
An offer at one of the destination's own cells (base vs 5%, ALT) does not block: the post-process
(CO-12) decides as for any offer.

Each flagged offer leaves a "columna_corrida" problem with severity "advertencia": moved (renglon, price,
from and to providers) or, without a unique destination, kept as read. Never an error: no reprocess and
no model call. A block without a column map, or without flagged offers, is returned unchanged.

A sheet without provider names (positional "Proveedor N") gets its column map from its providers' column
positions (Bloque.columnas_por_posicion: each provider's price and total, task 2.2f T13); the same rules
apply.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .analizador import mapa_de_columnas
from .extractor import _clave_proveedor, normalizar_renglon
from .modelos import Bloque, OfertaExtraida, PerfilEstructura, Problema, ResultadoBloque
from .postproceso import _precio_en_centavos
from .validadores import ColumnaCorrida, _centavos_de_celda, _detalle_corrida, _proveedor_del_mapa, columnas_corridas


@dataclass(frozen=True)
class CorreccionColumnas:
    resultado: ResultadoBloque                         # the corrected reading; the same object when unchanged
    problemas: list[Problema] = field(default_factory=list)   # one columna_corrida warning per flagged offer


def _clave(oferta: OfertaExtraida) -> tuple:
    precio = _precio_en_centavos(oferta.precio.replace("*", ""))
    return (oferta.hoja, normalizar_renglon(oferta.renglon), _clave_proveedor(oferta.proveedor), precio, oferta.alt)


def _aviso(
    corrida: ColumnaCorrida, indice: int, duplicada: bool = False, ajena: Optional[OfertaExtraida] = None,
) -> Problema:
    if ajena is not None:
        detalle = (f"{_detalle_corrida(corrida, indice)}; {corrida.destino} ya tiene en el renglón otra oferta "
                   f"de {ajena.precio}, que no está en sus celdas: la oferta queda como se leyó")
    elif corrida.destino is None:
        detalle = (f"{_detalle_corrida(corrida, indice)}; no hay un único proveedor con ese precio en el "
                   f"renglón: la oferta queda como se leyó")
    else:
        detalle = (f"Columna corrida en el renglón {corrida.renglon} del bloque {indice}: el precio "
                   f"{corrida.oferta.precio} se leyó en {corrida.oferta.proveedor} y está en la columna de "
                   f"{corrida.destino}; la oferta pasó a {corrida.destino}")
        if duplicada:
            detalle += ", que ya tenía ese precio: queda una sola oferta"
    return Problema(tipo="columna_corrida", severidad="advertencia", bloque=indice, renglon=corrida.renglon,
                    detalle=detalle)


def corregir_columnas(
    bloque: Bloque, resultado: ResultadoBloque, perfil: Optional[PerfilEstructura] = None,
) -> CorreccionColumnas:
    """The block's reading with its shifted offers moved (module doc) and their warnings."""
    corridas = columnas_corridas(bloque, resultado, perfil)
    if not corridas:
        return CorreccionColumnas(resultado)
    bloqueadas = _bloqueadas(bloque, resultado, perfil, corridas)
    movidas = {id(c.oferta): c for c in corridas if c.destino is not None and id(c.oferta) not in bloqueadas}
    if not movidas:
        return CorreccionColumnas(resultado, [_aviso(c, resultado.bloque, ajena=bloqueadas.get(id(c.oferta)))
                                              for c in corridas])
    nuevas: list[tuple[OfertaExtraida, bool]] = [
        (oferta.model_copy(update={"proveedor": movidas[id(oferta)].destino}), True) if id(oferta) in movidas
        else (oferta, False)
        for oferta in resultado.ofertas
    ]
    # A moved offer whose destination already has that price in the renglon is the one dropped; the
    # offer read under the destination (or the first moved one) stays.
    vistas = {_clave(oferta) for oferta, movida in nuevas if not movida}
    ofertas, duplicadas = [], set()
    for (oferta, movida), original in zip(nuevas, resultado.ofertas):
        if movida:
            clave = _clave(oferta)
            if clave in vistas:
                duplicadas.add(id(original))
                continue
            vistas.add(clave)
        ofertas.append(oferta)
    problemas = [_aviso(c, resultado.bloque, id(c.oferta) in duplicadas, bloqueadas.get(id(c.oferta)))
                 for c in corridas]
    return CorreccionColumnas(resultado.model_copy(update={"ofertas": ofertas}), problemas)


def _bloqueadas(
    bloque: Bloque, resultado: ResultadoBloque, perfil: Optional[PerfilEstructura], corridas: list[ColumnaCorrida],
) -> dict[int, OfertaExtraida]:
    """id of each flagged offer whose move is blocked -> the destination's offer at a foreign price (module
    doc, S13). Fixed point: a blocked offer stays under its source and may block a move into it."""
    con_destino = [c for c in corridas if c.destino is not None]
    if not con_destino:
        return {}
    proveedores = bloque.proveedores if bloque.proveedores is not None else (perfil.proveedores if perfil else [])
    mapa = mapa_de_columnas(f"{bloque.contexto}\n{bloque.texto}", list(proveedores), bloque.encabezados_por_bandas,
                            bloque.columnas_por_posicion)
    bloqueadas: dict[int, OfertaExtraida] = {}
    while True:
        se_van = {id(c.oferta) for c in con_destino if id(c.oferta) not in bloqueadas}
        nuevas = {}
        for corrida in con_destino:
            if id(corrida.oferta) in bloqueadas:
                continue
            del_renglon = mapa.get(corrida.renglon, {})
            propias = {_centavos_de_celda(texto) for texto in del_renglon.get(corrida.destino, [])} - {None}
            for oferta in resultado.ofertas:
                if (id(oferta) in se_van or oferta.hoja != corrida.oferta.hoja
                        or normalizar_renglon(oferta.renglon) != corrida.renglon
                        or _proveedor_del_mapa(oferta.proveedor, del_renglon) != corrida.destino):
                    continue
                centavos = _centavos_de_celda(oferta.precio)
                if centavos is not None and centavos not in propias:
                    nuevas[id(corrida.oferta)] = oferta
                    break
        if not nuevas:
            return bloqueadas
        bloqueadas.update(nuevas)
