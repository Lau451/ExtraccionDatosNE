"""Layered extraction prompt for one block (design.md section 3.4, task 1.9).

Layers in fixed order, each within its token cap:

1. Base rules: PROMPT_BASE_V1, a versioned constant never modified at runtime.
2. This document's structure: rendered from PerfilEstructura with fixed templates. Its provider
   list is never cut: over the cap only the other fields are, and a list that alone exceeds the
   cap is kept whole (the layer still goes in truncadas).
3. Client instructions: cliente_formato_documentos.instrucciones_prompt, read by the caller.
4. Validated lessons and 5. examples of the format memory (task 3.4, memoria.recuperar already keeps
   only validated, current lessons and at most 2 examples). Layer 4 opens with the precedence (the
   rules above win; a client lesson over a format or similar format one, those over a structure type one)
   and lists the lessons cliente, formato, similitud (the most similar format's, task 3.7), tipo; layer 5 shows each example's input and expected output
   as another document's. Both take whole items until their cap, never a cut one nor the truncation
   marker; memoria_en_prompt is the selection, shared with the trace. Without memory, or with one
   that has no lessons and no examples, every prompt is byte for byte the previous one.
6. Warnings: the profile's ambiguities and, on reprocessing, the problems of this block.

Later layers add, never replace: layer 1 always opens the prompt byte for byte. Then come the
block's contexto and texto, delimited. Layer 2 carries the document's provider list, which
lives only in this document's prompt (design 4): the builder neither caches nor logs it.

Provider mode (tasks 1.17 and 1.20): with a non-empty list, "p" indexes the numbered list of
layer 2 (task 0.6), whatever the layout. Only with an empty list, or with layout
proveedores_en_filas and a list of vendor codes only (proveedor_abierto), the list cannot cover
every vendor: layer 2 says MODO_PROVEEDOR_ABIERTO,
shows the known names without numbers and the model writes "proveedor" as in the row
(EJEMPLO_SALIDA_ABIERTO, the extractor's open response_schema) instead of "p".

Provider out of the list in the index mode (task 1.25): the list comes from the analyzer's
sample and may miss providers (Faltas Ocasa: each table has its own providers in its header).
Right after the numbered list, layer 2 says PROVEEDOR_FUERA_DE_LISTA: only for a provider not in
the list the model leaves "p" null and writes "proveedor" (an optional key of the index
response_schema; EJEMPLO_SALIDA keeps "p" only).
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional

from .memoria import EjemploRecuperado, LeccionRecuperada, MemoriaRecuperada
from .modelos import Bloque, PerfilEstructura, Problema

PROMPT_BASE_VERSION = "PROMPT_BASE_V1"

# Adapted from robot_comparativas._PROMPT_UNIFIED, keeping its proven rules (item number only in
# renglon, "sin marca", unit price as a number string, only quoting
# providers, ALL renglones). Changes: "p" indexes the provider list of layer 2 instead of a
# per-response "proveedores", and the model reports nota/alt/desestimada/adjudicada without
# deciding on them (the post-process applies CO-1 to CO-12, design 3.7). Changing it means a new
# version once a trace with it is stored (task 2.5); adjudicada and the "*" of a price were added
# in task 1.11, the open provider mode ("proveedor" instead of "p") in task 1.17 and a null "p"
# with "proveedor" for a provider not in the list in task 1.25, before any extraction stored a
# trace with V1. Task 1.33e (decision "Copiar la celda tal cual") replaced the marca rule ("as
# written, no catalog codes") with copying the whole brand cell, also before any stored trace.
PROMPT_BASE_V1 = """Extract the offers from one block of a price comparison document (comparativa de precios).

The document lists items (renglones) with their number, description and quantity, and the
prices quoted by several providers. Each provider offers its OWN brand: different providers
supply different brands for the same item. Providers that did not quote show "NO COTIZA",
empty cells, or the "does not quote" texts listed in DOCUMENT STRUCTURE.

The sections below describe this document (DOCUMENT STRUCTURE, with the numbered provider
list), may add CLIENT INSTRUCTIONS and WARNINGS, and end with BLOCK CONTEXT (headers and
providers, repeated in every block) and BLOCK TEXT (the renglones to extract).

Return ONLY valid JSON:
{
  "renglones": [
    {
      "renglon": "12",
      "ofertas": [
        {"p": 0, "precio": "12.50", "marca": "ELEA", "nota": "Vto 4/27", "alt": false, "desestimada": false, "adjudicada": false},
        {"p": 2, "precio": "13.00", "marca": "sin marca", "nota": "", "alt": true, "desestimada": false, "adjudicada": false}
      ]
    }
  ]
}

RULES:
- "renglon": the item number exactly as written in the document ("12", "3.1", "R12"). Never put the product description here. If the document has no item numbers, use an empty string ""
- "p": the number of the provider in the PROVIDERS list of DOCUMENT STRUCTURE (0-based). A provider listed as "(no name, position N)" keeps its number. Only when the offer's provider is not in the list, leave "p" null and write "proveedor": that provider exactly as written in the document (name or vendor code)
- When DOCUMENT STRUCTURE says PROVIDER MODE: open, write "proveedor" instead of "p": the provider of that offer exactly as written in the document (name or vendor code), "" if it shows none
- "ofertas": only providers that quote this renglon, in reading order. Leave out those that don't quote; use an empty list if nobody quotes. If one provider has two prices in the renglon, return both as separate offers, in reading order
- "precio": unit price as a number string, not the line total. Keep a "*" written next to the price ("57*")
- "marca": copy that provider's brand cell exactly as written, the whole cell (Marca, Laboratorio or Observaciones column): never pick a brand name or laboratory out of it, never shorten, correct or interpret it (a cell "GUANTE LATEX T 7 ACME" gives "GUANTE LATEX T 7 ACME", not "ACME"). Use "sin marca" if the cell is empty or there is no brand
- "nota": the provider's own remark for this offer (observation, expiry, conditions) as written; "" if there is none. Not the item description, not a note for the whole renglon, not document headers
- "alt": true only if the document marks this offer as alternative (ALT, alternativa)
- "desestimada": true only if the document says this offer was rejected (desestimada, rechazada, descalificada)
- "adjudicada": true only if the document marks this offer as the awarded one (adjudicada, preadjudicada, ganadora), as in an adjudication report or a pre-adjudication sheet
- Do not exclude, correct or normalize offers: report expired, alternative, rejected and awarded offers too, with their nota, alt, desestimada and adjudicada
- Extract renglones only from BLOCK TEXT; BLOCK CONTEXT is for reference
- A table that only lists the providers and their terms (minimum billing, payment terms, validity, freight, VAT) is not an offer table: return no renglones for it
- Return ALL renglones of BLOCK TEXT"""

# The JSON example of PROMPT_BASE_V1, for the extractor's response_schema (task 1.10) to match.
EJEMPLO_SALIDA = {
    "renglones": [
        {
            "renglon": "12",
            "ofertas": [
                {
                    "p": 0, "precio": "12.50", "marca": "ELEA", "nota": "Vto 4/27",
                    "alt": False, "desestimada": False, "adjudicada": False,
                },
                {
                    "p": 2, "precio": "13.00", "marca": "sin marca", "nota": "",
                    "alt": True, "desestimada": False, "adjudicada": False,
                },
            ],
        }
    ]
}

# The same example in the open provider mode (task 1.17): "proveedor" as written instead of "p".
EJEMPLO_SALIDA_ABIERTO = {
    "renglones": [
        {
            "renglon": renglon["renglon"],
            "ofertas": [
                {"proveedor": proveedor, **{k: v for k, v in oferta.items() if k != "p"}}
                for proveedor, oferta in zip(("9", ""), renglon["ofertas"])
            ],
        }
        for renglon in EJEMPLO_SALIDA["renglones"]
    ]
}

MODO_PROVEEDOR_ABIERTO = (
    'PROVIDER MODE: open. Do not use "p": write each offer\'s provider in "proveedor", exactly as '
    "written in its row or section (name or vendor code), and \"\" if the document shows none. "
    "The document may have providers that are not in this list. Example offer:"
)

# Index mode (task 1.25): after the numbered list, never cut with it.
PROVEEDOR_FUERA_DE_LISTA = (
    "The document may have providers that are not in this list (e.g. a table with its own providers "
    'in its header). Only for those, leave "p" null and write the provider in "proveedor", exactly as '
    "written (name or vendor code)."
)

# Tokens are estimated as characters / 4 (rounded up), the usual ratio for Gemini on Latin text;
# no tokenizer call per block. Every cap is repeated in each block's call (design 9: 1 call per
# block plus reprocessing), next to contexto (<= ~1k tokens, bloques.MAX_CARACTERES_CONTEXTO)
# and a block text of up to a few thousand tokens, so the layers together stay under 4.5k tokens.
TOPE_TOKENS = {
    1: 1_000,   # never truncated: test_layer_1_fits_its_cap keeps PROMPT_BASE_V1 (~800) within it
    2: 2_000,   # profile fields ~300 tokens plus the provider list (~10 tokens each, 150+ fit);
                # the list is never cut (see _capa_estructura), so a longer one exceeds the cap
    3: 1_000,   # client instructions are a few lines today; a long one must not crowd the block
    4: 800,     # up to 8 lessons (memoria quotas 3+3+2) of a line or two each; whole lessons only
    5: 1_500,   # up to 2 examples (memoria.MAX_EJEMPLOS), a table fragment and its JSON; whole only
    6: 500,     # a few ambiguities and the problems of one block
}
MARCA_TRUNCADO = "\n[... truncated: this section exceeded its limit of {tope} tokens]"

TITULO_CAPA_2 = "=== DOCUMENT STRUCTURE ==="
TITULO_CAPA_3 = "=== CLIENT INSTRUCTIONS ==="
TITULO_CAPA_4 = "=== VALIDATED LESSONS ==="
TITULO_CAPA_5 = "=== EXAMPLES ==="
# Layer 4 precedence (odd comparativas-3-4-capas-memoria S7); conflicts are checked before a lesson is approved.
PRECEDENCIA_LECCIONES = (
    "Lessons learned from corrections of documents like this one. The rules above always win over a lesson. "
    "When two lessons disagree, the more specific one wins: a [client] lesson wins over a [format] or "
    "[similar format] lesson, and a [format] or [similar format] lesson over a [structure type] lesson."
)
# similitud: a lesson of the most similar format, retrieved when the huella found none (task 3.7).
ETIQUETA_NIVEL = {"cliente": "client", "formato": "format", "similitud": "similar format", "tipo": "structure type"}
NOTA_EJEMPLOS = (
    "Examples of this format from another document. Their values are synthetic, and their providers, "
    '"p" indices and renglones are their own, not this document\'s: never copy them into the answer.'
)
TITULO_CAPA_6 = "=== WARNINGS ==="
# Reprocess (task 2.3): re-read the block, pointing at the problem; never ask that the numbers "cierren".
RELEER_BLOQUE = (
    "Re-read the BLOCK TEXT checking each point of the previous attempt below; write every renglon, "
    "provider, price and brand exactly as the text shows them."
)
TITULO_CONTEXTO = "=== BLOCK CONTEXT ==="
TITULO_TEXTO = "=== BLOCK TEXT ==="
FIN_BLOQUE = "=== END OF BLOCK ==="

_LAYOUTS = {
    "proveedores_en_columnas": "proveedores_en_columnas (each provider has its own columns; one row per renglon)",
    "proveedores_en_filas": "proveedores_en_filas (one row per provider under each renglon)",
    "bloque_por_proveedor": "bloque_por_proveedor (one table or section per provider, listing its renglones)",
    "mixto": "mixto (the layout changes within the document)",
}


@dataclass(frozen=True)
class PromptArmado:
    texto: str                    # full prompt: layers, then the block
    capas: tuple[int, ...]        # layers used, for Traza.capas
    truncadas: tuple[int, ...]    # layers cut to their cap
    version: str = PROMPT_BASE_VERSION


@dataclass(frozen=True)
class MemoriaEnPrompt:
    """What layers 4 and 5 take from a retrieved memory: their texts ("" when absent) and the lessons and
    examples actually in them, for the trace (Traza.lecciones and Traza.ejemplos)."""

    capa_4: str = ""
    capa_5: str = ""
    lecciones: tuple[LeccionRecuperada, ...] = ()
    ejemplos: tuple[EjemploRecuperado, ...] = ()


def estimar_tokens(texto: str) -> int:
    return math.ceil(len(texto) / 4)


_ORDEN_NIVEL = {"cliente": 0, "formato": 1, "similitud": 2, "tipo": 3}


def _enteros(
    cabeza: list[str], items: list, render: Callable[[int, Any], str], tope: int,
) -> tuple[str, tuple]:
    """The layer with the whole items that fit its cap, in order; stops at the first that does not fit.
    No item fits: no layer ("" and no item)."""
    texto, usados = "\n".join(cabeza), []
    for numero, item in enumerate(items, start=1):
        candidato = f"{texto}\n{render(numero, item)}"
        if estimar_tokens(candidato) > tope:
            break
        texto = candidato
        usados.append(item)
    return (texto, tuple(usados)) if usados else ("", ())


def _salida(valor: Any) -> str:
    return valor if isinstance(valor, str) else json.dumps(valor, ensure_ascii=False)


def memoria_en_prompt(memoria: Optional[MemoriaRecuperada]) -> MemoriaEnPrompt:
    """Layers 4 and 5 of a retrieved memory (module doc): lessons ordered cliente, formato, similitud, tipo
    (stable within a level) and the examples in their order, each whole until its layer's cap."""
    if memoria is None:
        return MemoriaEnPrompt()
    lecciones = sorted(memoria.lecciones, key=lambda leccion: _ORDEN_NIVEL[leccion.nivel])
    capa_4, usadas = _enteros(
        [TITULO_CAPA_4, PRECEDENCIA_LECCIONES], lecciones,
        lambda _, leccion: f"- [{ETIQUETA_NIVEL[leccion.nivel]}] {leccion.instruccion.strip()}", TOPE_TOKENS[4],
    )
    capa_5, ejemplos = _enteros(
        [TITULO_CAPA_5, NOTA_EJEMPLOS], list(memoria.ejemplos),
        lambda n, ejemplo: (f"Example {n} input:\n{ejemplo.fragmento_entrada}\n"
                            f"Example {n} expected output:\n{_salida(ejemplo.salida_esperada)}"),
        TOPE_TOKENS[5],
    )
    return MemoriaEnPrompt(capa_4=capa_4, capa_5=capa_5, lecciones=usadas, ejemplos=ejemplos)


def proveedor_abierto(perfil: PerfilEstructura) -> bool:
    """Open provider mode (module doc): no provider list to index, or providers in rows with a
    list of vendor codes only (task 1.20: blank entries do not count, a list of only blanks is
    no codes). Any name in the list keeps the index of task 0.6, also with rows."""
    if not perfil.proveedores:
        return True
    nombres = [nombre.strip() for nombre in perfil.proveedores if nombre.strip()]
    solo_codigos = bool(nombres) and all(nombre.isdigit() for nombre in nombres)
    return perfil.layout == "proveedores_en_filas" and solo_codigos


def construir_prompt(
    perfil: PerfilEstructura,
    bloque: Bloque,
    instrucciones_cliente: Optional[str] = None,
    problemas: Iterable[Problema] = (),
    memoria: Optional[MemoriaRecuperada] = None,
) -> PromptArmado:
    """Prompt for one block. problemas are this block's from the previous round (design 3.8);
    one tied to another block is left out. memoria is the format memory for layers 4 and 5."""
    proveedores, campos = _capa_estructura(perfil)
    capas = {1: PROMPT_BASE_V1, 2: f"{proveedores}\n{campos}"}
    if instrucciones_cliente and instrucciones_cliente.strip():
        capas[3] = f"{TITULO_CAPA_3}\n{instrucciones_cliente.strip()}"
    en_prompt = memoria_en_prompt(memoria)
    if en_prompt.capa_4:
        capas[4] = en_prompt.capa_4
    if en_prompt.capa_5:
        capas[5] = en_prompt.capa_5
    avisos = _capa_avisos(perfil, [p for p in problemas if p.bloque in (None, bloque.indice)])
    if avisos:
        capas[6] = avisos

    partes, truncadas = [], []
    for numero, texto in capas.items():
        # Layers 4 and 5 already hold whole items within their caps (memoria_en_prompt).
        if numero not in (1, 4, 5) and estimar_tokens(texto) > TOPE_TOKENS[numero]:
            if numero == 2:
                texto = _truncar(campos, TOPE_TOKENS[2], fijo=f"{proveedores}\n")
            else:
                texto = _truncar(texto, TOPE_TOKENS[numero])
            truncadas.append(numero)
        partes.append(texto)
    partes.append(f"{TITULO_CONTEXTO}\n{bloque.contexto}\n{TITULO_TEXTO}\n{bloque.texto}\n{FIN_BLOQUE}")
    return PromptArmado(texto="\n\n".join(partes), capas=tuple(capas), truncadas=tuple(truncadas))


def _truncar(texto: str, tope: int, fijo: str = "") -> str:
    """fijo goes before texto and is never cut; if it alone exceeds the cap, only the marker follows."""
    marca = MARCA_TRUNCADO.format(tope=tope)
    return fijo + texto[: max(0, tope * 4 - len(fijo) - len(marca))] + marca


def _si_no(valor: bool) -> str:
    return "yes" if valor else "no"


# A bare identifier ("en_descripcion") instead of a description (S10, odd comparativas-presupuestos-sueltos):
# alone it made the extractor copy the whole product description as the brand (PEDIDO Nº 725).
_TOKEN = re.compile(r"[^\W\d][\w-]*")
MARCA_DE_UN_TOKEN = (
    "(a code, not a description). Write in marca only the brand name, never the whole product description: "
    'when the brand is written inside the description, extract only the brand name ("Marca DR GRAY" -> '
    '"DR GRAY"); write "" when no brand is written.'
)


def _ubicacion_marca(valor: str) -> str:
    """A descriptive (or empty) location as written, byte-identical to before; a bare token as an instruction."""
    token = valor.strip()
    return f"{token} {MARCA_DE_UN_TOKEN}" if _TOKEN.fullmatch(token) else valor


def _capa_estructura(perfil: PerfilEstructura) -> tuple[str, str]:
    """Layer 2 as (title and provider list, other fields). Over the cap only the other fields are
    cut: "p" indexes the list, and a cut list would silently give offers to the wrong provider.
    In the index mode PROVEEDOR_FUERA_DE_LISTA follows the list (task 1.25). In the open mode the
    list is only a reference, without numbers."""
    if proveedor_abierto(perfil):
        ejemplo = json.dumps(EJEMPLO_SALIDA_ABIERTO["renglones"][0]["ofertas"][0], ensure_ascii=False)
        conocidos = [f"- {nombre.strip()}" for nombre in perfil.proveedores if nombre.strip()]
        cabeza = "\n".join([
            TITULO_CAPA_2, MODO_PROVEEDOR_ABIERTO, ejemplo, "PROVIDERS (known names, for reference):",
            *(conocidos or ["(no providers detected)"]),
        ])
    else:
        proveedores = [
            f"{i}: {nombre.strip()}" if nombre.strip() else f"{i}: (no name, position {i + 1})"
            for i, nombre in enumerate(perfil.proveedores)
        ]
        cabeza = "\n".join([
            TITULO_CAPA_2, 'PROVIDERS (use the number as "p"):', *proveedores, PROVEEDOR_FUERA_DE_LISTA,
        ])
    columnas = [f"- {rol}: {como}" for rol, como in perfil.columnas.items()] or ["(not identified)"]
    no_cotiza = ", ".join(json.dumps(t, ensure_ascii=False) for t in perfil.no_cotiza) or "(none listed)"
    return cabeza, "\n".join([
        f"Layout: {_LAYOUTS[perfil.layout]}",
        f"Renglon pattern: {perfil.patron_renglon}",
        "Columns:",
        *columnas,
        f"Brand location: {_ubicacion_marca(perfil.ubicacion_marca)}",
        f"Provider location: {perfil.ubicacion_proveedor}",
        f"Does not quote texts: {no_cotiza}",
        f"Table headers repeat on every page: {_si_no(perfil.encabezados_repetidos)}",
        f"Tables continue across pages: {_si_no(perfil.tablas_partidas_entre_paginas)}",
        f"Item numbering restarts in each section: {_si_no(perfil.numeracion_reinicia_por_seccion)}",
    ])


def _capa_avisos(perfil: PerfilEstructura, problemas: list[Problema]) -> str:
    """Layer 6: the profile's ambiguities and, in a reprocess (task 2.3), the ask to re-read the block
    with each problem of the previous attempt. Never ask that numbers add up (tasks.md 2.3)."""
    lineas = [f"- {a}" for a in perfil.ambiguedades if a.strip()]
    if problemas:
        lineas.append(RELEER_BLOQUE)
    for p in problemas:
        renglon = f", renglon {p.renglon}" if p.renglon else ""
        lineas.append(f"- Previous attempt, {p.tipo} ({p.severidad}){renglon}: {p.detalle}")
    return "\n".join([TITULO_CAPA_6, *lineas]) if lineas else ""
