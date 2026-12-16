"""Format recognition of the comparativas memory and calibration of its similarity threshold (comparativas-agente-
formatos task 3.8, odd comparativas-3-8-reconocimiento T1, S2-S4).

Usage (from the repository root):

    venv\\Scripts\\python -m scripts.reconocimiento_formatos_comparativas
        [--referencia DIR] [--control DIR] [--etiquetas FAMILIAS.json] [--salida REPORTE.json]
        [--umbrales 0.80,0.85,...] [--segunda-con-cache] [--texto {perfil,documento}]

Inputs: the supported files (linea_base_comparativas.EXTENSIONES) at the top level of the reference folder
(--referencia, default $COMPARATIVAS_REFERENCIA_DIR) and of the control folder (--control, default
$COMPARATIVAS_CONTROL_DIR), and the family labels (--etiquetas, default odd/mediciones/familias-comparativas.json:
{"documentos": {"<file name>": {"conjunto": "referencia"|"control", "familia": "F1".."F10"|null}},
"equivalentes": [["F5", "F10"]]}; the ground truth of odd/mediciones/huella-comparativas-3-6.md, S4).

No database: the memory is an in-memory list that follows memoria.guardar_formato / memoria.recuperar and the
similarity math of migration 0054 (cosine, top-1, at or above the threshold).

- Pass 1: every reference document is parsed once from a temporary working copy (the originals are never moved or
  changed; linea_base_comparativas.copia_de_trabajo) and analyzed with the current code
  (analizador.analizar_estructura) through the model cache <ref>/cache_modelo (linea_base_comparativas.CacheModelo
  and ClienteConCache: a miss calls Gemini and is stored). A document with a huella is "saved": documento, huella,
  family, description and the embedding of that description (embeddings.embeber_descripcion). As guardar_formato
  does, a huella already saved keeps the first document's format; a failed embedding still saves the format,
  without embedding (validation does the same).
- The embedded text (--texto, odd comparativas-3-7b-texto-similitud T1): "perfil" (default) is
  memoria.describir_perfil of the analysis's profile; "documento" is analizador.texto_de_similitud(profile,
  fragments), the document's own opening and header titles. A document whose text is None (texto_de_similitud
  found nothing) is neither saved nor embedded and is reported with sin_texto.
- Pass 2: every reference and control document (same parse) is analyzed again, by default without the model cache
  (an independent second analysis; --segunda-con-cache uses each set's cache_modelo), and its description is
  embedded. Lookup as memoria.recuperar: exact huella among the saved formats first; when none (or no huella), the
  cosine top-1 over the saved embeddings (ties by saved document name), accepted at each threshold (inclusive).
  A reference document finds its own saved format ("propio"); the lookups "_sin_propio" repeat them without the
  document's own entry, as if it were a new document of its template: they feed the threshold sweep.

Report (JSON, --salida; default <ref>/reconocimiento/<YYYYmmdd-HHMMSS>.json) and a short printed summary:

    texto: "perfil" or "documento" (--texto)
    documentos[]: documento, conjunto, familia, error_parseo, pasada1/pasada2 (huella, descripcion: the embedded
        text, guardado, sin_texto, error_analisis, error_embedding, cache_hits, cache_misses), huella_cambio,
        descripcion_cambio,
        huella_hit / huella_hit_sin_propio ({documento, familia, clase, equivalente}),
        similitud / similitud_sin_propio ({documento, familia, similitud, segunda, clase, equivalente}, the top-1
        whatever its score; only when the huella found nothing), similitud_propia (pass 2 vs own saved embedding),
        top3_sin_propio
    guardados[]: the saved formats (documento, huella, familia, visible, con_embedding)
    barrido[]: per threshold, over the documents with a pass-2 embedding and no huella hit without their own entry
        (poblacion): correcto (top-1 of the same family at or above), incorrecto (another family or a single-
        document template: a false positive; incorrecto_equivalente when the families are equivalent), perdido
        (below the threshold while a saved format of its family exists), sin_par (below, and no saved format of
        its family); propio: documents with no huella hit whose top-1 with their own entry is themselves at or
        above (out of propio_poblacion)
    similitudes: pass-2 vector vs every saved embedding: misma_familia, distinta_familia (strict families; a single-
        document template is its own family), familia_equivalente (a subset of distinta_familia), propio;
        {n, min, mediana, max} each, and pares_misma_familia
    totales: documentos, con_error, guardados, sin_huella and sin_texto per pass, huella_cambio, descripcion_cambio,
        huella_hits
        (correcto/incorrecto/propio), huella_hits_sin_propio, huella_hits_incorrectos_equivalentes
    costo: per pass the model cache (dirs, hits, misses; null without cache) and, per call type (analisis,
        embedding) and model, llamadas, errores, sin_uso (no counts in the answer) and the summed usage_metadata
        token counts (prompt/candidates/thoughts/total), billable_character_count, token_count and caracteres (the
        embedded text); total; llamadas: every Gemini call with its pass, document and counts. Cache hits are not
        Gemini calls and are not in llamadas.
    avisos_etiquetas: sin_etiqueta, sin_documento, conjunto_distinto

With --texto documento the printed summary also lists each document's embedded text (pass 2, else pass 1), cut to
100 characters; the report keeps it whole.

Per-document errors (parser, analysis, embedding) are recorded and the run goes on. Exit code 0 when the report is
written; 2 for bad arguments, a missing folder or a malformed labels file.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import statistics
import sys
import tempfile
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, ContextManager, Iterator, NamedTuple, Optional

from scripts import linea_base_comparativas as lb

ENV_VAR = lb.ENV_VAR
CONTROL_ENV_VAR = "COMPARATIVAS_CONTROL_DIR"
RAIZ = Path(__file__).resolve().parent.parent
ETIQUETAS = RAIZ / "odd" / "mediciones" / "familias-comparativas.json"
CONJUNTOS = ("referencia", "control")
# 0.50..0.99 step 0.01 (0.85, memoria.UMBRAL_SIMILITUD, is one of them).
UMBRALES = sorted({round(0.50 + i / 100, 2) for i in range(50)} | {0.85})
_CAMPOS_USO = ("prompt_token_count", "candidates_token_count", "thoughts_token_count", "total_token_count")
_CAMPOS_EMBEDDING = ("billable_character_count", "token_count", "caracteres")
TEXTOS = ("perfil", "documento")
_RECORTE_TEXTO = 100


def _error(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def _nfc(nombre: str) -> str:
    return unicodedata.normalize("NFC", nombre)


# ---------------------------------------------------------------------------
# Family labels
# ---------------------------------------------------------------------------


class EtiquetasError(ValueError):
    """The labels file is not valid JSON or not {"documentos": {"<file>": {"conjunto", "familia"}}}."""


@dataclass
class Etiquetas:
    documentos: dict[str, dict]
    equivalentes: list[list[str]] = field(default_factory=list)

    def equivalentes_entre(self, a: Optional[str], b: Optional[str]) -> bool:
        """Two different families that the labels declare one template (F5 and F10)."""
        return a is not None and b is not None and a != b and any(a in g and b in g for g in self.equivalentes)


def cargar_etiquetas(ruta: Path) -> Etiquetas:
    """Raises EtiquetasError on a malformed file."""
    try:
        datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise EtiquetasError(f"{ruta} no se puede leer como JSON: {exc}") from exc
    documentos = datos.get("documentos") if isinstance(datos, dict) else None
    if not isinstance(documentos, dict):
        raise EtiquetasError(f'{ruta} debe tener "documentos": {{"<archivo>": {{"conjunto", "familia"}}}}')
    for nombre, d in documentos.items():
        valido = (isinstance(d, dict) and d.get("conjunto") in CONJUNTOS
                  and (d.get("familia") is None or (isinstance(d.get("familia"), str) and d["familia"].strip())))
        if not valido:
            raise EtiquetasError(f'{ruta}: "{nombre}" necesita "conjunto" referencia|control y "familia" texto o null')
    equivalentes = datos.get("equivalentes", [])
    if not (isinstance(equivalentes, list)
            and all(isinstance(g, list) and all(isinstance(f, str) for f in g) for g in equivalentes)):
        raise EtiquetasError(f'{ruta}: "equivalentes" debe ser una lista de listas de familias')
    return Etiquetas({_nfc(k): v for k, v in documentos.items()}, equivalentes)


# ---------------------------------------------------------------------------
# In-memory memory: saved formats, exact huella, cosine top-1 (memoria.recuperar + migration 0054)
# ---------------------------------------------------------------------------


@dataclass
class Formato:
    documento: str
    huella: str
    familia: Optional[str]
    descripcion: str
    embedding: Optional[list[float]]


class Similar(NamedTuple):
    formato: Formato
    similitud: float
    segunda: Optional[float]   # the second best score (the margin of the top-1), None with one candidate


def formatos_visibles(guardados: list[Formato], excluir: Optional[str] = None) -> list[Formato]:
    """The formats a lookup sees: one per huella, the first saved (guardar_formato returns the stored format for a
    known huella), without the excluded document's own entry."""
    vistos: set[str] = set()
    visibles = []
    for formato in guardados:
        if formato.documento == excluir or formato.huella in vistos:
            continue
        vistos.add(formato.huella)
        visibles.append(formato)
    return visibles


def por_huella(huella: Optional[str], formatos: list[Formato]) -> Optional[Formato]:
    if huella is None:
        return None
    return next((f for f in formatos if f.huella == huella), None)


def coseno(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        raise ValueError(f"vectores de {len(a)} y {len(b)} dimensiones")
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)


def _ranking(vector: list[float], formatos: list[Formato]) -> list[tuple[Formato, float]]:
    puntajes = [(f, coseno(vector, f.embedding)) for f in formatos if f.embedding is not None]
    return sorted(puntajes, key=lambda p: (-p[1], p[0].documento))


def mas_similar(vector: list[float], formatos: list[Formato]) -> Optional[Similar]:
    """Cosine top-1 over the formats with an embedding (ties: the smaller document name), or None."""
    ranking = _ranking(vector, formatos)
    if not ranking:
        return None
    return Similar(ranking[0][0], ranking[0][1], ranking[1][1] if len(ranking) > 1 else None)


def reconocido(resultado: Optional[Similar], umbral: float) -> bool:
    """At or above the threshold, as buscar_formato_similar (>= p_umbral)."""
    return resultado is not None and resultado.similitud >= umbral


# ---------------------------------------------------------------------------
# Cost recorder: every Gemini call (analysis and embeddings) with its usage counts
# ---------------------------------------------------------------------------


def _int(valor: Any) -> Optional[int]:
    return valor if isinstance(valor, int) and not isinstance(valor, bool) else None


class Registro:
    """Gemini calls of the run. contexto ({"pasada", "documento"}) is set by the caller before each call."""

    def __init__(self) -> None:
        self.contexto: dict = {}
        self.llamadas: list[dict] = []

    def anotar(self, tipo: str, modelo: Any, *, respuesta: Any = None, error: Optional[BaseException] = None,
               caracteres: Optional[int] = None) -> None:
        llamada = {"pasada": self.contexto.get("pasada"), "documento": self.contexto.get("documento"),
                   "tipo": tipo, "modelo": str(modelo), "error": _error(error) if error is not None else None}
        if tipo == "embedding":
            metadata = getattr(respuesta, "metadata", None)
            conteos = [_int(getattr(getattr(e, "statistics", None), "token_count", None))
                       for e in (getattr(respuesta, "embeddings", None) or [])]
            conteos = [c for c in conteos if c is not None]
            llamada.update({"billable_character_count": _int(getattr(metadata, "billable_character_count", None)),
                            "token_count": sum(conteos) if conteos else None, "caracteres": caracteres})
        else:
            uso = getattr(respuesta, "usage_metadata", None)
            llamada.update({campo: _int(getattr(uso, campo, None)) for campo in _CAMPOS_USO})
        self.llamadas.append(llamada)

    def resumen(self) -> dict:
        """{"pasadaN" and "total": {tipo: {modelo: counts}}}."""
        resumen: dict = {}
        for llamada in self.llamadas:
            for grupo in (f"pasada{llamada['pasada']}", "total"):
                por_modelo = resumen.setdefault(grupo, {}).setdefault(llamada["tipo"], {})
                cuenta = por_modelo.setdefault(llamada["modelo"], {
                    "llamadas": 0, "errores": 0, "sin_uso": 0, **dict.fromkeys(_CAMPOS_USO, 0),
                    **dict.fromkeys(_CAMPOS_EMBEDDING, 0)})
                cuenta["llamadas"] += 1
                cuenta["errores"] += llamada["error"] is not None
                medidos = _CAMPOS_EMBEDDING[:2] if llamada["tipo"] == "embedding" else _CAMPOS_USO
                cuenta["sin_uso"] += all(llamada.get(c) is None for c in medidos)
                for campo in (*_CAMPOS_USO, *_CAMPOS_EMBEDDING):
                    cuenta[campo] += llamada.get(campo) or 0
        return resumen


class ClienteRegistrado:
    """Wraps a genai.Client: each models.generate_content (the analysis) and models.embed_content call reaches the
    wrapped client and is recorded with its answer's counts, or its error (then re-raised)."""

    def __init__(self, cliente: Any, registro: Registro):
        self._cliente = cliente
        self._registro = registro
        self.models = self

    def generate_content(self, **kwargs: Any) -> Any:
        try:
            respuesta = self._cliente.models.generate_content(**kwargs)
        except Exception as exc:
            self._registro.anotar("analisis", kwargs.get("model"), error=exc)
            raise
        self._registro.anotar("analisis", kwargs.get("model"), respuesta=respuesta)
        return respuesta

    def embed_content(self, **kwargs: Any) -> Any:
        contenido = kwargs.get("contents")
        caracteres = len(contenido) if isinstance(contenido, str) else None
        try:
            respuesta = self._cliente.models.embed_content(**kwargs)
        except Exception as exc:
            self._registro.anotar("embedding", kwargs.get("model"), error=exc, caracteres=caracteres)
            raise
        self._registro.anotar("embedding", kwargs.get("model"), respuesta=respuesta, caracteres=caracteres)
        return respuesta


@contextlib.contextmanager
def entorno_modelo(cache_dir: Optional[Path], registro: Registro) -> Iterator[Optional[lb.CacheModelo]]:
    """While inside, the analysis client (analizador.get_next_client) records every real model call and, with
    cache_dir, answers from the model cache first (a hit is not a model call); yields the cache or None. The
    production function is restored on exit."""
    from services.extraccion.comparativas_agente import analizador  # noqa: PLC0415

    original = analizador.get_next_client
    cache = lb.CacheModelo(cache_dir) if cache_dir is not None else None
    try:
        if cache is None:
            analizador.get_next_client = lambda: ClienteRegistrado(original(), registro)
        else:
            analizador.get_next_client = lambda: lb.ClienteConCache(ClienteRegistrado(original(), registro), cache)
        yield cache
    finally:
        analizador.get_next_client = original


# ---------------------------------------------------------------------------
# Tools (real ones by default; the tests pass fakes)
# ---------------------------------------------------------------------------


@dataclass
class Herramientas:
    parsear: Callable[[Path], Any]
    analizar: Callable[[Any], Any]                   # -> object with .huella and .perfil
    describir: Callable[[Any], str]
    embeber: Callable[[str, Registro], list[float]]
    entorno: Callable[[Optional[Path], Registro], ContextManager[Any]]
    texto_documento: Optional[Callable[[Any, Any], Optional[str]]] = None   # (perfil, fragmentos); None: the real one


def _parsear(ruta: Path) -> Any:
    from services.extraccion.parsers import parse_document_fragmentos  # noqa: PLC0415

    return parse_document_fragmentos(ruta)


def _analizar(fragmentos: Any) -> Any:
    from services.extraccion.comparativas_agente.analizador import analizar_estructura  # noqa: PLC0415

    return analizar_estructura(fragmentos)


def _describir(perfil: Any) -> str:
    from services.extraccion.comparativas_agente.memoria import describir_perfil  # noqa: PLC0415

    return describir_perfil(perfil)


def _texto_documento(perfil: Any, fragmentos: Any) -> Optional[str]:
    from services.extraccion.comparativas_agente.analizador import texto_de_similitud  # noqa: PLC0415

    return texto_de_similitud(perfil, fragmentos)


def _embeber(descripcion: str, registro: Registro) -> list[float]:
    from services.extraccion.comparativas_agente.embeddings import embeber_descripcion  # noqa: PLC0415
    from services.extraccion.config import get_next_client  # noqa: PLC0415

    return embeber_descripcion(descripcion, cliente=ClienteRegistrado(get_next_client(), registro))


HERRAMIENTAS = Herramientas(parsear=_parsear, analizar=_analizar, describir=_describir, embeber=_embeber,
                            entorno=entorno_modelo, texto_documento=_texto_documento)


# ---------------------------------------------------------------------------
# Measurement
# ---------------------------------------------------------------------------


@dataclass
class _Doc:
    nombre: str
    conjunto: str
    familia: Optional[str]
    original: Path
    fragmentos: Any = None
    error_parseo: Optional[str] = None
    pasada1: Optional[dict] = None
    pasada2: Optional[dict] = None
    vector2: Optional[list[float]] = None


def _paso_vacio() -> dict:
    return {"huella": None, "descripcion": None, "guardado": False, "sin_texto": False, "error_analisis": None,
            "error_embedding": None, "cache_hits": None, "cache_misses": None}


def _parsear_doc(doc: _Doc, herramientas: Herramientas, trabajo: Path, n: int) -> None:
    carpeta = trabajo / f"d{n}"
    carpeta.mkdir()
    try:
        fragmentos = herramientas.parsear(lb.copia_de_trabajo(doc.original, carpeta))
        if fragmentos is None:
            raise ValueError("el parser no devolvió fragmentos")
        doc.fragmentos = fragmentos
    except Exception as exc:  # noqa: BLE001 - one bad document must not stop the run
        doc.error_parseo = _error(exc)


def _analizar_doc(doc: _Doc, pasada: int, herramientas: Herramientas, registro: Registro,
                  cache: Any, texto: str = "perfil") -> dict:
    """The pass's analysis of one parsed document: huella and the text to embed (describir_perfil, or the
    document's own text with texto "documento"; sin_texto when that is None), or the error."""
    paso = _paso_vacio()
    if doc.error_parseo is not None:
        return paso
    registro.contexto = {"pasada": pasada, "documento": doc.nombre}
    antes = cache.contadores() if cache is not None else None
    try:
        resultado = herramientas.analizar(doc.fragmentos)
        paso["huella"] = resultado.huella
        if texto == "documento":
            textear = herramientas.texto_documento or _texto_documento
            paso["descripcion"] = textear(resultado.perfil, doc.fragmentos)
            paso["sin_texto"] = paso["descripcion"] is None
        else:
            paso["descripcion"] = herramientas.describir(resultado.perfil)
    except Exception as exc:  # noqa: BLE001 - a failed analysis is recorded, not fatal
        paso["error_analisis"] = _error(exc)
        paso["huella"] = paso["descripcion"] = None
    if antes is not None:
        hits, misses = cache.contadores()
        paso["cache_hits"], paso["cache_misses"] = hits - antes[0], misses - antes[1]
    return paso


def _embeber_doc(doc: _Doc, paso: dict, herramientas: Herramientas, registro: Registro,
                 pasada: int) -> Optional[list[float]]:
    registro.contexto = {"pasada": pasada, "documento": doc.nombre}
    try:
        return list(herramientas.embeber(paso["descripcion"], registro))
    except Exception as exc:  # noqa: BLE001 - recorded; the document goes on without a vector
        paso["error_embedding"] = _error(exc)
        return None


def _clase(doc: _Doc, etiquetas: Etiquetas, formato: Formato) -> tuple[str, bool]:
    if formato.documento == doc.nombre:
        return "propio", False
    if doc.familia is not None and doc.familia == formato.familia:
        return "correcto", False
    return "incorrecto", etiquetas.equivalentes_entre(doc.familia, formato.familia)


def _hit(doc: _Doc, etiquetas: Etiquetas, formato: Optional[Formato]) -> Optional[dict]:
    if formato is None:
        return None
    clase, equivalente = _clase(doc, etiquetas, formato)
    return {"documento": formato.documento, "familia": formato.familia, "clase": clase, "equivalente": equivalente}


def _similar(doc: _Doc, etiquetas: Etiquetas, resultado: Optional[Similar]) -> Optional[dict]:
    if resultado is None:
        return None
    clase, equivalente = _clase(doc, etiquetas, resultado.formato)
    return {"documento": resultado.formato.documento, "familia": resultado.formato.familia,
            "similitud": resultado.similitud, "segunda": resultado.segunda, "clase": clase,
            "equivalente": equivalente}


def _estadistica(valores: list[float]) -> dict:
    if not valores:
        return {"n": 0, "min": None, "mediana": None, "max": None}
    return {"n": len(valores), "min": min(valores), "mediana": statistics.median(valores), "max": max(valores)}


def _con_error(fila: dict) -> bool:
    pasos = [p for p in (fila["pasada1"], fila["pasada2"]) if p is not None]
    return fila["error_parseo"] is not None or any(p["error_analisis"] or p["error_embedding"] for p in pasos)


def _avisos(etiquetas: Etiquetas, docs: list[_Doc]) -> dict:
    encontrados = {d.nombre for d in docs}
    return {
        "sin_etiqueta": [d.nombre for d in docs if d.nombre not in etiquetas.documentos],
        "sin_documento": sorted(n for n in etiquetas.documentos if n not in encontrados),
        "conjunto_distinto": [d.nombre for d in docs if d.nombre in etiquetas.documentos
                              and etiquetas.documentos[d.nombre]["conjunto"] != d.conjunto],
    }


def _barrido(docs: list[_Doc], filas: dict[str, dict], guardados: list[Formato],
             umbrales: list[float]) -> list[dict]:
    poblacion, propios = [], []
    for doc in docs:
        fila = filas[doc.nombre]
        if doc.vector2 is None:
            continue
        if fila["huella_hit_sin_propio"] is None:
            visibles = formatos_visibles(guardados, excluir=doc.nombre)
            tiene_par = doc.familia is not None and any(
                f.familia == doc.familia and f.embedding is not None for f in visibles)
            poblacion.append((fila["similitud_sin_propio"], tiene_par))
        if fila["huella_hit"] is None and any(f.documento == doc.nombre for f in formatos_visibles(guardados)):
            propios.append(fila["similitud"])
    barrido = []
    for umbral in umbrales:
        fila = {"umbral": umbral, "poblacion": len(poblacion), "correcto": 0, "incorrecto": 0,
                "incorrecto_equivalente": 0, "perdido": 0, "sin_par": 0, "propio": 0,
                "propio_poblacion": len(propios)}
        for similar, tiene_par in poblacion:
            if similar is not None and similar["similitud"] >= umbral:
                fila[similar["clase"]] += 1
                fila["incorrecto_equivalente"] += similar["equivalente"]
            else:
                fila["perdido" if tiene_par else "sin_par"] += 1
        fila["propio"] = sum(1 for s in propios if s is not None and s["clase"] == "propio"
                             and s["similitud"] >= umbral)
        barrido.append(fila)
    return barrido


def _similitudes(docs: list[_Doc], guardados: list[Formato], etiquetas: Etiquetas) -> dict:
    grupos: dict[str, list[float]] = {"misma_familia": [], "distinta_familia": [], "familia_equivalente": [],
                                      "propio": []}
    pares = []
    for doc in docs:
        if doc.vector2 is None:
            continue
        for formato in guardados:
            if formato.embedding is None:
                continue
            valor = coseno(doc.vector2, formato.embedding)
            if formato.documento == doc.nombre:
                grupos["propio"].append(valor)
            elif doc.familia is not None and doc.familia == formato.familia:
                grupos["misma_familia"].append(valor)
                pares.append({"documento": doc.nombre, "guardado": formato.documento, "familia": doc.familia,
                              "similitud": valor})
            else:
                grupos["distinta_familia"].append(valor)
                if etiquetas.equivalentes_entre(doc.familia, formato.familia):
                    grupos["familia_equivalente"].append(valor)
    resultado = {grupo: _estadistica(valores) for grupo, valores in grupos.items()}
    resultado["pares_misma_familia"] = pares
    return resultado


def medir(ref_dir: Path, ctrl_dir: Path, etiquetas: Etiquetas, *, umbrales: Optional[list[float]] = None,
          herramientas: Optional[Herramientas] = None, segunda_con_cache: bool = False,
          texto: str = "perfil") -> dict:
    """Both passes over the two sets; the report (module doc). texto: the embedded text, "perfil" or "documento"."""
    if texto not in TEXTOS:
        raise ValueError(f"texto debe ser uno de {TEXTOS}: {texto!r}")
    herramientas = herramientas or HERRAMIENTAS
    umbrales = list(umbrales or UMBRALES)
    registro = Registro()

    def nuevo(original: Path, conjunto: str) -> _Doc:
        nombre = _nfc(original.name)
        return _Doc(nombre, conjunto, (etiquetas.documentos.get(nombre) or {}).get("familia"), original)

    referencia = [nuevo(p, "referencia") for p in lb.archivos_de(ref_dir)]
    control = [nuevo(p, "control") for p in lb.archivos_de(ctrl_dir)]
    docs = referencia + control
    cache_info: dict[int, Optional[dict]] = {1: None, 2: None}
    guardados: list[Formato] = []

    def anotar_cache(pasada: int, cache: Any, directorio: Path) -> None:
        if cache is None:
            return
        info = cache_info[pasada] or {"dirs": [], "hits": 0, "misses": 0}
        hits, misses = cache.contadores()
        info["dirs"].append(str(directorio))
        info["hits"] += hits
        info["misses"] += misses
        cache_info[pasada] = info

    with tempfile.TemporaryDirectory(prefix="rf-", ignore_cleanup_errors=True) as tmp:
        trabajo = Path(tmp)
        for n, doc in enumerate(docs):
            _parsear_doc(doc, herramientas, trabajo, n)

        # Pass 1: the reference formats are saved (with the model cache).
        directorio = ref_dir / lb.CACHE_DIR
        with herramientas.entorno(directorio, registro) as cache:
            for n, doc in enumerate(referencia, 1):
                print(f"[pasada 1 {n}/{len(referencia)}] {doc.nombre}", flush=True)
                paso = doc.pasada1 = _analizar_doc(doc, 1, herramientas, registro, cache, texto)
                if paso["huella"] is None or paso["descripcion"] is None:
                    continue
                vector = _embeber_doc(doc, paso, herramientas, registro, 1)
                paso["guardado"] = True
                guardados.append(Formato(doc.nombre, paso["huella"], doc.familia, paso["descripcion"], vector))
            anotar_cache(1, cache, directorio)

        # Pass 2: every document is analyzed again and looked up.
        for conjunto_dir, conjunto in ((ref_dir, referencia), (ctrl_dir, control)):
            directorio = conjunto_dir / lb.CACHE_DIR
            with herramientas.entorno(directorio if segunda_con_cache else None, registro) as cache:
                for n, doc in enumerate(conjunto, 1):
                    print(f"[pasada 2 {doc.conjunto} {n}/{len(conjunto)}] {doc.nombre}", flush=True)
                    paso = doc.pasada2 = _analizar_doc(doc, 2, herramientas, registro, cache, texto)
                    if paso["descripcion"] is not None:
                        doc.vector2 = _embeber_doc(doc, paso, herramientas, registro, 2)
                anotar_cache(2, cache, directorio)

    filas: dict[str, dict] = {}
    visibles = formatos_visibles(guardados)
    for doc in docs:
        p1, p2 = doc.pasada1, doc.pasada2
        analizados = p1 is not None and p2 is not None and not (
            doc.error_parseo or p1["error_analisis"] or p2["error_analisis"])
        fila = {"documento": doc.nombre, "conjunto": doc.conjunto, "familia": doc.familia,
                "error_parseo": doc.error_parseo, "pasada1": p1, "pasada2": p2,
                "huella_cambio": p1["huella"] != p2["huella"] if analizados else None,
                "descripcion_cambio": p1["descripcion"] != p2["descripcion"] if analizados else None,
                "huella_hit": None, "huella_hit_sin_propio": None, "similitud": None,
                "similitud_sin_propio": None, "similitud_propia": None, "top3_sin_propio": []}
        analizado2 = p2 is not None and p2["error_analisis"] is None and doc.error_parseo is None
        if analizado2:
            sin_propio = formatos_visibles(guardados, excluir=doc.nombre)
            fila["huella_hit"] = _hit(doc, etiquetas, por_huella(p2["huella"], visibles))
            fila["huella_hit_sin_propio"] = _hit(doc, etiquetas, por_huella(p2["huella"], sin_propio))
            if doc.vector2 is not None:
                if fila["huella_hit"] is None:
                    fila["similitud"] = _similar(doc, etiquetas, mas_similar(doc.vector2, visibles))
                if fila["huella_hit_sin_propio"] is None:
                    fila["similitud_sin_propio"] = _similar(doc, etiquetas, mas_similar(doc.vector2, sin_propio))
                fila["top3_sin_propio"] = [
                    {"documento": f.documento, "familia": f.familia, "similitud": s}
                    for f, s in _ranking(doc.vector2, sin_propio)[:3]]
                propio = next((f for f in guardados if f.documento == doc.nombre and f.embedding is not None), None)
                if propio is not None:
                    fila["similitud_propia"] = coseno(doc.vector2, propio.embedding)
        filas[doc.nombre] = fila

    documentos = [filas[d.nombre] for d in docs]
    hits = {"correcto": 0, "incorrecto": 0, "propio": 0}
    hits_sin_propio = {"correcto": 0, "incorrecto": 0}
    for fila in documentos:
        if fila["huella_hit"] is not None:
            hits[fila["huella_hit"]["clase"]] += 1
        if fila["huella_hit_sin_propio"] is not None:
            hits_sin_propio[fila["huella_hit_sin_propio"]["clase"]] += 1

    def sin_huella(clave: str) -> int:
        return sum(1 for f in documentos if f[clave] is not None and f["error_parseo"] is None
                   and f[clave]["error_analisis"] is None and f[clave]["huella"] is None)

    def sin_texto(clave: str) -> int:
        return sum(1 for f in documentos if f[clave] is not None and f[clave]["sin_texto"])

    resumen_llamadas = registro.resumen()
    return {
        "referencia": str(ref_dir),
        "control": str(ctrl_dir),
        "umbrales": umbrales,
        "segunda_con_cache": segunda_con_cache,
        "texto": texto,
        "documentos": documentos,
        "guardados": [{"documento": f.documento, "huella": f.huella, "familia": f.familia,
                       "visible": any(f is v for v in visibles), "con_embedding": f.embedding is not None} for f in guardados],
        "barrido": _barrido(docs, filas, guardados, umbrales),
        "similitudes": _similitudes(docs, guardados, etiquetas),
        "totales": {
            "documentos": len(documentos),
            "referencia": len(referencia),
            "control": len(control),
            "con_error": sum(1 for f in documentos if _con_error(f)),
            "guardados": len(guardados),
            "sin_huella": {"pasada1": sin_huella("pasada1"), "pasada2": sin_huella("pasada2")},
            "sin_texto": {"pasada1": sin_texto("pasada1"), "pasada2": sin_texto("pasada2")},
            "huella_cambio": sum(1 for f in documentos if f["huella_cambio"]),
            "descripcion_cambio": sum(1 for f in documentos if f["descripcion_cambio"]),
            "huella_hits": hits,
            "huella_hits_sin_propio": hits_sin_propio,
            "huella_hits_incorrectos_equivalentes": sum(
                1 for f in documentos if f["huella_hit"] is not None and f["huella_hit"]["equivalente"]),
        },
        "costo": {
            "pasada1": {"cache": cache_info[1], "llamadas": resumen_llamadas.get("pasada1", {})},
            "pasada2": {"cache": cache_info[2], "llamadas": resumen_llamadas.get("pasada2", {})},
            "total": resumen_llamadas.get("total", {}),
            "llamadas": registro.llamadas,
        },
        "avisos_etiquetas": _avisos(etiquetas, docs),
    }


# ---------------------------------------------------------------------------
# Summary and command line
# ---------------------------------------------------------------------------


def _fmt(valor: Optional[float]) -> str:
    return "-" if valor is None else f"{valor:.3f}"


def resumen(reporte: dict) -> str:
    t = reporte["totales"]
    h, hs = t["huella_hits"], t["huella_hits_sin_propio"]
    lineas = [
        f"Documentos: {t['documentos']} (referencia {t['referencia']}, control {t['control']}), "
        f"con error {t['con_error']}; formatos guardados {t['guardados']}",
        f"Huella: aciertos correctos {h['correcto']}, incorrectos {h['incorrecto']} "
        f"({t['huella_hits_incorrectos_equivalentes']} entre familias equivalentes), propios {h['propio']}; "
        f"sin el propio: correctos {hs['correcto']}, incorrectos {hs['incorrecto']}",
        f"Sin huella: pasada 1 {t['sin_huella']['pasada1']}, pasada 2 {t['sin_huella']['pasada2']}; "
        f"huella cambió {t['huella_cambio']}, descripción cambió {t['descripcion_cambio']}",
    ]
    s = reporte["similitudes"]
    for grupo in ("misma_familia", "distinta_familia", "familia_equivalente", "propio"):
        e = s[grupo]
        lineas.append(f"Similitud {grupo}: n {e['n']}, min {_fmt(e['min'])}, mediana {_fmt(e['mediana'])}, "
                      f"max {_fmt(e['max'])}")
    lineas.append("Barrido (sin el propio): umbral correcto/incorrecto/perdido/sin_par de poblacion; propio")
    filas = reporte["barrido"]
    if len(filas) > 12:
        filas = [f for f in filas if round(f["umbral"] * 100) % 5 == 0]
    for f in filas:
        lineas.append(f"  {f['umbral']:.2f}: {f['correcto']}/{f['incorrecto']}/{f['perdido']}/{f['sin_par']} "
                      f"de {f['poblacion']}; propio {f['propio']}/{f['propio_poblacion']}")
    costo = reporte["costo"]
    for pasada in ("pasada1", "pasada2"):
        cache = costo[pasada]["cache"]
        partes = [f"caché {cache['hits']} hits / {cache['misses']} misses" if cache else "sin caché"]
        for tipo, modelos in sorted(costo[pasada]["llamadas"].items()):
            for modelo, c in sorted(modelos.items()):
                partes.append(f"{tipo} {modelo}: {c['llamadas']} llamadas ({c['errores']} errores), "
                              f"prompt {c['prompt_token_count']}, candidates {c['candidates_token_count']}, "
                              f"thoughts {c['thoughts_token_count']}, caracteres {c['caracteres']}")
        lineas.append(f"Costo {pasada}: " + "; ".join(partes))
    avisos = reporte["avisos_etiquetas"]
    if any(avisos.values()):
        lineas.append(f"Avisos de etiquetas: {json.dumps(avisos, ensure_ascii=False)}")
    if reporte.get("texto") == "documento":
        lineas.extend(_textos_embebidos(reporte))
    return "\n".join(lineas)


def _textos_embebidos(reporte: dict) -> list[str]:
    """--texto documento: each document's embedded text (pass 2, else pass 1), cut for the printed summary."""
    t = reporte["totales"]["sin_texto"]
    lineas = [f"Texto embebido: documento (texto_de_similitud); sin texto: pasada 1 {t['pasada1']}, "
              f"pasada 2 {t['pasada2']}"]
    for fila in reporte["documentos"]:
        pasos = [p for p in (fila["pasada2"], fila["pasada1"]) if p is not None]
        texto = next((p["descripcion"] for p in pasos if p["descripcion"] is not None), None)
        if texto is None:
            motivo = "sin texto" if any(p["sin_texto"] for p in pasos) else "sin análisis"
            lineas.append(f"  {fila['documento']}: ({motivo})")
        else:
            corto = texto if len(texto) <= _RECORTE_TEXTO else texto[:_RECORTE_TEXTO] + "..."
            lineas.append(f"  {fila['documento']}: {corto}")
    return lineas


def _umbrales(valor: str) -> list[float]:
    try:
        umbrales = [float(parte) for parte in valor.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError(f"no son números separados por comas: {valor!r}") from None
    fuera = [u for u in umbrales if not 0.0 <= u <= 1.0]
    if fuera:
        raise argparse.ArgumentTypeError(f"umbrales fuera de 0..1: {fuera}")
    return sorted(set(umbrales))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.reconocimiento_formatos_comparativas",
        description="Format recognition of the comparativas memory over two passes (pass 1 saves the reference "
                    "formats, pass 2 looks up reference + control by huella and by similarity) and the "
                    "similarity threshold sweep. Analysis and embedding calls only; no database.",
    )
    parser.add_argument("--referencia", type=Path, metavar="DIR", help=f"reference folder (default ${ENV_VAR})")
    parser.add_argument("--control", type=Path, metavar="DIR", help=f"control folder (default ${CONTROL_ENV_VAR})")
    parser.add_argument("--etiquetas", type=Path, default=ETIQUETAS, metavar="FAMILIAS.json",
                        help="family labels (default odd/mediciones/familias-comparativas.json)")
    parser.add_argument("--salida", type=Path, metavar="REPORTE.json",
                        help="JSON report (default <referencia>/reconocimiento/<timestamp>.json)")
    parser.add_argument("--umbrales", type=_umbrales, metavar="U1,U2,...",
                        help="similarity thresholds, comma separated, 0..1 (default 0.50..0.99 step 0.01)")
    parser.add_argument("--segunda-con-cache", action="store_true",
                        help="pass 2 reads and writes each set's cache_modelo (default: pass 2 bypasses it)")
    parser.add_argument("--texto", choices=TEXTOS, default="perfil",
                        help="embedded text: perfil = memoria.describir_perfil (default); documento = "
                             "analizador.texto_de_similitud, the document's opening and header titles")
    return parser


def _carpeta(valor: Optional[Path], env: str, que: str) -> Path:
    if valor is None:
        texto = os.getenv(env)
        if not texto:
            print(f"Falta la carpeta del set de {que}: pasá --{que} o definí la variable de entorno {env}.",
                  file=sys.stderr)
            raise SystemExit(2)
        valor = Path(texto)
    carpeta = valor.expanduser()
    if not carpeta.is_dir():
        print(f"La carpeta del set de {que} no existe: {carpeta}", file=sys.stderr)
        raise SystemExit(2)
    return carpeta


def main(argv: Optional[list[str]] = None) -> int:
    args = _parser().parse_args(sys.argv[1:] if argv is None else list(argv))
    ref_dir = _carpeta(args.referencia, ENV_VAR, "referencia")
    ctrl_dir = _carpeta(args.control, CONTROL_ENV_VAR, "control")
    try:
        etiquetas = cargar_etiquetas(args.etiquetas)
    except EtiquetasError as exc:
        print(f"No se pueden leer las etiquetas de familia: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    salida = args.salida or ref_dir / "reconocimiento" / f"{datetime.now():%Y%m%d-%H%M%S}.json"

    reporte = medir(ref_dir, ctrl_dir, etiquetas, umbrales=args.umbrales or UMBRALES, herramientas=HERRAMIENTAS,
                    segunda_con_cache=args.segunda_con_cache, texto=args.texto)
    salida.parent.mkdir(parents=True, exist_ok=True)
    salida.write_text(json.dumps(reporte, ensure_ascii=False, indent=2), encoding="utf-8")
    print(resumen(reporte))
    print(f"Reporte guardado en {salida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
