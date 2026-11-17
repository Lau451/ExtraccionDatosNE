"""Run the current comparativas extractor over the reference set and save a baseline.

Usage (from the repository root):

    venv\\Scripts\\python -m scripts.linea_base_comparativas [ARCHIVO ...]

With file names, only those files of the folder are processed (to rerun failures).

Needs COMPARATIVAS_REFERENCIA_DIR pointing to the reference folder (DEC-7 of
openspec/changes/comparativas-agente-formatos). Every supported file at the top
level of that folder is processed one at a time with real Gemini calls. Output:

    <ref>/linea_base/<YYYYmmdd-HHMMSS>/
        <stem>.completo.csv   every offer the extractor read (renglon;proveedor;marca;precio)
        <stem>.top3.csv       the CSV the current pipeline produces
        markdown/<stem>.md    parser output, for debugging
        resumen.json          status, duration and counts per file
    <ref>/esperado/<stem>.csv draft of the expected result, copied from the full result
                              only when it does not exist yet; correct it by hand

The originals are copied before processing and are never moved or modified.
Nothing is written to Supabase or to the configured OUTPUT_BASE_DIR. The pipeline's
intermediate files go to a short temporary directory: nested under the reference
folder, long file names exceed the Windows 260-character path limit.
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
EXTENSIONES = {".pdf", ".xlsx", ".xls", ".ods", ".html", ".htm"}
CAMPOS = ["renglon", "proveedor", "marca", "precio"]
# The pipeline nests the file name twice (client folder + file), which breaks the
# Windows path limit for long names. Only the name handed to the pipeline is cut.
MAX_STEM = 60

# (copy of the file, original name, work dir) -> (full extractor data, top-3 CSV path)
Procesar = Callable[[Path, str, Path], tuple[dict, Path]]


def filas_completas(all_data: dict) -> list[dict]:
    """Flatten the extractor result into one row per offer, without the top-3 cut.

    Mirrors _filtrar_top_3_por_renglon: duplicate renglones keep the first value
    per provider, and offers without a valid price are dropped.
    """
    from services.extraccion.robot_comparativas import _limpiar_precio  # noqa: PLC0415

    por_renglon: dict = {}
    for idx, renglon_data in enumerate(all_data.get("renglones", []), start=1):
        renglon = str(renglon_data.get("renglon", "")).strip() or str(idx)
        proveedores = por_renglon.setdefault(renglon, {})
        for proveedor, datos in (renglon_data.get("proveedores_precios") or {}).items():
            proveedores.setdefault(proveedor, datos)

    filas = []
    for renglon, proveedores in por_renglon.items():
        for proveedor, datos in proveedores.items():
            if isinstance(datos, dict):
                precio_raw, marca = datos.get("precio", ""), datos.get("marca", "")
            else:
                precio_raw, marca = datos, ""
            precio = _limpiar_precio(str(precio_raw))
            if not precio:
                continue
            filas.append({
                "renglon": renglon,
                "proveedor": str(proveedor).replace(";", "").strip() or "sin proveedor",
                "marca": str(marca).replace(";", "").strip() or "sin marca",
                "precio": precio,
            })
    return filas


def _procesar_real(copia: Path, nombre_original: str, trabajo: Path) -> tuple[dict, Path]:
    """Run the production pipeline on a copy, capturing the data before the top-3 cut."""
    os.environ["OUTPUT_BASE_DIR"] = str(trabajo / "salida")
    from services.extraccion import robot_comparativas as rc  # noqa: PLC0415
    from services.extraccion import config  # noqa: PLC0415

    # OUTPUT_BASE is resolved once at import time; repoint it for this file.
    rc.COMPARATIVAS_OUTPUT_BASE = trabajo / "salida" / "comparativas"
    config.COMPARATIVAS_OUTPUT_BASE = rc.COMPARATIVAS_OUTPUT_BASE
    rc.DATA_DIR = trabajo / "markdown"
    capturado: dict = {}
    filtro_original = rc._filtrar_top_3_por_renglon

    def capturar(all_data: dict, cliente: str) -> list[dict]:
        capturado["data"] = all_data
        return filtro_original(all_data, cliente)

    rc._filtrar_top_3_por_renglon = capturar
    try:
        csv_top3 = rc.procesar_comparativa(copia, nombre_original).csv_path
    finally:
        rc._filtrar_top_3_por_renglon = filtro_original
    return capturado["data"], csv_top3


def _escribir_filas(path: Path, filas: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CAMPOS, delimiter=";")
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
           ahora: Optional[datetime] = None, solo: Optional[list[str]] = None) -> Path:
    """Process the supported files in ref_dir and return the run directory."""
    procesar = procesar or _procesar_real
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
        with tempfile.TemporaryDirectory(prefix="lb-") as tmp:
            trabajo = Path(tmp)
            copia = trabajo / f"original{original.suffix.lower()}"
            shutil.copy2(original, copia)
            try:
                data, csv_top3 = procesar(copia, nombre_pipeline, trabajo)
            except Exception as exc:  # noqa: BLE001 - one bad file must not stop the run
                resultados.append({
                    "archivo": original.name, "estado": "error",
                    "error": f"{type(exc).__name__}: {exc}",
                    "segundos": round(time.monotonic() - inicio, 1),
                    **_anotar_nombre(original.name, nombre_pipeline),
                })
                print(f"    error: {type(exc).__name__}: {exc}", flush=True)
                continue

            top3 = run_dir / f"{stem}.top3.csv"
            shutil.copy2(csv_top3, top3)
            for md in (trabajo / "markdown").rglob("*.md"):
                shutil.copy2(md, run_dir / "markdown" / f"{stem}.md")

        filas = filas_completas(data)
        completo = run_dir / f"{stem}.completo.csv"
        _escribir_filas(completo, filas)
        esperado = esperado_dir / f"{stem}.csv"
        if not esperado.exists():
            shutil.copy2(completo, esperado)

        with open(top3, encoding="utf-8", newline="") as f:
            ofertas_top3 = sum(1 for _ in csv.DictReader(f, delimiter=";"))
        resultados.append({
            "archivo": original.name, "estado": "ok",
            "renglones": len({f["renglon"] for f in filas}),
            "ofertas": len(filas), "ofertas_top3": ofertas_top3,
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

    solo = list(argv or [])
    faltantes = sorted(set(solo) - {p.name for p in archivos_de(ref_dir)})
    if faltantes:
        print(f"No estan en la carpeta del set de referencia: {', '.join(faltantes)}",
              file=sys.stderr)
        raise SystemExit(2)

    run_dir = correr(ref_dir, solo=solo or None)
    print(f"Linea de base guardada en {run_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
