"""Run the current comparativas extractor over the reference set and save a baseline.

Usage (from the repository root):

    venv\\Scripts\\python -m scripts.linea_base_comparativas [ARCHIVO ...]

With file names, only those files of the folder are processed (to rerun failures).

Needs COMPARATIVAS_REFERENCIA_DIR pointing to the reference folder (DEC-7 of
openspec/changes/comparativas-agente-formatos). Every supported file at the top
level of that folder is processed one at a time with real Gemini calls. Output:

    <ref>/linea_base/<YYYYmmdd-HHMMSS>/
        <stem>.completo.csv   every offer the extractor read (renglon;proveedor;marca;precio),
                              from the full-result JSON, in reading order
        <stem>.excluidas.csv  the offers the post-process left out, with their reason
                              (renglon;proveedor;marca;precio;motivo); header only when none
        <stem>.top3.csv       the 3 cheapest offers per renglon of the pipeline CSV, the
                              cut the pipeline itself made before task 0.9
        markdown/<stem>.md    parser output, for debugging
        resumen.json          status, duration and counts per file
    <ref>/esperado/<stem>.csv draft of the expected result, copied from the full result
                              only when it does not exist yet; correct it by hand

Ignored sheets (optional, task 1.32): <ref>/hojas_ignoradas.json maps an original file
name to the sheets left out of the measurement, for a sheet that is not part of the
comparison (PEDIDO 2099: Hoja1 is another, incomplete planilla):

    {"COMPARATIVA PEDIDO Nº 2099 (N).xlsx": ["Hoja1"]}

Offers read from those sheets (the "hoja" of each offer in the full-result JSON) are left
out of <stem>.completo.csv and <stem>.top3.csv, and resumen.json gets "hojas_ignoradas"
and "ofertas_ignoradas" for that file. A full result without "hoja" (written before task
1.32) loses nothing. Without the file nothing changes. A malformed file stops the script
with exit code 2 before any file is processed.

The originals are copied before processing and are never moved or modified.
Nothing is written to Supabase or to the configured OUTPUT_BASE_DIR. The pipeline's
intermediate files go to a short temporary directory: nested under the reference
folder, long file names exceed the Windows 260-character path limit. The full-result
JSON stays there too.
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

ENV_VAR = "COMPARATIVAS_REFERENCIA_DIR"
HOJAS_IGNORADAS = "hojas_ignoradas.json"
EXTENSIONES = {".pdf", ".xlsx", ".xls", ".ods", ".html", ".htm"}
CAMPOS = ["renglon", "proveedor", "marca", "precio"]
CAMPOS_EXCLUIDAS = [*CAMPOS, "motivo"]
# The pipeline nests the file name twice (client folder + file), which breaks the
# Windows path limit for long names. Only the name handed to the pipeline is cut.
MAX_STEM = 60

# (copy of the file, original name, work dir) -> (full-result JSON path, pipeline CSV path)
Procesar = Callable[[Path, str, Path], tuple[Path, Path]]


class HojasIgnoradasError(ValueError):
    """hojas_ignoradas.json is not valid JSON or not {"<file>": ["<sheet>", ...]}."""


def cargar_hojas_ignoradas(ref_dir: Path) -> dict[str, list[str]]:
    """The ignored sheets of each file, {} when ref_dir has no hojas_ignoradas.json.

    Raises:
        HojasIgnoradasError: the file exists but is malformed.
    """
    path = ref_dir / HOJAS_IGNORADAS
    if not path.is_file():
        return {}
    try:
        datos = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise HojasIgnoradasError(f"{path} no es JSON válido: {exc}") from exc
    valido = isinstance(datos, dict) and all(
        isinstance(hojas, list) and all(isinstance(hoja, str) for hoja in hojas) for hojas in datos.values()
    )
    if not valido:
        raise HojasIgnoradasError(
            f'{path} debe ser un objeto {{"<archivo>": ["<hoja>", ...]}} con listas de nombres de hoja.'
        )
    return datos


def _leer_ofertas(resultado_path: Path, ignorar: frozenset[str] = frozenset()) -> tuple[list[dict], list[dict]]:
    """Offers of the full-result JSON in reading order, as (kept, left out): an offer is left out
    when its "hoja" is in ignorar."""
    with open(resultado_path, encoding="utf-8") as f:
        ofertas = json.load(f)["ofertas"]
    quedan, fuera = [], []
    for oferta in ofertas:
        fila = {campo: oferta[campo] for campo in CAMPOS}
        (fuera if oferta.get("hoja") in ignorar else quedan).append(fila)
    return quedan, fuera


def _leer_excluidas(resultado_path: Path, ignorar: frozenset[str] = frozenset()) -> list[dict]:
    """Offers of the full-result JSON the post-process left out ("excluidas", with their
    motivo_exclusion), in reading order, without those of an ignored sheet; none when the result
    has no "excluidas"."""
    with open(resultado_path, encoding="utf-8") as f:
        excluidas = json.load(f).get("excluidas") or []
    return [
        {**{campo: oferta[campo] for campo in CAMPOS}, "motivo": oferta.get("motivo_exclusion") or ""}
        for oferta in excluidas if oferta.get("hoja") not in ignorar
    ]


def filas_de_resultado(resultado_path: Path) -> list[dict]:
    """Every offer of the extractor's full-result JSON, in reading order."""
    return _leer_ofertas(resultado_path)[0]


def _sin_filas(filas: list[dict], fuera: list[dict]) -> list[dict]:
    """filas (pipeline CSV rows) without one row per offer of fuera, matched on CAMPOS from the
    end: the pipeline CSV has no sheet, but its rows are the full result's offers."""
    pendientes: dict[tuple, int] = {}
    for oferta in fuera:
        clave = tuple(oferta[campo] for campo in CAMPOS)
        pendientes[clave] = pendientes.get(clave, 0) + 1
    quedan = []
    for fila in reversed(filas):
        clave = tuple(fila.get(campo) for campo in CAMPOS)
        if pendientes.get(clave):
            pendientes[clave] -= 1
            continue
        quedan.append(fila)
    return quedan[::-1]


def top3_por_renglon(filas: list[dict]) -> list[dict]:
    """The 3 cheapest rows of each renglon, renglones in first-seen order.

    The cut the extractor made before task 0.9 (equal prices keep the input order),
    kept here so `medir_comparativas --variante top3` measures the same thing.
    """
    por_renglon: dict = {}
    for fila in filas:
        por_renglon.setdefault(fila["renglon"], []).append(fila)
    return [
        fila
        for ofertas in por_renglon.values()
        for fila in sorted(ofertas, key=lambda f: float(f["precio"]))[:3]
    ]


def _procesar_real(copia: Path, nombre_original: str, trabajo: Path) -> tuple[Path, Path]:
    """Run the production pipeline on a copy; its output stays in the work dir."""
    os.environ["OUTPUT_BASE_DIR"] = str(trabajo / "salida")
    from services.extraccion import robot_comparativas as rc  # noqa: PLC0415
    from services.extraccion import config  # noqa: PLC0415

    # OUTPUT_BASE is resolved once at import time; repoint it for this file.
    rc.COMPARATIVAS_OUTPUT_BASE = trabajo / "salida" / "comparativas"
    config.COMPARATIVAS_OUTPUT_BASE = rc.COMPARATIVAS_OUTPUT_BASE
    rc.DATA_DIR = trabajo / "markdown"
    resultado = rc.procesar_comparativa(copia, nombre_original)
    if resultado.resultado_path is None:
        raise RuntimeError("El extractor no pudo escribir el JSON de resultado completo.")
    return resultado.resultado_path, resultado.csv_path


def _escribir_filas(path: Path, filas: list[dict], campos: list[str] = CAMPOS) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=campos, delimiter=";")
        writer.writeheader()
        writer.writerows(filas)


def _anotar_nombre(nombre: str, nombre_pipeline: str) -> dict:
    return {} if nombre == nombre_pipeline else {"nombre_en_pipeline": nombre_pipeline}


def archivos_de(ref_dir: Path, solo: Optional[list[str]] = None) -> list[Path]:
    """Supported files at the top level of ref_dir, optionally limited to the given names."""
    archivos = sorted(
        p for p in ref_dir.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONES
    )
    if solo:
        archivos = [p for p in archivos if p.name in solo]
    return archivos


def correr(ref_dir: Path, procesar: Optional[Procesar] = None,
           ahora: Optional[datetime] = None, solo: Optional[list[str]] = None,
           hojas_ignoradas: Optional[dict[str, list[str]]] = None) -> Path:
    """Process the supported files in ref_dir and return the run directory.

    hojas_ignoradas: as cargar_hojas_ignoradas returns it; None reads it from ref_dir.
    """
    procesar = procesar or _procesar_real
    if hojas_ignoradas is None:
        hojas_ignoradas = cargar_hojas_ignoradas(ref_dir)
    run_dir = ref_dir / "linea_base" / (ahora or datetime.now()).strftime("%Y%m%d-%H%M%S")
    (run_dir / "markdown").mkdir(parents=True)
    esperado_dir = ref_dir / "esperado"
    esperado_dir.mkdir(exist_ok=True)

    archivos = archivos_de(ref_dir, solo)
    resultados = []
    for original in archivos:
        print(f"[{len(resultados) + 1}/{len(archivos)}] {original.name}", flush=True)
        stem = original.stem
        nombre_pipeline = original.name
        if len(stem) > MAX_STEM:
            nombre_pipeline = stem[:MAX_STEM].rstrip() + original.suffix
        inicio = time.monotonic()
        ignorar = hojas_ignoradas.get(original.name)
        with tempfile.TemporaryDirectory(prefix="lb-") as tmp:
            trabajo = Path(tmp)
            copia = trabajo / f"original{original.suffix.lower()}"
            shutil.copy2(original, copia)
            try:
                resultado_path, csv_pipeline = procesar(copia, nombre_pipeline, trabajo)
                filas, fuera = _leer_ofertas(resultado_path, frozenset(ignorar or ()))
                excluidas = _leer_excluidas(resultado_path, frozenset(ignorar or ()))
                with open(csv_pipeline, encoding="utf-8", newline="") as f:
                    lector = csv.DictReader(f, delimiter=";")
                    filas_top3 = top3_por_renglon(_sin_filas(list(lector), fuera))
                    campos_top3 = list(lector.fieldnames or [])
            except Exception as exc:  # noqa: BLE001 - one bad file must not stop the run
                resultados.append({
                    "archivo": original.name, "estado": "error",
                    "error": f"{type(exc).__name__}: {exc}",
                    "segundos": round(time.monotonic() - inicio, 1),
                    **_anotar_nombre(original.name, nombre_pipeline),
                })
                print(f"    error: {type(exc).__name__}: {exc}", flush=True)
                continue

            _escribir_filas(run_dir / f"{stem}.top3.csv", filas_top3, campos_top3)
            for md in (trabajo / "markdown").rglob("*.md"):
                shutil.copy2(md, run_dir / "markdown" / f"{stem}.md")

        completo = run_dir / f"{stem}.completo.csv"
        _escribir_filas(completo, filas)
        _escribir_filas(run_dir / f"{stem}.excluidas.csv", excluidas, CAMPOS_EXCLUIDAS)
        esperado = esperado_dir / f"{stem}.csv"
        if not esperado.exists():
            shutil.copy2(completo, esperado)

        resultados.append({
            "archivo": original.name, "estado": "ok",
            "renglones": len({f["renglon"] for f in filas}),
            "ofertas": len(filas), "ofertas_top3": len(filas_top3), "excluidas": len(excluidas),
            **({"hojas_ignoradas": ignorar, "ofertas_ignoradas": len(fuera)} if ignorar is not None else {}),
            "segundos": round(time.monotonic() - inicio, 1),
            **_anotar_nombre(original.name, nombre_pipeline),
        })
        print(f"    ok: {len(filas)} ofertas", flush=True)

    (run_dir / "resumen.json").write_text(
        json.dumps({"archivos": resultados}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return run_dir


def main(argv: Optional[list[str]] = None) -> int:
    valor = os.getenv(ENV_VAR)
    if not valor:
        print(f"Falta la variable de entorno {ENV_VAR} con la carpeta del set de referencia.",
              file=sys.stderr)
        raise SystemExit(2)
    ref_dir = Path(valor).expanduser()
    if not ref_dir.is_dir():
        print(f"La carpeta del set de referencia no existe: {ref_dir}", file=sys.stderr)
        raise SystemExit(2)

    try:
        hojas_ignoradas = cargar_hojas_ignoradas(ref_dir)
    except HojasIgnoradasError as exc:
        print(f"No se puede leer {HOJAS_IGNORADAS}: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc

    solo = list(argv or [])
    faltantes = sorted(set(solo) - {p.name for p in archivos_de(ref_dir)})
    if faltantes:
        print(f"No estan en la carpeta del set de referencia: {', '.join(faltantes)}",
              file=sys.stderr)
        raise SystemExit(2)

    run_dir = correr(ref_dir, solo=solo or None, hojas_ignoradas=hojas_ignoradas)
    print(f"Linea de base guardada en {run_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
