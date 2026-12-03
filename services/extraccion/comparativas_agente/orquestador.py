"""Minimal orchestrator (design.md sections 1 and 3.8, task 1.11).

parse_document_fragmentos -> analizar_estructura -> cortar_en_bloques -> extraer_bloques ->
aplicar_postproceso, plus the trace of what was used. Stage 1 only: no validators (2.1, 2.2), no
reprocessing (2.3), no format memory (3.x), and the trace is returned, not persisted (2.5).

- Every extractor problem (today only bloque_sin_extraer) is a warning: the caller ends the
  extraction in partial with them (task 0.4).
- No included offer left fails as the previous flow does (json.JSONDecodeError "No offer with a
  valid price in the document"): the extraction ends in failed (design 3.8).
- The analyzer's errors (AnalisisEstructuraError, Gemini errors) propagate: there is no profile
  to cut or extract with.
- Pages whose prices the parser lost (Fragmento.precios_perdidos, task 1.33a) go to the trace
  only: no warning and no reprocessing.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .analizador import analizar_estructura
from .bloques import cortar_en_bloques
from .extractor import extraer_bloques
from .modelos import OfertaProcesada, Traza
from .postproceso import CRITERIOS_OFERTA_VERSION, MARCAS_TIPEO_VERSION, aplicar_postproceso

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResultadoAgente:
    ofertas: list[OfertaProcesada]   # every offer after the post-process, in reading order
    advertencias: list[str]          # one per extractor problem; non-empty means partial
    proveedores: list[str]           # the profile's list, as written
    traza: Traza
    huella: str                      # structural fingerprint of the document (design 3.2)
    marcas_tipeo: str                # MARCAS_TIPEO_V<n>; Traza has no field for it yet


def ejecutar(ruta_archivo: Path, instrucciones_cliente: Optional[str] = None) -> ResultadoAgente:
    """Extract a comparativa with the agent.

    Raises:
        json.JSONDecodeError: no included offer is left.
        AnalisisEstructuraError, GeminiTruncationError, Gemini API errors: from the analyzer.
        UnsupportedFormatError, ParserError, FileNotFoundError: from the parser.
    """
    # Lazy import, as robot_comparativas: parsers loads the heavy document libraries.
    from services.extraccion.parsers import parse_document_fragmentos  # noqa: PLC0415

    fragmentos = parse_document_fragmentos(ruta_archivo)
    analisis = analizar_estructura(fragmentos)
    perfil = analisis.perfil
    bloques = cortar_en_bloques(fragmentos, perfil)
    extraccion = extraer_bloques(bloques, perfil, instrucciones_cliente)
    # The brand decision comes from the document headers, not from the profile's roles (task 1.29).
    columna_de_marca = analisis.senales.columna_de_marca
    # An adjudication block gives its brand only to the awarded offer (task 1.31).
    adjudicaciones = list(analisis.senales.adjudicaciones)
    # A provider with a 5% column has one offer, at the 5% price (CO-12, task 2.0e).
    precios_5 = list(analisis.senales.precios_5)
    ofertas = aplicar_postproceso(
        extraccion.ofertas, perfil, columna_de_marca=columna_de_marca, adjudicaciones=adjudicaciones,
        precios_5=precios_5,
    )

    incluidas = sum(oferta.incluida for oferta in ofertas)
    logger.info(
        "Agente: %d bloques, %d ofertas (%d incluidas), %d problemas",
        len(bloques), len(ofertas), incluidas, len(extraccion.problemas),
    )
    if not incluidas:
        raise json.JSONDecodeError("No offer with a valid price in the document", "", 0)
    precios_perdidos = {
        fragmento.paginas[0]: fragmento.precios_perdidos
        for fragmento in fragmentos
        if fragmento.precios_perdidos and fragmento.paginas
    }

    return ResultadoAgente(
        ofertas=ofertas,
        advertencias=[problema.detalle for problema in extraccion.problemas],
        proveedores=list(perfil.proveedores),
        traza=Traza(
            prompt_base=extraccion.version_prompt,
            criterios=CRITERIOS_OFERTA_VERSION,
            capas=list(extraccion.capas),
            problemas=list(extraccion.problemas),
            columna_de_marca=columna_de_marca,
            precios_perdidos=precios_perdidos,
            adjudicaciones=adjudicaciones,
            precios_5=precios_5,
        ),
        huella=analisis.huella,
        marcas_tipeo=MARCAS_TIPEO_VERSION,
    )
