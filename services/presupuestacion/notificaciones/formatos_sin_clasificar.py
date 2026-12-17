"""Notice of formats that keep falling in `otro` (comparativas-agente-formatos task 3.9b, design.md 3.9 / DEC-10;
odd/tasks/comparativas-3-9b-aviso-formatos.md).

When an extraction is validated, presupuestacion reads v_formatos_sin_clasificar (owned by extraccion_ia, through the
database: design.md section 2) for the droguería, groups its sessions of the last 90 days into patterns (same huella
or same non-null clave_ejes, transitively) and registers every pattern of 3 sessions with registrar_aviso_formato
(migration 0057), which keeps one open notice per pattern with its counter. A notice whose admins were not notified
yet is claimed (notificado_at), each active admin of the droguería gets one `formato_sin_clasificar` notification,
and a failed delivery releases the claim so the next detection retries. A growing counter does not notify again.
The development team sees the open notices in the superadmin screen (task 3.9c, PA-9).

The rule (90 days, 3 sessions) are initial values, to adjust with real data (design 3.9)."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from supabase import Client

from services.presupuestacion.notificaciones import repository as repo
from services.presupuestacion.notificaciones.service import crear_notificacion

logger = logging.getLogger(__name__)

VENTANA = timedelta(days=90)
MINIMO_SESIONES = 3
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


def _notificar_admins(client: Client, *, drogueria_id: str, aviso: dict[str, Any], patron: Patron) -> None:
    admins = repo.listar_admins_activos(client, drogueria_id=drogueria_id)
    if not admins:  # nobody to tell yet: the notice stays pending and is retried on the next detection
        return
    if not repo.reclamar_notificacion_aviso(client, aviso_id=aviso["aviso_id"]):
        return  # another detection already claimed it
    try:
        for admin in admins:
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
                metadata={
                    "aviso_id": aviso["aviso_id"],
                    "contador": aviso["contador"],
                    "huellas": list(patron.huellas),
                },
            )
    except Exception:
        repo.liberar_notificacion_aviso(client, aviso_id=aviso["aviso_id"])
        raise


def detectar_formatos_sin_clasificar(
    client: Client, *, drogueria_id: str, ahora: datetime | None = None
) -> list[dict[str, Any]]:
    """Registers every pattern of the droguería's last 90 days and notifies its admins of the notices not yet
    notified. Returns the registered notices ({aviso_id, creado, contador, notificado}). Sessions of a closed notice
    do not count again. A failure of one notice's notification is logged and the others go on."""
    ahora = ahora or datetime.now(timezone.utc)
    cerradas = repo.sesiones_en_avisos_cerrados(client, drogueria_id=drogueria_id)
    filas = [
        fila
        for fila in repo.listar_sesiones_sin_clasificar(client, drogueria_id=drogueria_id, desde=ahora - VENTANA)
        if fila["session_id"] not in cerradas
    ]
    avisos = []
    for patron in agrupar_patrones(filas):
        aviso = repo.registrar_aviso_formato(
            client,
            drogueria_id=drogueria_id,
            huellas=list(patron.huellas),
            claves_ejes=list(patron.claves_ejes),
            sesiones=list(patron.sesiones),
            primera_sesion_at=patron.primera_sesion_at,
            ultima_sesion_at=patron.ultima_sesion_at,
        )
        avisos.append(aviso)
        if aviso["notificado"]:
            continue
        try:
            _notificar_admins(client, drogueria_id=drogueria_id, aviso=aviso, patron=patron)
        except Exception:  # noqa: BLE001 - one notice's delivery must not stop the others
            logger.exception(
                "No se pudo notificar el aviso de formatos sin clasificar (drogueria_id=%s, aviso_id=%s)",
                drogueria_id,
                aviso["aviso_id"],
            )
    return avisos
