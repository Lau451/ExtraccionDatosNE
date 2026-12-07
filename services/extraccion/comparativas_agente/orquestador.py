"""Orchestrator (design.md sections 1 and 3.8, tasks 1.11 and 2.3).

parse_document_fragmentos -> analizar_estructura -> cortar_en_bloques -> extraer_bloques ->
aplicar_postproceso -> validators (3.6) -> reprocess of the blocks with problems, plus the trace of
what was used. No format memory (3.x) yet, and the trace is returned, not persisted (2.5).

- Reprocess (task 2.3, odd/tasks/comparativas-2-3-reproceso.md): after the post-process the error
  rules (validar_bloque, with the document context) and the per-block warnings run on every block.
  A block with a severity "error" problem (cobertura, duplicado, esquema, or the extractor's
  bloque_sin_extraer) is extracted again with its problems in prompt layer 6, at most
  MAX_RONDAS_REPROCESO times. Only a block whose round replaced its reading and that still has
  errors goes to the next round: after a "conserva" round the next request would be identical (same
  kept reading, same problems), so the block stops (task 2.3 S8). A re-extraction replaces the kept reading only when it has fewer errors and no new
  problem (a (tipo, renglon) absent from the kept reading, escala_precio aside); otherwise the
  kept reading stays. After a replacement the union, post-process and document context are
  rebuilt. Warnings and the informative rules (REGLAS_INFORMATIVAS) never trigger a reprocess, and
  the document-level warnings (escala de precio, desplazamiento) run only on the final offers.
  PerfilEstructura.confianza is never read. Traza.rondas and Traza.reprocesos keep, per reprocessed
  block, every reading (errors, problems) and decision.
- Every extractor problem (today only bloque_sin_extraer) of the kept readings is a warning: the
  caller ends the extraction in partial with them (task 0.4). Validator findings (errors left after
  the rounds and warnings, escala included) go to Traza.problemas only: task 2.3 changes neither
  the advertencias nor the status.
- No included offer left fails as the previous flow does (json.JSONDecodeError "No offer with a
  valid price in the document"): the extraction ends in failed (design 3.8).
- The analyzer's errors (AnalisisEstructuraError, Gemini errors) propagate: there is no profile
  to cut or extract with.
- Pages whose prices the parser lost (Fragmento.precios_perdidos, task 1.33a) go to the trace
  only: no warning and no reprocessing.
- Shifted columns (task 2.2d T5, correccion_columnas): once the rounds are decided, the last step of
  validar_y_reprocesar moves each kept reading's offers that sit in another provider's column of the
  block's table (validadores.columnas_corridas, one destination) and rebuilds the union, post-process
  and validators on the corrected readings. The model requests are those of the rounds, so they and
  the model cache keys do not change. Its columna_corrida warnings join the block's problems after the
  re-evaluation (Traza.problemas); they never trigger a round and are not in Traza.reprocesos. A
  block whose check raises keeps its reading with a columna_corrida warning (task 2.2d T6, S12); if the
  re-evaluation of the corrected readings raises, the document keeps its uncorrected result and each block
  that had moves gets a columna_corrida warning instead (task 2.2d T7, S16). The warnings are merged in
  block index order (S18).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence

from .analizador import analizar_estructura
from .bloques import cortar_en_bloques
from .correccion_columnas import corregir_columnas
from .extractor import extraer_bloques, normalizar_renglon, unir_resultados
from .modelos import (
    MAX_RONDAS_REPROCESO,
    Bloque,
    OfertaExtraida,
    OfertaProcesada,
    PerfilEstructura,
    Problema,
    ProblemaRonda,
    ResultadoBloque,
    RondaBloque,
    Traza,
)
from .postproceso import CRITERIOS_OFERTA_VERSION, MARCAS_TIPEO_VERSION, aplicar_postproceso
from .validadores import (
    REGLAS_INFORMATIVAS,
    contexto_documento,
    validar_advertencias_bloque,
    validar_advertencias_ofertas,
    validar_bloque,
)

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

    def postprocesar(crudas: list[OfertaExtraida]) -> list[OfertaProcesada]:
        return aplicar_postproceso(
            crudas, perfil, columna_de_marca=columna_de_marca, adjudicaciones=adjudicaciones, precios_5=precios_5,
        )

    reproceso = validar_y_reprocesar(
        bloques, perfil, instrucciones_cliente, extraccion.resultados, extraccion.ofertas, postprocesar,
    )
    ofertas = reproceso.ofertas
    problemas = reproceso.problemas_finales(perfil)
    # The extractor's problems of the kept readings, as before task 2.3: validator findings go to the
    # trace only and never change the status (parent L4).
    advertencias = [p.detalle for resultado in reproceso.resultados for p in resultado.problemas]

    incluidas = sum(oferta.incluida for oferta in ofertas)
    logger.info(
        "Agente: %d bloques, %d ofertas (%d incluidas), %d problemas, %d bloques reprocesados",
        len(bloques), len(ofertas), incluidas, len(problemas), len(reproceso.rondas),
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
        advertencias=advertencias,
        proveedores=list(perfil.proveedores),
        traza=Traza(
            prompt_base=extraccion.version_prompt,
            criterios=CRITERIOS_OFERTA_VERSION,
            capas=sorted(set(extraccion.capas) | reproceso.capas),
            problemas=problemas,
            rondas=reproceso.rondas,
            reprocesos=reproceso.historial,
            columna_de_marca=columna_de_marca,
            precios_perdidos=precios_perdidos,
            adjudicaciones=adjudicaciones,
            precios_5=precios_5,
        ),
        huella=analisis.huella,
        marcas_tipeo=MARCAS_TIPEO_VERSION,
    )


# ---------------------------------------------------------------------------
# Validators and reprocess (task 2.3)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Evaluacion:
    """One state of the document: the kept reading of every block, its post-processed offers and each
    block's problems (the extractor's, then the error rules', then the per-block warnings')."""

    resultados: list[ResultadoBloque]
    ofertas: list[OfertaProcesada]
    problemas: dict[int, list[Problema]]  # block index -> its problems


def _evaluar(
    por_indice: dict[int, Bloque], resultados: list[ResultadoBloque], ofertas: list[OfertaProcesada],
    perfil: PerfilEstructura,
) -> _Evaluacion:
    """The per-block validators (reference wiring: scripts/validar_corrida_comparativas.py)."""
    bloques = [por_indice[resultado.bloque] for resultado in resultados]
    documento = contexto_documento(bloques, resultados, ofertas, perfil)
    problemas: dict[int, list[Problema]] = {}
    for bloque, resultado in zip(bloques, resultados):
        reglas = (validar_bloque(bloque, resultado, perfil, documento=documento)
                  + validar_advertencias_bloque(bloque, resultado, perfil, documento=documento))
        problemas[resultado.bloque] = list(resultado.problemas) + [
            p for regla in reglas if regla.regla not in REGLAS_INFORMATIVAS for p in regla.problemas]
    return _Evaluacion(list(resultados), list(ofertas), problemas)


def _errores(problemas: Sequence[Problema]) -> int:
    return sum(p.severidad == "error" for p in problemas)


def _claves(problemas: Sequence[Problema]) -> set[tuple[str, Optional[str]]]:
    """(tipo, renglon) of the problems that decide a replacement: escala_precio is informative."""
    return {(p.tipo, p.renglon) for p in problemas if p.tipo not in REGLAS_INFORMATIVAS}


def _lectura(indice: int, ronda: int, problemas: Sequence[Problema], decision: Optional[str] = None) -> RondaBloque:
    return RondaBloque(
        bloque=indice, ronda=ronda, errores=_errores(problemas), decision=decision,
        problemas=[ProblemaRonda(tipo=p.tipo, severidad=p.severidad, renglon=p.renglon) for p in problemas],
    )


def _posiciones(resultados: list[ResultadoBloque]) -> dict[int, int]:
    """Block index -> renglones of the blocks before it (the extractor's positional numbering)."""
    posiciones, total = {}, 0
    for resultado in resultados:
        posiciones[resultado.bloque] = total
        total += len(resultado.renglones or [])
    return posiciones


@dataclass
class Reproceso:
    """The final state of validar_y_reprocesar: the kept reading of every block and its offers."""

    evaluacion: _Evaluacion
    capas: set[int]
    rondas: dict[int, int]            # block index -> re-extractions (Traza.rondas)
    historial: list[RondaBloque]      # Traza.reprocesos

    @property
    def resultados(self) -> list[ResultadoBloque]:
        """The kept reading of every block, in block order (reprocessed ones merged in)."""
        return self.evaluacion.resultados

    @property
    def ofertas(self) -> list[OfertaProcesada]:
        """The post-processed offers of the kept readings (never a rejected candidate's)."""
        return self.evaluacion.ofertas

    def problemas_finales(self, perfil: PerfilEstructura) -> list[Problema]:
        """Every block's problems in block order, then the document-level warnings on the final offers."""
        evaluacion = self.evaluacion
        por_renglon: dict[tuple[Optional[str], str], int] = {}
        for resultado in evaluacion.resultados:
            for oferta in resultado.ofertas:
                por_renglon.setdefault((oferta.hoja, normalizar_renglon(oferta.renglon)), resultado.bloque)
        documento = validar_advertencias_ofertas(evaluacion.ofertas, perfil, por_renglon)
        return ([p for r in evaluacion.resultados for p in evaluacion.problemas[r.bloque]]
                + [p for regla in documento for p in regla.problemas])


Postproceso = Callable[[list[OfertaExtraida]], list[OfertaProcesada]]


def _rearmar(
    actual: _Evaluacion, nuevos: dict[int, ResultadoBloque], perfil: PerfilEstructura,
    postprocesar: Postproceso, por_indice: dict[int, Bloque],
) -> _Evaluacion:
    """The state with the given blocks' readings replaced: union, post-process and validators again."""
    resultados = [nuevos.get(r.bloque, r) for r in actual.resultados]
    crudas = unir_resultados(resultados, [por_indice[r.bloque] for r in resultados], perfil)
    return _evaluar(por_indice, resultados, postprocesar(crudas), perfil)


def validar_y_reprocesar(
    bloques: list[Bloque], perfil: PerfilEstructura, instrucciones: Optional[str],
    resultados: Sequence[ResultadoBloque], crudas: list[OfertaExtraida], postprocesar: Postproceso,
) -> Reproceso:
    """Validate the first pass and re-extract the blocks with errors, round by round (module doc)."""
    por_indice = {bloque.indice: bloque for bloque in bloques}
    actual = _evaluar(por_indice, list(resultados), postprocesar(crudas), perfil)
    reproceso = Reproceso(actual, set(), {}, [])
    candidatos: Optional[set[int]] = None   # blocks allowed in this round; None: every block (round 1)
    for ronda in range(1, MAX_RONDAS_REPROCESO + 1):
        con_errores = [r.bloque for r in actual.resultados if _errores(actual.problemas[r.bloque])
                       and (candidatos is None or r.bloque in candidatos)]
        if not con_errores:
            break
        if ronda == 1:
            reproceso.historial += [_lectura(i, 0, actual.problemas[i]) for i in con_errores]
        logger.info("Agente: ronda %d de reproceso, bloques %s", ronda, con_errores)
        nueva = extraer_bloques(
            [por_indice[i] for i in con_errores], perfil, instrucciones,
            problemas={i: actual.problemas[i] for i in con_errores}, ronda=ronda,
            posiciones=_posiciones(actual.resultados),
        )
        reproceso.capas |= set(nueva.capas)
        nuevos = {r.bloque: r for r in nueva.resultados if r.bloque in con_errores}
        candidata = _rearmar(actual, nuevos, perfil, postprocesar, por_indice)
        reemplazos = {}
        for indice in con_errores:
            antes, despues = actual.problemas[indice], candidata.problemas[indice]
            mejora = _errores(despues) < _errores(antes) and not _claves(despues) - _claves(antes)
            reproceso.historial.append(_lectura(indice, ronda, despues, "reemplaza" if mejora else "conserva"))
            reproceso.rondas[indice] = ronda
            if mejora and indice in nuevos:
                reemplazos[indice] = nuevos[indice]
        candidatos = set(reemplazos)   # a "conserva" block would repeat the same request (S8)
        if len(reemplazos) == len(con_errores):
            actual = candidata
        elif reemplazos:
            actual = _rearmar(actual, reemplazos, perfil, postprocesar, por_indice)
    reproceso.historial.sort(key=lambda lectura: (lectura.bloque, lectura.ronda))
    reproceso.evaluacion = _corregir_columnas(actual, perfil, postprocesar, por_indice)
    return reproceso


def _corregir_columnas(
    actual: _Evaluacion, perfil: PerfilEstructura, postprocesar: Postproceso, por_indice: dict[int, Bloque],
) -> _Evaluacion:
    """The final state with the shifted offers moved (task 2.2d T5, module doc): the corrected readings
    are post-processed and validated again, then each block's columna_corrida warnings are appended (over
    the union of the blocks with problems and with warnings, task 2.2d T6 S14).

    An unexpected exception mapping or correcting one block (S12) never aborts the document: the block
    keeps its reading, the error is logged and the block gets a columna_corrida warning naming the error
    class; the other blocks are corrected as usual. If the re-evaluation of the corrected readings raises
    (S16), the state stays as before the correction, the error is logged and each block that had moves
    gets a columna_corrida warning naming the error class instead of its move warnings. The merged
    problems are keyed in block index order (S18)."""
    corregidos: dict[int, ResultadoBloque] = {}
    avisos: dict[int, list[Problema]] = {}
    for resultado in actual.resultados:
        try:
            correccion = corregir_columnas(por_indice[resultado.bloque], resultado, perfil)
        except Exception as error:  # noqa: BLE001 - one block's check must not abort the document (S12)
            logger.exception("Agente: no se pudo revisar las columnas del bloque %d", resultado.bloque)
            avisos[resultado.bloque] = [Problema(
                tipo="columna_corrida", severidad="advertencia", bloque=resultado.bloque, renglon=None,
                detalle=(f"No se pudo revisar las columnas del bloque {resultado.bloque} "
                         f"({type(error).__name__}): las ofertas quedan como se leyeron"))]
            continue
        if correccion.resultado is not resultado:
            corregidos[resultado.bloque] = correccion.resultado
        if correccion.problemas:
            avisos[resultado.bloque] = correccion.problemas
    if not avisos:
        return actual
    final = actual
    if corregidos:
        try:
            final = _rearmar(actual, corregidos, perfil, postprocesar, por_indice)
        except Exception as error:  # noqa: BLE001 - the correction must not abort the document (S16)
            logger.exception("Agente: no se pudo aplicar la corrección de columnas de los bloques %s",
                             sorted(corregidos))
            for indice in corregidos:
                avisos[indice] = [Problema(
                    tipo="columna_corrida", severidad="advertencia", bloque=indice, renglon=None,
                    detalle=(f"No se pudo aplicar la corrección de columnas del bloque {indice} "
                             f"({type(error).__name__}): las ofertas quedan como se leyeron"))]
    indices = sorted({*final.problemas, *avisos})
    problemas = {indice: [*final.problemas.get(indice, []), *avisos.get(indice, [])] for indice in indices}
    return _Evaluacion(final.resultados, final.ofertas, problemas)
