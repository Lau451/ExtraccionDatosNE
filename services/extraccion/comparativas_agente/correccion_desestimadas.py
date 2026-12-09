"""Desestimada without a note (task 2.2e, odd/tasks/comparativas-2-2e-desestimada-sin-nota.md S3-S5).

On one block's final reading: a `desestimada` offer needs desestimación text for its renglón in the block's
source text (contexto + texto). The text is the prompt's words (desestimada, rechazada, descalificada), matched as
"desestim", "rechaz" and "descalific" with accents stripped and casefolded. A line holding it that is a pipe-table
row of a known renglón (analizador._renglon_de_fila) anchors that renglón only; any other line holding it (free
text, a PDF line, a header row, the page header, a row whose first cell is empty: a continuation or a merged
renglón cell) anchors every renglón of the block.

Every unanchored `desestimada` offer loses the flag, every other field as read, and each corrected renglón leaves
one "desestimada_sin_nota" problem with severity "advertencia". Never an error: no reprocess and no model call
(user 2026-12-08: "Corregir y advertir (sin llamadas)"). A block without source text, or without unanchored
offers, is returned unchanged (the same object).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

from .analizador import _celdas, _renglon_de_fila
from .extractor import normalizar_renglon
from .modelos import Bloque, OfertaExtraida, Problema, ResultadoBloque

_DESESTIMACION = re.compile(r"desestim|rechaz|descalific")


@dataclass(frozen=True)
class CorreccionDesestimadas:
    resultado: ResultadoBloque                               # the corrected reading; the same object when unchanged
    problemas: list[Problema] = field(default_factory=list)  # one desestimada_sin_nota warning per corrected renglón


def _con_desestimacion(linea: str) -> bool:
    sin_acentos = "".join(c for c in unicodedata.normalize("NFKD", linea) if not unicodedata.combining(c))
    return _DESESTIMACION.search(sin_acentos.casefold()) is not None


def _anclados(bloque: Bloque) -> Optional[set[str]]:
    """Normalized renglones whose row holds desestimación text; None when a line outside the rows of a known
    renglón holds it (every renglón of the block is anchored)."""
    anclados: set[str] = set()
    for linea in f"{bloque.contexto}\n{bloque.texto}".splitlines():
        if not _con_desestimacion(linea):
            continue
        limpia = linea.strip()
        renglon = None
        if len(limpia) > 1 and limpia.startswith("|") and limpia.endswith("|"):
            celdas = _celdas(limpia)
            if celdas and celdas[0]:   # an empty first cell continues a renglón above it
                renglon = _renglon_de_fila(celdas)
        if renglon is None:
            return None
        anclados.add(renglon)
    return anclados


def _aviso(renglon: str, indice: int, ofertas: list[OfertaExtraida]) -> Problema:
    donde = f"Renglón {renglon}" if renglon else "Un renglón sin número"
    proveedores = ", ".join(o.proveedor for o in ofertas)
    if len(ofertas) == 1:
        cuantas, verbo = "1 oferta marcada desestimada", "se incluye"
    else:
        cuantas, verbo = f"{len(ofertas)} ofertas marcadas desestimadas", "se incluyen"
    return Problema(
        tipo="desestimada_sin_nota", severidad="advertencia", bloque=indice, renglon=renglon or None,
        detalle=f"{donde} del bloque {indice}: {cuantas} ({proveedores}) sin nota de desestimación en el "
                f"documento; {verbo}",
    )


def corregir_desestimadas(bloque: Bloque, resultado: ResultadoBloque) -> CorreccionDesestimadas:
    """The block's reading with its unanchored desestimada offers included (module doc) and their warnings."""
    if not bloque.texto.strip() or not any(o.desestimada for o in resultado.ofertas):
        return CorreccionDesestimadas(resultado)
    anclados = _anclados(bloque)
    if anclados is None:
        return CorreccionDesestimadas(resultado)
    corregidas: dict[str, list[OfertaExtraida]] = {}
    ofertas = []
    for oferta in resultado.ofertas:
        renglon = normalizar_renglon(oferta.renglon) if oferta.renglon.strip() else ""
        if oferta.desestimada and renglon not in anclados:
            corregidas.setdefault(renglon, []).append(oferta)
            oferta = oferta.model_copy(update={"desestimada": False})
        ofertas.append(oferta)
    if not corregidas:
        return CorreccionDesestimadas(resultado)
    return CorreccionDesestimadas(
        resultado.model_copy(update={"ofertas": ofertas}),
        [_aviso(renglon, resultado.bloque, del_renglon) for renglon, del_renglon in corregidas.items()],
    )
