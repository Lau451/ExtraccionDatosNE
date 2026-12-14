"""Block extractor and union across blocks (design.md sections 3.5 and 3.8, task 1.10).

One Gemini call per block with the layered prompt (prompt_builder) and a response_schema built
from the layer 1 example (EJEMPLO_SALIDA), so prompt and schema cannot drift apart. Each
response is expanded right away: "p" indexes perfil.proveedores (the numbered list of layer 2)
and renglon keeps only the item number. precio stays as written ("57*" keeps the short-expiry mark
of CO-6): the post-process normalizes it. A cell that is no offer (CO-1: no price, price 0 or a
"no cotiza" text, read as the post-process reads it) is dropped and counted in the log; one whose
price is unreadable is also kept apart in ResultadoBloque.precios_ilegibles, and the item numbers
the model returned in ResultadoBloque.renglones, for the validators (task 2.1).

Open provider mode (prompt_builder.proveedor_abierto: an empty perfil.proveedores, or layout
proveedores_en_filas with a list of vendor codes only; tasks 1.17 and 1.20): the call uses RESPONSE_SCHEMA_ABIERTO, with "proveedor" as written
instead of "p", and no offer is dropped as out of the list. A vendor code -> "Proveedor <code>";
no name nor code -> "Sin proveedor N", numbered within each renglon in document order (the union
renumbers them across blocks and never takes two of them for the same provider). With any name in
the list, whatever the layout, "p" indexes it as in task 0.6.

Provider out of the list in the index mode (task 1.25): RESPONSE_SCHEMA lets "p" be null or
absent and has an optional "proveedor". A valid "p" (an int in range) gives the listed name and
"proveedor" is ignored; otherwise a written "proveedor" keeps the offer with
_nombre_de_proveedor (codes and vendor-code prefixes as in tasks 1.17 and 1.23) and the union
matches it to the profile's names like any other; with neither, the offer is dropped as out of
the list (a blank or "Sin proveedor" counts as none). The open mode does not change.

A block with its own provider list (Bloque.proveedores, a sheet's names, task 1.32) is extracted
with it instead of the profile's: layer 2 and "p" use the same list. The union keeps the profile's
names as canonical.

- Truncation (MAX_TOKENS or invalid JSON): the block is split in halves (bloques.dividir_bloque,
  both keep contexto) recursively down to one renglon. A part that still truncates, or fails
  after its retries, is a bloque_sin_extraer problem; its siblings are kept.
- A block with no extracted part (an API error after retries, a response with a bad shape, or
  every part lost) gives a ResultadoBloque without offers and one bloque_sin_extraer problem:
  it is never replaced by an empty result (design 3.5, task 0.4). The shape is checked outside
  the retry wrapper, so a bad response is not retried as an API error.
- Blocks run in parallel (_MAX_BLOQUES_EN_PARALELO, as robot_comparativas) and come back in
  block order.

Union (unir_resultados): providers matched to the profile's names (case, accents, spacing and
company suffixes ignored; unknown names stay as written, "proveedor fuera de lista" is a stage 2
validator); renglon keys normalized ("1", 1, "1.0", " 1 " and "01" are one key, output as "1");
the same renglon and provider in a later block is dropped (the first block wins, as the page
overlap rule of robot_comparativas), within one block both stay (CO-3 is the post-process's).
Empty renglones are numbered by their position among every renglon the model returned across
blocks, also those without offers (as robot_comparativas), before the union.

Sections (perfil.numeracion_reinicia_por_seccion): the key includes the section. A section
changes with the sheet and, in reading order, when an item number already seen in the current
section comes back (not the renglon still open, which continues across a block boundary).
Limits: a restart is noticed only when a number repeats, and a renglon the model repeats out of
order also opens a section. When the document ends with more than one section, the output
renglon is "<section>-<number>", with the 1-based section ordinal ("1-1", "2-1"), for every
renglon, so the CSV never merges two sections' "1"; with a single section it stays plain ("1"). The ordinal, not the sheet name: a section opened by a repeated number has none.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional, Sequence

from google.genai import types

from services.extraccion.config import generate_with_fallback, get_next_client
from services.extraccion.gemini_errors import GeminiTruncationError, handle_gemini_errors

from .bloques import dividir_bloque
from .memoria import MemoriaRecuperada
from .modelo_ia import MODELO_PRINCIPAL, MODELO_RESPALDO, config_json
from .modelos import Bloque, OfertaExtraida, PerfilEstructura, Problema, ResultadoBloque
from .postproceso import es_oferta, precio_ilegible
from .prompt_builder import (
    EJEMPLO_SALIDA,
    EJEMPLO_SALIDA_ABIERTO,
    PROMPT_BASE_VERSION,
    construir_prompt,
    proveedor_abierto,
)

logger = logging.getLogger(__name__)

# Same as robot_comparativas._MAX_PARALLEL_CHUNKS: concurrent Gemini calls per document; the
# global semaphore of main.py still bounds documents (design 9).
_MAX_BLOQUES_EN_PARALELO = 3


class RespuestaInvalidaError(Exception):
    """The model's JSON does not have the shape of EJEMPLO_SALIDA (not retried, not split)."""


@dataclass(frozen=True)
class ResultadoExtraccion:
    resultados: list[ResultadoBloque]   # one per block, in block order
    ofertas: list[OfertaExtraida]       # union across blocks (unir_resultados)
    problemas: list[Problema]           # the blocks' problems, in block order
    capas: tuple[int, ...]              # prompt layers used by any block, for Traza.capas
    version_prompt: str


# ---------------------------------------------------------------------------
# Schema and configs
# ---------------------------------------------------------------------------


def _schema_de(ejemplo: Any) -> types.Schema:
    """Gemini schema with the shape of a JSON example: every key required, lists by their
    first item."""
    if isinstance(ejemplo, dict):
        return types.Schema(
            type=types.Type.OBJECT,
            properties={clave: _schema_de(valor) for clave, valor in ejemplo.items()},
            required=list(ejemplo),
        )
    if isinstance(ejemplo, list):
        return types.Schema(type=types.Type.ARRAY, items=_schema_de(ejemplo[0]))
    if isinstance(ejemplo, bool):
        return types.Schema(type=types.Type.BOOLEAN)
    if isinstance(ejemplo, int):
        return types.Schema(type=types.Type.INTEGER)
    return types.Schema(type=types.Type.STRING)


def _schema_indice() -> types.Schema:
    """Index mode: the schema of EJEMPLO_SALIDA with "p" nullable and an optional "proveedor"
    (task 1.25); every other key stays required."""
    schema = _schema_de(EJEMPLO_SALIDA)
    oferta = schema.properties["renglones"].items.properties["ofertas"].items
    oferta.properties["p"].nullable = True
    oferta.properties["proveedor"] = types.Schema(type=types.Type.STRING)
    oferta.required = [clave for clave in oferta.required if clave != "p"]
    return schema


RESPONSE_SCHEMA = _schema_indice()
RESPONSE_SCHEMA_ABIERTO = _schema_de(EJEMPLO_SALIDA_ABIERTO)   # open provider mode (task 1.17)

# As the analyzer, the agent's own models (modelo_ia, task 1.27): LOW thinking for the
# principal, MINIMAL for the fallback, default temperature; an output budget of 65_536 tokens
# goes to the JSON.
_MAX_SALIDA = 65_536
_JSON_CONFIG = config_json(RESPONSE_SCHEMA, _MAX_SALIDA)
_JSON_CONFIG_FALLBACK = config_json(RESPONSE_SCHEMA, _MAX_SALIDA, respaldo=True)
_JSON_CONFIG_ABIERTO = config_json(RESPONSE_SCHEMA_ABIERTO, _MAX_SALIDA)
_JSON_CONFIG_FALLBACK_ABIERTO = config_json(RESPONSE_SCHEMA_ABIERTO, _MAX_SALIDA, respaldo=True)


# ---------------------------------------------------------------------------
# Value cleaning (same rules as robot_comparativas, which this package must not reach into)
# ---------------------------------------------------------------------------

# An item number, optionally after a label: "12", "3.1", "12-A", "Renglón 12", "Nº 7", "R12".
_RE_NUMERO_RENGLON = re.compile(
    r"^(?:(?:rengl[oó]n|item|ítem|n[°º]|nro\.?|r)\s*)?(\d+(?:[.\-/]\d+)*(?:-?[a-z])?)$",
    re.IGNORECASE,
)
_SIN_PROVEEDOR = "sin proveedor"
# An offer of the open mode with neither name nor code (task 1.17), numbered within its renglon.
_RE_SIN_PROVEEDOR_N = re.compile(r"^Sin proveedor \d+$")


def _numero_de_renglon(crudo: Any) -> str:
    """Item number in the model's renglon, or "" when it is not one (e.g. the description)."""
    if isinstance(crudo, (int, float)) and not isinstance(crudo, bool):
        return normalizar_renglon(crudo)
    if not isinstance(crudo, str):
        return ""
    coincidencia = _RE_NUMERO_RENGLON.match(crudo.strip())
    return coincidencia.group(1) if coincidencia else ""


_CODIGO_DELANTE = re.compile(r"^\d{3,}\s+(?=[^\W\d_])")
_PREFIJO_PROVEEDOR = "Proveedor "


def _nombre_de_proveedor(crudo: Any, posicion: int) -> str:
    """Unnamed provider -> "Proveedor N" by its 0-based position; a name that is only a number
    (a vendor id) -> "Proveedor <id>"; a vendor code of 3+ digits before the name is dropped
    ("2982 PROVIMED LA PLATA SRL" -> "PROVIMED LA PLATA SRL", task 1.23)."""
    nombre = str(crudo).strip() if crudo is not None else ""
    nombre = _CODIGO_DELANTE.sub("", nombre)
    if not nombre or nombre.lower() == _SIN_PROVEEDOR:
        return f"{_PREFIJO_PROVEEDOR}{posicion + 1}"
    if nombre.isdigit():
        return f"{_PREFIJO_PROVEEDOR}{nombre}"
    return nombre


def es_proveedor_generado(nombre: str) -> bool:
    """A name _nombre_de_proveedor generates, not one written in the document: "Proveedor N" for
    an unnamed provider (N its position) or a vendor id (task 2.8, S5)."""
    return nombre.startswith(_PREFIJO_PROVEEDOR) and nombre[len(_PREFIJO_PROVEEDOR):].isdigit()


def _texto(crudo: Any) -> str:
    return str(crudo).strip() if crudo is not None else ""


def _sin_proveedor(numero: int) -> str:
    return f"Sin proveedor {numero}"


def _proveedor_escrito(crudo: Any) -> str:
    """Open mode, or index mode without a valid "p" (task 1.25): the provider as the model wrote
    it, "" when there is neither name nor code."""
    nombre = _texto(crudo)
    if not nombre or nombre.lower() == _SIN_PROVEEDOR:
        return ""
    return _nombre_de_proveedor(nombre, 0)   # a code -> "Proveedor <code>"; a name as written


# ---------------------------------------------------------------------------
# One call
# ---------------------------------------------------------------------------


@handle_gemini_errors(max_retries=4, backoff_factor=40.0)
def _llamar_gemini(prompt: str, abierto: bool = False) -> str:
    """Raw JSON text. Parsing and shape checks run outside, so they are not retried. abierto picks
    the open provider schema."""
    config, fallback = (
        (_JSON_CONFIG_ABIERTO, _JSON_CONFIG_FALLBACK_ABIERTO) if abierto else (_JSON_CONFIG, _JSON_CONFIG_FALLBACK)
    )
    response = generate_with_fallback(
        get_next_client(), prompt, config=config, fallback_config=fallback,
        primary_model=MODELO_PRINCIPAL, fallback_model=MODELO_RESPALDO,
    )
    finish_reason = str(response.candidates[0].finish_reason) if response.candidates else None
    logger.info("Extracción de bloque: %d chars, finish_reason=%s", len(response.text), finish_reason)
    if finish_reason and "MAX_TOKENS" in finish_reason:
        raise GeminiTruncationError(
            f"Respuesta truncada en {len(response.text)} chars (finish_reason={finish_reason})"
        )
    return response.text


@dataclass
class _Renglon:
    """One renglon as the model returned it: its item number ("" if none) and offers."""

    numero: str
    ofertas: list[OfertaExtraida]


def _renglones_de(
    texto: str, perfil: PerfilEstructura, indice: int,
) -> tuple[list[_Renglon], list[OfertaExtraida]]:
    """Expanded renglones of one response, and the offers dropped for an unreadable price (neither
    a price nor a no-offer text, postproceso.precio_ilegible) for the esquema validator.

    Raises:
        GeminiTruncationError: invalid JSON (a cut response; splitting the block helps).
        RespuestaInvalidaError: JSON without the shape of EJEMPLO_SALIDA.
    """
    try:
        datos = json.loads(texto)
    except json.JSONDecodeError as exc:
        raise GeminiTruncationError(f"JSON inválido tras {len(texto)} chars: {exc}") from exc
    renglones = datos.get("renglones") if isinstance(datos, dict) else None
    if not isinstance(renglones, list):
        raise RespuestaInvalidaError("la respuesta no es un objeto con la lista 'renglones'")

    abierto = proveedor_abierto(perfil)
    proveedores = [_nombre_de_proveedor(crudo, i) for i, crudo in enumerate(perfil.proveedores)]
    leidos, ilegibles, fuera_de_lista, sin_precio = [], [], 0, 0
    for renglon in renglones:
        ofertas = renglon.get("ofertas") if isinstance(renglon, dict) else None
        if not isinstance(ofertas, list):
            raise RespuestaInvalidaError(f"renglón sin lista 'ofertas': {str(renglon)[:80]}")
        numero = _numero_de_renglon(renglon.get("renglon"))
        expandidas, sin_nombre = [], 0
        for oferta in ofertas:
            if not isinstance(oferta, dict):   # no provider and no price to read
                if abierto:
                    sin_precio += 1
                else:
                    fuera_de_lista += 1
                continue
            if abierto:
                proveedor = _proveedor_escrito(oferta.get("proveedor"))
            else:
                p = oferta.get("p")
                if not isinstance(p, bool) and isinstance(p, int) and 0 <= p < len(proveedores):
                    proveedor = proveedores[p]
                else:   # not in the list: the provider as written, if any (task 1.25)
                    proveedor = _proveedor_escrito(oferta.get("proveedor"))
                    if not proveedor:
                        fuera_de_lista += 1
                        continue
            precio = _texto(oferta.get("precio"))
            if not es_oferta(precio, perfil):
                sin_precio += 1
                if precio_ilegible(precio, perfil):
                    ilegibles.append(OfertaExtraida(
                        renglon=numero, proveedor=proveedor, precio=precio,
                        marca=_texto(oferta.get("marca")), nota=_texto(oferta.get("nota")),
                        alt=oferta.get("alt") is True,
                    ))
                continue
            if not proveedor:
                sin_nombre += 1
                proveedor = _sin_proveedor(sin_nombre)
            expandidas.append(OfertaExtraida(
                renglon=numero,
                proveedor=proveedor,
                precio=precio,
                marca=_texto(oferta.get("marca")),
                nota=_texto(oferta.get("nota")),
                alt=oferta.get("alt") is True,
                desestimada=oferta.get("desestimada") is True,
                adjudicada=oferta.get("adjudicada") is True,
            ))
        leidos.append(_Renglon(numero, expandidas))
    if fuera_de_lista:
        logger.warning(
            "Bloque %d: %d ofertas con proveedor fuera de la lista (%d proveedores) descartadas",
            indice, fuera_de_lista, len(proveedores),
        )
    if sin_precio:
        logger.warning("Bloque %d: %d ofertas sin precio válido descartadas", indice, sin_precio)
    return leidos, ilegibles


# ---------------------------------------------------------------------------
# One block
# ---------------------------------------------------------------------------


def _rango(bloque: Bloque) -> str:
    partes = []
    if bloque.renglon_desde is not None:
        if bloque.renglon_desde == bloque.renglon_hasta:
            partes.append(f"renglón {bloque.renglon_desde}")
        else:
            partes.append(f"renglones {bloque.renglon_desde} a {bloque.renglon_hasta}")
    if bloque.paginas is not None:
        desde, hasta = bloque.paginas
        partes.append(f"página {desde}" if desde == hasta else f"páginas {desde} a {hasta}")
    if bloque.hoja is not None:
        partes.append(f"hoja {bloque.hoja}")
    return ", ".join(partes) or "bloque sin renglones"


def _sin_extraer(bloque: Bloque, detalle: str, parte: bool) -> Problema:
    unico = bloque.renglon_desde is not None and bloque.renglon_desde == bloque.renglon_hasta
    return Problema(
        tipo="bloque_sin_extraer",
        severidad="error",
        bloque=bloque.indice,
        renglon=bloque.renglon_desde if parte and unico else None,
        detalle=f"No se pudo extraer ({_rango(bloque)}): {detalle}",
    )


@dataclass
class _Lectura:
    renglones: list[_Renglon]
    problemas: list[Problema]
    capas: tuple[int, ...]
    partes_ok: int
    precios_ilegibles: list[OfertaExtraida] = field(default_factory=list)


def _extraer_partes(
    bloque: Bloque, perfil: PerfilEstructura, instrucciones: Optional[str], problemas: Sequence[Problema] = (),
    memoria: Optional[MemoriaRecuperada] = None,
) -> _Lectura:
    """Extract a block, splitting it in halves on truncation down to one renglon. A part that
    still truncates or fails is a problem; its siblings are kept. problemas (a reprocess, task 2.3)
    go to layer 6 and memoria (task 3.4) to layers 4 and 5 of every part's prompt."""
    prompt = construir_prompt(perfil, bloque, instrucciones, problemas, memoria=memoria)
    try:
        texto = _llamar_gemini(prompt.texto, abierto=proveedor_abierto(perfil))
        renglones, ilegibles = _renglones_de(texto, perfil, bloque.indice)
        for renglon in renglones:   # provenance of every offer (task 1.32); halves keep the sheet
            for oferta in renglon.ofertas:
                oferta.hoja = bloque.hoja
        for oferta in ilegibles:
            oferta.hoja = bloque.hoja
        return _Lectura(renglones, [], prompt.capas, 1, ilegibles)
    except GeminiTruncationError as exc:
        mitades = dividir_bloque(bloque, perfil)
        if mitades is None:
            logger.warning("Bloque %d (%s) truncado y sin dividir: parte sin extraer", bloque.indice, _rango(bloque))
            return _Lectura([], [_sin_extraer(bloque, f"respuesta truncada: {exc}", parte=True)], prompt.capas, 0)
        logger.info("Bloque %d (%s) truncado: dividiendo en 2", bloque.indice, _rango(bloque))
        primera, segunda = (_extraer_partes(m, perfil, instrucciones, problemas, memoria) for m in mitades)
        return _Lectura(
            primera.renglones + segunda.renglones,
            primera.problemas + segunda.problemas,
            tuple(sorted(set(prompt.capas) | set(primera.capas) | set(segunda.capas))),
            primera.partes_ok + segunda.partes_ok,
            primera.precios_ilegibles + segunda.precios_ilegibles,
        )
    except Exception as exc:   # API error after retries or a bad shape: this part is lost
        logger.error("Bloque %d (%s) falló: %s", bloque.indice, _rango(bloque), exc)
        return _Lectura([], [_sin_extraer(bloque, str(exc), parte=True)], prompt.capas, 0)


def _extraer_bloque(
    bloque: Bloque, perfil: PerfilEstructura, instrucciones: Optional[str], problemas: Sequence[Problema] = (),
    memoria: Optional[MemoriaRecuperada] = None,
) -> _Lectura:
    if bloque.proveedores is not None:   # the sheet's own names (task 1.32): prompt and "p" agree
        perfil = perfil.model_copy(update={"proveedores": bloque.proveedores})
    lectura = _extraer_partes(bloque, perfil, instrucciones, problemas, memoria)
    if lectura.partes_ok == 0:
        motivos = [p.detalle.split(": ", 1)[-1] for p in lectura.problemas]
        detalle = motivos[0] if len(motivos) == 1 else f"ninguna de sus {len(motivos)} partes ({motivos[0]})"
        lectura.problemas = [_sin_extraer(bloque, detalle, parte=False)]
    return lectura


def _numerar_por_posicion(lecturas: list[_Lectura], inicios: Sequence[Optional[int]]) -> None:
    """Renglones without item number take their position among every renglon of the document
    (1-based, block order, also those without offers). inicios: the renglones before each block in
    the document when known (a reprocess of some blocks, task 2.3); None counts on from the previous."""
    posicion = 0
    for lectura, inicio in zip(lecturas, inicios):
        if inicio is not None:
            posicion = inicio
        for renglon in lectura.renglones:
            posicion += 1
            if not renglon.numero:
                renglon.ofertas = [o.model_copy(update={"renglon": str(posicion)}) for o in renglon.ofertas]


def extraer_bloques(
    bloques: Sequence[Bloque],
    perfil: PerfilEstructura,
    instrucciones_cliente: Optional[str] = None,
    problemas: Optional[Mapping[int, Sequence[Problema]]] = None,
    ronda: int = 0,
    posiciones: Optional[Mapping[int, int]] = None,
    memoria: Optional[MemoriaRecuperada] = None,
) -> ResultadoExtraccion:
    """Extract every block (in parallel, results in block order) and join them.

    Never raises for a block: a block that could not be extracted is a ResultadoBloque without
    offers and a bloque_sin_extraer problem.

    A reprocess (task 2.3) passes the blocks to extract again with problemas (block index -> that
    block's problems, for layer 6), ronda (1 or 2, set on each ResultadoBloque) and posiciones (block
    index -> renglones before it in the document, for the positional numbering). Without problemas
    every prompt is the first pass's, byte for byte. memoria (the format memory, task 3.4) gives layers 4
    and 5 to every block's prompt, also in a reprocess; without it, or empty, no prompt changes.
    """
    problemas = problemas or {}
    posiciones = posiciones or {}
    lecturas: list[_Lectura] = []
    if bloques:
        with ThreadPoolExecutor(max_workers=min(_MAX_BLOQUES_EN_PARALELO, len(bloques))) as pool:
            lecturas = list(pool.map(
                lambda b: _extraer_bloque(b, perfil, instrucciones_cliente, problemas.get(b.indice, ()), memoria),
                bloques))
    # The numbers the model returned, before the positional numbering (validators, task 2.1).
    numeros = [[r.numero for r in lectura.renglones] if lectura.partes_ok else None for lectura in lecturas]
    _numerar_por_posicion(lecturas, [posiciones.get(bloque.indice) for bloque in bloques])
    resultados = [
        ResultadoBloque(
            bloque=bloque.indice,
            ronda=ronda,
            ofertas=[o for r in lectura.renglones for o in r.ofertas],
            problemas=lectura.problemas,
            renglones=renglones,
            precios_ilegibles=lectura.precios_ilegibles,
        )
        for bloque, lectura, renglones in zip(bloques, lecturas, numeros)
    ]
    return ResultadoExtraccion(
        resultados=resultados,
        ofertas=unir_resultados(resultados, bloques, perfil),
        problemas=[p for r in resultados for p in r.problemas],
        capas=tuple(sorted({c for lectura in lecturas for c in lectura.capas})),
        version_prompt=PROMPT_BASE_VERSION,
    )


# ---------------------------------------------------------------------------
# Union
# ---------------------------------------------------------------------------

# Company suffixes left out when matching provider names (after dropping dots: "S.R.L." -> "srl").
_SUFIJOS_EMPRESA = {
    "sa", "srl", "sas", "sau", "saic", "saci", "sacif", "sacifi", "sacifia", "sca", "sh", "ltda", "cia",
}


def _clave_proveedor(nombre: str) -> str:
    """Lowercase, no accents, no punctuation, single spaces, without trailing company suffixes."""
    sin_acentos = "".join(
        c for c in unicodedata.normalize("NFKD", nombre.lower()) if not unicodedata.combining(c)
    )
    palabras = re.sub(r"[^a-z0-9]+", " ", sin_acentos.replace(".", "")).split()
    while palabras and palabras[-1] in _SUFIJOS_EMPRESA:
        palabras.pop()
        if palabras and palabras[-1] in ("y", "e"):
            palabras.pop()
    return " ".join(palabras)


def normalizar_renglon(renglon: Any) -> str:
    """Renglon key: "1", 1, "1.0", " 1 " and "01" are "1"; other numbers ("3.1", "12-A") as written."""
    texto = str(renglon).strip()
    entero = re.fullmatch(r"(\d+)(?:\.0+)?", texto)
    return str(int(entero.group(1))) if entero else texto


def unir_resultados(
    resultados: Iterable[ResultadoBloque],
    bloques: Sequence[Bloque],
    perfil: PerfilEstructura,
) -> list[OfertaExtraida]:
    """Offers of every block, by block then reading order, with the profile's provider names,
    normalized renglones (labeled with their section when numbering restarts) and the first
    block's offer for a renglon and provider (module doc). In the open provider mode the
    "Sin proveedor N" offers are renumbered within each renglon across blocks and always kept."""
    canonicos: dict[str, str] = {}
    for posicion, crudo in enumerate(perfil.proveedores):
        nombre = _nombre_de_proveedor(crudo, posicion)
        canonicos.setdefault(_clave_proveedor(nombre) or nombre, nombre)
    hojas = {b.indice: b.hoja for b in bloques}
    reinicia = perfil.numeracion_reinicia_por_seccion
    modo_abierto = proveedor_abierto(perfil)
    sin_nombre: dict[tuple[int, str], int] = {}

    unidas: list[OfertaExtraida] = []
    secciones: list[int] = []
    primer_bloque: dict[tuple[int, str, str], int] = {}
    seccion, hoja_actual, abierto, vistos = 0, None, None, set()
    for resultado in sorted(resultados, key=lambda r: r.bloque):
        hoja = hojas.get(resultado.bloque)
        if reinicia and hoja != hoja_actual and unidas:
            seccion, abierto, vistos = seccion + 1, None, set()
        hoja_actual = hoja
        descartadas = 0
        for oferta in resultado.ofertas:
            renglon = normalizar_renglon(oferta.renglon)
            if reinicia and renglon != abierto:
                if renglon in vistos:
                    seccion, vistos = seccion + 1, set()
                vistos.add(renglon)
                abierto = renglon
            if modo_abierto and _RE_SIN_PROVEEDOR_N.match(oferta.proveedor):
                # Unnamed offers are never the same provider: numbered on, never dropped.
                lugar = (seccion if reinicia else 0, renglon)
                sin_nombre[lugar] = sin_nombre.get(lugar, 0) + 1
                unidas.append(oferta.model_copy(update={
                    "renglon": renglon, "proveedor": _sin_proveedor(sin_nombre[lugar]),
                }))
                secciones.append(seccion)
                continue
            clave_proveedor = _clave_proveedor(oferta.proveedor)
            proveedor = canonicos.get(clave_proveedor, oferta.proveedor) if clave_proveedor else oferta.proveedor
            clave = (seccion if reinicia else 0, renglon, clave_proveedor or proveedor)
            if primer_bloque.setdefault(clave, resultado.bloque) != resultado.bloque:
                descartadas += 1
                continue
            unidas.append(oferta.model_copy(update={"renglon": renglon, "proveedor": proveedor}))
            secciones.append(seccion)
        if descartadas:
            logger.info(
                "Bloque %d: %d ofertas ya leídas en un bloque anterior (mismo renglón y proveedor)",
                resultado.bloque, descartadas,
            )
    if reinicia and any(secciones):
        return [o.model_copy(update={"renglon": f"{s + 1}-{o.renglon}"}) for o, s in zip(unidas, secciones)]
    return unidas
