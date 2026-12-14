"""Vision reader of loose quotations (odd comparativas-presupuestos-sueltos T2, S3, S4, S6).

A document the analysis classifies presupuestos_sueltos (a PDF or an image) is read from its page images:
each page is rendered to PNG (PyMuPDF at the scan's native width, at most MAX_LADO_PX per side) and the
pages go with PROMPT to the model in one call, or in consecutive chunks of at most MAX_PAGINAS_POR_LLAMADA
pages and MAX_BYTES_POR_LLAMADA image bytes (a quotation cut by a chunk boundary, or a transposed one whose renglones are deduced from the others, may
then read worse; LecturaVision.tramos records the chunks). The answer, per quotation (provider, pages,
rows), becomes the agent's OfertaExtraida, so the orchestrator's post-process applies to them as to any
offer (S4): alternativa -> alt (CO-2), the row text -> nota (the offer's own text, read by CO-5/CO-6), a
"no cotiza" row or price 0 is dropped as the block extractor drops it (CO-1). The renglón keeps the item
number only ("Item 3" -> "3") and never gets a section prefix.

A document that cannot be rendered, a failed call (API error after retries), a truncated answer (MAX_TOKENS
or invalid JSON) or one without the shape of RESPONSE_SCHEMA is a bloque_sin_extraer problem (of the
chunk, bloque = chunk index; of bloque 0 for the render), never an exception. The client comes from this module's get_next_client, so the measurement cache
(scripts/linea_base_comparativas.instalar_cache) covers the call (S6).
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Optional, Sequence

from google.genai import types

from services.extraccion.config import generate_with_fallback, get_next_client
from services.extraccion.gemini_errors import GeminiTruncationError, handle_gemini_errors

from .extractor import RespuestaInvalidaError, _nombre_de_proveedor, _numero_de_renglon, _texto, unir_resultados
from .memoria import LeccionRecuperada, MemoriaRecuperada
from .modelo_ia import MODELO_PRINCIPAL, MODELO_RESPALDO, config_json
from .modelos import LecturaVision, OfertaExtraida, PerfilEstructura, Problema, ResultadoBloque
from .postproceso import es_oferta
from .prompt_builder import memoria_en_prompt

logger = logging.getLogger(__name__)

PROMPT_VISION_VERSION = "PROMPT_VISION_V2"
EXTENSIONES = frozenset({".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff"})
# Pages per model call: the LA 48 spike read 8 pages in one call (9,076 input / 6,006 output tokens).
MAX_PAGINAS_POR_LLAMADA = 12
# Image bytes per model call, under the 20 MB inline request limit of the Gemini API (LA 48: 751 KB).
MAX_BYTES_POR_LLAMADA = 15_000_000
MAX_LADO_PX = 3000
_ZOOM_SIN_IMAGEN = 2.0
_MAX_SALIDA = 65_536

PROMPT = """These images are the pages of a scanned document that gathers loose quotations from different \
suppliers for the same hospital tender (it is not a comparative table). Each quotation belongs to ONE supplier \
and may span one or more pages. Read every quotation and return its offers.

Rules:
- proveedor: the full company name of the issuer as written in the quotation (its razón social, for example \
"DROGUERIA PHARMA CENTER SRL", in the letterhead, the header or the footer), never the hospital or the buyer. \
Use the name in the logo only when the quotation writes no other name. Never use a slogan.
- paginas: the pages (1-based, in the order given) the quotation occupies.
- renglon: the tender item number as the quotation numbers it ("Item 3" -> "3"). If the quotation does not \
number its rows (for example a transposed table), deduce the renglon by comparing description and quantity \
with the numbered rows of the other quotations of the same document.
- precio_unitario: the price per unit (never the subtotal or the total), as a number with a decimal point. \
Thousands and decimal separators in the original may be "." or ","; interpret them by context \
("$ 8.189.00" is 8189.00).
- Include the rows that do not quote, with no_cotiza=true, and the alternatives with alternativa=true \
(marked "ALTERNATIVA", "ALT" or in an alternatives column).
- texto: the row description as written (include remarks such as "VTO ...").
- marca: the brand or laboratory of the row, or "" if there is none.
"""
_TITULO_INSTRUCCIONES = "Client-specific instructions:"

_OFERTA = {"renglon": "STRING", "precio_unitario": "NUMBER", "marca": "STRING", "texto": "STRING",
           "alternativa": "BOOLEAN", "no_cotiza": "BOOLEAN"}
RESPONSE_SCHEMA = types.Schema.model_validate({
    "type": "OBJECT", "required": ["presupuestos"],
    "properties": {"presupuestos": {"type": "ARRAY", "items": {
        "type": "OBJECT", "required": ["proveedor", "paginas", "ofertas"],
        "properties": {
            "proveedor": {"type": "STRING"},
            "paginas": {"type": "ARRAY", "items": {"type": "INTEGER"}},
            "ofertas": {"type": "ARRAY", "items": {
                "type": "OBJECT", "required": list(_OFERTA),
                "properties": {clave: {"type": tipo} for clave, tipo in _OFERTA.items()}}},
        }}}},
})
_JSON_CONFIG = config_json(RESPONSE_SCHEMA, _MAX_SALIDA)
_JSON_CONFIG_FALLBACK = config_json(RESPONSE_SCHEMA, _MAX_SALIDA, respaldo=True)


@dataclass(frozen=True)
class LecturaPresupuestos:
    resultados: list[ResultadoBloque]   # one per chunk (bloque = chunk index)
    ofertas: list[OfertaExtraida]       # every chunk's offers, renglon normalized, no section prefix
    problemas: list[Problema]           # bloque_sin_extraer of the chunks that could not be read
    traza: LecturaVision


def paginas_png(ruta: Path) -> list[bytes]:
    """One PNG per page of a PDF or image (a TIFF may have several), at the scan's native width.

    A PDF page takes the width of its widest image (the scan, not a letterhead logo) and never a zoom below
    the no-image default (feature S8 a); an image file is rendered at its own width."""
    import fitz  # noqa: PLC0415 - PyMuPDF, as robot_orden_compra

    origen = fitz.open(str(ruta))
    try:
        documento = origen if origen.is_pdf else fitz.open("pdf", origen.convert_to_pdf())
        salida = []
        for pagina in documento:
            zoom = _ZOOM_SIN_IMAGEN
            imagenes = pagina.get_images(full=True)
            if imagenes and pagina.rect.width:
                nativo = max(imagen[2] for imagen in imagenes) / pagina.rect.width   # native width in px
                zoom = max(nativo, _ZOOM_SIN_IMAGEN) if origen.is_pdf else nativo
            lado = max(pagina.rect.width, pagina.rect.height) * zoom
            if lado > MAX_LADO_PX:
                zoom *= MAX_LADO_PX / lado
            salida.append(pagina.get_pixmap(matrix=fitz.Matrix(zoom, zoom)).tobytes("png"))
        return salida
    finally:
        origen.close()


@handle_gemini_errors(max_retries=4, backoff_factor=40.0)
def _llamar_gemini(contenido: list[Any]) -> str:
    """Raw JSON text; parsing runs outside, so it is not retried."""
    response = generate_with_fallback(
        get_next_client(), contenido, config=_JSON_CONFIG, fallback_config=_JSON_CONFIG_FALLBACK,
        primary_model=MODELO_PRINCIPAL, fallback_model=MODELO_RESPALDO,
    )
    finish_reason = str(response.candidates[0].finish_reason) if response.candidates else None
    logger.info("Lectura por visión: %d chars, finish_reason=%s", len(response.text or ""), finish_reason)
    if finish_reason and "MAX_TOKENS" in finish_reason:
        raise GeminiTruncationError(f"Respuesta truncada en {len(response.text or '')} chars (finish_reason={finish_reason})")
    return response.text


def _precio(oferta: dict) -> str:
    if oferta.get("no_cotiza") is True:
        return "no cotiza"
    valor = oferta.get("precio_unitario")
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        try:
            return format(Decimal(str(valor)), "f")
        except InvalidOperation:
            return ""
    return _texto(valor)


# The expiry word right before PROMEDIO ("VTO. PROMEDIO: 13 MESES", "Vto.promedio"): an average shelf life,
# not an expiry. User (feature Log L8): "No, pero solo en presupuestos sueltos", so only this path drops the
# word and CO-5 keeps the offer; "VTO 06/27" and any other expiry text stay in the note.
_VTO_DE_PROMEDIO = re.compile(r"\b(?:V\.?\s*C?\.?\s*T\.?\s*O|VENC\w*)\b\.?\s*(?=PROMEDIO\b)", re.IGNORECASE)


def _nota(fila: dict) -> str:
    return _VTO_DE_PROMEDIO.sub("", _texto(fila.get("texto")))


def _ofertas_de(texto: str, perfil: PerfilEstructura) -> list[OfertaExtraida]:
    """The offers of one answer (module doc). Raises GeminiTruncationError (invalid JSON) or
    RespuestaInvalidaError (no 'presupuestos' list of quotations with an 'ofertas' list)."""
    try:
        datos = json.loads(texto)
    except (json.JSONDecodeError, TypeError) as exc:
        raise GeminiTruncationError(f"JSON inválido tras {len(texto or '')} chars: {exc}") from exc
    presupuestos = datos.get("presupuestos") if isinstance(datos, dict) else None
    if not isinstance(presupuestos, list):
        raise RespuestaInvalidaError("la respuesta no es un objeto con la lista 'presupuestos'")
    salida, descartadas = [], 0
    for posicion, presupuesto in enumerate(presupuestos):
        filas = presupuesto.get("ofertas") if isinstance(presupuesto, dict) else None
        if not isinstance(filas, list):
            raise RespuestaInvalidaError(f"presupuesto sin lista 'ofertas': {str(presupuesto)[:80]}")
        proveedor = _nombre_de_proveedor(presupuesto.get("proveedor"), posicion)
        for fila in filas:
            renglon = _numero_de_renglon(fila.get("renglon")) if isinstance(fila, dict) else ""
            precio = _precio(fila) if isinstance(fila, dict) else ""
            if not renglon or not es_oferta(precio, perfil):
                descartadas += 1
                continue
            salida.append(OfertaExtraida(
                renglon=renglon, proveedor=proveedor, precio=precio, marca=_texto(fila.get("marca")),
                nota=_nota(fila), alt=fila.get("alternativa") is True,
            ))
    if descartadas:
        logger.info("Lectura por visión: %d filas sin renglón o sin oferta descartadas", descartadas)
    return salida


def _tramos(tamanios: list[int]) -> list[tuple[int, int]]:
    """Consecutive (first, last) 1-based page chunks of at most MAX_PAGINAS_POR_LLAMADA pages and
    MAX_BYTES_POR_LLAMADA bytes; a page over the byte budget goes alone (S8 c)."""
    tramos: list[tuple[int, int]] = []
    desde, bytes_tramo = 1, 0
    for pagina, tamanio in enumerate(tamanios, start=1):
        paginas_tramo = pagina - desde
        if paginas_tramo and (paginas_tramo >= MAX_PAGINAS_POR_LLAMADA
                              or bytes_tramo + tamanio > MAX_BYTES_POR_LLAMADA):
            tramos.append((desde, pagina - 1))
            desde, bytes_tramo = pagina, 0
        bytes_tramo += tamanio
    if tamanios:
        tramos.append((desde, len(tamanios)))
    return tramos


def leer_presupuestos(
    ruta: Path, perfil: PerfilEstructura, instrucciones_cliente: Optional[str] = None,
    lecciones: Sequence[LeccionRecuperada] = (),
) -> LecturaPresupuestos:
    """Read the quotations of a presupuestos_sueltos PDF or image (module doc). Never raises for a chunk.

    lecciones (format memory, task 3.4) go after the client instructions as the block prompt's layer 4
    (prompt_builder.memoria_en_prompt); examples never do (odd comparativas-3-4-capas-memoria S6). Without
    lessons the prompt is unchanged."""
    try:
        imagenes = paginas_png(ruta)
    except Exception as exc:   # damaged or encrypted file, unsupported image: nothing to read (S8 b)
        logger.error("Lectura por visión, no se pudo renderizar el documento: %s", exc)
        return LecturaPresupuestos(resultados=[], ofertas=[], traza=LecturaVision(paginas=0, tramos=[]),
                                   problemas=[Problema(tipo="bloque_sin_extraer", severidad="error", bloque=0,
                                                       detalle=f"No se pudo renderizar el documento: {exc}")])
    prompt = PROMPT
    if instrucciones_cliente and instrucciones_cliente.strip():
        prompt = f"{PROMPT}\n{_TITULO_INSTRUCCIONES}\n{instrucciones_cliente.strip()}"
    capa_4 = memoria_en_prompt(MemoriaRecuperada(lecciones=list(lecciones))).capa_4
    if capa_4:
        prompt = f"{prompt}\n{capa_4}"
    tramos = _tramos([len(png) for png in imagenes])
    if len(tramos) > 1:
        logger.warning("Lectura por visión: %d páginas en %d tramos de hasta %d páginas y %d bytes",
                       len(imagenes), len(tramos), MAX_PAGINAS_POR_LLAMADA, MAX_BYTES_POR_LLAMADA)
    resultados = []
    for indice, (desde, hasta) in enumerate(tramos):
        contenido = [types.Part.from_bytes(data=png, mime_type="image/png") for png in imagenes[desde - 1:hasta]]
        try:
            ofertas = _ofertas_de(_llamar_gemini(contenido + [prompt]), perfil)
            resultados.append(ResultadoBloque(bloque=indice, ofertas=ofertas))
        except Exception as exc:   # API error after retries, truncation or a bad shape: this chunk is lost
            logger.error("Lectura por visión, páginas %d a %d: %s", desde, hasta, exc)
            resultados.append(ResultadoBloque(bloque=indice, problemas=[Problema(
                tipo="bloque_sin_extraer", severidad="error", bloque=indice,
                detalle=f"No se pudo extraer (páginas {desde} a {hasta}): {exc}",
            )]))
    # The block union (provider names, renglon keys), never the section prefix (S4).
    sin_secciones = perfil.model_copy(update={"numeracion_reinicia_por_seccion": False})
    return LecturaPresupuestos(
        resultados=resultados,
        ofertas=unir_resultados(resultados, [], sin_secciones),
        problemas=[p for r in resultados for p in r.problemas],
        traza=LecturaVision(paginas=len(imagenes), tramos=tramos),
    )
