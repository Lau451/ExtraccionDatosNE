"""Run the current comparativas extractor over the reference set and save a baseline.

Usage (from the repository root):

    venv\\Scripts\\python -m scripts.linea_base_comparativas [--sin-cache | --cache-dir DIR] [ARCHIVO ...]

With file names, only those files of the folder are processed (to rerun failures).

Model cache (task 2.9, measurement only): the agent's model answers (the per-document
analysis call, every block extraction call and the vision call of a loose-quotation document,
its page images keyed by mime type and sha256 of their bytes) are kept in <ref>/cache_modelo/,
or in --cache-dir DIR. The key is a hash of the model id, the generation config and the full
request (base prompt, block text and context), so a change to a criterion, the post-process
or a validator re-asks only the calls whose request changed, and a post-process-only change
replays a document with no model call. Only usable answers are kept (finish_reason STOP,
JSON text); errors, truncated, blocked or non-JSON answers are asked again next time.
--sin-cache neither reads nor writes it: use it for the run-to-run variation runs (2.0b),
since the cache freezes one sample of the model. A cache-only mode (solo_cache, used by
scripts/validar_corrida_comparativas.py, task 2.2c) answers hits and raises SinCacheError on a
miss, never asking the model nor writing the cache. resumen.json reports "cache" (dir, hits,
misses; null with --sin-cache) and "cache_hits"/"cache_misses" per file. The cache is
installed only by this script, around the model client; production never uses it.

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
        resumen.json          status, duration and counts per file, model cache hits/misses
    <ref>/cache_modelo/       model answers kept between runs (see above)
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

import argparse
import contextlib
import csv
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterator, Optional

ENV_VAR = "COMPARATIVAS_REFERENCIA_DIR"
HOJAS_IGNORADAS = "hojas_ignoradas.json"
CACHE_DIR = "cache_modelo"
EXTENSIONES = {".pdf", ".xlsx", ".xls", ".ods", ".html", ".htm"}
CAMPOS = ["renglon", "proveedor", "marca", "precio"]
CAMPOS_EXCLUIDAS = [*CAMPOS, "motivo"]
# The pipeline nests the file name twice (client folder + file), which breaks the
# Windows path limit for long names. Only the name handed to the pipeline is cut.
MAX_STEM = 60

# (copy of the file, original name, work dir) -> (full-result JSON path, pipeline CSV path)
Procesar = Callable[[Path, str, Path], tuple[Path, Path]]


# ---------------------------------------------------------------------------
# Model answer cache (task 2.9): installed only by this script, never in production
# ---------------------------------------------------------------------------


class CacheModelo:
    """Usable model answers on disk, one JSON file per key, with hit/miss counters. Thread safe:
    the extractor asks for its blocks in parallel."""

    def __init__(self, directorio: Path):
        self.directorio = Path(directorio)
        self.hits = 0
        self.misses = 0
        self._lock = threading.Lock()

    @staticmethod
    def clave(model: Any, contents: Any, config: Any) -> str:
        """Hash of everything that determines the answer: model id, generation config and the
        full request (its text carries the base prompt, the block and its context)."""
        if config is not None and hasattr(config, "model_dump"):
            config = config.model_dump(mode="json", exclude_none=True)
        if isinstance(contents, list):   # a vision call (lector_vision): page images by their bytes
            contents = [_parte_de_clave(parte) for parte in contents]
        datos = {"model": model, "config": config, "contents": contents}
        texto = json.dumps(datos, ensure_ascii=False, sort_keys=True, default=repr)
        return hashlib.sha256(texto.encode("utf-8")).hexdigest()

    def _path(self, clave: str) -> Path:
        return self.directorio / clave[:2] / f"{clave}.json"

    def leer(self, clave: str) -> Optional[dict]:
        """The kept answer and a hit, or None and a miss (also for an unreadable file)."""
        try:
            guardado = json.loads(self._path(clave).read_text(encoding="utf-8"))
            texto = guardado["text"]
        except (OSError, ValueError, KeyError, TypeError):
            guardado = None
        else:
            guardado = guardado if isinstance(texto, str) else None
        with self._lock:
            if guardado is None:
                self.misses += 1
            else:
                self.hits += 1
        return guardado

    def guardar(self, clave: str, datos: dict) -> None:
        """Atomic: a temp file in the same folder, then renamed over the key."""
        path = self._path(clave)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{clave[:8]}-", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(datos, f, ensure_ascii=False)
            os.replace(tmp, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise

    def contadores(self) -> tuple[int, int]:
        with self._lock:
            return self.hits, self.misses


def _parte_de_clave(parte: Any) -> Any:
    """An inline image Part (presupuestos sueltos T2, S6) as its mime type and the sha256 of its bytes, so the
    key is deterministic and small; text and any other part as they are."""
    datos = getattr(getattr(parte, "inline_data", None), "data", None)
    if isinstance(datos, bytes):
        return {"inline_data": {"mime_type": parte.inline_data.mime_type, "sha256": hashlib.sha256(datos).hexdigest()}}
    return parte


def _usable(respuesta: Any) -> Optional[str]:
    """finish_reason of an answer worth keeping (STOP and JSON text), None otherwise: truncated,
    blocked, empty or non-JSON answers are asked again next time."""
    candidatos = getattr(respuesta, "candidates", None)
    if not candidatos:
        return None
    finish_reason = str(getattr(candidatos[0], "finish_reason", None))
    texto = getattr(respuesta, "text", None)
    if "STOP" not in finish_reason or not isinstance(texto, str) or not texto.strip():
        return None
    try:
        json.loads(texto)
    except ValueError:
        return None
    return finish_reason


class SinCacheError(RuntimeError):
    """Cache-only mode: the model answer is not in cache_modelo and the model is not asked."""


class ClienteConCache:
    """Wraps a genai.Client: models.generate_content answers from the cache when it can, and
    otherwise calls the wrapped client with the very same arguments. With solo_cache a miss (or a
    call shape the cache does not key) raises SinCacheError and the wrapped client is never called."""

    def __init__(self, cliente: Any, cache: CacheModelo, solo_cache: bool = False):
        self._cliente = cliente
        self._cache = cache
        self._solo_cache = solo_cache
        self.models = self

    def _sin_cache(self, model: Any) -> SinCacheError:
        # Worded so gemini_errors classifies it as a generic error: short retries, no rate-limit backoff.
        return SinCacheError(f"Respuesta del modelo {model} sin caché en {self._cache.directorio} (modo solo caché)")

    def generate_content(self, *, model: Any, contents: Any, config: Any = None, **otros: Any) -> Any:
        kwargs = {"model": model, "contents": contents, **otros}
        if config is not None:
            kwargs["config"] = config
        if otros:   # a call shape this cache does not key: pass it through
            if self._solo_cache:
                raise self._sin_cache(model)
            return self._cliente.models.generate_content(**kwargs)
        clave = CacheModelo.clave(model, contents, config)
        guardado = self._cache.leer(clave)
        if guardado is not None:
            return SimpleNamespace(
                text=guardado["text"],
                candidates=[SimpleNamespace(finish_reason=guardado.get("finish_reason"))],
            )
        if self._solo_cache:
            raise self._sin_cache(model)
        respuesta = self._cliente.models.generate_content(**kwargs)
        finish_reason = _usable(respuesta)
        if finish_reason is not None:
            self._cache.guardar(clave, {"model": model, "finish_reason": finish_reason, "text": respuesta.text})
        return respuesta


@contextlib.contextmanager
def instalar_cache(cache: CacheModelo, solo_cache: bool = False) -> Iterator[CacheModelo]:
    """Route the agent's model calls (analysis, blocks and vision) through the cache while inside, by
    wrapping the client each module gets from get_next_client; restored on exit. With solo_cache
    no production client is even requested: a miss raises SinCacheError."""
    from services.extraccion.comparativas_agente import analizador, extractor, lector_vision  # noqa: PLC0415

    originales = {modulo: modulo.get_next_client for modulo in (analizador, extractor, lector_vision)}
    try:
        for modulo, original in originales.items():
            if solo_cache:
                modulo.get_next_client = lambda: ClienteConCache(None, cache, solo_cache=True)
            else:
                modulo.get_next_client = lambda original=original: ClienteConCache(original(), cache)
        yield cache
    finally:
        for modulo, original in originales.items():
            modulo.get_next_client = original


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


def nombre_en_pipeline(original: Path) -> str:
    """The name handed to the pipeline: the original's, with a stem longer than MAX_STEM cut."""
    if len(original.stem) > MAX_STEM:
        return original.stem[:MAX_STEM].rstrip() + original.suffix
    return original.name


def copia_de_trabajo(original: Path, trabajo: Path) -> Path:
    """Copy the original into the work dir under the name the pipeline gets; the original is untouched."""
    copia = trabajo / f"original{original.suffix.lower()}"
    shutil.copy2(original, copia)
    return copia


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
           hojas_ignoradas: Optional[dict[str, list[str]]] = None,
           cache: Optional[CacheModelo] = None) -> Path:
    """Process the supported files in ref_dir and return the run directory.

    hojas_ignoradas: as cargar_hojas_ignoradas returns it; None reads it from ref_dir.
    cache: model answer cache installed for the run; None runs without one.
    """
    with instalar_cache(cache) if cache is not None else contextlib.nullcontext():
        return _correr(ref_dir, procesar, ahora, solo, hojas_ignoradas, cache)


def _cuenta_cache(cache: Optional[CacheModelo], antes: tuple[int, int]) -> dict:
    if cache is None:
        return {}
    hits, misses = cache.contadores()
    return {"cache_hits": hits - antes[0], "cache_misses": misses - antes[1]}


def _correr(ref_dir: Path, procesar: Optional[Procesar], ahora: Optional[datetime],
            solo: Optional[list[str]], hojas_ignoradas: Optional[dict[str, list[str]]],
            cache: Optional[CacheModelo]) -> Path:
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
        nombre_pipeline = nombre_en_pipeline(original)
        inicio = time.monotonic()
        cache_antes = cache.contadores() if cache is not None else (0, 0)
        ignorar = hojas_ignoradas.get(original.name)
        with tempfile.TemporaryDirectory(prefix="lb-") as tmp:
            trabajo = Path(tmp)
            copia = copia_de_trabajo(original, trabajo)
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
                    **_cuenta_cache(cache, cache_antes),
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
            **_cuenta_cache(cache, cache_antes),
            **_anotar_nombre(original.name, nombre_pipeline),
        })
        print(f"    ok: {len(filas)} ofertas", flush=True)

    resumen_cache = None
    if cache is not None:
        hits, misses = cache.contadores()
        resumen_cache = {"dir": str(cache.directorio), "hits": hits, "misses": misses}
    (run_dir / "resumen.json").write_text(
        json.dumps({"archivos": resultados, "cache": resumen_cache}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return run_dir


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.linea_base_comparativas",
        description=f"Baseline of the comparativas extractor over the reference set in ${ENV_VAR}.",
    )
    parser.add_argument("archivos", nargs="*", metavar="ARCHIVO",
                        help="only these files of the reference folder (default: all)")
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--sin-cache", action="store_true",
                       help="do not read or write the model cache (run-to-run variation runs, 2.0b)")
    grupo.add_argument("--cache-dir", type=Path, metavar="DIR",
                       help=f"model cache folder (default: <{ENV_VAR}>/{CACHE_DIR}/)")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = _parser().parse_args(list(argv or []))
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

    solo = list(args.archivos)
    faltantes = sorted(set(solo) - {p.name for p in archivos_de(ref_dir)})
    if faltantes:
        print(f"No estan en la carpeta del set de referencia: {', '.join(faltantes)}",
              file=sys.stderr)
        raise SystemExit(2)

    cache = None if args.sin_cache else CacheModelo(args.cache_dir or ref_dir / CACHE_DIR)
    run_dir = correr(ref_dir, solo=solo or None, hojas_ignoradas=hojas_ignoradas, cache=cache)
    print(f"Linea de base guardada en {run_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
