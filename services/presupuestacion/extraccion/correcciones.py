"""Difference between the comparativa rows shown when validating and the rows the user
confirmed, classified without AI (comparativas stage 3a S3, S6;
odd/tasks/comparativas-etapa-3a-correcciones.md).

A row is identified by renglón + proveedor normalized with the measurement rules
(services/presupuestacion/extraccion/comparativas_identidad.py); prices are compared in cents and brands
normalized. Rows are paired one to one, in this order:

1. same key, same price and same brand: unchanged;
2. same key and same price: the brand changed (`marca`);
3. same key: the price changed (`precio_distinto`), and the brand too when it differs (`marca`);
4. same renglón and price under another provider: `columna_corrida` when the confirmed
   provider also quotes in the document (it is among the extracted rows' providers),
   `proveedor_distinto` when it does not (renamed, typo);
5. what is left: an extracted row the user removed is `oferta_inventada`, a confirmed row
   the user added is `oferta_faltante`.
"""

from __future__ import annotations

from typing import Any, Callable, Iterable

from services.presupuestacion.extraccion.comparativas_identidad import (
    norm_marca,
    norm_proveedor,
    norm_renglon,
    precio_centavos,
)

_COLUMNAS = ("renglon", "proveedor", "precio", "marca")


class _Fila:
    def __init__(self, indice: int, fila: dict[str, Any]):
        self.indice = indice
        self.valores = {c: str(fila.get(c) or "").strip() for c in _COLUMNAS}
        self.renglon = norm_renglon(self.valores["renglon"])
        self.proveedor = norm_proveedor(self.valores["proveedor"])
        self.centavos = precio_centavos(self.valores["precio"])
        self.marca = norm_marca(self.valores["marca"])

    @property
    def clave(self) -> dict[str, str]:
        return {"renglon": self.renglon, "proveedor": self.proveedor}


def _emparejar(
    extraidas: list[_Fila],
    confirmadas: list[_Fila],
    coincide: Callable[[_Fila, _Fila], bool],
) -> list[tuple[_Fila, _Fila]]:
    """Pairs each extracted row with the first unpaired confirmed row that matches, and
    removes both from their lists."""
    pares: list[tuple[_Fila, _Fila]] = []
    for extraida in list(extraidas):
        for confirmada in confirmadas:
            if coincide(extraida, confirmada):
                pares.append((extraida, confirmada))
                extraidas.remove(extraida)
                confirmadas.remove(confirmada)
                break
    return pares


def _misma_clave(a: _Fila, b: _Fila) -> bool:
    return (a.renglon, a.proveedor) == (b.renglon, b.proveedor)


def calcular_correcciones(
    extraidas: list[dict[str, Any]],
    confirmadas: list[dict[str, Any]],
    *,
    proveedores_documento: Iterable[str] | None = None,
) -> dict[str, Any]:
    """`filas_agregadas`, `filas_eliminadas`, `filas_modificadas` (`[{clave, campo, antes,
    despues}]`), `clases_error` (sorted, without repeats) and `sin_cambios`.

    `proveedores_documento`: the providers that quote in the document (every offer of the
    CSV, not only the top 3 shown); by default, the providers of `extraidas`."""
    originales = [_Fila(i, f) for i, f in enumerate(extraidas)]
    pendientes_e = list(originales)
    pendientes_c = [_Fila(i, f) for i, f in enumerate(confirmadas)]
    documento = (
        {norm_proveedor(str(p or "")) for p in proveedores_documento}
        if proveedores_documento is not None
        else {f.proveedor for f in originales}
    )

    modificadas: list[tuple[int, dict[str, Any], str]] = []

    def _modificar(extraida: _Fila, confirmada: _Fila, campo: str, clase: str) -> None:
        modificadas.append(
            (
                extraida.indice,
                {
                    "clave": extraida.clave,
                    "campo": campo,
                    "antes": extraida.valores[campo],
                    "despues": confirmada.valores[campo],
                },
                clase,
            )
        )

    _emparejar(
        pendientes_e,
        pendientes_c,
        lambda e, c: _misma_clave(e, c) and e.centavos == c.centavos and e.marca == c.marca,
    )
    for e, c in _emparejar(
        pendientes_e, pendientes_c, lambda e, c: _misma_clave(e, c) and e.centavos == c.centavos
    ):
        _modificar(e, c, "marca", "marca")
    for e, c in _emparejar(pendientes_e, pendientes_c, _misma_clave):
        _modificar(e, c, "precio", "precio_distinto")
        if e.marca != c.marca:
            _modificar(e, c, "marca", "marca")
    for e, c in _emparejar(
        pendientes_e,
        pendientes_c,
        lambda e, c: e.renglon == c.renglon and e.centavos == c.centavos,
    ):
        clase = "columna_corrida" if c.proveedor in documento else "proveedor_distinto"
        _modificar(e, c, "proveedor", clase)
        if e.marca != c.marca:
            _modificar(e, c, "marca", "marca")

    modificadas.sort(key=lambda m: m[0])  # stable: fields of a row keep their order
    clases = {clase for _, _, clase in modificadas}
    if pendientes_e:
        clases.add("oferta_inventada")
    if pendientes_c:
        clases.add("oferta_faltante")

    filas_modificadas = [m for _, m, _ in modificadas]
    return {
        "filas_agregadas": [f.valores for f in pendientes_c],
        "filas_eliminadas": [f.valores for f in pendientes_e],
        "filas_modificadas": filas_modificadas,
        "clases_error": sorted(clases),
        "sin_cambios": not (pendientes_c or pendientes_e or filas_modificadas),
    }
