"""Run-to-run stability of the comparativas agent's analysis axes (comparativas 3.0, S6).

Usage (from the repository root):

    venv\\Scripts\\python -m scripts.estabilidad_ejes_comparativas [ARCHIVO_O_CARPETA ...]
        [--corridas N] [--salida REPORTE.json]

Runs only the agent's analysis call (analizador.analizar_estructura, the call orquestador.ejecutar
makes before cutting blocks), with real Gemini calls and no model cache, N times per document
(default 3), and compares the axes layout, clase_documento, marca_en and hojas of the profile
document by document. Each document is parsed once (parse_document_fragmentos, as the agent does)
and that same input is analysed N times, so only the analysis varies.

Inputs: files, or folders whose supported files at the top level are taken. Without inputs, the
reference folder in $COMPARATIVAS_REFERENCIA_DIR is used. The originals are never modified: each
document is parsed from a short-named copy in a temporary directory (long names nested under the
reference folder exceed the Windows 260-character path limit).

An axis the profile does not have reads as null (a PerfilEstructura before marca_en/hojas exist).
A failed run (parse or analysis) is recorded with its error and does not stop the measurement.

Report (JSON, --salida; default <ref or input folder>/estabilidad_ejes/<YYYYmmdd-HHMMSS>.json):

    {"corridas": N, "ejes": [...],
     "documentos": [{"archivo", "ruta", "valores": {eje: [value per run]}, "estable",
                     "ejes_cambiantes": [...], "errores": [null or "Tipo: mensaje" per run]}],
     "totales": {"documentos", "estables", "inestables", "con_errores"}}

estable: every run succeeded and gave the same value on every axis. A document with any failed run
counts in con_errores (not in estables nor inestables); its ejes_cambiantes compares only the runs
that succeeded. estables + inestables + con_errores == documentos.

Exit code 0 when the report is written; 2 for bad arguments, a missing input or no documents.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from scripts import linea_base_comparativas as lb

ENV_VAR = lb.ENV_VAR
EXTENSIONES = lb.EXTENSIONES
EJES = ("layout", "clase_documento", "marca_en", "hojas")
CORRIDAS = 3


def _parsear(ruta: Path) -> list[Any]:
    """The agent's input: the document's fragments, exactly as orquestador.ejecutar builds them."""
    from services.extraccion.parsers import parse_document_fragmentos  # noqa: PLC0415

    return parse_document_fragmentos(ruta)


def _analizar(fragmentos: list[Any]) -> Any:
    """The agent's analysis call (no model cache installed): the profile."""
    from services.extraccion.comparativas_agente.analizador import analizar_estructura  # noqa: PLC0415

    return analizar_estructura(fragmentos).perfil


def ejes_de(perfil: Any) -> dict[str, Any]:
    """The axes of a profile by attribute name; None for an axis the profile does not have."""
    return {eje: _valor(getattr(perfil, eje, None)) for eje in EJES}


def _valor(valor: Any) -> Any:
    return valor if valor is None or isinstance(valor, (str, int, float, bool)) else str(valor)


def _error(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def medir_documento(original: Path, corridas: int,
                    parsear: Optional[Callable[[Path], list[Any]]] = None,
                    analizar: Optional[Callable[[list[Any]], Any]] = None) -> dict:
    """Parse the document once (from a work copy) and analyse it `corridas` times."""
    parsear = parsear or _parsear
    analizar = analizar or _analizar
    valores: dict[str, list[Any]] = {eje: [] for eje in EJES}
    errores: list[Optional[str]] = []
    fallo_parseo: Optional[str] = None
    tmp = tempfile.mkdtemp(prefix="ee-")
    try:
        try:
            fragmentos = parsear(lb.copia_de_trabajo(original, Path(tmp)))
        except Exception as exc:  # noqa: BLE001 - one bad document must not stop the measurement
            fragmentos, fallo_parseo = None, _error(exc)
        if fragmentos is None and fallo_parseo is None:
            fallo_parseo = "el parser no devolvió fragmentos"
        for _ in range(corridas):
            if fragmentos is None:
                ejes, error = dict.fromkeys(EJES), fallo_parseo
            else:
                try:
                    ejes, error = ejes_de(analizar(fragmentos)), None
                except Exception as exc:  # noqa: BLE001 - a failed run is recorded, not fatal
                    ejes, error = dict.fromkeys(EJES), _error(exc)
            for eje in EJES:
                valores[eje].append(ejes[eje])
            errores.append(error)
    finally:
        # A handle left open on the work copy (Windows) must not abort the whole measurement (review R3-001).
        try:
            shutil.rmtree(tmp)
        except OSError as exc:
            print(f"aviso: no se pudo borrar la copia de trabajo {tmp}: {exc}", file=sys.stderr, flush=True)

    ok = [i for i, error in enumerate(errores) if error is None]
    cambiantes = [eje for eje in EJES if len({json.dumps(valores[eje][i]) for i in ok}) > 1]
    return {
        "archivo": original.name,
        "ruta": str(original),
        "valores": valores,
        "estable": len(ok) == corridas and not cambiantes,
        "ejes_cambiantes": cambiantes,
        "errores": errores,
    }


def medir(archivos: list[Path], corridas: int = CORRIDAS) -> dict:
    documentos = []
    for n, original in enumerate(archivos, 1):
        print(f"[{n}/{len(archivos)}] {original.name}", flush=True)
        documentos.append(medir_documento(original, corridas, _parsear, _analizar))
    con_errores = sum(1 for d in documentos if any(d["errores"]))
    estables = sum(1 for d in documentos if d["estable"])
    return {
        "corridas": corridas,
        "ejes": list(EJES),
        "documentos": documentos,
        "totales": {
            "documentos": len(documentos),
            "estables": estables,
            "inestables": len(documentos) - estables - con_errores,
            "con_errores": con_errores,
        },
    }


def resumen(reporte: dict) -> str:
    """Short human-readable summary: stable documents, then unstable and failed ones with per-run values."""
    docs = reporte["documentos"]
    estables = [d for d in docs if d["estable"]]
    con_errores = [d for d in docs if any(d["errores"])]
    inestables = [d for d in docs if not d["estable"] and d not in con_errores]
    lineas = [f"Estables ({len(estables)}): {', '.join(d['archivo'] for d in estables) or '-'}"]
    lineas.append(f"Inestables ({len(inestables)}):")
    for d in inestables:
        lineas.append(f"  {d['archivo']}")
        lineas += [f"    {eje}: {' | '.join(map(str, d['valores'][eje]))}" for eje in d["ejes_cambiantes"]]
    lineas.append(f"Con errores ({len(con_errores)}):")
    for d in con_errores:
        lineas.append(f"  {d['archivo']}")
        lineas += [f"    {eje}: {' | '.join(map(str, d['valores'][eje]))}" for eje in d["ejes_cambiantes"]]
        lineas += [f"    corrida {i}: {error}" for i, error in enumerate(d["errores"], 1) if error]
    t = reporte["totales"]
    lineas.append(f"Total: {t['documentos']} documentos, {t['estables']} estables, "
                  f"{t['inestables']} inestables, {t['con_errores']} con errores ({reporte['corridas']} corridas)")
    return "\n".join(lineas)


def _corridas(valor: str) -> int:
    try:
        n = int(valor)
    except ValueError:
        raise argparse.ArgumentTypeError(f"no es un entero: {valor!r}") from None
    if n < 1:
        raise argparse.ArgumentTypeError(f"debe ser 1 o más: {n}")
    return n


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.estabilidad_ejes_comparativas",
        description="Stability of the comparativas analysis axes (layout, clase_documento, marca_en, hojas) "
                    "across runs, analysis call only, no model cache.",
    )
    parser.add_argument("entradas", nargs="*", metavar="ARCHIVO_O_CARPETA",
                        help=f"documents or folders (top level); default: ${ENV_VAR}")
    parser.add_argument("--corridas", type=_corridas, default=CORRIDAS,
                        help=f"analysis runs per document (default {CORRIDAS})")
    parser.add_argument("--salida", type=Path, metavar="REPORTE.json",
                        help="JSON report (default <ref or input folder>/estabilidad_ejes/<timestamp>.json)")
    return parser


def _salir(mensaje: str) -> None:
    print(mensaje, file=sys.stderr)
    raise SystemExit(2)


def archivos_de(entradas: list[Path]) -> list[Path]:
    """The files given and the supported files at the top level of the folders given, in order."""
    archivos: list[Path] = []
    for entrada in entradas:
        if entrada.is_dir():
            archivos += sorted(p for p in entrada.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONES)
        elif entrada.is_file():
            archivos.append(entrada)
        else:
            _salir(f"No existe: {entrada}")
    return archivos


def main(argv: Optional[list[str]] = None) -> int:
    args = _parser().parse_args(sys.argv[1:] if argv is None else list(argv))
    entradas = [Path(e).expanduser() for e in args.entradas]
    ref = os.getenv(ENV_VAR)
    if not entradas:
        if not ref:
            _salir(f"Sin documentos: pasá archivos o carpetas, o definí {ENV_VAR} con la carpeta del set de referencia.")
        entradas = [Path(ref).expanduser()]
    archivos = archivos_de(entradas)
    if not archivos:
        _salir(f"No hay documentos soportados en: {', '.join(map(str, entradas))}")

    salida = args.salida
    if salida is None:
        base = Path(ref).expanduser() if ref else (entradas[0] if entradas[0].is_dir() else entradas[0].parent)
        salida = base / "estabilidad_ejes" / f"{datetime.now():%Y%m%d-%H%M%S}.json"

    reporte = medir(archivos, args.corridas)
    salida.parent.mkdir(parents=True, exist_ok=True)
    salida.write_text(json.dumps(reporte, ensure_ascii=False, indent=2), encoding="utf-8")
    print(resumen(reporte))
    print(f"Reporte guardado en {salida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
