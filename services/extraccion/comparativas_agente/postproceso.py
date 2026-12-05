"""Deterministic post-process: valid-offer criteria and normalizations (design.md section 3.7,
spec "criterios de oferta válida", task 1.10b).

Pure code, no AI: the model only reports what the document says (marca, nota, alt, desestimada,
adjudicada; design 3.4) and this module decides. aplicar_postproceso returns every offer, the
excluded ones with their motivo_exclusion (they stay in the JSON for review), in input order. A
cell that is not an offer (CO-1) is left out. Each OfertaProcesada keeps the raw offer next to its
normalized price and brand, so the post-process can be re-applied on the result JSON after a
criterion changes, without extracting again; re-applying it gives the same result.

Brand (decision 1.16, strict; task 1.29): the brand is kept only when the document has a Marca,
Laboratorio or Observaciones column, read from its table headers by the parser
(SenalesParser.columna_de_marca, task 1.21). The roles the model names in perfil.columnas never
decide it: they are free text and change with the model (COMPARA CP 30-26 got an invented
"marca" role from gemini-2.5-flash and none from gemini-3.8-flash). A brand inside the
description does not count. The decision is stored in Traza.columna_de_marca, and
reaplicar_postproceso uses it on a stored result.

With a brand column the brand is the cell as written, whitespace collapsed (task 1.33e, decision
"Copiar la celda tal cual"): no first brand, no company suffix, no laboratory picked out of a
product description. The typo map only rewrites a whole cell that is one of its entries.

Adjudication block (task 1.31, decision "Post-proceso determinístico"): when the sheet has one
(analizador.bloque_de_adjudicacion: one row per renglon with the awarded provider, its brand and
its unit price), the block's brand goes only to the awarded offer of the renglon and the other
offers of the renglon are sin marca, whatever brand the model copied onto them. The awarded offer
is the one with the same provider name, else a similar one, else the only one with the same unit
price; without a unique match the renglon is left as it is. The block is stored in
Traza.adjudicaciones for reaplicar_postproceso.

5% columns (CO-12, task 2.0e, user decision 2026-12-03 "Solo el precio con 5%"): when a sheet has a
provider's 5% column (compre santafesino; analizador.precios_de_columnas_5: "<PROVEEDOR> 5%" or a
generic "5% ..." title right after the provider's column), that provider has one offer per renglon,
at the 5% cell's price as shown (never base x 1.05). The provider's own offer keeps its brand and
flags and takes the 5% price; an offer the model read from the 5% column (named "<PROVEEDOR> 5%",
the generic title, or the provider's own name with the 5% price) is merged into it, or becomes it
when the model read no other. The 5% cell of an ALT row is never an offer; ALT, desestimada and
expiry exclusions apply as before. The raw price stays as the model read it, so re-applying gives
the same; the 5% prices are stored in Traza.precios_5 for reaplicar_postproceso.

The rules mirror the ones the expected files of the reference set were built with (tasks 0.1b and
0.1c): the expiry keywords and loose dates of the expiry audit, and the brand typo map, versioned
in marcas_tipeo.json (MARCAS_TIPEO_V<n>). The trace records CRITERIOS_OFERTA_VERSION and
MARCAS_TIPEO_VERSION.
"""

from __future__ import annotations

import json
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Optional, Sequence

from .modelos import (
    Adjudicacion,
    MotivoExclusion,
    OfertaExtraida,
    OfertaProcesada,
    PerfilEstructura,
    Precio5,
    Traza,
)

CRITERIOS_OFERTA_VERSION = "CRITERIOS_OFERTA_V5"
MARCAS_TIPEO_VERSION = "MARCAS_TIPEO_V2"

CRITERIOS_OFERTA_V1 = {
    "CO-1": "Celda sin precio, con precio 0 o 'no cotiza': no es oferta",
    "CO-2": "Oferta alternativa (ALT): excluida (alt), salvo la adjudicada en una planilla de (pre)adjudicación",
    "CO-3": "Dos precios del mismo proveedor en la misma fila sin rótulo ALT: el primero; el segundo es alt",
    "CO-4": "Oferta desestimada o rechazada en el documento: excluida (desestimada)",
    "CO-5": "Texto propio de la oferta con VTO, VENC, vencimiento, SIN CANJE o SIN DEVOLUCION: excluida (vencimiento)",
    "CO-6": "Fecha suelta en la observación del proveedor o precio con *: excluida (vencimiento)",
    "CO-7": "'+ de 1 año', notas de renglón, descripción y encabezados no cuentan para CO-5/CO-6",
    "CO-8": "Primer precio excluido por vencimiento y otro precio en la misma fila: el segundo es la oferta",
    "CO-9": "Fila de proveedor repetida en un renglón que copia el precio de un renglón vecino: excluida (duplicada)",
    "CO-10": "Renglón con cantidad 0 o 'no se compra': sus ofertas se incluyen",
    "CO-11": "Precio muy lejos del resto del renglón: se incluye tal cual (advertencia de escala aparte)",
}

# V2 (task 1.31): V1 plus the brand of an adjudication block.
CRITERIOS_OFERTA_V2 = {
    **CRITERIOS_OFERTA_V1,
    "MARCA-ADJUDICACION": (
        "Hoja con bloque de adjudicación (una fila por renglón con proveedor adjudicado, marca y precio "
        "unitario, después de las columnas de proveedor): la marca del bloque va solo a la oferta del "
        "adjudicado (mismo nombre, nombre parecido o único precio igual) y las demás del renglón quedan "
        "sin marca; sin adjudicado único el renglón no cambia"
    ),
}

# V3 (task 1.30, FARMACIA): V2 plus CO-4b.
CRITERIOS_OFERTA_V3 = {
    **CRITERIOS_OFERTA_V2,
    "CO-4b": (
        "Todas las ofertas de un renglón (de la misma hoja, de 2 o más proveedores) desestimadas: es una nota "
        "del renglón que no rechaza a ningún proveedor, CO-4 no se aplica y valen las demás reglas"
    ),
}

# V4 (task 2.0e, FARMACIA and 34-26): V3 plus CO-12.
CRITERIOS_OFERTA_V4 = {
    **CRITERIOS_OFERTA_V3,
    "CO-12": (
        "Proveedor con columna 5% (compre santafesino: '<PROVEEDOR> 5%' o título genérico '5% ...' a "
        "continuación de su columna, en una planilla): una sola oferta por renglón, con el precio de la celda 5% "
        "tal como se ve (nunca base x 1,05), marca y demás datos de su oferta base; la oferta leída de la columna "
        "5% se une a la del proveedor. La celda 5% de una fila ALT no es oferta; ALT, desestimada y vencimiento "
        "como siempre"
    ),
}

# V5 (comparativas CO-3, user decision 2026-12-04 "EN EL CASO QUE COTICEN DOS MARCAR Y NO SE REFIERA A UNA
# ALTERNATIVA VA LA MAS BARATA"): V4 with CO-3 rewritten, two brands of one provider keep the cheapest.
CRITERIOS_OFERTA_V5 = {
    **CRITERIOS_OFERTA_V4,
    "CO-3": (
        "Dos o más precios del mismo proveedor en la misma fila sin rótulo ALT: la adjudicada si la hay; si no, "
        "con dos o más marcas distintas (sin contar 'sin marca', sin distinguir mayúsculas) va la más barata; con "
        "la misma marca o sin marca, el primero. Los demás son alt"
    ),
}

SIN_MARCA = "sin marca"
_RUTA_MAPA = Path(__file__).with_name("marcas_tipeo.json")

# Price texts that are no offer, besides the profile's no_cotiza (as the extractor's _SIN_PRECIO).
_NO_COTIZA = {"", "-", "n/a", "no cotiza", "sin precio", "s/p"}

# Expiry keywords of the expiry audit, tolerant to dots and spaces: VTO, V.T.O., VCTO, Vto:, VENC*,
# V/<date>, SIN or S/ CANJE, SIN or S/ DEVOLUCION (CORTO VENC* is covered by VENC).
_VENCIMIENTO = re.compile(
    r"(?<![A-Z])V\s*\.?\s*C?\s*\.?\s*T\s*\.?\s*O(?![A-Z])"
    r"|(?<![A-Z])VENC"
    r"|(?<![A-Z])V\s*/\s*\d{1,2}\s*[/.-]\s*\d{2,4}"
    r"|S(?:IN|/)\s*DEVOLUCI|S(?:IN|/)\s*CANJE",
    re.IGNORECASE,
)
# Loose dates of the expiry audit: d/m/yy(yy), or m/yy(yy) with a 2020s year ("10/26", "7/2027").
_FECHA = re.compile(
    r"(?<![\d/])(?:0?[1-9]|[12]\d|3[01])\s*/\s*(?:0?[1-9]|1[0-2])\s*/\s*(?:20)?\d\d(?![\d/])"
    r"|(?<![\d/(])(?:0?[1-9]|1[0-2])\s*/\s*(?:20[2-3]\d|2[5-9]|30)(?![\d/])"
)
# "+ de 1 año", optionally after an expiry keyword ("VTO + de 1 año"): a long expiry (CO-7).
_MAS_DE_UN_ANO = re.compile(
    r"(?:(?<![A-Z])V\s*\.?\s*C?\s*\.?\s*T\s*\.?\s*O\.?|(?<![A-Z])VENC\w*\.?)?\s*:?\s*"
    r"\+\s*DE\s*(?:1|UN)\s*A[ÑN]OS?",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Brand
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _cargar_mapa() -> tuple[dict[str, str], frozenset[str], frozenset[str]]:
    """(typo and short-form map with upper-case keys, "no brand" texts, brands with a separator;
    the last one is unused since task 1.33e, which no longer splits a cell)."""
    datos = json.loads(_RUTA_MAPA.read_text(encoding="utf-8"))
    if datos.get("version") != MARCAS_TIPEO_VERSION:
        raise ValueError(f"{_RUTA_MAPA.name}: versión {datos.get('version')!r}, se esperaba {MARCAS_TIPEO_VERSION}")
    crudo = {_clave(k): v for seccion in ("tipeos", "forma_corta") for k, v in datos[seccion].items()}
    mapa = {}
    for clave, destino in crudo.items():
        vistos = {clave}
        while _clave(destino) in crudo and _clave(destino) not in vistos:  # A -> B -> C gives A -> C
            vistos.add(_clave(destino))
            destino = crudo[_clave(destino)]
        mapa[clave] = destino
    return (
        mapa,
        frozenset(_clave(t) for t in datos["sin_marca"]),
        frozenset(_clave(t) for t in datos["una_marca"]),
    )


def _clave(texto: str) -> str:
    return " ".join(texto.split()).upper()


def mapa_de_marcas() -> dict[str, str]:
    """The versioned brand map (typos and short forms), upper-case cell -> brand."""
    return dict(_cargar_mapa()[0])


def normalizar_marca(cruda: str) -> str:
    """Brand of a brand cell (task 1.33e, "Copiar la celda tal cual"): the cell as written with its
    whitespace collapsed; the map entry when the whole cell is one (typo or short form); sin marca
    when it is empty or a "no brand" text. A map key inside a longer cell is left as written.
    Case is kept as written except where the map corrects it."""
    mapa, sin_marca, _ = _cargar_mapa()
    texto = " ".join(cruda.split())
    clave = texto.upper()
    if not texto or clave in sin_marca:
        return SIN_MARCA
    return mapa.get(clave, texto)


def columna_de_marca_guardada(traza: Traza, ofertas: Sequence[OfertaProcesada]) -> bool:
    """Brand decision of a stored result: Traza.columna_de_marca. A result stored before task 1.29
    has none; its decision is the one its stored brands show (any brand other than sin marca), so
    re-applying keeps them as they were. The profile's roles are never read."""
    if traza.columna_de_marca is not None:
        return traza.columna_de_marca
    return any(oferta.marca_normalizada != SIN_MARCA for oferta in ofertas)


# ---------------------------------------------------------------------------
# Adjudication block (task 1.31)
# ---------------------------------------------------------------------------

def _distancia_maxima_uno(a: str, b: str) -> bool:
    """Edit distance of a and b is at most 1."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    corto, largo = (a, b) if len(a) < len(b) else (b, a)
    return any(largo[:i] + largo[i + 1:] == corto for i in range(len(largo)))


def claves_parecidas(a: str, b: str) -> bool:
    """Two provider keys (extractor._clave_proveedor) name the same provider written differently:
    one starts with the other (KELLERHOF/KELLERHOFF, COMPAÑIA FARMAC/COMPAÑIA FARMACEUTICA), one
    letter apart, or the words of one are all in the other (RIGONI/RIGONI (LABELEC)). Equal keys
    are not "similar": the caller checks them first."""
    if not a or not b or a == b:
        return False
    corto, largo = sorted((a, b), key=len)
    if len(corto) >= 4 and largo.startswith(corto):
        return True
    if len(corto) >= 5 and _distancia_maxima_uno(a, b):
        return True
    return set(corto.split()) <= set(largo.split())


def _clave_proveedor(nombre: str) -> str:
    from .extractor import _clave_proveedor as clave  # noqa: PLC0415 - extractor imports this module
    return clave(nombre)


def _clave_renglon(renglon: str) -> str:
    from .extractor import normalizar_renglon  # noqa: PLC0415 - extractor imports this module
    return normalizar_renglon(renglon)


def _adjudicada(candidatas: list[int], ofertas: Sequence[OfertaProcesada], adjudicacion: Adjudicacion) -> Optional[int]:
    """Index of the awarded offer among candidatas (one renglon of one sheet), or None when it is
    not unique: same provider key, else a similar key, else the same unit price; several
    by name are told apart by the price."""
    precio = _precio_en_centavos(adjudicacion.precio)
    clave = _clave_proveedor(adjudicacion.proveedor)
    por_precio = [i for i in candidatas if _precio_en_centavos(ofertas[i].precio_normalizado) == precio]
    for coincide in (
        lambda otra: otra == clave,
        lambda otra: claves_parecidas(otra, clave),
    ):
        por_nombre = [i for i in candidatas if coincide(_clave_proveedor(ofertas[i].proveedor))]
        if len(por_nombre) == 1:
            return por_nombre[0]
        if por_nombre:
            mismas = [i for i in por_nombre if i in por_precio]
            return mismas[0] if len(mismas) == 1 else None
    return por_precio[0] if len(por_precio) == 1 else None


def _marca_de_adjudicacion(
    ofertas: list[OfertaProcesada], adjudicaciones: Sequence[Adjudicacion],
) -> list[OfertaProcesada]:
    """The block's brand only on the awarded offer of each renglon, sin marca on the others; a
    renglon without a unique awarded offer, or without a block row, is left as it is."""
    por_renglon: dict[tuple[Optional[str], str], list[int]] = {}
    for i, oferta in enumerate(ofertas):
        por_renglon.setdefault((oferta.hoja, _clave_renglon(oferta.renglon)), []).append(i)
    salida = list(ofertas)
    for adjudicacion in adjudicaciones:
        candidatas = por_renglon.get((adjudicacion.hoja, _clave_renglon(adjudicacion.renglon)), [])
        elegida = _adjudicada(candidatas, ofertas, adjudicacion)
        if elegida is None:
            continue
        for i in candidatas:
            marca = normalizar_marca(adjudicacion.marca) if i == elegida else SIN_MARCA
            salida[i] = salida[i].model_copy(update={"marca_normalizada": marca})
    return salida


# ---------------------------------------------------------------------------
# 5% columns (CO-12, task 2.0e)
# ---------------------------------------------------------------------------

_TITULO_5_GENERICO = re.compile(r"5\s*%")
_TITULO_5_CON_NOMBRE = re.compile(r"(.*?\S)\s*(?<![\d.,])5\s*%", re.DOTALL)


def nombre_de_columna_5(titulo: str) -> Optional[str]:
    """Provider key a 5% column title names: '' for a generic title ('5% (NO ADHIERE LEY COMPRE
    SANTAFESINO)'), the key of the rest for '<PROVEEDOR> 5%' ('VI FARMA 5%' -> 'vi farma'); None for
    any other text ('DEXTROSA 5% x 500', '0,5%', 'VI FARMA')."""
    texto = titulo.strip()
    if _TITULO_5_GENERICO.match(texto):
        return ""
    con_nombre = _TITULO_5_CON_NOMBRE.fullmatch(texto)
    if con_nombre is None:
        return None
    clave = _clave_proveedor(con_nombre.group(1))
    return clave or None


def _mismo_proveedor(a: str, b: str) -> bool:
    return a == b or claves_parecidas(a, b)


def _precio_5_del_proveedor(precios: Sequence[Precio5], clave: str, alt: bool) -> Optional[Precio5]:
    """The unique 5% cell of the provider (same key, else a similar one) among one renglon's cells."""
    for coincide in (lambda otra: otra == clave, lambda otra: claves_parecidas(otra, clave)):
        propios = [p for p in precios if p.alt == alt and coincide(_clave_proveedor(p.proveedor))]
        if propios:
            return propios[0] if len(propios) == 1 else None
    return None


def _celda_5_leida(oferta: OfertaExtraida, nombre: str, precios: Sequence[Precio5]) -> Optional[Precio5]:
    """The 5% cell an offer named after a 5% column was read from: by the provider it names (told
    apart by the price when it has an ALT cell too), or by its unique price for a generic title."""
    centavos = _precio_en_centavos(oferta.precio.replace("*", ""))
    mismo_precio = [p for p in precios if _precio_en_centavos(p.precio) == centavos]
    if nombre:
        propios = [p for p in precios if _mismo_proveedor(_clave_proveedor(p.proveedor), nombre)]
        por_precio = [p for p in propios if p in mismo_precio]
        if len(por_precio) == 1:
            return por_precio[0]
        principales = [p for p in propios if not p.alt]
        return principales[0] if len(principales) == 1 else None
    return mismo_precio[0] if len(mismo_precio) == 1 else None


def _precios_5(
    ofertas: Sequence[OfertaExtraida], precios_5: Sequence[Precio5],
) -> list[tuple[OfertaExtraida, Optional[str]]]:
    """CO-12: each offer with the 5% price that replaces its own (None: as read); the offers read
    from a 5% column are merged into their provider's (left out) or, when the provider has no other,
    become its offer (renamed). Offers of renglones without 5% cells are left as they are."""
    por_renglon: dict[tuple[Optional[str], str], list[Precio5]] = {}
    for precio in precios_5:
        por_renglon.setdefault((precio.hoja, _clave_renglon(precio.renglon)), []).append(precio)

    def celdas(oferta: OfertaExtraida) -> list[Precio5]:
        return por_renglon.get((oferta.hoja, _clave_renglon(oferta.renglon)), [])

    # The 5% cells whose provider has an offer of its own (not read from a 5% column, not ALT).
    con_oferta_propia = {
        id(precio)
        for oferta in ofertas
        if not oferta.alt and celdas(oferta) and nombre_de_columna_5(oferta.proveedor) is None
        for precio in [_precio_5_del_proveedor(celdas(oferta), _clave_proveedor(oferta.proveedor), alt=False)]
        if precio is not None
    }
    con_precio_5: set[int] = set()
    salida: list[tuple[OfertaExtraida, Optional[str]]] = []
    for oferta in ofertas:
        del_renglon = celdas(oferta)
        nombre = nombre_de_columna_5(oferta.proveedor) if del_renglon else None
        if not del_renglon or (nombre is None and oferta.alt):
            salida.append((oferta, None))
            continue
        if nombre is None:
            precio = _precio_5_del_proveedor(del_renglon, _clave_proveedor(oferta.proveedor), alt=False)
            if precio is None:
                salida.append((oferta, None))
            elif id(precio) not in con_precio_5:
                con_precio_5.add(id(precio))
                salida.append((oferta, precio.precio))
            elif _precio_en_centavos(oferta.precio.replace("*", "")) != _precio_en_centavos(precio.precio):
                salida.append((oferta, None))   # another price of the provider: CO-3 as before
            continue
        precio = _celda_5_leida(oferta, nombre, del_renglon)
        if precio is None:
            salida.append((oferta, None))
        elif not precio.alt and id(precio) not in con_oferta_propia and id(precio) not in con_precio_5:
            con_precio_5.add(id(precio))
            salida.append((oferta.model_copy(update={"proveedor": precio.proveedor}), precio.precio))
    return salida


# ---------------------------------------------------------------------------
# Price
# ---------------------------------------------------------------------------

def _precio_en_centavos(texto: str) -> Optional[int]:
    """Price in cents, half-up (same reading as scripts/medir_comparativas.precio_centavos)."""
    texto = re.sub(r"[$€\s]|USD|ARS", "", texto)
    if "," in texto and "." in texto:
        decimal = "," if texto.rfind(",") > texto.rfind(".") else "."
        texto = texto.replace("." if decimal == "," else ",", "").replace(",", ".")
    elif texto.count(",") == 1:
        texto = texto.replace(",", ".")
    elif texto.count(",") > 1 or texto.count(".") > 1:
        texto = texto.replace(",", "").replace(".", "")
    try:
        return int((Decimal(texto) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except InvalidOperation:
        return None


def _leer_precio(crudo: str, no_cotiza: set[str]) -> tuple[Optional[str], bool]:
    """(price with 2 decimals, or None if the cell is no offer; whether it is marked with *)."""
    texto = crudo.strip()
    if texto.casefold() in no_cotiza:
        return None, False
    asterisco = "*" in texto
    centavos = _precio_en_centavos(texto.replace("*", ""))
    if centavos is None or centavos <= 0:
        return None, asterisco
    return f"{Decimal(centavos) / 100:.2f}", asterisco


def _textos_no_cotiza(perfil: PerfilEstructura) -> set[str]:
    return _NO_COTIZA | {t.strip().casefold() for t in perfil.no_cotiza}


def es_oferta(precio: str, perfil: PerfilEstructura) -> bool:
    """CO-1 on a raw price: False for no price, price 0 or a "no cotiza" text. The extractor
    drops those cells with this same reading, so it keeps the price as written ("57*")."""
    return _leer_precio(precio, _textos_no_cotiza(perfil))[0] is not None


def precio_ilegible(precio: str, perfil: PerfilEstructura) -> bool:
    """A raw price that is neither a price nor a no-offer text (empty or "no cotiza"): the
    esquema validator's "precio no numérico" (task 2.1). Price 0 or negative is readable."""
    texto = precio.strip()
    if not texto or texto.casefold() in _textos_no_cotiza(perfil):
        return False
    return _precio_en_centavos(texto.replace("*", "")) is None


# ---------------------------------------------------------------------------
# Criteria
# ---------------------------------------------------------------------------

def _es_vencimiento(oferta: OfertaExtraida, asterisco: bool) -> bool:
    # CO-7: "+ de 1 año" is no expiry. Renglon notes, the buyer's description and document
    # headers never reach marca or nota (design 3.4), so only the offer's own text is read.
    marca = _MAS_DE_UN_ANO.sub(" ", oferta.marca)
    nota = _MAS_DE_UN_ANO.sub(" ", oferta.nota)
    # CO-5: the offer's own text (brand or remark) mentions an expiry, with or without a date.
    if _VENCIMIENTO.search(marca) or _VENCIMIENTO.search(nota):
        return True
    # CO-6: a loose date in the provider's remark, or a price marked with * as short expiry.
    return asterisco or bool(_FECHA.search(nota))


def _motivo_propio(oferta: OfertaExtraida, asterisco: bool) -> Optional[MotivoExclusion]:
    """Exclusion that depends on the offer alone."""
    # CO-4: an offer rejected in the document.
    if oferta.desestimada:
        return "desestimada"
    # CO-2: an alternative offer, unless it is the awarded one in a (pre)adjudication sheet (in an
    # adjudication report every offer is the awarded one).
    if oferta.alt and not oferta.adjudicada:
        return "alt"
    if _es_vencimiento(oferta, asterisco):
        return "vencimiento"
    return None


def aplicar_postproceso(
    ofertas: Sequence[OfertaExtraida], perfil: PerfilEstructura, *, columna_de_marca: bool,
    adjudicaciones: Sequence[Adjudicacion] = (), precios_5: Sequence[Precio5] = (),
) -> list[OfertaProcesada]:
    """Apply CRITERIOS_OFERTA_V5 and the normalizations to the joined offers (module doc).

    adjudicaciones: the sheet's adjudication block (SenalesParser.adjudicaciones, task 1.31); its
    brand goes only to the awarded offer of each renglon. Empty: no such rule.

    precios_5: the cells of the providers' 5% columns (SenalesParser.precios_5, task 2.0e); CO-12
    leaves those providers one offer at the 5% price. Empty: no such rule, the output is as before.

    columna_de_marca: the parser saw a Marca/Laboratorio/Observaciones header cell in the
    document (SenalesParser, tasks 1.21 and 1.29). The brand is normalized when it is True and
    is sin marca otherwise, whatever the roles of perfil.columnas. Required, with no default: the
    caller passes the parser signal or, on a stored result, its stored decision
    (reaplicar_postproceso).

    CO-10 (renglon with quantity 0 or not bought) and CO-11 (price far from the rest) never
    exclude: those offers are processed as any other, with their price as written.
    """
    no_cotiza = _textos_no_cotiza(perfil)

    # CO-12: a provider with a 5% column has one offer, at the 5% price.
    entrada = _precios_5(ofertas, precios_5) if precios_5 else [(oferta, None) for oferta in ofertas]

    # CO-1: no price, price 0 or "no cotiza" is no offer.
    leidas: list[tuple[OfertaExtraida, str, bool]] = []
    for oferta, precio_5 in entrada:
        precio, asterisco = _leer_precio(oferta.precio, no_cotiza)
        if precio is not None:
            leidas.append((oferta, precio_5 or precio, asterisco))

    # CO-4b: when every offer of a renglon (per sheet, from 2+ providers) is desestimada, the
    # rejection is a note on the renglon ("SE DESESTIMA POR PROVISION CENTRAL"), not on an offer.
    por_renglon: dict[tuple[Optional[str], str], list[OfertaExtraida]] = {}
    for oferta, _, _ in leidas:
        por_renglon.setdefault((oferta.hoja, oferta.renglon), []).append(oferta)
    nota_de_renglon = {
        clave for clave, del_renglon in por_renglon.items()
        if all(o.desestimada for o in del_renglon) and len({o.proveedor for o in del_renglon}) >= 2
    }
    validas: list[tuple[OfertaExtraida, str, Optional[MotivoExclusion]]] = []
    for oferta, precio, asterisco in leidas:
        propia = oferta
        if (oferta.hoja, oferta.renglon) in nota_de_renglon:
            propia = oferta.model_copy(update={"desestimada": False})
        validas.append((oferta, precio, _motivo_propio(propia, asterisco)))

    # A renglon is (sheet, number): numbering restarts in each sheet of a workbook (task 1.30), so
    # CO-3 groups and CO-9 neighbors stay inside one sheet. PDF and HTML offers have hoja None.
    renglones: list[tuple[Optional[str], str]] = list(dict.fromkeys((o.hoja, o.renglon) for o, _, _ in validas))
    posicion = {renglon: i for i, renglon in enumerate(renglones)}
    precios: dict[tuple[tuple[Optional[str], str], str], set[str]] = {}
    filas: dict[tuple[tuple[Optional[str], str], str], list[int]] = {}
    for i, (oferta, precio, _) in enumerate(validas):
        clave = ((oferta.hoja, oferta.renglon), oferta.proveedor)
        precios.setdefault(clave, set()).add(precio)
        filas.setdefault(clave, []).append(i)

    motivos = [motivo for _, _, motivo in validas]
    marcas = [normalizar_marca(o.marca) if columna_de_marca else SIN_MARCA for o, _, _ in validas]
    for (renglon, proveedor), indices in filas.items():
        if len(indices) < 2:
            continue
        # CO-9: a repeated provider row whose price copies the provider's in a neighbor renglon of
        # the same sheet.
        vecinos = [
            renglones[j] for j in (posicion[renglon] - 1, posicion[renglon] + 1)
            if 0 <= j < len(renglones) and renglones[j][0] == renglon[0]
        ]
        copiados = set().union(*(precios.get((vecino, proveedor), set()) for vecino in vecinos))
        for i in indices:
            if motivos[i] is None and validas[i][1] in copiados:
                motivos[i] = "duplicada"
        # CO-3 and CO-8: of the provider's prices left in the row the awarded one is its offer (CO-2);
        # else, with two or more distinct brands, the cheapest (V5, first on a tie); else the first.
        # The others are alt.
        candidatas = [i for i in indices if motivos[i] is None]
        elegida = next((i for i in candidatas if validas[i][0].adjudicada), None)
        if elegida is None and candidatas:
            elegida = candidatas[0]
            if len({m for m in (marcas[i].casefold() for i in candidatas) if m != SIN_MARCA}) >= 2:
                elegida = min(candidatas, key=lambda i: Decimal(validas[i][1]))
        for i in candidatas:
            if i != elegida:
                motivos[i] = "alt"

    procesadas = [
        OfertaProcesada(
            **oferta.model_dump(include=set(OfertaExtraida.model_fields)),
            precio_normalizado=precio,
            marca_normalizada=marca,
            incluida=motivo is None,
            motivo_exclusion=motivo,
        )
        for (oferta, precio, _), marca, motivo in zip(validas, marcas, motivos)
    ]
    return _marca_de_adjudicacion(procesadas, adjudicaciones) if adjudicaciones else procesadas


def reaplicar_postproceso(
    ofertas: Sequence[OfertaProcesada], perfil: PerfilEstructura, traza: Traza,
) -> list[OfertaProcesada]:
    """Re-apply the post-process on a stored result (design 3.7) with its stored brand decision
    (columna_de_marca_guardada), adjudication block (Traza.adjudicaciones, task 1.31) and 5% prices
    (Traza.precios_5, task 2.0e), not the parser signals, which need the document."""
    return aplicar_postproceso(
        ofertas, perfil, columna_de_marca=columna_de_marca_guardada(traza, ofertas),
        adjudicaciones=traza.adjudicaciones, precios_5=traza.precios_5,
    )
