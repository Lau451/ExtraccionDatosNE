"""Cut the parsed document into blocks with provenance (design.md section 3.1, task 1.8).

Design 2 does not list this module: 3.1 places the cut between the parser and the extractor,
and it needs the analyzer's PerfilEstructura (patron_renglon, layout, proveedores), so it can
live neither in parsers.py (which must not know the agent) nor in the analyzer (one Gemini
call, no cutting). The orchestrator (task 1.11) composes analyzer -> bloques -> extractor.

Rules:
- A renglon starts at a markdown table row whose renglon cell matches patron_renglon (tried as
  a regex). patron_renglon may also be a description ("Renglón N"); when it does not compile
  or matches no row of the document, the cut falls back to item-number-like cells
  (_RE_NUMERO_ITEM, same idea as robot_comparativas._RE_NUMERO_RENGLON). The renglon cell of
  a table is its leftmost column where some row matches, so a quantity or price further right
  never opens a renglon. Text lines open renglones only when no table row does (documents
  without tables): in a document with tables, text is titles and notes.
- Everything from one renglon start to the next (continuation rows, provider rows, brand
  second lines, notes, rows at the top of the next page) stays in that renglon; consecutive
  starts with the same number (provider rows repeating it) are the same renglon.
- A table header (header row + separator) like the active one (same column count, most
  cells equal) is a page repetition and is dropped; the active header goes in contexto, never
  in texto. A header row that is really data (pdfplumber's continuation pages have no header,
  so their first row lands there) goes back to the rows and the table continues. Text before the first
  renglon of a sheet also goes in contexto. Text-only content is never dropped.
- Blocks are sized by expected offers (max_ofertas_por_bloque), never mix Excel sheets nor
  tables with different headers, and a renglon larger than the limit is a block on its own
  (splitting it on truncation is the extractor's job, design 3.5).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable, Optional

from .modelos import Bloque, PerfilEstructura

if TYPE_CHECKING:
    from services.extraccion.parsers import Fragmento

# The extractor's output budget is max_output_tokens=65_536 (robot_comparativas). A compact
# offer ({"p": 3, "precio": "1234.56", "marca": "...", "nota": "..."}, design 3.4) is about 40
# tokens with its share of the renglon wrapper; 400 offers are ~16k tokens, a quarter of the
# budget, leaving room for long brands and notes, thinking tokens (PA-4) and estimate errors.
MAX_OFERTAS_POR_BLOQUE = 400
# contexto is repeated in every block: ~1k tokens at most of input per call.
MAX_CARACTERES_CONTEXTO = 4_000
_OMITIDO = "\n[...]\n"

# An item number, optionally after a label: "12", "3.1", "12-A", "Renglón 12", "Nº 7", "R12".
_RE_NUMERO_ITEM = re.compile(
    r"^(?:(?:rengl[oó]n|item|ítem|n[°º]|nro\.?|r)\s*)?(\d+(?:[.\-/]\d+)*(?:-?[a-z])?)$",
    re.IGNORECASE,
)
_SEPARADOR = re.compile(r"^:?-+:?$")
_MONTO = re.compile(r"^\$?\s*-?\d[\d.,\s]*$")

_Encabezado = tuple[str, str]   # header row and separator, as written


@dataclass
class _Tabla:
    encabezado: Optional[_Encabezado]
    filas: list[str]


@dataclass
class _Renglon:
    clave: str
    hoja: Optional[str]
    encabezado: Optional[_Encabezado]
    columna: Optional[int]                     # renglon cell of its table rows
    lineas: list[str] = field(default_factory=list)
    celdas: list[list[str]] = field(default_factory=list)
    paginas: list[tuple[int, int]] = field(default_factory=list)


@dataclass
class _Seccion:
    """One Excel sheet, or the whole document when there are no sheets."""

    hoja: Optional[str]
    preambulo: list[str] = field(default_factory=list)
    paginas_preambulo: list[tuple[int, int]] = field(default_factory=list)
    renglones: list[_Renglon] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def _es_fila(linea: str) -> bool:
    limpia = linea.strip()
    return len(limpia) > 1 and limpia.startswith("|") and limpia.endswith("|")


def _celdas(linea: str) -> list[str]:
    return [celda.strip() for celda in linea.strip()[1:-1].split("|")]


def _es_separador(linea: str) -> bool:
    return all(_SEPARADOR.match(c.replace(" ", "")) for c in _celdas(linea))


def _segmentos(texto: str) -> list[str | _Tabla]:
    """Text lines and tables (consecutive '|...|' lines) of a fragment, in order."""
    segmentos: list[str | _Tabla] = []
    actual: list[str] = []

    def cerrar() -> None:
        if not actual:
            return
        if len(actual) > 1 and _es_separador(actual[1]):
            segmentos.append(_Tabla((actual[0], actual[1]), actual[2:]))
        else:
            segmentos.append(_Tabla(None, list(actual)))
        actual.clear()

    for linea in texto.splitlines():
        if _es_fila(linea):
            actual.append(linea)
            continue
        cerrar()
        if linea.strip():
            segmentos.append(linea)
    cerrar()
    return segmentos


def _clave_encabezado(encabezado: Optional[_Encabezado]) -> Optional[tuple[str, ...]]:
    return None if encabezado is None else tuple(" ".join(c.split()) for c in _celdas(encabezado[0]))


def _repite_encabezado(nuevo: _Encabezado, activo: Optional[_Encabezado]) -> bool:
    """The page repeats the active header: same column count and more than half of the cells
    equal (pdfplumber sometimes merges a stray piece of text into one header cell)."""
    if activo is None:
        return False
    a, b = _clave_encabezado(nuevo), _clave_encabezado(activo)
    return len(a) == len(b) and sum(x == y for x, y in zip(a, b)) * 2 > len(a)


def _parece_dato(celdas: list[str], activo: Optional[_Encabezado]) -> bool:
    """A header row that is really data: half or more of its non-empty cells have digits
    (same idea as analizador._es_encabezado), or, while a header with the same column count
    is active, fewer than half of its cells are filled (a description or brand line)."""
    llenas = [c for c in celdas if c]
    if not llenas:
        return True
    if sum(1 for c in llenas if any(ch.isdigit() for ch in c)) * 2 >= len(llenas):
        return True
    misma_forma = activo is not None and len(_celdas(activo[0])) == len(celdas)
    return misma_forma and len(llenas) * 2 < len(celdas)


def _sin_encabezado_falso(
    tabla: _Tabla, inicio: _Inicio, en_texto: bool, activo: Optional[_Encabezado]
) -> _Tabla:
    """On a continuation page pdfplumber's table has no header, so its first data row lands
    in the markdown header position. That row goes back to the data (its separator is
    dropped) and the table continues the active header."""
    if tabla.encabezado is None:
        return tabla
    fila = tabla.encabezado[0]
    celdas = _celdas(fila)
    como_dato = _Tabla(None, [fila, *tabla.filas])
    if _parece_dato(celdas, activo):
        return como_dato
    if not en_texto:
        columna = _columna_de_renglon(inicio, como_dato)
        if columna is not None and columna < len(celdas) and celdas[columna] and inicio(celdas[columna]):
            return como_dato
    return tabla


# ---------------------------------------------------------------------------
# Renglon starts
# ---------------------------------------------------------------------------

_Inicio = Callable[[str], Optional[str]]   # cell or line -> matched text, or None


def _con_regex(regex: re.Pattern) -> _Inicio:
    def inicio(texto: str) -> Optional[str]:
        coincidencia = regex.match(texto)
        return (coincidencia.group(0).strip() or None) if coincidencia else None
    return inicio


def _inicio_en_linea(inicio: _Inicio, linea: str) -> Optional[str]:
    """A text line opens a renglon when its first word, or its start, matches."""
    limpia = linea.strip()
    primera = limpia.split()[0] if limpia else ""
    if primera and inicio(primera):
        return primera
    return inicio(limpia) if limpia else None


def _columna_de_renglon(inicio: _Inicio, tabla: _Tabla) -> Optional[int]:
    """Leftmost column where some row of the table matches."""
    filas = [_celdas(f) for f in tabla.filas]
    ancho = max((len(c) for c in filas), default=0)
    for columna in range(ancho):
        if any(columna < len(c) and c[columna] and inicio(c[columna]) for c in filas):
            return columna
    return None


def _hay_inicios(inicio: _Inicio, segmentos: list[str | _Tabla], en_texto: bool) -> bool:
    if en_texto:
        return any(isinstance(s, str) and _inicio_en_linea(inicio, s) for s in segmentos)
    return any(isinstance(s, _Tabla) and _columna_de_renglon(inicio, s) is not None for s in segmentos)


def _elegir_inicio(patron: str, segmentos: list[str | _Tabla]) -> tuple[_Inicio, bool]:
    """(how a renglon starts, whether text lines are the renglones)."""
    candidatos: list[_Inicio] = []
    try:
        candidatos.append(_con_regex(re.compile(patron, re.IGNORECASE)))
    except re.error:
        pass
    candidatos.append(_con_regex(_RE_NUMERO_ITEM))
    for en_texto in (False, True):
        for inicio in candidatos:
            if _hay_inicios(inicio, segmentos, en_texto):
                return inicio, en_texto
    return candidatos[-1], False


# ---------------------------------------------------------------------------
# Walk
# ---------------------------------------------------------------------------


def _recorrer(fragmentos: list[Fragmento], perfil: PerfilEstructura) -> list[_Seccion]:
    por_fragmento = [(f, _segmentos(f.texto)) for f in fragmentos]
    inicio, en_texto = _elegir_inicio(perfil.patron_renglon, [s for _, segs in por_fragmento for s in segs])

    secciones: list[_Seccion] = []
    actual: Optional[_Renglon] = None
    encabezado: Optional[_Encabezado] = None

    def agregar(lineas: list[str], paginas, celdas: Optional[list[str]] = None) -> None:
        if actual is None:
            secciones[-1].preambulo.extend(lineas)
            if paginas:
                secciones[-1].paginas_preambulo.append(paginas)
            return
        actual.lineas.extend(lineas)
        if celdas is not None:
            actual.celdas.append(celdas)
        if paginas:
            actual.paginas.append(paginas)

    def abrir(clave: str, columna: Optional[int], linea: str, paginas, celdas: Optional[list[str]]) -> None:
        nonlocal actual
        if actual is None or actual.clave != clave:
            actual = _Renglon(clave, secciones[-1].hoja, encabezado, columna)
            secciones[-1].renglones.append(actual)
        agregar([linea], paginas, celdas)

    for fragmento, segmentos in por_fragmento:
        if not secciones or secciones[-1].hoja != fragmento.hoja:
            secciones.append(_Seccion(fragmento.hoja))
            actual, encabezado = None, None
        paginas = fragmento.paginas
        for segmento in segmentos:
            if isinstance(segmento, str):
                clave = _inicio_en_linea(inicio, segmento) if en_texto else None
                if clave:
                    abrir(clave, None, segmento, paginas, None)
                else:
                    agregar([segmento], paginas)
                continue
            segmento = _sin_encabezado_falso(segmento, inicio, en_texto, encabezado)
            columna = None if en_texto else _columna_de_renglon(inicio, segmento)
            if segmento.encabezado is not None and not _repite_encabezado(segmento.encabezado, encabezado):
                if columna is not None:
                    encabezado = segmento.encabezado
                else:
                    agregar(list(segmento.encabezado), paginas)
            for fila in segmento.filas:
                celdas = _celdas(fila)
                valor = celdas[columna] if columna is not None and columna < len(celdas) else ""
                clave = valor if valor and inicio(valor) else None
                if clave:
                    abrir(clave, columna, fila, paginas, celdas)
                else:
                    agregar([fila], paginas, celdas)
    return secciones


# ---------------------------------------------------------------------------
# Blocks
# ---------------------------------------------------------------------------


def _ofertas_esperadas(renglon: _Renglon, perfil: PerfilEstructura) -> int:
    """Providers expected to quote this renglon: amounts in its rows with providers in
    columns, its rows with providers in rows; never more than the provider list."""
    tope = len(perfil.proveedores)
    if not renglon.celdas:
        return max(tope, 1)
    montos = sum(
        1
        for celdas in renglon.celdas
        for i, celda in enumerate(celdas)
        if i != renglon.columna and _MONTO.match(celda)
    )
    filas = len(renglon.celdas)
    if perfil.layout == "proveedores_en_columnas":
        estimadas = montos
    elif perfil.layout == "mixto":
        estimadas = max(montos, filas)
    else:
        estimadas = filas
    if tope:
        estimadas = min(estimadas, tope)
    return max(estimadas, 1)


def _recortar(texto: str, limite: int) -> str:
    """Cut texto to limite chars keeping its start (title) and its end (text above the table)."""
    if len(texto) <= limite:
        return texto
    if limite <= len(_OMITIDO):
        return ""
    conservar = limite - len(_OMITIDO)
    cabeza = conservar // 2
    return texto[:cabeza] + _OMITIDO + texto[len(texto) - (conservar - cabeza):]


def _contexto(preambulo: list[str], encabezado: Optional[_Encabezado], perfil: PerfilEstructura) -> str:
    fijas = []
    if encabezado is not None:
        fijas.append("\n".join(encabezado))
    if perfil.proveedores:
        fijas.append("Proveedores: " + "; ".join(perfil.proveedores))
    disponible = MAX_CARACTERES_CONTEXTO - sum(len(p) + 2 for p in fijas)
    previo = _recortar("\n".join(preambulo), disponible) if preambulo and disponible > 0 else ""
    return "\n\n".join(p for p in [previo, *fijas] if p)[:MAX_CARACTERES_CONTEXTO]


def _rango(paginas: list[tuple[int, int]]) -> Optional[tuple[int, int]]:
    if not paginas:
        return None
    return min(p[0] for p in paginas), max(p[1] for p in paginas)


def cortar_en_bloques(
    fragmentos: list[Fragmento],
    perfil: PerfilEstructura,
    max_ofertas_por_bloque: int = MAX_OFERTAS_POR_BLOQUE,
) -> list[Bloque]:
    """Blocks of whole renglones, in document order, each with its contexto."""
    if max_ofertas_por_bloque < 1:
        raise ValueError(f"max_ofertas_por_bloque debe ser positivo: {max_ofertas_por_bloque}")

    bloques: list[Bloque] = []

    def emitir(grupo: list[_Renglon], seccion: _Seccion) -> None:
        bloques.append(Bloque(
            indice=len(bloques),
            paginas=_rango([p for r in grupo for p in r.paginas]),
            hoja=seccion.hoja,
            renglon_desde=grupo[0].clave,
            renglon_hasta=grupo[-1].clave,
            texto="\n".join(linea for r in grupo for linea in r.lineas),
            contexto=_contexto(seccion.preambulo, grupo[0].encabezado, perfil),
        ))

    for seccion in _recorrer(fragmentos, perfil):
        if not seccion.renglones:
            if seccion.preambulo:
                bloques.append(Bloque(
                    indice=len(bloques),
                    paginas=_rango(seccion.paginas_preambulo),
                    hoja=seccion.hoja,
                    texto="\n".join(seccion.preambulo),
                    contexto=_contexto([], None, perfil),
                ))
            continue
        grupo: list[_Renglon] = []
        ofertas = 0
        for renglon in seccion.renglones:
            esperadas = _ofertas_esperadas(renglon, perfil)
            otra_tabla = grupo and _clave_encabezado(renglon.encabezado) != _clave_encabezado(grupo[0].encabezado)
            if grupo and (otra_tabla or ofertas + esperadas > max_ofertas_por_bloque):
                emitir(grupo, seccion)
                grupo, ofertas = [], 0
            grupo.append(renglon)
            ofertas += esperadas
        emitir(grupo, seccion)
    return bloques


@dataclass(frozen=True)
class _TextoDeBloque:
    """A block's texto in the shape _recorrer reads (Fragmento's fields)."""

    paginas: Optional[tuple[int, int]]
    hoja: Optional[str]
    texto: str


def dividir_bloque(bloque: Bloque, perfil: PerfilEstructura) -> Optional[tuple[Bloque, Bloque]]:
    """Halves of a block by renglon count, for a truncated response (design 3.5), or None when
    the block has fewer than two renglones.

    The renglones are found again in texto with the same rules as cortar_en_bloques (texto
    holds rows without the table header, which lives in contexto). Both halves keep the
    block's indice, contexto, sheet and page range: texto has no page marks, so the halves
    cannot narrow it. Lines before the first renglon go with the first half.
    """
    secciones = _recorrer([_TextoDeBloque(bloque.paginas, bloque.hoja, bloque.texto)], perfil)
    if not secciones or len(secciones[0].renglones) < 2:
        return None
    seccion = secciones[0]
    mitad = len(seccion.renglones) // 2

    def mitad_de(grupo: list[_Renglon], previas: list[str]) -> Bloque:
        return bloque.model_copy(update={
            "renglon_desde": grupo[0].clave,
            "renglon_hasta": grupo[-1].clave,
            "texto": "\n".join([*previas, *(linea for r in grupo for linea in r.lineas)]),
        })

    return (
        mitad_de(seccion.renglones[:mitad], seccion.preambulo),
        mitad_de(seccion.renglones[mitad:], []),
    )
