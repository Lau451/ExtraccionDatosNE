from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DocumentType = Literal["comparativa", "licitacion", "cotizacion", "orden_compra"]

# D7 — mismo valor que frontend/constants.ts (Phase 6). Introducida acá porque
# GET .../filas (Phase 3) ya necesita el tope para decidir `editable`; Phase 4
# reusa esta misma constante para el chequeo de `filas` en el body de validar.
MAX_FILAS_EDITABLES = 500

# T1b (carga-asincrona) — único lugar donde vive el set de statuses "validables"
# de extraction_results. Antes de esta tarea, `leer_filas_extraccion` y
# `validar_extraccion` (service.py) tenían cada uno su propia tupla literal
# `("completed", "partial")`, repetida y con riesgo de divergir.
# 'processing' (robot corriendo en background, T1) y 'failed' quedan afuera --
# ninguno de los dos tiene datos utilizables para materializar.
#
# T1 (validar-extraccion-organizacion): `repository.py::listar_extracciones` YA
# NO filtra por este set -- el listado devuelve los 4 estados (para que la
# pantalla muestre el estado real de cada extracción). ESTADOS_VALIDABLES sigue
# siendo la única fuente de verdad para el guard de validación
# (`leer_filas_extraccion` / `validar_extraccion` abajo).
ESTADOS_VALIDABLES = ("completed", "partial")


class FilaLicitacionIn(BaseModel):
    """Mismos nombres de columna que el CSV de licitación/cotización."""

    model_config = ConfigDict(extra="forbid")
    item: str
    descripcion: str
    cantidad: str


class FilaComparativaIn(BaseModel):
    """Mismos nombres de columna que el CSV de comparativa."""

    model_config = ConfigDict(extra="forbid")
    renglon: str
    proveedor: str
    marca: str | None = None
    precio: str


class FilaOrdenCompraIn(BaseModel):
    """Un renglón de orden de compra confirmado por el usuario (D7/D13.1)."""

    model_config = ConfigDict(extra="forbid")
    # El número de línea que el documento declaró, si lo declaró (C10). Se
    # persiste TAL CUAL (trimeado; vacío/whitespace -> NULL) en
    # oc_items.numero_renglon_documento, solo para mostrar (0030) -- pero
    # NUNCA determina oc_items.numero_renglon, que sigue siendo el ordinal
    # 1..N que _materializar_orden_compra() asigna por POSICIÓN en esta lista
    # al confirmar (D13.1). Sin unicidad: dos filas pueden repetir el mismo
    # numero_renglon_documento sin conflicto.
    numero_renglon_documento: str | None = None
    descripcion: str
    cantidad: str
    precio_unitario: str  # obligatorio; manual si la extracción no lo detectó
    producto_id: str | None = None  # opcional (D11)


class EntregaPlanIn(BaseModel):
    """Una entrega del plan de una orden de compra (D8).

    Ajuste post-shipping (2026-09-21): ya NO viaja en `OrdenCompraOverride` --
    la división en entregas se sacó del flujo de confirmación de OC y se
    mueve a una fase futura de matching contra presupuesto, todavía sin
    diseñar (bloqueada por Sistemas). Se conserva esta clase sin usar porque
    esa fase futura la va a reusar tal cual."""

    model_config = ConfigDict(extra="forbid")
    numero_entrega: int
    plazo_dias: int | None = None
    # None -> reparto automático parejo de cada renglón entre todas las entregas
    # (D8, repartir_cantidad). La clave es la POSICIÓN 1-based de la fila en
    # OrdenCompraOverride.filas -- el mismo numero_renglon que se asigna al
    # confirmar (D13.1).
    cantidades_por_posicion: dict[str, str] | None = None


class OrdenCompraOverride(BaseModel):
    """Payload de confirmación de una orden de compra (D7) -- bloque propio,
    no una extensión del campo `filas` existente (licitación/comparativa)."""

    model_config = ConfigDict(extra="forbid")
    numero_oc: str
    # El id del cliente que el usuario CONFIRMÓ en pantalla -- venga de un
    # alias, de un CUIT o de la búsqueda manual, el backend no distingue ni lo
    # infiere (D3).
    cliente_id: str
    # Texto de cabecera que originó la confirmación. Es lo que se aprende en
    # oc_cliente_alias (D3.1). None -> no se aprende nada, no es un error.
    razon_social_extraida: str | None = None
    fecha_emision: date | None = None
    direccion_entrega: str | None = None
    # oc-export-direccion-presupuesto (0042): el resto de la dirección de entrega,
    # partida al extraer. direccion_entrega queda con calle y número.
    codigo_postal_entrega: str | None = None
    notas_entrega: str | None = None
    notas: str | None = None
    # T2 (oc-entregas-planificacion) -- cantidad de entregas declarada por el
    # documento (robot_orden_compra.py:86), tal cual llega de la cabecera
    # conciliada del grupo (D13.1): string sin validar acá, igual que el
    # resto de los campos de cabecera. `_materializar_orden_compra` la
    # convierte a un entero positivo (default 1 si viene vacía/inválida).
    cantidad_entregas: str | None = None
    filas: list[FilaOrdenCompraIn]


class NuevoProcesoIn(BaseModel):
    """presupuestador-v1 T2b (S2, S8): validating a licitación or a directa
    starts its proceso comercial. `clase` is the class chosen at validation
    ('cotizacion' = directa); `nombre_licitacion` is required for a licitación
    and ignored for a directa, which is numbered per cliente."""

    model_config = ConfigDict(extra="forbid")
    clase: Literal["licitacion", "cotizacion"]
    cliente_id: str
    nombre_licitacion: str | None = None


class ValidarExtraccionRequest(BaseModel):
    proceso_comercial_id: str | None = None
    nuevo_proceso: NuevoProcesoIn | None = None
    # None  -> materializa desde el CSV (comportamiento actual, retrocompatible)
    # lista -> materializa desde acá; el CSV en disco NO se toca (D2)
    filas: list[FilaLicitacionIn] | list[FilaComparativaIn] | None = Field(default=None)
    orden_compra: OrdenCompraOverride | None = None  # NUEVO (D7)


class ResultadoValidarExtraccion(BaseModel):
    extraction_id: str
    document_type: DocumentType
    proceso_comercial_id: str | None  # CAMBIO: era `str` -- NULL en la ruta OC
    filas_creadas: int
    comparativa_id: str | None = None
    reemplazo_version_anterior: bool = False
    orden_compra_id: str | None = None  # NUEVO
    # Siempre 0 desde el ajuste post-shipping (2026-09-21): la materialización
    # de entregas se sacó del flujo de confirmación. Se conserva el campo (en
    # vez de sacarlo) para no romper el contrato de API sin necesidad.
    entregas_creadas: int = 0
    renglones_sin_producto: int = 0  # NUEVO (D11)
    extracciones_validadas: int = 1  # NUEVO (D13) -- miembros del grupo marcados


class ExtraccionResumen(BaseModel):
    id: str
    document_type: DocumentType
    source_filename: str
    row_count: int
    status: str
    # T1 (validar-extraccion-organizacion) -- mensaje legible cuando
    # status='failed' (mismo campo que persiste
    # services/extraccion/persistent_output.py::marcar_extraccion_fallida).
    # None en cualquier otro estado.
    error_msg: str | None = None
    validado: bool
    proceso_comercial_id: str | None
    proceso_comercial_nombre: str | None
    created_at: datetime
    # D13/D13.1 (gap post-Phase 7, task 7.13) -- persistido, para que el
    # indicador de agrupación del listado sobreviva a un refetch/recarga sin
    # depender solo del estado en memoria del front (`gruposLocales`).
    grupo_id: str | None = None
    # D11 (Phase 4, cambio orden-compra-matching-presupuesto) -- re-entrada a
    # la pantalla de matching desde el listado. Resuelto por un lookup APARTE
    # contra `ordenes_compra.extraction_id` (service.listar_extracciones), no
    # embebido en extraction_results. Distinto de
    # ResultadoValidarExtraccion.orden_compra_id (C7, ya existe desde
    # 3b37fca3): ese es el campo de la respuesta de validar UNA extracción,
    # este es el del LISTADO. `ordenes_compra.extraction_id` guarda solo UNA
    # de las N extracciones de un grupo multi-archivo (D13/D13.1 del cambio
    # padre) -- las N-1 restantes quedan en `None`, aceptado explícitamente.
    orden_compra_id: str | None = None
    # T1 (validar-extraccion-organizacion) -- uploader (extraction_results.
    # subido_por, migración 0029). None en filas creadas antes de la
    # migración, o si la persistencia del uploader no estaba disponible al
    # subir el documento; en ese caso nunca matchea el filtro "Solo mías"
    # (decisión de usuario, 2026-09-26). No se expone `es_mia`: el frontend ya
    # tiene el id del usuario autenticado (AuthContext.Perfil.id) y puede
    # comparar `subido_por` contra ese id sin que el backend duplique el
    # cálculo.
    subido_por: str | None = None
    # Nombre completo ("nombre apellido") resuelto por el embed
    # `usuarios(nombre, apellido)` de `repository.listar_extracciones` --
    # None cuando subido_por es None (extracción sin uploader conocido).
    subido_por_nombre: str | None = None


class MiembroGrupo(BaseModel):
    """Un miembro de un grupo de extracciones de orden de compra (D13)."""

    extraction_id: str
    source_filename: str


class ProblemaFila(BaseModel):
    """A problem the comparativas agent found (`traza.problemas` of the result JSON), as the
    validation screen shows it (comparativas-agente-formatos 2.6)."""

    tipo: str
    severidad: Literal["error", "advertencia"]
    bloque: int | None = None
    detalle: str


class FilasExtraccionOut(BaseModel):
    extraction_id: str
    document_type: DocumentType
    row_count: int
    filas_leidas: int
    editable: bool
    columnas: list[str]
    filas: list[dict[str, str]]
    # D13/D13.1 -- solo relevante para document_type='orden_compra'. grupo_id
    # None y miembros=[] para el resto de los tipos (comportamiento actual,
    # retrocompatible).
    grupo_id: str | None = None
    miembros: list[MiembroGrupo] = Field(default_factory=list)
    advertencias_cabecera: list[str] = Field(default_factory=list)
    # NUEVO (T2, extraccion-duplicado-link) -- la pantalla de validación necesita
    # saber si esta extracción ya fue validada (y, para OC, adónde ir) para no
    # ofrecer una segunda confirmación que el backend de todas formas rechaza
    # (ck_oc_extraction_unica). Mismo lookup que ExtraccionResumen.orden_compra_id
    # (D11): aparte contra ordenes_compra.extraction_id, resuelto por CUALQUIER
    # miembro del grupo cuando corresponde -- ordenes_compra.extraction_id ancla
    # solo UNA fila del grupo multi-archivo (D13/D13.1).
    validado: bool
    orden_compra_id: str | None = None
    # presupuestador-v1 T3: the proceso a validated licitación/directa created,
    # so the screen can offer its matching. None until validated, and for an OC.
    proceso_comercial_id: str | None = None
    # comparativas-agente-formatos 2.6: the agent's problems (errors and warnings)
    # keyed by normalized renglón, also for renglones without a visible row; the
    # ones without renglón in advertencias_generales. Empty for other document
    # types and when the result JSON has no usable trace.
    advertencias_por_renglon: dict[str, list[ProblemaFila]] = Field(default_factory=dict)
    advertencias_generales: list[ProblemaFila] = Field(default_factory=list)


# -- Resolución de cliente (D3 / D3.1 / D3.2, Phase 3) -----------------------

OrigenCandidato = Literal["alias", "cuit", "cuit_compartido", "ninguno"]


class CandidatoCliente(BaseModel):
    cliente_id: str
    razon_social: str
    cuit: str | None
    codigo_interno: str | None
    tipo: str
    activo: bool  # false -> el front lo muestra deshabilitado con el motivo
    cuit_no_exclusivo: bool  # true -> es una sede de un CUIT institucional (C6)


class CandidatoClienteOut(BaseModel):
    origen: OrigenCandidato
    # 1 elemento  -> sugerencia única (alias, o CUIT exclusivo)
    # N elementos -> candidatos de un CUIT compartido; el usuario elige (C6)
    # 0 elementos -> el usuario busca a mano (D3.2)
    candidatos: list[CandidatoCliente]
    cuit_extraido: str | None  # ya normalizado a 11 dígitos, o None
    razon_social_extraida: str | None  # texto crudo, tal cual salió del documento
    advertencias: list[str]  # CUIT malformado, tercero sin rol cliente, etc.


# -- Agrupación multi-archivo (D13 / D13.1, Phase 4) -------------------------


class AgruparExtraccionesRequest(BaseModel):
    """Cuerpo de POST /extracciones/agrupar y POST /extracciones/desagrupar
    (D13 § Agrupar después -- mismo shape para las dos operaciones, no se
    justifica un modelo separado para la inversa)."""

    extraction_ids: list[str] = Field(min_length=2)
