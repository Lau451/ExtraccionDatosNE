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
  a table is the column its titles label as the renglon one when some row matches there: a
  cell of the table's header, of the active header with the same column count, or of a row that
  looks like column titles (a sheet's titles are a data row), equal to "R", "Renglón", "Item",
  "Nº" or "N°" (case, accents, spacing and a trailing "." or ":" ignored) or to the profile's
  renglon column (the quoted text of columnas["renglon"], "Encabezado 'R'"), the profile's label
  first, leftmost first. Otherwise it is the leftmost column where some row matches, so a
  quantity or price further right never opens a renglon, skipping (S1 of
  odd/tasks/comparativas-parser-columna-co3.md, COMP 93-458 and 066-2026 MED) a column where some
  cell holds several space-separated numbers (pdfplumber merging a page's Excel row numbers, "3 4
  5 6 7 8 9 10") and a column that is the next column's numbering plus the same positive
  constant in every row where both match, two or more (a sheet's row numbers next to R). A
  number that repeats in a column is not a renglon (task 1.33g, the
  Embalaje "12" / "1" of Bionexo's offer sub-tables): a column where a table repeats a matching
  value, other than in consecutive rows (provider rows repeating their renglon's number), is
  never the renglon cell of any table of the document with the same header (a one-row sub-table
  with "12" does not count either); a table where no column qualifies opens no renglones. A
  table's first column is excluded that way only when another column of the table qualifies
  (else it cuts as before 1.33g, user decision). A table
  without a header, or with a data row in its place, is checked on its own (no shared header).
  Each table is checked on its own, so numbering restarting by section still opens renglones,
  and inside one table numbering that restarts in order ("1, 2, SECCION B, 1, 2": purely numeric,
  each run of two or more values counting up by one from the first run's start) is not a
  repetition; "12, 1, 12", "1, 12, 1" and "1, 2, 1" are. Text lines open renglones only when no table row does (documents
  without tables): in a document with tables, text is titles and notes.
- A renglon's key is the profile regex's first group when it has one ("Item: - (\\d+) -" keys
  "Item: - 12 - ..." as "12"), else the matched text as written.
- Labeled renglon rows of one cell (task 1.24, COMPARA CP 30-26: "| Item: - 1 - UTILES ... |"):
  when the profile regex starts with a label (a letter, not anchored), a one-cell row opens a
  renglon where the label appears, even after other text: pdfplumber merges the last provider
  row of the previous renglon into the same cell. The text before the label stays with the
  previous renglon as a row of its own. A cell matches only from its start in any other case
  ("^\\d+$", "\\d+", a row of several cells), so a number inside a title is never a renglon.
- Everything from one renglon start to the next (continuation rows, provider rows, brand
  second lines, notes, rows at the top of the next page) stays in that renglon; consecutive
  starts with the same number (provider rows repeating it) are the same renglon.
- A table header (header row + separator) like the active one (same column count, most
  cells equal) is a page repetition and is dropped; the active header goes in contexto, never
  in texto. Not a repetition (task 2.2f T9, S23 of odd/tasks/comparativas-2-2f-columnas-corridas-pdf.md):
  a header where half or more of the filled cells differ, or a differing cell names another listed
  provider on both sides; a cell holding the other's text plus a stray fragment does not differ.
- Page header rows (task 2.2f T9): in a PDF/HTML table, the rows before its first renglon are its
  page header when one of them titles the renglon column ("R | CANT | DETALLE ...", the header
  pdfplumber left as data, with the provider-name rows above it: Faltas Ocasa), or when the table
  brings a new header and they name listed providers without amounts. They stay where they were
  (the preamble, or the renglon above), and the same rules tell a repetition from another header.
  A block whose first renglon lies under a page header other than the one in the preamble starts
  its texto with that header's rows: the bidders of its columns, not page 1's.
- Award reports grouped by provider (layout bloque_por_proveedor, text renglones; F-LPR-034): a
  line that is a listed provider's name opens the next renglon (its section), and a block starting
  inside a section starts its texto with that heading; dividir_bloque's second half too. A header row that is really data (pdfplumber's continuation pages have no header,
  so their first row lands there) goes back to the rows and the table continues. Text before the first
  renglon of a sheet also goes in contexto. Text-only content is never dropped.
- In an Excel sheet (a fragment with hoja; PDF and HTML pages keep them as before), a markdown
  header made only of the column numbers 0..n-1 (two or more columns: pandas' header
  of a sheet read with header=None, in text stored before task 1.30) or only of blank cells (the
  parser's spreadsheet text since task 1.30) is absent: it and its separator are dropped, never
  data, never a renglon (34-26: renglon "0" swallowed the numbering, the provider names and the
  section title, so only the first block saw which columns were which provider). The sheet's
  rows before its first renglon are then its preamble and go in the contexto of every block.
- contexto keeps the active header and the "Proveedores:" line whole; the preamble gets the
  rest of MAX_CARACTERES_CONTEXTO. A preamble that does not fit is cut keeping its start and
  its end, unless that cut breaks a row naming providers of the list (two or more, or the only
  one): then whole lines are kept by priority, in document order with "[...]" where lines were
  left out: first the rows naming providers, then table rows that look like column titles
  (two or more filled cells, fewer than half with digits), then the rest (numbering rows,
  one-cell section titles, text), each group from the top while it fits.
- No row of a sheet is lost: a sheet's preamble always also opens the texto of its first block,
  before the first renglon (before task 1.30 renglon "0" kept it there; c1449 with "^\\d+$"
  opens its first renglon at a price of its second product row, so the first product's offers
  are preamble), besides being repeated in the contexto of every block. A PDF's preamble is
  only contexto, as before.
- Blocks are sized by expected offers (max_ofertas_por_bloque) and by the characters of their
  texto (max_caracteres_por_bloque, task 1.24), never mix Excel sheets nor tables with different
  headers, and a renglon larger than either limit is a block on its own (splitting it on
  truncation is the extractor's job, design 3.5).
- Provider names of a sheet (task 1.32, PEDIDO 2099): in a workbook with several sheets, a
  profile name that does not appear in a sheet's text but appears in another sheet's is blanked
  for that sheet's blocks (Bloque.proveedores, also its contexto), keeping its position: the
  column is "Proveedor N" as any unnamed one (task 1.17). Names are compared as the union does
  (extractor._clave_proveedor: case, accents, spacing and company suffixes ignored). A name found
  in no sheet is kept. Pages of a PDF are never filtered: names of page 1 apply to later pages.
- A sheet left without any name counts its own provider columns (task 1.33d, PEDIDO 2099 Hoja2):
  the columns after the description that hold an amount in some row, minus the totals (a column
  that is always the column on its left times the same column of the row, the cantidad) and
  minus that cantidad column. Its list is that many blank names; also the block sizes of that
  sheet follow it. When nothing can be counted the profile's length is kept.
- A sheet whose list (its own or the profile's) has 2+ names, all blank, and as many provider columns
  as names keeps those columns' positions on its blocks (Bloque.columnas_por_posicion, task 2.2f T13,
  PEDIDO 2099 Hoja2): the 2.2d column map reads each "Proveedor N" price and total from them. They are
  counted over the whole sheet (a block may have amounts in only some of the columns) and never reach
  the text the model gets.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Optional

from .modelos import Bloque, PerfilEstructura
from .postproceso import _precio_en_centavos

if TYPE_CHECKING:
    from services.extraccion.parsers import Fragmento

logger = logging.getLogger(__name__)

# The extractor's output budget is max_output_tokens=65_536 (robot_comparativas). A compact
# offer ({"p": 3, "precio": "1234.56", "marca": "...", "nota": "..."}, design 3.4) is about 40
# tokens with its share of the renglon wrapper; 400 offers are ~16k tokens, a quarter of the
# budget, leaving room for long brands and notes, thinking tokens (PA-4) and estimate errors.
MAX_OFERTAS_POR_BLOQUE = 400
# A safety net for when the offer estimate misses (task 1.24: CP 30-26 came out as one block of
# 301,600 characters). A provider row is ~80-100 characters, so 400 of them are ~40k characters
# (~10k input tokens); the cut stays between renglones, never inside one.
MAX_CARACTERES_POR_BLOQUE = 40_000
# contexto is repeated in every block: ~1k tokens at most of input per call.
MAX_CARACTERES_CONTEXTO = 4_000
_OMITIDO = "\n[...]\n"

# An item number, optionally after a label: "12", "3.1", "12-A", "Renglón 12", "Nº 7", "R12".
_RE_NUMERO_ITEM = re.compile(
    r"^(?:(?:rengl[oó]n|item|ítem|n[°º]|nro\.?|r)\s*)?(\d+(?:[.\-/]\d+)*(?:-?[a-z])?)$",
    re.IGNORECASE,
)
_SEPARADOR = re.compile(r"^:?-+:?$")
_VARIOS_NUMEROS = re.compile(r"^\d+(?:\s+\d+)+$")
_COMILLAS = re.compile(r"['\"‘’“”]([^'\"‘’“”]+)['\"‘’“”]")
_PREFIJO_COLUMNA = re.compile(r"^(?:la\s+)?(?:columna|encabezado)\s+(?:de\s+)?", re.IGNORECASE)
_MONTO = re.compile(r"^\$?\s*-?\d[\d.,\s]*$")

_Encabezado = tuple[str, str]   # header row and separator, as written


@dataclass
class _Tabla:
    encabezado: Optional[_Encabezado]
    filas: list[str]


_Cabecera = tuple[str, ...]     # a table's page-header rows, as written (task 2.2f T9)


@dataclass
class _Renglon:
    clave: str
    hoja: Optional[str]
    encabezado: Optional[_Encabezado]
    columna: Optional[int]                     # renglon cell of its table rows
    lineas: list[str] = field(default_factory=list)
    celdas: list[list[str]] = field(default_factory=list)
    paginas: list[tuple[int, int]] = field(default_factory=list)
    cabecera: Optional[_Cabecera] = None       # page header active when it opened
    titulo: Optional[str] = None               # provider heading of its section (bloque_por_proveedor)
    con_titulo: bool = False                   # its lines start with that heading


@dataclass
class _Seccion:
    """One Excel sheet, or the whole document when there are no sheets."""

    hoja: Optional[str]
    preambulo: list[str] = field(default_factory=list)
    paginas_preambulo: list[tuple[int, int]] = field(default_factory=list)
    renglones: list[_Renglon] = field(default_factory=list)
    cabecera_inicial: Optional[_Cabecera] = None   # page header whose rows are in the preamble


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def _es_fila(linea: str) -> bool:
    limpia = linea.strip()
    return len(limpia) > 1 and limpia.startswith("|") and limpia.endswith("|")


def _fila_de(celda: str) -> str:
    return f"| {celda} |"


def _celdas(linea: str) -> list[str]:
    return [celda.strip() for celda in linea.strip()[1:-1].split("|")]


def _es_separador(linea: str) -> bool:
    return all(_SEPARADOR.match(c.replace(" ", "")) for c in _celdas(linea))


def _encabezado_ausente(celdas: list[str]) -> bool:
    """A header row that is no header: blank, or pandas' column numbers 0..n-1 (module rules)."""
    numeros = [str(i) for i in range(len(celdas))]
    return not any(celdas) or (len(celdas) >= 2 and celdas == numeros)


def _segmentos(texto: str, hoja: bool = False) -> list[str | _Tabla]:
    """Text lines and tables (consecutive '|...|' lines) of a fragment, in order. In a sheet
    (hoja) a header that is no header (_encabezado_ausente) is dropped."""
    segmentos: list[str | _Tabla] = []
    actual: list[str] = []

    def cerrar() -> None:
        if not actual:
            return
        if hoja and len(actual) > 1 and _es_separador(actual[1]) and _encabezado_ausente(_celdas(actual[0])):
            segmentos.append(_Tabla(None, actual[2:]))
        elif len(actual) > 1 and _es_separador(actual[1]):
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


def _proveedor_de(celda: str, claves: frozenset[str]) -> Optional[str]:
    """The listed provider a cell names (its key), None when it names none."""
    if not claves or not celda:
        return None
    from .extractor import _clave_proveedor  # noqa: PLC0415 - extractor imports this module

    texto = f" {_clave_proveedor(celda)} "
    return next((clave for clave in sorted(claves) if f" {clave} " in texto), None)


def _repite_fila(a: tuple[str, ...], b: tuple[str, ...], claves: frozenset[str] = frozenset()) -> bool:
    """Two header rows are the same: same column count and more than half of the cells equal
    (pdfplumber merges a stray piece of text into a header cell, or puts one in its place). Task
    2.2f T9 (S23 a): a header naming other bidders is another header: half or more of its filled
    cells differ ("OFERENTE Nº 7 | ERCO SRL" for "OFERENTE Nº 1 | PHARMAKON"), or a differing cell
    names another listed provider on both sides. A cell holding the other's text plus a fragment
    ("BETA Pedido N° 9-" for "BETA") does not differ."""
    if len(a) != len(b) or sum(x == y for x, y in zip(a, b)) * 2 <= len(a):
        return False
    distintas = [(x, y) for x, y in zip(a, b) if not (x in y or y in x)]
    llenas = sum(1 for x, y in zip(a, b) if x or y)
    if distintas and len(distintas) * 2 >= llenas:
        return False
    for x, y in distintas:
        propio, otro = _proveedor_de(x, claves), _proveedor_de(y, claves)
        if propio and otro and propio != otro:
            return False
    return True


def _repite_encabezado(
    nuevo: _Encabezado, activo: Optional[_Encabezado], claves: frozenset[str] = frozenset()
) -> bool:
    """The page repeats the active header (_repite_fila)."""
    if activo is None:
        return False
    return _repite_fila(_clave_encabezado(nuevo), _clave_encabezado(activo), claves)


def _repite_cabecera(nueva: _Cabecera, activa: Optional[_Cabecera], claves: frozenset[str]) -> bool:
    """A page header (rows) repeats the active one: as many rows, each one _repite_fila."""
    if activa is None or len(nueva) != len(activa):
        return False
    return all(
        _repite_fila(_clave_encabezado((x, "")), _clave_encabezado((y, "")), claves) for x, y in zip(nueva, activa)
    )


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
    tabla: _Tabla, inicio: _Inicio, en_texto: bool, activo: Optional[_Encabezado],
    descartadas: frozenset[int] = frozenset(),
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
    if not en_texto and _corte(inicio, celdas, _columna_de_renglon(inicio, como_dato, descartadas, activo)):
        return como_dato
    return tabla


# ---------------------------------------------------------------------------
# Renglon starts
# ---------------------------------------------------------------------------

class _Inicio:
    """How a renglon starts: called with a cell or line, the renglon's key when it starts there.
    buscar also finds a labeled start inside a one-cell row (see the module rules)."""

    def __init__(
        self, regex: re.Pattern, *, etiquetado: bool = False, por_grupo: bool = False,
        titulos: tuple[frozenset[str], ...] = (),
    ) -> None:
        self._regex = regex
        self._etiquetado = etiquetado
        self._por_grupo = por_grupo
        # Labels of the renglon column, by priority (the profile's first): _columna_de_renglon.
        self.titulos = titulos

    def _clave(self, coincidencia: re.Match) -> Optional[str]:
        if self._por_grupo and self._regex.groups and coincidencia.group(1):
            return coincidencia.group(1).strip() or None
        return coincidencia.group(0).strip() or None

    def __call__(self, texto: str) -> Optional[str]:
        coincidencia = self._regex.match(texto)
        return self._clave(coincidencia) if coincidencia else None

    def buscar(self, texto: str) -> Optional[tuple[int, str]]:
        """(where the renglon starts in texto, its key)."""
        if not self._etiquetado:
            clave = self(texto)
            return (0, clave) if clave else None
        for coincidencia in self._regex.finditer(texto):
            clave = self._clave(coincidencia)
            if clave:
                return coincidencia.start(), clave
        return None


def _es_etiquetado(patron: str) -> bool:
    """The pattern starts with a literal label ("Item: - (\\d+) -", "Rengl[oó]n \\d+"), not with an
    anchor, a digit class or a group."""
    return bool(re.match(r"[^\W\d_]", patron))


def _corte(inicio: _Inicio, celdas: list[str], columna: Optional[int]) -> Optional[tuple[int, str]]:
    """(where the renglon starts in the renglon cell, its key), or None when the row does not
    open one. Only a one-cell row is searched inside (labeled patterns)."""
    if columna is None or columna >= len(celdas) or not celdas[columna]:
        return None
    if len(celdas) == 1:
        return inicio.buscar(celdas[0])
    clave = inicio(celdas[columna])
    return (0, clave) if clave else None


def _inicio_en_linea(inicio: _Inicio, linea: str) -> Optional[str]:
    """A text line opens a renglon when its first word, or its start, matches."""
    limpia = linea.strip()
    primera = limpia.split()[0] if limpia else ""
    if primera and inicio(primera):
        return primera
    return inicio(limpia) if limpia else None


# Labels of a renglon column in a table's titles (module rules), normalized by _titulo.
_TITULOS_RENGLON = frozenset({"r", "renglon", "item", "no", "n°"})


def _titulo(celda: str) -> str:
    """A title cell compared as a label: no case, accents or extra spacing, no trailing '.'/':'
    ("Nº" is "no", "R." is "r")."""
    sin_acentos = "".join(c for c in unicodedata.normalize("NFKD", celda) if not unicodedata.combining(c))
    return " ".join(sin_acentos.lower().split()).rstrip(".: ")


def _titulos_de_perfil(perfil: PerfilEstructura) -> tuple[frozenset[str], ...]:
    """(labels of the profile's renglon column, the fixed labels): the quoted text of
    columnas["renglon"], else the entry without a leading "columna"/"encabezado"."""
    entrada = (perfil.columnas or {}).get("renglon") or ""
    propias = _COMILLAS.findall(entrada) or [_PREFIJO_COLUMNA.sub("", entrada)]
    return frozenset(t for t in (_titulo(p) for p in propias) if t), _TITULOS_RENGLON


def _parece_titulos(celdas: list[str]) -> bool:
    """Two or more filled cells, fewer than half with digits (a row of column titles)."""
    llenas = [c for c in celdas if c]
    return len(llenas) >= 2 and sum(1 for c in llenas if any(ch.isdigit() for ch in c)) * 2 < len(llenas)


def _columnas_tituladas(
    inicio: _Inicio, filas: list[list[str]], tabla: _Tabla, activo: Optional[_Encabezado]
) -> list[int]:
    """Columns its titles label as the renglon one, by label priority and then leftmost."""
    ancho = max((len(c) for c in filas), default=0)
    titulos = [f for f in filas if _parece_titulos(f)]
    for encabezado in (tabla.encabezado, activo if tabla.encabezado is None else None):
        if encabezado is not None and len(_celdas(encabezado[0])) == ancho:
            titulos.append(_celdas(encabezado[0]))
    columnas: list[int] = []
    for etiquetas in inicio.titulos:
        columnas.extend(sorted({
            i for fila in titulos for i, c in enumerate(fila) if i not in columnas and _titulo(c) in etiquetas
        }))
    return columnas


def _numeracion_corrida(inicio: _Inicio, filas: list[list[str]], columna: int) -> bool:
    """The column is the next column's numbering plus the same positive constant, in two or more
    rows where both match (a sheet's row numbers next to the renglon column)."""
    diferencias = []
    for celdas in filas:
        propio, siguiente = _corte(inicio, celdas, columna), _corte(inicio, celdas, columna + 1)
        if propio and siguiente and propio[1].isdecimal() and siguiente[1].isdecimal():
            diferencias.append(int(propio[1]) - int(siguiente[1]))
    return len(diferencias) >= 2 and len(set(diferencias)) == 1 and diferencias[0] > 0


def _columna_de_renglon(
    inicio: _Inicio, tabla: _Tabla, descartadas: frozenset[int] = frozenset(),
    activo: Optional[_Encabezado] = None,
) -> Optional[int]:
    """The table's renglon column (module rules): the one its titles label, else the leftmost
    where some row matches, skipping merged row numbers, shifted numbering and descartadas (the
    first column only when another column qualifies)."""
    filas = [_celdas(f) for f in tabla.filas]
    ancho = max((len(c) for c in filas), default=0)
    con_inicio = [c for c in range(ancho) if any(_corte(inicio, f, c) for f in filas)]
    for columna in _columnas_tituladas(inicio, filas, tabla, activo):
        if columna in con_inicio:
            return columna
    candidatas = [
        c for c in con_inicio
        if not any(c < len(f) and _VARIOS_NUMEROS.match(f[c]) for f in filas)
        and not _numeracion_corrida(inicio, filas, c)
    ]
    libres = [c for c in candidatas if c not in descartadas]
    if libres:
        return libres[0]
    return 0 if 0 in candidatas else None


def _grupo_y_filas(tabla: _Tabla) -> tuple[Optional[tuple[str, ...]], list[list[str]]]:
    """The header a table is counted under (None: no header, or a data row in its place, as
    _sin_encabezado_falso reads it without an active header) and the rows counted."""
    filas = [_celdas(f) for f in tabla.filas]
    if tabla.encabezado is None:
        return None, filas
    celdas = _celdas(tabla.encabezado[0])
    if _parece_dato(celdas, None):
        return None, [celdas, *filas]
    return _clave_encabezado(tabla.encabezado), filas


def _reinicia_en_orden(claves: list[str]) -> bool:
    """The values (consecutive equal ones already merged) are numbering that restarts in order
    ("1, 2, 1, 2", "1, 2, 3, 1, 2"): all purely numeric, every run starts at the first run's
    start, counts up by one and has at least two values. "12, 1, 12", "1, 12, 1" and "1, 2, 1"
    (a quantity column) do not."""
    if not all(c.isdecimal() for c in claves):
        return False
    numeros = [int(c) for c in claves]
    corridas: list[list[int]] = []
    for numero in numeros:
        if corridas and numero == corridas[-1][-1] + 1:
            corridas[-1].append(numero)
        elif numero == numeros[0]:
            corridas.append([numero])
        else:
            return False
    return all(len(c) >= 2 for c in corridas)


def _repite(inicio: _Inicio, filas: list[list[str]], columna: int) -> bool:
    """The table repeats a matching value in the column, other than in consecutive rows and
    other than numbering that restarts in order (module rules)."""
    claves: list[str] = []
    for celdas in filas:
        corte = _corte(inicio, celdas, columna)
        if corte is not None and (not claves or claves[-1] != corte[1]):
            claves.append(corte[1])
    return len(set(claves)) < len(claves) and not _reinicia_en_orden(claves)


def _columnas_repetidas(inicio: _Inicio, segmentos: list[str | _Tabla]) -> dict[int, frozenset[int]]:
    """id of each table -> its columns that cannot be the renglon cell: a table with the same
    header repeats a matching value there (_repite). A table without a header is its own group.
    The first column is excluded only while another column qualifies (_columna_de_renglon): else
    it cuts as before 1.33g (numbering restarting on a later page, or a summary with the same
    header, must not erase the main table's renglones)."""
    tablas = [s for s in segmentos if isinstance(s, _Tabla)]
    por_grupo: dict[object, set[int]] = {}
    grupos: list[object] = []
    for tabla in tablas:
        grupo, filas = _grupo_y_filas(tabla)
        clave_grupo: object = grupo if grupo is not None else id(tabla)
        grupos.append(clave_grupo)
        repetidas = por_grupo.setdefault(clave_grupo, set())
        ancho = max((len(c) for c in filas), default=0)
        repetidas.update(c for c in range(ancho) if _repite(inicio, filas, c))
    return {id(t): frozenset(por_grupo[g]) for t, g in zip(tablas, grupos)}


def _hay_inicios(inicio: _Inicio, segmentos: list[str | _Tabla], en_texto: bool) -> bool:
    if en_texto:
        return any(isinstance(s, str) and _inicio_en_linea(inicio, s) for s in segmentos)
    descartadas = _columnas_repetidas(inicio, segmentos)
    return any(
        isinstance(s, _Tabla) and _columna_de_renglon(inicio, s, descartadas[id(s)]) is not None
        for s in segmentos
    )


def _elegir_inicio(
    patron: str, segmentos: list[str | _Tabla], titulos: tuple[frozenset[str], ...] = ()
) -> tuple[_Inicio, bool]:
    """(how a renglon starts, whether text lines are the renglones)."""
    candidatos: list[_Inicio] = []
    try:
        regex = re.compile(patron, re.IGNORECASE)
    except re.error:
        pass
    else:
        candidatos.append(_Inicio(regex, etiquetado=_es_etiquetado(patron), por_grupo=True, titulos=titulos))
    candidatos.append(_Inicio(_RE_NUMERO_ITEM, titulos=titulos))
    for en_texto in (False, True):
        for inicio in candidatos:
            if _hay_inicios(inicio, segmentos, en_texto):
                return inicio, en_texto
    return candidatos[-1], False


# ---------------------------------------------------------------------------
# Walk
# ---------------------------------------------------------------------------


def _cabecera_propia(
    inicio: _Inicio, tabla: _Tabla, columna: Optional[int], cortes: list[Optional[tuple[int, str]]],
    hoja: Optional[str], nuevo: bool, claves: frozenset[str],
) -> Optional[_Cabecera]:
    """A PDF/HTML table's page header (task 2.2f T9): its rows before its first renglon, when the
    table opens one and either one of those rows titles the renglon column ("R | CANT | DETALLE
    ...": the header pdfplumber left as data, provider names above) or the table brings a new
    markdown header (nuevo) and those rows are its provider names (no amount, a listed provider
    named). Other rows (under a repeated header, offers, notes) are the previous renglon's."""
    if hoja is not None or columna is None:
        return None
    primero = next((i for i, corte in enumerate(cortes) if corte is not None), None)
    if not primero:
        return None
    filas = tabla.filas[:primero]
    etiquetas = frozenset().union(*inicio.titulos) if inicio.titulos else _TITULOS_RENGLON
    titulada = any(
        columna < len(celdas) and _titulo(celdas[columna]) in etiquetas for celdas in map(_celdas, filas)
    )
    if titulada:
        return tuple(filas)
    nombres = nuevo and all(
        not any(_monto(c) is not None for c in celdas) for celdas in map(_celdas, filas)
    ) and any(_proveedor_de(c, claves) for f in filas for c in _celdas(f))
    return tuple(filas) if nombres else None


def _es_titulo_de_proveedor(linea: str, claves: frozenset[str]) -> bool:
    """The whole line is a provider's name (a section heading of an award report)."""
    from .extractor import _clave_proveedor  # noqa: PLC0415 - extractor imports this module

    return bool(claves) and _clave_proveedor(linea) in claves


def _recorrer(fragmentos: list[Fragmento], perfil: PerfilEstructura) -> list[_Seccion]:
    por_fragmento = [(f, _segmentos(f.texto, f.hoja is not None)) for f in fragmentos]
    todos = [s for _, segs in por_fragmento for s in segs]
    inicio, en_texto = _elegir_inicio(perfil.patron_renglon, todos, _titulos_de_perfil(perfil))
    repetidas = {} if en_texto else _columnas_repetidas(inicio, todos)
    from .extractor import _clave_proveedor  # noqa: PLC0415 - extractor imports this module

    listados = frozenset(c for c in (_clave_proveedor(p) for p in perfil.proveedores) if c)
    # Provider headings open renglones only in award reports grouped by provider (text layouts).
    claves = listados if en_texto and perfil.layout == "bloque_por_proveedor" else frozenset()

    secciones: list[_Seccion] = []
    actual: Optional[_Renglon] = None
    encabezado: Optional[_Encabezado] = None
    cabecera: Optional[_Cabecera] = None
    titulo: Optional[str] = None
    pendiente: Optional[tuple[str, object]] = None   # provider heading waiting for its first renglon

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

    def soltar() -> None:
        """A pending heading with no renglon after it stays where it was."""
        nonlocal pendiente
        if pendiente is not None:
            agregar([pendiente[0]], pendiente[1])
            pendiente = None

    def abrir(clave: str, columna: Optional[int], linea: str, paginas, celdas: Optional[list[str]]) -> None:
        nonlocal actual, pendiente
        if actual is None or actual.clave != clave or pendiente is not None:
            actual = _Renglon(clave, secciones[-1].hoja, encabezado, columna, cabecera=cabecera, titulo=titulo)
            secciones[-1].renglones.append(actual)
            if pendiente is not None:   # the provider heading opens its section's first renglon
                actual.con_titulo = True
                agregar([pendiente[0]], pendiente[1])
                pendiente = None
        agregar([linea], paginas, celdas)

    for fragmento, segmentos in por_fragmento:
        if not secciones or secciones[-1].hoja != fragmento.hoja:
            if secciones:
                soltar()
            secciones.append(_Seccion(fragmento.hoja))
            actual, encabezado, cabecera, titulo = None, None, None, None
        paginas = fragmento.paginas
        for segmento in segmentos:
            if isinstance(segmento, str):
                if _es_titulo_de_proveedor(segmento, claves):
                    soltar()
                    pendiente, titulo = (segmento, paginas), segmento
                    continue
                clave = _inicio_en_linea(inicio, segmento) if en_texto else None
                if clave:
                    abrir(clave, None, segmento, paginas, None)
                else:
                    agregar([segmento], paginas)
                continue
            descartadas = repetidas.get(id(segmento), frozenset())
            segmento = _sin_encabezado_falso(segmento, inicio, en_texto, encabezado, descartadas)
            columna = None if en_texto else _columna_de_renglon(inicio, segmento, descartadas, encabezado)
            cortes = [_corte(inicio, _celdas(fila), columna) for fila in segmento.filas]
            nuevo = segmento.encabezado is not None and not _repite_encabezado(
                segmento.encabezado, encabezado, listados
            )
            propia = _cabecera_propia(inicio, segmento, columna, cortes, secciones[-1].hoja, nuevo, listados)
            if nuevo:
                if columna is not None:
                    encabezado = segmento.encabezado
                else:
                    agregar(list(segmento.encabezado), paginas)
            # Task 2.2f T9: the page header of the renglones below it. Another header (or a table
            # header that changed) replaces the active one; a repetition keeps it.
            if (nuevo and columna is not None) or (
                propia is not None and not _repite_cabecera(propia, cabecera, listados)
            ):
                cabecera = propia
                if actual is None and propia is not None:   # its rows go to the preamble
                    secciones[-1].cabecera_inicial = propia
            for fila, corte in zip(segmento.filas, cortes):
                celdas = _celdas(fila)
                if corte is None:
                    agregar([fila], paginas, celdas)
                    continue
                posicion, clave = corte
                if posicion > 0:   # a one-cell row: the text before the label is the previous renglon's
                    previo, resto = celdas[0][:posicion].rstrip(), celdas[0][posicion:]
                    agregar([_fila_de(previo)], paginas, [previo])
                    fila, celdas = _fila_de(resto), [resto]
                abrir(clave, columna, fila, paginas, celdas)
    soltar()
    return secciones


def _encabezado_arrastrado(renglon: _Renglon, inicial: Optional[_Cabecera]) -> list[str]:
    """Lines a block starting at renglon carries above it (task 2.2f T9): the provider heading of
    its section when the renglon does not open it, or the page header active at it when that is not
    the one in the preamble (inicial, already in contexto)."""
    if renglon.titulo is not None and not renglon.con_titulo:
        return [renglon.titulo]
    if renglon.cabecera is not None and renglon.cabecera != inicial:
        return list(renglon.cabecera)
    return []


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


def _nombra_proveedores(linea: str, claves: list[str]) -> bool:
    """The line names two or more providers of the list (the only one, for a one-name list)."""
    from .extractor import _clave_proveedor  # noqa: PLC0415 - extractor imports this module

    texto = f" {_clave_proveedor(linea)} "
    return sum(1 for clave in claves if f" {clave} " in texto) >= min(2, len(claves))


def _prioridad(linea: str, claves: list[str]) -> int:
    """0: a row naming providers; 1: a table row that looks like column titles; 2: the rest."""
    if _es_fila(linea) and _nombra_proveedores(linea, claves):
        return 0
    if _es_fila(linea):
        llenas = [c for c in _celdas(linea) if c]
        if len(llenas) >= 2 and sum(1 for c in llenas if any(ch.isdigit() for ch in c)) * 2 < len(llenas):
            return 1
    return 2


_HUECO = "[...]"


def _por_prioridad(lineas: list[str], disponible: int, claves: list[str]) -> str:
    """Whole lines by priority (module rules), in document order, "[...]" for each gap.

    A line is taken if the joined text with it still fits. The length of that text is kept
    incrementally (chosen characters, gaps, newlines), so the cut is linear in the lines after the
    sort instead of rebuilding the text for every candidate (native review R3-002 / R4-001).
    """
    n = len(lineas)
    elegida = [False] * n
    caracteres = 0          # characters of the chosen lines
    elegidas = 0
    huecos = 1 if n else 0  # runs of lines not chosen; each one is a "[...]"

    def largo(caracteres: int, elegidas: int, huecos: int) -> int:
        partes = elegidas + huecos
        return caracteres + huecos * len(_HUECO) + max(partes - 1, 0)

    for i in sorted(range(n), key=lambda i: (_prioridad(lineas[i], claves), i)):
        # Out of range counts as chosen: a run of unchosen lines ends there.
        antes = i == 0 or elegida[i - 1]
        despues = i == n - 1 or elegida[i + 1]
        cambio = -1 if antes and despues else (1 if not antes and not despues else 0)
        if largo(caracteres + len(lineas[i]), elegidas + 1, huecos + cambio) <= disponible:
            elegida[i] = True
            caracteres += len(lineas[i])
            elegidas += 1
            huecos += cambio

    partes: list[str] = []
    for i, linea in enumerate(lineas):
        if elegida[i]:
            partes.append(linea)
        elif not partes or partes[-1] != _HUECO:
            partes.append(_HUECO)
    return "\n".join(partes)


def _texto_de_preambulo(preambulo: list[str], disponible: int, perfil: PerfilEstructura) -> str:
    texto = "\n".join(preambulo)
    recortado = _recortar(texto, disponible)
    if recortado == texto:
        return texto
    from .extractor import _clave_proveedor  # noqa: PLC0415 - extractor imports this module

    claves = [c for c in (_clave_proveedor(p) for p in perfil.proveedores) if c]
    nombres = [linea for linea in preambulo if claves and _es_fila(linea) and _nombra_proveedores(linea, claves)]
    if all(linea in recortado for linea in nombres):
        return recortado
    elegido = _por_prioridad(preambulo, disponible, claves)
    return elegido if any(linea in elegido for linea in nombres) else recortado


def _fijas(encabezado: Optional[_Encabezado], perfil: PerfilEstructura) -> list[str]:
    fijas = []
    if encabezado is not None:
        fijas.append("\n".join(encabezado))
    if perfil.proveedores:
        fijas.append("Proveedores: " + "; ".join(perfil.proveedores))
    return fijas


def _disponible(fijas: list[str]) -> int:
    """Characters of contexto left for the preamble."""
    return MAX_CARACTERES_CONTEXTO - sum(len(p) + 2 for p in fijas)


def _contexto(preambulo: list[str], encabezado: Optional[_Encabezado], perfil: PerfilEstructura) -> str:
    fijas = _fijas(encabezado, perfil)
    disponible = _disponible(fijas)
    previo = _texto_de_preambulo(preambulo, disponible, perfil) if preambulo and disponible > 0 else ""
    return "\n\n".join(p for p in [previo, *fijas] if p)[:MAX_CARACTERES_CONTEXTO]


def _monto(celda: str) -> Optional[int]:
    """Cents of an amount cell, None for text or an empty cell."""
    return _precio_en_centavos(celda) if celda and _MONTO.match(celda) else None


def _es_producto(unitario: int, multiplicador: int, total: int) -> bool:
    """total == unitario x multiplicador, all in cents, within rounding (1 peso or 0.1%)."""
    return abs(unitario * multiplicador / 100 - total) <= max(100, total / 1000)


def _columnas_de_proveedor(textos: list[str]) -> int:
    """Provider columns of a sheet from its own rows (module doc, task 1.33d); 0 when unknown."""
    return len(columnas_de_proveedor_por_posicion(textos))


def columnas_de_proveedor_por_posicion(textos: list[str]) -> list[tuple[int, ...]]:
    """The provider columns of a sheet from its own rows (module doc, task 1.33d), left to right: per
    provider its price column and, when it has one, the total column right after it (task 2.2f T13: the
    positional column map of a sheet without provider names). [] when unknown."""
    filas: list[tuple[int, list[Optional[int]]]] = []
    for texto in textos:
        for linea in texto.splitlines():
            if not _es_fila(linea) or _es_separador(linea):
                continue
            celdas = _celdas(linea)
            textuales = [i for i, c in enumerate(celdas) if c and _monto(c) is None]
            if textuales:
                filas.append((textuales[0], [_monto(c) for c in celdas]))
    if not filas:
        return []
    descripcion = Counter(d for d, _ in filas).most_common(1)[0][0]
    montos = [m for d, m in filas if d == descripcion]
    columnas = sorted({i for m in montos for i, v in enumerate(m) if i > descripcion and v is not None})
    totales: set[int] = set()
    multiplicadores: set[int] = set()
    for j in columnas:
        if j - 1 not in columnas or j - 1 in totales:
            continue
        candidatos: Optional[set[int]] = None
        distinto = False
        for m in montos:
            unitario, total = (m[j - 1], m[j]) if j < len(m) else (None, None)
            if not unitario or not total:
                continue
            propios = {k for k, v in enumerate(m) if k not in (j - 1, j) and v and _es_producto(unitario, v, total)}
            candidatos = propios if candidatos is None else candidatos & propios
            distinto = distinto or unitario != total
        if candidatos and distinto:
            totales.add(j)
            multiplicadores.add(min(candidatos))
    return [(j, j + 1) if j + 1 in totales else (j,)
            for j in columnas if j not in totales and j not in multiplicadores]


def _proveedores_por_hoja(fragmentos: list[Fragmento], perfil: PerfilEstructura) -> dict[str, list[str]]:
    """Sheet -> its provider list, only for the sheets where some name is blanked (module doc)."""
    from .extractor import _clave_proveedor  # noqa: PLC0415 - extractor imports this module

    textos: dict[str, list[str]] = {}
    for fragmento in fragmentos:
        if fragmento.hoja is not None:
            textos.setdefault(fragmento.hoja, []).append(fragmento.texto)
    if len(textos) < 2:
        return {}
    normalizados = {hoja: f" {_clave_proveedor(' '.join(t))} " for hoja, t in textos.items()}
    claves = [_clave_proveedor(nombre) for nombre in perfil.proveedores]
    listas: dict[str, list[str]] = {}
    for hoja, texto in normalizados.items():
        lista = [
            "" if clave and f" {clave} " not in texto
            and any(f" {clave} " in otro for h, otro in normalizados.items() if h != hoja)
            else nombre
            for nombre, clave in zip(perfil.proveedores, claves)
        ]
        if lista != list(perfil.proveedores):
            logger.info("Hoja %r: proveedores de otra hoja sin usar: %s", hoja,
                        [n for n, propio in zip(perfil.proveedores, lista) if n != propio])
        if lista and not any(lista):
            cantidad = _columnas_de_proveedor(textos[hoja])
            if cantidad and cantidad != len(lista):
                logger.info("Hoja %r: %d columnas de proveedor propias (perfil: %d)", hoja, cantidad, len(lista))
                lista = [""] * cantidad
        if lista != list(perfil.proveedores):
            listas[hoja] = lista
    return listas


def _posiciones_por_hoja(
    fragmentos: list[Fragmento], perfil: PerfilEstructura, propios: dict[str, list[str]],
) -> dict[str, list[tuple[int, ...]]]:
    """Sheet -> its providers' column positions (Bloque.columnas_por_posicion, task 2.2f T13), only for
    the sheets whose list (their own or the profile's) has 2+ names, all blank, and as many provider
    columns as names counted over the whole sheet (columnas_de_proveedor_por_posicion)."""
    textos: dict[str, list[str]] = {}
    for fragmento in fragmentos:
        if fragmento.hoja is not None:
            textos.setdefault(fragmento.hoja, []).append(fragmento.texto)
    posiciones: dict[str, list[tuple[int, ...]]] = {}
    for hoja, propios_textos in textos.items():
        lista = propios.get(hoja, perfil.proveedores)
        if len(lista) < 2 or any(nombre.strip() for nombre in lista):
            continue
        pares = columnas_de_proveedor_por_posicion(propios_textos)
        if len(pares) == len(lista):
            posiciones[hoja] = pares
    return posiciones


def _rango(paginas: list[tuple[int, int]]) -> Optional[tuple[int, int]]:
    if not paginas:
        return None
    return min(p[0] for p in paginas), max(p[1] for p in paginas)


def cortar_en_bloques(
    fragmentos: list[Fragmento],
    perfil: PerfilEstructura,
    max_ofertas_por_bloque: int = MAX_OFERTAS_POR_BLOQUE,
    max_caracteres_por_bloque: int = MAX_CARACTERES_POR_BLOQUE,
) -> list[Bloque]:
    """Blocks of whole renglones, in document order, each with its contexto."""
    if max_ofertas_por_bloque < 1:
        raise ValueError(f"max_ofertas_por_bloque debe ser positivo: {max_ofertas_por_bloque}")
    if max_caracteres_por_bloque < 1:
        raise ValueError(f"max_caracteres_por_bloque debe ser positivo: {max_caracteres_por_bloque}")

    bloques: list[Bloque] = []
    propios = _proveedores_por_hoja(fragmentos, perfil)
    posiciones = _posiciones_por_hoja(fragmentos, perfil, propios)
    # Task 2.2f T4: the header rows of the tables the parser rebuilt by bands, for the column map; a
    # region of a block is read that way only when its header row is one of them.
    por_bandas = list(dict.fromkeys(
        encabezado for fragmento in fragmentos for encabezado in getattr(fragmento, "encabezados_por_bandas", ())
    ))

    contextos: dict[object, str] = {}   # per sheet and header: the preamble is cut once

    def emitir(grupo: list[_Renglon], seccion: _Seccion) -> None:
        clave = (id(seccion), _clave_encabezado(grupo[0].encabezado))
        if clave not in contextos:
            contextos[clave] = _contexto(seccion.preambulo, grupo[0].encabezado, perfil_hoja)
        bloques.append(Bloque(
            indice=len(bloques),
            paginas=_rango([p for r in grupo for p in r.paginas]),
            hoja=seccion.hoja,
            renglon_desde=grupo[0].clave,
            renglon_hasta=grupo[-1].clave,
            texto="\n".join([
                *_encabezado_arrastrado(grupo[0], seccion.cabecera_inicial),
                *(linea for r in grupo for linea in r.lineas),
            ]),
            contexto=contextos[clave],
            proveedores=propios.get(seccion.hoja),
            renglones=[r.clave for r in grupo],
            encabezados_por_bandas=list(por_bandas),
            columnas_por_posicion=list(posiciones.get(seccion.hoja, [])),
        ))

    for seccion in _recorrer(fragmentos, perfil):
        lista = propios.get(seccion.hoja)
        perfil_hoja = perfil if lista is None else perfil.model_copy(update={"proveedores": lista})
        if not seccion.renglones:
            if seccion.preambulo:
                bloques.append(Bloque(
                    indice=len(bloques),
                    paginas=_rango(seccion.paginas_preambulo),
                    hoja=seccion.hoja,
                    texto="\n".join(seccion.preambulo),
                    contexto=_contexto([], None, perfil_hoja),
                    proveedores=lista,
                    encabezados_por_bandas=list(por_bandas),
                    columnas_por_posicion=list(posiciones.get(seccion.hoja, [])),
                ))
            continue
        if seccion.hoja is not None:
            seccion.renglones[0].lineas[:0] = seccion.preambulo
        grupo: list[_Renglon] = []
        ofertas = caracteres = 0
        for renglon in seccion.renglones:
            esperadas = _ofertas_esperadas(renglon, perfil_hoja)
            largo = len("\n".join(renglon.lineas))   # plus 1 for the "\n" joining it to the group
            otra_tabla = grupo and _clave_encabezado(renglon.encabezado) != _clave_encabezado(grupo[0].encabezado)
            excede = ofertas + esperadas > max_ofertas_por_bloque or caracteres + 1 + largo > max_caracteres_por_bloque
            if grupo and (otra_tabla or excede):
                emitir(grupo, seccion)
                grupo, ofertas, caracteres = [], 0, 0
            caracteres += largo + (1 if grupo else 0)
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

    # Task 2.2f T9: the second half carries the header active at its first renglon (here the
    # carried lines at the top of texto are the preamble, not contexto: no header is skipped).
    def mitad_de(grupo: list[_Renglon], previas: list[str]) -> Bloque:
        return bloque.model_copy(update={
            "renglon_desde": grupo[0].clave,
            "renglon_hasta": grupo[-1].clave,
            "renglones": [r.clave for r in grupo],
            "texto": "\n".join([*previas, *(linea for r in grupo for linea in r.lineas)]),
        })

    return (
        mitad_de(seccion.renglones[:mitad], seccion.preambulo),
        mitad_de(seccion.renglones[mitad:], _encabezado_arrastrado(seccion.renglones[mitad], None)),
    )
