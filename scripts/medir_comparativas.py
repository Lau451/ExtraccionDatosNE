"""Compare extractor output CSVs against the expected results of the reference set.

Usage (from the repository root):

    venv\\Scripts\\python -m scripts.medir_comparativas SALIDA_DIR [--reporte RUTA]
                                                       [--variante completo|top3]

Needs COMPARATIVAS_REFERENCIA_DIR pointing to the reference folder (DEC-7 of
openspec/changes/comparativas-agente-formatos). Every CSV at the top level of
SALIDA_DIR is matched by stem to <ref>/esperado/<stem>.csv. A baseline folder of
scripts/linea_base_comparativas.py holds <stem>.completo.csv and <stem>.top3.csv;
--variante picks which one is measured (default completo); its <stem>.excluidas.csv
is never measured. A stem cut by the
pipeline's name limit matches the only expected file that starts with it.

It does not run the pipeline or call Gemini. Per document and in total it reports:

    renglones   expected renglones with at least one offer in the output
    ofertas     correct offers (renglon + proveedor + precio) over expected offers
    marcas      correct brands among the correct offers (case and accent insensitive,
                "sin marca" equals empty). The output copies the brand cell (task
                1.33e), so a brand is correct when the output brand equals the expected
                one or contains it as whole words ("JELCO" in "CATETER N 24 JELCO",
                not "ELEA" in "ELEANOR"); an expected "sin marca" only matches "sin
                marca" or empty
    faltan      expected offers with no output offer left for their renglon + proveedor
    invent      output offers with no expected offer left for their renglon + proveedor
    precio      renglon + proveedor match but the price differs
    corrida     shifted column: a wrong output offer (precio or invent) whose price is
                the price of another proveedor's unmatched expected offer in the same
                renglon; each expected offer explains at most one shifted offer
    critic      critical errors: precio + the invented offers that are shifted
                columns (a price shown under the wrong proveedor), each offer once

Offers with the same renglon + proveedor are paired one to one, so expected =
correct + precio + faltan, and output = correct + precio + invent; corrida and
critic only classify offers already counted. When the expected file of a document
uses the plain proveedor "sin proveedor" (the document names no provider), output
offers named "Sin proveedor N" count as "sin proveedor" and match by renglon +
precio. A document without output (the
pipeline failed on it) or whose output cannot be read is listed and counts in TOTAL
as fully missing; an output without expected result, or whose expected result
cannot be read, is listed and left out of TOTAL. After TOTAL come the totals by
document size (expected offers: corto <= 200, medio <= 1000, largo above).

Provider aliases (optional, presupuestos sueltos S12): <ref>/alias_proveedores.json maps,
per document (the stem of its expected file in esperado/), an output provider name to the
expected one, when the document writes the provider under two names (LA 48: the razón
social of the quotation vs the name in the expected file):

    {"Ofertas de LA 48": {"Compañía Farmacéutica SRL": "Droguería Ciafarma"}}

An output offer whose provider equals the alias name (normalized as above) is measured as
the expected name, only in that document; the offer keeps its output spelling in the
report, and the document gets "alias_proveedores" with the aliases applied. Without the
file, or for a document the file does not name, nothing changes. A malformed file stops
the script with exit code 2 before anything is measured.

The JSON report (default SALIDA_DIR/medicion.json) carries version_medicion, the
metrics and the offending offers of each document; measurements of different
versions are not comparable. Exit code is 0 whatever the metrics are.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import sys
import unicodedata
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Optional

ENV_VAR = "COMPARATIVAS_REFERENCIA_DIR"
VARIANTES = ("completo", "top3")
# linea_base_comparativas also writes <stem>.excluidas.csv: evidence of what the post-process left
# out, never an output to measure.
NO_MEDIDOS = ("excluidas",)
REPORTE = "medicion.json"
ALIAS_PROVEEDORES = "alias_proveedores.json"
# Bump when a rule of the measurement changes; reports of different versions are not comparable.
# Not bumped for alias_proveedores.json (S12): it is reference data like esperado/, every result
# without it is byte-identical, and a document measured with aliases says so in its report.
VERSION_MEDICION = 3  # 3: brand contained as whole words is correct (task 1.33e)
TAMANOS = (("corto", "<=200", 200), ("medio", "<=1000", 1000), ("largo", ">1000", None))
FORMAS_SOCIETARIAS = {"sa", "srl", "sas", "saic", "saci", "sacif", "sh", "ltda"}
METRICAS = [
    "renglones_esperados", "renglones_recuperados", "ofertas_esperadas", "ofertas_correctas",
    "marcas_correctas", "ofertas_faltantes", "ofertas_inventadas", "ofertas_precio_distinto",
    "ofertas_columna_corrida", "errores_criticos",
]


# ---------------------------------------------------------------------------
# Normalization
# ---------------------------------------------------------------------------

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


def _palabras(marca: str) -> list[str]:
    return re.sub(r"[^\w]+", " ", marca).split()


def marca_correcta(esperada: str, salida: str) -> bool:
    """Normalized brands (norm_marca): equal, or the expected words appear in a row in the output.
    An expected sin marca (empty) only matches an empty output."""
    if esperada == salida:
        return True
    buscadas, palabras = _palabras(esperada), _palabras(salida)
    if not buscadas:
        return False
    n = len(buscadas)
    return any(palabras[i:i + n] == buscadas for i in range(len(palabras) - n + 1))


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


def _fmt_precio(centavos: int) -> str:
    return f"{centavos / 100:.2f}"


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def leer_ofertas(path: Path) -> tuple[list[dict], int]:
    """Offers of a CSV and the number of rows skipped for lack of a valid price."""
    datos = path.read_bytes()
    try:
        texto = datos.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = datos.decode("cp1252")
    cabecera = texto.split("\n", 1)[0]
    delimitador = ";" if ";" in cabecera else ","
    reader = csv.reader(io.StringIO(texto), delimiter=delimitador)
    columnas = [c.strip().lower() for c in next(reader, [])]
    faltan = {"renglon", "proveedor", "precio"} - set(columnas)
    if faltan:
        raise ValueError(f"faltan columnas {', '.join(sorted(faltan))}")
    indice = {c: i for i, c in reversed(list(enumerate(columnas)))}

    ofertas, ignoradas = [], 0
    for fila in reader:
        if not any(c.strip() for c in fila):
            continue
        valor = {c: (fila[i].strip() if i < len(fila) else "") for c, i in indice.items()}
        centavos = precio_centavos(valor["precio"])
        if centavos is None:
            ignoradas += 1
            continue
        ofertas.append({
            "renglon": valor["renglon"], "proveedor": valor["proveedor"],
            "marca": valor.get("marca", ""), "precio": _fmt_precio(centavos),
            "_clave": (norm_renglon(valor["renglon"]), norm_proveedor(valor["proveedor"])),
            "_centavos": centavos, "_marca": norm_marca(valor.get("marca", "")),
        })
    return ofertas, ignoradas


def _publica(oferta: dict) -> dict:
    return {k: v for k, v in oferta.items() if not k.startswith("_")}


class AliasProveedoresError(ValueError):
    """alias_proveedores.json is not valid JSON or not {"<document>": {"<output>": "<expected>"}}."""


def cargar_alias_proveedores(ref_dir: Path) -> dict[str, dict[str, str]]:
    """The provider aliases of each document, {} when ref_dir has no alias_proveedores.json.

    Raises:
        AliasProveedoresError: the file exists but is malformed.
    """
    path = ref_dir / ALIAS_PROVEEDORES
    if not path.is_file():
        return {}
    try:
        datos = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise AliasProveedoresError(f"{path} no es JSON válido: {exc}") from exc
    valido = isinstance(datos, dict) and all(
        isinstance(alias, dict) and all(isinstance(v, str) for v in alias.values())
        for alias in datos.values()
    )
    if not valido:
        raise AliasProveedoresError(
            f'{path} debe ser un objeto {{"<documento>": {{"<proveedor de salida>": "<proveedor esperado>"}}}}.'
        )
    return datos


def _con_alias(salidas: list[dict], alias: dict[str, str]) -> list[dict]:
    """Output offers whose normalized provider is an alias, re-keyed to the expected provider."""
    destino = {norm_proveedor(origen): norm_proveedor(esperado) for origen, esperado in alias.items()}
    return [{**s, "_clave": (s["_clave"][0], destino[s["_clave"][1]])}
            if s["_clave"][1] in destino else s for s in salidas]


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------

SIN_PROVEEDOR = "sin proveedor"
_SIN_PROVEEDOR_NUMERADO = re.compile(r"sin proveedor \d+")


def _sin_numero_de_columna(esperadas: list[dict], salidas: list[dict]) -> list[dict]:
    """Output offers re-keyed to plain "sin proveedor" when the expected file uses it.

    A document with no provider names (e.g. offers sorted by price) is expected as
    "sin proveedor"; the agent numbers those columns ("Sin proveedor N"), which then
    carries no identity, so they are matched by renglon and price only.
    """
    if not any(e["_clave"][1] == SIN_PROVEEDOR for e in esperadas):
        return salidas
    return [{**s, "_clave": (s["_clave"][0], SIN_PROVEEDOR)}
            if _SIN_PROVEEDOR_NUMERADO.fullmatch(s["_clave"][1]) else s for s in salidas]


def comparar(esperadas: list[dict], salidas: list[dict]) -> dict:
    """Metrics and offending offers of one document."""
    salidas = _sin_numero_de_columna(esperadas, salidas)
    por_clave: dict = defaultdict(lambda: ([], []))
    for o in esperadas:
        por_clave[o["_clave"]][0].append(o)
    for o in salidas:
        por_clave[o["_clave"]][1].append(o)

    correctas, marca_distinta, precio_distinto, faltantes, inventadas = [], [], [], [], []
    for exp, sal in por_clave.values():
        exp, sal = list(exp), list(sal)
        # Same price, same brand first so a brand mismatch is not created by the pairing order.
        for misma_marca in (True, False):
            for e in list(exp):
                for s in sal:
                    if s["_centavos"] == e["_centavos"] and (
                            not misma_marca or marca_correcta(e["_marca"], s["_marca"])):
                        correctas.append((e, s))
                        exp.remove(e)
                        sal.remove(s)
                        break
        precio_distinto += zip(exp, sal)
        faltantes += exp[len(sal):]
        inventadas += sal[len(exp):]

    columna_corrida = _columnas_corridas(precio_distinto, faltantes, inventadas)

    for e, s in correctas:
        if not marca_correcta(e["_marca"], s["_marca"]):
            marca_distinta.append({
                "renglon": e["renglon"], "proveedor": e["proveedor"], "precio": e["precio"],
                "marca_esperada": e["marca"], "marca_salida": s["marca"],
            })

    renglones = {o["_clave"][0] for o in esperadas}
    metricas = {
        "renglones_esperados": len(renglones),
        "renglones_recuperados": len(renglones & {o["_clave"][0] for o in salidas}),
        "ofertas_esperadas": len(esperadas),
        "ofertas_correctas": len(correctas),
        "marcas_correctas": len(correctas) - len(marca_distinta),
        "ofertas_faltantes": len(faltantes),
        "ofertas_inventadas": len(inventadas),
        "ofertas_precio_distinto": len(precio_distinto),
        "ofertas_columna_corrida": len(columna_corrida),
        "errores_criticos": len(precio_distinto) + sum(
            1 for c in columna_corrida if c["origen"] == "inventada"),
    }
    return {
        **metricas, **_porcentajes(metricas),
        "faltantes": [_publica(e) for e in faltantes],
        "inventadas": [_publica(s) for s in inventadas],
        "precio_distinto": [{
            "renglon": e["renglon"], "proveedor": e["proveedor"],
            "precio_esperado": e["precio"], "precio_salida": s["precio"],
            "marca_esperada": e["marca"], "marca_salida": s["marca"],
        } for e, s in precio_distinto],
        "marca_distinta": marca_distinta,
        "columna_corrida": columna_corrida,
    }


def _columnas_corridas(precio_distinto: list[tuple[dict, dict]], faltantes: list[dict],
                       inventadas: list[dict]) -> list[dict]:
    """Wrong output offers carrying the price of another proveedor in the same renglon.

    Candidates are the expected offers left without a correct match (missing or paired
    with another price); each one explains at most one output offer, in output order.
    """
    libres = [e for e, _ in precio_distinto] + list(faltantes)
    erroneas = [(s, "precio_distinto") for _, s in precio_distinto]
    erroneas += [(s, "inventada") for s in inventadas]
    corridas = []
    for s, origen in erroneas:
        for e in libres:
            if (e["_clave"][0] == s["_clave"][0] and e["_clave"][1] != s["_clave"][1]
                    and e["_centavos"] == s["_centavos"]):
                libres.remove(e)
                corridas.append({
                    "renglon": s["renglon"], "proveedor": s["proveedor"], "precio": s["precio"],
                    "proveedor_esperado": e["proveedor"], "origen": origen,
                })
                break
    return corridas


def _pct(parte: int, total: int) -> Optional[float]:
    return round(100 * parte / total, 1) if total else None


def _porcentajes(m: dict) -> dict:
    return {
        "pct_ofertas": _pct(m["ofertas_correctas"], m["ofertas_esperadas"]),
        "pct_marcas": _pct(m["marcas_correctas"], m["ofertas_correctas"]),
    }


# ---------------------------------------------------------------------------
# File matching
# ---------------------------------------------------------------------------

def _stem_y_variante(nombre: str) -> tuple[str, Optional[str]]:
    base = nombre[:-len(".csv")]
    for variante in VARIANTES:
        if base.endswith(f".{variante}"):
            return base[:-len(variante) - 1], variante
    return base, None


def emparejar(salida_dir: Path, esperado_dir: Path,
              variante: str) -> tuple[list[tuple[str, Path, Path]], list[str], list[str]]:
    """(stem, output, expected) pairs, expected stems without output, outputs without expected."""
    esperados = {p.stem: p for p in sorted(esperado_dir.glob("*.csv"))}
    salidas: dict[str, Path] = {}
    for p in sorted(salida_dir.glob("*.csv")):
        if p.name[:-len(".csv")].endswith(tuple(f".{n}" for n in NO_MEDIDOS)):
            continue
        stem, v = _stem_y_variante(p.name)
        if v is None:
            salidas.setdefault(stem, p)
        elif v == variante:
            salidas[stem] = p

    pares, sin_esperado = [], []
    for stem, salida in salidas.items():
        if stem not in esperados:
            candidatos = [e for e in esperados if e.startswith(stem)]
            if len(candidatos) != 1:
                sin_esperado.append(salida.name)
                continue
            stem = candidatos[0]
        pares.append((stem, salida, esperados[stem]))
    usados = {stem for stem, _, _ in pares}
    return pares, [e for e in esperados if e not in usados], sin_esperado


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def _tamano(ofertas_esperadas: int) -> str:
    for nombre, _, limite in TAMANOS:
        if limite is None or ofertas_esperadas <= limite:
            return nombre
    raise AssertionError("TAMANOS must end with an open bucket")


def medir(salida_dir: Path, ref_dir: Path, variante: str = "completo",
          alias_proveedores: Optional[dict[str, dict[str, str]]] = None) -> dict:
    """alias_proveedores: as cargar_alias_proveedores returns it; None reads it from ref_dir."""
    if alias_proveedores is None:
        alias_proveedores = cargar_alias_proveedores(ref_dir)
    pares, sin_salida, sin_esperado = emparejar(salida_dir, ref_dir / "esperado", variante)
    documentos = []
    total = dict.fromkeys(METRICAS, 0)
    por_tamano = {nombre: {"documentos": 0, **dict.fromkeys(METRICAS, 0)} for nombre, _, _ in TAMANOS}

    def sumar(resultado: dict) -> None:
        grupo = por_tamano[_tamano(resultado["ofertas_esperadas"])]
        grupo["documentos"] += 1
        for m in METRICAS:
            total[m] += resultado[m]
            grupo[m] += resultado[m]

    for stem, salida, esperado in sorted(pares):
        doc = {"documento": stem, "archivo_salida": salida.name, "archivo_esperado": esperado.name}
        try:
            esperadas, _ = leer_ofertas(esperado)
        except (ValueError, UnicodeDecodeError) as exc:
            documentos.append({**doc, "estado": "error", "error": str(exc)})
            continue
        try:
            salidas, ignoradas = leer_ofertas(salida)
        except (ValueError, UnicodeDecodeError) as exc:
            # An unreadable output is a failed document: every expected offer is missing.
            faltante = comparar(esperadas, [])
            documentos.append({**doc, "estado": "error", "error": str(exc),
                               "ofertas_esperadas": faltante["ofertas_esperadas"]})
            sumar(faltante)
            continue
        alias = alias_proveedores.get(stem)
        if alias is not None:
            salidas = _con_alias(salidas, alias)
            doc["alias_proveedores"] = alias
        resultado = comparar(esperadas, salidas)
        documentos.append({**doc, "estado": "ok", "filas_ignoradas": ignoradas, **resultado})
        sumar(resultado)
    for stem in sin_salida:
        try:
            esperadas, _ = leer_ofertas(ref_dir / "esperado" / f"{stem}.csv")
        except (ValueError, UnicodeDecodeError):
            continue
        sumar(comparar(esperadas, []))
    return {
        "version_medicion": VERSION_MEDICION,
        "salida_dir": str(salida_dir), "referencia_dir": str(ref_dir), "variante": variante,
        "total": {**total, **_porcentajes(total)},
        "por_tamano": {nombre: {**grupo, **_porcentajes(grupo)} for nombre, grupo in por_tamano.items()},
        "documentos": documentos, "sin_salida": sin_salida, "sin_esperado": sin_esperado,
    }


def _fmt_pct(valor: Optional[float]) -> str:
    return "-" if valor is None else f"{valor:.1f}%"


def _linea(nombre: str, m: dict) -> str:
    return (
        f"{nombre[:44]:<44} "
        f"{m['renglones_recuperados']:>4}/{m['renglones_esperados']:<4} "
        f"{m['ofertas_correctas']:>5}/{m['ofertas_esperadas']:<5} {_fmt_pct(m['pct_ofertas']):>6} "
        f"{m['marcas_correctas']:>5}/{m['ofertas_correctas']:<5} {_fmt_pct(m['pct_marcas']):>6} "
        f"{m['ofertas_faltantes']:>6} {m['ofertas_inventadas']:>6} {m['ofertas_precio_distinto']:>6} "
        f"{m['ofertas_columna_corrida']:>7} {m['errores_criticos']:>6}"
    )


def tabla(reporte: dict) -> str:
    lineas = [
        f"{'documento':<44} {'renglones':^9} {'ofertas':^18} {'marcas':^18} "
        f"{'faltan':>6} {'invent':>6} {'precio':>6} {'corrida':>7} {'critic':>6}"
    ]
    for doc in reporte["documentos"]:
        if doc["estado"] == "ok":
            lineas.append(_linea(doc["documento"], doc))
        else:
            lineas.append(f"{doc['documento'][:44]:<44} error: {doc['error']}")
    lineas.append(_linea("TOTAL", reporte["total"]))
    for nombre, etiqueta, _ in TAMANOS:
        grupo = reporte["por_tamano"][nombre]
        if grupo["documentos"]:
            lineas.append(_linea(f"{nombre} ({etiqueta}) {grupo['documentos']} doc", grupo))
    for stem in reporte["sin_salida"]:
        lineas.append(f"sin salida: {stem}")
    for nombre in reporte["sin_esperado"]:
        lineas.append(f"sin esperado: {nombre}")
    return "\n".join(lineas)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("salida_dir", type=Path)
    parser.add_argument("--reporte", type=Path, help=f"JSON de salida (default SALIDA_DIR/{REPORTE})")
    parser.add_argument("--variante", choices=VARIANTES, default="completo",
                        help="archivo de la linea de base a medir (default completo)")
    args = parser.parse_args(argv)

    valor = os.getenv(ENV_VAR)
    if not valor:
        print(f"Falta la variable de entorno {ENV_VAR} con la carpeta del set de referencia.",
              file=sys.stderr)
        raise SystemExit(2)
    ref_dir = Path(valor).expanduser()
    if not ref_dir.is_dir():
        print(f"La carpeta del set de referencia no existe: {ref_dir}", file=sys.stderr)
        raise SystemExit(2)
    if not args.salida_dir.is_dir():
        print(f"La carpeta de salida no existe: {args.salida_dir}", file=sys.stderr)
        raise SystemExit(2)

    try:
        alias_proveedores = cargar_alias_proveedores(ref_dir)
    except AliasProveedoresError as exc:
        print(f"No se puede leer {ALIAS_PROVEEDORES}: {exc}", file=sys.stderr)
        raise SystemExit(2)

    reporte = medir(args.salida_dir, ref_dir, args.variante, alias_proveedores)
    destino = args.reporte or args.salida_dir / REPORTE
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(reporte, ensure_ascii=False, indent=2), encoding="utf-8")
    print(tabla(reporte))
    print(f"version de medicion: {VERSION_MEDICION}")
    print(f"Reporte guardado en {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
