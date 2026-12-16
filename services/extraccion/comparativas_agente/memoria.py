"""Format memory of the comparativas agent (design.md 3.3 and 4, task 3.2): save a document format and
retrieve the memory of a document from the 0051 tables (formatos_documento, formato_lecciones,
formato_ejemplos).

Everything belongs to one droguería (DEC-1). The extraction service uses the service_role client, which
bypasses RLS, so every query here filters by drogueria_id explicitly.

Retrieval, from the most specific level to the most general:

1. cliente: lessons of ámbito cliente for the given cliente_id (only when one is given).
2. formato: the active format with the document's huella (the client is a priority hint, not a filter)
   and its lessons of ámbito formato, plus up to MAX_EJEMPLOS of its examples, newest first. A document
   without huella (None: no header) skips this level and its query.
3. similitud (task 3.7, odd comparativas-3-7-similitud): only when no active format was found by huella
   (also without huella) and the caller gives `embeber`: the profile description (describir_perfil) is
   embedded and public.buscar_formato_similar (migration 0054) returns the most similar active format of the
   droguería and doc_type whose embedding comes from embeddings.MODELO_EMBEDDING, at or above `umbral`
   (cosine similarity, UMBRAL_SIMILITUD); below it nothing is retrieved. That format's lessons of ámbito
   formato come at nivel similitud (CUPO_SIMILITUD) with up to MAX_EJEMPLOS of its examples. It is not the
   document's format: formato_id stays None and MemoriaRecuperada.formato_similar records it apart. A failure
   of the embedding or of the lookup is logged as a warning and leaves no similarity (the other levels stay).
   The vector computed and its model go on MemoriaRecuperada.embedding / embedding_modelo whenever the
   embedding call succeeded, even when the lookup then failed or found nothing at or above the threshold
   (S7: the trace carries them so validation can store them on the format it inserts).
4. tipo: lessons of ámbito tipo whose axes {layout, clase_documento, marca_en, hojas} equal the
   document's; an axis in "otro" retrieves no tipo lessons (no query at all).

Hard filters on every level: drogueria_id, doc_type, estado validada and retirada_en IS NULL. Each level
fetches a bounded candidate set ordered in SQL (usos_sin_correccion desc, vigente_desde desc nulls last,
created_at desc, id desc), sorts it in Python (PostgREST cannot order by "matches the client") by client
match and then the same keys, and cuts it to the level's quota.
A lesson whose contenido_hash already came from a more specific level is dropped.

Functions are sync and take the supabase client first (callers run them in a thread). Client errors
propagate (the similarity level aside): the caller decides how a failed lookup degrades.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Optional

from services.extraccion.comparativas_agente.embeddings import MODELO_EMBEDDING, vector_literal
from services.extraccion.comparativas_agente.modelos import FormatoSimilar, PerfilEstructura

logger = logging.getLogger(__name__)

# Quotas per level (user decision 2026-12-13) and examples per format (design 3.3).
CUPO_CLIENTE = 3
CUPO_FORMATO = 3
CUPO_TIPO = 2
MAX_EJEMPLOS = 2
# Similarity level (task 3.7): quota and minimum cosine similarity (user decision 2026-12-16, provisional,
# calibrated in task 3.8).
CUPO_SIMILITUD = 3
UMBRAL_SIMILITUD = 0.85
# Off since task 3.8 (odd comparativas-3-8-reconocimiento, user decision 2026-12-16): the embedding of
# describir_perfil does not separate templates (different families up to 0.990, same family from 0.959; at 0.85
# 27 of 29 lookups returned another template's format). The orchestrator passes no embedder while it is off, so
# recuperar makes no embedding call and no lookup. Task 3.7b embeds text of the document itself and re-measures.
SIMILITUD_ACTIVA = False

# Candidates fetched per level before the Python sort and the quota cut.
_CANDIDATOS = 50

_FORMATOS = "formatos_documento"
_LECCIONES = "formato_lecciones"
_EJEMPLOS = "formato_ejemplos"
_BUSCAR_SIMILAR = "buscar_formato_similar"

_COLUMNAS_LECCION = (
    "id,version,ambito,cliente_id,instruccion,contenido_hash,usos_sin_correccion,vigente_desde,created_at"
)
_COLUMNAS_EJEMPLO = "id,fragmento_entrada,salida_esperada,version_reglas,created_at"

Nivel = Literal["cliente", "formato", "similitud", "tipo"]


@dataclass(frozen=True)
class LeccionRecuperada:
    """A validated, current lesson and the level it was retrieved from."""

    id: str
    version: int
    nivel: Nivel
    instruccion: str
    contenido_hash: str


@dataclass(frozen=True)
class EjemploRecuperado:
    """An example of the retrieved format (synthetic values, design 4)."""

    id: str
    fragmento_entrada: str
    salida_esperada: Any
    version_reglas: str


@dataclass
class MemoriaRecuperada:
    """What recuperar found: the format, its lessons by level and up to MAX_EJEMPLOS examples (of the format,
    or of the similar format when the huella found none)."""

    formato_id: Optional[str] = None
    lecciones: list[LeccionRecuperada] = field(default_factory=list)
    ejemplos: list[EjemploRecuperado] = field(default_factory=list)
    formato_similar: Optional[FormatoSimilar] = None
    # The profile embedding recuperar computed and its model (task 3.7 T3b, S7): set only when the embedding
    # call succeeded; None when nothing was embedded (a format by huella, no embeber) or it failed. Not in
    # referencias().
    embedding: Optional[list[float]] = None
    embedding_modelo: Optional[str] = None

    def referencias(self) -> dict[str, Any]:
        """Ids and versions for the trace (design 3.3): examples have no version column. formato_similar (id and
        similitud) only when the memory came from a similar format (task 3.7)."""
        referencias: dict[str, Any] = {
            "formato_documento_id": self.formato_id,
            "lecciones": [{"id": l.id, "version": l.version, "nivel": l.nivel} for l in self.lecciones],
            "ejemplos": [e.id for e in self.ejemplos],
        }
        if self.formato_similar is not None:
            referencias["formato_similar"] = self.formato_similar.model_dump()
        return referencias


# ---------------------------------------------------------------------------
# Save
# ---------------------------------------------------------------------------


def perfil_sin_proveedores(perfil: PerfilEstructura) -> dict[str, Any]:
    """The profile as formatos_documento.perfil stores it: the JSON dump without the provider list. Also the
    result trace's "perfil" (task 3.3), which validation saves as the format."""
    return perfil.model_dump(mode="json", exclude={"proveedores"})


def describir_perfil(perfil: PerfilEstructura) -> str:
    """Deterministic text of a profile without the provider list: the text task 3.6 embeds."""
    columnas = ", ".join(f"{rol}: {texto}" for rol, texto in sorted(perfil.columnas.items()))
    lineas = [
        f"clase_documento: {perfil.clase_documento}",
        f"layout: {perfil.layout}",
        f"marca_en: {perfil.marca_en}",
        f"hojas: {perfil.hojas}",
        f"patron_renglon: {perfil.patron_renglon}",
        f"columnas: {columnas}",
        f"ubicacion_marca: {perfil.ubicacion_marca}",
        f"ubicacion_proveedor: {perfil.ubicacion_proveedor}",
        f"no_cotiza: {', '.join(perfil.no_cotiza)}",
        f"encabezados_repetidos: {perfil.encabezados_repetidos}",
        f"tablas_partidas_entre_paginas: {perfil.tablas_partidas_entre_paginas}",
        f"numeracion_reinicia_por_seccion: {perfil.numeracion_reinicia_por_seccion}",
    ]
    return "\n".join(lineas)


def _buscar_formato_por_huella(client, *, drogueria_id: str, doc_type: str, huella: str) -> Optional[str]:
    filas = (
        client.table(_FORMATOS)
        .select("id")
        .eq("drogueria_id", drogueria_id)
        .eq("doc_type", doc_type)
        .eq("huella", huella)
        .limit(1)
        .execute()
        .data
    )
    return filas[0]["id"] if filas else None


def guardar_formato(
    client,
    *,
    drogueria_id: str,
    doc_type: str,
    nombre: str,
    huella: str,
    perfil: PerfilEstructura,
    descripcion: Optional[str] = None,
) -> str:
    """Save a new format and return its id; a known (drogueria_id, doc_type, huella) returns the stored
    format's id and leaves it untouched. The insert ignores a duplicate, so two concurrent saves of the
    same huella end with one row and both get its id. A deactivated format (activo false) with the same
    huella is returned as is, still inactive: the caller (task 3.3) must handle it."""
    existente = _buscar_formato_por_huella(client, drogueria_id=drogueria_id, doc_type=doc_type, huella=huella)
    if existente is not None:
        return existente

    fila = {
        "drogueria_id": drogueria_id,
        "doc_type": doc_type,
        "nombre": nombre,
        "huella": huella,
        "clase_documento": perfil.clase_documento,
        "marca_en": perfil.marca_en,
        "hojas": perfil.hojas,
        "perfil": perfil_sin_proveedores(perfil),
        "descripcion": descripcion if descripcion is not None else describir_perfil(perfil),
    }
    client.table(_FORMATOS).upsert(
        fila, on_conflict="drogueria_id,doc_type,huella", ignore_duplicates=True
    ).execute()

    guardado = _buscar_formato_por_huella(client, drogueria_id=drogueria_id, doc_type=doc_type, huella=huella)
    if guardado is None:
        raise RuntimeError(f"formato con huella {huella!r} no encontrado después de guardarlo")
    return guardado


# ---------------------------------------------------------------------------
# Retrieve
# ---------------------------------------------------------------------------


def _consulta_lecciones(client, *, drogueria_id: str, doc_type: str, ambito: Nivel):
    return (
        client.table(_LECCIONES)
        .select(_COLUMNAS_LECCION)
        .eq("drogueria_id", drogueria_id)
        .eq("doc_type", doc_type)
        .eq("ambito", ambito)
        .eq("estado", "validada")
        .is_("retirada_en", "null")
    )


def _seleccionar(
    filas: list[dict], *, nivel: Nivel, cupo: int, cliente_id: Optional[str], vistos: set[str]
) -> list[LeccionRecuperada]:
    """Deterministic order inside a level: client match, usos_sin_correccion desc, then the SQL recency
    (vigente_desde desc with NULL below any dated lesson, created_at desc) and id desc.

    The most specific level wins: a lesson whose content already came from a previous level (`vistos`)
    is dropped before the quota is cut, so it does not take a place of this level. Adds the kept
    hashes to `vistos`."""

    def clave(fila: dict):
        vigente = fila.get("vigente_desde")
        return (
            cliente_id is not None and fila.get("cliente_id") == cliente_id,
            fila.get("usos_sin_correccion") or 0,
            vigente is not None,
            str(vigente or ""),
            str(fila.get("created_at") or ""),
            str(fila["id"]),
        )

    propias = [fila for fila in filas if fila["contenido_hash"] not in vistos]
    ordenadas = sorted(propias, key=clave, reverse=True)[:cupo]
    vistos.update(fila["contenido_hash"] for fila in ordenadas)
    return [
        LeccionRecuperada(
            id=fila["id"],
            version=fila["version"],
            nivel=nivel,
            instruccion=fila["instruccion"],
            contenido_hash=fila["contenido_hash"],
        )
        for fila in ordenadas
    ]


def _candidatas(consulta) -> list[dict]:
    return (
        consulta.order("usos_sin_correccion", desc=True)
        .order("vigente_desde", desc=True, nullsfirst=False)
        .order("created_at", desc=True)
        .order("id", desc=True)
        .limit(_CANDIDATOS)
        .execute()
        .data
    )


def _ejemplos(client, *, drogueria_id: str, formato_id: str) -> list[EjemploRecuperado]:
    filas = (
        client.table(_EJEMPLOS)
        .select(_COLUMNAS_EJEMPLO)
        .eq("drogueria_id", drogueria_id)
        .eq("formato_id", formato_id)
        .order("created_at", desc=True)
        .order("id", desc=True)
        .limit(MAX_EJEMPLOS)
        .execute()
        .data
    )
    return [
        EjemploRecuperado(
            id=fila["id"],
            fragmento_entrada=fila["fragmento_entrada"],
            salida_esperada=fila["salida_esperada"],
            version_reglas=fila["version_reglas"],
        )
        for fila in filas
    ]


def _buscar_formato_similar(
    client, *, drogueria_id: str, doc_type: str, perfil: PerfilEstructura,
    embeber: Callable[[str], list[float]], umbral: float,
) -> tuple[Optional[FormatoSimilar], Optional[list[float]]]:
    """The most similar active format at or above umbral (module doc), or None, and the embedded vector (None
    when the embedding failed). Any failure of the embedding or of the lookup (a vector of another dimension
    raises in SQL) is a warning and no format (S6)."""
    vector: Optional[list[float]] = None
    try:
        vector = list(embeber(describir_perfil(perfil)))
        filas = client.rpc(_BUSCAR_SIMILAR, {
            "p_drogueria_id": drogueria_id,
            "p_doc_type": doc_type,
            "p_embedding": vector_literal(vector),
            "p_embedding_modelo": MODELO_EMBEDDING,
            "p_umbral": umbral,
        }).execute().data
    except Exception as exc:  # noqa: BLE001 -- the similarity never blocks the other levels (S6)
        logger.warning("Memoria: no se pudo buscar un formato por similitud, se sigue sin él — %s: %s",
                       type(exc).__name__, exc)
        return None, vector
    if not filas:
        return None, vector
    return FormatoSimilar(id=str(filas[0]["id"]), similitud=float(filas[0]["similitud"])), vector


def recuperar(
    client,
    *,
    drogueria_id: str,
    doc_type: str,
    huella: Optional[str],
    perfil: PerfilEstructura,
    cliente_id: Optional[str] = None,
    embeber: Optional[Callable[[str], list[float]]] = None,
    umbral: float = UMBRAL_SIMILITUD,
) -> MemoriaRecuperada:
    """The memory of a document inside one droguería: format by huella (or the most similar format when the
    huella finds none and embeber is given), lessons by level with quotas and up to MAX_EJEMPLOS examples of
    the format (module doc)."""
    lecciones: list[LeccionRecuperada] = []
    vistos: set[str] = set()

    if cliente_id is not None:
        consulta = _consulta_lecciones(client, drogueria_id=drogueria_id, doc_type=doc_type, ambito="cliente")
        filas = _candidatas(consulta.eq("cliente_id", cliente_id))
        lecciones += _seleccionar(filas, nivel="cliente", cupo=CUPO_CLIENTE, cliente_id=cliente_id, vistos=vistos)

    formato_id: Optional[str] = None
    if huella is not None:
        formatos = (
            client.table(_FORMATOS)
            .select("id")
            .eq("drogueria_id", drogueria_id)
            .eq("doc_type", doc_type)
            .eq("huella", huella)
            .eq("activo", True)
            .limit(1)
            .execute()
            .data
        )
        formato_id = formatos[0]["id"] if formatos else None

    ejemplos: list[EjemploRecuperado] = []
    formato_similar: Optional[FormatoSimilar] = None
    embedding: Optional[list[float]] = None
    if formato_id is not None:
        consulta = _consulta_lecciones(client, drogueria_id=drogueria_id, doc_type=doc_type, ambito="formato")
        filas = _candidatas(consulta.eq("formato_id", formato_id))
        lecciones += _seleccionar(filas, nivel="formato", cupo=CUPO_FORMATO, cliente_id=cliente_id, vistos=vistos)
        ejemplos = _ejemplos(client, drogueria_id=drogueria_id, formato_id=formato_id)
    elif embeber is not None:
        formato_similar, embedding = _buscar_formato_similar(
            client, drogueria_id=drogueria_id, doc_type=doc_type, perfil=perfil, embeber=embeber, umbral=umbral,
        )
        if formato_similar is not None:
            consulta = _consulta_lecciones(client, drogueria_id=drogueria_id, doc_type=doc_type, ambito="formato")
            filas = _candidatas(consulta.eq("formato_id", formato_similar.id))
            lecciones += _seleccionar(filas, nivel="similitud", cupo=CUPO_SIMILITUD, cliente_id=cliente_id,
                                      vistos=vistos)
            ejemplos = _ejemplos(client, drogueria_id=drogueria_id, formato_id=formato_similar.id)

    ejes = {
        "layout": perfil.layout,
        "clase_documento": perfil.clase_documento,
        "marca_en": perfil.marca_en,
        "hojas": perfil.hojas,
    }
    if "otro" not in ejes.values():
        consulta = _consulta_lecciones(client, drogueria_id=drogueria_id, doc_type=doc_type, ambito="tipo")
        filas = _candidatas(consulta.contains("tipo_ejes", ejes))
        lecciones += _seleccionar(filas, nivel="tipo", cupo=CUPO_TIPO, cliente_id=cliente_id, vistos=vistos)

    return MemoriaRecuperada(
        formato_id=formato_id, lecciones=lecciones, ejemplos=ejemplos, formato_similar=formato_similar,
        embedding=embedding, embedding_modelo=MODELO_EMBEDDING if embedding is not None else None,
    )
