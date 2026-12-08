"""Validators of design.md section 3.6: the error rules of one block (task 2.1: cobertura, duplicados,
esquema) and the warning rules (task 2.2: anclaje and proveedor fuera de lista on one block, escala
de precio and desplazamiento on the merged post-processed offers, design 3.7).

Each rule is a pure function of a block, its extraction result and the profile, and returns a
ResultadoRegla: pass, fail (with one Problema per finding) or skip when its input is missing,
never fail for lack of data. Wiring into the orchestrator and reprocessing are task 2.3.

- Cobertura: renglones compared on the item number, as the extractor reads it ("R1", "01" and "1"
  are one). Fail for each parsed renglon missing from the result (unless in exentos, the
  unawarded renglones), each result renglon not in the parse (inverse: repeated or invented
  renglones), and each gap between two consecutive ascending parsed keys with integers the result
  lacks too: one problem per gap, on its first missing renglon, naming the range and the count
  (task 2.8). A numeric parsed key over 10x the median of the block's numeric keys is not a
  renglon (a year, a code) and is left out, and so is the key "0" (task 2.8). Skip without parsed
  renglones, with a parsed key without number, when every parsed key is left out, with an
  unextracted part, or when the model returned a renglon without number. With the document context
  (task 2.8 round 2) a renglon another block of the same sheet returned is not missing, and the
  median is the document's.
- Duplicados: the same renglon and provider (case, accents and spaces ignored) with different
  values (price in cents or brand), offers the model marked alt aside (offers the post-process
  later excludes as alt are still compared, task 2.8); identical repeats pass (CO-9). Skip when numbering restarts
  by section.
- Esquema: an unreadable price ("precio no numérico") and a renglon without number in a block
  with numbered renglones ("renglón vacío"). Skip when the result has neither renglones nor
  unreadable prices (stored before task 2.1).

Warnings (task 2.2; thresholds decided by the user, tuned in 2.8):

- Anclaje: each offer's price, brand and provider must appear in the block's text (texto +
  contexto). Prices compare in cents over every Argentine reading; "1.234" and "1,234" are
  ambiguous and read both as thousands and as decimal; a price also anchors as written ("3 .210,00",
  whitespace collapsed, "*" dropped, not inside a longer number). Brand and provider anchor as a
  normalized substring or with 85% of their words in one window of the text. A brand read as sin
  marca and a provider name the extractor generates ("Proveedor N") are not checked (task 2.8).
  A price split by a space inside a "$" cell ("$ 2 95,00", the PDF text of Faltas Ocasa) reads
  joined. With the document context, an offer the post-process excludes is not checked and a
  provider whose key is in the profile's list anchors (task 2.8 round 2). Skip without block text.
- Proveedor fuera de lista: a provider key not in the profile's nor the block's list; generated
  names ("Proveedor N") aside. Skip without lists.
- Escala de precio: with 3+ offers in a renglon, a price >= 10x the median or <= median / 10.
  Informative (REGLAS_INFORMATIVAS): it never triggers reprocessing (user, task 2.8).
- Desplazamiento: a contiguous provider pair (profile order, providers in columns) with equal
  prices in 3+ renglones and 50%+ of those both quote. The brand checks of task 2.2 (a brand equal
  to another provider's name, the same brand in 3+ providers) were removed in task 2.8: a lab
  bids too and same-lab offers are legit.

Columna corrida (task 2.2d): an offer whose price none of its provider's cells holds in the column map
of the block's pipe table (columnas_corridas; validar_columnas_corridas, error, is the script's
measurement rule). The agent does not run it as a validator: correccion_columnas moves those offers
after the reprocess rounds and leaves warnings (task 2.2d T5).

Document context (ContextoDocumento, task 2.8 round 2): optional on cobertura and anclaje (duplicados
accepts it but does not use it: skipping post-process alts was reverted by the user); without it
every rule behaves as before. A raw offer (OfertaExtraida) is matched to the
post-processed ones by (hoja, normalized renglon, provider key, raw price, brand with whitespace
collapsed): the post-process keeps those raw fields, the union only normalizes the renglon and
renames the provider to the profile's name with the same key. It counts as excluded only when
every processed offer with its key is excluded; an offer with none (dropped as no offer, renamed by
CO-12, labeled by section) is checked as before.
"""

from __future__ import annotations

import re
import statistics
import unicodedata
from collections import Counter
from dataclasses import dataclass
from functools import cached_property
from typing import Collection, Literal, Mapping, Optional, Sequence

from pydantic import BaseModel, Field

from .extractor import _clave_proveedor as _clave_de_lista
from .analizador import CeldaDeProveedor, celdas_de_proveedores
from .extractor import _numero_de_renglon, es_proveedor_generado, normalizar_renglon
from .modelos import (
    Bloque,
    MotivoExclusion,
    OfertaExtraida,
    OfertaProcesada,
    PerfilEstructura,
    Problema,
    ResultadoBloque,
)
from .postproceso import SIN_MARCA, _precio_en_centavos, claves_parecidas, normalizar_marca

Regla = Literal[
    "cobertura", "duplicados", "esquema",
    "anclaje", "proveedor_fuera_de_lista", "escala_precio", "desplazamiento",
    "columna_corrida",
]
Severidad = Literal["error", "advertencia"]
EstadoRegla = Literal["pass", "fail", "skip"]


# Rules whose warnings never trigger reprocessing (task 2.8, user: escala is informative); task 2.3 reads it.
REGLAS_INFORMATIVAS: frozenset[Regla] = frozenset({"escala_precio"})


class ResultadoRegla(BaseModel):
    """What one rule found on one block."""

    regla: Regla
    estado: EstadoRegla
    severidad: Severidad
    problemas: list[Problema] = Field(default_factory=list)
    motivo_skip: Optional[str] = None


def _resultado(regla: Regla, problemas: list[Problema], severidad: Severidad = "error") -> ResultadoRegla:
    return ResultadoRegla(regla=regla, estado="fail" if problemas else "pass", severidad=severidad, problemas=problemas)


def _skip(regla: Regla, motivo: str, severidad: Severidad = "error") -> ResultadoRegla:
    return ResultadoRegla(regla=regla, estado="skip", severidad=severidad, motivo_skip=motivo)


def _numero(clave: str) -> str:
    """Item number of a renglon key as the extractor reads it ("R1", "01" -> "1"), "" if none."""
    numero = _numero_de_renglon(clave)
    return normalizar_renglon(numero) if numero else ""


def _unicos(valores: list[str]) -> list[str]:
    return list(dict.fromkeys(valores))


def _devueltos_crudos(resultado: ResultadoBloque) -> list[str]:
    return resultado.renglones if resultado.renglones is not None else [o.renglon for o in resultado.ofertas]


ClaveOferta = tuple[Optional[str], str, str, str, str]


def _clave_oferta(oferta: OfertaExtraida) -> ClaveOferta:
    """Match of a raw offer and its post-processed one (module doc)."""
    proveedor = _clave_de_lista(oferta.proveedor) or oferta.proveedor.strip()
    return (oferta.hoja, normalizar_renglon(oferta.renglon), proveedor, oferta.precio.strip(),
            " ".join(oferta.marca.split()))


@dataclass(frozen=True)
class ContextoDocumento:
    """What a per-block rule may read of the whole document (task 2.8 round 2); build it with
    contexto_documento. Every field is optional: an empty one is not used."""

    devueltos: frozenset[tuple[Optional[str], str]] = frozenset()   # (hoja, number) any block returned
    parseados: tuple[str, ...] = ()                                  # numbers of every block's parsed keys
    procesadas: tuple[OfertaProcesada, ...] = ()                     # post-processed, included and excluded
    proveedores: tuple[str, ...] = ()                                # the profile's provider list

    @cached_property
    def _motivos(self) -> dict[ClaveOferta, set[Optional[MotivoExclusion]]]:
        """Exclusion motives (None: included) of the processed offers, by match key."""
        motivos: dict[ClaveOferta, set[Optional[MotivoExclusion]]] = {}
        for oferta in self.procesadas:
            motivos.setdefault(_clave_oferta(oferta), set()).add(oferta.motivo_exclusion)
        return motivos

    @cached_property
    def claves_de_proveedores(self) -> frozenset[str]:
        return frozenset(_clave_de_lista(nombre) for nombre in self.proveedores) - {""}

    def excluida(self, oferta: OfertaExtraida, solo: Optional[MotivoExclusion] = None) -> bool:
        """Every processed offer matching the raw one is excluded (with solo, all for that motive)."""
        motivos = self._motivos.get(_clave_oferta(oferta))
        if not motivos or None in motivos:
            return False
        return solo is None or motivos == {solo}


def contexto_documento(
    bloques: Sequence[Bloque], resultados: Sequence[ResultadoBloque],
    procesadas: Sequence[OfertaProcesada] = (), perfil: Optional[PerfilEstructura] = None,
) -> ContextoDocumento:
    """The document context of the blocks, their results, the post-processed offers and the profile.
    Returned renglones keep their block's sheet: numbering restarts in each sheet (task 1.30)."""
    hojas = {bloque.indice: bloque.hoja for bloque in bloques}
    devueltos = frozenset(
        (hojas.get(resultado.bloque), numero)
        for resultado in resultados for numero in map(_numero, _devueltos_crudos(resultado)) if numero
    )
    parseados = tuple(numero for bloque in bloques for numero in map(_numero, bloque.renglones or []) if numero)
    return ContextoDocumento(devueltos=devueltos, parseados=parseados, procesadas=tuple(procesadas),
                             proveedores=tuple(perfil.proveedores) if perfil else ())


# ---------------------------------------------------------------------------
# Cobertura
# ---------------------------------------------------------------------------

# A price this many times the renglon's median is a warning (escala); a parsed key this many times
# the block's median is no renglon (cobertura, task 2.8: same factor, decided by the agent).
FACTOR_ESCALA = 10


def _atipicas(parseados: list[str], referencia: Sequence[str]) -> set[str]:
    """The parsed key "0" and the numeric parsed keys over FACTOR_ESCALA times the median of the
    numeric reference keys (the block's, or the document's with its context), "0" aside."""
    fuera = {"0"} & set(parseados)
    numeros = [int(numero) for numero in referencia if numero.isdecimal() and numero != "0"]
    if not numeros:
        return fuera
    tope = FACTOR_ESCALA * statistics.median(numeros)
    return fuera | {numero for numero in parseados if numero.isdecimal() and int(numero) > tope}


def _restar(tramos: list[tuple[int, int]], desde: int, hasta: int) -> list[tuple[int, int]]:
    """The integer ranges of tramos without desde..hasta."""
    salida = []
    for inicio, fin in tramos:
        if hasta < inicio or desde > fin:
            salida.append((inicio, fin))
            continue
        if inicio < desde:
            salida.append((inicio, desde - 1))
        if hasta < fin:
            salida.append((hasta + 1, fin))
    return salida


def _faltantes(desde: int, hasta: int, presentes: set[int], vistos: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The ranges of desde..hasta neither present nor already reported, without walking the range
    (a gap can span millions of numbers)."""
    tramos = [(desde, hasta)] if desde <= hasta else []
    for inicio, fin in vistos:
        tramos = _restar(tramos, inicio, fin)
    for numero in sorted(n for n in presentes if desde <= n <= hasta):
        tramos = _restar(tramos, numero, numero)
    return tramos


def _problema_de_salto(indice: int, anterior: str, siguiente: str, tramos: list[tuple[int, int]]) -> Problema:
    primero, ultimo = tramos[0][0], tramos[-1][1]
    cantidad = sum(fin - inicio + 1 for inicio, fin in tramos)
    if cantidad == 1:
        falta = f"falta el renglón {primero} entre {anterior} y {siguiente}"
    else:
        falta = f"faltan los renglones {primero} a {ultimo} ({cantidad}) entre {anterior} y {siguiente}"
    return Problema(tipo="cobertura", severidad="error", bloque=indice, renglon=str(primero),
                    detalle=f"Salto en la numeración del bloque {indice}: {falta}")


def validar_cobertura(
    bloque: Bloque, resultado: ResultadoBloque, exentos: Collection[str] = (),
    documento: Optional[ContextoDocumento] = None,
) -> ResultadoRegla:
    """Parsed renglones against the result's, both ways, and numbering gaps (module doc)."""
    if not bloque.renglones:
        return _skip("cobertura", "el bloque no tiene renglones parseados")
    parseados = [_numero(clave) for clave in bloque.renglones]
    sin_numero = [clave for clave, numero in zip(bloque.renglones, parseados) if not numero]
    if sin_numero:
        return _skip("cobertura", f"renglón parseado sin número: {sin_numero[0]!r}")
    atipicas = _atipicas(parseados, documento.parseados if documento and documento.parseados else parseados)
    if atipicas and atipicas == set(parseados):
        return _skip("cobertura", f"ninguna clave parseada es un renglón (0 o más de {FACTOR_ESCALA} veces la "
                                  f"mediana): {', '.join(_unicos(parseados))}")
    if any(p.tipo == "bloque_sin_extraer" for p in resultado.problemas):
        return _skip("cobertura", "el bloque tiene una parte sin extraer (bloque_sin_extraer)")
    devueltos = [_numero(crudo) for crudo in _devueltos_crudos(resultado)]
    if not all(devueltos):
        return _skip("cobertura", "el modelo devolvió un renglón sin número")

    indice = resultado.bloque
    en_parseo, en_resultado = set(parseados), set(devueltos)
    libres = en_resultado | {_numero(e) or normalizar_renglon(e) for e in exentos}
    if documento:   # returned by another block of the same sheet (task 2.8 round 2)
        libres |= {numero for hoja, numero in documento.devueltos if hoja == bloque.hoja}
    renglones = [numero for numero in parseados if numero not in atipicas]
    problemas = [
        Problema(tipo="cobertura", severidad="error", bloque=indice, renglon=numero,
                 detalle=f"Falta el renglón {numero} del bloque {indice} en el resultado")
        for numero in _unicos(renglones) if numero not in libres
    ]
    problemas += [
        Problema(tipo="cobertura", severidad="error", bloque=indice, renglon=numero,
                 detalle=f"El renglón {numero} del resultado no está en el bloque {indice} parseado")
        for numero in _unicos(devueltos) if numero not in en_parseo
    ]
    presentes = {int(numero) for numero in libres | en_parseo if numero.isdecimal()}
    vistos: list[tuple[int, int]] = []
    for anterior, siguiente in zip(renglones, renglones[1:]):
        if not (anterior.isdecimal() and siguiente.isdecimal()):
            continue
        desde, hasta = int(anterior) + 1, int(siguiente) - 1
        tramos = _faltantes(desde, hasta, presentes, vistos)
        if tramos:
            vistos.append((desde, hasta))
            problemas.append(_problema_de_salto(indice, anterior, siguiente, tramos))
    return _resultado("cobertura", problemas)


# ---------------------------------------------------------------------------
# Duplicados
# ---------------------------------------------------------------------------


def _clave_proveedor(nombre: str) -> str:
    """Case, accents and spaces ignored."""
    sin_acentos = "".join(c for c in unicodedata.normalize("NFKD", nombre) if not unicodedata.combining(c))
    return re.sub(r"\s+", "", sin_acentos.casefold())


def _valor(oferta: OfertaExtraida) -> tuple:
    precio = oferta.precio.strip()
    centavos = _precio_en_centavos(precio.replace("*", ""))
    return (centavos if centavos is not None else precio, " ".join(oferta.marca.casefold().split()))


def validar_duplicados(
    resultado: ResultadoBloque, perfil: PerfilEstructura, documento: Optional[ContextoDocumento] = None,
) -> ResultadoRegla:
    """One error per renglon and provider read more than once with different values. An offer the
    post-process later excludes as alt is still compared (task 2.8 S10 reverted by the user: the
    expected file counts some of those as offers, 624.26 r15), so documento is not used here."""
    if perfil.numeracion_reinicia_por_seccion:
        return _skip("duplicados", "la numeración reinicia por sección: un renglón repetido puede ser de otra")
    grupos: dict[tuple[str, str], list[OfertaExtraida]] = {}
    for oferta in resultado.ofertas:
        if not oferta.alt:
            grupos.setdefault((normalizar_renglon(oferta.renglon), _clave_proveedor(oferta.proveedor)), []).append(oferta)
    problemas = []
    for (renglon, _), ofertas in grupos.items():
        if len({_valor(o) for o in ofertas}) < 2:
            continue
        valores = "; ".join(f"{o.precio} {o.marca}".strip() for o in ofertas)
        problemas.append(Problema(
            tipo="duplicado", severidad="error", bloque=resultado.bloque, renglon=renglon,
            detalle=f"El renglón {renglon} del proveedor {ofertas[0].proveedor} aparece {len(ofertas)} veces "
                    f"con valores distintos en el bloque {resultado.bloque} ({valores})",
        ))
    return _resultado("duplicados", problemas)


# ---------------------------------------------------------------------------
# Esquema
# ---------------------------------------------------------------------------


def validar_esquema(bloque: Bloque, resultado: ResultadoBloque) -> ResultadoRegla:
    """Unreadable prices, and renglones without number when the block's are numbered."""
    if resultado.renglones is None and not resultado.precios_ilegibles:
        return _skip("esquema", "el resultado no tiene renglones ni precios ilegibles registrados")
    indice = resultado.bloque
    problemas = []
    for oferta in resultado.precios_ilegibles:
        renglon = normalizar_renglon(oferta.renglon) if oferta.renglon else None
        donde = f"renglón {renglon}" if renglon else "un renglón sin número"
        problemas.append(Problema(
            tipo="esquema", severidad="error", bloque=indice, renglon=renglon,
            detalle=f"Precio no numérico {oferta.precio!r} del proveedor {oferta.proveedor or 'sin nombre'} "
                    f"en el {donde} del bloque {indice}",
        ))
    numerado = bool(bloque.renglones) and all(_numero(clave) for clave in bloque.renglones)
    if numerado and resultado.renglones is not None:
        total = len(resultado.renglones)
        problemas += [
            Problema(
                tipo="esquema", severidad="error", bloque=indice, renglon=None,
                detalle=f"Renglón vacío: el renglón en la posición {posicion} de {total} del bloque {indice} "
                        f"no tiene número y el bloque tiene renglones numerados",
            )
            for posicion, crudo in enumerate(resultado.renglones, start=1) if not crudo
        ]
    return _resultado("esquema", problemas)


def validar_bloque(
    bloque: Bloque, resultado: ResultadoBloque, perfil: PerfilEstructura, exentos: Collection[str] = (),
    documento: Optional[ContextoDocumento] = None,
) -> list[ResultadoRegla]:
    """The three error rules on one block, in order cobertura, duplicados, esquema."""
    return [
        validar_cobertura(bloque, resultado, exentos, documento),
        validar_duplicados(resultado, perfil, documento),
        validar_esquema(bloque, resultado),
    ]


# ---------------------------------------------------------------------------
# Warnings (task 2.2)
# ---------------------------------------------------------------------------

UMBRAL_PALABRAS_ANCLAJE = 0.85
MINIMO_OFERTAS_ESCALA = 3
MINIMO_RENGLONES_DESPLAZAMIENTO = 3
PROPORCION_DESPLAZAMIENTO = 0.5
_LAYOUTS_EN_COLUMNAS = ("proveedores_en_columnas", "mixto")

_NUMERO = re.compile(r"\d[\d.,]*")
_NUMERO_CON_ESPACIOS = re.compile(r"\d{1,3}(?:[  ]\d{3})+(?:[.,]\d+)?")
_AMBIGUO = re.compile(r"\d{1,3}[.,]\d{3}")
# A "$" cell whose digits the PDF text split with a space ("$ 2 95,00", "$ 4 9.900,00": Faltas Ocasa,
# task 2.8): joined only when the result is a price with decimal comma.
_PRECIO_PARTIDO = re.compile(r"\$\s*(\d[\d. ]*,\d{2})(?!\d)")
_PRECIO_CON_COMA = re.compile(r"\d{1,3}(?:\.\d{3})+,\d{2}|\d+,\d{2}")

ClaveRenglon = tuple[Optional[str], str]   # (hoja, normalized renglon)


def _advertencia(tipo: str, bloque: Optional[int], renglon: Optional[str], detalle: str) -> Problema:
    return Problema(tipo=tipo, severidad="advertencia", bloque=bloque, renglon=renglon, detalle=detalle)


def _renglon_de(oferta: OfertaExtraida) -> Optional[str]:
    return normalizar_renglon(oferta.renglon) if oferta.renglon.strip() else None


def _donde(renglon: Optional[str], hoja: Optional[str] = None) -> str:
    donde = f"el renglón {renglon}" if renglon else "un renglón sin número"
    return f"{donde} (hoja {hoja})" if hoja else donde


def _lecturas(numero: str) -> set[int]:
    """Cents of every Argentine reading of one written number: "1.234" and "1,234" are ambiguous
    (thousands or decimal) and give both; "1.234,56" and "1234.56" give one."""
    texto = re.sub(r"[$€\s*]|USD|ARS", "", numero).strip(".,")
    lecturas = set()
    centavos = _precio_en_centavos(texto)
    if centavos is not None:
        lecturas.add(centavos)
    if _AMBIGUO.fullmatch(texto):
        lecturas.add(int(re.sub(r"[.,]", "", texto)) * 100)
    return lecturas


def _normalizar(texto: str) -> str:
    """Accents stripped, casefold, whitespace collapsed."""
    sin_acentos = "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))
    return " ".join(sin_acentos.casefold().split())


def _palabras(normalizado: str) -> list[str]:
    return re.findall(r"\w+", normalizado)


class _Fuente:
    """The block's source text (texto + contexto), read once for every offer."""

    def __init__(self, bloque: Bloque) -> None:
        texto = f"{bloque.texto}\n{bloque.contexto}"
        self.normal = _normalizar(texto)
        self.escrito = " ".join(texto.split())
        self.palabras = _palabras(self.normal)
        self.vocabulario = set(self.palabras)
        self.precios: set[int] = set()
        for patron in (_NUMERO, _NUMERO_CON_ESPACIOS):
            for encontrado in patron.finditer(texto):
                self.precios |= _lecturas(encontrado.group())
        for encontrado in _PRECIO_PARTIDO.finditer(texto):
            junto = re.sub(r"\s", "", encontrado.group(1))
            if _PRECIO_CON_COMA.fullmatch(junto):
                self.precios |= _lecturas(junto)

    def ancla(self, valor: str) -> bool:
        """A normalized substring of the text, or 85% of its words in one window of as many words."""
        normal = _normalizar(valor)
        if normal in self.normal:
            return True
        palabras = _palabras(normal)
        minimo = UMBRAL_PALABRAS_ANCLAJE * len(palabras)
        if sum(p in self.vocabulario for p in palabras) < minimo:
            return False
        buscadas = Counter(palabras)
        for inicio in range(max(1, len(self.palabras) - len(palabras) + 1)):
            ventana = Counter(self.palabras[inicio:inicio + len(palabras)])
            if sum((buscadas & ventana).values()) >= minimo:
                return True
        return False

    def ancla_precio(self, precio: str) -> bool:
        """The price as written ("3 .210,00": whitespace collapsed, "*" dropped) in the text, not
        inside a longer number."""
        escrito = " ".join(precio.replace("*", "").split())
        patron = rf"(?<![\d.,]){re.escape(escrito)}(?!\d|[.,]\d)"
        return bool(escrito) and re.search(patron, self.escrito) is not None


def validar_anclaje(
    bloque: Bloque, resultado: ResultadoBloque, documento: Optional[ContextoDocumento] = None,
) -> ResultadoRegla:
    """One warning per offer field (price, brand, provider) that is not in the block's text."""
    if not bloque.texto.strip():
        return _skip("anclaje", "el bloque no tiene texto fuente", "advertencia")
    fuente, indice = _Fuente(bloque), resultado.bloque
    problemas = []
    for oferta in resultado.ofertas:
        if documento and documento.excluida(oferta):
            continue
        renglon = _renglon_de(oferta)
        donde, proveedor = _donde(renglon), oferta.proveedor or "sin nombre"
        lecturas = _lecturas(oferta.precio)
        if lecturas and not lecturas & fuente.precios and not fuente.ancla_precio(oferta.precio):
            problemas.append(_advertencia(
                "anclaje", indice, renglon,
                f"El precio {oferta.precio!r} del proveedor {proveedor} en {donde} no aparece en el texto "
                f"del bloque {indice}",
            ))
        marca = _palabras(_normalizar(oferta.marca)) and normalizar_marca(oferta.marca) != SIN_MARCA
        if marca and not fuente.ancla(oferta.marca):
            problemas.append(_advertencia(
                "anclaje", indice, renglon,
                f"La marca {oferta.marca!r} del proveedor {proveedor} en {donde} no aparece en el texto "
                f"del bloque {indice}",
            ))
        escrito = _palabras(_normalizar(oferta.proveedor)) and not es_proveedor_generado(oferta.proveedor)
        if escrito and documento and _clave_de_lista(oferta.proveedor) in documento.claves_de_proveedores:
            escrito = False
        if escrito and not fuente.ancla(oferta.proveedor):
            problemas.append(_advertencia(
                "anclaje", indice, renglon,
                f"El proveedor {oferta.proveedor!r} de {donde} no aparece en el texto del bloque {indice}",
            ))
    return _resultado("anclaje", problemas, "advertencia")


def validar_proveedor_fuera_de_lista(
    bloque: Bloque, resultado: ResultadoBloque, perfil: PerfilEstructura,
) -> ResultadoRegla:
    """One warning per provider and renglon whose key is in neither the profile's nor the block's list."""
    lista = {_clave_de_lista(nombre) for nombre in [*perfil.proveedores, *(bloque.proveedores or [])]} - {""}
    if not lista:
        return _skip("proveedor_fuera_de_lista", "ni el perfil ni el bloque tienen lista de proveedores", "advertencia")
    indice, vistos, problemas = resultado.bloque, set(), []
    for oferta in resultado.ofertas:
        clave, renglon = _clave_de_lista(oferta.proveedor), _renglon_de(oferta)
        if clave in lista or (clave, renglon) in vistos or es_proveedor_generado(oferta.proveedor):
            continue
        vistos.add((clave, renglon))
        problemas.append(_advertencia(
            "proveedor_fuera_de_lista", indice, renglon,
            f"El proveedor {oferta.proveedor!r} de {_donde(renglon)} del bloque {indice} no está en la lista "
            f"de proveedores del documento",
        ))
    return _resultado("proveedor_fuera_de_lista", problemas, "advertencia")


def _por_renglon(ofertas: Sequence[OfertaProcesada]) -> dict[ClaveRenglon, list[OfertaProcesada]]:
    """Included, non-alternative offers grouped by sheet and renglon, in order."""
    grupos: dict[ClaveRenglon, list[OfertaProcesada]] = {}
    for oferta in ofertas:
        if oferta.incluida and not oferta.alt:
            grupos.setdefault((oferta.hoja, normalizar_renglon(oferta.renglon)), []).append(oferta)
    return grupos


def validar_escala_precio(
    ofertas: Sequence[OfertaProcesada], bloques: Mapping[ClaveRenglon, int],
) -> ResultadoRegla:
    """With 3+ offers in a renglon, one warning per price >= 10x its median or <= median / 10 (CO-11:
    the offer stays; it may be a price per box)."""
    grupos = {clave: grupo for clave, grupo in _por_renglon(ofertas).items() if len(grupo) >= MINIMO_OFERTAS_ESCALA}
    if not grupos:
        return _skip("escala_precio", f"ningún renglón tiene {MINIMO_OFERTAS_ESCALA} ofertas para comparar", "advertencia")
    problemas = []
    for (hoja, renglon), grupo in grupos.items():
        precios = [(oferta, _precio_en_centavos(oferta.precio_normalizado)) for oferta in grupo]
        precios = [(oferta, centavos) for oferta, centavos in precios if centavos is not None]
        if len(precios) < MINIMO_OFERTAS_ESCALA:
            continue
        mediana = statistics.median(centavos for _, centavos in precios)
        for oferta, centavos in precios:
            if centavos >= FACTOR_ESCALA * mediana or centavos * FACTOR_ESCALA <= mediana:
                problemas.append(_advertencia(
                    "escala_precio", bloques.get((hoja, renglon)), renglon,
                    f"El precio {oferta.precio_normalizado} del proveedor {oferta.proveedor} en "
                    f"{_donde(renglon, hoja)} está a {FACTOR_ESCALA} veces o más de la mediana del renglón "
                    f"({mediana / 100:.2f}): posible total en vez de unitario o precio por caja",
                ))
    return _resultado("escala_precio", problemas, "advertencia")


def _pares_contiguos(
    grupos: dict[ClaveRenglon, list[OfertaProcesada]], perfil: PerfilEstructura, bloques: Mapping[ClaveRenglon, int],
) -> list[Problema]:
    nombres: dict[str, str] = {}
    for nombre in perfil.proveedores:
        if _clave_de_lista(nombre):
            nombres.setdefault(_clave_de_lista(nombre), nombre)
    orden = list(nombres)
    precios: dict[ClaveRenglon, dict[str, set[int]]] = {}
    for clave, grupo in grupos.items():
        for oferta in grupo:
            centavos = _precio_en_centavos(oferta.precio_normalizado)
            if centavos is not None:
                precios.setdefault(clave, {}).setdefault(_clave_de_lista(oferta.proveedor), set()).add(centavos)
    problemas = []
    for a, b in zip(orden, orden[1:]):
        compartidos = [clave for clave, del_renglon in precios.items() if a in del_renglon and b in del_renglon]
        iguales = [clave for clave in compartidos if precios[clave][a] & precios[clave][b]]
        if len(iguales) < MINIMO_RENGLONES_DESPLAZAMIENTO or len(iguales) < PROPORCION_DESPLAZAMIENTO * len(compartidos):
            continue
        problemas += [
            _advertencia(
                "desplazamiento", bloques.get((hoja, renglon)), renglon,
                f"Posible desplazamiento de columnas: {nombres[a]} y {nombres[b]} (contiguos) tienen el mismo "
                f"precio en {_donde(renglon, hoja)}, y en {len(iguales)} de los {len(compartidos)} renglones "
                f"que cotizan los dos",
            )
            for hoja, renglon in iguales
        ]
    return problemas


def validar_desplazamiento(
    ofertas: Sequence[OfertaProcesada], perfil: PerfilEstructura, bloques: Mapping[ClaveRenglon, int],
) -> ResultadoRegla:
    """Contiguous providers with equal prices in many renglones (providers in columns only)."""
    grupos = _por_renglon(ofertas)
    if not grupos:
        return _skip("desplazamiento", "no hay ofertas incluidas", "advertencia")
    problemas = _pares_contiguos(grupos, perfil, bloques) if perfil.layout in _LAYOUTS_EN_COLUMNAS else []
    return _resultado("desplazamiento", problemas, "advertencia")


def validar_advertencias_bloque(
    bloque: Bloque, resultado: ResultadoBloque, perfil: PerfilEstructura,
    documento: Optional[ContextoDocumento] = None,
) -> list[ResultadoRegla]:
    """The per-block warning rules, in order anclaje, proveedor fuera de lista."""
    return [
        validar_anclaje(bloque, resultado, documento),
        validar_proveedor_fuera_de_lista(bloque, resultado, perfil),
    ]


def validar_advertencias_ofertas(
    ofertas: Sequence[OfertaProcesada], perfil: PerfilEstructura, bloques: Mapping[ClaveRenglon, int],
) -> list[ResultadoRegla]:
    """The warning rules on the merged post-processed offers (design 3.7), in order escala de precio,
    desplazamiento. bloques maps (hoja, renglon) to the block index named in each problem."""
    return [validar_escala_precio(ofertas, bloques), validar_desplazamiento(ofertas, perfil, bloques)]


# ---------------------------------------------------------------------------
# Columna corrida (task 2.2d)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ColumnaCorrida:
    """An offer whose price is not in its provider's column of the block's table (task 2.2d)."""

    oferta: OfertaExtraida
    renglon: str                    # normalized
    proveedor: str                  # the provider of the block's list the offer was matched to
    celdas: tuple[str, ...]         # that provider's cells in the renglon, as written
    destino: Optional[str]          # the one other provider whose column holds the offered price, if one
    celdas_5_destino: tuple[str, ...] = ()   # destino's 5% cells in the renglon (CO-12 gives it that price)


def _centavos_de_celda(texto: str) -> Optional[int]:
    centavos = _precio_en_centavos(texto.replace("*", "")) if texto.strip() else None
    return centavos if centavos is not None and centavos > 0 else None


def _proveedor_del_mapa(nombre: str, nombres: Collection[str]) -> Optional[str]:
    """The provider of the map an offer names: same key, else the only similar one."""
    clave = _clave_de_lista(nombre)
    if not clave:
        return None
    iguales = [otro for otro in nombres if _clave_de_lista(otro) == clave]
    if iguales:
        return iguales[0]
    parecidos = [otro for otro in nombres if claves_parecidas(_clave_de_lista(otro), clave)]
    return parecidos[0] if len(parecidos) == 1 else None


def columnas_corridas(
    bloque: Bloque, resultado: ResultadoBloque, perfil: Optional[PerfilEstructura] = None,
) -> Optional[list[ColumnaCorrida]]:
    """The result's offers whose price none of their provider's cells in the renglon holds (module doc of
    validar_columnas_corridas); None when the block has no column map."""
    proveedores = bloque.proveedores if bloque.proveedores is not None else (perfil.proveedores if perfil else [])
    mapa = celdas_de_proveedores(f"{bloque.contexto}\n{bloque.texto}", list(proveedores), bloque.encabezados_por_bandas,
                                 bloque.columnas_por_posicion)
    if not mapa:
        return None
    corridas = []
    for oferta in resultado.ofertas:
        centavos = _centavos_de_celda(oferta.precio)
        renglon = normalizar_renglon(oferta.renglon)
        celdas: list[CeldaDeProveedor] = mapa.get(renglon, [])
        if centavos is None or not celdas:
            continue
        proveedor = _proveedor_del_mapa(oferta.proveedor, {n for c in celdas for n in c.propietarios})
        if proveedor is None:
            continue
        propias = [c for c in celdas if proveedor in c.propietarios]
        if any(_centavos_de_celda(c.precio) == centavos for c in propias):
            continue
        duenos = {c.dueno for c in celdas
                  if proveedor not in c.propietarios and _centavos_de_celda(c.precio) == centavos}
        destino = next(iter(duenos)) if len(duenos) == 1 else None
        corridas.append(ColumnaCorrida(
            oferta=oferta, renglon=renglon, proveedor=proveedor, celdas=tuple(c.texto for c in propias),
            destino=destino, celdas_5_destino=tuple(c.texto for c in celdas if c.cinco and destino in c.propietarios),
        ))
    return corridas


def _detalle_corrida(corrida: ColumnaCorrida, indice: int) -> str:
    llenas = [c for c in corrida.celdas if c.strip()]
    if not llenas:
        celda = "celda vacía"
    elif len(llenas) == 1:
        celda = f"la celda tiene {llenas[0]}"
    else:
        celda = f"las celdas tienen {' / '.join(llenas)}"
    detalle = (f"El precio {corrida.oferta.precio} del proveedor {corrida.oferta.proveedor} en el renglón "
               f"{corrida.renglon} no está en su columna del bloque {indice} ({celda})")
    return f"{detalle}; ese precio está en la columna de {corrida.destino}" if corrida.destino else detalle


def validar_columnas_corridas(
    bloque: Bloque, resultado: ResultadoBloque, perfil: Optional[PerfilEstructura] = None,
) -> ResultadoRegla:
    """Columna corrida (task 2.2d, error): with the column map of the block's pipe table
    (analizador.celdas_de_proveedores over contexto + texto, the block's provider list or else the
    profile's), one problem per offer with a readable price whose provider has a column and whose renglon
    has a row, when none of the provider's cells there holds the price (cents after rounding the cell
    half-up to 2 decimals: "1318.9999" holds 1319.00; an empty cell holds nothing). The detail names the
    other provider whose column holds the price, when exactly one does. Skip without a map. In a PDF
    table the parser rebuilt by bands (Bloque.encabezados_por_bandas, task 2.2f T4) a cell holds the price
    followed by brand and lab: its price is the cell's first word (CeldaDeProveedor.precio).

    Not a rule of the agent: neither validar_bloque, validar_advertencias_bloque nor
    validar_advertencias_ofertas call it, so it never triggers a reprocess; the orchestrator corrects
    the same findings with correccion_columnas (task 2.2d T5, warnings). scripts/validar_corrida_comparativas
    measures it."""
    corridas = columnas_corridas(bloque, resultado, perfil)
    if corridas is None:
        return _skip("columna_corrida", "el bloque no tiene una tabla con encabezado de sus proveedores")
    indice = resultado.bloque
    return _resultado("columna_corrida", [
        Problema(tipo="columna_corrida", severidad="error", bloque=indice, renglon=corrida.renglon,
                 detalle=_detalle_corrida(corrida, indice))
        for corrida in corridas
    ])

