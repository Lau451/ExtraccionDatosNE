from datetime import datetime, timezone
from typing import Any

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

_PAGINA_SIN_CLASIFICAR = 1000  # PostgREST's default max rows; read page by page so nothing is cut off


def listar_sesiones_sin_clasificar(
    client: Client, *, drogueria_id: str, desde: datetime
) -> list[dict[str, Any]]:
    """Rows of v_formatos_sin_clasificar (service_role only) of one droguería created at or after `desde`."""
    filas: list[dict[str, Any]] = []
    while True:
        pagina = (
            client.table("v_formatos_sin_clasificar")
            .select("session_id,created_at,huella,clave_ejes")
            .eq("drogueria_id", drogueria_id)
            .gte("created_at", desde.isoformat())
            .order("created_at")
            .order("session_id")
            .range(len(filas), len(filas) + _PAGINA_SIN_CLASIFICAR - 1)
            .execute()
            .data
        )
        filas.extend(pagina)
        if len(pagina) < _PAGINA_SIN_CLASIFICAR:
            return filas


def sesiones_en_avisos_cerrados(client: Client, *, drogueria_id: str) -> set[str]:
    filas = (
        client.table("formatos_sin_clasificar_avisos")
        .select("sesiones")
        .eq("drogueria_id", drogueria_id)
        .eq("estado", "cerrado")
        .execute()
        .data
    )
    return {sesion for fila in filas for sesion in fila["sesiones"]}


def registrar_aviso_formato(
    client: Client,
    *,
    drogueria_id: str,
    huellas: list[str],
    claves_ejes: list[str],
    sesiones: list[str],
    primera_sesion_at: datetime,
    ultima_sesion_at: datetime,
) -> dict[str, Any]:
    """registrar_aviso_formato (0057): {aviso_id, creado, contador, notificado}."""
    return client.rpc(
        "registrar_aviso_formato",
        {
            "p_drogueria_id": drogueria_id,
            "p_huellas": huellas,
            "p_claves_ejes": claves_ejes,
            "p_sesiones": sesiones,
            "p_primera_sesion_at": primera_sesion_at.isoformat(),
            "p_ultima_sesion_at": ultima_sesion_at.isoformat(),
        },
    ).execute().data[0]


def reclamar_notificacion_aviso(client: Client, *, aviso_id: str) -> bool:
    """Sets notificado_at only while it is NULL: of two concurrent detections, only one notifies."""
    return bool(
        client.table("formatos_sin_clasificar_avisos")
        .update({"notificado_at": datetime.now(timezone.utc).isoformat()})
        .eq("id", aviso_id)
        .is_("notificado_at", "null")
        .execute()
        .data
    )


def liberar_notificacion_aviso(client: Client, *, aviso_id: str) -> None:
    """Clears the claim after a failed delivery, so the next detection notifies again (review R4-002 of 0057)."""
    client.table("formatos_sin_clasificar_avisos").update({"notificado_at": None}).eq("id", aviso_id).execute()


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
