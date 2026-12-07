"""Shifted-column correction (task 2.2d T5, odd/tasks/comparativas-2-2d-columnas-corridas.md S9).

On one block's final reading: every offer validadores.columnas_corridas flags with exactly one
destination provider (the only other provider of the column map whose cell in that renglon holds the
offered price) moves to that provider, price unchanged. The flags are computed on the reading as it was,
so the moves of one renglon apply together (a shifted run moves as a whole). The moved offer keeps every
other field as read (brand, note, alt, sheet): the post-process decides the brand afterwards as for any
offer (columna_de_marca, adjudications). When the destination then holds two offers of that renglon with
the same price (same sheet and alt flag), only the first in reading order stays: the one read under the
destination when there is one.

Each flagged offer leaves a "columna_corrida" problem with severity "advertencia": moved (renglon, price,
from and to providers) or, without a unique destination, kept as read. Never an error: no reprocess and
no model call. A block without a column map, or without flagged offers, is returned unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .extractor import _clave_proveedor, normalizar_renglon
from .modelos import Bloque, OfertaExtraida, PerfilEstructura, Problema, ResultadoBloque
from .postproceso import _precio_en_centavos
from .validadores import ColumnaCorrida, _detalle_corrida, columnas_corridas


@dataclass(frozen=True)
class CorreccionColumnas:
    resultado: ResultadoBloque                         # the corrected reading; the same object when unchanged
    problemas: list[Problema] = field(default_factory=list)   # one columna_corrida warning per flagged offer


def _clave(oferta: OfertaExtraida) -> tuple:
    precio = _precio_en_centavos(oferta.precio.replace("*", ""))
    return (oferta.hoja, normalizar_renglon(oferta.renglon), _clave_proveedor(oferta.proveedor), precio, oferta.alt)


def _aviso(corrida: ColumnaCorrida, indice: int, duplicada: bool = False) -> Problema:
    if corrida.destino is None:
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
    movidas = {id(c.oferta): c for c in corridas if c.destino is not None}
    if not movidas:
        return CorreccionColumnas(resultado, [_aviso(c, resultado.bloque) for c in corridas])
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
    problemas = [_aviso(c, resultado.bloque, id(c.oferta) in duplicadas) for c in corridas]
    return CorreccionColumnas(resultado.model_copy(update={"ofertas": ofertas}), problemas)
