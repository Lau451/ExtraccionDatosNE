"""Backfill of formatos_documento.embedding (comparativas-agente-formatos task 3.7, odd comparativas-3-7-similitud
T3, S5, S6).

Embeds the `descripcion` of every format whose embedding is missing (old rows, rows whose embedding failed at
validation) or was computed by another model than embeddings.MODELO_EMBEDDING (a model change re-embeds
everything, design.md:304), with gemini-embedding-2 at 768 (services/extraccion/comparativas_agente/
embeddings.py, the same text format the similarity lookup embeds). Each row is updated with `embedding` and
`embedding_modelo` together (ck_fdoc_embedding), filtered by id and drogueria_id. Inactive formats are embedded
too (the lookup only compares active ones; a reactivated format is then ready). A row whose embedding fails is
skipped, reported and counted; run the script again to retry it.

Usage (from the repository root, with the Supabase service_role settings and the Gemini keys of the backend):

    venv\\Scripts\\python -m scripts.embeber_formatos_comparativas --dry-run
    venv\\Scripts\\python -m scripts.embeber_formatos_comparativas [--drogueria <uuid>]

--dry-run lists the pending rows without calling Gemini or writing. --drogueria limits it to one droguería.
Prints the counts: pendientes, embebidos, fallidos. Exit code 0 when it ran (also with failed rows).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Callable, Optional

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from services.extraccion.comparativas_agente.embeddings import (  # noqa: E402
    MODELO_EMBEDDING,
    embeber_descripcion,
    vector_literal,
)

_FORMATOS = "formatos_documento"
TAMANO_PAGINA = 500


def pendientes(client: Any, *, drogueria_id: Optional[str] = None) -> list[dict[str, Any]]:
    """The rows to embed (id, drogueria_id, descripcion): embedding null or another model. Every page is read
    before any update, so the updates do not shift the offsets."""
    filas: list[dict[str, Any]] = []
    desde = 0
    while True:
        consulta = (
            client.table(_FORMATOS)
            .select("id, drogueria_id, descripcion")
            .or_(f"embedding.is.null,embedding_modelo.neq.{MODELO_EMBEDDING}")
        )
        if drogueria_id is not None:
            consulta = consulta.eq("drogueria_id", drogueria_id)
        pagina = consulta.order("id").range(desde, desde + TAMANO_PAGINA - 1).execute().data
        filas.extend(pagina)
        if len(pagina) < TAMANO_PAGINA:
            return filas
        desde += TAMANO_PAGINA


def embeber_formatos(
    client: Any,
    filas: list[dict[str, Any]],
    *,
    embeber: Callable[[str], list[float]],
) -> tuple[int, int]:
    """Embeds and updates each row; returns (embebidos, fallidos). A failure skips the row."""
    embebidos = fallidos = 0
    for fila in filas:
        try:
            valores = embeber(fila["descripcion"])
            (
                client.table(_FORMATOS)
                .update({"embedding": vector_literal(valores), "embedding_modelo": MODELO_EMBEDDING})
                .eq("id", fila["id"])
                .eq("drogueria_id", fila["drogueria_id"])
                .execute()
            )
        except Exception as exc:  # noqa: BLE001 — one row never stops the backfill
            fallidos += 1
            print(f"FALLÓ {fila['id']} (drogueria {fila['drogueria_id']}) — {type(exc).__name__}: {exc}")
            continue
        embebidos += 1
        print(f"embebido {fila['id']} (drogueria {fila['drogueria_id']})")
    return embebidos, fallidos


def main(
    argv: Optional[list[str]] = None,
    *,
    client: Any = None,
    embeber: Optional[Callable[[str], list[float]]] = None,
) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.embeber_formatos_comparativas",
        description="Embebe la descripcion de los formatos_documento sin embedding o de otro modelo.",
    )
    parser.add_argument("--drogueria", default=None, help="UUID de la droguería (por defecto, todas)")
    parser.add_argument("--dry-run", action="store_true", help="Lista los pendientes sin llamar a Gemini ni escribir")
    args = parser.parse_args(argv)

    if client is None:
        from services.presupuestacion.core.database import get_service_client  # noqa: PLC0415

        client = get_service_client()
    if embeber is None:
        embeber = embeber_descripcion

    filas = pendientes(client, drogueria_id=args.drogueria)
    if args.dry_run:
        for fila in filas:
            print(f"pendiente {fila['id']} (drogueria {fila['drogueria_id']})")
        embebidos = fallidos = 0
    else:
        embebidos, fallidos = embeber_formatos(client, filas, embeber=embeber)
    print(f"modelo: {MODELO_EMBEDDING}")
    print(f"pendientes: {len(filas)}  embebidos: {embebidos}  fallidos: {fallidos}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
