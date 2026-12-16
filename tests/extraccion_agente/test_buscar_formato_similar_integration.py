"""Task 3.7 (odd/tasks/comparativas-3-7-similitud.md, T4, S1, S2, S6; review advisory R3-001 of 0054): the SQL
function buscar_formato_similar of migration 0054 and memoria.recuperar's similarity level against the Supabase
test project, with real vectors through PostgREST.

The structural test pins the migration text; these prove its semantics: only active formats of the same
droguería, doc_type and embedding model, at or above the threshold (inclusive), the nearest one first and ties by
id; EXECUTE only for service_role. Every test creates its own droguerías and rows and removes them afterwards."""

from __future__ import annotations

import logging
import secrets
import uuid

import pytest
from postgrest.exceptions import APIError

from services.extraccion.comparativas_agente import memoria
from services.extraccion.comparativas_agente.embeddings import DIMENSION_EMBEDDING, MODELO_EMBEDDING, vector_literal
from services.extraccion.comparativas_agente.modelos import PerfilEstructura

pytestmark = pytest.mark.integration


def _vector(**componentes: float) -> list[float]:
    """A 768-dim vector with the given components (e0, e1, ...) and zeros elsewhere."""
    valores = [0.0] * DIMENSION_EMBEDDING
    for nombre, valor in componentes.items():
        valores[int(nombre[1:])] = valor
    return valores


E0 = _vector(e0=1.0)
CERCANO = _vector(e0=1.0, e1=0.1)  # cosine similarity with E0: 1 / sqrt(1.01) = 0.995037...
SIMILITUD_CERCANO = 1 / 1.01 ** 0.5


def _crear_drogueria(service_client, nombre: str) -> dict:
    return service_client.table("droguerias").insert(
        {
            "nombre": nombre,
            "razon_social": f"{nombre} SA",
            "cuit": f"20-{secrets.randbelow(99_999_999):08d}-9",
            "ciudad": "Rosario",
            "provincia": "Santa Fe",
            "contacto_email": f"similitud-{uuid.uuid4()}@seed.local",
            "contacto_telefono": "0000000000",
        }
    ).execute().data[0]


def _formato(service_client, drogueria_id: str, marca: str, *, vector=None, modelo=MODELO_EMBEDDING,
             activo=True, doc_type="comparativa") -> str:
    fila = {
        "drogueria_id": drogueria_id,
        "doc_type": doc_type,
        "nombre": f"Formato {marca}",
        "huella": f"similitud-{marca}-{uuid.uuid4().hex}",
        "clase_documento": "comparativa",
        "marca_en": "columna_propia",
        "hojas": "una",
        "perfil": {"layout": "proveedores_en_columnas"},
        "descripcion": f"descripción {marca}",
        "activo": activo,
    }
    if vector is not None:
        fila |= {"embedding": vector_literal(vector), "embedding_modelo": modelo}
    return service_client.table("formatos_documento").insert(fila).execute().data[0]["id"]


def _borrar(service_client, drogueria_id: str) -> None:
    for tabla in ("formato_lecciones", "formato_ejemplos", "formatos_documento"):
        service_client.table(tabla).delete().eq("drogueria_id", drogueria_id).execute()


@pytest.fixture
def formatos(service_client, seed_drogueria, crear_usuario_autenticado):
    """A (seed_drogueria) with one format per filter of the function, and B with an exact match of its own."""
    drog_a = seed_drogueria
    drog_b = _crear_drogueria(service_client, "Droguería B similitud")
    try:
        a = drog_a["id"]
        ids = {
            "cercano": _formato(service_client, a, "cercano", vector=CERCANO),
            "ortogonal": _formato(service_client, a, "ortogonal", vector=_vector(e1=1.0)),
            "inactivo": _formato(service_client, a, "inactivo", vector=E0, activo=False),
            "otro_modelo": _formato(service_client, a, "otro-modelo", vector=E0, modelo="otro-modelo"),
            "otro_tipo": _formato(service_client, a, "otro-tipo", vector=E0, doc_type="otro"),
            "sin_embedding": _formato(service_client, a, "sin-embedding"),
            "de_b": _formato(service_client, drog_b["id"], "b", vector=E0),
        }
        service_client.table("formato_lecciones").insert({
            "drogueria_id": a, "ambito": "formato", "formato_id": ids["cercano"], "instruccion": "lección cercana",
            "problema": "p", "contenido_hash": f"similitud-{uuid.uuid4().hex}", "estado": "validada",
        }).execute()
        _, admin_a = crear_usuario_autenticado(rol="admin", drogueria_id=a)
        yield {"a": a, "b": drog_b["id"], "ids": ids, "admin_a": admin_a}
    finally:
        for drogueria_id in (drog_a["id"], drog_b["id"]):
            _borrar(service_client, drogueria_id)
        service_client.table("droguerias").delete().eq("id", drog_b["id"]).execute()


def _buscar(client, drogueria_id: str, vector: list[float], umbral: float, *, modelo=MODELO_EMBEDDING):
    return client.rpc("buscar_formato_similar", {
        "p_drogueria_id": drogueria_id,
        "p_doc_type": "comparativa",
        "p_embedding": vector_literal(vector),
        "p_embedding_modelo": modelo,
        "p_umbral": umbral,
    }).execute().data


def test_solo_el_formato_activo_de_la_drogueria_tipo_y_modelo_sobre_el_umbral(service_client, formatos):
    # S1, S6: the inactive, other-model, other-doc_type and B's formats are exact matches (similarity 1) and
    # still lose to the active 0.995 one of A.
    [fila] = _buscar(service_client, formatos["a"], E0, 0.85)

    assert fila["id"] == formatos["ids"]["cercano"]
    assert fila["similitud"] == pytest.approx(SIMILITUD_CERCANO)


def test_el_umbral_incluye_el_limite_y_por_debajo_devuelve_vacio(service_client, formatos):
    # S1, S2: at or above the threshold it is returned; below it, nothing.
    assert [f["id"] for f in _buscar(service_client, formatos["a"], E0, 0.995)] == [formatos["ids"]["cercano"]]
    assert _buscar(service_client, formatos["a"], E0, 0.999) == []


def test_el_mas_cercano_primero_y_el_empate_por_id(service_client, formatos):
    gemelo = _formato(service_client, formatos["a"], "gemelo", vector=CERCANO)

    [fila] = _buscar(service_client, formatos["a"], E0, 0.85)

    assert fila["id"] == min(formatos["ids"]["cercano"], gemelo)
    [ortogonal] = _buscar(service_client, formatos["a"], _vector(e1=1.0), 0.85)
    assert ortogonal["id"] == formatos["ids"]["ortogonal"]


def test_el_modelo_filtra(service_client, formatos):
    [fila] = _buscar(service_client, formatos["a"], E0, 0.85, modelo="otro-modelo")

    assert fila["id"] == formatos["ids"]["otro_modelo"]


def test_un_usuario_autenticado_no_puede_ejecutarla(formatos):
    # Risk item 2: EXECUTE only for service_role (the default ACL would have granted it to authenticated).
    with pytest.raises(APIError) as error:
        _buscar(formatos["admin_a"], formatos["a"], E0, 0.85)
    assert error.value.code == "42501", error.value


def _perfil() -> PerfilEstructura:
    return PerfilEstructura(
        layout="proveedores_en_columnas", patron_renglon="^\\d+$", columnas={"renglon": "Renglón"},
        ubicacion_marca="columna Marca", ubicacion_proveedor="encabezado de columna", proveedores=[],
        no_cotiza=[], encabezados_repetidos=False, tablas_partidas_entre_paginas=False,
        numeracion_reinicia_por_seccion=False, confianza=0.9, clase_documento="comparativa",
        marca_en="columna_propia", hojas="una",
    )


def test_recuperar_trae_las_lecciones_del_formato_similar_por_postgrest(service_client, formatos):
    # S3, S4: end to end through memoria.recuperar without huella; the vector literal goes through PostgREST.
    recuperada = memoria.recuperar(
        service_client, drogueria_id=formatos["a"], doc_type="comparativa", huella=None, perfil=_perfil(),
        embeber=lambda _texto: E0,
    )

    assert recuperada.formato_id is None
    assert recuperada.formato_similar is not None
    assert recuperada.formato_similar.id == formatos["ids"]["cercano"]
    assert [(l.nivel, l.instruccion) for l in recuperada.lecciones] == [("similitud", "lección cercana")]


def test_un_vector_de_otra_dimension_no_corta_la_recuperacion(service_client, formatos, caplog):
    # S6 and review advisory R3-003 of 0054: SQL raises on a dimension mismatch; recuperar degrades.
    with pytest.raises(APIError):
        _buscar(service_client, formatos["a"], [1.0, 0.0, 0.0], 0.85)

    with caplog.at_level(logging.WARNING):
        recuperada = memoria.recuperar(
            service_client, drogueria_id=formatos["a"], doc_type="comparativa", huella=None, perfil=_perfil(),
            embeber=lambda _texto: [1.0, 0.0, 0.0],
        )

    assert recuperada.formato_similar is None
    assert recuperada.lecciones == []
    assert "similitud" in caplog.text
