"""Run the comparativas validators over a saved baseline run, from the model cache only (task 2.2c).

Usage (from the repository root):

    venv\\Scripts\\python -m scripts.validar_corrida_comparativas RUN_DIR [--cache-dir DIR]
                                                                [--salida FILE] [--documento STEM ...]

RUN_DIR is a folder of scripts/linea_base_comparativas.py measured with
scripts/medir_comparativas.py (it holds medicion.json and resumen.json). A saved run keeps no
profile, blocks or per-block results, so each measured document is replayed: its original in
$COMPARATIVAS_REFERENCIA_DIR goes through the agent (COMPARATIVAS_AGENTE forced on, the same
pipeline name and copy as the run) with the model cache of task 2.9 in cache-only mode. The
parser regenerates the blocks (no AI); every model answer must come from the cache (default
<ref>/cache_modelo/, or --cache-dir): a miss never calls Gemini and leaves the document in
"sin_cache", also a reprocess prompt (task 2.3) the run's cache lacks. The orchestrator's
validar_y_reprocesar step is wrapped while it runs to capture the profile, the blocks and the final
state after reprocessing: the kept reading of each block (re-extracted ones merged in) and its
post-processed offers, never a reading the reprocess rejected; services/ is not changed. That final
state includes the agent's shifted-column correction (task 2.2d T5, correccion_columnas): the rules and
the simulated correction see the corrected readings, so a moved offer is no longer flagged.

Per document: validar_bloque, validar_advertencias_bloque and validar_columnas_corridas (task 2.2d, not
a rule of the agent: measured here only; with the profile, no document context) on each block
with its result and
the document context (validadores.contexto_documento of the blocks, results and post-processed
offers outside the ignored sheets, and the profile; task 2.8 round 2), validar_advertencias_ofertas on the post-processed offers (included and excluded) with
(hoja, renglon) -> block index from the per-block results; exentos is not passed. Blocks and
offers of the sheets in <ref>/hojas_ignoradas.json are left out, as the measurement does.

Each problem is crossed with the document's differences in medicion.json (faltantes, inventadas,
precio_distinto, marca_distinta, columna_corrida) by renglon (medir_comparativas.norm_renglon,
sheet ignored): "con_diferencia" (its renglon has a difference, listed with it), "falso_positivo"
(no difference in its renglon) or "sin_renglon". "no_detectados" lists the renglones with
differences and no problem. "desfasada" is true when the replay's included offers (outside the
ignored sheets) differ from the run's (resumen.json "ofertas", or medicion.json correct + price
differs + invented): the code changed since the run; it is reported, not fatal.

Simulated correction (task 2.2d): each columna_corrida offer whose price is in the column of
exactly one other provider of its renglon (validadores.columnas_corridas, destino) would move to that
provider. Per document ("correccion") and in total: marcadas (flagged offers), corregibles (with a
destino), and against <ref>/esperado/<documento>.csv, matched as medir_comparativas (renglon, provider
key, price in cents): correctas_antes (the flagged offer was already right), correctas_despues and
incorrectas_despues (moved offers that become right or stay wrong; a destino with a 5% column is also
right at its 5% cell, as the post-process gives it that price, CO-12). Without the expected
file those three are null.

Document states: ok, sin_cache, sin_original (no original with that stem), error (with mensaje,
also for documents the measurement could not measure or the run has no output for).

Output: --salida (default RUN_DIR/validacion.json) and a table per rule with problems,
con_diferencia, falso_positivo, precision (con_diferencia / problems with renglon) and informativa
("sí" for validadores.REGLAS_INFORMATIVAS, warnings that never trigger reprocessing; also an
"informativa" flag in each rule's JSON totals), then the simulated correction, in total and per
document with flagged offers. Exit code 0
when the script ran, also with documents in sin_cache; 2 when RUN_DIR, its medicion.json, the
reference folder or a requested document is missing.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Optional, get_args

from scripts import linea_base_comparativas as lb
from scripts.medir_comparativas import leer_ofertas, norm_proveedor, norm_renglon, precio_centavos
from services.extraccion.comparativas_agente.extractor import normalizar_renglon
from services.extraccion.comparativas_agente.modelos import (
    Bloque,
    OfertaProcesada,
    PerfilEstructura,
    ResultadoBloque,
)
from services.extraccion.comparativas_agente.validadores import (
    REGLAS_INFORMATIVAS,
    Regla,
    ResultadoRegla,
    columnas_corridas,
    contexto_documento,
    validar_advertencias_bloque,
    validar_advertencias_ofertas,
    validar_bloque,
    validar_columnas_corridas,
)

ENV_VAR = lb.ENV_VAR
MEDICION = "medicion.json"
RESUMEN = "resumen.json"
SALIDA = "validacion.json"
REGLAS: tuple[str, ...] = get_args(Regla)
DIFERENCIAS = ("faltantes", "inventadas", "precio_distinto", "marca_distinta", "columna_corrida")
ESTADOS = ("ok", "sin_cache", "sin_original", "error")
ESPERADO_DIR = "esperado"
CONTEOS_CORRECCION = ("marcadas", "corregibles", "correctas_antes", "correctas_despues", "incorrectas_despues")
_PASO = "validar_y_reprocesar"


# ---------------------------------------------------------------------------
# Replay: capture of the orchestrator's steps
# ---------------------------------------------------------------------------


@dataclass
class Captura:
    """What the orchestrator computed for one document, after reprocessing; None when it did not get there."""

    perfil: Optional[PerfilEstructura] = None
    bloques: Optional[list[Bloque]] = None
    resultados: Optional[list[ResultadoBloque]] = None   # the kept reading of each block
    ofertas: Optional[list[OfertaProcesada]] = None      # included and excluded, of the kept readings


@contextlib.contextmanager
def capturar() -> Iterator[Captura]:
    """Wrap the orchestrator's validar_y_reprocesar while inside to record its input (blocks, profile)
    and its final state (task 2.3); restored on exit, also on error (same technique as
    linea_base_comparativas.instalar_cache)."""
    from services.extraccion.comparativas_agente import orquestador  # noqa: PLC0415

    captura = Captura()
    original = getattr(orquestador, _PASO)

    def validar_y_reprocesar(bloques: Any, perfil: Any, *args: Any, **kwargs: Any) -> Any:
        captura.bloques, captura.perfil = list(bloques), perfil
        final = original(bloques, perfil, *args, **kwargs)
        captura.resultados, captura.ofertas = list(final.resultados), list(final.ofertas)
        return final

    try:
        setattr(orquestador, _PASO, validar_y_reprocesar)
        yield captura
    finally:
        setattr(orquestador, _PASO, original)


def _procesar_agente(copia: Path, nombre_original: str, trabajo: Path) -> tuple[Path, Path]:
    """The run's pipeline (linea_base _procesar_real) with COMPARATIVAS_AGENTE=on: with the flag off
    the previous flow would call Gemini outside the cache. The environment is restored on exit."""
    anterior = os.environ.get("COMPARATIVAS_AGENTE")
    os.environ["COMPARATIVAS_AGENTE"] = "on"
    try:
        return lb._procesar_real(copia, nombre_original, trabajo)
    finally:
        if anterior is None:
            os.environ.pop("COMPARATIVAS_AGENTE", None)
        else:
            os.environ["COMPARATIVAS_AGENTE"] = anterior


# ---------------------------------------------------------------------------
# Validators and crossing
# ---------------------------------------------------------------------------


def _bloque_por_renglon(resultados: list[ResultadoBloque]) -> dict[tuple[Optional[str], str], int]:
    """(hoja, normalized renglon) -> index of the first block whose result has an offer there."""
    mapa: dict[tuple[Optional[str], str], int] = {}
    for resultado in resultados:
        for oferta in resultado.ofertas:
            mapa.setdefault((oferta.hoja, normalizar_renglon(oferta.renglon)), resultado.bloque)
    return mapa


def _bloques_y_resultados(captura: Captura, ignorar: frozenset[str]) -> tuple[list[Bloque], list[ResultadoBloque]]:
    """Each kept result outside the ignored sheets with its block, in result order."""
    por_indice = {bloque.indice: bloque for bloque in captura.bloques or []}
    resultados = [r for r in captura.resultados or []
                  if r.bloque in por_indice and por_indice[r.bloque].hoja not in ignorar]
    return [por_indice[r.bloque] for r in resultados], resultados


def _correr_validadores(captura: Captura, ignorar: frozenset[str]) -> list[ResultadoRegla]:
    reglas: list[ResultadoRegla] = []
    bloques, resultados = _bloques_y_resultados(captura, ignorar)
    ofertas = [o for o in captura.ofertas or [] if o.hoja not in ignorar]
    documento = contexto_documento(bloques, resultados, ofertas, captura.perfil)
    for bloque, resultado in zip(bloques, resultados):
        reglas += validar_bloque(bloque, resultado, captura.perfil, documento=documento)
        reglas += validar_advertencias_bloque(bloque, resultado, captura.perfil, documento=documento)
        reglas.append(validar_columnas_corridas(bloque, resultado, captura.perfil))
    reglas += validar_advertencias_ofertas(ofertas, captura.perfil, _bloque_por_renglon(resultados))
    return reglas


def _clave_esperada(renglon: str, proveedor: str, precio: str) -> Optional[tuple[str, str, int]]:
    centavos = precio_centavos(precio.replace("*", ""))
    return None if centavos is None else (norm_renglon(renglon), norm_proveedor(proveedor), centavos)


def correccion_simulada(captura: Captura, ignorar: frozenset[str], esperado: Optional[Path]) -> dict:
    """What moving each columna_corrida offer to its destino would do (module doc)."""
    claves: Optional[set] = None
    if esperado is not None:
        claves = {(o["_clave"][0], o["_clave"][1], o["_centavos"]) for o in leer_ofertas(esperado)[0]}
    ofertas = []
    for bloque, resultado in zip(*_bloques_y_resultados(captura, ignorar)):
        for corrida in columnas_corridas(bloque, resultado, captura.perfil) or []:
            oferta = corrida.oferta
            antes = _clave_esperada(oferta.renglon, oferta.proveedor, oferta.precio)
            # The moved offer: the offered price, or the destino's 5% cell (CO-12 gives it its 5% price).
            despues = {_clave_esperada(oferta.renglon, corrida.destino, precio)
                       for precio in (oferta.precio, *corrida.celdas_5_destino) if precio.strip()} if corrida.destino else set()
            ofertas.append({
                "bloque": resultado.bloque, "renglon": corrida.renglon, "proveedor": oferta.proveedor,
                "precio": oferta.precio, "destino": corrida.destino,
                "correcta_antes": None if claves is None else antes in claves,
                "correcta_despues": None if claves is None or not corrida.destino else bool(despues & claves),
            })
    movidas = [o for o in ofertas if o["destino"]]
    return {
        "esperado": esperado.name if esperado is not None else None,
        "marcadas": len(ofertas), "corregibles": len(movidas),
        "correctas_antes": None if claves is None else sum(o["correcta_antes"] for o in ofertas),
        "correctas_despues": None if claves is None else sum(o["correcta_despues"] for o in movidas),
        "incorrectas_despues": None if claves is None else sum(not o["correcta_despues"] for o in movidas),
        "ofertas": ofertas,
    }


def _diferencias_por_renglon(doc_medicion: dict) -> dict[str, list[dict]]:
    """The document's differences by normalized renglon, renglones in first-seen order."""
    por_renglon: dict[str, list[dict]] = {}
    for lista in DIFERENCIAS:
        for diferencia in doc_medicion.get(lista) or []:
            clave = norm_renglon(str(diferencia.get("renglon", "")))
            por_renglon.setdefault(clave, []).append({"diferencia": lista, **diferencia})
    return por_renglon


def cruzar(reglas: list[ResultadoRegla], doc_medicion: dict) -> tuple[dict, list[dict], list[dict]]:
    """(per-rule pass/fail/skip counts, classified problems, renglones with differences and no problem)."""
    diferencias = _diferencias_por_renglon(doc_medicion)
    conteo: dict[str, dict[str, int]] = {}
    problemas: list[dict] = []
    con_problema: set[str] = set()
    for regla in reglas:
        conteo.setdefault(regla.regla, {"pass": 0, "fail": 0, "skip": 0})[regla.estado] += 1
        for problema in regla.problemas:
            renglon = problema.renglon if problema.renglon and problema.renglon.strip() else None
            clave = norm_renglon(renglon) if renglon else None
            if clave is None:
                clasificacion, del_renglon = "sin_renglon", []
            else:
                con_problema.add(clave)
                del_renglon = diferencias.get(clave, [])
                clasificacion = "con_diferencia" if del_renglon else "falso_positivo"
            problemas.append({
                "regla": regla.regla, "severidad": problema.severidad, "tipo": problema.tipo,
                "bloque": problema.bloque, "renglon": problema.renglon, "detalle": problema.detalle,
                "clasificacion": clasificacion, "diferencias": del_renglon,
            })
    no_detectados = [{"renglon": renglon, "diferencias": lista}
                     for renglon, lista in diferencias.items() if renglon not in con_problema]
    return conteo, problemas, no_detectados


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------


def _ofertas_de_la_corrida(documento: str, resumen: list[dict], doc_medicion: dict) -> Optional[int]:
    for archivo in resumen:
        if Path(archivo.get("archivo", "")).stem == documento and isinstance(archivo.get("ofertas"), int):
            return archivo["ofertas"]
    campos = ("ofertas_correctas", "ofertas_precio_distinto", "ofertas_inventadas")
    if all(isinstance(doc_medicion.get(c), int) for c in campos):
        return sum(doc_medicion[c] for c in campos)
    return None


def _documento(documento: str, estado: str, mensaje: Optional[str] = None, **otros: Any) -> dict:
    return {
        "documento": documento, "archivo": None, "estado": estado, "mensaje": mensaje,
        "desfasada": None, "ofertas_corrida": None, "ofertas_repeticion": None,
        "cache_hits": None, "cache_misses": None, "reglas": {}, "problemas": [], "no_detectados": [],
        "correccion": None, **otros,
    }


def _repetir(original: Path, doc_medicion: dict, procesar: lb.Procesar, cache: lb.CacheModelo,
             ignorar: frozenset[str], ofertas_corrida: Optional[int], esperado: Optional[Path] = None) -> dict:
    documento = doc_medicion["documento"]
    antes = cache.contadores()
    error: Optional[Exception] = None
    with tempfile.TemporaryDirectory(prefix="vc-") as tmp:
        trabajo = Path(tmp)
        try:
            copia = lb.copia_de_trabajo(original, trabajo)
            with capturar() as captura:
                procesar(copia, lb.nombre_en_pipeline(original), trabajo)
        except Exception as exc:  # noqa: BLE001 - one bad document must not stop the validation
            error = exc
    hits, misses = (a - b for a, b in zip(cache.contadores(), antes))
    base = {"archivo": original.name, "ofertas_corrida": ofertas_corrida, "cache_hits": hits, "cache_misses": misses}
    if misses:
        return _documento(documento, "sin_cache", f"{misses} respuesta(s) del modelo sin caché", **base)
    if error is not None:
        return _documento(documento, "error", f"{type(error).__name__}: {error}", **base)
    if captura.perfil is None or captura.resultados is None or captura.ofertas is None:
        return _documento(documento, "error", "el agente no corrió: no hay perfil, resultados u ofertas", **base)

    conteo, problemas, no_detectados = cruzar(_correr_validadores(captura, ignorar), doc_medicion)
    repeticion = sum(1 for o in captura.ofertas if o.incluida and o.hoja not in ignorar)
    return _documento(
        documento, "ok", **{**base, "ofertas_repeticion": repeticion},
        desfasada=ofertas_corrida is not None and repeticion != ofertas_corrida,
        reglas=conteo, problemas=problemas, no_detectados=no_detectados,
        correccion=correccion_simulada(captura, ignorar, esperado),
    )


def _total_vacio(regla: str) -> dict:
    return {"problemas": 0, "con_diferencia": 0, "falso_positivo": 0, "sin_renglon": 0,
            "informativa": regla in REGLAS_INFORMATIVAS}


def _totales(documentos: list[dict]) -> dict:
    totales = {regla: _total_vacio(regla) for regla in REGLAS}
    for doc in documentos:
        if doc["estado"] != "ok":
            continue
        for problema in doc["problemas"]:
            total = totales.setdefault(problema["regla"], _total_vacio(problema["regla"]))
            total["problemas"] += 1
            total[problema["clasificacion"]] += 1
    return totales


def _total_correccion(documentos: list[dict]) -> dict:
    total = dict.fromkeys(CONTEOS_CORRECCION, 0)
    for doc in documentos:
        for clave in CONTEOS_CORRECCION:
            total[clave] += (doc.get("correccion") or {}).get(clave) or 0
    return total


def _leer_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def validar(run_dir: Path, ref_dir: Path, cache_dir: Path, documentos: Optional[list[str]] = None,
            procesar: Optional[lb.Procesar] = None) -> dict:
    """Replay the run's measured documents from the cache only, validate and cross them; the report."""
    procesar = procesar or _procesar_agente
    medicion = _leer_json(run_dir / MEDICION)
    resumen_path = run_dir / RESUMEN
    resumen = (_leer_json(resumen_path).get("archivos") or []) if resumen_path.is_file() else []
    hojas_ignoradas = lb.cargar_hojas_ignoradas(ref_dir)
    originales = {p.stem: p for p in lb.archivos_de(ref_dir)}
    cache = lb.CacheModelo(cache_dir)

    pedidos = set(documentos) if documentos else None
    resultado = []
    with lb.instalar_cache(cache, solo_cache=True):
        for doc in medicion.get("documentos") or []:
            documento = doc["documento"]
            if pedidos is not None and documento not in pedidos:
                continue
            print(f"[{len(resultado) + 1}] {documento}", flush=True)
            if doc.get("estado") != "ok":
                resultado.append(_documento(documento, "error", f"la medición no lo midió: {doc.get('error')}"))
                continue
            original = originales.get(documento)
            if original is None:
                resultado.append(_documento(documento, "sin_original", f"No hay original de {documento} en {ref_dir}"))
                continue
            ignorar = frozenset(hojas_ignoradas.get(original.name) or ())
            esperado = ref_dir / ESPERADO_DIR / f"{documento}.csv"
            resultado.append(_repetir(original, doc, procesar, cache, ignorar,
                                      _ofertas_de_la_corrida(documento, resumen, doc),
                                      esperado if esperado.is_file() else None))
        for documento in medicion.get("sin_salida") or []:
            if pedidos is None or documento in pedidos:
                resultado.append(_documento(documento, "error", "la corrida no tiene salida para este documento"))

    return {
        "corrida": str(run_dir), "cache_dir": str(cache_dir),
        "version_medicion": medicion.get("version_medicion"),
        "documentos": resultado, "totales": _totales(resultado), "correccion": _total_correccion(resultado),
    }


def _precision(total: dict) -> str:
    con_renglon = total["problemas"] - total["sin_renglon"]
    return f"{100 * total['con_diferencia'] / con_renglon:.1f}%" if con_renglon else "-"


def tabla(reporte: dict) -> str:
    lineas = [f"{'regla':<26} {'problemas':>9} {'con_diferencia':>14} {'falso_positivo':>14} {'precision':>9} "
              f"{'informativa':>11}"]
    for regla, total in reporte["totales"].items():
        informativa = "sí" if total.get("informativa") else ""
        lineas.append(f"{regla:<26} {total['problemas']:>9} {total['con_diferencia']:>14} "
                      f"{total['falso_positivo']:>14} {_precision(total):>9} {informativa:>11}".rstrip())
    estados = [doc["estado"] for doc in reporte["documentos"]]
    lineas.append("documentos: " + ", ".join(f"{estados.count(e)} {e}" for e in ESTADOS))
    desfasadas = [doc["documento"] for doc in reporte["documentos"] if doc["desfasada"]]
    if desfasadas:
        lineas.append(f"desfasadas: {', '.join(desfasadas)}")
    if "correccion" in reporte:
        lineas.append(f"corrección simulada (columna_corrida): {_conteos(reporte['correccion'])}")
        lineas += [f"  {doc['documento']}: {_conteos(doc['correccion'])}" for doc in reporte["documentos"]
                   if (doc.get("correccion") or {}).get("marcadas")]
    return "\n".join(lineas)


def _conteos(correccion: dict) -> str:
    def valor(clave: str) -> str:
        return "-" if correccion.get(clave) is None else str(correccion[clave])
    return (f"{valor('marcadas')} marcadas, {valor('corregibles')} corregibles, {valor('correctas_despues')} "
            f"correctas después, {valor('incorrectas_despues')} incorrectas después, {valor('correctas_antes')} "
            f"correctas antes")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.validar_corrida_comparativas",
                                     description=__doc__.splitlines()[0])
    parser.add_argument("run_dir", type=Path, metavar="RUN_DIR", help="carpeta de una corrida de linea_base")
    parser.add_argument("--cache-dir", type=Path, metavar="DIR",
                        help=f"cache de respuestas del modelo (default <{ENV_VAR}>/{lb.CACHE_DIR}/)")
    parser.add_argument("--salida", type=Path, metavar="FILE", help=f"JSON de salida (default RUN_DIR/{SALIDA})")
    parser.add_argument("--documento", nargs="+", action="extend", metavar="STEM",
                        help="solo estos documentos de la medicion")
    args = parser.parse_args(argv)

    if not args.run_dir.is_dir():
        print(f"La carpeta de la corrida no existe: {args.run_dir}", file=sys.stderr)
        raise SystemExit(2)
    if not (args.run_dir / MEDICION).is_file():
        print(f"La corrida no tiene {MEDICION} (correr medir_comparativas antes): {args.run_dir}",
              file=sys.stderr)
        raise SystemExit(2)
    valor = os.getenv(ENV_VAR)
    if not valor:
        print(f"Falta la variable de entorno {ENV_VAR} con la carpeta del set de referencia.", file=sys.stderr)
        raise SystemExit(2)
    ref_dir = Path(valor).expanduser()
    if not ref_dir.is_dir():
        print(f"La carpeta del set de referencia no existe: {ref_dir}", file=sys.stderr)
        raise SystemExit(2)
    try:
        lb.cargar_hojas_ignoradas(ref_dir)
    except lb.HojasIgnoradasError as exc:
        print(f"No se puede leer {lb.HOJAS_IGNORADAS}: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    if args.documento:
        medidos = {doc["documento"] for doc in _leer_json(args.run_dir / MEDICION).get("documentos") or []}
        medidos |= set(_leer_json(args.run_dir / MEDICION).get("sin_salida") or [])
        faltantes = sorted(set(args.documento) - medidos)
        if faltantes:
            print(f"No estan en {MEDICION}: {', '.join(faltantes)}", file=sys.stderr)
            raise SystemExit(2)

    cache_dir = args.cache_dir or ref_dir / lb.CACHE_DIR
    reporte = validar(args.run_dir, ref_dir, cache_dir, args.documento)
    destino = args.salida or args.run_dir / SALIDA
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(reporte, ensure_ascii=False, indent=2), encoding="utf-8")
    print(tabla(reporte))
    print(f"Validacion guardada en {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
