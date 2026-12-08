"""
Parser Router: services/extraccion/parsers.py

Public entry points:
  parse_document(filepath) -> str
  parse_document_orden_compra(filepath) -> str   (orden_compra PDF variant)
  parse_document_fragmentos(filepath) -> list[Fragmento]
      (comparativas agent: the same content split into fragments that keep
      their provenance — PDF page range or spreadsheet sheet name)

Routes any supported document format to the appropriate private parser.
All handlers return a UTF-8 string with Unix line endings.

Supported formats:
  .xlsx / .xls  -> _parse_excel()  (pandas + openpyxl/xlrd)
  .ods          -> _parse_ods()    (pandas + odf engine)
  .pdf          -> _parse_pdf()    (pdfplumber native → Docling lightweight → Vision)
  .html / .htm  -> _parse_html()   (BeautifulSoup4; parse_document_fragmentos uses
                   _parse_html_con_tablas(): data tables as markdown tables)
  .jpg / .jpeg / .png / .tiff / .tif -> _parse_image() (Gemini Vision)

Anything else raises UnsupportedFormatError.
"""

import bisect
import gc
import logging
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

import pandas as pd
from bs4 import BeautifulSoup, NavigableString

from services.extraccion.config import CLIENT, generate_with_fallback

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Optional docling import — guarded so Windows install failures are tolerated
# ---------------------------------------------------------------------------
try:
    import docling_core  # noqa: F401
    DOCLING_AVAILABLE = True
except ImportError:
    DOCLING_AVAILABLE = False
    logger.warning(
        "docling not installed. PDFs will be processed via Gemini Vision fallback."
    )

try:
    import fitz  # PyMuPDF
    PYMUPDF_AVAILABLE = True
except ImportError:
    PYMUPDF_AVAILABLE = False
    logger.warning("PyMuPDF not installed. Scanned PDF detection disabled (assumes native).")

try:
    import pdfplumber
    PDFPLUMBER_AVAILABLE = True
except ImportError:
    PDFPLUMBER_AVAILABLE = False
    logger.warning("pdfplumber not installed. Native PDF extraction will fall back to Docling.")

# ---------------------------------------------------------------------------
# Vision prompt (exact text per spec)
# ---------------------------------------------------------------------------
_VISION_PROMPT = (
    "Extract all text from this document. "
    "Preserve table structure as Markdown tables. "
    "Return only the extracted text with no additional commentary."
)

# ---------------------------------------------------------------------------
# Custom Exceptions
# ---------------------------------------------------------------------------


class UnsupportedFormatError(ValueError):
    """Raised when the file extension is not in the supported set."""

    def __init__(self, extension: str):
        self.extension = extension
        super().__init__(f"Unsupported file format: '{extension}'")


class ParserError(RuntimeError):
    """Raised when document parsing fails due to a system-level error.

    Wraps the original exception with context about which file failed.
    """

    def __init__(self, filepath: Path, cause: Exception):
        self.filepath = filepath
        self.cause = cause
        super().__init__(f"Failed to parse '{filepath.name}': {cause}")


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _split_pdf_by_pages(filepath: Path, pages_per_chunk: int = 50) -> list[Path]:
    """Split a PDF into smaller chunks by page count.

    Creates temporary PDF files, each containing at most pages_per_chunk pages.
    Temporary chunks are stored in the system temp directory and cleaned up
    after processing (via caller responsibility or context manager).

    Args:
        filepath: Path to the input PDF file.
        pages_per_chunk: Maximum pages per chunk (default 50).

    Returns:
        List of Path objects pointing to temporary chunk PDF files.
        Empty list if the PDF has <= pages_per_chunk pages (no split needed).

    Raises:
        ImportError: If PyPDF is not installed.
        Exception: If PDF reading/writing fails.
    """
    try:
        from pypdf import PdfReader, PdfWriter  # noqa: PLC0415
    except ImportError:
        logger.error("pypdf not installed. Cannot split large PDFs.")
        raise ImportError("pypdf is required for PDF chunking. Install via: pip install pypdf>=4.0.0")

    reader = PdfReader(str(filepath))
    total_pages = len(reader.pages)

    if total_pages <= pages_per_chunk:
        logger.debug("PDF has %d pages, no split needed", total_pages)
        return []

    chunks = []
    import tempfile
    temp_dir = Path(tempfile.gettempdir())

    for i in range(0, total_pages, pages_per_chunk):
        chunk_start = i
        chunk_end = min(i + pages_per_chunk, total_pages)
        chunk_num = i // pages_per_chunk

        writer = PdfWriter()
        for page_num in range(chunk_start, chunk_end):
            writer.add_page(reader.pages[page_num])

        chunk_filename = f"docling_chunk_{filepath.stem}_{chunk_num}.pdf"
        chunk_path = temp_dir / chunk_filename

        with open(chunk_path, "wb") as f:
            writer.write(f)

        chunks.append(chunk_path)
        logger.info(
            "PDF chunk %d: pages %d-%d → %s",
            chunk_num,
            chunk_start + 1,
            chunk_end,
            chunk_path.name,
        )

    logger.info(
        "PDF split: %d pages → %d chunks of ~%d pages",
        total_pages,
        len(chunks),
        pages_per_chunk,
    )
    return chunks


def _docling_convert(filepath: Path, lightweight: bool = False):
    """Encapsulate docling API call.

    Returns a conversion result object with a .document attribute.
    Isolated here so the docling version-specific API is easy to swap.

    Args:
        filepath: Path to the file to convert.
        lightweight: If True, disables page image generation to reduce RAM usage.

    Returns:
        A docling conversion result with .document attribute.
    """
    from docling.document_converter import DocumentConverter  # noqa: PLC0415
    if lightweight:
        try:
            from docling.datamodel.base_models import InputFormat  # noqa: PLC0415
            from docling.datamodel.pipeline_options import PdfPipelineOptions  # noqa: PLC0415
            from docling.document_converter import PdfFormatOption  # noqa: PLC0415
            pipeline_options = PdfPipelineOptions(generate_page_images=False)
            converter = DocumentConverter(
                format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)}
            )
        except Exception:
            converter = DocumentConverter()
    else:
        converter = DocumentConverter()
    return converter.convert(str(filepath))


def is_scanned_pdf(path: Path, sample_pages: int = 3) -> bool:
    """Detect scanned PDFs by checking text density BEFORE any heavy processing.

    Uses PyMuPDF to read the native text layer directly — fast and low-memory.
    Returns True if fewer than 50% of sampled pages contain more than 50 chars,
    which indicates the PDF has no embedded text (i.e., it's image-only/scanned).

    Falls back to False (assume native) if PyMuPDF is not installed.
    """
    if not PYMUPDF_AVAILABLE:
        return False
    doc = fitz.open(str(path))
    try:
        pages_to_check = min(sample_pages, len(doc))
        if pages_to_check == 0:
            return False
        text_pages = sum(
            1 for i in range(pages_to_check)
            if len(doc[i].get_text()) > 50
        )
        return (text_pages / pages_to_check) < 0.5
    finally:
        doc.close()


def _merge_fragmented_rows(rows: list[list]) -> list[list]:
    """Merge continuation rows into the preceding row.

    A continuation row has content only in the first cell — all other cells
    are None or empty. This happens when a provider name wraps to the next
    visual line in the source document but belongs to the same table row.
    """
    merged: list[list] = []
    for row in rows:
        first_has_content = row[0] is not None and str(row[0]).strip()
        rest_all_empty = all(c is None or str(c).strip() == "" for c in row[1:])
        if merged and first_has_content and rest_all_empty:
            prev_text = str(merged[-1][0] or '').strip()
            merged[-1][0] = (prev_text + " " + str(row[0]).strip()).strip()
        else:
            merged.append(list(row))
    return merged


def _clean_brand(raw: str) -> str:
    """Strip PM/C. catalog codes and trailing notes from a brand entry.

    Examples:
      "ELEA PM59408"                   -> "ELEA"
      "ELEA PHOENIX PM59408"           -> "ELEA PHOENIX"
      "LEPETIT/LAFEDAR PM48886/44893"  -> "LEPETIT/LAFEDAR"
      "RICHET CAJA X 200"              -> "RICHET"
      "LAFEDAR VTO 07/26"              -> "LAFEDAR"
      "BETA PM48647 x8"                -> "BETA"
    """
    brand = raw.strip()
    brand = re.sub(r"\s+(?:PM|C\.)\s*\d[\d/]*.*$", "", brand, flags=re.IGNORECASE)
    brand = re.sub(
        r"\s+(?:CAJA|VTO\.?|x\s*\d|\(|BLISTER|SEGUN|INGRESA|ALT\.?|NO\s+SE|CAJA\s+CERRADA).*$",
        "",
        brand,
        flags=re.IGNORECASE,
    ).strip()
    return brand


def _distribute_brands(rows: list[list]) -> list[list]:
    """Redistribute brand lists from merged cells to individual provider rows.

    In comparativas PDFs, pdfplumber extracts the brand info for ALL providers
    as a single multiline cell (\\n-separated) in ONE provider's Description
    column. Two patterns occur:
      A) Brand-list row has no price (standalone brand cell)
      B) Brand-list row also has a price (pdfplumber merged it with the first
         provider's row)

    This function:
      1. Finds rows where Description has \\n (with or without price)
      2. Splits brands by \\n, cleans catalog codes via _clean_brand()
      3. Distributes the N-th brand to the N-th price row in that item block
      4. Clears the multiline list from the source row

    Column layout assumed: 0=Proveedor, 1=Item, 3=Descripción, 5=PU
    """
    ITEM_COL = 1
    DESC_COL = 3
    PRICE_COL = 5

    if not rows or not any(len(r) > PRICE_COL for r in rows):
        return rows

    result = [list(r) for r in rows]

    # Group rows into item blocks: new block starts when ITEM_COL has a digit
    groups: list[list[int]] = []
    current: list[int] = []
    for i, row in enumerate(result):
        item_val = row[ITEM_COL] if len(row) > ITEM_COL else None
        if item_val is not None and str(item_val).strip().isdigit():
            if current:
                groups.append(current)
            current = [i]
        else:
            current.append(i)
    if current:
        groups.append(current)

    for group in groups:
        # Find first brand-list row: Description has \n (with or without price).
        # pdfplumber sometimes merges the brand list into the first provider row,
        # which means that row can have both \n-separated brands AND a price.
        bl_idx: int | None = None
        bl_desc = ""
        for i in group:
            row = result[i]
            desc = str(row[DESC_COL]) if len(row) > DESC_COL and row[DESC_COL] is not None else ""
            if "\n" in desc:
                bl_idx = i
                bl_desc = desc
                break

        if bl_idx is None:
            continue

        # Build ordered list of valid (non-No-cotiza) brands
        valid_brands: list[str] = []
        for line in bl_desc.split("\n"):
            b = _clean_brand(line)
            if b and b.lower() not in ("no cotiza", "nc", "no cotiza."):
                valid_brands.append(b)

        # Clear the multiline Description regardless of whether brands found
        result[bl_idx][DESC_COL] = ""

        if not valid_brands:
            continue

        # Collect ALL price rows in order (including bl_idx if it has price).
        # When bl_idx has price, brand[0] goes to it; remaining brands go to
        # subsequent price rows in document order.
        price_rows = [
            i for i in group
            if len(result[i]) > PRICE_COL
            and result[i][PRICE_COL] is not None
            and str(result[i][PRICE_COL]).strip()
        ]

        # N-th brand -> N-th price row
        for n, row_i in enumerate(price_rows):
            if n < len(valid_brands):
                result[row_i][DESC_COL] = valid_brands[n]

    return result


def _rows_to_markdown(rows: list[list]) -> str:
    """Convert a pdfplumber table (list of rows) to a Markdown pipe table."""
    if not rows:
        return ""
    str_rows = [[str(c).replace('\n', ' ').strip() if c is not None else "" for c in row] for row in rows]
    str_rows = [row for row in str_rows if any(cell for cell in row)]
    if not str_rows:
        return ""
    ncols = max(len(row) for row in str_rows)
    str_rows = [row + [""] * (ncols - len(row)) for row in str_rows]
    lines = [
        "| " + " | ".join(str_rows[0]) + " |",
        "| " + " | ".join(["---"] * ncols) + " |",
    ]
    for row in str_rows[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _extract_native_pdf(filepath: Path) -> str:
    """Extract text from a native PDF using pdfplumber.

    Accumulates all table rows across pages into a single Markdown table,
    deduplicating repeated page headers. If a page header differs from the
    canonical one, logs a WARNING and includes it as a new section (never
    discards silently). Text-only pages are appended after the table.

    Raises RuntimeError if pdfplumber is not installed.
    """
    if not PDFPLUMBER_AVAILABLE:
        raise RuntimeError("pdfplumber is not installed")

    table_rows: list[list] = []
    canonical_header = None           # tuple[str, ...] established from first table
    header_variants: set = set()
    text_parts: list[str] = []

    with pdfplumber.open(str(filepath)) as pdf:
        page_count = len(pdf.pages)
        for page_num, page in enumerate(pdf.pages, start=1):
            tables = page.extract_tables()
            if tables:
                for table in tables:
                    merged = _merge_fragmented_rows(table)
                    if not merged:
                        continue
                    this_header = tuple(
                        str(c).replace('\n', ' ').strip() if c is not None else ""
                        for c in merged[0]
                    )
                    if canonical_header is None:
                        canonical_header = this_header
                        header_variants.add(this_header)
                        table_rows.extend(merged)
                    elif this_header == canonical_header:
                        table_rows.extend(merged[1:])   # skip duplicate header
                    else:
                        if this_header not in header_variants:
                            logger.warning(
                                "Header variante en pág %d: %s (esperado: %s)",
                                page_num, this_header, canonical_header,
                            )
                            header_variants.add(this_header)
                        table_rows.extend(merged)       # include variant header
            else:
                text = page.extract_text()
                if text and text.strip():
                    text_parts.append(text.strip())

    parts: list[str] = []
    if table_rows:
        table_rows = _distribute_brands(table_rows)
        md = _rows_to_markdown(table_rows)
        if md:
            parts.append(md)
    parts.extend(text_parts)

    result = "\n\n".join(parts)
    variant_info = f", {len(header_variants)} variantes de header" if len(header_variants) > 1 else ""
    logger.info(
        "pipeline=native_pdf file=%s pages=%d chars=%d%s",
        filepath.name, page_count, len(result), variant_info,
    )
    return result


def _extract_native_pdf_orden_compra(filepath: Path) -> str:
    """Extract text from a native PDF, dedicated to orden_compra documents.

    Deliberately separate from `_extract_native_pdf` (used by licitación and
    comparativa) — real client purchase orders have a different shape:
    free-text header (cliente, CUIT, número de orden, fecha) mixed with a
    small line-items table on the SAME page, often printed from a web system
    with no visible table borders. `_extract_native_pdf` drops a page's free
    text entirely whenever pdfplumber finds ANY table on it, which silently
    loses that header on real OC documents. This function never does that:

    1. `page.extract_text()` is always extracted, for every page — the table
       (if any) is appended as enrichment, never as a replacement.
    2. Table detection tries the default (lines/lines) strategy first. If
       that yields at most 1 row (no real data rows — common when a
       browser-printed PDF has no ruled column/row borders), it retries with
       `vertical_strategy="text"` / `horizontal_strategy="lines"` before
       giving up. Verified empirically against a real border-less OC PDF:
       the default strategy detects only the header row; text/lines detects
       the header AND both data rows (text/text over-splits the whole page
       into unrelated cells, since there is no table region to bound it —
       lines still exist above/below the table even though the borders
       between columns don't).
    3. Failing both strategies is not an error: the free text already
       captured in step 1 has the full information; the table is optional
       support only.

    No `_distribute_brands` or any other comparativa-specific logic.

    Raises RuntimeError if pdfplumber is not installed.
    """
    if not PDFPLUMBER_AVAILABLE:
        raise RuntimeError("pdfplumber is not installed")

    parts: list[str] = []

    with pdfplumber.open(str(filepath)) as pdf:
        page_count = len(pdf.pages)
        for page_num, page in enumerate(pdf.pages, start=1):
            text = page.extract_text()
            if text and text.strip():
                parts.append(text.strip())

            merged_tables = [
                merged for table in page.extract_tables()
                if len(merged := _merge_fragmented_rows(table)) > 1
            ]
            if not merged_tables:
                alt_tables = page.extract_tables(table_settings={
                    "vertical_strategy": "text",
                    "horizontal_strategy": "lines",
                })
                merged_tables = [
                    merged for table in alt_tables
                    if len(merged := _merge_fragmented_rows(table)) > 1
                ]

            for merged in merged_tables:
                md = _rows_to_markdown(merged)
                if md:
                    parts.append(md)

    result = "\n\n".join(parts)
    logger.info(
        "pipeline=native_pdf_orden_compra file=%s pages=%d chars=%d",
        filepath.name, page_count, len(result),
    )
    return result


# ---------------------------------------------------------------------------
# Private parsers
# ---------------------------------------------------------------------------


def _parse_excel(filepath: Path) -> str:
    """Parse an Excel file (.xlsx or .xls) to a Markdown table.

    Uses openpyxl engine for .xlsx, xlrd for .xls. Reads with header=None
    to preserve raw document structure. NaN values are replaced with empty
    strings before rendering.

    Args:
        filepath: Path to the Excel file.

    Returns:
        Markdown table string. Empty string "" if the DataFrame has 0 rows.

    Side effects:
        Reads file from disk (read-only).
    """
    engine = "xlrd" if filepath.suffix.lower() == ".xls" else "openpyxl"
    df = pd.read_excel(filepath, engine=engine, header=None)

    if df.empty:
        logger.info("Parsed Excel file: %s (empty)", filepath.name)
        return ""

    df = df.fillna("")
    markdown = df.to_markdown(index=False)

    logger.info(
        "Parsed Excel file: %s (%d rows, %d columns)",
        filepath.name,
        df.shape[0],
        df.shape[1],
    )
    return markdown


def _parse_ods(filepath: Path) -> str:
    """Parse an ODS spreadsheet to a Markdown table.

    Uses the odf engine via pandas. Same behavior as _parse_excel but
    for OpenDocument Spreadsheet format. Reads with header=None to preserve
    raw document structure. NaN values are replaced with empty strings.

    Args:
        filepath: Path to the .ods file.

    Returns:
        Markdown table string. Empty string "" if the DataFrame has 0 rows.

    Side effects:
        Reads file from disk (read-only).
    """
    df = pd.read_excel(filepath, engine="odf", header=None)

    if df.empty:
        logger.info("Parsed ODS file: %s (empty)", filepath.name)
        return ""

    df = df.fillna("")
    markdown = df.to_markdown(index=False)

    logger.info(
        "Parsed ODS file: %s (%d rows, %d columns)",
        filepath.name,
        df.shape[0],
        df.shape[1],
    )
    return markdown


def _parse_pdf(filepath: Path) -> str:
    """Parse a PDF file to Markdown using a hybrid pipeline.

    Pipeline decision (in order):
    1. docling unavailable      → Vision (Gemini file upload)
    2. is_scanned_pdf() = False → pdfplumber native extraction
       └ empty / error          → Docling lightweight (15-page chunks)
    3. is_scanned_pdf() = True  → Docling lightweight (15-page chunks)
    4. Docling chunk fails      → Vision per chunk (last resort)

    Docling lightweight mode disables page image generation to reduce RAM.
    gc.collect() runs after each Docling chunk.
    """
    if not DOCLING_AVAILABLE:
        logger.warning("docling not available, routing PDF to Gemini Vision: %s", filepath.name)
        return _parse_image(filepath)

    scanned = is_scanned_pdf(filepath)

    if not scanned:
        if PDFPLUMBER_AVAILABLE:
            try:
                result = _extract_native_pdf(filepath)
                if result.strip():
                    return result
                logger.warning(
                    "pdfplumber returned empty result for %s, falling back to Docling",
                    filepath.name,
                )
            except Exception as exc:
                logger.warning(
                    "pdfplumber failed for %s (%s), falling back to Docling",
                    filepath.name,
                    exc,
                )
        pipeline_label = "docling_native_fallback"
    else:
        pipeline_label = "docling_scanned"

    temp_files: list[Path] = []
    try:
        chunks = _split_pdf_by_pages(filepath, pages_per_chunk=15)
        files_to_process = chunks if chunks else [filepath]
        temp_files = chunks

        all_markdown: list[str] = []
        for idx, chunk_path in enumerate(files_to_process, start=1):
            try:
                chunk_result = _docling_convert(chunk_path, lightweight=True)
                chunk_text = chunk_result.document.export_to_markdown()
                all_markdown.append(chunk_text)
                logger.info(
                    "Parsed PDF chunk %d/%d via docling (%d chars)",
                    idx,
                    len(files_to_process),
                    len(chunk_text),
                )
            except Exception as chunk_exc:
                logger.warning("Docling chunk %d failed, using Vision: %s", idx, chunk_exc)
                chunk_text = _parse_image(chunk_path)
                all_markdown.append(chunk_text)
            gc.collect()

        text = "\n\n".join(all_markdown)
        logger.info(
            "pipeline=%s file=%s chunks=%d chars=%d",
            pipeline_label,
            filepath.name,
            len(files_to_process),
            len(text),
        )
        return text

    except Exception as exc:
        logger.warning("Docling failed for %s, falling back to Vision: %s", filepath.name, exc)
        logger.info("pipeline=vision_fallback file=%s", filepath.name)
        return _parse_image(filepath)

    finally:
        gc.collect()
        for temp_file in temp_files:
            try:
                temp_file.unlink()
                logger.debug("Cleaned up temporary chunk: %s", temp_file.name)
            except Exception as cleanup_exc:
                logger.warning("Failed to clean up chunk %s: %s", temp_file.name, cleanup_exc)


def _parse_pdf_orden_compra(filepath: Path) -> str:
    """Parse a PDF file to Markdown, dedicated to orden_compra documents.

    Same fallback pipeline SHAPE as `_parse_pdf` (native → Docling → Vision) —
    only the "native" step differs, via `_extract_native_pdf_orden_compra()`
    instead of the shared `_extract_native_pdf()`. See that function's
    docstring for why orden_compra needs its own native-extraction logic.
    """
    if not DOCLING_AVAILABLE:
        logger.warning("docling not available, routing PDF to Gemini Vision: %s", filepath.name)
        return _parse_image(filepath)

    scanned = is_scanned_pdf(filepath)

    if not scanned:
        if PDFPLUMBER_AVAILABLE:
            try:
                result = _extract_native_pdf_orden_compra(filepath)
                if result.strip():
                    return result
                logger.warning(
                    "pdfplumber returned empty result for %s, falling back to Docling",
                    filepath.name,
                )
            except Exception as exc:
                logger.warning(
                    "pdfplumber failed for %s (%s), falling back to Docling",
                    filepath.name,
                    exc,
                )
        pipeline_label = "docling_native_fallback_orden_compra"
    else:
        pipeline_label = "docling_scanned_orden_compra"

    temp_files: list[Path] = []
    try:
        chunks = _split_pdf_by_pages(filepath, pages_per_chunk=15)
        files_to_process = chunks if chunks else [filepath]
        temp_files = chunks

        all_markdown: list[str] = []
        for idx, chunk_path in enumerate(files_to_process, start=1):
            try:
                chunk_result = _docling_convert(chunk_path, lightweight=True)
                chunk_text = chunk_result.document.export_to_markdown()
                all_markdown.append(chunk_text)
                logger.info(
                    "Parsed PDF chunk %d/%d via docling (%d chars)",
                    idx,
                    len(files_to_process),
                    len(chunk_text),
                )
            except Exception as chunk_exc:
                logger.warning("Docling chunk %d failed, using Vision: %s", idx, chunk_exc)
                chunk_text = _parse_image(chunk_path)
                all_markdown.append(chunk_text)
            gc.collect()

        text = "\n\n".join(all_markdown)
        logger.info(
            "pipeline=%s file=%s chunks=%d chars=%d",
            pipeline_label,
            filepath.name,
            len(files_to_process),
            len(text),
        )
        return text

    except Exception as exc:
        logger.warning("Docling failed for %s, falling back to Vision: %s", filepath.name, exc)
        logger.info("pipeline=vision_fallback_orden_compra file=%s", filepath.name)
        return _parse_image(filepath)

    finally:
        gc.collect()
        for temp_file in temp_files:
            try:
                temp_file.unlink()
                logger.debug("Cleaned up temporary chunk: %s", temp_file.name)
            except Exception as cleanup_exc:
                logger.warning("Failed to clean up chunk %s: %s", temp_file.name, cleanup_exc)


def _parse_html(filepath: Path) -> str:
    """Parse an HTML file to clean text using BeautifulSoup4.

    Skips Docling entirely — HTML price lists in this project are well-structured
    enough for BS4, which avoids the memory overhead of the Docling pipeline.

    Args:
        filepath: Path to the .html or .htm file.

    Returns:
        Clean text string (no HTML tags).
    """
    soup = BeautifulSoup(filepath.read_bytes(), "html.parser")

    for tag in soup(["script", "style"]):
        tag.decompose()

    clean_text = _limpiar_texto_html(soup.get_text(separator="\n"))

    logger.info("pipeline=bs4_html file=%s chars=%d", filepath.name, len(clean_text))
    return clean_text


def _limpiar_texto_html(text: str) -> str:
    """`_parse_html`'s cleanup of the flattened text: lines stripped, at most one blank line."""
    lines = [line.strip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _parse_image(filepath: Path) -> str:
    """Parse an image or scanned document via Gemini Vision.

    Uploads the file to Gemini's file store, sends it with a text extraction
    prompt, and returns the extracted text. The uploaded file is always deleted
    from Gemini storage in a finally block.

    Retries once on any exception during extraction (total: 2 attempts).
    The finally block runs on each attempt so files are cleaned up per-attempt.

    Args:
        filepath: Path to the image or scanned PDF file.

    Returns:
        Extracted text as a string.

    Raises:
        Exception: If both attempts fail. The last exception propagates.

    Side effects:
        - Uploads file to Gemini storage (genai.upload_file).
        - Deletes file from Gemini storage (genai.delete_file) in finally.
        - Makes a Gemini API call (MODEL.generate_content).

    Guarantees:
        - genai.delete_file() is ALWAYS called if upload succeeded, even on error.
    """
    last_exception = None

    for attempt in range(2):  # 2 total attempts
        uploaded_file = None
        try:
            logger.info(
                "Uploading to Gemini Vision (attempt %d): %s",
                attempt + 1,
                filepath.name,
            )
            uploaded_file = CLIENT.files.upload(file=str(filepath))
            response = generate_with_fallback(CLIENT, [_VISION_PROMPT, uploaded_file])
            text = response.text.strip()
            logger.info(
                "Extracted text from %s via Gemini Vision (%d chars)",
                filepath.name,
                len(text),
            )
            return text

        except Exception as exc:
            last_exception = exc
            if attempt == 0:
                logger.warning(
                    "Vision extraction failed (attempt 1), retrying: %s", exc
                )

        finally:
            if uploaded_file is not None:
                try:
                    CLIENT.files.delete(name=uploaded_file.name)
                    logger.debug(
                        "Deleted Gemini file: %s", uploaded_file.name
                    )
                except Exception as cleanup_exc:
                    logger.warning(
                        "Failed to delete Gemini file %s: %s",
                        uploaded_file.name,
                        cleanup_exc,
                    )

    raise last_exception


# ---------------------------------------------------------------------------
# Extension router table
# ---------------------------------------------------------------------------

_EXTENSION_ROUTER: dict[str, Callable[[Path], str]] = {
    ".xlsx": _parse_excel,
    ".xls":  _parse_excel,
    ".ods":  _parse_ods,
    ".pdf":  _parse_pdf,
    ".jpg":  _parse_image,
    ".jpeg": _parse_image,
    ".png":  _parse_image,
    ".tiff": _parse_image,
    ".tif":  _parse_image,
    ".html": _parse_html,
    ".htm":  _parse_html,
}

# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def parse_document(filepath: Path) -> str:
    """Parse a document of any supported format to Markdown.

    Routes by file extension (case-insensitive) to the appropriate handler.
    All handlers return a UTF-8 string with Unix line endings.

    Args:
        filepath: Path to the document file. Must exist on disk.

    Returns:
        Markdown-formatted string representation of document content.
        Returns empty string "" for empty documents (0 rows, 0 bytes of text).

    Raises:
        FileNotFoundError: If filepath does not exist on disk.
        UnsupportedFormatError: If file extension is not in the supported set.
        ParserError: If the underlying parser (pandas, docling, Gemini, BS4)
            fails. The original exception is chained via ``raise ... from cause``.

    Side effects:
        - For images/scanned PDFs: uploads to Gemini API via genai.upload_file(),
          then deletes via genai.delete_file() in a finally block.
        - Reads the file from disk (read-only).
        - No temp files created by this function.

    Guarantees:
        - Always returns a Python str (UTF-8 in-memory).
        - Line endings are \\n (Unix style).
        - No Gemini uploaded files left in storage (cleanup in finally).
        - No NaN or "nan" strings in spreadsheet output (replaced with "").
    """
    if not filepath.exists():
        raise FileNotFoundError(f"File not found: {filepath}")

    ext = filepath.suffix.lower()
    handler = _EXTENSION_ROUTER.get(ext)

    if handler is None:
        raise UnsupportedFormatError(ext)

    logger.info("Parsing document: %s (format: %s)", filepath.name, ext)

    try:
        result = handler(filepath)
    except (UnsupportedFormatError, ParserError):
        raise
    except Exception as exc:
        raise ParserError(filepath, exc) from exc

    # Normalize line endings to Unix style
    result = result.replace("\r\n", "\n")

    logger.info("Successfully parsed: %s", filepath.name)
    return result


# ---------------------------------------------------------------------------
# orden_compra-dedicated router table and public entry point
#
# Deliberate duplication of parse_document()'s routing/error-handling shape
# (same precedent as robot_orden_compra.py existing as its own module instead
# of reusing robot_comparativas.py) — orden_compra gets its own PDF path
# (_parse_pdf_orden_compra) without touching parse_document()/_EXTENSION_ROUTER
# or anything licitación/comparativa depend on. Every non-PDF format reuses
# the exact same handlers as parse_document().
# ---------------------------------------------------------------------------

_EXTENSION_ROUTER_ORDEN_COMPRA: dict[str, Callable[[Path], str]] = {
    **_EXTENSION_ROUTER,
    ".pdf": _parse_pdf_orden_compra,
}


def parse_document_orden_compra(filepath: Path) -> str:
    """Parse a document of any supported format to Markdown — orden_compra entry point.

    Same public contract as `parse_document()` (see its docstring for the
    full contract: exceptions, guarantees, side effects). The only behavioral
    difference is PDF routing: `.pdf` files go through `_parse_pdf_orden_compra`
    (native step = `_extract_native_pdf_orden_compra`, which never drops a
    page's free text just because a table was also found on it — see that
    function's docstring for the real-document bug this fixes). Every other
    extension routes to the exact same handler as `parse_document()`.

    Args:
        filepath: Path to the document file. Must exist on disk.

    Returns:
        Markdown-formatted string representation of document content.

    Raises:
        FileNotFoundError: If filepath does not exist on disk.
        UnsupportedFormatError: If file extension is not in the supported set.
        ParserError: If the underlying parser fails.
    """
    if not filepath.exists():
        raise FileNotFoundError(f"File not found: {filepath}")

    ext = filepath.suffix.lower()
    handler = _EXTENSION_ROUTER_ORDEN_COMPRA.get(ext)

    if handler is None:
        raise UnsupportedFormatError(ext)

    logger.info("Parsing document (orden_compra): %s (format: %s)", filepath.name, ext)

    try:
        result = handler(filepath)
    except (UnsupportedFormatError, ParserError):
        raise
    except Exception as exc:
        raise ParserError(filepath, exc) from exc

    result = result.replace("\r\n", "\n")

    logger.info("Successfully parsed (orden_compra): %s", filepath.name)
    return result


# ---------------------------------------------------------------------------
# Fragments with provenance — entry point for the comparativas agent
#
# Same routing/error-handling shape as parse_document(), but each handler
# returns the document split into Fragmento objects that remember where their
# text came from (PDF pages, spreadsheet sheet). parse_document() and
# parse_document_orden_compra() are untouched; the PDF pipeline below repeats
# _parse_pdf()'s decisions (native → Docling → Vision) to keep page ranges.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Fragmento:
    """A piece of a parsed document and where it came from.

    paginas: 1-based inclusive page range (PDF only).
    hoja: sheet name (Excel / ODS only).
    texto: Markdown text of the piece.
    precios_perdidos: `$` prices of the page's raw text missing from `texto`
        (native PDF only, see `precios_perdidos`); 0 when nothing was lost.
    encabezados_por_bandas: the header row (Markdown line as in `texto`) of each
        table of `texto` rebuilt by row bands (native PDF only, task 2.2f, see
        `_tabla_por_bandas`): the column map reads the leading price of their
        cells. Empty when no table was rebuilt.
    """

    paginas: tuple[int, int] | None
    hoja: str | None
    texto: str
    precios_perdidos: int = 0
    encabezados_por_bandas: tuple[str, ...] = ()


def _count_pdf_pages(filepath: Path) -> int | None:
    """Page count via pypdf, or None if the PDF cannot be read."""
    try:
        from pypdf import PdfReader  # noqa: PLC0415
        return len(PdfReader(str(filepath)).pages)
    except Exception as exc:
        logger.warning("Could not count pages of %s: %s", filepath.name, exc)
        return None


def _spread_page_indices(total_pages: int, samples: int) -> list[int]:
    """Up to `samples` page indices evenly spread over the document, in order.

    With an odd `samples` (>= 3) the first, middle and last pages are always
    included; short documents yield every page once.
    """
    if total_pages <= 0:
        return []
    if samples <= 1 or total_pages == 1:
        return [0]
    return sorted({i * (total_pages - 1) // (samples - 1) for i in range(samples)})


def is_scanned_pdf_spread(path: Path, sample_pages: int = 5) -> bool:
    """`is_scanned_pdf` over pages spread across the document, for the fragment path.

    `is_scanned_pdf` only looks at the first 3 pages, so a native cover
    followed by a scanned annex (or the reverse) is misrouted. This variant
    samples first, middle and last plus evenly spaced pages (5 in total:
    enough to reach every quarter of the document while staying cheap) and
    keeps the same criteria: a page has text when it has more than 50 chars,
    and the PDF is scanned when fewer than 50% of the sampled pages have text
    (so mostly-scanned samples go to the scanned path; a tie stays native).

    Falls back to False (assume native) if PyMuPDF is not installed.
    `is_scanned_pdf` stays unchanged for the other pipelines.
    """
    if not PYMUPDF_AVAILABLE:
        return False
    doc = fitz.open(str(path))
    try:
        indices = _spread_page_indices(len(doc), sample_pages)
        if not indices:
            return False
        text_pages = sum(1 for i in indices if len(doc[i].get_text()) > 50)
        return (text_pages / len(indices)) < 0.5
    finally:
        doc.close()


def _char_center(obj) -> tuple[float, float]:
    return (obj["x0"] + obj["x1"]) / 2, (obj["top"] + obj["bottom"]) / 2


def _table_inside_text_lines(page, table) -> bool:
    """True when the table is the smaller part of the text lines it crosses.

    Boxes drawn around a few cells of a text line (a quantity, a price) make
    `find_tables()` return a "table" that is only those cells; taking it out
    of its lines separates each value from its row. Such a table has more
    text beside it, at the same height, than inside it, and every text line
    inside it continues outside it on the same baseline. A real table may
    have a few characters beside it (a margin stamp, text running past its
    border) but holds most of the text of its lines; a box next to a block of
    text (a two-column layout) has its own lines, not those of the block.
    """
    x0, top, x1, bottom = table.bbox
    inside = 0
    beside: list[dict] = []
    for char in page.chars:
        if not char["text"].strip():
            continue
        cx, cy = _char_center(char)
        if top <= cy <= bottom:
            if x0 <= cx <= x1:
                inside += 1
            else:
                beside.append(char)
    if len(beside) <= inside:
        return False
    return all(
        any(abs(char["bottom"] - line_bottom) <= 1 for char in beside)
        for _, line_bottom, _ in _cell_lines(page, table.bbox)
    )


def _cell_lines(page, bbox) -> list[tuple[float, float, str]]:
    """(top, bottom, text) of each text line whose characters fall inside `bbox`."""
    x0, top, x1, bottom = bbox

    def inside(obj) -> bool:
        if obj.get("object_type") != "char":
            return False
        cx, cy = _char_center(obj)
        return x0 <= cx <= x1 and top <= cy <= bottom

    return [
        (line["top"], line["bottom"], line["text"].strip())
        for line in page.filter(inside).extract_text_lines()
        if line["text"].strip()
    ]


def _rows_from_text_lines(page, cells: list) -> list[list] | None:
    """Rebuild the rows of one table row that holds several visual rows.

    The text lines of every cell are grouped by height into visual lines. Each
    line of the anchor column (the leftmost column with text, usually the item
    number) starts a row; a visual line without it continues the previous row
    (a wrapped name, an observation under the description).

    Returns None when the cells are not several rows: the anchor has fewer
    than two lines, or the other columns don't hold one value per row. With
    two rows every column with text needs a value on both starting lines;
    with three or more, at least three columns need a value on every starting
    line (a column with a value in only some rows is accepted). Cells that
    only wrap their text don't line up that way: a cell of one line (a
    number, a price) has a value on a single starting line.
    """
    lines = sorted(
        (top, bottom, col, text)
        for col, bbox in enumerate(cells)
        if bbox is not None
        for top, bottom, text in _cell_lines(page, bbox)
    )
    bands: list[list] = []   # [top, bottom, {col: text}]
    for top, bottom, col, text in lines:
        center = (top + bottom) / 2
        if bands and bands[-1][0] <= center <= bands[-1][1] and col not in bands[-1][2]:
            bands[-1][1] = max(bands[-1][1], bottom)
            bands[-1][2][col] = text
        else:
            bands.append([top, bottom, {col: text}])

    columns_with_text = {col for _, _, col, _ in lines}
    if not columns_with_text:
        return None
    anchor = min(columns_with_text)
    starts = [texts for _, _, texts in bands if anchor in texts]
    if len(starts) < 2:
        return None
    full = [col for col in sorted(columns_with_text) if all(col in texts for texts in starts)]
    if len(full) < len(columns_with_text) and (len(starts) < 3 or len(full) < 3):
        return None

    rows: list[list] = []
    for _, _, texts in bands:
        if anchor not in texts and rows:
            for col, text in texts.items():
                rows[-1][col] = f"{rows[-1][col]} {text}" if rows[-1][col] else text
        else:
            row = ["" if bbox is not None else None for bbox in cells]
            for col, text in texts.items():
                row[col] = text
            rows.append(row)
    return rows


# Max gap between two chars of a word cut by a table's right border (task 1.33h): the tail
# chars chain while next.x0 - prev.x1 is at most this, and the first one continues the inside
# char that ends at most this far before it (pt). A space between words is wider (~2.5 pt at 9 pt).
_COLA_TOL = 1.0
# Max |difference of top| for two chars to be on the same line of a cut word (pt).
_COLA_MISMA_LINEA = 1.0
# A cell line starts when a char's top is this far below the previous one (pdfplumber's y_tolerance).
_COLA_SALTO_LINEA = 3.0


def _colas_cortadas(page, table, bboxes: list, placed: dict) -> dict:
    """Tails of the words cut by `table`'s right border, by cell (task 1.33h).

    A word of the right-most column that runs past the table's right border
    keeps in its cell only the chars whose center is inside it ("Drog
    Centenar"); the rest ("io") is outside every table and would come out as
    a stray free text line. The tail chars are the non-blank chars to the
    right of the table (center x > `table.bbox[2]`, center y within its top
    and bottom, outside every bbox of `bboxes`), grouped by line and chained
    while the gap is at most `_COLA_TOL`. A chain is a tail only when its
    first char continues a char `a` inside the table on the same line (gap
    from `a`'s right edge between -0.5 and `_COLA_TOL`, the closest one).

    The cell of `a` is the table cell holding it (`table.rows`, as
    `Table.extract()` tests it) or, when none, the cell of `placed` (see
    `_caracteres_sueltos`) whose bbox holds it; a tail without a cell is left
    out. Returns {(row, col): [(a, tail_chars)]}.
    """
    x0, top, x1, bottom = table.bbox
    adentro: list[dict] = []
    afuera: list[dict] = []
    for char in page.chars:
        if not char["text"].strip():
            continue
        cx, cy = _char_center(char)
        if not top <= cy <= bottom:
            continue
        if x0 <= cx <= x1:
            adentro.append(char)
        elif cx > x1 and not any(
            b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in bboxes
        ):
            afuera.append(char)
    if not afuera:
        return {}

    lineas: list[list[dict]] = []
    for char in sorted(afuera, key=lambda c: (c["top"], c["x0"])):
        if lineas and abs(char["top"] - lineas[-1][0]["top"]) <= _COLA_MISMA_LINEA:
            lineas[-1].append(char)
        else:
            lineas.append([char])
    cadenas: list[list[dict]] = []
    for linea in lineas:
        linea.sort(key=lambda c: c["x0"])
        cadenas.append([linea[0]])
        for char in linea[1:]:
            if char["x0"] - cadenas[-1][-1]["x1"] <= _COLA_TOL:
                cadenas[-1].append(char)
            else:
                cadenas.append([char])

    colas: dict = {}
    for cadena in cadenas:
        inicio = cadena[0]
        previas = [
            a for a in adentro
            if abs(a["top"] - inicio["top"]) <= _COLA_MISMA_LINEA
            and -0.5 <= inicio["x0"] - a["x1"] <= _COLA_TOL
        ]
        if not previas:
            continue
        a = min(previas, key=lambda c: abs(inicio["x0"] - c["x1"]))
        celda = next(
            (
                (i, j)
                for i, row in enumerate(table.rows)
                for j, cell in enumerate(row.cells)
                if cell is not None and _en_bbox_semiabierto(a, cell)
            ),
            None,
        )
        if celda is None:
            cx, cy = _char_center(a)
            celda = next(
                (
                    clave for clave, (_, b) in placed.items()
                    if b[0] <= cx <= b[2] and b[1] <= cy <= b[3]
                ),
                None,
            )
        if celda is not None:
            colas.setdefault(celda, []).append((a, cadena))
    return colas


def _texto_con_colas(page, texto: str, bbox, colas: list) -> str | None:
    """`texto` of the cell `bbox` with each tail of `colas` appended to its line (task 1.33h).

    The lines of the cell come from its non-blank chars (a new line when the
    top jumps more than `_COLA_SALTO_LINEA`, as pdfplumber groups them); the
    line of `a` picks the line of `texto` (split on "\\n") that gets the tail.
    Returns None (tails not applied, fail safe) when the line counts differ,
    `a` is not in the cell or not the last char of its line.
    """
    chars = sorted(
        (c for c in page.chars if c["text"].strip() and _en_bbox_semiabierto(c, bbox)),
        key=lambda c: (c["top"], c["x0"]),
    )
    lineas_chars: list[list[dict]] = []
    for char in chars:
        if lineas_chars and char["top"] - lineas_chars[-1][-1]["top"] <= _COLA_SALTO_LINEA:
            lineas_chars[-1].append(char)
        else:
            lineas_chars.append([char])
    lineas = texto.split("\n")
    if len(lineas) != len(lineas_chars):
        return None
    for a, cadena in colas:
        k = next((k for k, linea in enumerate(lineas_chars) if any(c is a for c in linea)), None)
        if k is None or any(c["x1"] > a["x1"] for c in lineas_chars[k]):
            return None
        lineas[k] += "".join(c["text"] for c in cadena)
    return "\n".join(lineas)


def _split_merged_rows(
    page, table, sueltos: dict | None = None, colas: dict | None = None, usados: list | None = None,
) -> list[list]:
    """`table.extract()` with each row that holds several visual rows split.

    A table without lines between its rows comes out of pdfplumber as one row
    whose cells hold the values of every row, one per text line. A row is
    split (by the position of its text lines, see `_rows_from_text_lines`)
    when two or more of its cells have several lines holding one value per
    row; cells that only wrap their text are left as they are.

    `sueltos` ({(row, col): (text, bbox)}, see `_caracteres_sueltos`) fills
    empty or missing cells with the chars pdfplumber left outside every cell;
    the bbox stands for the missing cell when the row is split.

    `colas` ({(row, col): [(a, tail_chars)]}, see `_colas_cortadas`, task 1.33h)
    completes the words cut by the table's right border, only in rows that are
    not split (a split row re-reads its cells by bbox, its tails stay free
    text); the tail chars applied are added to `usados`.
    """
    sueltos = sueltos or {}
    colas = colas or {}
    result: list[list] = []
    for i, (row, table_row) in enumerate(zip(table.extract(), table.rows)):
        cells = table_row.cells
        en_fila = {col: valor for (fila, col), valor in sueltos.items() if fila == i}
        if en_fila:
            row, cells = list(row), list(cells)
            for col, (texto, bbox) in en_fila.items():
                row[col], cells[col] = texto, bbox
        multiline = sum(
            1 for cell in row
            if cell and sum(1 for line in str(cell).split("\n") if line.strip()) > 1
        )
        split = _rows_from_text_lines(page, cells) if multiline >= 2 else None
        if split:
            result.extend(split)
            continue
        en_fila_colas = {col: lista for (fila, col), lista in colas.items() if fila == i}
        for col, lista in en_fila_colas.items():
            if col >= len(row) or row[col] is None or cells[col] is None:
                continue
            texto = _texto_con_colas(page, str(row[col]), cells[col], lista)
            if texto is not None:
                row = list(row)
                row[col] = texto
                if usados is not None:
                    usados.extend(c for _, cadena in lista for c in cadena)
        result.append(row)
    return result


def _en_bbox_semiabierto(obj, bbox) -> bool:
    """Char center inside `bbox` the way `Table.extract()` tests it (right and bottom edges open)."""
    cx, cy = _char_center(obj)
    return bbox[0] <= cx < bbox[2] and bbox[1] <= cy < bbox[3]


def _espacios_entre(blancos: list, chars: list) -> list:
    """The blank chars of `blancos` that separate two words of `chars` on the same line (task 1.33b2).

    The PDF's own spaces separate the words of the loose text, as in `page.extract_text()`:
    without them a 6 pt space (1.67 pt) is below the 2 pt tolerance and "Pharmasur S.A." reads
    "PharmasurS.A.". A blank is kept when, on its baseline (tops within 1 pt), a char of `chars`
    ends at or before its center, another starts at or after it, and none covers it: a blank
    whose own line went to the cells would otherwise split a word of a nearby line
    ("prell ena").
    """
    kept = []
    for blank in blancos:
        cx = (blank["x0"] + blank["x1"]) / 2
        line = [char for char in chars if abs(char["top"] - blank["top"]) <= 1]
        if (
            any(char["x1"] <= cx for char in line)
            and any(char["x0"] >= cx for char in line)
            and not any(char["x0"] < cx < char["x1"] for char in line)
        ):
            kept.append(blank)
    return kept


def _caracteres_sueltos(page, tables: list) -> list[tuple[dict, list]]:
    """Per table, the chars inside its bounding box that belong to none of its cells (task 1.33b).

    `find_tables()` builds no cell where a column has vertical borders but no
    horizontal ones: `extract()` gives None there and its chars are inside the
    table's box, outside every cell, so neither the table nor the free text
    (`_page_text_and_tables`) has them. A char inside several boxes belongs to
    the smallest; a char in a cell of any table is not loose.

    For each table returns (placed, rest):
    - placed {(row, col): (text, bbox)}: the loose chars of one row band (from
      `table.rows`) and one column band (the cells' x0, as pdfplumber numbers
      its columns) when that cell is empty or None in `extract()` and no loose
      char of that column falls in several rows there;
    - rest: the other loose chars (a sub-table spanning several rows, a
      filled cell), to be read as text after the table, plus the loose blank
      chars between two of them (task 1.33b2, see `_espacios_entre`). Blank
      chars are never placed in a cell.
    A table without loose non-blank chars gives ({}, []).
    """
    resultado: list[tuple[dict, list]] = [({}, []) for _ in tables]
    all_cells = [cell for table in tables for cell in table.cells]
    loose: list[list[dict]] = [[] for _ in tables]
    for char in page.chars:
        if any(_en_bbox_semiabierto(char, cell) for cell in all_cells):
            continue
        cx, cy = _char_center(char)
        owners = [
            k for k, table in enumerate(tables)
            if table.bbox[0] <= cx <= table.bbox[2] and table.bbox[1] <= cy <= table.bbox[3]
        ]
        if owners:
            area = lambda k: (tables[k].bbox[2] - tables[k].bbox[0]) * (tables[k].bbox[3] - tables[k].bbox[1])  # noqa: E731
            loose[min(owners, key=area)].append(char)

    for k, (table, chars) in enumerate(zip(tables, loose)):
        blanks = {id(char) for char in chars if not char["text"].strip()}
        if len(blanks) == len(chars):
            continue
        xs = sorted({cell[0] for cell in table.cells})
        col_bands = list(zip(xs, xs[1:] + [table.bbox[2]]))
        row_bands = [(row.bbox[1], row.bbox[3]) for row in table.rows]
        groups: dict[tuple[int, int], list[dict]] = {}
        ambiguous_rows: set[tuple[int, int]] = set()   # (row, col) touched by a char of several rows
        rest: list[dict] = []
        for char in chars:
            if id(char) in blanks:
                continue
            cx, cy = _char_center(char)
            cols = [j for j, (a, b) in enumerate(col_bands) if a <= cx <= b]
            rows = [i for i, (a, b) in enumerate(row_bands) if a <= cy <= b]
            if len(cols) == 1 and len(rows) == 1:
                groups.setdefault((rows[0], cols[0]), []).append(char)
            else:
                rest.append(char)
                if len(cols) == 1:
                    ambiguous_rows.update((i, cols[0]) for i in rows)
        extracted = table.extract()
        placed: dict = {}
        for (i, j), group in groups.items():
            cell = extracted[i][j] if i < len(extracted) and j < len(extracted[i]) else ""
            if (i, j) in ambiguous_rows or (cell is not None and str(cell).strip()):
                rest.extend(group)
                continue
            texto = pdfplumber.utils.extract_text(group, x_tolerance=_X_TOLERANCIA_TEXTO).strip()
            if texto:
                placed[(i, j)] = (texto, (col_bands[j][0], row_bands[i][0], col_bands[j][1], row_bands[i][1]))
        rest_ids = {id(char) for char in rest} | {
            id(char) for char in _espacios_entre(
                [char for char in chars if id(char) in blanks], rest,
            )
        }
        resultado[k] = (placed, [char for char in chars if id(char) in rest_ids])
    return resultado


# Sub-table without lines under a one-row header (task 1.33f).
# Slack to the left of a column start for a word to still begin in that column (pt).
_SUBTABLA_TOL_IZQ = 1.5
# Slack past the next column start / own column end before a word crosses columns (pt).
_SUBTABLA_TOL_DER = 1.0
# Max distance from the column's left (or right) edge for a line to count as aligned (pt).
_SUBTABLA_ALINEACION = 4.5
# Max |difference of top| for two words to be on the same line (pt).
_SUBTABLA_MISMA_LINEA = 1.0
# Max vertical gap (next top - previous bottom) between lines of one block (pt).
_SUBTABLA_HUECO_BLOQUE = 2.0
# Slack around a block when counting the anchors it spans (pt).
_SUBTABLA_TOL_ANCLA = 0.1
# Slack for a table or word to count as starting at or below a given edge (pt).
_SUBTABLA_TOL_BORDE = 0.5
# Min gap between two chars of a word for it to be split at a column start (pt).
_SUBTABLA_HUECO_PALABRA = 0.5


def _partir_en_columnas(word: dict, starts: list) -> list[dict]:
    """`word` split where it crosses a column start at a gap between two of its chars (task 1.33f).

    The text tolerance joins a right-aligned value with the first word of the
    next column ("169.620,00DC") when they are 2 pt apart. A word is cut only
    where a gap of `_SUBTABLA_HUECO_PALABRA` lies at a column start; a word
    whose chars run across the start without a gap is kept whole.
    """
    chars = sorted(word.get("chars") or [], key=lambda c: c["x0"])
    for start in starts[1:]:
        if not (word["x0"] < start - _SUBTABLA_TOL_IZQ and word["x1"] > start + _SUBTABLA_TOL_DER):
            continue
        for i in range(1, len(chars)):
            prev, nxt = chars[i - 1], chars[i]
            if (
                nxt["x0"] - prev["x1"] > _SUBTABLA_HUECO_PALABRA
                and prev["x1"] <= start + _SUBTABLA_TOL_DER
                and nxt["x0"] >= start - _SUBTABLA_TOL_IZQ
            ):
                parts = []
                for group in (chars[:i], chars[i:]):
                    parts.append({
                        "text": "".join(c["text"] for c in group),
                        "x0": min(c["x0"] for c in group),
                        "x1": max(c["x1"] for c in group),
                        "top": min(c["top"] for c in group),
                        "bottom": max(c["bottom"] for c in group),
                        "chars": group,
                    })
                return _partir_en_columnas(parts[0], starts) + _partir_en_columnas(parts[1], starts)
    return [word]


def _encabezado_de_una_fila(table) -> list | None:
    """The header row of a bordered one-row table with 3+ filled cells, else None (task 1.33f)."""
    if len(table.rows) != 1:
        return None
    extracted = table.extract()
    cells = table.rows[0].cells
    if len(extracted) != 1 or len(extracted[0]) < 3 or any(cell is None for cell in cells):
        return None
    header = extracted[0]
    if len(cells) != len(header) or any(c is None or not str(c).strip() for c in header):
        return None
    return header


# Re-detection of a one-row header in its own row band (task 1.33i).
# Room left of the header in the crop, wide enough for a lost first cell (Bionexo Proveedor ~58 pt).
_RECORTE_MARGEN_IZQ = 70.0
# Margin above/below the header and past its right edge in the crop (pt).
_RECORTE_MARGEN = 1.0
# Max difference of top, bottom and right edge for the re-detected header to count as the same (pt).
_RECORTE_TOL_BORDE = 1.0


def _encabezado_recortado(page, table):
    """`table`, or the same one-row header re-detected in its own row band when that finds more cells (task 1.33i).

    `page.find_tables()` snaps vertical edges less than 3 pt apart in chains over
    the whole page: two extra edges elsewhere (JUNIO page 3: 143.17 and 144.45)
    join the left border of the header's first cell with the right border of the
    table beside it, and the header loses that cell. The crop holds only the
    header's row band (from `_RECORTE_MARGEN_IZQ` left of it to its right edge),
    so the far edges do not take part. The re-detected table is used only when it
    is a header (`_encabezado_de_una_fila`) with more cells and the same top,
    bottom and right edge; a cropped page keeps the page's coordinates, so its
    cells and bbox are used as they are. Any other table is returned unchanged.
    """
    header = _encabezado_de_una_fila(table)
    if not header:
        return table
    x0, top, x1, bottom = table.bbox
    px0, ptop, px1, pbottom = page.bbox
    band = page.crop((
        max(px0, x0 - _RECORTE_MARGEN_IZQ), max(ptop, top - _RECORTE_MARGEN),
        min(px1, x1 + _RECORTE_MARGEN), min(pbottom, bottom + _RECORTE_MARGEN),
    ))
    for candidate in band.find_tables():
        cx0, ctop, cx1, cbottom = candidate.bbox
        if (
            abs(ctop - top) <= _RECORTE_TOL_BORDE
            and abs(cbottom - bottom) <= _RECORTE_TOL_BORDE
            and abs(cx1 - x1) <= _RECORTE_TOL_BORDE
            and len(candidate.rows) == 1
            and len(candidate.rows[0].cells) > len(table.rows[0].cells)
            and _encabezado_de_una_fila(candidate)
        ):
            return candidate
    return table


def _lineas_de_palabras(words: list[dict]) -> list[dict]:
    """Words grouped into lines by their top (task 1.33f): {text, x0, x1, top, bottom}, in top order."""
    lines: list[list[dict]] = []
    for word in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if lines and abs(word["top"] - lines[-1][0]["top"]) < _SUBTABLA_MISMA_LINEA:
            lines[-1].append(word)
        else:
            lines.append([word])
    result = []
    for group in lines:
        group.sort(key=lambda w: w["x0"])
        result.append({
            "text": " ".join(w["text"] for w in group),
            "x0": min(w["x0"] for w in group),
            "x1": max(w["x1"] for w in group),
            "top": min(w["top"] for w in group),
            "bottom": max(w["bottom"] for w in group),
        })
    return result


def _tablas_debajo(table, tables: list) -> list[float]:
    """Tops of the other tables at or below `table`'s bottom that overlap it horizontally (task 1.33f)."""
    x0_t, _, x1_t, bottom_t = table.bbox
    return [
        t.bbox[1] for t in tables
        if t is not table and t.bbox[1] >= bottom_t - _SUBTABLA_TOL_BORDE
        and t.bbox[0] < x1_t and t.bbox[2] > x0_t
    ]


def _subtabla_sin_lineas(table, header: list, words: list[dict], tables: list, page_height: float):
    """Rows of the sub-table without lines under the one-row header `table` (task 1.33f, part a).

    `words` are the free words of the page (outside every table). Each word goes
    to the header column whose band it starts in; each line of a cell is left- or
    right-aligned to its column; rows come from the anchor column (one line per
    block, the most blocks) and each block of the other columns goes to the
    nearest anchor row (see `_filas_sin_lineas`). The region ends at the next
    table below that overlaps horizontally or at the first word starting left of
    the table.

    Returns (rows, consumed_words), or None when the region is empty or
    anything does not fit (the text then stays as it was).
    """
    cells = table.rows[0].cells
    starts = [cell[0] for cell in cells]
    ends = [cell[2] for cell in cells]
    _, _, x1_t, bottom_t = table.bbox
    below = _tablas_debajo(table, tables)
    ybot = min(below) if below else page_height
    left = starts[0] - _SUBTABLA_TOL_IZQ
    region = sorted(
        (w for w in words if w["top"] >= bottom_t and w["bottom"] <= ybot and w["x1"] > left and w["x0"] < x1_t),
        key=lambda w: w["top"],
    )
    stop = next((w for w in region if w["x0"] < left), None)
    if stop is not None:
        region = [w for w in region if w["top"] < stop["top"] - _SUBTABLA_TOL_BORDE]
    found = _filas_sin_lineas(region, starts, ends)
    if found is None:
        return None
    rows, region, _ = found
    return rows, region


def _filas_sin_lineas(region: list[dict], starts: list, ends: list, huerfanos: bool = False):
    """Rows of the words `region` in the columns `starts`/`ends` of a one-row header (task 1.33f).

    Shared by part a (`_subtabla_sin_lineas`) and part b (`_continuacion_sin_lineas`).
    With `huerfanos` (part b), the blocks entirely above the first anchor (the
    rest of a cell of the previous page) are not put in a row but returned apart.

    Returns (rows, consumed_words, orphans) with orphans a list of
    (top, column, lines), or None when the region is empty or anything does not fit.
    """
    if not region:
        return None
    region = [part for word in region for part in _partir_en_columnas(word, starts)]

    ncols = len(starts)
    by_col: list[list[dict]] = [[] for _ in range(ncols)]
    for word in region:
        col = next(
            (j for j in range(ncols)
             if word["x0"] >= starts[j] - _SUBTABLA_TOL_IZQ
             and (j == ncols - 1 or word["x0"] < starts[j + 1] - _SUBTABLA_TOL_IZQ)),
            None,
        )
        if col is None:
            return None
        if col < ncols - 1 and word["x1"] > starts[col + 1] + _SUBTABLA_TOL_DER:
            return None
        by_col[col].append(word)

    blocks_by_col: list[list[list[dict]]] = []
    for j, col_words in enumerate(by_col):
        lines = _lineas_de_palabras(col_words)
        for line in lines:
            left_ok = starts[j] - _SUBTABLA_TOL_IZQ <= line["x0"] <= starts[j] + _SUBTABLA_ALINEACION
            right_ok = ends[j] - _SUBTABLA_ALINEACION <= line["x1"] <= ends[j] + _SUBTABLA_TOL_DER
            if not (left_ok or right_ok):
                return None
        blocks: list[list[dict]] = []
        for line in lines:
            if blocks and line["top"] - blocks[-1][-1]["bottom"] <= _SUBTABLA_HUECO_BLOQUE:
                blocks[-1].append(line)
            else:
                blocks.append([line])
        blocks_by_col.append(blocks)

    candidates = [
        j for j, blocks in enumerate(blocks_by_col)
        if blocks and all(len(block) == 1 for block in blocks)
    ]
    if not candidates:
        return None
    anchor_col = max(candidates, key=lambda j: (len(blocks_by_col[j]), -j))
    anchors = [(block[0]["top"] + block[0]["bottom"]) / 2 for block in blocks_by_col[anchor_col]]

    cell_blocks: list[list[list[tuple[float, str]]]] = [[[] for _ in range(ncols)] for _ in anchors]
    orphans: list[tuple[float, int, list[str]]] = []
    for j, blocks in enumerate(blocks_by_col):
        for block in blocks:
            top = block[0]["top"]
            bottom = max(line["bottom"] for line in block)
            if huerfanos and bottom + _SUBTABLA_TOL_ANCLA < anchors[0]:
                orphans.append((top, j, [line["text"] for line in block]))
                continue
            spanned = sum(
                1 for a in anchors if top - _SUBTABLA_TOL_ANCLA <= a <= bottom + _SUBTABLA_TOL_ANCLA
            )
            if spanned >= 2:
                return None
            center = (top + bottom) / 2
            row = min(range(len(anchors)), key=lambda i: abs(anchors[i] - center))
            cell_blocks[row][j].append((top, " ".join(line["text"] for line in block)))
    rows = [
        [" ".join(text for _, text in sorted(cell)) for cell in row_cells]
        for row_cells in cell_blocks
    ]
    return rows, region, sorted(orphans)


def _encabezado_que_pasa(found_tables: list):
    """(has_header, carry) of a page for the next one (task 1.33f, part b).

    has_header tells whether the page has a one-row header table. carry is
    (header, column starts, column ends) of the last one (lowest) when no table
    below it overlaps it horizontally (its region reaches the end of the page),
    else None.
    """
    tables = sorted(found_tables, key=lambda t: t.bbox[1])
    last = None
    for table in tables:
        header = _encabezado_de_una_fila(table)
        if header:
            last = (table, header)
    if last is None:
        return False, None
    table, header = last
    if _tablas_debajo(table, tables):
        return True, None
    cells = table.rows[0].cells
    return True, (header, [cell[0] for cell in cells], [cell[2] for cell in cells])


def _continuacion_sin_lineas(arrastre, words: list[dict], tables: list, page_height: float) -> dict | None:
    """Continuation, at the top of a page, of the sub-table of the previous one (task 1.33f, part b).

    `arrastre` is the previous page's carry (see `_encabezado_que_pasa`) and
    `words` the free words of this page. The region starts after the top lines
    that have a word starting left of the table (the page header) and ends at
    the next such line or at the first table that overlaps horizontally. Rows
    are built as in part a (`_filas_sin_lineas`); the blocks entirely above the
    first anchor are kept apart as text.

    Returns {header, rows, words, orphans, top, sigue} (`sigue`: no table
    overlaps the region horizontally, so the header carries on), or None when
    the region is empty or anything does not fit.
    """
    header, starts, ends = arrastre
    left = starts[0] - _SUBTABLA_TOL_IZQ
    x0_t, x1_t = starts[0], ends[-1]
    lines = _lineas_de_palabras(words) if words else []
    ytop = 0.0
    i = 0
    while i < len(lines) and lines[i]["x0"] < left:
        ytop = lines[i]["bottom"]
        i += 1
    stop = next((line for line in lines[i:] if line["x0"] < left), None)
    overlapping = [t.bbox[1] for t in tables if t.bbox[0] < x1_t and t.bbox[2] > x0_t]
    ybot = min(overlapping) if overlapping else page_height
    region = [
        w for w in words
        if w["top"] >= ytop and w["bottom"] <= ybot and w["x1"] > left and w["x0"] < x1_t
        and (stop is None or w["top"] < stop["top"] - _SUBTABLA_TOL_BORDE)
    ]
    region.sort(key=lambda w: w["top"])
    found = _filas_sin_lineas(region, starts, ends, huerfanos=True)
    if found is None:
        return None
    rows, consumed, orphans = found
    return {
        "header": header,
        "rows": rows,
        "words": consumed,
        "orphans": "\n".join(text for _, _, block in orphans for text in block),
        "top": min(w["top"] for w in consumed),
        "sigue": not overlapping,
    }


def _fuera_de_tablas(bboxes: list):
    """Predicate: the object is not a char, or its center is outside every bbox."""
    def outside_tables(obj) -> bool:
        if obj.get("object_type") != "char":
            return True
        cx = (obj["x0"] + obj["x1"]) / 2
        cy = (obj["top"] + obj["bottom"]) / 2
        return not any(x0 <= cx <= x1 and top <= cy <= bottom for x0, top, x1, bottom in bboxes)
    return outside_tables


def _palabras_libres(page, tables: list) -> list[dict]:
    """Words of the page outside every table, with their chars (task 1.33f)."""
    return page.filter(_fuera_de_tablas([t.bbox for t in tables])).extract_words(
        x_tolerance=_X_TOLERANCIA_TEXTO, return_chars=True,
    )


# Comparativas table with a stacked header, rebuilt by row bands (task 2.2f).
# Share of the table width a horizontal rule must cover to bound a band.
_BANDA_ANCHO_REGLA = 0.9
# Rules closer than this are one (thick lines drawn as several edges) (pt).
_BANDA_TOL_REGLA = 2.0
# y tolerance of the words: the staggered lines of neighbouring cells are ~2.4 pt apart (pt).
_BANDA_Y_TOL = 1
# Words this close above a sub-header "Cant." are on its line ("Precio," sits 1.4 pt higher) (pt).
_BANDA_LINEA_CANT = 2.0
# Header word of the renglón column. A bare "no" is a description word ("NO DEVOLUCIÓN"), not "No."
# (task 2.2f T11, review R3-004); a lone "R" heads the renglón column in Faltas Ocasa.
_ITEM_ENCABEZADO = re.compile(r"^(item|renglon|reng\.?|r|no\.|nro\.?)$")
# "Nº" / "N°" are read before folding accents: NFKD turns "º" into "o", the same as the word "no".
_ITEM_ENCABEZADO_N = re.compile(r"^n[º°]\.?$")


def _es_item_encabezado(texto: str) -> bool:
    return bool(_ITEM_ENCABEZADO_N.match(texto.strip().lower()) or _ITEM_ENCABEZADO.match(_sin_acentos(texto)))


_NUMERO_RENGLON = re.compile(r"^\d+$")


def _sin_acentos(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)
    ).lower()


def _encabezado_apilado(table) -> bool:
    """True when the table's header is split over staggered rows (task 2.2f, PEDIDO 1924).

    Before the first row whose first two cells hold a number, at least two consecutive rows with
    text start inside the previous one (pdfplumber cuts one tall header row at every partial rule
    of its name fragments). A header of one row, or rows stacked one under the other, is not.
    """
    escalonadas = 0
    anterior = None
    for fila, fila_tabla in zip(table.extract(), table.rows):
        if any(c is not None and _NUMERO_RENGLON.match(str(c).strip()) for c in fila[:2]):
            break
        if not any(c is not None and str(c).strip() for c in fila):
            continue
        top, bottom = fila_tabla.bbox[1], fila_tabla.bbox[3]
        if anterior is not None and anterior[0] + 0.5 < top < anterior[1] - 0.5:
            escalonadas += 1
        anterior = (top, bottom)
    return escalonadas >= 2


def _ys_anchas(edges: list[dict], bbox) -> list[float]:
    """y of the horizontal rules within `bbox` (plus `_BANDA_TOL_REGLA`) that cross more than 90% of its
    width; the segments at one y are joined (a rule drawn in pieces counts once)."""
    x0, top, x1, bottom = bbox
    tramos: dict[float, list[tuple[float, float]]] = {}
    for edge in edges:
        if edge.get("orientation") != "h":
            continue
        y = edge["top"]
        a, b = max(edge["x0"], x0), min(edge["x1"], x1)
        if top - _BANDA_TOL_REGLA <= y <= bottom + _BANDA_TOL_REGLA and b > a:
            tramos.setdefault(round(y, 1), []).append((a, b))
    ys = []
    for y, lista in tramos.items():
        lista.sort()
        cubierto, (a0, b0) = 0.0, lista[0]
        for a, b in lista[1:]:
            if a <= b0:
                b0 = max(b0, b)
            else:
                cubierto += b0 - a0
                a0, b0 = a, b
        cubierto += b0 - a0
        if cubierto > _BANDA_ANCHO_REGLA * (x1 - x0):
            ys.append(y)
    return ys


def _reglas_anchas(edges: list[dict], bbox) -> list[float]:
    """y of the horizontal rules that cross more than 90% of the table width, plus its top and bottom.

    The segments at one y are joined (a rule drawn in pieces counts once); rules less than
    `_BANDA_TOL_REGLA` apart are one rule at their middle.
    """
    _, top, _, bottom = bbox
    grupos: list[list[float]] = []
    for y in sorted(_ys_anchas(edges, bbox) + [top, bottom]):
        if grupos and y - grupos[-1][-1] <= _BANDA_TOL_REGLA:
            grupos[-1].append(y)
        else:
            grupos.append([y])
    return [(g[0] + g[-1]) / 2 for g in grupos]


def _columna_de_palabra(palabra: dict, bordes: list, celdas) -> int:
    """Column of a word: the left edge of the smallest cell holding its center, else its x band."""
    cx, cy = _char_center(palabra)
    dentro = [c for c in celdas if c[0] <= cx <= c[2] and c[1] <= cy <= c[3]]
    if dentro:
        x = min(dentro, key=lambda c: (c[2] - c[0]) * (c[3] - c[1]))[0]
        return min(range(len(bordes) - 1), key=lambda k: abs(bordes[k] - x))
    return min(max(bisect.bisect_right(bordes, cx) - 1, 0), len(bordes) - 2)


def _filas_por_bandas(
    palabras: list[dict], reglas: list[float], bordes: list, celdas=(), renglones: list[int] | None = None,
) -> list[list[str]] | None:
    """Rows of a table rebuilt by bands (task 2.2f), or None to keep the table as today
    (see `_filas_por_bandas_y_motivo`)."""
    return _filas_por_bandas_y_motivo(palabras, reglas, bordes, celdas, renglones)[0]


def _filas_por_bandas_y_motivo(
    palabras: list[dict], reglas: list[float], bordes: list, celdas=(), renglones: list[int] | None = None,
) -> tuple[list[list[str]] | None, str]:
    """(rows, "") of a table rebuilt by bands (task 2.2f), or (None, why) to keep the table as today.

    A band is the space between two consecutive `reglas` (see `_reglas_anchas`); each word goes to
    its (band, column) by its center (`_columna_de_palabra`) and each cell's words are joined top to
    bottom. The renglón column is the one whose header holds "Item" (or Renglón, R, Nº). The bands
    above the first band with a number in that column, down to the last of them holding the Item word
    or a "Cant." sub-header, are the header: one row, each column's text joined top to bottom; a column with a name above a "Cant." sub-header keeps only the words above
    that "Cant." line (name tails such as "S.C." included) and the column right after it, when all
    its header words are on or below that line ("comentario"), gets an empty header. Every band from
    the first numbered one holds one renglón; the bands between the header and it (the rest of the
    previous page's last renglón, task 2.2f T4) are rows without a number.

    None when there are fewer than 2 non-empty bands, no renglón column, a band from the first
    numbered one holding 0 or 2+ numbers in the renglón column, or `renglones` (per column, how
    many renglón numbers pdfplumber read in it) differing, for the renglón column, from the number
    of renglón bands. The reason names the first failed rule (task 2.2f T6, S15).
    """
    ncols = len(bordes) - 1
    if ncols < 2 or len(reglas) < 3:
        return None, "menos de 2 columnas o franjas"
    bandas: list[dict[int, list[dict]]] = [{} for _ in reglas[1:]]
    for palabra in palabras:
        k = bisect.bisect_right(reglas, _char_center(palabra)[1]) - 1
        if 0 <= k < len(bandas):
            bandas[k].setdefault(_columna_de_palabra(palabra, bordes, celdas), []).append(palabra)
    bandas = [banda for banda in bandas if banda]
    if len(bandas) < 2:
        return None, "menos de 2 franjas con texto"

    item = next((
        col for banda in bandas for col in sorted(banda)
        if any(_es_item_encabezado(p["text"]) for p in banda[col])
    ), None)
    if item is None:
        return None, "sin columna de renglón"

    def numeros(banda: dict) -> int:
        return sum(1 for p in banda.get(item, []) if _NUMERO_RENGLON.match(p["text"]))

    primera = next((k for k, banda in enumerate(bandas) if numeros(banda)), None)
    if primera is None:
        return None, "sin franja con número de renglón"
    if primera == 0:
        return None, "sin encabezado sobre el primer renglón"
    datos = bandas[primera:]
    mal = next((numeros(banda) for banda in datos if numeros(banda) != 1), None)
    if mal is not None:
        return None, f"una franja con {mal} números de renglón"
    if renglones is not None and renglones[item] != len(datos):
        return None, f"{renglones[item]} renglones leídos y {len(datos)} franjas de renglón"

    def ordenadas(lista: list[dict]) -> list[dict]:
        return sorted(lista, key=lambda p: (p["top"], p["x0"]))

    def texto(lista: list[dict]) -> str:
        return " ".join(p["text"] for p in ordenadas(lista))

    # Task 2.2f T4: the header ends at the last band with the Item word or a "Cant." sub-header; the
    # bands after it without a renglón number continue the previous page's last renglón (PEDIDO 1924
    # page 3: the rest of renglón 21's Unidad cell) and are rows without a number, not header.
    fin = max((
        k for k, banda in enumerate(bandas[:primera])
        if any(_es_item_encabezado(p["text"]) for p in banda.get(item, []))
        or any(_sin_acentos(p["text"]) == "cant." for lista in banda.values() for p in lista)
    ), default=primera - 1) + 1
    arriba: dict[int, list[dict]] = {}
    for banda in bandas[:fin]:
        for col, lista in banda.items():
            arriba.setdefault(col, []).extend(lista)
    encabezado = [texto(arriba.get(col, [])) for col in range(ncols)]
    for col in range(ncols):
        lista = ordenadas(arriba.get(col, []))
        cant = next((p for p in lista if _sin_acentos(p["text"]) == "cant."), None)
        if cant is None:
            continue
        linea = cant["top"] - _BANDA_LINEA_CANT
        nombre = [p for p in lista if p["top"] < linea]
        if not nombre:
            continue
        encabezado[col] = texto(nombre)
        siguiente = arriba.get(col + 1)
        if siguiente and all(p["top"] >= linea for p in siguiente):
            encabezado[col + 1] = ""

    filas = [encabezado] + [[texto(banda.get(col, [])) for col in range(ncols)] for banda in bandas[fin:]]
    return filas, ""


def _regla_vertical_cubre(edges: list[dict], x: float, desde: float, hasta: float) -> bool:
    """True when vertical rules at `x` (within `_BANDA_TOL_REGLA`) cover `desde`-`hasta` (pieces joined)."""
    tramos = sorted(
        (edge["top"], edge["bottom"]) for edge in edges
        if edge.get("orientation") == "v" and abs(edge["x0"] - x) <= _BANDA_TOL_REGLA
    )
    cubierto = desde + _BANDA_TOL_REGLA
    for a, b in tramos:
        if a <= cubierto:
            cubierto = max(cubierto, b)
    return cubierto >= hasta - _BANDA_TOL_REGLA


def _regla_bajo_el_corte(page, table) -> float | None:
    """y of the next wide rule below a table whose bottom edge cuts a renglón (task 2.2f T4, S10), else None.

    pdfplumber may end a table inside a renglón (PEDIDO 1924 page 3 ends at y 526 inside renglón 31,
    whose number is at 532 and whose bottom rule is at 552): its last band is then cut. The next rule
    crossing more than 90% of the table width below its bottom closes that band.

    Task 2.2f T6 (S13): only when the bottom edge is no wide rule and every column border of the
    table (the cells' left edges and its right edge) goes on as a vertical rule from the bottom edge
    down to that next rule. Under a table whose column rules stop at its edge (notes, signatures)
    there is no cut renglón: None.
    """
    reglas = _reglas_bajo_el_corte(page, table)
    return reglas[0] if reglas else None


def _reglas_bajo_el_corte(page, table) -> list[float]:
    """y of the wide rules below a table whose bottom edge cuts a renglón, top to bottom (task 2.2f T7, S19).

    The first one closes the cut renglón (`_regla_bajo_el_corte`); each next one closes a whole
    renglón below it, as long as every column border goes on as a vertical rule down to it
    (PEDIDO 1924: renglón 8 under the cut renglón 7 on page 1, 32 under 31 on page 3, left out of
    pdfplumber's table). A thick rule (wide rules less than `_BANDA_TOL_REGLA` apart) counts once,
    by its top. Empty when the bottom edge is a wide rule or the column rules stop at it.
    """
    x0, top, x1, bottom = table.bbox
    if any(abs(y - bottom) <= _BANDA_TOL_REGLA for y in _ys_anchas(page.edges, table.bbox)):
        return []
    debajo = sorted(
        y for y in _ys_anchas(page.edges, (x0, bottom, x1, page.height)) if y > bottom + _BANDA_TOL_REGLA
    )
    bordes = sorted({cell[0] for cell in table.cells}) + [x1]
    reglas: list[float] = []
    desde, k = bottom, 0
    while k < len(debajo):
        regla = debajo[k]
        if not all(_regla_vertical_cubre(page.edges, x, desde, regla) for x in bordes):
            break
        reglas.append(regla)
        desde = regla
        k += 1
        while k < len(debajo) and debajo[k] - desde <= _BANDA_TOL_REGLA:
            desde = debajo[k]
            k += 1
    return reglas


def _tabla_por_bandas(page, table) -> tuple[list[list[str]], float] | None:
    """(rows, bottom y of the words read) of a comparativas table with a stacked header rebuilt by bands
    (task 2.2f), else None.

    Only for a table whose header rows are staggered (`_encabezado_apilado`); the columns are
    pdfplumber's (the cells' left edges, as `extract()` numbers them) and the expected renglones
    are the numbers pdfplumber read in the renglón column (several renglones may share one cell).
    When a stacked header does not fit, a log line names the page and the reason (task 2.2f T6, S15).

    Task 2.2f T4 (S10): when the table's bottom edge cuts a renglón (`_regla_bajo_el_corte`), the
    last band goes down to the next wide rule: the words between the table's bottom and that rule
    are read too, and the renglón numbers among them count as read. If that does not fit, the table
    is read within its own box, as before.

    Task 2.2f T7 (S19): the whole renglones right below the cut one whose column rules go on
    (`_reglas_bajo_el_corte`) are read too: the farthest rule that fits is used, then the nearer
    ones, then the table's own box.
    """
    if not _encabezado_apilado(table):
        return None

    def como_antes(motivo: str) -> None:
        logger.info(
            "comparativas PDF, página %s: encabezado apilado leído como antes (%s)",
            getattr(page, "page_number", "?"), motivo,
        )

    xs = sorted({cell[0] for cell in table.cells})
    filas = table.extract()
    if not filas:
        return como_antes("tabla sin filas")
    if len(xs) != max(len(fila) for fila in filas):
        return como_antes(f"{len(xs)} columnas por bordes y {max(len(fila) for fila in filas)} en las filas")
    bordes = xs + [table.bbox[2]]
    x0, top, x1, bottom = table.bbox
    leidos = [
        sum(
            1 for fila in filas if col < len(fila) and fila[col] is not None
            for linea in str(fila[col]).split("\n") if _NUMERO_RENGLON.match(linea.strip())
        )
        for col in range(len(xs))
    ]

    def palabras_hasta(hasta: float) -> list[dict]:
        def dentro(obj) -> bool:
            if obj.get("object_type") != "char":
                return True
            cx, cy = _char_center(obj)
            return x0 <= cx <= x1 and top <= cy <= hasta

        return page.filter(dentro).extract_words(x_tolerance=_X_TOLERANCIA_TEXTO, y_tolerance=_BANDA_Y_TOL)

    for regla in reversed(_reglas_bajo_el_corte(page, table)):
        palabras = palabras_hasta(regla)
        extra = [0] * len(xs)
        for palabra in palabras:
            if _char_center(palabra)[1] > bottom and _NUMERO_RENGLON.match(palabra["text"]):
                extra[_columna_de_palabra(palabra, bordes, table.cells)] += 1
        filas_bandas, _ = _filas_por_bandas_y_motivo(
            palabras, _reglas_anchas(page.edges, (x0, top, x1, regla)), bordes, table.cells,
            [a + b for a, b in zip(leidos, extra)],
        )
        if filas_bandas is not None:
            return filas_bandas, regla
    filas_bandas, motivo = _filas_por_bandas_y_motivo(
        palabras_hasta(bottom), _reglas_anchas(page.edges, table.bbox), bordes, table.cells, leidos,
    )
    if filas_bandas is None:
        return como_antes(motivo)
    return filas_bandas, bottom


def _page_text_and_tables(
    page, found_tables: list, continuacion: dict | None = None, por_bandas: list[str] | None = None,
) -> str:
    """Text of a pdfplumber page and its `page.find_tables()`, in reading order.

    Each table becomes Markdown (each one keeps its own header row), with the
    rows pdfplumber merged split again (`_split_merged_rows`). The text
    outside every table (titles, provider names, notes) is kept as lines placed
    by their vertical position: a line goes before the first table that starts
    below it. Characters inside a table's bounding box are dropped from the free
    text so cell content is not repeated; those of them outside every cell go to
    their empty cell or, when they don't fit one, as text right after the table
    (see `_caracteres_sueltos`).

    A bordered one-row header followed by rows without lines (task 1.33f, part a,
    see `_subtabla_sin_lineas`) becomes one table: the header plus those rows,
    and their words leave the free text. When the rows don't fit the header's
    columns, the output is the same as without that rule.

    `continuacion` (task 1.33f, part b, see `_continuacion_sin_lineas`): the
    continuation of the previous page's sub-table becomes one table with the
    repeated header, at the region top, after the rest of a cell of the previous
    page as text; its words leave the free text. `found_tables` may then be empty.

    Task 1.33h: a word cut by a table's right border gets back its tail (the
    chars outside every table that continue it, see `_colas_cortadas`) in its
    cell, and those chars leave the free text. Not done for the 1.33f header
    tables; a page without cut words gives the same output as before.

    Task 2.2f: a table whose header is split over staggered rows is rebuilt by
    row bands (see `_tabla_por_bandas`): one header row and one row per
    renglón. When the bands do not fit, the table is read as before. The
    header line of each rebuilt table is appended to `por_bandas` when given
    (task 2.2f T4, S9); a cut last band takes the words below the table's box
    down to the next wide rule, and those words leave the free text (S10).
    An error while rebuilding one table is logged and that table is read as
    before (task 2.2f T6, S14).
    """
    tables = sorted(found_tables, key=lambda t: t.bbox[1])
    bboxes = [t.bbox for t in tables]
    outside_tables = _fuera_de_tablas(bboxes)

    # task 1.33f: header-only tables whose rows below have no lines
    subtablas: dict[int, str] = {}
    consumed: list[tuple[float, float, float, float]] = []
    if continuacion:
        consumed.extend((w["x0"], w["top"], w["x1"], w["bottom"]) for w in continuacion["words"])
    headers = [(k, _encabezado_de_una_fila(table)) for k, table in enumerate(tables)]
    if any(header for _, header in headers):
        free_words = page.filter(outside_tables).extract_words(
            x_tolerance=_X_TOLERANCIA_TEXTO, return_chars=True,
        )
        for k, header in headers:
            if not header:
                continue
            found = _subtabla_sin_lineas(tables[k], header, free_words, tables, page.height)
            if found is None:
                continue
            rows, words = found
            subtablas[k] = _rows_to_markdown([header] + rows)
            consumed.extend((w["x0"], w["top"], w["x1"], w["bottom"]) for w in words)

    def free_text(obj) -> bool:
        if not outside_tables(obj):
            return False
        if not consumed or obj.get("object_type") != "char":
            return True
        cx = (obj["x0"] + obj["x1"]) / 2
        cy = (obj["top"] + obj["bottom"]) / 2
        return not any(x0 <= cx <= x1 and top <= cy <= bottom for x0, top, x1, bottom in consumed)

    # tables first: the tail chars they take back (task 1.33h) leave the free text
    table_items: list[tuple[float, int, str]] = []
    usados: list[dict] = []
    for k, (table, (placed, rest)) in enumerate(zip(tables, _caracteres_sueltos(page, tables))):
        bandas = None
        if k not in subtablas:
            try:
                bandas = _tabla_por_bandas(page, table)
            except Exception as error:  # task 2.2f T6 (S14): one bad table must not abort the document
                logger.warning(
                    "comparativas PDF, página %s: encabezado apilado leído como antes (error: %s: %s)",
                    getattr(page, "page_number", "?"), type(error).__name__, error, exc_info=True,
                )
        if k in subtablas:
            md = subtablas[k]
        elif bandas is not None:
            # task 2.2f: the loose chars are inside the table's box, so the bands already hold them
            filas_bandas, hasta = bandas
            md, rest = _rows_to_markdown(filas_bandas), []
            if por_bandas is not None:
                por_bandas.append(md.split("\n", 1)[0])
            if hasta > table.bbox[3]:
                # task 2.2f T4 (S10): the words of the cut band below the table left the free text
                consumed.append((table.bbox[0], table.bbox[3], table.bbox[2], hasta))
        else:
            colas = {
                celda: [(a, cadena) for a, cadena in lista if all(free_text(c) for c in cadena)]
                for celda, lista in _colas_cortadas(page, table, bboxes, placed).items()
            }
            colas = {celda: lista for celda, lista in colas.items() if lista}
            merged = _merge_fragmented_rows(_split_merged_rows(page, table, placed, colas, usados))
            md = _rows_to_markdown(_distribute_brands(merged)) if merged else ""
        if md:
            table_items.append((table.bbox[1], 1, md))
        if rest:
            texto = pdfplumber.utils.extract_text(rest, x_tolerance=_X_TOLERANCIA_TEXTO).strip()
            if texto:
                # kind 2: right after its table, before free text further down
                table_items.append((table.bbox[1], 2, texto))
    usados_ids = {id(char) for char in usados}

    # (top, kind, text): kind 0 = free text line, 1 = table; lines at the same
    # height as a table's top edge go before it.
    items: list[tuple[float, int, str]] = []
    for line in page.filter(
        lambda obj: free_text(obj) and id(obj) not in usados_ids
    ).extract_text_lines():
        text = line["text"].strip()
        if text:
            items.append((line["top"], 0, text))
    if continuacion:
        # kind 0.5: the rest of a cell of the previous page, its own block before the table
        if continuacion["orphans"]:
            items.append((continuacion["top"], 0.5, continuacion["orphans"]))
        items.append((continuacion["top"], 1, _rows_to_markdown([continuacion["header"]] + continuacion["rows"])))
    items.extend(table_items)
    items.sort(key=lambda item: (item[0], item[1]))

    # consecutive free text lines form one paragraph; blocks are split by a blank line
    blocks: list[str] = []
    previous_kind = None
    for _, kind, text in items:
        if kind == 0 and previous_kind == 0:
            blocks[-1] += "\n" + text
        else:
            blocks.append(text)
        previous_kind = kind
    return "\n\n".join(blocks)


_X_TOLERANCIA_TEXTO = 2

# Relative tolerance for a char matrix entry to count as zero (rounding in the PDF).
_EPS_GIRO = 0.01


def _giro_recto(obj) -> bool:
    """False for a char whose rotation is not a multiple of 90° (signature stamps, watermarks).

    The baseline direction is the char matrix's (a, b): horizontal text has b ≈ 0, vertical text
    a ≈ 0. pdfplumber's `upright` only tells horizontal from the rest, so a 45° stamp
    ([0.71, 0.71, -0.71, 0.71]) is not caught by it. Other objects (lines, rects) are kept.
    """
    if obj.get("object_type") != "char" or "matrix" not in obj:
        return True
    a, b = abs(obj["matrix"][0]), abs(obj["matrix"][1])
    return min(a, b) <= _EPS_GIRO * max(a, b)


# A `$` amount with comma decimals; PDFs may put spaces inside it ("$ 4 .087,97", "$ 1 61,53").
_PRECIO_PESOS = re.compile(r"\$ *((?:\d[ .]*)+?, *\d *\d)")


def _precios_pesos(texto: str) -> Counter:
    """Multiset of the `$` amounts of a text, in cents, with their inner spaces removed."""
    precios: Counter = Counter()
    for match in _PRECIO_PESOS.finditer(texto):
        entero, decimales = re.sub(r"[ .]", "", match.group(1)).split(",")
        precios[int(entero) * 100 + int(decimales)] += 1
    return precios


def precios_perdidos(texto_crudo: str, texto_fragmento: str) -> int:
    """How many `$` amounts of a page's raw text are missing from its fragment (as multisets).

    Cheap control of the comparativas parser (task 1.33a): a price the PDF has and the model
    does not receive means the table extraction lost data on that page.
    """
    return sum((_precios_pesos(texto_crudo) - _precios_pesos(texto_fragmento)).values())


def _extract_native_pdf_fragmentos(filepath: Path) -> list[Fragmento]:
    """One fragment per non-empty page of a native PDF, via pdfplumber.

    A page with tables gives its tables as Markdown plus the text outside them,
    in reading order (see `_page_text_and_tables`); `_extract_native_pdf` drops
    that text. A page without tables gives its text. Unlike
    `_extract_native_pdf`, rows are not accumulated across pages into one table,
    and tables with text beside them (boxes inside text lines, see
    `_table_inside_text_lines`) are read as text.

    Chars whose rotation is not a multiple of 90° are dropped first (see `_giro_recto`); a page
    without them is read as is. Each page is checked: the `$` prices of its raw text missing from
    its fragment are logged and kept in `Fragmento.precios_perdidos` (no reprocessing).

    Task 1.33f, part b: when the last one-row header of a page has no table below
    it (see `_encabezado_que_pasa`), its columns carry to the next page, whose
    top rows without lines are rebuilt as a table with that header
    (`_continuacion_sin_lineas`), also on a page without tables. The carry is
    dropped when the next page has no continuation; when the continuation does
    not fit, the page is read as without this rule.

    Task 1.33i: each one-row header is re-detected in its own row band and
    replaced when that finds more cells with the same edges (see
    `_encabezado_recortado`).

    Raises RuntimeError if pdfplumber is not installed.
    """
    if not PDFPLUMBER_AVAILABLE:
        raise RuntimeError("pdfplumber is not installed")

    fragmentos: list[Fragmento] = []

    with pdfplumber.open(str(filepath)) as pdf:
        page_count = len(pdf.pages)
        arrastre = None
        for page_num, page in enumerate(pdf.pages, start=1):
            if not all(_giro_recto(char) for char in page.chars):
                page = page.filter(_giro_recto)
            found_tables = [
                _encabezado_recortado(page, table) for table in page.find_tables()
                if not _table_inside_text_lines(page, table)
            ]
            continuacion = None
            if arrastre is not None:
                continuacion = _continuacion_sin_lineas(
                    arrastre, _palabras_libres(page, found_tables), found_tables, page.height,
                )
            con_encabezado, siguiente = _encabezado_que_pasa(found_tables)
            if not con_encabezado and not (continuacion and continuacion["sigue"]):
                siguiente = None
            elif not con_encabezado:
                siguiente = arrastre
            arrastre = siguiente
            por_bandas: list[str] = []
            if continuacion:
                texto = _page_text_and_tables(page, found_tables, continuacion, por_bandas=por_bandas)
            elif found_tables:
                texto = _page_text_and_tables(page, found_tables, por_bandas=por_bandas)
            else:
                # x_tolerance 2 instead of pdfplumber's 3: adjacent columns 2-3 pt apart (item
                # number and product code in F-LPR-034-26, task 1.19) otherwise glue into one word.
                texto = (page.extract_text(x_tolerance=_X_TOLERANCIA_TEXTO) or "").strip()
            crudo = page.extract_text() or ""
            perdidos = precios_perdidos(crudo, texto)
            if perdidos:
                logger.warning(
                    "native_pdf_fragmentos file=%s page=%d precios raw=%d lost=%d",
                    filepath.name, page_num, sum(_precios_pesos(crudo).values()), perdidos,
                )
            if texto:
                fragmentos.append(Fragmento(
                    paginas=(page_num, page_num), hoja=None, texto=texto, precios_perdidos=perdidos,
                    encabezados_por_bandas=tuple(por_bandas),
                ))

    logger.info(
        "pipeline=native_pdf_fragmentos file=%s pages=%d fragments=%d",
        filepath.name, page_count, len(fragmentos),
    )
    return fragmentos


def _parse_pdf_fragmentos(filepath: Path) -> list[Fragmento]:
    """Fragments of a PDF, following the same pipeline as `_parse_pdf`.

    - Native PDF: one fragment per page (see `_extract_native_pdf_fragmentos`).
    - Docling: one fragment per 15-page chunk; a chunk that falls back to
      Vision keeps its page range.
    - Whole-document Vision (docling unavailable or failing): one fragment
      covering every page.
    """
    total_pages = _count_pdf_pages(filepath)
    whole = (1, total_pages) if total_pages else None

    if not DOCLING_AVAILABLE:
        logger.warning("docling not available, routing PDF to Gemini Vision: %s", filepath.name)
        return [Fragmento(paginas=whole, hoja=None, texto=_parse_image(filepath))]

    scanned = is_scanned_pdf_spread(filepath)

    if not scanned:
        if PDFPLUMBER_AVAILABLE:
            try:
                fragmentos = _extract_native_pdf_fragmentos(filepath)
                if fragmentos:
                    return fragmentos
                logger.warning(
                    "pdfplumber returned empty result for %s, falling back to Docling",
                    filepath.name,
                )
            except Exception as exc:
                logger.warning(
                    "pdfplumber failed for %s (%s), falling back to Docling",
                    filepath.name,
                    exc,
                )
        pipeline_label = "docling_native_fallback_fragmentos"
    else:
        pipeline_label = "docling_scanned_fragmentos"

    pages_per_chunk = 15
    temp_files: list[Path] = []
    try:
        chunks = _split_pdf_by_pages(filepath, pages_per_chunk=pages_per_chunk)
        temp_files = chunks

        if chunks:
            files_to_process = chunks
            ranges = [
                (i * pages_per_chunk + 1, min((i + 1) * pages_per_chunk, total_pages))
                if total_pages else None
                for i in range(len(chunks))
            ]
        else:
            files_to_process = [filepath]
            ranges = [whole]

        fragmentos = []
        for idx, (chunk_path, paginas) in enumerate(zip(files_to_process, ranges), start=1):
            try:
                chunk_result = _docling_convert(chunk_path, lightweight=True)
                chunk_text = chunk_result.document.export_to_markdown()
            except Exception as chunk_exc:
                logger.warning("Docling chunk %d failed, using Vision: %s", idx, chunk_exc)
                chunk_text = _parse_image(chunk_path)
            fragmentos.append(Fragmento(paginas=paginas, hoja=None, texto=chunk_text))
            gc.collect()

        logger.info(
            "pipeline=%s file=%s chunks=%d",
            pipeline_label,
            filepath.name,
            len(files_to_process),
        )
        return fragmentos

    except Exception as exc:
        logger.warning("Docling failed for %s, falling back to Vision: %s", filepath.name, exc)
        logger.info("pipeline=vision_fallback_fragmentos file=%s", filepath.name)
        return [Fragmento(paginas=whole, hoja=None, texto=_parse_image(filepath))]

    finally:
        gc.collect()
        for temp_file in temp_files:
            try:
                temp_file.unlink()
                logger.debug("Cleaned up temporary chunk: %s", temp_file.name)
            except Exception as cleanup_exc:
                logger.warning("Failed to clean up chunk %s: %s", temp_file.name, cleanup_exc)


def _fila_compacta(linea: str) -> str:
    """'|  a     |      | b |' -> '| a | | b |': only the padding around each cell goes."""
    celdas = [celda.strip() for celda in linea.strip()[1:-1].split("|")]
    return "|" + "|".join(f" {c} " if c else " " for c in celdas) + "|"


def _tabla_de_hoja(df: pd.DataFrame) -> str:
    """A sheet's Markdown for the agent (task 1.30, 34-26): the cells exactly as `to_markdown`
    writes them for `_parse_excel` / `_parse_ods`, without pandas' column numbers
    `| 0 | 1 | ... |` as header (a blank header row stays, so the text is still a Markdown
    table and the analyzer's signals do not change) and without the padding (pandas pads every
    cell to the widest one of its column). Every cell keeps its column: an empty one is '| |'.
    Lines that are not whole rows (a cell with a line break) are kept as written."""
    lineas = df.fillna("").to_markdown(index=False).split("\n")
    ancho = df.shape[1]
    numeros = [str(i) for i in range(ancho)]
    if [c.strip() for c in lineas[0].strip()[1:-1].split("|")] != numeros:
        return "\n".join(lineas)
    filas = [
        _fila_compacta(linea) if len(linea.strip()) > 1 and linea.strip()[0] == linea.strip()[-1] == "|" else linea
        for linea in lineas[2:]
    ]
    return "\n".join(["|" + " |" * ancho, "|" + "---|" * ancho, *filas])


def _parse_spreadsheet_fragmentos(filepath: Path) -> list[Fragmento]:
    """One fragment per sheet, in workbook order, with the cells of
    `_parse_excel` / `_parse_ods` (as `_tabla_de_hoja` writes them) and the sheet name
    as provenance.

    Hidden sheets are included (a workbook may hide the first sheet and keep
    the prices in the next one). Empty sheets are skipped. Hidden, grouped
    or filtered-out rows and hidden columns are read like any other: pandas
    ignores visibility with openpyxl (.xlsx), xlrd (.xls) and odf (.ods).
    """
    ext = filepath.suffix.lower()
    engine = "odf" if ext == ".ods" else "xlrd" if ext == ".xls" else "openpyxl"
    fragmentos: list[Fragmento] = []
    with pd.ExcelFile(filepath, engine=engine) as libro:
        for nombre in libro.sheet_names:
            hoja = str(nombre)
            df = libro.parse(nombre, header=None)

            if df.empty:
                logger.info("Parsed spreadsheet: %s sheet=%s (empty)", filepath.name, hoja)
                continue

            markdown = _tabla_de_hoja(df)
            logger.info(
                "Parsed spreadsheet: %s sheet=%s (%d rows, %d columns)",
                filepath.name, hoja, df.shape[0], df.shape[1],
            )
            fragmentos.append(Fragmento(paginas=None, hoja=hoja, texto=markdown))
    return fragmentos


# HTML limits for colspan / rowspan (WHATWG): larger values are clamped.
_MAX_COLSPAN_HTML = 1000
_MAX_ROWSPAN_HTML = 65534
# Cells of one HTML table grid: past this the spans are not a comparativa (624.26 has 66 x 36)
# and the table stays as text, so a few bytes of colspan/rowspan cannot build a huge grid.
_MAX_CELDAS_HTML = 200_000


def _texto_de_celda_html(celda) -> str:
    """A cell's text on one line: whitespace and line breaks (<br>, newlines) collapsed to one
    space, and '|' written as '/' so it cannot split the markdown row."""
    return " ".join(celda.get_text(separator=" ").split()).replace("|", "/")


def _span_html(valor, maximo: int, cero: int) -> int:
    """colspan / rowspan as a number: missing or invalid is 1, 0 is `cero`, clamped to maximo."""
    try:
        n = int(str(valor).strip())
    except (TypeError, ValueError):
        return 1
    if n == 0:
        return max(1, min(cero, maximo))
    return max(1, min(n, maximo))


def _filas_html(tabla) -> list[list]:
    """Cells of each row of a table without tables inside, in document order. Cells outside any
    <tr> (a header written as <thead><th>..</th></thead>, Comparativa (2)) are a row of their own,
    one per run of consecutive cells with the same parent."""
    filas: list[list] = []
    suelta: list | None = None
    for elemento in tabla.find_all(["tr", "td", "th"]):
        if elemento.name == "tr":
            filas.append(elemento.find_all(["td", "th"], recursive=False))
            suelta = None
            continue
        if elemento.find_parent(["tr", "table"]).name == "tr":
            continue
        if suelta is None or suelta[-1].parent is not elemento.parent:
            suelta = []
            filas.append(suelta)
        suelta.append(elemento)
    return filas


def _grilla_html(tabla) -> list[list[str]] | None:
    """The table as a grid of cell texts: a cell with colspan=n is repeated in its n columns
    (a provider's name over each of its sub-columns), one with rowspan=n fills the n-1 cells
    below (rowspan=0: to the last row), and missing cells are empty. None when the grid would
    pass _MAX_CELDAS_HTML cells."""
    filas = _filas_html(tabla)
    grilla: list[dict[int, str]] = []
    celdas_escritas = 0
    pendientes: dict[int, list] = {}   # column -> [text, rows still to fill]
    for i, celdas in enumerate(filas):
        fila: dict[int, str] = {}
        for columna, pendiente in list(pendientes.items()):
            fila[columna] = pendiente[0]
            pendiente[1] -= 1
            if pendiente[1] <= 0:
                del pendientes[columna]
        columna = 0
        for celda in celdas:
            while columna in fila:
                columna += 1
            texto = _texto_de_celda_html(celda)
            ancho = _span_html(celda.get("colspan"), _MAX_COLSPAN_HTML, 1)
            alto = _span_html(celda.get("rowspan"), _MAX_ROWSPAN_HTML, len(filas) - i)
            if celdas_escritas + len(fila) + ancho > _MAX_CELDAS_HTML:
                return None
            for k in range(ancho):
                fila[columna + k] = texto
                if alto > 1:
                    pendientes[columna + k] = [texto, alto - 1]
            columna += ancho
        celdas_escritas += len(fila)
        if celdas_escritas > _MAX_CELDAS_HTML:
            return None
        grilla.append(fila)
    ancho_total = max((max(f) + 1 for f in grilla if f), default=0)
    if ancho_total * len(grilla) > _MAX_CELDAS_HTML:
        return None
    return [[f.get(c, "") for c in range(ancho_total)] for f in grilla]


def _es_tabla_de_datos(grilla: list[list[str]]) -> bool:
    """A grid, not a layout table: two or more columns and two or more rows with two or more
    filled cells (a one-row strip "Tipo de Compra | Nro. Gestion | Apertura" or a one-column
    box "Comentario general" stays text)."""
    ancho = max((len(f) for f in grilla), default=0)
    filas_llenas = sum(1 for f in grilla if sum(1 for c in f if c) >= 2)
    return ancho >= 2 and filas_llenas >= 2


def _parse_html_con_tablas(filepath: Path) -> str:
    """HTML text for the agent (task 1.30, 624.26): `_parse_html`'s text, except that each data
    table (`_es_tabla_de_datos`) is a markdown table as the PDF path writes it
    (`_rows_to_markdown`: first non-empty row as header, then the separator, every cell kept,
    all-empty rows dropped). Text outside those tables is flattened and cleaned as `_parse_html`
    does, in document order, and parts are separated by a blank line; a document without data
    tables gives exactly `_parse_html`'s text. A table holding other tables is layout: its own
    text is flattened and each table inside is read on its own."""
    soup = BeautifulSoup(filepath.read_bytes(), "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()

    tablas: dict[int, str] = {}
    dentro: set[int] = set()
    for tabla in soup.find_all("table"):
        if tabla.find("table") is not None:
            continue
        grilla = _grilla_html(tabla)
        if grilla is not None and _es_tabla_de_datos(grilla):
            tablas[id(tabla)] = _rows_to_markdown(grilla)
            dentro.update(id(d) for d in tabla.descendants)

    tipos = soup.interesting_string_types
    partes: list[str] = []
    textos: list[str] = []

    def cerrar_texto() -> None:
        texto = _limpiar_texto_html("\n".join(textos))
        if texto:
            partes.append(texto)
        textos.clear()

    for elemento in soup.descendants:
        if id(elemento) in dentro:
            continue
        if id(elemento) in tablas:
            cerrar_texto()
            partes.append(tablas[id(elemento)])
        elif isinstance(elemento, NavigableString) and type(elemento) in tipos:
            textos.append(str(elemento))
    cerrar_texto()

    texto = "\n\n".join(partes)
    logger.info("pipeline=bs4_html_tablas file=%s tables=%d chars=%d", filepath.name, len(tablas), len(texto))
    return texto


def _parse_html_fragmentos(filepath: Path) -> list[Fragmento]:
    return [Fragmento(paginas=None, hoja=None, texto=_parse_html_con_tablas(filepath))]


def _parse_image_fragmentos(filepath: Path) -> list[Fragmento]:
    return [Fragmento(paginas=None, hoja=None, texto=_parse_image(filepath))]


_EXTENSION_ROUTER_FRAGMENTOS: dict[str, Callable[[Path], list[Fragmento]]] = {
    ".xlsx": _parse_spreadsheet_fragmentos,
    ".xls":  _parse_spreadsheet_fragmentos,
    ".ods":  _parse_spreadsheet_fragmentos,
    ".pdf":  _parse_pdf_fragmentos,
    ".jpg":  _parse_image_fragmentos,
    ".jpeg": _parse_image_fragmentos,
    ".png":  _parse_image_fragmentos,
    ".tiff": _parse_image_fragmentos,
    ".tif":  _parse_image_fragmentos,
    ".html": _parse_html_fragmentos,
    ".htm":  _parse_html_fragmentos,
}


def parse_document_fragmentos(filepath: Path) -> list[Fragmento]:
    """Parse a document into fragments that keep their provenance.

    Same public contract as `parse_document()` (exceptions, side effects,
    Unix line endings), but returns a list of `Fragmento` instead of one
    string. Fragments with blank text are dropped, so an empty document
    returns [].

    Raises:
        FileNotFoundError: If filepath does not exist on disk.
        UnsupportedFormatError: If file extension is not in the supported set.
        ParserError: If the underlying parser fails.
    """
    if not filepath.exists():
        raise FileNotFoundError(f"File not found: {filepath}")

    ext = filepath.suffix.lower()
    handler = _EXTENSION_ROUTER_FRAGMENTOS.get(ext)

    if handler is None:
        raise UnsupportedFormatError(ext)

    logger.info("Parsing document (fragmentos): %s (format: %s)", filepath.name, ext)

    try:
        fragmentos = handler(filepath)
    except (UnsupportedFormatError, ParserError):
        raise
    except Exception as exc:
        raise ParserError(filepath, exc) from exc

    fragmentos = [
        replace(fragmento, texto=fragmento.texto.replace("\r\n", "\n"))
        for fragmento in fragmentos
        if fragmento.texto.strip()
    ]

    logger.info(
        "Successfully parsed (fragmentos): %s (%d fragments)", filepath.name, len(fragmentos)
    )
    return fragmentos
