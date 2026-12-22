"""Notice of formats that keep falling in `otro` (comparativas-agente-formatos task 3.9b, design.md 3.9 / DEC-10;
odd/tasks/comparativas-3-9b-aviso-formatos.md).

When an extraction is validated, presupuestacion reads, through the database (design.md section 2), the sessions of
v_formatos_sin_clasificar (owned by extraccion_ia) of the last 90 days that are in no notice yet (sesiones_sin_aviso,
migration 0057), groups them into patterns (same huella or same non-null clave_ejes, transitively) and registers with
registrar_aviso_formato every pattern of 3 sessions, or of any size when it shares a key with an open notice (the
counter keeps growing after the window moved on). Then every open notice not notified yet is delivered to each
active admin of the droguería once, under a 10-minute lease (notificando_desde, taken with the database clock by
tomar_turno_aviso_formato, migration 0058), skipping admins who already have it or a notice merged into it,
and marked notificado_at; a failed delivery releases the lease so the next validation retries. A growing counter
does not notify again. The development team sees the open notices in the superadmin screen (task 3.9c, PA-9).

The rule (90 days, 3 sessions) are initial values, to adjust with real data (design 3.9)."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from supabase import Client

from services.presupuestacion.core.database import get_service_client
from services.presupuestacion.core.exceptions import NotFoundError
from services.presupuestacion.notificaciones import repository as repo
from services.presupuestacion.notificaciones.service import crear_notificacion

logger = logging.getLogger(__name__)

VENTANA = timedelta(days=90)
MINIMO_SESIONES = 3
LEASE_NOTIFICACION = timedelta(minutes=10)
TIPO = "formato_sin_clasificar"


@dataclass(frozen=True)
class Patron:
    sesiones: tuple[str, ...]
    huellas: tuple[str, ...]
    claves_ejes: tuple[str, ...]
    primera_sesion_at: datetime
    ultima_sesion_at: datetime


def clave_canonica(clave_ejes: dict[str, Any] | None) -> str | None:
    """clave_ejes as canonical JSON text (sorted keys), the form stored in formatos_sin_clasificar_avisos."""
    if not clave_ejes:
        return None
    return json.dumps(clave_ejes, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _fecha(valor: str | datetime) -> datetime:
    return valor if isinstance(valor, datetime) else datetime.fromisoformat(valor)


def agrupar_patrones(filas: Iterable[dict[str, Any]], *, minimo: int = MINIMO_SESIONES) -> list[Patron]:
    """Connected groups of sessions linked by an equal huella or an equal non-null clave_ejes, with at least
    `minimo` distinct sessions, ordered by their first session."""
    sesiones: dict[str, dict[str, Any]] = {}
    for fila in filas:
        sesiones.setdefault(fila["session_id"], fila)

    padre = {sesion: sesion for sesion in sesiones}

    def raiz(sesion: str) -> str:
        while padre[sesion] != sesion:
            padre[sesion] = padre[padre[sesion]]
            sesion = padre[sesion]
        return sesion

    primera_por_clave: dict[tuple[str, str], str] = {}
    for sesion, fila in sesiones.items():
        for clave in (("huella", fila.get("huella")), ("ejes", clave_canonica(fila.get("clave_ejes")))):
            if clave[1] is None:
                continue
            if clave in primera_por_clave:
                padre[raiz(sesion)] = raiz(primera_por_clave[clave])
            else:
                primera_por_clave[clave] = sesion

    grupos: dict[str, list[dict[str, Any]]] = {}
    for sesion, fila in sesiones.items():
        grupos.setdefault(raiz(sesion), []).append(fila)

    patrones = []
    for grupo in grupos.values():
        if len(grupo) < minimo:
            continue
        fechas = [_fecha(f["created_at"]) for f in grupo]
        patrones.append(
            Patron(
                sesiones=tuple(sorted(f["session_id"] for f in grupo)),
                huellas=tuple(sorted({f["huella"] for f in grupo if f.get("huella")})),
                claves_ejes=tuple(sorted({c for f in grupo if (c := clave_canonica(f.get("clave_ejes")))})),
                primera_sesion_at=min(fechas),
                ultima_sesion_at=max(fechas),
            )
        )
    return sorted(patrones, key=lambda p: (p.primera_sesion_at, p.sesiones))


def _entregar(client: Client, *, drogueria_id: str, aviso: dict[str, Any], ahora: datetime) -> None:
    """Delivers one pending notice to every active admin, once each, and marks it notified."""
    admins = repo.listar_admins_activos(client, drogueria_id=drogueria_id)
    if not admins:  # nobody to tell yet: the notice stays pending and is retried on the next detection
        return
    if not repo.tomar_turno_notificacion(client, aviso_id=aviso["id"], plazo=LEASE_NOTIFICACION):
        return  # another detection is delivering it
    try:
        # A previous partial delivery of this notice, or of a notice merged into it, may have reached some admins.
        familia = [aviso["id"], *repo.avisos_fusionados_en(client, aviso_id=aviso["id"])]
        for admin in admins:
            if repo.admin_ya_notificado(
                client, drogueria_id=drogueria_id, destinatario_id=admin["id"], aviso_ids=familia
            ):
                continue
            crear_notificacion(
                client,
                drogueria_id=drogueria_id,
                destinatario_id=admin["id"],
                tipo=TIPO,
                titulo="Formato de documento sin clasificar",
                mensaje=(
                    f"{aviso['contador']} documentos tienen un formato que no encaja en los tipos conocidos. "
                    "El equipo de desarrollo lo va a revisar; la extracción sigue funcionando."
                ),
                prioridad="media",
                origen="sistema",
                metadata={"aviso_id": aviso["id"], "contador": aviso["contador"], "huellas": aviso["huellas"]},
            )
        repo.marcar_aviso_notificado(client, aviso_id=aviso["id"], ahora=ahora)
    except Exception:
        try:
            repo.soltar_turno_notificacion(client, aviso_id=aviso["id"])
        except Exception:  # noqa: BLE001 - the delivery error below is the one that matters; the lease expires
            logger.exception(
                "No se pudo soltar el turno del aviso de formatos sin clasificar (aviso_id=%s); vence en %s",
                aviso["id"],
                LEASE_NOTIFICACION,
            )
        raise


def _registrar_patrones(client: Client, *, drogueria_id: str, ahora: datetime) -> list[dict[str, Any]]:
    filas = repo.listar_sesiones_sin_aviso(client, drogueria_id=drogueria_id, desde=ahora - VENTANA)
    if not filas:
        return []
    abiertos = repo.claves_de_avisos_abiertos(client, drogueria_id=drogueria_id)
    huellas_abiertas = {h for aviso in abiertos for h in aviso["huellas"]}
    claves_abiertas = {c for aviso in abiertos for c in aviso["claves_ejes"]}
    registrados: list[dict[str, Any]] = []
    for patron in agrupar_patrones(filas, minimo=1):
        comparte = huellas_abiertas.intersection(patron.huellas) or claves_abiertas.intersection(patron.claves_ejes)
        if len(patron.sesiones) < MINIMO_SESIONES and not comparte:
            continue
        try:
            aviso = repo.registrar_aviso_formato(
                client,
                drogueria_id=drogueria_id,
                huellas=list(patron.huellas),
                claves_ejes=list(patron.claves_ejes),
                sesiones=list(patron.sesiones),
                primera_sesion_at=patron.primera_sesion_at,
                ultima_sesion_at=patron.ultima_sesion_at,
                minimo=MINIMO_SESIONES,
            )
        except Exception:  # noqa: BLE001 - one pattern must not stop the others (review R4-004)
            logger.exception(
                "No se pudo registrar un patrón de formatos sin clasificar (drogueria_id=%s, huellas=%s)",
                drogueria_id,
                list(patron.huellas),
            )
            continue
        if aviso is not None:
            registrados.append(aviso)
    return registrados


def detectar_formatos_sin_clasificar(
    client: Client, *, drogueria_id: str, ahora: datetime | None = None
) -> list[dict[str, Any]]:
    """Registers the patterns of the droguería's new sessions (last 90 days, in no notice yet) and delivers every open
    notice not notified yet. Returns the notices registered now ({aviso_id, creado, contador, notificado}). A failure
    registering one pattern or delivering one notice is logged and the others go on; a failure reading the new
    sessions is logged and the delivery of pending notices still runs (review R4-002 of 6623b7c)."""
    ahora = ahora or datetime.now(timezone.utc)
    try:
        registrados = _registrar_patrones(client, drogueria_id=drogueria_id, ahora=ahora)
    except Exception:  # noqa: BLE001 - delivery does not depend on reading the new sessions
        logger.exception("No se pudieron leer las sesiones sin clasificar (drogueria_id=%s)", drogueria_id)
        registrados = []

    for aviso in repo.avisos_pendientes_de_notificar(client, drogueria_id=drogueria_id):
        try:
            _entregar(client, drogueria_id=drogueria_id, aviso=aviso, ahora=ahora)
        except Exception:  # noqa: BLE001 - one notice's delivery must not stop the others
            logger.exception(
                "No se pudo notificar el aviso de formatos sin clasificar (drogueria_id=%s, aviso_id=%s)",
                drogueria_id,
                aviso["id"],
            )
    return registrados


# ---------- superadmin screen (task 3.9c, odd/tasks/comparativas-3-9c-pantalla-avisos.md) ----------
# The routes are guarded by `formatos_sin_clasificar.gestionar` (superadmin only); that guard is the authorization.
# The service client writes (the table has no write policy) and reads every droguería's notices.


def listar_avisos_abiertos_para_endpoint() -> list[dict[str, Any]]:
    """Open notices of every droguería, oldest first. Closed and merged notices are history, not work."""
    return repo.listar_avisos_abiertos(get_service_client())


def cerrar_aviso_para_endpoint(*, aviso_id: str, usuario_id: str) -> dict[str, Any]:
    """Closes an open notice (estado 'cerrado', cerrado_at now, cerrado_por the caller). No notification is sent; a
    closed notice no longer absorbs sessions, so the same pattern opens a new one (task 3.9b)."""
    aviso = repo.cerrar_aviso(
        get_service_client(), aviso_id=aviso_id, cerrado_por=usuario_id, ahora=datetime.now(timezone.utc)
    )
    if aviso is None:
        raise NotFoundError("No hay un aviso abierto con ese id")
    return aviso
