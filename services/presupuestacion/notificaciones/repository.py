import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from postgrest.exceptions import APIError
from supabase import Client


def crear_notificacion(client: Client, fila: dict[str, Any]) -> dict[str, Any]:
    return client.table("notificaciones").insert(fila).execute().data[0]


def crear_entrega(client: Client, fila: dict[str, Any]) -> dict[str, Any]:
    return client.table("notificacion_entregas").insert(fila).execute().data[0]


def preferencias_de_tipo(client: Client, *, usuario_id: str, tipo: str) -> list[dict[str, Any]]:
    return (
        client.table("notificacion_preferencias")
        .select("*")
        .eq("usuario_id", usuario_id)
        .eq("tipo", tipo)
        .execute()
        .data
    )


def obtener_notificacion(client: Client, *, notificacion_id: str) -> dict[str, Any] | None:
    resultado = (
        client.table("notificaciones").select("*").eq("id", notificacion_id).limit(1).execute()
    )
    return resultado.data[0] if resultado.data else None


def listar_no_leidas(client: Client, *, destinatario_id: str) -> list[dict[str, Any]]:
    return (
        client.table("notificaciones")
        .select("*")
        .eq("destinatario_id", destinatario_id)
        .is_("leida_at", None)
        .is_("archivada_at", None)
        .order("created_at", desc=True)
        .execute()
        .data
    )


def marcar_leida(client: Client, *, notificacion_id: str) -> dict[str, Any]:
    return (
        client.table("notificaciones")
        .update({"leida_at": datetime.now(timezone.utc).isoformat()})
        .eq("id", notificacion_id)
        .execute()
        .data[0]
    )


def marcar_archivada(client: Client, *, notificacion_id: str) -> dict[str, Any]:
    return (
        client.table("notificaciones")
        .update({"archivada_at": datetime.now(timezone.utc).isoformat()})
        .eq("id", notificacion_id)
        .execute()
        .data[0]
    )


def upsert_preferencia(client: Client, fila: dict[str, Any]) -> dict[str, Any]:
    return (
        client.table("notificacion_preferencias")
        .upsert(fila, on_conflict="usuario_id,tipo,canal")
        .execute()
        .data[0]
    )


def listar_preferencias(client: Client, *, usuario_id: str) -> list[dict[str, Any]]:
    return (
        client.table("notificacion_preferencias")
        .select("*")
        .eq("usuario_id", usuario_id)
        .execute()
        .data
    )


# ---------- formatos sin clasificar (comparativas 3.9b, migrations 0055-0057) ----------

_PAGINA_SIN_AVISO = 500
_FUNCION_INEXISTENTE = "PGRST202"  # PostgREST: the RPC is not in the schema cache
logger = logging.getLogger(__name__)


def _iso_utc(momento: datetime) -> str:
    return momento.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def listar_sesiones_sin_aviso(client: Client, *, drogueria_id: str, desde: datetime) -> list[dict[str, Any]]:
    """sesiones_sin_aviso (0057): rows of v_formatos_sin_clasificar of one droguería since `desde` whose session is in
    no notice yet. Read page by page until an empty page, whatever PostgREST's max-rows is (review R3-005), keyed by
    (created_at, session_id) rather than by offset: a session absorbed into a notice by a concurrent validation between
    two pages cannot shift the remaining rows out of this read (review R3-003 of 6623b7c)."""
    filas: list[dict[str, Any]] = []
    while True:
        consulta = client.rpc("sesiones_sin_aviso", {"p_drogueria_id": drogueria_id, "p_desde": _iso_utc(desde)})
        if filas:
            creada = _iso_utc(datetime.fromisoformat(filas[-1]["created_at"]))
            sesion = filas[-1]["session_id"]
            consulta = consulta.or_(f"created_at.gt.{creada},and(created_at.eq.{creada},session_id.gt.{sesion})")
        pagina = consulta.order("created_at").order("session_id").limit(_PAGINA_SIN_AVISO).execute().data
        if not pagina:
            return filas
        filas.extend(pagina)


def claves_de_avisos_abiertos(client: Client, *, drogueria_id: str) -> list[dict[str, Any]]:
    return (
        client.table("formatos_sin_clasificar_avisos")
        .select("huellas,claves_ejes")
        .eq("drogueria_id", drogueria_id)
        .eq("estado", "abierto")
        .execute()
        .data
    )


def registrar_aviso_formato(
    client: Client,
    *,
    drogueria_id: str,
    huellas: list[str],
    claves_ejes: list[str],
    sesiones: list[str],
    primera_sesion_at: datetime,
    ultima_sesion_at: datetime,
    minimo: int,
) -> dict[str, Any] | None:
    """registrar_aviso_formato (0057): {aviso_id, creado, contador, notificado}, or None when the pattern is below
    `minimo` and no open notice shares a key with it."""
    filas = client.rpc(
        "registrar_aviso_formato",
        {
            "p_drogueria_id": drogueria_id,
            "p_huellas": huellas,
            "p_claves_ejes": claves_ejes,
            "p_sesiones": sesiones,
            "p_primera_sesion_at": _iso_utc(primera_sesion_at),
            "p_ultima_sesion_at": _iso_utc(ultima_sesion_at),
            "p_minimo": minimo,
        },
    ).execute().data
    return filas[0] if filas else None


def avisos_pendientes_de_notificar(client: Client, *, drogueria_id: str) -> list[dict[str, Any]]:
    return (
        client.table("formatos_sin_clasificar_avisos")
        .select("id,contador,huellas")
        .eq("drogueria_id", drogueria_id)
        .eq("estado", "abierto")
        .is_("notificado_at", "null")
        .order("created_at")
        .execute()
        .data
    )


def tomar_turno_notificacion(client: Client, *, aviso_id: str, plazo: timedelta) -> bool:
    """tomar_turno_aviso_formato (0058): takes the notice's delivery lease (notificando_desde) while it is not notified
    and nobody holds a live lease, with the database clock (verifier advisory 3): of two concurrent detections only one
    delivers; a lease older than `plazo` (a dead request) is taken over. Without 0058 (code deployed first, or 0058
    reverted) it falls back to the 0057 conditional UPDATE with the app clock and warns (review R4-001 of 09aafaa)."""
    try:
        return client.rpc(
            "tomar_turno_aviso_formato", {"p_aviso_id": aviso_id, "p_plazo_segundos": int(plazo.total_seconds())}
        ).execute().data is True
    except APIError as error:
        if error.code != _FUNCION_INEXISTENTE:
            raise
    logger.warning("tomar_turno_aviso_formato no existe (falta aplicar la migración 0058): turno con el reloj de la app")
    ahora = datetime.now(timezone.utc)
    return bool(
        client.table("formatos_sin_clasificar_avisos")
        .update({"notificando_desde": _iso_utc(ahora)})
        .eq("id", aviso_id)
        .is_("notificado_at", "null")
        .eq("estado", "abierto")
        .or_(f"notificando_desde.is.null,notificando_desde.lt.{_iso_utc(ahora - plazo)}")
        .execute()
        .data
    )


def marcar_aviso_notificado(client: Client, *, aviso_id: str, ahora: datetime) -> None:
    client.table("formatos_sin_clasificar_avisos").update(
        {"notificado_at": _iso_utc(ahora), "notificando_desde": None}
    ).eq("id", aviso_id).execute()


def soltar_turno_notificacion(client: Client, *, aviso_id: str) -> None:
    client.table("formatos_sin_clasificar_avisos").update({"notificando_desde": None}).eq("id", aviso_id).execute()


def avisos_fusionados_en(client: Client, *, aviso_id: str) -> list[str]:
    """Ids of every notice merged into this one, directly or through another merged notice (estado 'fusionado')."""
    fusionados: list[str] = []
    frontera = [aviso_id]
    while frontera:
        frontera = [
            fila["id"]
            for fila in client.table("formatos_sin_clasificar_avisos")
            .select("id")
            .in_("fusionado_en", frontera)
            .execute()
            .data
            if fila["id"] not in fusionados
        ]
        fusionados.extend(frontera)
    return fusionados


def admin_ya_notificado(client: Client, *, drogueria_id: str, destinatario_id: str, aviso_ids: list[str]) -> bool:
    """Whether this admin already has a notification of one of these notices: a retry after a partial delivery, or a
    notice merged into this one after reaching them (verifier advisory 2), skips them."""
    return bool(
        client.table("notificaciones")
        .select("id")
        .eq("drogueria_id", drogueria_id)
        .eq("destinatario_id", destinatario_id)
        .eq("tipo", "formato_sin_clasificar")
        .in_("metadata->>aviso_id", aviso_ids)
        .limit(1)
        .execute()
        .data
    )


_CAMPOS_AVISO = (
    "id,drogueria_id,estado,contador,huellas,claves_ejes,primera_sesion_at,ultima_sesion_at,created_at,"
    "cerrado_at,cerrado_por"
)


def listar_avisos_abiertos(client: Client) -> list[dict[str, Any]]:
    """Open notices of every droguería, oldest first (superadmin screen, task 3.9c). Read page by page until an empty
    page, keyed by (created_at, id) like listar_sesiones_sin_aviso, so PostgREST's max-rows cannot silently truncate
    the list (review R3-003 of review-10985f51079d9b90)."""
    avisos: list[dict[str, Any]] = []
    while True:
        consulta = client.table("formatos_sin_clasificar_avisos").select(_CAMPOS_AVISO).eq("estado", "abierto")
        if avisos:
            creado = _iso_utc(datetime.fromisoformat(avisos[-1]["created_at"]))
            aviso_id = avisos[-1]["id"]
            consulta = consulta.or_(f"created_at.gt.{creado},and(created_at.eq.{creado},id.gt.{aviso_id})")
        pagina = consulta.order("created_at").order("id").limit(_PAGINA_SIN_AVISO).execute().data
        if not pagina:
            return avisos
        avisos.extend(pagina)


def cerrar_aviso(client: Client, *, aviso_id: str, cerrado_por: str, ahora: datetime) -> dict[str, Any] | None:
    """Closes the notice only while it is open (conditional UPDATE): the closed notice, or None when no open notice
    has that id (unknown, already closed or merged), in which case nothing changed."""
    momento = _iso_utc(ahora)
    filas = (
        client.table("formatos_sin_clasificar_avisos")
        .update({"estado": "cerrado", "cerrado_at": momento, "cerrado_por": cerrado_por, "updated_at": momento})
        .eq("id", aviso_id)
        .eq("estado", "abierto")
        .execute()
        .data
    )
    return filas[0] if filas else None


def listar_admins_activos(client: Client, *, drogueria_id: str) -> list[dict[str, Any]]:
    return (
        client.table("usuarios")
        .select("id")
        .eq("drogueria_id", drogueria_id)
        .eq("activo", True)
        .eq("rol", "admin")
        .order("id")
        .execute()
        .data
    )
