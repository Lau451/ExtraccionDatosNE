"""
Comparativas extraction pipeline: services/extraccion/robot_comparativas.py

Extracts price comparison documents using Gemini with two chunking strategies:

  PDF (large, > _PDF_PAGE_THRESHOLD pages):
    1. Split PDF into overlapping page-range chunks (_PAGE_CHUNK_SIZE pages,
       _PAGE_OVERLAP overlap) using pypdf.
    2. Parse each chunk to Markdown via docling, compress, call Gemini per chunk.
    3. Merge results grouping providers by renglon number.

  Other formats / small PDFs (markdown > _CHUNK_THRESHOLD chars):
    1. Parse document to Markdown, compress to reduce tokens.
    2. If small: single Gemini call. If large: split into markdown chunks of
       _CHUNK_SIZE renglones each, call Gemini per chunk, merge results.

  3. Write every offer with a valid price to the CSV, by renglon and price (Python,
     no API call; the top 3 per renglon is applied in presupuestacion, DEC-3).
  4. Write the same offers and the warnings to a JSON next to the CSV.

  With COMPARATIVAS_AGENTE=on, procesar_comparativa delegates the extraction to
  comparativas_agente.ejecutar (task 1.11) and writes the same CSV and JSON
  (_procesar_con_agente); off (default) keeps the flow above.

Public API (signature unchanged from prior version):
  procesar_comparativa(ruta_archivo, nombre_original) -> ResultadoComparativa

Custom Exceptions:
  NoProvidersDetectedError  -- No providers detected in the document.
"""

import csv
import json
import logging
import os
import re
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional
from uuid import UUID

from google.genai import types

from services.extraccion.config import CLIENT, get_output_dir, get_processed_dir, COMPARATIVAS_OUTPUT_BASE, DATA_DIR, get_next_client, generate_with_fallback, comparativas_agente_activo
from services.extraccion.robot import obtener_cliente, nombre_unico
from services.extraccion.gemini_errors import handle_gemini_errors, GeminiQuotaExceededError, GeminiRateLimitError, GeminiTruncationError
from services.extraccion.persistent_chunking import guardar_chunk

logger = logging.getLogger(__name__)

# Compact model output: providers by index into the response's own "proveedores" list,
# only the ones that quote. _expandir_ofertas turns it back into the internal shape.
_OFERTA_SCHEMA = types.Schema(
    type=types.Type.OBJECT,
    properties={
        "p": types.Schema(type=types.Type.INTEGER),
        "precio": types.Schema(type=types.Type.STRING),
        "marca": types.Schema(type=types.Type.STRING),
    },
    required=["p", "precio", "marca"],
)

_RESPONSE_SCHEMA = types.Schema(
    type=types.Type.OBJECT,
    properties={
        "proveedores": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.STRING)),
        "renglones": types.Schema(
            type=types.Type.ARRAY,
            items=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "renglon": types.Schema(type=types.Type.STRING),
                    "ofertas": types.Schema(type=types.Type.ARRAY, items=_OFERTA_SCHEMA),
                },
                required=["renglon", "ofertas"],
            ),
        ),
    },
    required=["proveedores", "renglones"],
)

# Thinking tokens count against max_output_tokens (PA-4, design.md). Extraction is
# transcription, so the whole output budget goes to the JSON. thinking_budget is the
# 2.5 control (thinking_level is not supported there; sending both is a 400).
_THINKING_BUDGET = 0

_JSON_CONFIG = types.GenerateContentConfig(
    response_mime_type="application/json",
    response_schema=_RESPONSE_SCHEMA,
    temperature=0,
    thinking_config=types.ThinkingConfig(thinking_budget=_THINKING_BUDGET),
    max_output_tokens=65_536,   # gemini-2.5-flash max; prevents mid-JSON truncation
)

# FALLBACK_MODEL (Gemini 3) config: Google advises keeping the default temperature (1.0)
# there, lower values may loop (and truncate). Gemini 3 Flash cannot turn thinking off;
# MINIMAL is its lowest thinking_level.
_JSON_CONFIG_FALLBACK = types.GenerateContentConfig(
    response_mime_type="application/json",
    response_schema=_RESPONSE_SCHEMA,
    thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL),
    max_output_tokens=65_536,
)

_CHUNK_THRESHOLD = 40_000   # chars; above this, use chunked Gemini calls
_CHUNK_SIZE = 15            # items per chunk (reduce to 10 if truncation persists in Phase 3)
_MAX_PARALLEL_CHUNKS = 3    # concurrent Gemini calls; lower to 2 on free-tier API keys

_PDF_PAGE_THRESHOLD = 20    # PDFs with more pages than this use page-based splitting
_PAGE_CHUNK_SIZE = 15       # pages per PDF chunk
_PAGE_OVERLAP = 1           # overlap pages between consecutive chunks

# ======================
# PROMPTS
# ======================

_PROMPT_UNIFIED = """Extract data from this price comparison document (comparativa de precios).

These documents list items/products and compare prices from multiple providers/suppliers.
Structure varies across documents but always contains:
- Items with a number (renglon/item), description, and quantity
- For each item: providers with their quoted unit price and brand (marca)
- Providers that did not quote show "NO COTIZA", "No cotiza", empty cells, or similar
- Each provider offers their OWN brand — different providers supply different brands for the same item

TABLE STRUCTURE NOTE — brands in Description column:
Each provider row may have its brand in the Descripción/Description column of that same row.
The brand is the commercial name of the product (e.g. "ELEA", "KLONAL", "LAFEDAR").
Catalog codes like "PM59408" or "C.48432" are internal identifiers — do NOT include them in marca.
If a row has no brand in its Description column, use "sin marca".

Return ONLY valid JSON:
{
  "proveedores": ["Provider A", "Provider B"],
  "renglones": [
    {
      "renglon": "1",
      "ofertas": [
        {"p": 0, "precio": "12.50", "marca": "ELEA"},
        {"p": 1, "precio": "13.00", "marca": "sin marca"}
      ]
    }
  ]
}

RULES:
- "proveedores": every provider in the document, full name, in column order. If a provider has no name, use an empty string "" and keep it in its column position
- "renglon": the item number exactly as written in the document ("12", "3.1"). Never put the product description here. If the document has no item numbers, use an empty string ""
- "p": index of the provider in "proveedores" (0-based)
- "ofertas": only providers that quote this renglon. Leave out those that don't quote; use an empty list if nobody quotes
- "marca": brand name only, no catalog codes (PM/C. numbers). Use "sin marca" if no brand is found
- "precio": unit price as a number string
- Return ALL items found"""

# ======================
# CUSTOM EXCEPTIONS
# ======================


class NoProvidersDetectedError(ValueError):
    """Raised when a comparatives document has no detectable providers.

    Inherits from ValueError (same base as ParserError from parsers.py) so
    callers can catch it specifically or as a broader ValueError.
    """

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


# ======================
# HELPERS
# ======================


@handle_gemini_errors(max_retries=4, backoff_factor=40.0)
def _llamar_gemini_json(prompt: str, markdown: str) -> dict:
    """Call Gemini with response_mime_type='application/json' for guaranteed valid JSON.

    Checks finish_reason BEFORE parsing to detect truncation early. Raises
    GeminiTruncationError (not retried) instead of letting JSONDecodeError
    trigger pointless retries on a deterministically-too-large chunk.

    Raises:
        GeminiTruncationError: Response truncated (MAX_TOKENS) or invalid JSON.
        GeminiQuotaExceededError: API quota exceeded.
        GeminiRateLimitError: API rate limit / 429 / 503 — retried with backoff.
    """
    client = get_next_client()
    response = generate_with_fallback(
        client, f"{prompt}\n\n{markdown}", config=_JSON_CONFIG, fallback_config=_JSON_CONFIG_FALLBACK,
    )

    finish_reason = None
    if response.candidates:
        finish_reason = str(response.candidates[0].finish_reason)

    logger.info(
        "Gemini response: %d chars, finish_reason=%s",
        len(response.text), finish_reason,
    )

    if finish_reason and "MAX_TOKENS" in finish_reason:
        raise GeminiTruncationError(
            f"Respuesta truncada en {len(response.text)} chars (finish_reason={finish_reason})"
        )

    try:
        result = json.loads(response.text)
    except json.JSONDecodeError as exc:
        raise GeminiTruncationError(
            f"JSON inválido tras {len(response.text)} chars "
            f"(finish_reason={finish_reason}): {exc}"
        ) from exc

    if isinstance(result, list):
        logger.warning(
            "Respuesta como lista en lugar de dict (%d items) — inferiendo estructura",
            len(result),
        )
        if result and isinstance(result[0], dict) and "renglon" in result[0]:
            return _expandir_ofertas({"proveedores": [], "renglones": result})
        return {"proveedores": [], "renglones": []}

    return _expandir_ofertas(result)


# An item number, optionally after a label: "12", "3.1", "12-A", "Renglón 12", "Nº 7", "R12".
_RE_NUMERO_RENGLON = re.compile(
    r"^(?:(?:rengl[oó]n|item|ítem|n[°º]|nro\.?|r)\s*)?(\d+(?:[.\-/]\d+)*(?:-?[a-z])?)$",
    re.IGNORECASE,
)


def _numero_de_renglon(crudo) -> str:
    """Item number in the model's renglon, or "" when it is not one (e.g. the product
    description, seen live on documents without item numbers). Empty renglones are
    numbered by position downstream."""
    if not isinstance(crudo, str):
        return crudo
    coincidencia = _RE_NUMERO_RENGLON.match(crudo.strip())
    return coincidencia.group(1) if coincidencia else ""


_SIN_PROVEEDOR = "sin proveedor"


def _nombre_de_proveedor(crudo, posicion: int) -> str:
    """Provider name for the model's raw name at its 0-based position in the list.

    An unnamed provider becomes "Proveedor N" by position, so several unnamed columns
    stay apart (PEDIDO 725 collapsed them into one "sin proveedor"). A name that is
    only a number is a vendor id and becomes "Proveedor <id>" (medicamentos_nov_26).
    """
    nombre = str(crudo).strip() if crudo is not None else ""
    if not nombre or nombre.lower() == _SIN_PROVEEDOR:
        return f"Proveedor {posicion + 1}"
    if nombre.isdigit():
        return f"Proveedor {nombre}"
    return nombre


def _expandir_ofertas(result: dict) -> dict:
    """Turn one compact model response into the internal shape.

    Each offer's "p" indexes this response's own "proveedores" list, so this runs
    per response, before chunks are merged. An offer with an invalid or out-of-range
    index is dropped with a warning; a renglón without offers keeps an empty
    proveedores_precios (nobody quotes it).

    Returns:
        {"proveedores": [...], "renglones": [{"renglon", "proveedores_precios":
        {name: {"precio", "marca"}}}]}, the shape the merge and top-3 filter use.
    """
    proveedores = [
        _nombre_de_proveedor(crudo, posicion)
        for posicion, crudo in enumerate(result.get("proveedores") or [])
    ]
    renglones = []
    for renglon_data in result.get("renglones") or []:
        renglon = _numero_de_renglon(renglon_data.get("renglon", ""))
        proveedores_precios: dict = {}
        for oferta in renglon_data.get("ofertas") or []:
            p = oferta.get("p")
            if isinstance(p, bool) or not isinstance(p, int) or not 0 <= p < len(proveedores):
                logger.warning(
                    "Oferta descartada en renglon %s: proveedor %r fuera de la lista (%d proveedores)",
                    renglon, p, len(proveedores),
                )
                continue
            proveedores_precios.setdefault(
                proveedores[p],
                {"precio": oferta.get("precio", ""), "marca": oferta.get("marca", "")},
            )
        renglones.append({"renglon": renglon, "proveedores_precios": proveedores_precios})
    return {"proveedores": proveedores, "renglones": renglones}


def _limpiar_precio(raw: str) -> str:
    """Clean a price string to numeric format, handling Argentine conventions.

    Returns empty string for missing/invalid values. Handles:
      - Argentine format: "1.234,56" -> "1234.56"
      - Comma-only decimal: "12,34" -> "12.34"
      - US format: "1,234.56" -> "1234.56"
      - Currency symbols: "$", "€", "USD", "ARS"
      - Non-parseable values: returns "" and logs a WARNING

    Args:
        raw: Raw price string (e.g., "$1.234,56", "12,5", "no cotiza").

    Returns:
        Numeric string with 2 decimal places (e.g., "12.34"), or "" if
        the value is missing, non-numeric, or explicitly invalid.

    Examples:
        >>> _limpiar_precio("$1.234,56")  -> "1234.56"
        >>> _limpiar_precio("12,34")       -> "12.34"
        >>> _limpiar_precio("no cotiza")   -> ""
        >>> _limpiar_precio("")            -> ""
    """
    if not raw:
        return ""

    stripped = raw.strip()
    if stripped.lower() in ("", "-", "n/a", "no cotiza", "no cotiza", "sin precio", "s/p"):
        return ""

    # Strip currency symbols and whitespace
    cleaned = re.sub(r"[$€\s]|USD|ARS", "", stripped)

    if not cleaned:
        return ""

    # Handle Argentine/European format: "1.234,56" (dot thousands, comma decimal)
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    # Handle comma-only decimal: "12,34"
    elif "," in cleaned and "." not in cleaned:
        cleaned = cleaned.replace(",", ".")
    # Handle multiple dots: "8.100.00000" → last dot is decimal, rest are thousands
    elif cleaned.count(".") > 1:
        integer_part, decimal_part = cleaned.rsplit(".", 1)
        cleaned = integer_part.replace(".", "") + "." + decimal_part
    # else: single dot "1234.56" — no change needed

    try:
        value = float(cleaned)
        return f"{value:.2f}"
    except ValueError:
        logger.warning("Non-numeric price, leaving empty: '%s'", raw)
        return ""


def _guardar_docling_output(
    contenido_extraido: str,
    nombre_base: str,
    cliente: str,
) -> Path:
    """Guarda la salida del parser (docling) en data/Salida/docling_output/

    Args:
        contenido_extraido: El contenido extraído por el parser
        nombre_base: Nombre base del archivo original (sin extensión)
        cliente: ID del cliente/origen

    Returns:
        Path al archivo guardado
    """
    docling_dir = DATA_DIR / "Salida" / "docling_output" / cliente
    docling_dir.mkdir(parents=True, exist_ok=True)

    # Generar nombre único si el archivo ya existe
    nombre_salida = nombre_unico(nombre_base, docling_dir, ".md")
    ruta_salida = docling_dir / nombre_salida

    with open(ruta_salida, "w", encoding="utf-8") as f:
        f.write(contenido_extraido)

    logger.info("Saved docling output: %s (%d chars)", ruta_salida, len(contenido_extraido))
    return ruta_salida


def _comprimir_markdown(markdown: str) -> str:
    """Compress Markdown to reduce tokens before sending to Gemini.

    Removes unnecessary whitespace and formatting:
      - Collapses 3+ consecutive blank lines into 1
      - Strips trailing whitespace from each line
      - Removes lines that are only whitespace

    Args:
        markdown: Document content as a Markdown string.

    Returns:
        Compressed Markdown string.
    """
    # Collapse 3+ consecutive newlines into 2 (one blank line)
    text = re.sub(r'\n{3,}', '\n\n', markdown)

    # Strip trailing whitespace per line and remove empty-only lines
    lines = [line.rstrip() for line in text.split('\n')]
    lines = [line for line in lines if line.strip()]

    result = '\n'.join(lines)

    reduction_pct = ((len(markdown) - len(result)) / len(markdown) * 100) if markdown else 0
    logger.info(
        "Markdown compressed: %d → %d chars (%.1f%% reduction)",
        len(markdown),
        len(result),
        reduction_pct,
    )

    return result


# ======================
# PIPELINE STEPS
# ======================


def _split_markdown_chunks(markdown: str, chunk_size: int = _CHUNK_SIZE) -> list[str]:
    """Split a markdown table into chunks, keeping Items complete.

    Groups rows by Item (identified by a number in the first column that looks
    like an item number). Each Item includes its header row + all provider rows
    that follow it. Chunks contain complete Items only — never splits an Item
    across chunks. This preserves the logical structure of the document.

    Args:
        markdown: Full markdown table from df.to_markdown(index=False).
        chunk_size: Maximum number of Items per chunk.

    Returns:
        List of markdown strings ready to be sent to Gemini individually.
    """
    lines = markdown.split("\n")
    if len(lines) < 3:
        return [markdown]

    md_header = lines[:2]   # column names + separator
    context, items = _group_items(lines[2:])

    if not items:
        return [markdown]

    # Build chunks: each chunk contains up to chunk_size complete Items
    chunks = []
    for i in range(0, len(items), chunk_size):
        chunk_items = items[i : i + chunk_size]
        chunk_lines = md_header + context + [line for item in chunk_items for line in item]
        chunk = "\n".join(chunk_lines)
        chunks.append(chunk)

    return chunks


def _group_items(data_lines: list[str]) -> tuple[list[str], list[list[str]]]:
    """Separate the document context from the Items of a markdown table body.

    Args:
        data_lines: Table lines after the column names + separator.

    Returns:
        (context, items): the lines before the first Item (table headers,
        provider list) and the Items, each a list of lines (header row + its
        provider rows). items is empty when there is no body.
    """
    # Detect table header repetitions (|---|---|---|...)
    # and extract document context (everything before first actual item)
    context_end = 0
    for i, line in enumerate(data_lines):
        cells = [c.strip() for c in line.split("|") if c.strip()]
        if not cells:
            continue
        try:
            # Check if this is an item header (number in first column, not separator)
            if cells[0] != "---" and float(cells[0]) > 0:
                context_end = i
                break
        except ValueError:
            pass

    context = data_lines[:context_end]
    body = data_lines[context_end:]

    if not body:
        return context, []

    # Group body lines into Items. An Item starts with a row where the first
    # cell is a number >= 1. All following rows (providers) belong to that Item
    # until the next Item header.
    items = []
    current_item = []

    for line in body:
        cells = [c.strip() for c in line.split("|") if c.strip()]

        # Skip empty lines and table header separators
        if not cells or cells[0] == "---":
            if current_item:
                current_item.append(line)
            continue

        # Check if this is an Item header (number in first column)
        is_item_header = False
        try:
            num = float(cells[0])
            if num > 0:
                is_item_header = True
        except ValueError:
            pass

        if is_item_header and current_item:
            # Start of new Item — save the previous one
            items.append(current_item)
            current_item = [line]
        else:
            # Provider row or continuation — add to current item
            current_item.append(line)

    # Don't forget the last item
    if current_item:
        items.append(current_item)

    # In flat-text format (no | delimiters), the splitter mistakes quantities for
    # item headers, producing "orphan" items that are just a single number line
    # (the real renglon number) followed by a separate item starting with the
    # quantity. Merge each single-line numeric orphan with the next item so chunk
    # boundaries never fall between a renglon number and its data.
    merged: list[list[str]] = []
    i = 0
    while i < len(items):
        item = items[i]
        non_empty = [ln for ln in item if ln.strip()]
        if len(non_empty) == 1 and i + 1 < len(items):
            try:
                float(non_empty[0].strip())
                merged.append(item + items[i + 1])
                i += 2
                continue
            except ValueError:
                pass
        merged.append(item)
        i += 1

    return context, merged


def _split_chunk_in_half(chunk: str) -> list[str]:
    """Split a markdown chunk into two halves by item count.

    Used as fallback when a chunk is too large for Gemini's output limit.
    Both halves keep the column header and the context before the first
    Item (table headers, provider list).
    Returns [chunk] unchanged if the chunk can't be split (≤1 item).
    """
    lines = chunk.split("\n")
    if len(lines) < 4:
        return [chunk]

    md_header = lines[:2]
    context, items = _group_items(lines[2:])

    if len(items) <= 1:
        return [chunk]

    mid = max(1, len(items) // 2)

    def _build(item_list: list[list[str]]) -> str:
        return "\n".join(md_header + context + [ln for item in item_list for ln in item])

    return [_build(items[:mid]), _build(items[mid:])]


def _extraer_partes(prompt: str, chunk: str, label: str) -> tuple[dict, int, int]:
    """Extract a chunk via Gemini, splitting it recursively on truncation.

    On GeminiTruncationError the chunk is split in half and each half is
    processed the same way, down to a single renglón. A part that still
    truncates and cannot be split counts as failed; its siblings are kept.
    Providers are merged without duplicates and renglones in original order.
    Recursion is bounded: each half has fewer Items than its parent.

    Returns:
        (result, extracted parts, failed parts).
    """
    try:
        return _llamar_gemini_json(prompt, chunk), 1, 0
    except GeminiTruncationError:
        sub_chunks = _split_chunk_in_half(chunk)
        if len(sub_chunks) < 2:
            logger.warning("Chunk %s truncado y no se pudo dividir — parte sin extraer", label)
            return {"proveedores": [], "renglones": []}, 0, 1
        logger.info("Chunk %s truncado — dividiendo en 2 subchunks", label)
        r1, ok1, fail1 = _extraer_partes(prompt, sub_chunks[0], f"{label}.1")
        r2, ok2, fail2 = _extraer_partes(prompt, sub_chunks[1], f"{label}.2")
        merged_providers = list(dict.fromkeys(
            r1.get("proveedores", []) + r2.get("proveedores", [])
        ))
        logger.info(
            "Subchunks de chunk %s resueltos: %d + %d renglones",
            label,
            len(r1.get("renglones", [])),
            len(r2.get("renglones", [])),
        )
        merged = {
            "proveedores": merged_providers,
            "renglones": r1.get("renglones", []) + r2.get("renglones", []),
        }
        return merged, ok1 + ok2, fail1 + fail2


def _extraer_con_division(prompt: str, chunk: str, label: str) -> dict:
    """Extract a chunk with recursive splitting (see _extraer_partes).

    When some parts could not be extracted, the result carries their count
    under "partes_fallidas"; callers must pop it before merging or saving.

    Raises:
        GeminiTruncationError: No part of the chunk could be extracted.
    """
    result, extraidas, fallidas = _extraer_partes(prompt, chunk, label)
    if extraidas == 0:
        raise GeminiTruncationError(f"Chunk {label}: ninguna parte se pudo extraer")
    if fallidas:
        logger.warning("Chunk %s incompleto: %d partes sin extraer", label, fallidas)
        result["partes_fallidas"] = fallidas
    return result


def _process_chunk(prompt: str, chunk: str, chunk_idx: int, total: int) -> dict:
    """Process a single chunk; split recursively on truncation.

    See _extraer_con_division.
    """
    return _extraer_con_division(prompt, chunk, f"{chunk_idx}/{total}")


def _extraer_comparativa(
    markdown: str,
    filepath: Path,
    *,
    session_id: Optional[UUID] = None,
    drogueria_id: Optional[str] = None,
    prompt: str = _PROMPT_UNIFIED,
) -> dict:
    """Extract providers and all items with prices from a comparativa document.

    Processes chunks in parallel (up to _MAX_PARALLEL_CHUNKS concurrent Gemini
    calls). Each chunk is handled by _process_chunk which auto-splits on
    GeminiTruncationError. Results are merged in original order.

    Args:
        markdown: Compressed document content as a Markdown string.
        filepath: Original file path — used only in error messages.
        session_id: Optional session UUID for Supabase partial-result persistence.
            When given, drogueria_id is mandatory (see Raises).
        drogueria_id: droguería del usuario autenticado (obligatorio si se pasa
            session_id — sin fallback silencioso, ver guardar_chunk).
        prompt: Prompt a usar (default: _PROMPT_UNIFIED). Ver _procesar_chunk_pdf.

    Returns:
        Dict with keys "proveedores" (list[str]), "renglones" (list[dict]) and
        "advertencias" (list[str], one per chunk that failed after its retries
        or was only partially extracted).

    Raises:
        NoProvidersDetectedError: If no providers detected across all chunks.
        ValueError: If session_id is given without drogueria_id — persisting
            chunks without a tenant would either fail or (worse) silently skip
            persistence, so this fails fast instead.
    """
    if session_id is not None and drogueria_id is None:
        raise ValueError(
            "drogueria_id es obligatorio cuando se pasa session_id "
            "(persistencia de chunks en Supabase) — no hay fallback silencioso."
        )

    chunks = _split_markdown_chunks(markdown) if len(markdown) > _CHUNK_THRESHOLD else [markdown]
    total = len(chunks)

    if total > 1:
        logger.info(
            "Large document (%d chars): %d chunks of ~%d renglones, %d workers",
            len(markdown), total, _CHUNK_SIZE, min(_MAX_PARALLEL_CHUNKS, total),
        )

    results: list[Optional[dict]] = [None] * total
    incompletos: set[int] = set()
    workers = min(_MAX_PARALLEL_CHUNKS, total)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        future_to_idx = {
            executor.submit(_process_chunk, prompt, chunk, i + 1, total): i
            for i, chunk in enumerate(chunks)
        }
        for future in as_completed(future_to_idx):
            idx = future_to_idx[future]
            try:
                results[idx] = future.result()
                if results[idx].pop("partes_fallidas", 0):
                    incompletos.add(idx)
                logger.info(
                    "Chunk %d/%d completado: %d renglones",
                    idx + 1, total,
                    len((results[idx] or {}).get("renglones", [])),
                )
            except Exception as exc:
                logger.error("Chunk %d/%d falló definitivamente: %s", idx + 1, total, exc)

    advertencias = [
        f"No se pudo extraer el bloque {idx + 1} de {total}." if result is None
        else f"Se extrajo solo parte del bloque {idx + 1} de {total}."
        for idx, result in enumerate(results) if result is None or idx in incompletos
    ]
    all_renglones: list[dict] = []
    providers: list[str] = []

    for idx, result in enumerate(results):
        if not result:
            continue
        for p in result.get("proveedores", []):
            if p not in providers:
                providers.append(p)
        all_renglones.extend(result.get("renglones", []))

        if session_id:
            try:
                guardar_chunk(
                    session_id=session_id, chunk_num=idx, resultado_json=result,
                    drogueria_id=drogueria_id,
                )
            except Exception as exc:
                logger.warning("Error guardando chunk %d en Supabase: %s", idx, exc)

    if not providers:
        raise NoProvidersDetectedError(
            f"No providers detected in document '{filepath.name}'. "
            "The document may not be a valid price comparison, or the format is unrecognized."
        )

    logger.info(
        "Detected %d providers in '%s': %s", len(providers), filepath.name, providers,
    )
    logger.info("Total renglones extracted: %d from %d chunks", len(all_renglones), total)
    return {"proveedores": providers, "renglones": all_renglones, "advertencias": advertencias}


# ======================
# PDF PAGE-BASED CHUNKING
# ======================


def _split_pdf_by_pages(
    ruta_pdf: Path,
    pages_per_chunk: int = _PAGE_CHUNK_SIZE,
    overlap: int = _PAGE_OVERLAP,
) -> list[tuple[Path, int, int]]:
    """Split a PDF into overlapping page-range temp files using pypdf.

    Each chunk contains `pages_per_chunk` pages. Consecutive chunks share
    `overlap` pages so items that fall on a boundary appear complete in at
    least one chunk.

    Args:
        ruta_pdf: Path to the source PDF.
        pages_per_chunk: Maximum pages per chunk.
        overlap: Pages shared between consecutive chunks.

    Returns:
        List of (temp PDF path, first page, last page), pages 1-based and inclusive.
        Caller is responsible for deleting the files.
    """
    from pypdf import PdfReader, PdfWriter  # noqa: PLC0415

    reader = PdfReader(str(ruta_pdf))
    total = len(reader.pages)
    step = max(1, pages_per_chunk - overlap)
    chunks: list[tuple[Path, int, int]] = []

    for start in range(0, total, step):
        end = min(start + pages_per_chunk, total)
        writer = PdfWriter()
        for i in range(start, end):
            writer.add_page(reader.pages[i])

        fd, tmp_str = tempfile.mkstemp(suffix=".pdf")
        os.close(fd)
        tmp_path = Path(tmp_str)
        with open(tmp_path, "wb") as f:
            writer.write(f)
        chunks.append((tmp_path, start + 1, end))

        if end >= total:
            break

    logger.info(
        "PDF split: %d pages → %d chunks (%d pages/chunk, %d overlap)",
        total, len(chunks), pages_per_chunk, overlap,
    )
    return chunks


def _procesar_chunk_pdf(chunk_path: Path, chunk_idx: int, total: int, prompt: str = _PROMPT_UNIFIED) -> dict:
    """Parse a PDF page-chunk to Markdown and extract via Gemini JSON.

    Splits recursively on truncation (see _extraer_con_division).

    Args:
        chunk_path: Path to the temp PDF chunk.
        chunk_idx: 1-based index for logging.
        total: Total number of chunks for logging.
        prompt: Prompt a usar (default: _PROMPT_UNIFIED). Permite inyectar
            instrucciones específicas de cliente (§8) sin tocar la constante global.

    Returns:
        Dict with "proveedores" and "renglones" keys.
    """
    from services.extraccion.parsers import parse_document  # noqa: PLC0415

    markdown = parse_document(chunk_path)
    markdown = _comprimir_markdown(markdown)
    logger.info("PDF chunk %d/%d parsed: %d chars", chunk_idx, total, len(markdown))
    return _extraer_con_division(prompt, markdown, f"PDF {chunk_idx}/{total}")


def _extraer_comparativa_por_paginas(
    ruta_pdf: Path,
    *,
    session_id: Optional[UUID] = None,
    drogueria_id: Optional[str] = None,
    prompt: str = _PROMPT_UNIFIED,
) -> dict:
    """Extract providers and renglones from a large PDF using page-based chunking.

    Splits the PDF into overlapping chunks, processes them in parallel via
    Gemini, then merges. Temp files are deleted after processing regardless
    of success or failure.

    Args:
        ruta_pdf: Path to the source PDF.
        session_id: Optional session UUID for Supabase partial-result persistence.
            When given, drogueria_id is mandatory (see Raises).
        drogueria_id: droguería del usuario autenticado (obligatorio si se pasa
            session_id — sin fallback silencioso, ver guardar_chunk).
        prompt: Prompt a usar (default: _PROMPT_UNIFIED). Ver _procesar_chunk_pdf.

    Returns:
        Dict with "proveedores" (list[str]), "renglones" (list[dict]) and
        "advertencias" (list[str], one per page-chunk that failed or was only
        partially extracted, with its pages).

    Raises:
        NoProvidersDetectedError: If no providers detected across all chunks.
        ValueError: If session_id is given without drogueria_id — persisting
            chunks without a tenant would either fail or (worse) silently skip
            persistence, so this fails fast instead.
    """
    if session_id is not None and drogueria_id is None:
        raise ValueError(
            "drogueria_id es obligatorio cuando se pasa session_id "
            "(persistencia de chunks en Supabase) — no hay fallback silencioso."
        )

    chunks = _split_pdf_by_pages(ruta_pdf)
    chunk_paths = [ruta for ruta, _, _ in chunks]
    total = len(chunk_paths)
    workers = min(_MAX_PARALLEL_CHUNKS, total)

    results: list[Optional[dict]] = [None] * total
    incompletos: set[int] = set()

    with ThreadPoolExecutor(max_workers=workers) as executor:
        future_to_idx = {
            executor.submit(_procesar_chunk_pdf, chunk_paths[i], i + 1, total, prompt): i
            for i in range(total)
        }
        for future in as_completed(future_to_idx):
            idx = future_to_idx[future]
            try:
                results[idx] = future.result()
                if results[idx].pop("partes_fallidas", 0):
                    incompletos.add(idx)
                logger.info(
                    "PDF chunk %d/%d completado: %d renglones",
                    idx + 1, total,
                    len((results[idx] or {}).get("renglones", [])),
                )
            except Exception as exc:
                logger.error("PDF chunk %d/%d falló: %s", idx + 1, total, exc)
            finally:
                try:
                    chunk_paths[idx].unlink(missing_ok=True)
                except Exception:
                    pass

    advertencias = [
        f"No se pudieron extraer las páginas {primera} a {ultima}." if result is None
        else f"Se extrajo solo parte de las páginas {primera} a {ultima}."
        for idx, ((_, primera, ultima), result) in enumerate(zip(chunks, results))
        if result is None or idx in incompletos
    ]
    all_renglones: list[dict] = []
    providers: list[str] = []

    for idx, result in enumerate(results):
        if not result:
            continue
        for p in result.get("proveedores", []):
            if p not in providers:
                providers.append(p)
        all_renglones.extend(result.get("renglones", []))

        if session_id:
            try:
                guardar_chunk(
                    session_id=session_id, chunk_num=idx, resultado_json=result,
                    drogueria_id=drogueria_id,
                )
            except Exception as exc:
                logger.warning("Error guardando chunk %d en Supabase: %s", idx, exc)

    if not providers:
        raise NoProvidersDetectedError(
            f"No providers detected in PDF '{ruta_pdf.name}' across {total} page-chunks. "
            "The document may not be a valid price comparison, or the format is unrecognized."
        )

    logger.info(
        "Page-chunks: %d providers, %d renglones from %d chunks",
        len(providers), len(all_renglones), total,
    )
    return {"proveedores": providers, "renglones": all_renglones, "advertencias": advertencias}


def _ofertas_con_precio(all_data: dict) -> list[dict]:
    """Every offer with a valid price, grouped by renglon in reading order.

    Groups all providers for the same renglon number (handles duplicates from
    page-overlap chunking: the same provider in two chunks keeps the first value).
    An empty renglon is numbered by its position. Prices go through
    _limpiar_precio; offers without a valid price are left out.

    Args:
        all_data: Dict with "proveedores" and "renglones" keys.

    Returns:
        List of dicts with keys renglon, proveedor, marca, precio, the values the
        CSV gets (";" removed, "sin proveedor" / "sin marca" when empty).
    """
    renglon_providers: dict = {}

    for idx, renglon_data in enumerate(all_data.get("renglones", []), start=1):
        renglon = renglon_data.get("renglon", "")
        if not renglon or str(renglon).strip() == "":
            renglon = idx

        proveedores_precios: dict = renglon_data.get("proveedores_precios", {})
        if not proveedores_precios:
            continue

        por_proveedor = renglon_providers.setdefault(renglon, {})
        for proveedor, datos in proveedores_precios.items():
            por_proveedor.setdefault(proveedor, datos)

    ofertas: list[dict] = []

    for renglon, proveedores_precios in renglon_providers.items():
        # Supports both new format {"precio": "12.50", "marca": "BRAND"} and
        # legacy format where the value is a plain price string "12.50".
        validas: list[dict] = []
        for proveedor, datos in proveedores_precios.items():
            if isinstance(datos, dict):
                precio_raw = datos.get("precio", "")
                marca_proveedor = datos.get("marca", "")
            else:
                precio_raw = datos
                marca_proveedor = ""

            precio_limpio = _limpiar_precio(str(precio_raw))
            if not precio_limpio:
                continue
            validas.append(_oferta_csv(renglon, proveedor, marca_proveedor, precio_limpio))

        if not validas:
            logger.warning("Renglon %s has no valid prices from any provider, skipping", renglon)
            continue
        ofertas.extend(validas)

    return ofertas


def _oferta_csv(renglon, proveedor, marca, precio: str) -> dict:
    """One offer with the values the CSV gets: ";" removed, "sin proveedor" / "sin marca"
    when empty."""
    return {
        "renglon": renglon,
        "proveedor": str(proveedor).replace(";", "").strip() or "sin proveedor",
        "marca": str(marca).replace(";", "").strip() or "sin marca",
        "precio": precio,
    }


def _filas_csv(all_data: dict, cliente: str) -> list[dict]:
    """CSV rows: every offer of _ofertas_con_precio, sorted by renglon and price.

    Renglones keep the order they first appear in the document (item numbers such
    as "12", "3.1" or "12-A" do not sort as text or as numbers). Within a renglon
    offers go by ascending price; equal prices keep the reading order. No offer is
    left out: how many to show or use is decided in presupuestacion (DEC-3).

    Args:
        all_data: Dict with "proveedores" and "renglones" keys.
        cliente: Client name derived from the filename.

    Returns:
        List of row dicts with keys: renglon, proveedor, marca,
        precio, cliente — ready for csv.DictWriter.
    """
    return _ordenar_filas(_ofertas_con_precio(all_data), cliente)


def _ordenar_filas(ofertas: list[dict], cliente: str) -> list[dict]:
    """CSV rows of offers in reading order: renglones in first-seen order, then ascending
    price (ties keep the reading order), with the cliente column (see _filas_csv)."""
    cliente_clean = str(cliente).replace(";", "")

    por_renglon: dict = {}
    for oferta in ofertas:
        por_renglon.setdefault(oferta["renglon"], []).append(oferta)

    rows: list[dict] = []
    for ofertas in por_renglon.values():
        ofertas_por_precio = sorted(ofertas, key=lambda o: float(o["precio"]))
        rows.extend({**oferta, "cliente": cliente_clean} for oferta in ofertas_por_precio)

    logger.info("CSV rows: %d offers in %d renglones for cliente '%s'", len(rows), len(por_renglon), cliente)
    return rows


# ======================
# CSV AND FULL RESULT WRITING
# ======================

# Version of the full-result JSON format below; bump it when the shape changes.
RESULTADO_JSON_VERSION = 1


def _escribir_resultado_json(
    all_data: dict,
    csv_path: Path,
    nombre_archivo: str,
    cliente: str,
) -> Optional[Path]:
    """Write the full extraction result next to the CSV (same folder and name, .json).

    Keeps every offer with a valid price, as the CSV does (DEC-3), plus the
    warnings. UTF-8, without ASCII escapes:

        {"version": 1, "tipo_documento": "comparativa",
         "archivo": <original filename>, "cliente": <cliente>,
         "proveedores": [<every provider read>],
         "advertencias": [<parts that could not be extracted>],
         "ofertas": [{"renglon": "1", "proveedor": ..., "marca": ..., "precio": "12.50"}]}

    "ofertas" come from _ofertas_con_precio, in reading order (not sorted by price
    like the CSV); renglon is a string.

    A write error is logged and returns None: the CSV is still the extraction's
    output, so losing the JSON must not fail it.

    Returns:
        Path to the JSON, or None if it could not be written.
    """
    resultado = {
        "version": RESULTADO_JSON_VERSION,
        "tipo_documento": "comparativa",
        "archivo": nombre_archivo,
        "cliente": cliente,
        "proveedores": all_data.get("proveedores", []),
        "advertencias": all_data.get("advertencias", []),
        "ofertas": [
            {**oferta, "renglon": str(oferta["renglon"])}
            for oferta in _ofertas_con_precio(all_data)
        ],
    }
    return _guardar_resultado_json(resultado, csv_path)


def _guardar_resultado_json(resultado: dict, csv_path: Path) -> Optional[Path]:
    """Write resultado next to the CSV (same folder and name, .json), UTF-8 without ASCII
    escapes. A write error is logged and returns None (see _escribir_resultado_json)."""
    resultado_path = csv_path.with_suffix(".json")
    try:
        with open(resultado_path, "w", encoding="utf-8") as f:
            json.dump(resultado, f, ensure_ascii=False, indent=2)
    except (OSError, TypeError, ValueError) as exc:
        logger.error("Could not write the full result %s: %s", resultado_path, exc)
        return None

    logger.info("Full result written: %s (%d offers)", resultado_path, len(resultado["ofertas"]))
    return resultado_path


def _escribir_csv(rows: list[dict], nombre_base: str, cliente: str) -> Path:
    """Write assembled rows to a CSV file in the output directory.

    Uses semicolon (;) as delimiter and UTF-8 encoding (no BOM).
    Applies nombre_unico() to avoid filename collisions.

    Args:
        rows: List of row dicts from _filas_csv().
        nombre_base: Stem of the original filename (no extension).
        cliente: Client identifier used to select the output subdirectory.

    Returns:
        Path to the written CSV file.
    """
    output_dir = get_output_dir(base_dir=COMPARATIVAS_OUTPUT_BASE, origen_id=cliente)

    csv_filename = nombre_unico(nombre_base, output_dir, ".csv")
    csv_path = output_dir / csv_filename

    fieldnames = ["renglon", "proveedor", "marca", "precio", "cliente"]

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=fieldnames,
            delimiter=";",
            quoting=csv.QUOTE_MINIMAL,
        )
        writer.writeheader()
        writer.writerows(rows)

    logger.info("CSV written: %s (%d rows)", csv_path, len(rows))
    return csv_path


def _mover_a_procesados(ruta_archivo: Path, nombre_base: str, extension: str, cliente: str) -> Path:
    """Move the original source file to the Procesados directory.

    Args:
        ruta_archivo: Current (temp) path of the source file.
        nombre_base: Stem of the original filename.
        extension: File extension including leading dot (e.g., ".xlsx").
        cliente: Client identifier for the destination subdirectory.

    Returns:
        Path where the file was moved.
    """
    processed_dir = get_processed_dir(base_dir=COMPARATIVAS_OUTPUT_BASE, origen_id=cliente)

    dest_filename = nombre_unico(nombre_base, processed_dir, extension)
    dest_path = processed_dir / dest_filename

    shutil.move(str(ruta_archivo), str(dest_path))
    logger.info("Moved original to Procesados: %s", dest_path)
    return dest_path


# ======================
# PUBLIC ENTRY POINT
# ======================


@dataclass
class ResultadoComparativa:
    """CSV written by procesar_comparativa plus the parts of the document that could not be
    extracted (fixed Spanish messages, empty when nothing was lost), the full-result
    JSON (see _escribir_resultado_json; None if it could not be written) and the agent's
    trace: the same dict the JSON keeps under "traza", which main.py hands to cerrar_sesion
    for processing_sessions.traza (task 2.5). None in the previous flow."""

    csv_path: Path
    advertencias: list[str] = field(default_factory=list)
    resultado_path: Optional[Path] = None
    traza: Optional[dict] = None


# Full-result JSON written by the agent (_procesar_con_agente): version 1 plus excluded offers
# and the trace. "ofertas" keeps the meaning of version 1 (the offers the CSV gets), so readers
# of version 1 (linea_base_comparativas) still read only included offers.
RESULTADO_JSON_VERSION_AGENTE = 2


def _oferta_json_agente(oferta) -> dict:
    """One OfertaProcesada as the JSON keeps it: the CSV values, the post-process decision, the
    sheet it was read from ("hoja", added in task 1.32 without a version bump; None for PDF/HTML,
    absent in older results) and, under "extraida", what the model read, so the post-process can
    be re-applied (design 3.7)."""
    return {
        **_oferta_csv(oferta.renglon, oferta.proveedor, oferta.marca_normalizada, oferta.precio_normalizado),
        "incluida": oferta.incluida,
        "motivo_exclusion": oferta.motivo_exclusion,
        "hoja": oferta.hoja,   # sheet it was read from, None for PDF/HTML (task 1.32)
        "extraida": oferta.model_dump(include={"precio", "marca", "nota", "alt", "desestimada", "adjudicada"}),
    }


def _procesar_con_agente(
    ruta_archivo: Path,
    nombre_archivo: str,
    nombre_base: str,
    extension: str,
    cliente: str,
    instrucciones_extra: Optional[str],
    *,
    drogueria_id: Optional[str] = None,
    cliente_id: Optional[str] = None,
    client: Any = None,
) -> ResultadoComparativa:
    """COMPARATIVAS_AGENTE=on: extract with comparativas_agente.ejecutar and write the same
    outputs as the previous flow (design 2). drogueria_id, cliente_id and client go to the agent
    only when given (its format memory lookup, task 3.3): without them it is called as before.

    - CSV: the included offers, same columns, cleaning, order and path as _filas_csv and
      _escribir_csv. Excluded offers never reach it (spec, "resultado completo").
    - JSON next to the CSV (version RESULTADO_JSON_VERSION_AGENTE): the version 1 fields,
      "ofertas" (included) and "excluidas" (with motivo_exclusion) in reading order, and
      "traza" (Traza plus the typo map version, the fingerprint, null for a document without
      headers (odd comparativas-3-5b-huella S2), and, task 3.3, "perfil": the
      analyzer's profile without providers, what validation saves as the format; absent when
      the agent result has no profile). A write error is logged and gives resultado_path None,
      as before.
    - traza: the same dict as the JSON's "traza" (JSON-ready: int keys become strings), even
      when the JSON could not be written; main.py stores it in processing_sessions.traza.
    - advertencias: the agent's, one per block part it could not extract (partial).

    Not done here, unlike the previous flow: the per-chunk partial results in Supabase
    (guardar_chunk) and the parsed Markdown copy (_guardar_docling_output).
    """
    # Lazy import: the agent is loaded only when the flag is on.
    from services.extraccion import comparativas_agente  # noqa: PLC0415

    memoria_kwargs = {
        clave: valor
        for clave, valor in (("drogueria_id", drogueria_id), ("cliente_id", cliente_id), ("client", client))
        if valor is not None
    }
    resultado = comparativas_agente.ejecutar(
        ruta_archivo, instrucciones_cliente=instrucciones_extra, **memoria_kwargs
    )

    incluidas = [o for o in resultado.ofertas if o.incluida]
    rows = _ordenar_filas(
        [_oferta_csv(o.renglon, o.proveedor, o.marca_normalizada, o.precio_normalizado) for o in incluidas],
        cliente,
    )
    csv_path = _escribir_csv(rows, nombre_base, cliente)
    traza = {
        **resultado.traza.model_dump(mode="json"),
        "marcas_tipeo": resultado.marcas_tipeo,
        "huella": resultado.huella,
    }
    if resultado.perfil is not None:
        from services.extraccion.comparativas_agente.memoria import perfil_sin_proveedores  # noqa: PLC0415

        traza["perfil"] = perfil_sin_proveedores(resultado.perfil)
    resultado_path = _guardar_resultado_json(
        {
            "version": RESULTADO_JSON_VERSION_AGENTE,
            "tipo_documento": "comparativa",
            "archivo": nombre_archivo,
            "cliente": cliente,
            "proveedores": resultado.proveedores,
            "advertencias": resultado.advertencias,
            "ofertas": [_oferta_json_agente(o) for o in incluidas],
            "excluidas": [_oferta_json_agente(o) for o in resultado.ofertas if not o.incluida],
            "traza": traza,
        },
        csv_path,
    )

    _mover_a_procesados(ruta_archivo, nombre_base, extension, cliente)

    return ResultadoComparativa(
        csv_path=csv_path,
        advertencias=list(resultado.advertencias),
        resultado_path=resultado_path,
        traza=traza,
    )


def procesar_comparativa(
    ruta_archivo: Path,
    nombre_original: Optional[str] = None,
    *,
    session_id: Optional[UUID] = None,
    drogueria_id: Optional[str] = None,
    instrucciones_extra: Optional[str] = None,  # §8: formato por cliente, ver v_formato_para_prompt
    cliente_id: Optional[str] = None,  # upload hint for the agent's format memory (task 3.3)
    client: Any = None,  # Supabase (service_role) client for that lookup; None: no lookup
) -> ResultadoComparativa:
    """Process a price comparison document using optimized single-extraction flow.

    With COMPARATIVAS_AGENTE=on the agent extracts instead (_procesar_con_agente):
    same return value and outputs. The steps below are the flow with the flag off.

    Pipeline:
      1. Parse document to Markdown via parse_document() (parser router).
      2. Compress Markdown to reduce tokens.
      3. Extract cliente from filename via obtener_cliente().
      4. Unified extraction: _extraer_comparativa() in 1 Gemini call.
      5. Rows: _filas_csv() keeps every offer with a valid price, by renglon
         (document order) and ascending price (Python, no API). No top 3 here:
         presupuestacion applies it (DEC-3).
      6. Write CSV to output directory, and the full-result JSON next to it.
      7. Move original file to Procesados/ directory.

    API calls: 1 total (unified extraction), regardless of how many providers
    are in the document.

    Args:
        ruta_archivo: Path to the (temp) uploaded file on disk.
        nombre_original: Original filename as provided by the user (optional).
            Used to derive nombre_base, extension, and cliente. Falls back to
            ruta_archivo.name if not provided.

    Returns:
        ResultadoComparativa with the generated CSV, one warning per chunk that
        could not be extracted (the extraction then ends in 'partial') and the
        full-result JSON path (None if writing it failed).

    Raises:
        NoProvidersDetectedError: If no providers are detected.
        json.JSONDecodeError: If Gemini returns unparseable JSON after retries,
            or no offer with a valid price is left.
        UnsupportedFormatError: If the file extension is not supported by
            the parser router.
        ParserError: If document parsing fails at the format layer.
    """
    # Lazy import to avoid circular dependency at module load time
    from services.extraccion.parsers import parse_document  # noqa: PLC0415

    if nombre_original:
        nombre_base = Path(nombre_original).stem
        extension = Path(nombre_original).suffix.lower()
    else:
        nombre_base = ruta_archivo.stem
        extension = ruta_archivo.suffix.lower()

    cliente = obtener_cliente(nombre_base)

    logger.info(
        "Processing comparativa: '%s' | cliente: '%s'",
        nombre_original or ruta_archivo.name,
        cliente,
    )

    if comparativas_agente_activo():
        return _procesar_con_agente(
            ruta_archivo, nombre_original or ruta_archivo.name, nombre_base, extension, cliente,
            instrucciones_extra, drogueria_id=drogueria_id, cliente_id=cliente_id, client=client,
        )

    prompt_efectivo = (
        f"{_PROMPT_UNIFIED}\n\nINSTRUCCIONES ESPECIFICAS DE ESTE CLIENTE:\n{instrucciones_extra}\n"
        if instrucciones_extra
        else _PROMPT_UNIFIED
    )

    # Determine extraction strategy: large PDFs use page-based chunking;
    # everything else uses the markdown-based flow.
    es_pdf = extension == ".pdf"
    usar_page_chunks = False

    if es_pdf:
        try:
            from pypdf import PdfReader  # noqa: PLC0415
            total_pages = len(PdfReader(str(ruta_archivo)).pages)
            usar_page_chunks = total_pages > _PDF_PAGE_THRESHOLD
            logger.info("PDF detected: %d pages (threshold=%d)", total_pages, _PDF_PAGE_THRESHOLD)
        except Exception as exc:
            logger.warning("Could not count PDF pages (%s) — falling back to markdown flow", exc)

    if usar_page_chunks:
        # New flow: split PDF by pages, parse each chunk, merge results
        all_data = _extraer_comparativa_por_paginas(
            ruta_archivo, session_id=session_id, drogueria_id=drogueria_id, prompt=prompt_efectivo
        )
    else:
        # Existing flow: parse full document to Markdown, chunk if too large
        markdown = parse_document(ruta_archivo)
        logger.info("Document parsed to Markdown (%d chars)", len(markdown))

        _guardar_docling_output(markdown, nombre_base, cliente)
        markdown = _comprimir_markdown(markdown)
        all_data = _extraer_comparativa(
            markdown, ruta_archivo, session_id=session_id, drogueria_id=drogueria_id,
            prompt=prompt_efectivo,
        )

    if not all_data.get("renglones"):
        raise json.JSONDecodeError(
            "No items could be extracted from document",
            "",
            0,
        )

    # 4. Rows: every offer with a valid price, by renglon and price (Python, no API call)
    rows = _filas_csv(all_data, cliente)

    if not rows:
        raise json.JSONDecodeError(
            "No offer with a valid price in the document",
            "",
            0,
        )

    # 5. Write CSV
    csv_path = _escribir_csv(rows, nombre_base, cliente)
    resultado_path = _escribir_resultado_json(
        all_data, csv_path, nombre_original or ruta_archivo.name, cliente
    )

    # 6. Move original to Procesados
    _mover_a_procesados(ruta_archivo, nombre_base, extension, cliente)

    return ResultadoComparativa(
        csv_path=csv_path,
        advertencias=all_data.get("advertencias", []),
        resultado_path=resultado_path,
    )
