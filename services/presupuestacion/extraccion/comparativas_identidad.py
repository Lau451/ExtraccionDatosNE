"""Identity of a comparativa offer: renglón + proveedor normalized, price in cents and
brand normalized (comparativas stage 3a S5, odd/tasks/comparativas-etapa-3a-correcciones.md).

The same rules measure the extractor (scripts/medir_comparativas.py imports them from here)
and compare the rows a user confirms against the extracted ones when validating
(services/presupuestacion/extraccion/correcciones.py). Pure functions, standard library only:
it lives in the platform layer so both backends and the scripts can import it.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Optional

FORMAS_SOCIETARIAS = {"sa", "srl", "sas", "saic", "saci", "sacif", "sh", "ltda"}


def _sin_acentos(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))


def norm_renglon(valor: str) -> str:
    valor = valor.strip()
    if re.fullmatch(r"\d+([.,]0+)?", valor):
        return str(int(re.split(r"[.,]", valor)[0]))
    return valor.upper()


def norm_proveedor(valor: str) -> str:
    texto = _sin_acentos(valor.casefold()).replace(".", "")
    palabras = re.sub(r"[^\w]+", " ", texto).split()
    while len(palabras) > 1 and palabras[-1] in FORMAS_SOCIETARIAS:
        palabras.pop()
    return " ".join(palabras)


def norm_marca(valor: str) -> str:
    texto = " ".join(_sin_acentos(valor.casefold()).split())
    return "" if texto == "sin marca" else texto


def precio_centavos(valor: str) -> Optional[int]:
    """Price in cents, half-up. Accepts decimal comma or point and thousands separators."""
    texto = re.sub(r"[$€\s]|USD|ARS", "", valor.strip())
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
