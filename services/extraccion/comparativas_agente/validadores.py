"""Error validators of one block (design.md section 3.6, task 2.1): cobertura, duplicados, esquema.

Each rule is a pure function of a block, its extraction result and the profile, and returns a
ResultadoRegla: pass, fail (with one Problema per finding) or skip when its input is missing,
never fail for lack of data. Wiring into the orchestrator and reprocessing are task 2.3.

- Cobertura: renglones compared on the item number, as the extractor reads it ("R1", "01" and "1"
  are one). Fail for each parsed renglon missing from the result (unless in exentos, the
  unawarded renglones), each result renglon not in the parse (inverse: repeated or invented
  renglones), and each integer missing between two consecutive ascending parsed keys that the
  result lacks too. Skip without parsed renglones, with a parsed key without number, with an
  unextracted part, or when the model returned a renglon without number.
- Duplicados: the same renglon and provider (case, accents and spaces ignored) with different
  values (price in cents or brand), alternatives aside; identical repeats pass (CO-9). Skip when
  numbering restarts by section.
- Esquema: an unreadable price ("precio no numérico") and a renglon without number in a block
  with numbered renglones ("renglón vacío"). Skip when the result has neither renglones nor
  unreadable prices (stored before task 2.1).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Collection, Literal, Optional

from pydantic import BaseModel, Field

from .extractor import _numero_de_renglon, normalizar_renglon
from .modelos import Bloque, OfertaExtraida, PerfilEstructura, Problema, ResultadoBloque
from .postproceso import _precio_en_centavos

Regla = Literal["cobertura", "duplicados", "esquema"]
EstadoRegla = Literal["pass", "fail", "skip"]


class ResultadoRegla(BaseModel):
    """What one rule found on one block."""

    regla: Regla
    estado: EstadoRegla
    severidad: Literal["error", "advertencia"]
    problemas: list[Problema] = Field(default_factory=list)
    motivo_skip: Optional[str] = None


def _resultado(regla: Regla, problemas: list[Problema]) -> ResultadoRegla:
    return ResultadoRegla(regla=regla, estado="fail" if problemas else "pass", severidad="error", problemas=problemas)


def _skip(regla: Regla, motivo: str) -> ResultadoRegla:
    return ResultadoRegla(regla=regla, estado="skip", severidad="error", motivo_skip=motivo)


def _numero(clave: str) -> str:
    """Item number of a renglon key as the extractor reads it ("R1", "01" -> "1"), "" if none."""
    numero = _numero_de_renglon(clave)
    return normalizar_renglon(numero) if numero else ""


def _unicos(valores: list[str]) -> list[str]:
    return list(dict.fromkeys(valores))


# ---------------------------------------------------------------------------
# Cobertura
# ---------------------------------------------------------------------------


def validar_cobertura(bloque: Bloque, resultado: ResultadoBloque, exentos: Collection[str] = ()) -> ResultadoRegla:
    """Parsed renglones against the result's, both ways, and numbering gaps (module doc)."""
    if not bloque.renglones:
        return _skip("cobertura", "el bloque no tiene renglones parseados")
    parseados = [_numero(clave) for clave in bloque.renglones]
    sin_numero = [clave for clave, numero in zip(bloque.renglones, parseados) if not numero]
    if sin_numero:
        return _skip("cobertura", f"renglón parseado sin número: {sin_numero[0]!r}")
    if any(p.tipo == "bloque_sin_extraer" for p in resultado.problemas):
        return _skip("cobertura", "el bloque tiene una parte sin extraer (bloque_sin_extraer)")
    crudos = resultado.renglones if resultado.renglones is not None else [o.renglon for o in resultado.ofertas]
    devueltos = [_numero(crudo) for crudo in crudos]
    if not all(devueltos):
        return _skip("cobertura", "el modelo devolvió un renglón sin número")

    indice = resultado.bloque
    en_parseo, en_resultado = set(parseados), set(devueltos)
    libres = en_resultado | {_numero(e) or normalizar_renglon(e) for e in exentos}
    problemas = [
        Problema(tipo="cobertura", severidad="error", bloque=indice, renglon=numero,
                 detalle=f"Falta el renglón {numero} del bloque {indice} en el resultado")
        for numero in _unicos(parseados) if numero not in libres
    ]
    problemas += [
        Problema(tipo="cobertura", severidad="error", bloque=indice, renglon=numero,
                 detalle=f"El renglón {numero} del resultado no está en el bloque {indice} parseado")
        for numero in _unicos(devueltos) if numero not in en_parseo
    ]
    vistos: set[str] = set()
    for anterior, siguiente in zip(parseados, parseados[1:]):
        if not (anterior.isdecimal() and siguiente.isdecimal()):
            continue
        for faltante in map(str, range(int(anterior) + 1, int(siguiente))):
            if faltante in libres or faltante in en_parseo or faltante in vistos:
                continue
            vistos.add(faltante)
            problemas.append(Problema(
                tipo="cobertura", severidad="error", bloque=indice, renglon=faltante,
                detalle=f"Salto en la numeración del bloque {indice}: falta el renglón {faltante} "
                        f"(entre {anterior} y {siguiente})",
            ))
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


def validar_duplicados(resultado: ResultadoBloque, perfil: PerfilEstructura) -> ResultadoRegla:
    """One error per renglon and provider read more than once with different values."""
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
) -> list[ResultadoRegla]:
    """The three error rules on one block, in order cobertura, duplicados, esquema."""
    return [
        validar_cobertura(bloque, resultado, exentos),
        validar_duplicados(resultado, perfil),
        validar_esquema(bloque, resultado),
    ]
