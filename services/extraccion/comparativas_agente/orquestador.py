"""Orchestrator (design.md sections 1 and 3.8, tasks 1.11 and 2.3).

parse_document_fragmentos -> analizar_estructura -> cortar_en_bloques -> extraer_bloques ->
aplicar_postproceso -> validators (3.6) -> reprocess of the blocks with problems, plus the trace of
what was used. The format memory is only looked up (3.3, below), and the trace is returned, not persisted (2.5).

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
  valid price in the document"): the extraction ends in failed (design 3.8). On the vision path the
  message also names the reader problems, the only trace of the cause there.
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
- Desestimada without a note (task 2.2e, correccion_desestimadas): in the same final step and before the
  shifted columns, each kept reading's `desestimada` offers whose renglón has no desestimación text in the
  block lose the flag, with one desestimada_sin_nota warning per renglón. Same rules as the shifted columns:
  no model call, never a round, not in Traza.reprocesos; a block whose check raises keeps its reading with a
  desestimada_sin_nota warning, and a failed re-evaluation keeps the uncorrected result with that warning on
  each block it had changed.
- Loose quotations (odd comparativas-presupuestos-sueltos T2): a PDF or image whose profile is
  presupuestos_sueltos is read from its page images (lector_vision) instead of cut and extracted by blocks;
  its offers take the same post-process. No validators and no reprocess (they read the blocks' text); the
  reader's bloque_sin_extraer problems are warnings as the extractor's. The providers are the ones read,
  in order; the trace has prompt_base PROMPT_VISION_V<n>, no capas and Traza.vision. Every other class and
  format keeps the block path.
- Known format (task 3.3, odd comparativas-3-3-formato-conocido): the analysis always runs. With a droguería
  and a Supabase client, once the huella is known (both paths) the format memory is looked up
  (memoria.recuperar, doc_type comparativa, cliente_id only a priority hint); its active format id goes to
  Traza.formato_documento_id and the memory travels on ResultadoAgente.memoria. An inactive format is not found (recuperar filters activo). A failed lookup is a warning and
  the extraction goes on with no memory. Without a droguería or a client nothing is looked up.
  A document without any header has no huella (None, odd comparativas-3-5b-huella S2) and ResultadoAgente.huella
  is None: the memory is still looked up with huella None (task 3.7 S4), so it finds no format by huella.
- Similar format (task 3.7, odd comparativas-3-7-similitud), OFF since task 3.8 (memoria.SIMILITUD_ACTIVA False:
  recuperar gets no embedder, so no embedding call and no lookup). When on, recuperar gets
  embeber=embeddings.embeber_descripcion;
  when the huella finds no active format (or there is no huella) it retrieves the most similar active format's
  lessons (nivel similitud) and examples above the threshold. Traza.formato_documento_id stays the huella's and
  Traza.formato_similar records the similar format (id, similitud), on both paths. A failed embedding or
  similarity lookup leaves no similarity and never blocks (memoria logs it). Traza.embedding and
  Traza.embedding_modelo carry the vector recuperar computed and its model (task 3.7 T3b, S7), on both paths,
  only when the embedding succeeded; validation copies them onto the format it inserts.
- Memory in the prompt (task 3.4, odd comparativas-3-4-capas-memoria): the memory goes to extraer_bloques and
  to every reprocess round (layers 4 and 5, prompt_builder.memoria_en_prompt); Traza.lecciones keeps id,
  version and nivel of the lessons put in the prompt and Traza.ejemplos the ids of the examples, both empty
  when none. The vision path gets the lessons only (no examples) and records no examples.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional, Sequence
from uuid import UUID

from . import embeddings
from . import memoria as memoria_formatos
from .analizador import analizar_estructura
from .bloques import cortar_en_bloques
from .correccion_columnas import corregir_columnas
from .correccion_desestimadas import corregir_desestimadas
from .extractor import extraer_bloques, normalizar_renglon, unir_resultados
from .lector_vision import EXTENSIONES as EXTENSIONES_VISION
from .lector_vision import PROMPT_VISION_VERSION, leer_presupuestos
from .memoria import MemoriaRecuperada
from .modelos import (
    MAX_RONDAS_REPROCESO,
    Bloque,
    LeccionUsada,
    OfertaExtraida,
    OfertaProcesada,
    PerfilEstructura,
    Problema,
    ProblemaRonda,
    ResultadoBloque,
    RondaBloque,
    TipoProblema,
    Traza,
)
from .postproceso import CRITERIOS_OFERTA_VERSION, MARCAS_TIPEO_VERSION, aplicar_postproceso
from .prompt_builder import memoria_en_prompt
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
    huella: Optional[str]            # structural fingerprint of the document (design 3.2); None: no header
    marcas_tipeo: str                # MARCAS_TIPEO_V<n>; Traza has no field for it yet
    perfil: Optional[PerfilEstructura] = None   # the analyzer's profile (the trace keeps it without providers)
    memoria: Optional[MemoriaRecuperada] = None  # the format memory found (task 3.3), for task 3.4


_DOC_TYPE = "comparativa"


def _lecciones_usadas(lecciones: Sequence[memoria_formatos.LeccionRecuperada]) -> list[LeccionUsada]:
    return [LeccionUsada(id=l.id, version=l.version, nivel=l.nivel) for l in lecciones]


def _cliente_id_como_pista(cliente_id: Optional[str]) -> Optional[str]:
    """The upload's cliente_id when it is a UUID, else None: it is a free form field and a non-UUID would make
    the lookup's cliente_id filter fail in PostgREST, losing the whole format recognition (3.3 verify)."""
    if cliente_id is None:
        return None
    try:
        return str(UUID(cliente_id.strip()))
    except (ValueError, AttributeError):
        logger.warning("Agente: el cliente_id %r no es un UUID, se busca la memoria sin la pista del cliente",
                       cliente_id)
        return None


def _recuperar_memoria(
    analisis: Any, *, drogueria_id: Optional[str], cliente_id: Optional[str], client: Any,
) -> Optional[MemoriaRecuperada]:
    """The memory of the analyzed document, or None without a droguería or a client, or when the lookup fails
    (logged as a warning: it never blocks the extraction). A document with no header (huella None, odd
    comparativas-3-5b-huella S2) is still looked up: no format by huella, the similarity may find one (task 3.7
    S4)."""
    if drogueria_id is None or client is None:
        return None
    if analisis.huella is None:
        logger.info("Agente: el documento no tiene encabezados, no hay huella: se busca la memoria por similitud")
    cliente_id = _cliente_id_como_pista(cliente_id)
    try:
        return memoria_formatos.recuperar(
            client, drogueria_id=drogueria_id, doc_type=_DOC_TYPE, huella=analisis.huella,
            perfil=analisis.perfil, cliente_id=cliente_id,
            embeber=embeddings.embeber_descripcion if memoria_formatos.SIMILITUD_ACTIVA else None,
        )
    except Exception as exc:  # noqa: BLE001 -- any lookup failure degrades to no memory (S3)
        logger.warning("Agente: no se pudo recuperar la memoria del formato (huella %s), se sigue sin ella — %s: %s",
                       analisis.huella, type(exc).__name__, exc)
        return None


def ejecutar(
    ruta_archivo: Path,
    instrucciones_cliente: Optional[str] = None,
    *,
    drogueria_id: Optional[str] = None,
    cliente_id: Optional[str] = None,
    client: Any = None,
) -> ResultadoAgente:
    """Extract a comparativa with the agent. drogueria_id and client (service_role Supabase) enable the
    format memory lookup; cliente_id is only its priority hint (module doc).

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
    memoria = _recuperar_memoria(analisis, drogueria_id=drogueria_id, cliente_id=cliente_id, client=client)
    formato_documento_id = memoria.formato_id if memoria is not None else None
    if perfil.clase_documento == "presupuestos_sueltos" and ruta_archivo.suffix.lower() in EXTENSIONES_VISION:
        return _ejecutar_vision(ruta_archivo, instrucciones_cliente, analisis, fragmentos, memoria)
    bloques = cortar_en_bloques(fragmentos, perfil)
    extraccion = extraer_bloques(bloques, perfil, instrucciones_cliente, memoria=memoria)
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
        memoria=memoria,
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
    precios_perdidos = _precios_perdidos(fragmentos)
    capas = sorted(set(extraccion.capas) | reproceso.capas)
    # The same selection every prompt used (S8); recorded only when its layer went into a prompt.
    en_prompt = memoria_en_prompt(memoria)

    return ResultadoAgente(
        ofertas=ofertas,
        advertencias=advertencias,
        proveedores=list(perfil.proveedores),
        traza=Traza(
            prompt_base=extraccion.version_prompt,
            criterios=CRITERIOS_OFERTA_VERSION,
            formato_documento_id=formato_documento_id,
            formato_similar=memoria.formato_similar if memoria is not None else None,
            embedding=memoria.embedding if memoria is not None else None,
            embedding_modelo=memoria.embedding_modelo if memoria is not None else None,
            capas=capas,
            lecciones=_lecciones_usadas(en_prompt.lecciones) if 4 in capas else [],
            ejemplos=[ejemplo.id for ejemplo in en_prompt.ejemplos] if 5 in capas else [],
            problemas=problemas,
            rondas=reproceso.rondas,
            reprocesos=reproceso.historial,
            columna_de_marca=columna_de_marca,
            precios_perdidos=precios_perdidos,
            adjudicaciones=adjudicaciones,
            precios_5=precios_5,
            clase_documento=perfil.clase_documento,
            marca_en=perfil.marca_en,
            hojas=perfil.hojas,
        ),
        huella=analisis.huella,
        marcas_tipeo=MARCAS_TIPEO_VERSION,
        perfil=perfil,
        memoria=memoria,
    )


def _precios_perdidos(fragmentos: Sequence[Any]) -> dict[int, int]:
    return {
        fragmento.paginas[0]: fragmento.precios_perdidos
        for fragmento in fragmentos
        if fragmento.precios_perdidos and fragmento.paginas
    }


def _ejecutar_vision(
    ruta_archivo: Path, instrucciones_cliente: Optional[str], analisis: Any, fragmentos: Sequence[Any],
    memoria: Optional[MemoriaRecuperada] = None,
) -> ResultadoAgente:
    """A presupuestos_sueltos PDF or image (module doc)."""
    perfil, senales = analisis.perfil, analisis.senales
    # Lessons only: an example is a text table fragment, unlike a page image (S6).
    lecciones = memoria_en_prompt(MemoriaRecuperada(lecciones=memoria.lecciones) if memoria else None).lecciones
    lectura = leer_presupuestos(ruta_archivo, perfil, instrucciones_cliente, lecciones=lecciones)
    ofertas = aplicar_postproceso(
        lectura.ofertas, perfil, columna_de_marca=senales.columna_de_marca,
        adjudicaciones=list(senales.adjudicaciones), precios_5=list(senales.precios_5),
    )
    incluidas = sum(oferta.incluida for oferta in ofertas)
    logger.info("Agente (visión): %d páginas en %d tramos, %d ofertas (%d incluidas), %d problemas",
                lectura.traza.paginas, len(lectura.traza.tramos), len(ofertas), incluidas, len(lectura.problemas))
    if not incluidas:
        # A vision document has no block path to fall back to: the reader problems (quota, truncation,
        # render) are the cause, so the failed extraction names them (odd presupuestos sueltos T8, S13).
        mensaje = "No offer with a valid price in the document"
        if lectura.problemas:
            mensaje += ". Vision reading problems: " + " | ".join(p.detalle for p in lectura.problemas)
        raise json.JSONDecodeError(mensaje, "", 0)
    return ResultadoAgente(
        ofertas=ofertas,
        advertencias=[p.detalle for p in lectura.problemas],
        proveedores=list(dict.fromkeys(oferta.proveedor for oferta in lectura.ofertas)),
        traza=Traza(
            prompt_base=PROMPT_VISION_VERSION,
            criterios=CRITERIOS_OFERTA_VERSION,
            formato_documento_id=memoria.formato_id if memoria is not None else None,
            formato_similar=memoria.formato_similar if memoria is not None else None,
            embedding=memoria.embedding if memoria is not None else None,
            embedding_modelo=memoria.embedding_modelo if memoria is not None else None,
            lecciones=_lecciones_usadas(lecciones),
            problemas=lectura.problemas,
            columna_de_marca=senales.columna_de_marca,
            precios_perdidos=_precios_perdidos(fragmentos),
            adjudicaciones=list(senales.adjudicaciones),
            precios_5=list(senales.precios_5),
            clase_documento=perfil.clase_documento,
            marca_en=perfil.marca_en,
            hojas=perfil.hojas,
            vision=lectura.traza,
        ),
        huella=analisis.huella,
        marcas_tipeo=MARCAS_TIPEO_VERSION,
        perfil=perfil,
        memoria=memoria,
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
    memoria: Optional[MemoriaRecuperada] = None,
) -> Reproceso:
    """Validate the first pass and re-extract the blocks with errors, round by round (module doc). memoria
    gives every round the first pass's layers 4 and 5 (task 3.4 S5)."""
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
            posiciones=_posiciones(actual.resultados), memoria=memoria,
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
    reproceso.evaluacion = _corregir_lecturas(actual, perfil, postprocesar, por_indice)
    return reproceso


def _correcciones(perfil: PerfilEstructura) -> list[tuple[TipoProblema, str, Callable[[Bloque, ResultadoBloque], Any]]]:
    """The final corrections in the order they apply to one block's reading: (warning type, what they revise,
    corrector). Looked up on each call so a patched module function is the one used."""
    return [
        ("desestimada_sin_nota", "desestimadas", lambda bloque, resultado: corregir_desestimadas(bloque, resultado)),
        ("columna_corrida", "columnas", lambda bloque, resultado: corregir_columnas(bloque, resultado, perfil)),
    ]


def _corregir_lecturas(
    actual: _Evaluacion, perfil: PerfilEstructura, postprocesar: Postproceso, por_indice: dict[int, Bloque],
) -> _Evaluacion:
    """The final state with each block's reading corrected (module doc): desestimada offers without a note
    included (task 2.2e, correccion_desestimadas), then the shifted offers moved (task 2.2d T5). The corrected
    readings are post-processed and validated again, then each block's correction warnings are appended (over
    the union of the blocks with problems and with warnings, task 2.2d T6 S14), in correction order.

    An unexpected exception in one correction of one block (2.2d S12, 2.2e S6) never aborts the document:
    that correction leaves the block's reading as it was, the error is logged and the block gets a warning
    of that correction's type naming the error class; its other correction and the other blocks run as
    usual. If the re-evaluation of the corrected readings raises (2.2d S16), the state stays as before the
    corrections, the error is logged and each corrected block gets, per correction that changed it, a
    warning naming the error class instead of its correction warnings; a correction of that block that
    raised keeps its own failure warning, and one that did not change it keeps its warnings, in correction
    order. The merged problems are keyed in block index
    order (S18)."""
    corregidos: dict[int, ResultadoBloque] = {}
    avisos: dict[int, list[Problema]] = {}
    cambios: dict[int, list[tuple[TipoProblema, str]]] = {}   # block -> the corrections that changed it
    fallas: dict[int, dict[str, Problema]] = {}                # block -> what -> its check's failure warning
    propios: dict[int, dict[str, list[Problema]]] = {}         # block -> what -> the warnings its check returned
    for resultado in actual.resultados:
        indice, lectura = resultado.bloque, resultado
        for tipo, que, corregir in _correcciones(perfil):
            try:
                correccion = corregir(por_indice[indice], lectura)
            except Exception as error:  # noqa: BLE001 - one block's check must not abort the document (S12)
                logger.exception("Agente: no se pudo revisar las %s del bloque %d", que, indice)
                falla = Problema(
                    tipo=tipo, severidad="advertencia", bloque=indice, renglon=None,
                    detalle=(f"No se pudo revisar las {que} del bloque {indice} ({type(error).__name__}): "
                             f"las ofertas quedan como se leyeron"))
                fallas.setdefault(indice, {})[que] = falla
                avisos.setdefault(indice, []).append(falla)
                continue
            if correccion.resultado is not lectura:
                lectura = correccion.resultado
                cambios.setdefault(indice, []).append((tipo, que))
            propios.setdefault(indice, {})[que] = list(correccion.problemas)
            avisos.setdefault(indice, []).extend(correccion.problemas)
        if lectura is not resultado:
            corregidos[indice] = lectura
    avisos = {indice: lista for indice, lista in avisos.items() if lista}
    if not avisos:
        return actual
    final = actual
    if corregidos:
        try:
            final = _rearmar(actual, corregidos, perfil, postprocesar, por_indice)
        except Exception as error:  # noqa: BLE001 - the correction must not abort the document (S16)
            aplicadas = {que for indice in corregidos for _, que in cambios[indice]}
            ques = [que for _, que, _ in _correcciones(perfil) if que in aplicadas]
            logger.exception("Agente: no se pudo aplicar la corrección de %s de los bloques %s",
                             " y ".join(ques), sorted(corregidos))
            for indice in corregidos:
                avisos[indice] = []
                for tipo, que, _ in _correcciones(perfil):
                    if que in fallas.get(indice, {}):
                        avisos[indice].append(fallas[indice][que])
                    elif (tipo, que) in cambios[indice]:
                        avisos[indice].append(Problema(
                            tipo=tipo, severidad="advertencia", bloque=indice, renglon=None,
                            detalle=(f"No se pudo aplicar la corrección de {que} del bloque {indice} "
                                     f"({type(error).__name__}): las ofertas quedan como se leyeron")))
                    else:   # it left the reading as it was: its warnings still hold (review R3-001)
                        avisos[indice].extend(propios.get(indice, {}).get(que, []))
    indices = sorted({*final.problemas, *avisos})
    problemas = {indice: [*final.problemas.get(indice, []), *avisos.get(indice, [])] for indice in indices}
    return _Evaluacion(final.resultados, final.ofertas, problemas)
