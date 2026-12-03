"""Run-to-run noise band of the comparativas agent (task 2.0b).

Usage:
    python -m scripts.banda_ruido_comparativas REPORTE REPORTE [REPORTE ...] [--salida BANDA.json]

Each REPORTE is a medicion.json written by scripts/medir_comparativas.py, or a
baseline run folder holding one. The runs must repeat the same documents with the
same code, and every report must share the same version_medicion.

For each document the script prints and saves min / median / max of correct offers,
correct brands, invented offers and critical errors over the runs where the
document was measured (estado ok). A run where it failed counts in "fallidas" and
is left out of the band. The rule "no document gets worse" then applies to drops
below the band's minimum.

Table columns: documento, corridas, then min/mediana/max of ofertas, marcas,
invent and critic.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Optional

REPORTE = "medicion.json"
METRICAS = ("ofertas_correctas", "marcas_correctas", "ofertas_inventadas", "errores_criticos")


def _ruta_reporte(valor: str) -> Path:
    ruta = Path(valor)
    return ruta / REPORTE if ruta.is_dir() else ruta


def _leer(rutas: list[Path]) -> list[dict]:
    reportes = []
    for ruta in rutas:
        if not ruta.is_file():
            print(f"No existe el reporte: {ruta}", file=sys.stderr)
            raise SystemExit(2)
        reportes.append(json.loads(ruta.read_text(encoding="utf-8")))
    versiones = {r.get("version_medicion") for r in reportes}
    if len(versiones) != 1:
        print(f"Los reportes tienen version_medicion distinta: {sorted(map(str, versiones))}",
              file=sys.stderr)
        raise SystemExit(2)
    return reportes


def _resumen(valores: list[int]) -> dict:
    mediana = statistics.median(valores)
    return {"min": min(valores), "mediana": int(mediana) if mediana == int(mediana) else mediana,
            "max": max(valores)}


def banda(reportes: list[dict]) -> list[dict]:
    """Per-document band, documents in order of first appearance."""
    por_documento: dict[str, list[dict]] = {}
    for reporte in reportes:
        for doc in reporte["documentos"]:
            por_documento.setdefault(doc["documento"], []).append(doc)
    documentos = []
    for nombre, docs in por_documento.items():
        ok = [d for d in docs if d.get("estado") == "ok"]
        documentos.append({
            "documento": nombre,
            "ofertas_esperadas": ok[0]["ofertas_esperadas"] if ok else None,
            "corridas": len(ok),
            "fallidas": len(reportes) - len(ok),
            "metricas": {m: _resumen([d[m] for d in ok]) for m in METRICAS} if ok else {},
        })
    return documentos


def _celda(resumen: Optional[dict]) -> str:
    if not resumen:
        return "-"
    return "/".join(str(resumen[k]) for k in ("min", "mediana", "max"))


def tabla(documentos: list[dict]) -> str:
    lineas = [f"{'documento':<44} {'corridas':>8} {'ofertas':>16} {'marcas':>16} "
              f"{'invent':>12} {'critic':>12}"]
    for doc in documentos:
        m = doc["metricas"]
        lineas.append(
            f"{doc['documento'][:44]:<44} {doc['corridas']:>8} "
            f"{_celda(m.get('ofertas_correctas')):>16} {_celda(m.get('marcas_correctas')):>16} "
            f"{_celda(m.get('ofertas_inventadas')):>12} {_celda(m.get('errores_criticos')):>12}"
        )
    return "\n".join(lineas)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("reportes", nargs="+", help="medicion.json o carpeta de corrida")
    parser.add_argument("--salida", type=Path, required=True, help="JSON de la banda")
    args = parser.parse_args(argv)

    if len(args.reportes) < 2:
        print("Hacen falta al menos 2 reportes para una banda.", file=sys.stderr)
        raise SystemExit(2)
    rutas = [_ruta_reporte(r) for r in args.reportes]
    reportes = _leer(rutas)
    documentos = banda(reportes)

    args.salida.parent.mkdir(parents=True, exist_ok=True)
    args.salida.write_text(json.dumps({
        "version_medicion": reportes[0].get("version_medicion"),
        "reportes": [str(r) for r in rutas],
        "documentos": documentos,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(tabla(documentos))
    print(f"Banda guardada en {args.salida}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
