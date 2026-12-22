from datetime import datetime
from typing import Literal

from pydantic import BaseModel

TipoNotificacion = Literal[
    "oc_creada", "evento_vencido", "evento_asignado", "ia_completada",
    "error_automatizacion", "comparativa_disponible", "presupuesto_aprobado",
    "presupuesto_pendiente", "proceso_por_vencer", "entrega_atrasada",
    "precio_por_vencer", "sistema", "otro",
    # gestor-pcp PR11 (design.md D10, tasks.md 11.9) -- edición aditiva:
    # cierre de un PCP con `PCP_REPRICING_AUTOMATICO` activo notifica al
    # solicitante que el PCP está listo (services/pcp/negociacion/service.py::
    # _notificar_y_repricing_si_corresponde).
    "pcp_cerrada",
    # comparativas 3.9b (migration 0057): a pattern of documents keeps falling in `otro`; the droguería's
    # admins are told once per notice (services/presupuestacion/notificaciones/formatos_sin_clasificar.py).
    "formato_sin_clasificar",
]
Prioridad = Literal["baja", "media", "alta", "urgente"]
OrigenNotificacion = Literal["usuario", "ia", "automatizacion", "webhook", "api", "sistema"]
Canal = Literal["web", "email", "whatsapp", "sms", "push", "webhook"]

CANALES_DEFAULT: tuple[Canal, ...] = ("web",)


class NotificacionOut(BaseModel):
    id: str
    drogueria_id: str
    destinatario_id: str
    tipo: str
    titulo: str
    mensaje: str | None
    prioridad: str
    url_destino: str | None
    origen: str
    leida_at: datetime | None
    archivada_at: datetime | None
    created_at: datetime


class NotificacionPreferenciaUpsert(BaseModel):
    tipo: TipoNotificacion
    canal: Canal
    habilitada: bool = True


class NotificacionPreferenciaOut(BaseModel):
    id: str
    usuario_id: str
    tipo: str
    canal: str
    habilitada: bool


class AvisoFormatoSinClasificarOut(BaseModel):
    """A notice of formatos_sin_clasificar_avisos (migration 0057) as the superadmin screen sees it (task 3.9c)."""

    id: str
    drogueria_id: str
    estado: str
    contador: int
    huellas: list[str]
    claves_ejes: list[str]
    primera_sesion_at: datetime
    ultima_sesion_at: datetime
    created_at: datetime
    cerrado_at: datetime | None = None
    cerrado_por: str | None = None
