"""Structure analyzer (design.md section 3.2, task 1.7).

One Gemini call with response_schema over a sample of the document (first pages or sheet, one
from the middle and the last), plus cheap signals from the parser output. Returns the
PerfilEstructura and the structural fingerprint (huella) used to recognize a known format.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import unicodedata
from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, get_args

from google.genai import types
from pydantic import ValidationError

from services.extraccion.config import generate_with_fallback, get_next_client
from services.extraccion.gemini_errors import GeminiTruncationError, handle_gemini_errors

from .modelo_ia import MODELO_PRINCIPAL, MODELO_RESPALDO, config_json
from .modelos import Adjudicacion, ClaseDocumento, Hojas, Layout, MarcaEn, PerfilEstructura, Precio5
from .postproceso import _precio_en_centavos, claves_parecidas, nombre_de_columna_5

if TYPE_CHECKING:
    from services.extraccion.parsers import Fragmento

logger = logging.getLogger(__name__)

# Design 9: the analysis is one extra call per new format. 24k chars (~6k input tokens) is
# well under one extraction chunk (_CHUNK_THRESHOLD = 40k chars in robot_comparativas) and
# still fits the headers, a few full rows and the closing pages of a long comparativa.
MAX_CARACTERES_MUESTRA = 24_000
# Half goes to the opening fragments (headers, provider list); a quarter each to the middle
# and the last fragment (header repetition, split tables, totals or notes at the end).
_CARACTERES_INICIO = MAX_CARACTERES_MUESTRA // 2
_CARACTERES_MEDIO = MAX_CARACTERES_MUESTRA // 4
_CARACTERES_FINAL = MAX_CARACTERES_MUESTRA // 4
_OMITIDO = "\n[...]\n"


class AnalisisEstructuraError(Exception):
    """The analyzer could not produce a valid PerfilEstructura (no profile is made up)."""


@dataclass(frozen=True)
class Muestra:
    """One sampled fragment: its position in the document, provenance and (maybe cut) text."""

    indice: int
    etiqueta: str
    texto: str


@dataclass(frozen=True)
class SenalesParser:
    """Deterministic hints from the parsed fragments (design 3.2)."""

    columnas_por_tabla: dict[int, int]      # column count -> number of tables with it
    encabezado_repetido: bool               # the same header row opens two or more tables
    fragmentos_sin_tabla: list[str]         # provenance labels
    columna_de_marca: bool = False          # a table header cell names Marca/Laboratorio/Observaciones;
                                            # the post-process's only brand decision (task 1.29)
    adjudicaciones: tuple[Adjudicacion, ...] = ()  # adjudication block rows of every sheet (task 1.31)
    precios_5: tuple[Precio5, ...] = ()   # cells of the providers' 5% columns of every sheet (task 2.0e)


@dataclass(frozen=True)
class ResultadoAnalisis:
    perfil: PerfilEstructura
    huella: str | None   # None: the document has no header row (huella_estructural, odd 3.5b S2)
    senales: SenalesParser


# ---------------------------------------------------------------------------
# Sample
# ---------------------------------------------------------------------------


def _etiqueta(fragmento: Fragmento) -> str:
    if fragmento.paginas is not None:
        desde, hasta = fragmento.paginas
        return f"page {desde}" if desde == hasta else f"pages {desde}-{hasta}"
    if fragmento.hoja is not None:
        return f"sheet '{fragmento.hoja}'"
    return "whole document"


_CELDA_SEPARADOR = re.compile(r"^(:?)-+(:?)$")


def _compactar_linea(linea: str) -> str:
    """'|  a     |   b |' -> '| a | b |' and '|:----|-----:|' -> '|:---|---:|'.

    Only the padding around each cell goes; the cell text itself is kept as written."""
    celdas = [celda.strip() for celda in linea.strip()[1:-1].split("|")]
    separadores = [_CELDA_SEPARADOR.match(c) for c in celdas]
    if all(separadores):
        return "|" + "|".join(f"{m.group(1)}---{m.group(2)}" for m in separadores) + "|"
    return "|" + "|".join(f" {c} " if c else " " for c in celdas) + "|"


def _compactar_tablas(texto: str) -> str:
    """Drop the space padding of markdown table cells (pandas pads every cell to the widest
    one of its column, so a wide sheet is mostly spaces). Other lines are left as they are."""
    lineas = []
    for linea in texto.splitlines(keepends=True):
        contenido = linea.rstrip("\r\n")
        limpia = contenido.strip()
        es_fila = len(limpia) > 1 and limpia.startswith("|") and limpia.endswith("|")
        lineas.append(_compactar_linea(contenido) + linea[len(contenido):] if es_fila else linea)
    return "".join(lineas)


def _recortar(texto: str, limite: int) -> str:
    """Cut texto to limite chars keeping its start and its end."""
    if len(texto) <= limite:
        return texto
    conservar = limite - len(_OMITIDO)
    cabeza = conservar // 2
    return texto[:cabeza] + _OMITIDO + texto[len(texto) - (conservar - cabeza):]


def seleccionar_muestra(fragmentos: list[Fragmento]) -> list[Muestra]:
    """First fragments up to half the budget, then the middle and the last one, in order.

    Table padding is dropped before measuring and cutting (_compactar_tablas)."""
    if not fragmentos:
        raise AnalisisEstructuraError("documento sin fragmentos: no hay nada que analizar")
    textos = [_compactar_tablas(f.texto) for f in fragmentos]
    if len(fragmentos) == 1:
        return [Muestra(0, _etiqueta(fragmentos[0]), _recortar(textos[0], MAX_CARACTERES_MUESTRA))]

    elegidos: dict[int, str] = {0: _recortar(textos[0], _CARACTERES_INICIO)}
    usados = len(elegidos[0])
    for indice in range(1, len(fragmentos)):
        texto = textos[indice]
        if usados + len(texto) > _CARACTERES_INICIO:
            break
        elegidos[indice] = texto
        usados += len(texto)
    for indice, limite in ((len(fragmentos) // 2, _CARACTERES_MEDIO), (len(fragmentos) - 1, _CARACTERES_FINAL)):
        if indice not in elegidos:
            elegidos[indice] = _recortar(textos[indice], limite)
    return [Muestra(i, _etiqueta(fragmentos[i]), elegidos[i]) for i in sorted(elegidos)]


# ---------------------------------------------------------------------------
# Markdown tables and parser signals
# ---------------------------------------------------------------------------

_SEPARADOR = re.compile(r"^:?-+:?$")


def _celdas(linea: str) -> list[str]:
    return [celda.strip() for celda in linea.strip()[1:-1].split("|")]


def _encabezados_de_tablas(texto: str) -> list[list[str]]:
    """First row of every markdown pipe table in texto (consecutive '|...|' lines)."""
    encabezados, en_tabla = [], False
    for linea in texto.splitlines():
        es_fila = linea.strip().startswith("|") and linea.strip().endswith("|") and len(linea.strip()) > 1
        if es_fila and not en_tabla:
            celdas = _celdas(linea)
            if not all(_SEPARADOR.match(c.replace(" ", "")) for c in celdas):
                encabezados.append(celdas)
        en_tabla = es_fila
    return encabezados


def _normalizar(texto: str) -> str:
    """Lowercase, no accents, no digits; any other non-letter run becomes one space."""
    sin_acentos = "".join(
        c for c in unicodedata.normalize("NFKD", texto.lower()) if not unicodedata.combining(c)
    )
    return " ".join(re.sub(r"[^a-z]+", " ", sin_acentos).split())


# Header names of a brand column (task 1.21, spec "Normalizaciones del post-proceso").
_NOMBRES_DE_MARCA = frozenset({"marca", "marcas", "laboratorio", "laboratorios", "observacion", "observaciones"})
_ROTULO_CON_VALOR = re.compile(r":\s*\S")


def _nombra_columna_de_marca(celda: str) -> bool:
    """'MARCA', 'Laboratorio', 'Marca ofrecida', 'IDENTIFICACION DE MARCA Y/O MODELO': a short cell
    (up to 12 words) with a brand column name, not after "sin". 'Observaciones : X' is a label with
    its value, not a header (decision 1.16)."""
    palabras = _normalizar(celda).split()
    if not palabras or len(palabras) > 12 or _ROTULO_CON_VALOR.search(celda):
        return False
    return any(
        palabra in _NOMBRES_DE_MARCA and (i == 0 or palabras[i - 1] != "sin")
        for i, palabra in enumerate(palabras)
    )


def _hay_encabezado_de_marca(texto: str) -> bool:
    """A header row of a markdown table (any row that looks like one, _es_encabezado: a spreadsheet
    is parsed with header=None, so its table opens with the column numbers) has a cell naming a
    brand column. In a row with a single filled cell the cell has to start with the brand word
    ('LABORATORIOS RICHET' over its products, ANAULA): a sentence that only mentions it is the rest
    of a description continued from the previous page ('-SE PREADJUDICA MARCA X', PlanillaPreAdj
    once task 1.19 rebuilt its rows)."""
    for linea in texto.splitlines():
        limpia = linea.strip()
        if len(limpia) > 1 and limpia.startswith("|") and limpia.endswith("|"):
            celdas = _celdas(limpia)
            llenas = [c for c in celdas if c]
            if len(llenas) == 1:
                palabras = _normalizar(llenas[0]).split()
                if not palabras or palabras[0] not in _NOMBRES_DE_MARCA:
                    continue
            if _es_encabezado(celdas) and any(_nombra_columna_de_marca(c) for c in celdas):
                return True
    return False


# Adjudication block (task 1.31): PROVEEDOR | MARCA | PRECIO UNITARIO in adjacent header cells.
_ROTULOS_DE_ADJUDICADO = frozenset({"proveedor", "proveedor adjudicado", "adjudicatario", "adjudicado"})
_ROTULOS_DE_MARCA = frozenset({"marca", "marcas", "laboratorio"})


def _filas_de_tablas(texto: str) -> list[list[list[str]]]:
    """Every markdown pipe table in texto as its rows of cells, separator rows left out."""
    tablas: list[list[list[str]]] = []
    en_tabla = False
    for linea in texto.splitlines():
        limpia = linea.strip()
        es_fila = len(limpia) > 1 and limpia.startswith("|") and limpia.endswith("|")
        if es_fila:
            if not en_tabla:
                tablas.append([])
            celdas = _celdas(limpia)
            if not all(_SEPARADOR.match(c.replace(" ", "")) for c in celdas):
                tablas[-1].append(celdas)
        en_tabla = es_fila
    return tablas


def _columna_de_adjudicado(celdas: list[str]) -> int | None:
    """Position of the PROVEEDOR cell of a PROVEEDOR | MARCA | PRECIO UNITARIO header, if any."""
    for j in range(len(celdas) - 2):
        precio = _normalizar(celdas[j + 2]).split()
        if (_normalizar(celdas[j]) in _ROTULOS_DE_ADJUDICADO and _normalizar(celdas[j + 1]) in _ROTULOS_DE_MARCA
                and "precio" in precio and any(p.startswith("unit") for p in precio)):
            return j
    return None


def _renglon_de_fila(celdas: list[str]) -> str | None:
    """The renglon of a data row: its first filled cell, when it is a short code with a digit."""
    from .extractor import normalizar_renglon  # noqa: PLC0415 - extractor loads this package's heavy modules

    primera = next((c for c in celdas if c), "")
    if not primera or len(primera) > 10 or not any(ch.isdigit() for ch in primera):
        return None
    return normalizar_renglon(primera)


def _bloque_de_una_tabla(filas: list[list[str]], hoja: str) -> list[Adjudicacion]:
    from .extractor import _clave_proveedor  # noqa: PLC0415 - extractor loads this package's heavy modules

    for h, encabezado in enumerate(filas):
        j = _columna_de_adjudicado(encabezado)
        if j is None:
            continue
        # Provider columns: the filled header cells before the block.
        columnas = {k: _clave_proveedor(encabezado[k]) for k in range(j) if encabezado[k]}
        filas_del_bloque: list[Adjudicacion] = []
        nombradas: set[int] = set()
        con_columna = 0
        for celdas in filas[h + 1:]:
            if len(celdas) != len(encabezado) or _columna_de_adjudicado(celdas) is not None:
                continue
            proveedor, marca, precio = celdas[j], celdas[j + 1], celdas[j + 2]
            renglon = _renglon_de_fila(celdas[:j])
            centavos = _precio_en_centavos(precio) if precio else None
            if not proveedor or renglon is None or centavos is None or centavos <= 0:
                continue
            clave = _clave_proveedor(proveedor)
            propias = {k for k, otra in columnas.items() if otra and (otra == clave or claves_parecidas(otra, clave))}
            if propias:
                con_columna += 1
                nombradas |= propias
            filas_del_bloque.append(Adjudicacion(
                hoja=hoja, renglon=renglon, proveedor=proveedor, marca=marca, precio=f"{Decimal(centavos) / 100:.2f}",
            ))
        renglones = [a.renglon for a in filas_del_bloque]
        # One row per renglon, after at least two provider columns its awarded providers name
        # (most rows): otherwise Proveedor | Marca | Precio are the comparativa itself (one row per
        # offer, a pre-adjudication sheet).
        if (filas_del_bloque and len(set(renglones)) == len(renglones) and len(nombradas) >= 2
                and con_columna * 2 >= len(filas_del_bloque)):
            return filas_del_bloque
        return []
    return []


def bloque_de_adjudicacion(fragmento: Fragmento) -> list[Adjudicacion]:
    """Rows of the adjudication block of a sheet (task 1.31): a header row with adjacent
    PROVEEDOR | MARCA | PRECIO UNITARIO cells after the provider columns, then one row per renglon
    with the awarded provider (named as one of those columns, maybe written differently), its brand
    and its unit price. Only spreadsheets (Fragmento.hoja); empty when there is no such block."""
    if fragmento.hoja is None:
        return []
    adjudicaciones: list[Adjudicacion] = []
    for filas in _filas_de_tablas(fragmento.texto):
        adjudicaciones += _bloque_de_una_tabla(filas, fragmento.hoja)
    renglones = Counter(a.renglon for a in adjudicaciones)
    return [a for a in adjudicaciones if renglones[a.renglon] == 1]


# 5% columns (compre santafesino, task 2.0e): an ALT row of the renglon above ("ALT 1", "ALT2").
_FILA_ALT = re.compile(r"ALT\s*\d*", re.IGNORECASE)


def _columnas_5(celdas: list[str]) -> dict[int, int]:
    """5% column -> its provider's column, in a header row: a cell titled "<PROVEEDOR> 5%" (naming the
    provider of the column before it, maybe written differently) or "5% ..." (a generic title), right
    after a filled provider cell that is not itself a 5% column."""
    from .extractor import _clave_proveedor  # noqa: PLC0415 - extractor loads this package's heavy modules

    if not _es_encabezado(celdas):
        return {}
    columnas: dict[int, int] = {}
    for k in range(1, len(celdas)):
        nombre, anterior = nombre_de_columna_5(celdas[k]), celdas[k - 1]
        if nombre is None or not anterior or nombre_de_columna_5(anterior) is not None:
            continue
        clave = _clave_proveedor(anterior)
        if not nombre or nombre == clave or claves_parecidas(nombre, clave):
            columnas[k] = k - 1
    return columnas


def _precios_5_de_una_tabla(filas: list[list[str]], hoja: str) -> list[Precio5]:
    precios: list[Precio5] = []
    columnas: dict[int, int] = {}
    encabezado: list[str] = []
    renglon: str | None = None
    for celdas in filas:
        nuevas = _columnas_5(celdas)
        if nuevas:
            columnas, encabezado, renglon = nuevas, celdas, None
            continue
        if not columnas or len(celdas) != len(encabezado):
            continue
        izquierda = celdas[:min(columnas.values())]
        alt = bool(_FILA_ALT.fullmatch(next((c for c in izquierda if c), "")))
        if not alt:
            renglon = _renglon_de_fila(izquierda)
        if renglon is None:
            continue
        for k, base in columnas.items():
            centavos = _precio_en_centavos(celdas[k]) if celdas[k] else None
            if centavos is not None and centavos > 0:
                precios.append(Precio5(hoja=hoja, renglon=renglon, proveedor=encabezado[base],
                                       precio=f"{Decimal(centavos) / 100:.2f}", alt=alt))
    return precios


def precios_de_columnas_5(fragmento: Fragmento) -> list[Precio5]:
    """Cells of the providers' 5% columns of a sheet (compre santafesino, task 2.0e): a header row with
    a "<PROVEEDOR> 5%" or generic "5% ..." cell right after a provider column (_columnas_5), then one
    price per data row (renglon = first filled cell with a digit, as the adjudication block; an ALT row
    belongs to the renglon above and is marked alt). The price is the cell as shown (the cached value of
    the formula), half-up to 2 decimals: never the base x 1.05 (34-26 AB31). Only spreadsheets
    (Fragmento.hoja); empty when the sheet has no 5% column."""
    if fragmento.hoja is None:
        return []
    return [p for filas in _filas_de_tablas(fragmento.texto) for p in _precios_5_de_una_tabla(filas, fragmento.hoja)]


# ---------------------------------------------------------------------------
# Column -> provider map (task 2.2d)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CeldaDeProveedor:
    """One provider cell of a data row in a pipe table whose header names the providers (task 2.2d)."""

    region: int                     # header row the cell hangs from (a new header starts a new region)
    columna: int                    # cell position in the row
    dueno: str                      # provider of the column; a 5% column named by no provider: its base's
    texto: str                      # the cell as written, "" when empty
    propietarios: tuple[str, ...]   # providers whose offer may carry it: the column's and, for a 5% pair, both
    cinco: bool = False             # a 5% column (_columnas_5)
    por_bandas: bool = False        # its table was rebuilt by bands by the parser (task 2.2f T4)

    @property
    def precio(self) -> str:
        """The text the cell's price is read from: in a table rebuilt by bands the cell's first word
        ("1.040,7300 GENOZYM LAB: ..." -> "1.040,7300", a lone "$" before it skipped), else the whole
        cell (task 2.2f T4, S9)."""
        if not self.por_bandas:
            return self.texto
        inicio = _PRECIO_INICIAL.match(self.texto)
        return inicio.group(1) if inicio else ""


_PRECIO_INICIAL = re.compile(r"\s*(?:\$\s*)?(\S+)")


def _columnas_de_proveedores(celdas: list[str], proveedores: list[str]) -> tuple[int, dict[int, str], dict[int, tuple[str, ...]]]:
    """(providers the header row names, column -> owner, column -> providers whose cell it is).

    A provider names the columns whose header has its key (extractor._clave_proveedor), else the
    non-5% columns with a similar key (claves_parecidas) no other provider names exactly; a column two
    providers name, and a provider naming 2+ non-5% columns (ambiguous), are left out. A named column
    also takes the empty header cells after it (a merged cell over the provider's brand and price, 05
    2026). A 5% column (_columnas_5) belongs with its base column: an offer of either provider may carry
    either price (CO-12, task 2.0e)."""
    from .extractor import _clave_proveedor  # noqa: PLC0415 - extractor loads this package's heavy modules

    claves = {}
    for nombre in proveedores:
        clave = _clave_proveedor(nombre)
        if clave and nombre not in claves:
            claves[nombre] = clave
    de_columna = {k: _clave_proveedor(c) for k, c in enumerate(celdas) if c}
    cinco = _columnas_5(celdas)
    exactas = {nombre: [k for k, otra in de_columna.items() if otra == clave] for nombre, clave in claves.items()}
    tomadas = {k for columnas in exactas.values() for k in columnas}
    directas: dict[str, list[int]] = {}
    for nombre, clave in claves.items():
        directas[nombre] = exactas[nombre] or [
            k for k, otra in de_columna.items()
            if k not in cinco and k not in tomadas and claves_parecidas(otra, clave)
        ]
    veces = Counter(k for columnas in directas.values() for k in columnas)
    directas = {nombre: [k for k in columnas if veces[k] == 1] for nombre, columnas in directas.items()}
    nombrados = sum(1 for columnas in directas.values() if columnas)

    duenos: dict[int, str] = {}
    for nombre, columnas in directas.items():
        if columnas and sum(1 for k in columnas if k not in cinco) < 2:
            for k in columnas:
                duenos[k] = nombre
                siguiente = k + 1
                while siguiente < len(celdas) and not celdas[siguiente]:
                    duenos[siguiente] = nombre
                    siguiente += 1
    for k, base in cinco.items():
        if k not in duenos and base in duenos:
            duenos[k] = duenos[base]
    pareja = {**{k: base for k, base in cinco.items()}, **{base: k for k, base in cinco.items()}}
    propietarios: dict[int, list[str]] = {k: [] for k in duenos}
    for k, nombre in duenos.items():
        for columna in (k, pareja.get(k)):
            if columna in propietarios and nombre not in propietarios[columna]:
                propietarios[columna].append(nombre)
    return nombrados, duenos, {k: tuple(nombres) for k, nombres in propietarios.items()}


# Header of the renglon column: "R", "R.", "Nº", "ITEM", "RENGLON" (normalized by _normalizar).
_ROTULOS_DE_RENGLON = frozenset({"r", "reng", "renglon", "renglones", "item", "items", "n", "no", "nro", "numero"})


def _columna_de_renglon(encabezado: list[str], hasta: int) -> int | None:
    """The header cell left of hasta titled as the renglon column, if any."""
    return next((k for k in range(hasta) if _normalizar(encabezado[k]) in _ROTULOS_DE_RENGLON), None)


def _hay_precio(filas: list[tuple[str, list[str]]], k: int) -> bool:
    for _, celdas in filas:
        centavos = _precio_en_centavos(celdas[k].replace("*", "")) if celdas[k].strip() else None
        if centavos is not None and centavos > 0:
            return True
    return False


def _nombres_corridos(encabezado: list[str], duenos: dict[int, str], cinco: set[int],
                      filas: list[tuple[str, list[str]]]) -> dict[int, int]:
    """Price columns whose provider's name cell sits one column right of them (c10150, task 2.2d T4):
    column k-1 -> k when k is a named non-5% column, k-1 an empty header cell another provider's merged
    name covers, k-1 holds a price in the region's data rows, none of k's provider's columns does, and
    the covering provider has another price column. Columns already named are never moved (FARMACIA,
    34-26, 066 MED name every column)."""
    movidas: dict[int, int] = {}
    for k, nombre in duenos.items():
        izquierda = k - 1
        if (not encabezado[k] or k in cinco or izquierda in cinco or izquierda not in duenos
                or encabezado[izquierda] or duenos[izquierda] == nombre):
            continue
        anterior = duenos[izquierda]
        propias = [j for j, otro in duenos.items() if otro == nombre]
        otras = [j for j, otro in duenos.items() if otro == anterior and j != izquierda]
        if (_hay_precio(filas, izquierda) and not any(_hay_precio(filas, j) for j in propias)
                and any(_hay_precio(filas, j) for j in otras)):
            movidas[izquierda] = k
    return movidas


def _celdas_por_posicion(texto: str, posiciones: Sequence[tuple[int, ...]]) -> dict[str, list[CeldaDeProveedor]]:
    """Normalized renglon -> the provider cells of its rows in a sheet without provider names (task 2.2f
    T13): provider i ("Proveedor i+1", as the extractor names a blank list entry) owns the columns of
    posiciones[i] (its price and total). Data rows: every pipe-table row wide enough; the renglon is the
    first filled cell left of the first provider column (_renglon_de_fila), an ALT row belongs to the
    renglon above."""
    from .extractor import _nombre_de_proveedor  # noqa: PLC0415 - extractor loads this package's heavy modules

    nombres = [_nombre_de_proveedor("", i) for i in range(len(posiciones))]
    primera = min(min(columnas) for columnas in posiciones)
    ultima = max(max(columnas) for columnas in posiciones)
    mapa: dict[str, list[CeldaDeProveedor]] = {}
    for filas in _filas_de_tablas(texto):
        renglon: str | None = None
        for celdas in filas:
            if len(celdas) <= ultima:
                continue
            izquierda = celdas[:primera]
            if not _FILA_ALT.fullmatch(next((c for c in izquierda if c), "")):
                renglon = _renglon_de_fila(izquierda)
            if renglon is None:
                continue
            mapa.setdefault(renglon, []).extend(
                CeldaDeProveedor(region=0, columna=k, dueno=nombre, texto=celdas[k], propietarios=(nombre,))
                for nombre, columnas in zip(nombres, posiciones)
                for k in columnas
            )
    return mapa


def celdas_de_proveedores(
    texto: str, proveedores: list[str], encabezados_por_bandas: Collection[str] = (),
    columnas_por_posicion: Sequence[tuple[int, ...]] = (),
) -> dict[str, list[CeldaDeProveedor]]:
    """Normalized renglon -> the provider cells of its rows (task 2.2d), in reading order.

    Header row: a row of a pipe table (any table of texto: a block's header may live in its contexto)
    that looks like a header (_es_encabezado) and names 2+ of the providers (_columnas_de_proveedores);
    numbering rows above it are not headers. Each header row starts a new region, also in a later
    table. Data rows: as many cells as the header; the renglon is the cell under the header's renglon
    column ("R", "ITEM", "Nº": 066 MED has a row counter before it), else the first filled cell left of
    the first provider column (_renglon_de_fila); an ALT row belongs to the renglon above, as the 5%
    columns' reading (_precios_5_de_una_tabla). Empty when no header row names the providers.

    A price column right before a provider's name cell goes to that provider when the region's data
    rows say so (_nombres_corridos: c10150's DROG NUEVA ERA, task 2.2d T4).

    The cells of a region whose header row is one of encabezados_por_bandas (the tables the parser
    rebuilt by bands, Bloque.encabezados_por_bandas) are marked por_bandas: their price is the cell's
    first word (CeldaDeProveedor.precio, task 2.2f T4); every other cell's price is the whole cell.

    A sheet whose 2+ providers are all unnamed has no header to name them: with columnas_por_posicion
    (Bloque.columnas_por_posicion, one entry per provider of the list) the map comes from those column
    positions instead (_celdas_por_posicion, task 2.2f T13)."""
    if (columnas_por_posicion and len(proveedores) >= 2 and len(columnas_por_posicion) == len(proveedores)
            and not any(nombre.strip() for nombre in proveedores)):
        return _celdas_por_posicion(texto, columnas_por_posicion)
    rearmados = {tuple(_celdas(linea)) for linea in encabezados_por_bandas if linea.strip()}
    regiones: list[tuple[list[str], dict[int, str], dict[int, tuple[str, ...]], set[int],
                         list[tuple[str, list[str]]]]] = []
    ancho, primera = 0, 0
    columna_renglon: int | None = None
    duenos: dict[int, str] = {}
    renglon: str | None = None
    for filas in _filas_de_tablas(texto):
        for celdas in filas:
            if _es_encabezado(celdas):
                nombrados, nuevos, de_quien = _columnas_de_proveedores(celdas, proveedores)
                if nombrados >= 2:
                    ancho, renglon, duenos = len(celdas), None, nuevos
                    regiones.append((celdas, nuevos, de_quien, set(_columnas_5(celdas)), []))
                    primera = min(duenos) if duenos else len(celdas)
                    columna_renglon = _columna_de_renglon(celdas, primera)
                    continue
            if not duenos or len(celdas) != ancho:
                continue
            izquierda = celdas[:primera]
            if not _FILA_ALT.fullmatch(next((c for c in izquierda if c), "")):
                renglon = _renglon_de_fila(izquierda if columna_renglon is None else [celdas[columna_renglon]])
            if renglon is not None:
                regiones[-1][4].append((renglon, celdas))

    mapa: dict[str, list[CeldaDeProveedor]] = {}
    for region, (encabezado, duenos, propietarios, cinco, filas) in enumerate(regiones):
        por_bandas = tuple(encabezado) in rearmados
        duenos, propietarios = dict(duenos), dict(propietarios)
        for columna, nombrada in _nombres_corridos(encabezado, duenos, cinco, filas).items():
            duenos[columna], propietarios[columna] = duenos[nombrada], (duenos[nombrada],)
        for renglon, celdas in filas:
            mapa.setdefault(renglon, []).extend(
                CeldaDeProveedor(region=region, columna=k, dueno=duenos[k], texto=celdas[k],
                                 propietarios=propietarios[k], cinco=k in cinco, por_bandas=por_bandas)
                for k in sorted(duenos)
            )
    return mapa


def mapa_de_columnas(
    texto: str, proveedores: list[str], encabezados_por_bandas: Collection[str] = (),
    columnas_por_posicion: Sequence[tuple[int, ...]] = (),
) -> dict[str, dict[str, list[str]]]:
    """Normalized renglon -> provider (as named in proveedores) -> the price texts of its cells in the
    renglon's rows (celdas_de_proveedores, CeldaDeProveedor.precio: the whole cell, or its first word in a
    table rebuilt by bands): its own column and, with a 5% pair, both cells. Empty when no header row of
    texto names the providers (task 2.2d)."""
    mapa: dict[str, dict[str, list[str]]] = {}
    for renglon, celdas in celdas_de_proveedores(texto, proveedores, encabezados_por_bandas,
                                                 columnas_por_posicion).items():
        del_renglon = mapa.setdefault(renglon, {})
        for celda in celdas:
            for nombre in celda.propietarios:
                del_renglon.setdefault(nombre, []).append(celda.precio)
    return mapa


# ---------------------------------------------------------------------------
# Providers named under per-page generic labels (task 2.2f T12)
# ---------------------------------------------------------------------------

# "OFERENTE Nº 7", "OFERENTE N°1", "Oferta 3", "PROVEEDOR Nro. 2": a whole cell.
_ROTULO_DE_OFERENTE = re.compile(r"(?:oferente|oferta|proveedor)\s*(?:n\s*[º°o]?\.?|nro\.?|#)?\s*\d+", re.IGNORECASE)


def _es_rotulo_de_oferente(celda: str) -> bool:
    return bool(_ROTULO_DE_OFERENTE.fullmatch(celda.strip()))


def _nombres_bajo_rotulos(rotulos: list[str], debajo: list[str]) -> list[str]:
    """The names a row of generic labels gives: the cells right below the labels, when the row below
    holds nothing else (a row of column titles, 'R | CANT | ... | MARCA', is not a row of names)."""
    if len(debajo) != len(rotulos):
        return []
    columnas = {k for k, celda in enumerate(rotulos) if _es_rotulo_de_oferente(celda)}
    if not columnas or any(celda and k not in columnas for k, celda in enumerate(debajo)):
        return []
    nombres = []
    for k in sorted(columnas):
        nombre = debajo[k]
        if (nombre and any(ch.isalpha() for ch in nombre) and not _es_rotulo_de_oferente(nombre)
                and not _nombra_columna_de_marca(nombre)):
            nombres.append(nombre)
    return nombres


def proveedores_de_rotulos(fragmentos: list[Fragmento]) -> list[str]:
    """Provider names written under generic labels ("OFERENTE Nº 7" over "ERCO SRL") in the pipe tables of
    every fragment, in document order, each name once (as first written)."""
    nombres: list[str] = []
    for fragmento in fragmentos:
        for filas in _filas_de_tablas(fragmento.texto):
            for rotulos, debajo in zip(filas, filas[1:]):
                for nombre in _nombres_bajo_rotulos(rotulos, debajo):
                    if nombre not in nombres:
                        nombres.append(nombre)
    return nombres


def completar_proveedores(perfil: PerfilEstructura, fragmentos: list[Fragmento]) -> PerfilEstructura:
    """The profile with the providers named under generic labels in the whole document added after the
    analyzer's own names (task 2.2f T12, S28: the analyzer reads only a sample, so a document with 1-2
    bidders per group of pages, Faltas Ocasa, got 5 of its 18). A name is added only when no listed
    provider has its key or a similar one (claves_parecidas), and only when at least one labelled name is
    already listed (the labels are this document's provider headers; an empty list, the open provider
    mode, stays empty). The analyzer's names keep their positions ("p" indexes the list)."""
    from .extractor import _clave_proveedor  # noqa: PLC0415 - extractor loads this package's heavy modules

    claves = [c for c in (_clave_proveedor(p) for p in perfil.proveedores) if c]

    def listado(clave: str) -> bool:
        return any(clave == otra or claves_parecidas(clave, otra) for otra in claves)

    rotulados = [(nombre, _clave_proveedor(nombre)) for nombre in proveedores_de_rotulos(fragmentos)]
    rotulados = [(nombre, clave) for nombre, clave in rotulados if clave]
    if not any(listado(clave) for _, clave in rotulados):
        return perfil
    nuevos: list[str] = []
    for nombre, clave in rotulados:
        if not listado(clave):
            nuevos.append(nombre)
            claves.append(clave)
    if not nuevos:
        return perfil
    logger.info("Proveedores de los rótulos de oferente sumados a la lista del análisis: %s", nuevos)
    return perfil.model_copy(update={"proveedores": [*perfil.proveedores, *nuevos]})


def calcular_senales(fragmentos: list[Fragmento]) -> SenalesParser:
    """Signals over all fragments (cheap: no model involved)."""
    columnas: Counter[int] = Counter()
    vistos: Counter[tuple[str, ...]] = Counter()
    sin_tabla = []
    columna_de_marca = any(_hay_encabezado_de_marca(f.texto) for f in fragmentos)
    for fragmento in fragmentos:
        encabezados = _encabezados_de_tablas(fragmento.texto)
        if not encabezados:
            sin_tabla.append(_etiqueta(fragmento))
        for encabezado in encabezados:
            columnas[len(encabezado)] += 1
            clave = tuple(_normalizar(c) for c in encabezado)
            if any(clave):
                vistos[clave] += 1
    return SenalesParser(
        columnas_por_tabla=dict(columnas),
        encabezado_repetido=any(veces > 1 for veces in vistos.values()),
        fragmentos_sin_tabla=sin_tabla,
        columna_de_marca=columna_de_marca,
        adjudicaciones=tuple(a for fragmento in fragmentos for a in bloque_de_adjudicacion(fragmento)),
        precios_5=tuple(p for fragmento in fragmentos for p in precios_de_columnas_5(fragmento)),
    )


# ---------------------------------------------------------------------------
# Structural fingerprint
# ---------------------------------------------------------------------------


def _es_encabezado(celdas: list[str]) -> bool:
    """A table's first row counts as a header when fewer than half of its non-empty cells
    have digits: a table continued from the previous page opens with a data row (renglon,
    quantity, prices), whose description would make the fingerprint vary per document."""
    llenas = [c for c in celdas if c]
    con_digitos = sum(1 for c in llenas if any(ch.isdigit() for ch in c))
    return bool(llenas) and con_digitos * 2 < len(llenas)


# Words of a column title in these documents (normalized by _normalizar: no accents, no digits). They only
# find the header row (odd comparativas-3-5b-huella S6): once found, every word of its cells goes into the
# huella, so two templates that differ in a column outside this list ('Monodroga', 'Lote') do not collide.
_PALABRAS_DE_TITULO = frozenset("""
r reng renglon renglones item items n no nro numero orden alter alternat alternativa
cant cantidad cantidades adj unid unidad unidades medida
descripcion detalle articulo producto productos insumo insumos nombre generico comercial forma farmaceutica
presentacion presentaciones codigo
precio precios p u pu unit unitario unitarios total totales importe subtotal sub costo valor iva menor minimo
marca marcas laboratorio laboratorios observacion observaciones comentario comentarios embalaje identificacion modelo
proveedor proveedores oferente oferentes razon social adjudicado adjudicatario entrega plazo
monodroga droga drogas principio activo concentracion vencimiento lote lotes bonificacion descuento
oferta ofertas ofertado ofertada ofrecido ofrecida solicitado solicitada cotizacion cotizado cotizada
origen envase envases certificado
""".split())
# Words that do not count either way ('Marca / detalle del Excel', 'Producto según PDF'). 's' and 'c' are
# not here: 'Precio s/IVA' and 'Precio c/IVA' are different columns.
_PALABRAS_VACIAS = frozenset("de del al la las el los y o a en con por para sin segun".split())
# 'N°' normalizes to 'n', 'Nº' to 'no', 'N.º' to 'n o': the same column title, one word.
_FORMAS_DE_NUMERO = frozenset({"n", "no", "nro", "nros"})
# What a provider's name carries besides the name itself: 'S.A.', 'S.R.L.' (normalized letter by letter),
# 'DROGUERIA X', 'LABORATORIO X'. A header cell naming the provider with or without them is the provider.
_SUFIJOS_SOCIETARIOS = frozenset("sa srl sas saic sacif saci sh sc ltda cia s r l c i f h".split())
_RUBROS_DE_PROVEEDOR = frozenset(
    "drogueria droguerias drog laboratorio laboratorios lab labs distribuidora distribuidor farmacia".split())


def _palabras(texto: str) -> list[str]:
    """The words of a cell or line as the huella keeps them: normalized, stop words out, N°/Nº/No/Nro as 'n'."""
    return ["n" if p in _FORMAS_DE_NUMERO else p for p in _normalizar(texto).split() if p not in _PALABRAS_VACIAS]


def _es_titulo(palabras: list[str]) -> bool:
    """At least half of the words are column-title words."""
    return bool(palabras) and sum(p in _PALABRAS_DE_TITULO for p in palabras) * 2 >= len(palabras)


@dataclass(frozen=True)
class _Proveedor:
    palabras: frozenset[str]
    clave: tuple[str, ...]


def _proveedores_de_huella(perfil: PerfilEstructura) -> list[_Proveedor]:
    """The profile's providers by the words that identify them: the name without its legal suffix and its
    'DROGUERIA'/'LABORATORIO' (kept when the rest is only title words: 'DROGUERIA PRECIO'). A name made only of
    title words ('TOTAL') cannot be told from a column title and is left out."""
    return [p for p in (_proveedor_de_huella(nombre) for nombre in perfil.proveedores) if p is not None]


def _proveedor_de_huella(nombre: str) -> _Proveedor | None:
    """One provider of _proveedores_de_huella, or None when its name is only title words."""
    palabras = _palabras(nombre)
    clave = [p for p in palabras if p not in _SUFIJOS_SOCIETARIOS and p not in _RUBROS_DE_PROVEEDOR]
    if not clave or all(p in _PALABRAS_DE_TITULO for p in clave):
        clave = [p for p in palabras if p not in _SUFIJOS_SOCIETARIOS]
    if clave and not all(p in _PALABRAS_DE_TITULO for p in clave):
        return _Proveedor(frozenset(palabras), tuple(clave))
    return None


def _nombra_proveedor(palabras: list[str], proveedores: list[_Proveedor]) -> _Proveedor | None:
    """The provider a header cell names, also partially: 'DROGUERIA PRECIO S.A.' or 'LABORATORIO ELEA' for
    'DROGUERIA PRECIO' or 'ELEA', 'DROGUERIA AFEX' for 'DROGUERIA AFEX FARMACEUTICA S.R.L.', 'FARMACÉUT ICA' cut
    by the PDF reader for 'FARMACEUTICA'."""
    propias = [p for p in palabras if p not in _SUFIJOS_SOCIETARIOS and p not in _RUBROS_DE_PROVEEDOR]
    distintiva = bool(propias) and not all(p in _PALABRAS_DE_TITULO for p in propias)
    for proveedor in proveedores:
        if (set(proveedor.clave) <= set(palabras)
                or (distintiva and set(propias) <= proveedor.palabras)
                or (distintiva and "".join(propias) == "".join(proveedor.clave))):
            return proveedor
    return None


@dataclass(frozen=True)
class _Celda:
    palabras: tuple[str, ...]
    titulo: bool    # a column title (_es_titulo), or what is left of a provider cell ('MARCA PHARMAKON' -> 'marca')
    columna: bool   # not a title but may be a column of its own: no digits, not a 'label:' cell, not an abbreviation


def _celdas_de_encabezado(celdas: list[str], proveedores: list[_Proveedor]) -> list[_Celda]:
    """The cells of a table row when it is a header row: it looks like one (_es_encabezado: fewer than half of
    its filled cells have digits) and 2+ distinct cells are column titles. A cell naming a provider keeps only
    its title words; a 'label: value' cell is left out. Empty otherwise: a blank row, a row of column numbers,
    the providers' row, a data row, a title."""
    if not _es_encabezado(celdas):
        return []
    resultado = []
    for celda in celdas:
        palabras = _palabras(celda)
        if not palabras or _ROTULO_CON_VALOR.search(celda):
            continue
        proveedor = _nombra_proveedor(palabras, proveedores)
        if proveedor is not None:
            resto = tuple(p for p in palabras if p not in proveedor.palabras and p not in _SUFIJOS_SOCIETARIOS
                          and p not in _RUBROS_DE_PROVEEDOR and p in _PALABRAS_DE_TITULO)
            if resto:
                resultado.append(_Celda(resto, True, False))
        elif _es_titulo(palabras):
            resultado.append(_Celda(tuple(palabras), True, False))
        else:
            # A cell with digits is data the PDF reader glued into the header row ('CANULA ... N° 7-'); one
            # with ':' is a label ('CONFECCIONÓ:'); words of 3 letters or fewer are abbreviations the reader
            # cuts ('Alt' / 'Al'), too unstable to tell templates apart.
            columna = (not any(c.isdigit() for c in celda) and ":" not in celda
                       and any(len(p) > 3 for p in palabras))
            resultado.append(_Celda(tuple(palabras), False, columna))
    return resultado if len({c.palabras for c in resultado if c.titulo}) >= 2 else []


def _es_segundo_nivel(celdas: list[_Celda]) -> bool:
    """A header row under another one that completes it (a two-level header): 2+ of its cells are made only of
    title words ('Renglón | Descripción | Cantidad' under 'DATOS DEL RENGLON | OFERTA DEL PROVEEDOR'). A data
    row that happens to read as a header ('Insumos Salud | No cotiza', a provider that does not quote) is not."""
    return sum(all(p in _PALABRAS_DE_TITULO for p in c.palabras) for c in celdas if c.titulo) >= 2


def _titulo_de_linea(linea: str) -> str:
    """A line of text that is a header ('N° Código Descripción Producto C.Adj P.U.s/Iva ...'): 3+ distinct
    title words, at least 60% of its words. All its words in order, '' otherwise."""
    palabras = _palabras(linea)
    titulo = [p for p in palabras if p in _PALABRAS_DE_TITULO]
    return " ".join(palabras) if len(set(titulo)) >= 3 and len(titulo) * 10 >= len(palabras) * 6 else ""


@dataclass
class _Encabezados:
    bloques: list[tuple[int, list[_Celda]]]   # (cells of its row, header cells) of the header block of each table
    datos: set[str]                           # the words of every other row: data, not column titles


def _bloques_de_encabezado(fragmentos: list[Fragmento], proveedores: list[_Proveedor]) -> _Encabezados:
    """The header block of every markdown table: its first header row and the rows right under it that complete
    it (_es_segundo_nivel). A row with a single filled cell, the whole header in one cell, is read as a line
    (_titulo_de_linea). The words of every row that is not a header row are the document's data."""
    encabezados = _Encabezados([], set())
    for fragmento in fragmentos:
        for tabla in _filas_de_tablas(fragmento.texto):
            bloque: list[_Celda] | None = None
            abierto = False
            for celdas in tabla:
                filas = _celdas_de_encabezado(celdas, proveedores)
                llenas = [c for c in celdas if c]
                if bloque is None and not filas and len(llenas) == 1 and (linea := _titulo_de_linea(llenas[0])):
                    encabezados.bloques.append((1, [_Celda(tuple(linea.split()), True, False)]))
                    bloque, abierto = [], False
                elif bloque is None and filas:
                    bloque, abierto = list(filas), True
                    encabezados.bloques.append((len(celdas), bloque))
                elif abierto and filas and _es_segundo_nivel(filas):
                    bloque.extend(filas)
                else:
                    abierto = False
                    if not filas:
                        encabezados.datos.update(p for celda in celdas for p in _palabras(celda))
    return encabezados


def _lineas_de_encabezado(fragmentos: list[Fragmento]) -> set[str]:
    """The header line(s) of a document read as plain text: its first header line, and any header line that
    repeats on 2+ pages (a page header), once. A totals or footer line that happens to read as a header is
    not one of them."""
    por_fragmento = [
        [t for t in (_titulo_de_linea(linea.strip()) for linea in fragmento.texto.splitlines()
                     if not linea.strip().startswith("|")) if t]
        for fragmento in fragmentos
    ]
    primeras = [lineas[0] for lineas in por_fragmento if lineas]
    if not primeras:
        return set()
    veces = Counter(t for lineas in por_fragmento for t in set(lineas))
    return {primeras[0]} | {t for t, n in veces.items() if n >= 2}


def _textos_del_bloque(celdas: list[_Celda], datos: set[str]) -> set[str]:
    """The cells of a header block as the huella keeps them: a title, or a cell that may be a column, with its
    words, except a word outside the title list that also shows up in the document's data rows (a name glued
    into the header: an unlisted provider, a brand). When 3+ cells share the same title words and differ in the
    rest ('MARCA PHARMAKON | MARCA MARENGO | MARCA ROFREN'), the rest is the providers' names: those cells keep
    only their title words."""
    textos: list[tuple[tuple[str, ...], str]] = []
    for celda in celdas:
        if celda.titulo or celda.columna:
            palabras = [p for p in celda.palabras if p in _PALABRAS_DE_TITULO or p not in datos]
            if palabras:
                textos.append((tuple(p for p in palabras if p in _PALABRAS_DE_TITULO), " ".join(palabras)))
    por_titulo: dict[tuple[str, ...], list[str]] = {}
    for titulo, texto in textos:
        if titulo:
            por_titulo.setdefault(titulo, []).append(texto)
    nombres = {titulo for titulo, grupo in por_titulo.items() if len(grupo) >= 3 and len(set(grupo)) > 1}
    return {" ".join(titulo) if titulo in nombres else texto for titulo, texto in textos}


def encabezados_de_huella(perfil: PerfilEstructura, fragmentos: list[Fragmento]) -> list[str]:
    """What the huella hashes besides the layout, sorted: the cells of the header block of every markdown table
    (_bloques_de_encabezado) with all their words, a provider's name left out (S6: the title words only find
    the header row). A word outside the title list that also shows up in the document's data rows is a name
    glued into the header (an unlisted provider, a brand: 'MARCA MARENGO', 'Marcas Jelco Preferidas') and is
    left out; a cell that is not a title enters only when it may be a column (_Celda.columna). A cell enters
    when it appears in at least half of the header blocks of its shape (the same number of cells): a name
    the PDF reader put in a few copies of a repeated page header, or a footer row that reads as a header,
    is not a column. A document with no header block in any table (a PDF read as plain text) takes its
    header line(s) instead (_lineas_de_encabezado). Empty when the document has no header at all."""
    encabezados = _bloques_de_encabezado(fragmentos, _proveedores_de_huella(perfil))
    por_forma: dict[int, list[set[str]]] = {}
    for forma, celdas in encabezados.bloques:
        por_forma.setdefault(forma, []).append(_textos_del_bloque(celdas, encabezados.datos))
    titulos: set[str] = set()
    for bloques in por_forma.values():
        veces = Counter(texto for textos in bloques for texto in textos)
        titulos |= {texto for texto, n in veces.items() if n * 2 >= len(bloques)}
    if not titulos:
        titulos = _lineas_de_encabezado(fragmentos)
    return sorted(titulos)


def huella_estructural(perfil: PerfilEstructura, fragmentos: list[Fragmento]) -> str | None:
    """sha256 hex of the layout plus the document's header titles (encabezados_de_huella), or None when
    the document has no header: a huella of the layout alone would put unrelated templates together, so
    such a document is recognized as no format and saves none (odd comparativas-3-5b-huella S2).

    The titles come from the document, not from the model, with every word of the header cells but the
    providers' names, numbers and data glued in: two files of the same template with other providers,
    prices or numbers match. Deterministic, no model call.
    """
    encabezados = encabezados_de_huella(perfil, fragmentos)
    if not encabezados:
        return None
    contenido = json.dumps({"layout": perfil.layout, "encabezados": encabezados}, ensure_ascii=True)
    return hashlib.sha256(contenido.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Similarity text (odd comparativas-3-7b-texto-similitud T1)
# ---------------------------------------------------------------------------

# The issuer and system block of a comparativa (organism, form title, expediente / cotizacion / apertura labels)
# and its header row take a few hundred characters in the openings quoted in huella-comparativas-3-6.md
# section 3; the 3.8 describir_perfil texts averaged ~740. 1,200 keeps that block and the headers whole and
# leaves no room for many data rows; it is far under the embedding model's input limit. At most 400 of them
# go to the huella's header titles, so a long opening cannot push the headers out.
MAX_TEXTO_SIMILITUD = 1_200
_MAX_ENCABEZADOS_SIMILITUD = 400


def _cortar(texto: str, limite: int) -> str:
    """texto cut to limite characters at a word boundary."""
    if len(texto) <= limite:
        return texto
    corte = texto[:limite + 1]
    return corte[:corte.rfind(" ")].rstrip() if " " in corte else ""


def _sin_proveedores(palabras: list[str], perfil: PerfilEstructura) -> list[str]:
    """The words (_normalizar) of a line or cell without the profile's provider names: every run of a
    provider's identifying words (_proveedores_de_huella, stop words skipped, N°/Nº as 'n'), widened to the
    words of the provider's own name next to it ('drogueria del' ... 's a')."""
    quitar: set[int] = set()
    for nombre in perfil.proveedores:
        proveedor = _proveedor_de_huella(nombre)
        if proveedor is None:
            continue
        propias = set(_normalizar(nombre).split())
        indices = [i for i, p in enumerate(palabras) if p not in _PALABRAS_VACIAS]
        formas = ["n" if palabras[i] in _FORMAS_DE_NUMERO else palabras[i] for i in indices]
        largo = len(proveedor.clave)
        for k in range(len(formas) - largo + 1):
            if tuple(formas[k:k + largo]) != proveedor.clave:
                continue
            desde, hasta = indices[k], indices[k + largo - 1]
            while desde > 0 and palabras[desde - 1] in propias:
                desde -= 1
            while hasta + 1 < len(palabras) and palabras[hasta + 1] in propias:
                hasta += 1
            quitar.update(range(desde, hasta + 1))
    return [p for i, p in enumerate(palabras) if i not in quitar]


def _texto_de_celda(celda: str, perfil: PerfilEstructura, proveedores: list[_Proveedor]) -> str:
    """A table cell as the similarity text keeps it: a cell naming a provider keeps only its title words
    ('OFERENTE Nº 1 DROGUERIA DEL SUD S.A.' -> 'oferente no'), as the huella does; any other cell its words
    without provider names."""
    palabras = _normalizar(celda).split()
    if _nombra_proveedor(_palabras(celda), proveedores) is not None:
        return " ".join(p for p in palabras if p in _PALABRAS_DE_TITULO or p in _FORMAS_DE_NUMERO)
    return " ".join(_sin_proveedores(palabras, perfil))


def _es_fila_de_datos(celdas: list[str]) -> bool:
    """A row before any header row that is already data: 3+ filled cells, most with digits, and a word."""
    llenas = [c for c in celdas if c]
    return (len(llenas) >= 3 and not _es_encabezado(celdas)
            and any(len(p) > 3 for c in llenas for p in _normalizar(c).split()))


def _apertura(fragmento: Fragmento, perfil: PerfilEstructura, limite: int) -> str:
    """The opening of a fragment: its lines up to the first data row (the row after a table's header block, a
    data row before it, or the line after a plain-text header line), normalized, without provider names, up
    to limite characters."""
    proveedores = _proveedores_de_huella(perfil)
    partes: list[str] = []
    largo = 0
    encabezado = False   # a header row of the current table was seen
    for linea in fragmento.texto.splitlines():
        limpia = linea.strip()
        es_fila = len(limpia) > 1 and limpia.startswith("|") and limpia.endswith("|")
        if es_fila:
            celdas = _celdas(limpia)
            if all(_SEPARADOR.match(c.replace(" ", "")) for c in celdas) or not any(celdas):
                continue
            filas = _celdas_de_encabezado(celdas, proveedores)
            llenas = [c for c in celdas if c]
            if encabezado and not (filas and _es_segundo_nivel(filas)):
                break
            if not encabezado and not filas and _es_fila_de_datos(celdas):
                break
            encabezado = encabezado or bool(filas) or (len(llenas) == 1 and bool(_titulo_de_linea(llenas[0])))
            texto = " ".join(t for t in (_texto_de_celda(c, perfil, proveedores) for c in celdas) if t)
        else:
            if encabezado:
                break
            texto = " ".join(_sin_proveedores(_normalizar(limpia).split(), perfil))
            encabezado = bool(_titulo_de_linea(limpia))
        if texto:
            partes.append(texto)
            largo += len(texto) + 1
        if largo > limite:
            break
    return _cortar(" ".join(partes), limite)


def texto_de_similitud(perfil: PerfilEstructura, fragmentos: list[Fragmento]) -> str | None:
    """The text a format is embedded with (odd comparativas-3-7b-texto-similitud S1): the opening of the first
    fragment, where the issuer and the system name differ between templates, then the huella's header titles
    (encabezados_de_huella). Normalized as the huella (lowercase, no accents, no digits, punctuation and table
    pipes out, whitespace collapsed), without the profile's provider names (S4), at most MAX_TEXTO_SIMILITUD
    characters. None when nothing is left. Deterministic, no model call: the same document gives the same text
    unless perfil.proveedores differs."""
    if not fragmentos:
        return None
    encabezados = _cortar(" ".join(encabezados_de_huella(perfil, fragmentos)), _MAX_ENCABEZADOS_SIMILITUD)
    limite = MAX_TEXTO_SIMILITUD - (len(encabezados) + 1 if encabezados else 0)
    texto = " ".join(t for t in (_apertura(fragmentos[0], perfil, limite), encabezados) if t)
    return texto or None


# ---------------------------------------------------------------------------
# Gemini call
# ---------------------------------------------------------------------------

_LISTA_TEXTOS = types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.STRING))

# Gemini schemas have no free-form maps: columnas travels as a list of {rol, como_reconocerla}
# and becomes PerfilEstructura.columnas (dict) after the call.
_RESPONSE_SCHEMA = types.Schema(
    type=types.Type.OBJECT,
    properties={
        "layout": types.Schema(type=types.Type.STRING, enum=list(get_args(Layout))),
        "patron_renglon": types.Schema(type=types.Type.STRING),
        "columnas": types.Schema(
            type=types.Type.ARRAY,
            items=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "rol": types.Schema(type=types.Type.STRING),
                    "como_reconocerla": types.Schema(type=types.Type.STRING),
                },
                required=["rol", "como_reconocerla"],
            ),
        ),
        "ubicacion_marca": types.Schema(type=types.Type.STRING),
        "ubicacion_proveedor": types.Schema(type=types.Type.STRING),
        "proveedores": _LISTA_TEXTOS,
        "no_cotiza": _LISTA_TEXTOS,
        "encabezados_repetidos": types.Schema(type=types.Type.BOOLEAN),
        "tablas_partidas_entre_paginas": types.Schema(type=types.Type.BOOLEAN),
        "numeracion_reinicia_por_seccion": types.Schema(type=types.Type.BOOLEAN),
        "ambiguedades": _LISTA_TEXTOS,
        "confianza": types.Schema(type=types.Type.NUMBER),
        "clase_documento": types.Schema(type=types.Type.STRING, enum=list(get_args(ClaseDocumento))),
        "marca_en": types.Schema(type=types.Type.STRING, enum=list(get_args(MarcaEn))),
        "hojas": types.Schema(type=types.Type.STRING, enum=list(get_args(Hojas))),
    },
    required=[
        "layout", "patron_renglon", "columnas", "ubicacion_marca", "ubicacion_proveedor",
        "proveedores", "no_cotiza", "encabezados_repetidos", "tablas_partidas_entre_paginas",
        "numeracion_reinicia_por_seccion", "ambiguedades", "confianza", "clase_documento", "marca_en", "hojas",
    ],
)

# The agent's own models (modelo_ia, task 1.27): LOW thinking for the principal, MINIMAL for
# the fallback, default temperature. The profile is small, so the output cap is far below the
# extraction one.
_JSON_CONFIG = config_json(_RESPONSE_SCHEMA, 8_192)
_JSON_CONFIG_FALLBACK = config_json(_RESPONSE_SCHEMA, 8_192, respaldo=True)

_PROMPT_ANALISIS = """You analyze the STRUCTURE of a price comparison document (comparativa de ofertas) \
from an Argentine public tender. You only describe how the document is laid out; do not \
transcribe prices, quantities or any row data.

You get a sample of the document (some fragments, each labelled with the pages or sheet it comes \
from; "[...]" marks cut text) and signals computed by the parser over the whole document.

Describe:
- layout: proveedores_en_columnas (one column per provider), proveedores_en_filas (one row per \
offer with the provider in a cell), bloque_por_proveedor (one section per provider) or mixto.
- patron_renglon: how an item (renglon) number looks, as a regex or a short description.
- columnas: one entry per column role (renglon, descripcion, cantidad, precio_unitario, \
precio_total, marca, or another role if needed), with how to recognize that column.
- ubicacion_marca and ubicacion_proveedor: where the brand and the provider name are found.
- proveedores: one entry per provider column or block, in order, with each name exactly as written. \
Use the provider's own name: when a header has a generic label ("OFERENTE Nº 3", "Proveedor 3", \
"Oferta 3") and the name in another header row, give the name. When a provider column has no name \
at all, give "" for it, keeping its position. When the provider is only a code or number (a vendor \
id column), list those codes. A brand, a laboratory or a note is never a provider.
- no_cotiza: texts meaning "does not quote".
- encabezados_repetidos, tablas_partidas_entre_paginas, numeracion_reinicia_por_seccion. \
A table that only lists the providers and their terms (minimum billing, payment terms, \
validity) is not a section and does not restart the numbering.
- ambiguedades: anything unclear about the structure. confianza: 0 to 1.
- clase_documento: comparativa (a comparative table of the offers; a pre-adjudication sheet that still \
lists the offers of several bidders per item is comparativa), acta_adjudicacion (an award report that \
lists only the winning offer of each item), listado_pedido (a list of requested items without offers), presupuestos_sueltos (a set of \
loose quotations, one per provider, each with its own letterhead or header and its own item table; \
not a consolidated comparative table) or otro (none of these).
- marca_en: where the brand is written. columna_propia (the brand has its own column or its own field \
next to each offer), celda_del_precio (the brand is inside the same cell as the price), fila_aparte (the \
brand is in a separate row from the price), no_informada (no offer in the document gives a brand; use \
it, not otro, when there is no brand at all) or otro (brands are given, but in a place none of these \
values describes).
- hojas: how many sheets carry a comparativa. una (a single sheet), varias_una_valida (several sheets, \
but only one is a valid comparativa) or varias_validas (several sheets with valid comparativas). \
A PDF or an image, which has no sheets, is una."""


def _armar_contenido(muestra: list[Muestra], senales: SenalesParser, total: int) -> str:
    columnas = ", ".join(f"{n} columns: {veces} tables" for n, veces in sorted(senales.columnas_por_tabla.items()))
    partes = [
        _PROMPT_ANALISIS,
        "## Parser signals",
        f"- Fragments in the document: {total}",
        f"- Columns per table: {columnas or 'no tables'}",
        f"- Same header row opens more than one table: {'yes' if senales.encabezado_repetido else 'no'}",
        f"- Fragments without a table: {', '.join(senales.fragmentos_sin_tabla) or 'none'}",
        "## Sample",
    ]
    partes += [f"### Fragment {m.indice + 1} of {total} ({m.etiqueta})\n{m.texto}" for m in muestra]
    return "\n\n".join(partes)


@handle_gemini_errors(max_retries=4, backoff_factor=40.0)
def _llamar_gemini(contenido: str) -> str:
    """Raw JSON text. Validation runs outside so a bad profile is not retried as an API error."""
    response = generate_with_fallback(
        get_next_client(), contenido, config=_JSON_CONFIG, fallback_config=_JSON_CONFIG_FALLBACK,
        primary_model=MODELO_PRINCIPAL, fallback_model=MODELO_RESPALDO,
    )
    finish_reason = str(response.candidates[0].finish_reason) if response.candidates else None
    logger.info("Análisis de estructura: %d chars, finish_reason=%s", len(response.text), finish_reason)
    if finish_reason and "MAX_TOKENS" in finish_reason:
        raise GeminiTruncationError(
            f"Perfil truncado en {len(response.text)} chars (finish_reason={finish_reason})"
        )
    return response.text


def _columnas_por_rol(columnas: list) -> dict:
    """role -> how to recognize it. A repeated role (one marca/precio pair per provider, as in a
    document with providers in columns) joins its descriptions in reading order."""
    por_rol: dict = {}
    for columna in columnas:
        if not isinstance(columna, dict):
            continue
        rol, como = columna.get("rol"), columna.get("como_reconocerla")
        if not isinstance(rol, str) or not rol.strip():
            raise AnalisisEstructuraError(f"rol de columna vacío o inválido en el perfil: {rol!r}")
        if rol in por_rol and isinstance(como, str) and isinstance(por_rol[rol], str):
            if como not in por_rol[rol].split(" | "):
                por_rol[rol] = f"{por_rol[rol]} | {como}"
        else:
            por_rol.setdefault(rol, como)
    return por_rol


def _perfil_desde_respuesta(texto: str) -> PerfilEstructura:
    try:
        datos = json.loads(texto)
    except json.JSONDecodeError as exc:
        raise AnalisisEstructuraError(f"el perfil no es JSON válido: {exc}") from exc
    if not isinstance(datos, dict):
        raise AnalisisEstructuraError(f"el perfil debe ser un objeto JSON, llegó {type(datos).__name__}")
    columnas = datos.get("columnas")
    if isinstance(columnas, list):
        datos["columnas"] = _columnas_por_rol(columnas)
    try:
        return PerfilEstructura.model_validate(datos)
    except ValidationError as exc:
        raise AnalisisEstructuraError(f"el perfil no cumple PerfilEstructura: {exc}") from exc


def fijar_marca_en(perfil: PerfilEstructura, columna_de_marca: bool) -> PerfilEstructura:
    """The code decides whether the document has a brand, the model only where (user 2026-12-12, change to
    DEC-9): without a brand column header (SenalesParser.columna_de_marca, the same rule postproceso uses to
    keep or drop the brand) the axis is no_informada; with one, the model's otro or no_informada becomes
    columna_propia and its columna_propia, celda_del_precio or fila_aparte stays."""
    if not columna_de_marca:
        valor = "no_informada"
    elif perfil.marca_en in ("otro", "no_informada"):
        valor = "columna_propia"
    else:
        return perfil
    return perfil.model_copy(update={"marca_en": valor})


def analizar_estructura(fragmentos: list[Fragmento]) -> ResultadoAnalisis:
    """Profile and fingerprint of the document. The profile's provider list is completed with the
    names under "OFERENTE Nº n" labels of the whole document (completar_proveedores, task 2.2f T12).

    Raises:
        AnalisisEstructuraError: no fragments, or the response is not a valid profile.
        GeminiTruncationError: the response was cut (MAX_TOKENS).
        GeminiQuotaExceededError / GeminiRateLimitError / GeminiAPIError: from the API.
    """
    muestra = seleccionar_muestra(fragmentos)
    senales = calcular_senales(fragmentos)
    perfil = _perfil_desde_respuesta(_llamar_gemini(_armar_contenido(muestra, senales, len(fragmentos))))
    perfil = fijar_marca_en(completar_proveedores(perfil, fragmentos), senales.columna_de_marca)
    return ResultadoAnalisis(perfil=perfil, huella=huella_estructural(perfil, fragmentos), senales=senales)
