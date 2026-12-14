from typing import Any, Iterable, TypeVar

from supabase import Client

# .in_() codifica cada valor en la URL (GET): con un lote grande de
# extraction_ids de golpe la URL supera el límite del servidor y PostgREST
# devuelve 400 Bad Request. Mismo criterio y mismo tamaño que
# oc_presupuesto/repository.py::_TAMANO_LOTE (D3) e imports/repository.py.
_TAMANO_LOTE = 200

_T = TypeVar("_T")


def _en_lotes(items: list[_T], tamano: int = _TAMANO_LOTE) -> Iterable[list[_T]]:
    for inicio in range(0, len(items), tamano):
        yield items[inicio : inicio + tamano]


def buscar_extraction_result(client: Client, *, extraction_id: str) -> dict[str, Any] | None:
    resultado = (
        client.table("extraction_results").select("*").eq("id", extraction_id).limit(1).execute()
    )
    return resultado.data[0] if resultado.data else None


def buscar_proceso_comercial(client: Client, *, proceso_comercial_id: str) -> dict[str, Any] | None:
    resultado = (
        client.table("procesos_comerciales")
        .select("id, drogueria_id, cliente_id, clase")
        .eq("id", proceso_comercial_id)
        .limit(1)
        .execute()
    )
    return resultado.data[0] if resultado.data else None


def buscar_cliente_con_razon_social(client: Client, *, cliente_id: str) -> dict[str, Any] | None:
    """presupuestador-v1 T2b -- `clientes` shares its id with `terceros`, where
    the razon_social lives."""
    resultado = (
        client.table("clientes")
        .select("id, drogueria_id, terceros(razon_social)")
        .eq("id", cliente_id)
        .limit(1)
        .execute()
    )
    return resultado.data[0] if resultado.data else None


def renombrar_proceso_comercial(
    client: Client, *, proceso_comercial_id: str, nombre: str, usuario_id: str
) -> None:
    client.table("procesos_comerciales").update(
        {"nombre": nombre, "updated_by": usuario_id}
    ).eq("id", proceso_comercial_id).execute()


def contar_procesos_de_cliente(client: Client, *, cliente_id: str, clase: str) -> int:
    """Every proceso of the cliente and class, soft-deleted included, so a
    directa number is never reused."""
    resultado = (
        client.table("procesos_comerciales")
        .select("id", count="exact")
        .eq("cliente_id", cliente_id)
        .eq("clase", clase)
        .execute()
    )
    return resultado.count or 0


def _grupos_del_usuario(client: Client, *, subido_por: str) -> list[str]:
    """F4 (validar-extraccion-organizacion) -- grupos (D13/D13.1) a los que
    pertenece al menos una fila subida por `subido_por`, para que "Solo
    mías" trate al grupo como unidad (decisión de usuario: si el usuario
    subió una parte de una OC partida en varios archivos, "Solo mías"
    devuelve el grupo ENTERO, no solo su fila).

    Sin filtro de `validado` acá a propósito: el estado validado de la fila
    PROPIA del usuario dentro de un grupo puede no coincidir con el
    `validado` que está pidiendo `listar_extracciones` (p. ej. la fila
    propia ya quedó validada pero otro miembro del mismo grupo, subido por
    otro usuario, sigue pendiente). Si este lookup filtrara por el mismo
    `validado`, ese grupo quedaría sin ningún criterio que lo traiga y el
    otro miembro se perdería -- justo lo que "grupo = unidad" busca evitar.
    El `validado` de `listar_extracciones` se sigue aplicando en la query
    principal, así que incluir de más acá nunca cuela una fila con el
    `validado` equivocado."""
    resultado = (
        client.table("extraction_results")
        .select("grupo_id")
        .eq("subido_por", subido_por)
        .not_.is_("grupo_id", None)
        .execute()
    )
    return sorted({fila["grupo_id"] for fila in resultado.data})


def listar_extracciones(
    client: Client,
    *,
    validado: bool | None,
    limit: int,
    offset: int,
    subido_por: str | None = None,
) -> list[dict[str, Any]]:
    # Con validado=False el plan pega contra idx_er_sin_validar (drogueria_id,
    # created_at DESC) WHERE validado = FALSE -- índice parcial ya materializado
    # en ese orden, sin sort extra. RLS (er_sel / mismo_tenant) es la frontera de
    # tenant; no hay filtro manual por drogueria_id acá (§8.1 -- superadmin tiene
    # drogueria_id NULL y quedaría sin resultados si lo agregáramos).
    #
    # T1 (validar-extraccion-organizacion): el listado YA NO filtra por
    # ESTADOS_VALIDABLES -- 'processing'/'failed' vuelven a aparecer para que la
    # pantalla muestre el estado real de cada extracción (antes desaparecían sin
    # dejar rastro). El guard de estados validables sigue intacto en
    # leer_filas_extraccion / validar_extraccion (service.py): abrir el listado no
    # habilita validar una fila no validable. error_msg/subido_por se agregan al
    # select para el badge de error y el filtro "Solo mías"; el embed de
    # `usuarios` resuelve el nombre del uploader en el mismo viaje, mismo
    # criterio que `procesos_comerciales(nombre)`. Hint `!fk_er_subidopor`
    # obligatorio: la base real también tiene fk_er_validadopor hacia
    # `usuarios`, y sin el hint PostgREST rechaza el embed por ambiguo
    # (PGRST201). La clave del resultado sigue siendo `usuarios`.
    #
    # F4 (validar-extraccion-organizacion): "Solo mías" (subido_por) trata al
    # grupo (D13/D13.1) como unidad -- un grupo es una sola OC partida en
    # varios archivos, y antes de F4 un grupo con miembros subidos por
    # distintos usuarios quedaba cortado a la mitad en "Solo mías" (la
    # pantalla mostraba una OC incompleta y "Desagrupar" mandaba una lista
    # parcial de ids). Con `_grupos_del_usuario` se resuelven primero los
    # grupos a los que el caller pertenece y se arma `.or_(subido_por.eq.<id>
    # ,grupo_id.in.(<ids>))`: fila propia O cualquier fila de un grupo
    # propio. Sin grupos, se mantiene el `.eq("subido_por", ...)` plano de
    # siempre. No se trocea en `_TAMANO_LOTE`/`_en_lotes` como
    # `listar_ordenes_compra_por_extraction_ids`: esto es UNA query paginada
    # con `.range()`, no una serie de `.in_()` sueltos -- trocear implicaría
    # fusionar a mano resultados de páginas distintas. La cantidad de grupos
    # de un usuario es chica en la práctica (D13.1); si algún día no lo es,
    # el problema real es de UX (demasiados grupos abiertos a la vez), no de
    # esta query.
    query = (
        client.table("extraction_results")
        .select(
            "id, document_type, source_filename, row_count, status, error_msg, "
            "validado, proceso_comercial_id, created_at, grupo_id, subido_por, "
            "procesos_comerciales(nombre), usuarios!fk_er_subidopor(nombre, apellido)"
        )
        .order("created_at", desc=True)
        .range(offset, offset + limit - 1)
    )
    if validado is not None:
        query = query.eq("validado", validado)
    if subido_por is not None:
        grupos = _grupos_del_usuario(client, subido_por=subido_por)
        if grupos:
            ids_grupos = ",".join(grupos)
            query = query.or_(f"subido_por.eq.{subido_por},grupo_id.in.({ids_grupos})")
        else:
            query = query.eq("subido_por", subido_por)
    return query.execute().data


def listar_ordenes_compra_por_extraction_ids(
    client: Client, *, extraction_ids: list[str]
) -> list[dict[str, Any]]:
    """D11 (Phase 4) -- lookup aparte para poblar
    `ExtraccionResumen.orden_compra_id` en el listado: `ordenes_compra` no se
    trae embebida en `listar_extracciones` porque la relación es 1:1 opcional
    y solo hace falta el id. Acotado a las extracciones del lote que se está
    listando (`in_()`, troceado en lotes de 200, D3 § mismo criterio que
    oc_presupuesto/repository.py). Un grupo multi-archivo (D13/D13.1 del
    cambio padre) deja `extraction_id` en UNA sola fila de `ordenes_compra`
    -- las demás extracciones del grupo simplemente no aparecen acá, y el
    caller las deja en `None` (D11, aceptado explícitamente)."""
    if not extraction_ids:
        return []
    ordenes: list[dict[str, Any]] = []
    for lote in _en_lotes(extraction_ids):
        resultado = (
            client.table("ordenes_compra")
            .select("id, extraction_id")
            .in_("extraction_id", lote)
            .execute()
        )
        ordenes.extend(resultado.data)
    return ordenes


def actualizar_extraction_result(
    client: Client, *, extraction_id: str, campos: dict[str, Any]
) -> dict[str, Any]:
    return (
        client.table("extraction_results")
        .update(campos)
        .eq("id", extraction_id)
        .execute()
        .data[0]
    )


def insertar_extraccion_correccion(client: Client, fila: dict[str, Any]) -> dict[str, Any]:
    """comparativas stage 3a S3: one row per validated comparativa (only the backend writes,
    with service_role; migration 0050)."""
    return client.table("extraccion_correcciones").insert(fila).execute().data[0]


def buscar_formato_documento(
    client: Client, *, drogueria_id: str, doc_type: str, huella: str
) -> dict[str, Any] | None:
    """comparativas 3.3 S6: the format of (drogueria_id, doc_type, huella), `{id, activo}`. Filtered by
    drogueria_id explicitly: the backend reads with service_role (no RLS)."""
    resultado = (
        client.table("formatos_documento")
        .select("id, activo")
        .eq("drogueria_id", drogueria_id)
        .eq("doc_type", doc_type)
        .eq("huella", huella)
        .limit(1)
        .execute()
    )
    return resultado.data[0] if resultado.data else None


def guardar_formato_documento(client: Client, fila: dict[str, Any]) -> dict[str, Any]:
    """comparativas 3.3 S6, S7: the format of `fila` (drogueria_id, doc_type, huella), `{id, activo}`.
    An existing format is returned as stored and never updated (an inactive one stays inactive);
    a missing one is inserted ignoring a duplicate (a concurrent save of the same huella ends with
    one row) and read back."""
    clave = {
        "drogueria_id": fila["drogueria_id"],
        "doc_type": fila["doc_type"],
        "huella": fila["huella"],
    }
    existente = buscar_formato_documento(client, **clave)
    if existente is not None:
        return existente
    client.table("formatos_documento").upsert(
        fila, on_conflict="drogueria_id,doc_type,huella", ignore_duplicates=True
    ).execute()
    guardado = buscar_formato_documento(client, **clave)
    if guardado is None:
        raise RuntimeError(f"formato con huella {fila['huella']!r} no encontrado después de guardarlo")
    return guardado


def insertar_items_proceso(client: Client, filas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not filas:
        return []
    return client.table("items_proceso").insert(filas).execute().data


def listar_items_proceso_por_proceso(
    client: Client, *, proceso_comercial_id: str
) -> list[dict[str, Any]]:
    return (
        client.table("items_proceso")
        .select("id, numero_renglon")
        .eq("proceso_comercial_id", proceso_comercial_id)
        .execute()
        .data
    )


def buscar_comparativa_vigente(
    client: Client, *, proceso_comercial_id: str
) -> dict[str, Any] | None:
    resultado = (
        client.table("comparativas")
        .select("*")
        .eq("proceso_comercial_id", proceso_comercial_id)
        .eq("es_vigente", True)
        .limit(1)
        .execute()
    )
    return resultado.data[0] if resultado.data else None


def invalidar_comparativa(client: Client, *, comparativa_id: str) -> None:
    client.table("comparativas").update({"es_vigente": False}).eq("id", comparativa_id).execute()


def crear_comparativa(client: Client, fila: dict[str, Any]) -> dict[str, Any]:
    return client.table("comparativas").insert(fila).execute().data[0]


def insertar_ofertas_items(client: Client, filas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not filas:
        return []
    return client.table("ofertas_items").insert(filas).execute().data


def actualizar_oferta_item(
    client: Client, *, oferta_item_id: str, campos: dict[str, Any]
) -> None:
    client.table("ofertas_items").update(campos).eq("id", oferta_item_id).execute()


# -- resolución de cliente (D3/D3.1) -- lectura/escritura directa de
# oc_cliente_alias (tabla propia de extraccion/, ver nota de frontera de
# design.md) y de terceros/clientes (D1: acceso directo a la tabla permitido,
# solo se prohíbe importar el repository de otro módulo -- mismo precedente
# que pcp/imports/repository.py::buscar_tercero_por_codigo). ---------------


def buscar_alias_cliente(
    client: Client, *, drogueria_id: str, texto_normalizado: str
) -> dict[str, Any] | None:
    """Nivel 1 de D3 -- match exacto por el índice único uq_oca. Trae embebidos
    los datos del cliente (y del tercero que comparte su id) para que el
    service pueda armar el CandidatoCliente en un solo viaje."""
    resultado = (
        client.table("oc_cliente_alias")
        .select(
            "id, cliente_id, veces_confirmado, "
            "clientes(id, tipo, activo, terceros(razon_social, codigo_interno, cuit, cuit_no_exclusivo))"
        )
        .eq("drogueria_id", drogueria_id)
        .eq("texto_extraido_normalizado", texto_normalizado)
        .limit(1)
        .execute()
    )
    return resultado.data[0] if resultado.data else None


def upsert_alias_cliente(
    client: Client,
    *,
    drogueria_id: str,
    texto_normalizado: str,
    texto_original: str,
    cliente_id: str,
    usuario_id: str | None,
) -> dict[str, Any]:
    """UPSERT sobre uq_oca (drogueria_id, texto_extraido_normalizado) -- D3.1.
    La última confirmación gana: si ya existía un alias con el MISMO
    cliente_id, incrementa veces_confirmado (reconfirmación); si el cliente
    difiere (corrección), resetea a 1 -- un alias corregido es un alias nuevo y
    no hereda la confianza del mapeo equivocado. No es un UPSERT atómico de una
    sola sentencia SQL (PostgREST no expone `ON CONFLICT DO UPDATE SET x =
    CASE...`): lee el estado previo primero y decide en Python, mismo criterio
    que el resto de este repository."""
    existente = buscar_alias_cliente(
        client, drogueria_id=drogueria_id, texto_normalizado=texto_normalizado
    )
    if existente is not None and existente["cliente_id"] == cliente_id:
        veces_confirmado = existente["veces_confirmado"] + 1
    else:
        veces_confirmado = 1

    fila: dict[str, Any] = {
        "drogueria_id": drogueria_id,
        "texto_extraido_normalizado": texto_normalizado,
        "texto_extraido_original": texto_original,
        "cliente_id": cliente_id,
        "veces_confirmado": veces_confirmado,
        "updated_by": usuario_id,
    }
    if existente is None:
        fila["created_by"] = usuario_id

    return (
        client.table("oc_cliente_alias")
        .upsert(fila, on_conflict="drogueria_id,texto_extraido_normalizado")
        .execute()
        .data[0]
    )


def buscar_clientes_por_cuit(
    client: Client, *, drogueria_id: str, cuit_normalizado: str
) -> list[dict[str, Any]]:
    """Nivel 2 de D3 -- terceros ⋈ clientes por CUIT. Embed LEFT (default de
    PostgREST): un tercero con ese CUIT pero sin fila de rol en `clientes`
    vuelve con `clientes=None`, y es el service quien decide omitirlo y
    agregar la advertencia (no es candidato porque no es cliente)."""
    resultado = (
        client.table("terceros")
        .select(
            "id, razon_social, codigo_interno, cuit, cuit_no_exclusivo, "
            "clientes(id, tipo, activo)"
        )
        .eq("drogueria_id", drogueria_id)
        .eq("cuit", cuit_normalizado)
        .is_("deleted_at", None)
        .execute()
    )
    return resultado.data


# -- agrupación multi-archivo (D13/D13.1) -- lectura/escritura directa de
# extraction_results.grupo_id, mismo criterio de acceso directo del resto de
# este repository. ------------------------------------------------------


def listar_miembros_de_grupo(client: Client, *, grupo_id: str) -> list[dict[str, Any]]:
    """Miembros de un grupo de extracciones OC, en el mismo orden en que
    `_leer_filas_grupo` concatena sus filas: `created_at ASC, id ASC`
    (determinista, sin columna extra -- D13 § Lectura del grupo)."""
    return (
        client.table("extraction_results")
        .select(
            "id, source_filename, csv_disk_path, drogueria_id, document_type, "
            "validado, grupo_id, created_at"
        )
        .eq("grupo_id", grupo_id)
        .order("created_at")
        .order("id")
        .execute()
        .data
    )


def actualizar_grupo_id(
    client: Client, *, extraction_id: str, grupo_id: str | None
) -> dict[str, Any]:
    """Setea (camino b, agrupar) o limpia (desagrupar) grupo_id en una sola
    fila de extraction_results."""
    return (
        client.table("extraction_results")
        .update({"grupo_id": grupo_id})
        .eq("id", extraction_id)
        .execute()
        .data[0]
    )


def marcar_validadas(
    client: Client, *, extraction_ids: list[str], usuario_id: str, validado_at: str
) -> None:
    """Bulk sobre el grupo (D13.1 § Confirmación) -- usada por
    `_materializar_orden_compra` (Phase 5) para marcar TODOS los miembros de
    un grupo como validado=true con el mismo validado_por/validado_at, no
    solo el que el usuario abrió."""
    if not extraction_ids:
        return
    client.table("extraction_results").update(
        {"validado": True, "validado_por": usuario_id, "validado_at": validado_at}
    ).in_("id", extraction_ids).execute()


# -- materialización de orden de compra (D1/D7/D8/D13.1) -- escritura directa
# a las tablas de compras/ (ordenes_compra/oc_items/entregas_oc/
# entregas_oc_items), SIN importar compras/repository.py -- frontera de
# módulos, mismo precedente que pcp/imports/repository.py. -------------------


def buscar_cliente_por_id(client: Client, *, cliente_id: str) -> dict[str, Any] | None:
    """Chequeo de `_validar_orden_compra_override`: existe / es cliente / es de
    la droguería (`clientes` es la tabla de ROL -- una fila acá ya implica "es
    cliente", sin necesidad de discriminar tipo)."""
    resultado = (
        client.table("clientes")
        .select("id, drogueria_id, tipo, activo")
        .eq("id", cliente_id)
        .limit(1)
        .execute()
    )
    return resultado.data[0] if resultado.data else None


def crear_orden_compra(client: Client, fila: dict[str, Any]) -> dict[str, Any]:
    return client.table("ordenes_compra").insert(fila).execute().data[0]


def borrar_orden_compra(client: Client, *, orden_compra_id: str) -> None:
    """Compensación manual (no hay transacción real vía PostgREST): usada por
    `_materializar_orden_compra` para deshacer el insert de `ordenes_compra`
    cuando un insert posterior (oc_items/entregas_oc/...) falla, evitando
    dejar una fila huérfana que bloquearía un reintento vía
    `uq_oc_por_cliente`."""
    client.table("ordenes_compra").delete().eq("id", orden_compra_id).execute()


def insertar_oc_items(client: Client, filas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not filas:
        return []
    return client.table("oc_items").insert(filas).execute().data


def crear_entrega_oc(client: Client, fila: dict[str, Any]) -> dict[str, Any]:
    return client.table("entregas_oc").insert(fila).execute().data[0]


def insertar_entregas_oc_items(
    client: Client, filas: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    if not filas:
        return []
    return client.table("entregas_oc_items").insert(filas).execute().data


def listar_usuarios_por_rol(
    client: Client,
    *,
    drogueria_id: str,
    roles: tuple[str, ...],
    excluir_id: str | None = None,
) -> list[dict[str, Any]]:
    query = (
        client.table("usuarios")
        .select("id")
        .eq("drogueria_id", drogueria_id)
        .eq("activo", True)  # no avisar a usuarios desactivados (D6, defecto #3)
        .in_("rol", roles)
    )
    if excluir_id is not None:
        query = query.neq("id", excluir_id)  # no auto-notificar al que validó
    return query.execute().data
