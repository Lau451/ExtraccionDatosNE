import csv
import json
import logging
import math
import re
import uuid
from datetime import datetime, timezone
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from pathlib import PurePath
from typing import Any

from postgrest.exceptions import APIError
from pydantic import ValidationError as PydanticValidationError
from supabase import Client

from services.presupuestacion.core.audit import registrar_cambio, registrar_evento_ciclo_vida
from services.presupuestacion.core.database import get_service_client
from services.presupuestacion.core.exceptions import (
    ConflictError,
    ExtraccionNoDisponibleError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from services.presupuestacion.core.texto import normalizar_descripcion
from services.presupuestacion.extraccion import repository as repo
from services.presupuestacion.extraccion.correcciones import calcular_correcciones
from services.presupuestacion.extraccion.models import (
    ESTADOS_VALIDABLES,
    MAX_FILAS_EDITABLES,
    CandidatoCliente,
    CandidatoClienteOut,
    ExtraccionResumen,
    FilasExtraccionOut,
    MiembroGrupo,
    NuevoProcesoIn,
    OrdenCompraOverride,
    ProblemaFila,
    ResultadoValidarExtraccion,
)
from services.presupuestacion.matching.service import registrar_matching, resolver_matching
from services.presupuestacion.procesos_comerciales.models import ProcesoComercialCreate
from services.presupuestacion.procesos_comerciales.service import crear_proceso_comercial
from services.presupuestacion.notificaciones.formatos_sin_clasificar import detectar_formatos_sin_clasificar
from services.presupuestacion.notificaciones.service import crear_notificacion

logger = logging.getLogger(__name__)

# document_type que materializan en items_proceso (mismo robot de extracción para ambos
# hoy — la distinción cotizacion/licitacion vive en procesos_comerciales.clase, no acá).
_TIPOS_ITEMS_PROCESO = {"licitacion", "cotizacion"}

_ROLES_NOTIFICACION_REEMPLAZO = ("admin", "gerencia", "lider_comercial")

# document_type que tienen lectura de filas implementada para GET .../filas
# (Phase 5 -- orden_compra se agrega acá: _leer_filas_grupo() concatena el
# grupo, sin CSV materializado nuevo -- la lectura sigue siendo por CSV en
# disco, uno por miembro).
_TIPOS_CON_LECTURA_DE_FILAS = {"licitacion", "cotizacion", "comparativa", "orden_compra"}

_UNIQUE_VIOLATION_OC = "23505"


def _leer_filas_csv_con_columnas(
    csv_disk_path: str | None,
) -> tuple[list[str], list[dict[str, str]]]:
    """Origen único de lectura del CSV crudo -- columnas en el orden real del
    DictReader (§8.2) + filas. `_leer_filas_csv` es un atajo sobre esto para los
    callers que solo necesitan las filas (materialización)."""
    if not csv_disk_path:
        raise ExtraccionNoDisponibleError(
            "Esta extracción no tiene archivo de resultados asociado"
        )
    try:
        with open(csv_disk_path, encoding="utf-8", newline="") as archivo:
            reader = csv.DictReader(archivo, delimiter=";")
            filas = list(reader)
            columnas = list(reader.fieldnames or [])
    except OSError as exc:
        raise ExtraccionNoDisponibleError(
            "El archivo de la extracción no está disponible — "
            "puede que el volumen compartido no esté montado"
        ) from exc
    return columnas, filas


def _leer_filas_csv(csv_disk_path: str | None) -> list[dict[str, str]]:
    _, filas = _leer_filas_csv_con_columnas(csv_disk_path)
    return filas


def _precio_para_orden(fila: dict[str, str]) -> Decimal:
    try:
        return Decimal((fila.get("precio") or "").strip().replace(",", "."))
    except InvalidOperation:
        # El extractor solo escribe precios válidos; un CSV tocado a mano no
        # rompe la lectura, la fila queda al final de su renglón.
        return Decimal("Infinity")


def _normalizar_renglon(renglon: Any) -> str:
    """Same rule as the comparativas extractor's `normalizar_renglon`: "1", "1.0",
    " 1 " and "01" are "1"; other numbers ("3.1", "12-A") as written."""
    texto = str(renglon).strip()
    entero = re.fullmatch(r"(\d+)(?:\.0+)?", texto)
    return str(int(entero.group(1))) if entero else texto


def _advertencias_del_resultado(
    resultado_path: str | None,
) -> tuple[dict[str, list[ProblemaFila]], list[ProblemaFila]]:
    """comparativas-agente-formatos 2.6: the agent's problems (`traza.problemas` of the
    result JSON), by normalized renglón plus the ones without renglón, in JSON order.
    Never fails: no path, an unreadable or invalid file, or a JSON without a usable
    trace give nothing; a malformed problem is skipped. The JSON's flat `advertencias`
    strings are not used: they are already in `traza.problemas`."""
    por_renglon: dict[str, list[ProblemaFila]] = {}
    generales: list[ProblemaFila] = []
    if not resultado_path:
        return por_renglon, generales
    try:
        with open(resultado_path, encoding="utf-8") as archivo:
            resultado = json.load(archivo)
    except (OSError, ValueError) as exc:
        logger.warning(
            "advertencias por renglón: no se pudo leer el resultado %s — %s: %s",
            resultado_path, type(exc).__name__, exc,
        )
        return por_renglon, generales

    traza = resultado.get("traza") if isinstance(resultado, dict) else None
    problemas = traza.get("problemas") if isinstance(traza, dict) else None
    if not isinstance(problemas, list):
        return por_renglon, generales
    for crudo in problemas:
        if not isinstance(crudo, dict):
            continue
        try:
            problema = ProblemaFila.model_validate(crudo)
        except PydanticValidationError:
            continue
        renglon = crudo.get("renglon")
        if renglon is None or not str(renglon).strip():
            generales.append(problema)
        else:
            por_renglon.setdefault(_normalizar_renglon(renglon), []).append(problema)
    return por_renglon, generales


def _top_3_por_renglon(filas: list[dict[str, str]]) -> list[dict[str, str]]:
    """PA-1 opción B (comparativas-agente-formatos, DEC-3): el CSV de
    comparativa trae todas las ofertas; la pantalla de validación y
    `ofertas_items` llevan las 3 más baratas por renglón. Misma regla que
    aplicaba el extractor antes de 0.9: precio numérico ascendente, empates en
    orden de lectura, renglones en el orden en que aparecen. Un CSV viejo (que
    ya trae solo el top 3) queda igual."""
    por_renglon: dict[str, list[dict[str, str]]] = {}
    for fila in filas:
        por_renglon.setdefault((fila.get("renglon") or "").strip(), []).append(fila)
    return [
        fila
        for ofertas in por_renglon.values()
        for fila in sorted(ofertas, key=_precio_para_orden)[:3]
    ]


def _nombre_completo_usuario(usuario_embed: dict[str, Any]) -> str | None:
    """T1 (validar-extraccion-organizacion) -- "nombre apellido" a partir del
    embed `usuarios(nombre, apellido)` de `repository.listar_extracciones`.
    apellido es nullable en `usuarios` (docs/schema/rls_final.sql); se omite
    si falta en vez de dejar un espacio colgando."""
    nombre = (usuario_embed.get("nombre") or "").strip()
    apellido = (usuario_embed.get("apellido") or "").strip()
    completo = f"{nombre} {apellido}".strip()
    return completo or None


def listar_extracciones(
    client: Client,
    *,
    validado: bool | None,
    limit: int,
    offset: int,
    solo_mias_usuario_id: str | None = None,
) -> list[ExtraccionResumen]:
    filas = repo.listar_extracciones(
        client, validado=validado, limit=limit, offset=offset, subido_por=solo_mias_usuario_id
    )
    # D11 (Phase 4) -- lookup aparte por extraction_id, no embebido: solo
    # UNA de las N extracciones de un grupo multi-archivo tiene fila en
    # ordenes_compra (el ancla que _materializar_orden_compra usó), así que
    # el mapa queda incompleto a propósito y .get() resuelve None para el
    # resto (aceptado explícitamente, D11). Lote vacío no llama al lookup.
    ordenes = (
        repo.listar_ordenes_compra_por_extraction_ids(
            client, extraction_ids=[fila["id"] for fila in filas]
        )
        if filas
        else []
    )
    orden_compra_id_por_extraccion = {orden["extraction_id"]: orden["id"] for orden in ordenes}
    resumenes = []
    for fila in filas:
        proceso_embed = fila.pop("procesos_comerciales", None) or {}
        usuario_embed = fila.pop("usuarios", None) or {}
        resumenes.append(
            ExtraccionResumen(
                **fila,
                proceso_comercial_nombre=proceso_embed.get("nombre"),
                subido_por_nombre=_nombre_completo_usuario(usuario_embed),
                orden_compra_id=orden_compra_id_por_extraccion.get(fila["id"]),
            )
        )
    return resumenes


def _filas_representativas_por_miembro(
    filas: list[dict[str, str]], miembros: list[dict[str, Any]]
) -> list[dict[str, str]]:
    """D13.1 § Cabecera inconsistente: una fila por miembro (la cabecera se
    repite por renglón, D6). Toma la primera fila de cada `_extraction_id`, en
    el mismo orden que `miembros`."""
    primera_por_extraccion: dict[str, dict[str, str]] = {}
    for fila in filas:
        primera_por_extraccion.setdefault(fila["_extraction_id"], fila)
    return [
        primera_por_extraccion[miembro["id"]]
        for miembro in miembros
        if miembro["id"] in primera_por_extraccion
    ]


def _advertencias_cabecera_para_lectura(filas_por_miembro: list[dict[str, str]]) -> list[str]:
    """GET .../filas NUNCA bloquea por cabecera discrepante -- ni siquiera el
    numero_oc, que en `_conciliar_cabecera` SÍ bloquea (pero eso rige la
    CONFIRMACIÓN, no la lectura, D13.1 § Cabecera inconsistente entre
    archivos). Acá el desacuerdo de numero_oc se degrada a advertencia más,
    para que la pantalla lo muestre en rojo antes de que el usuario confirme."""
    try:
        _cabecera, advertencias = _conciliar_cabecera(filas_por_miembro)
    except ValidationError as exc:
        return [str(exc)]
    return advertencias


def _resolver_orden_compra_id(
    client: Client | None,
    *,
    extraction_id: str,
    miembros: list[dict[str, Any]] | None = None,
) -> str | None:
    """Mismo lookup que listar_extracciones (D11) para GET .../filas: aparte
    contra ordenes_compra.extraction_id, resuelto por CUALQUIER miembro del
    grupo cuando corresponde -- ordenes_compra.extraction_id ancla solo UNA
    fila del grupo multi-archivo (D13/D13.1), así que la extracción pedida
    puede no ser esa (§8.2, T2). client=None (default retrocompatible de
    leer_filas_extraccion, usado por los tests unitarios sin DB real) se salta
    el lookup."""
    if client is None:
        return None
    ids = [m["id"] for m in miembros] if miembros is not None else [extraction_id]
    ordenes = repo.listar_ordenes_compra_por_extraction_ids(client, extraction_ids=ids)
    return ordenes[0]["id"] if ordenes else None


def leer_filas_extraccion(
    extraction: dict[str, Any], *, client: Client | None = None
) -> FilasExtraccionOut:
    document_type = extraction["document_type"]
    if document_type not in _TIPOS_CON_LECTURA_DE_FILAS:
        raise ValidationError(
            f"document_type='{document_type}' no tiene lectura de filas implementada"
        )

    # T1c: alineado con `validar_extraccion` de abajo -- `.get("status")` sin
    # default (antes T1 defaulteaba a 'completed'). El único select real que
    # alimenta esta función es GET .../filas (router.py), que siempre trae
    # 'status'; un dict sin esa clave (típicamente un test unitario armado a
    # mano) ahora se trata como no validable en vez de asumir 'completed', igual
    # que un `status` faltante en `validar_extraccion`. 'processing' (robot
    # corriendo) y 'failed' nunca tienen csv_disk_path utilizable; 'partial' se
    # deja pasar sin cambios.
    status = extraction.get("status")
    if status not in ESTADOS_VALIDABLES:
        raise ConflictError(
            f"Esta extracción está en estado '{status}' -- todavía no se puede validar"
        )

    # T2 (extraccion-duplicado-link) -- común a las dos ramas de abajo: la
    # pantalla de validación necesita saber si esta extracción ya fue validada
    # para no ofrecer una segunda confirmación.
    validado = extraction.get("validado", False)

    if document_type == "orden_compra":
        # D13 -- concatena el grupo (grupo_id=NULL se comporta como un archivo
        # suelto, con miembros=[self]).
        columnas, filas_completas, miembros = _leer_filas_grupo(client, extraction=extraction)
        filas_leidas = len(filas_completas)
        editable = filas_leidas <= MAX_FILAS_EDITABLES
        filas_representativas = _filas_representativas_por_miembro(filas_completas, miembros)
        advertencias_cabecera = _advertencias_cabecera_para_lectura(filas_representativas)

        return FilasExtraccionOut(
            extraction_id=extraction["id"],
            document_type=document_type,
            row_count=extraction["row_count"],
            filas_leidas=filas_leidas,
            editable=editable,
            columnas=columnas,
            filas=filas_completas if editable else [],
            grupo_id=extraction.get("grupo_id"),
            miembros=[
                MiembroGrupo(extraction_id=m["id"], source_filename=m["source_filename"])
                for m in miembros
            ],
            advertencias_cabecera=advertencias_cabecera,
            validado=validado,
            orden_compra_id=_resolver_orden_compra_id(
                client, extraction_id=extraction["id"], miembros=miembros
            ),
            proceso_comercial_id=extraction.get("proceso_comercial_id"),
        )

    columnas, filas_completas = _leer_filas_csv_con_columnas(extraction["csv_disk_path"])
    advertencias_por_renglon: dict[str, list[ProblemaFila]] = {}
    advertencias_generales: list[ProblemaFila] = []
    if document_type == "comparativa":
        # PA-1 opción B: se muestran las 3 más baratas por renglón. La pantalla
        # las agrupa por renglón y pagina de a MAX_FILAS_EDITABLES (0.11), así que
        # el tope no bloquea la edición de comparativas.
        filas_completas = _top_3_por_renglon(filas_completas)
        # 2.6: los problemas del agente, también de renglones sin fila visible.
        advertencias_por_renglon, advertencias_generales = _advertencias_del_resultado(
            extraction.get("resultado_path")
        )
    filas_leidas = len(filas_completas)
    editable = document_type == "comparativa" or filas_leidas <= MAX_FILAS_EDITABLES

    return FilasExtraccionOut(
        extraction_id=extraction["id"],
        document_type=document_type,
        row_count=extraction["row_count"],
        filas_leidas=filas_leidas,
        editable=editable,
        columnas=columnas,
        # >500 filas: no se manda una lista gigante que la UI no va a renderizar
        # (§8.2) -- el frontend ya bloquea la edición antes de pedir esto, esto es
        # la red de seguridad del servidor.
        filas=filas_completas if editable else [],
        validado=validado,
        # licitación/comparativa nunca crean fila en ordenes_compra (C7 no toca
        # este campo), así que el lookup siempre da None acá -- se llama igual
        # por consistencia con la rama orden_compra, mismo criterio que
        # listar_extracciones (D11).
        orden_compra_id=_resolver_orden_compra_id(client, extraction_id=extraction["id"]),
        proceso_comercial_id=extraction.get("proceso_comercial_id"),
        advertencias_por_renglon=advertencias_por_renglon,
        advertencias_generales=advertencias_generales,
    )


# -- Resolución de cliente (D3 / D3.1) ---------------------------------------


def _normalizar_cuit(cuit: str | None) -> str | None:
    """Saca guiones/puntos/espacios y exige exactamente 11 dígitos (D3/D6). Un
    CUIT extraído malformado no es un error: se saltea el nivel 2 en silencio
    (el caller registra la advertencia)."""
    if not cuit:
        return None
    digitos = re.sub(r"\D", "", cuit)
    if len(digitos) != 11:
        return None
    return digitos


def _candidato_desde_alias(alias: dict[str, Any]) -> CandidatoCliente | None:
    cliente_embed = alias.get("clientes")
    if cliente_embed is None:
        return None
    tercero_embed = cliente_embed.get("terceros") or {}
    return CandidatoCliente(
        cliente_id=alias["cliente_id"],
        razon_social=tercero_embed.get("razon_social") or "",
        cuit=tercero_embed.get("cuit"),
        codigo_interno=tercero_embed.get("codigo_interno"),
        tipo=cliente_embed.get("tipo") or "",
        activo=cliente_embed.get("activo", True),
        cuit_no_exclusivo=tercero_embed.get("cuit_no_exclusivo", False),
    )


def _candidatos_desde_cuit(filas: list[dict[str, Any]]) -> tuple[list[CandidatoCliente], bool]:
    """Mapea las filas de terceros ⋈ clientes (D3 nivel 2) a CandidatoCliente.
    Un tercero con ese CUIT pero sin fila en `clientes` (embed None) no es un
    candidato -- se omite y el segundo valor de la tupla avisa al caller que
    hubo al menos uno así, para que agregue la advertencia."""
    candidatos: list[CandidatoCliente] = []
    hubo_omitido = False
    for fila in filas:
        cliente_embed = fila.get("clientes")
        if cliente_embed is None:
            hubo_omitido = True
            continue
        candidatos.append(
            CandidatoCliente(
                cliente_id=cliente_embed["id"],
                razon_social=fila.get("razon_social") or "",
                cuit=fila.get("cuit"),
                codigo_interno=fila.get("codigo_interno"),
                tipo=cliente_embed.get("tipo") or "",
                activo=cliente_embed.get("activo", True),
                cuit_no_exclusivo=fila.get("cuit_no_exclusivo", False),
            )
        )
    return candidatos, hubo_omitido


def resolver_cliente_candidato(
    client: Client,
    *,
    drogueria_id: str,
    cuit_extraido: str | None,
    texto_extraido: str | None,
) -> CandidatoClienteOut:
    """Sugiere un cliente para una OC extraída (D3). Corre al abrir la pantalla
    de validación. NUNCA escribe, NUNCA ancla: la confirmación es siempre un
    click del usuario. NUNCA levanta excepción por "no encontrado" -- no
    encontrar es un resultado válido (origen='ninguno').

    Nivel 1 -- oc_cliente_alias por normalizar_descripcion(texto_extraido): exacto.
    Nivel 2 -- terceros.cuit ⋈ clientes: 1 fila (exclusivo) o N (cuit_no_exclusivo, C6).
    Nivel 3 -- sin candidatos; el front usa GET /terceros (D3.2).

    Corta en el primer nivel que devuelva algo (cortocircuito).
    """
    advertencias: list[str] = []

    cuit_normalizado = _normalizar_cuit(cuit_extraido)
    if cuit_extraido and cuit_normalizado is None:
        advertencias.append(
            f'El CUIT extraído ("{cuit_extraido}") no tiene 11 dígitos válidos '
            "— se omite la búsqueda por CUIT"
        )

    texto_normalizado = normalizar_descripcion(texto_extraido) if texto_extraido else ""

    # Nivel 1 -- alias exacto. Gana con cortocircuito aunque el nivel 2 también
    # resuelva (y difiera): es la fuente de más confianza, alguien ya confirmó
    # este texto.
    if texto_normalizado:
        alias = repo.buscar_alias_cliente(
            client, drogueria_id=drogueria_id, texto_normalizado=texto_normalizado
        )
        if alias is not None:
            candidato = _candidato_desde_alias(alias)
            if candidato is not None:
                return CandidatoClienteOut(
                    origen="alias",
                    candidatos=[candidato],
                    cuit_extraido=cuit_normalizado,
                    razon_social_extraida=texto_extraido,
                    advertencias=advertencias,
                )

    # Nivel 2 -- CUIT (exclusivo -> 1 candidato; compartido, C6 -> N candidatos).
    if cuit_normalizado is not None:
        filas = repo.buscar_clientes_por_cuit(
            client, drogueria_id=drogueria_id, cuit_normalizado=cuit_normalizado
        )
        candidatos, hubo_omitido = _candidatos_desde_cuit(filas)
        if hubo_omitido:
            advertencias.append(
                "El CUIT extraído corresponde a un tercero que no es cliente"
            )
        if len(candidatos) == 1:
            return CandidatoClienteOut(
                origen="cuit",
                candidatos=candidatos,
                cuit_extraido=cuit_normalizado,
                razon_social_extraida=texto_extraido,
                advertencias=advertencias,
            )
        if len(candidatos) > 1:
            return CandidatoClienteOut(
                origen="cuit_compartido",
                candidatos=candidatos,
                cuit_extraido=cuit_normalizado,
                razon_social_extraida=texto_extraido,
                advertencias=advertencias,
            )

    # Nivel 3 -- nada. No es un error (D3): el usuario busca a mano (D3.2).
    return CandidatoClienteOut(
        origen="ninguno",
        candidatos=[],
        cuit_extraido=cuit_normalizado,
        razon_social_extraida=texto_extraido,
        advertencias=advertencias,
    )


def obtener_cliente_candidato(client: Client, extraction: dict[str, Any]) -> CandidatoClienteOut:
    """GET /extracciones/{id}/cliente-candidato (D3). Lee `cuit_cliente`/
    `razon_social_cliente` de la primera fila del CSV -- cabecera repetida por
    renglón (D6) -- y delega en resolver_cliente_candidato(). Phase 3 no
    depende de la agrupación (Phase 4): lee solo el CSV propio de esta
    extracción, no _leer_filas_grupo()."""
    filas = _leer_filas_csv(extraction["csv_disk_path"])
    primera_fila = filas[0] if filas else {}
    cuit_extraido = (primera_fila.get("cuit_cliente") or "").strip() or None
    texto_extraido = (primera_fila.get("razon_social_cliente") or "").strip() or None
    return resolver_cliente_candidato(
        client,
        drogueria_id=extraction["drogueria_id"],
        cuit_extraido=cuit_extraido,
        texto_extraido=texto_extraido,
    )


def _registrar_alias_cliente(
    client: Client,
    *,
    drogueria_id: str,
    texto_extraido: str | None,
    cliente_id: str,
    usuario_id: str | None,
) -> None:
    """Aprende el mapeo encabezado -> cliente tras una confirmación EXITOSA
    (D3.1). Se invoca solo desde dentro de una confirmación que ya
    materializó la OC (Phase 5), nunca al abrir la pantalla. texto_extraido
    vacío/None/solo-puntuación -> no se aprende nada, no es un error (y
    tampoco llegaría a violar ck_oca_texto, que además ya lo rechazaría)."""
    if not texto_extraido:
        return
    texto_normalizado = normalizar_descripcion(texto_extraido)
    if not texto_normalizado:
        return
    repo.upsert_alias_cliente(
        client,
        drogueria_id=drogueria_id,
        texto_normalizado=texto_normalizado,
        texto_original=texto_extraido,
        cliente_id=cliente_id,
        usuario_id=usuario_id,
    )


# -- Agrupación multi-archivo (D13 / D13.1) ----------------------------------


def _leer_filas_grupo(
    client: Client, *, extraction: dict[str, Any]
) -> tuple[list[str], list[dict[str, str]], list[dict[str, Any]]]:
    """Solo para document_type='orden_compra' (D13). Devuelve (columnas,
    filas, miembros).

    Concatena las filas de los N miembros TAL CUAL, en orden de grupo. No
    deduplica, no suma cantidades, no renumera y no infiere nada (D13.1).

    grupo_id NULL -> se comporta exactamente como el caso de un archivo (un
    grupo de un solo miembro: la extracción misma).

    Cada fila lleva `_archivo` (source_filename) y `_extraction_id` para que
    el editor muestre de dónde vino y el usuario pueda corregir con
    contexto."""
    grupo_id = extraction.get("grupo_id")
    miembros = (
        repo.listar_miembros_de_grupo(client, grupo_id=grupo_id)
        if grupo_id is not None
        else [extraction]
    )

    columnas: list[str] = []
    filas: list[dict[str, str]] = []
    for miembro in miembros:
        columnas_miembro, filas_miembro = _leer_filas_csv_con_columnas(
            miembro["csv_disk_path"]
        )
        if not columnas:
            columnas = columnas_miembro
        for fila in filas_miembro:
            fila_con_origen = dict(fila)
            fila_con_origen["_archivo"] = miembro["source_filename"]
            fila_con_origen["_extraction_id"] = miembro["id"]
            filas.append(fila_con_origen)

    return columnas, filas, miembros


# Campos de cabecera desnormalizados por fila (D6) que D13.1 § Cabecera
# inconsistente entre archivos solo advierte -- nunca bloquean la
# confirmación. numero_oc es el único campo bloqueante (identifica de forma
# unívoca a la OC) y se trata aparte.
_CAMPOS_CABECERA_ADVERTENCIA = (
    "cuit_cliente",
    "razon_social_cliente",
    "fecha_emision",
    "direccion_entrega",
    "codigo_postal_entrega",
    "notas_entrega",
    "cantidad_entregas",
)


def _valor_mas_frecuente(valores: list[str]) -> str:
    """Empate -> gana el primer miembro (D13.1)."""
    conteo: dict[str, int] = {}
    for valor in valores:
        conteo[valor] = conteo.get(valor, 0) + 1
    mejor_valor = valores[0]
    mejor_conteo = 0
    for valor in valores:
        if conteo[valor] > mejor_conteo:
            mejor_valor = valor
            mejor_conteo = conteo[valor]
    return mejor_valor


def _conciliar_cabecera(
    filas_por_miembro: list[dict[str, str]],
) -> tuple[dict[str, str], list[str]]:
    """D13.1 § Cabecera inconsistente entre archivos. Recibe una fila
    representativa por miembro del grupo (la cabecera se repite por renglón,
    D6 -- el caller pasa una sola fila por `_extraction_id`, no todas).

    numero_oc discrepante bloquea con ValidationError, ANTES de cualquier
    write -- identifica de forma unívoca a la orden de compra. El resto de
    los campos de cabecera solo advierte: la cabecera final se precarga con
    el valor más frecuente entre miembros (empate -> el del primer
    miembro)."""
    valores_numero_oc = [fila.get("numero_oc", "") for fila in filas_por_miembro]
    if len(set(valores_numero_oc)) > 1:
        raise ValidationError(
            "Los archivos del grupo declaran números de orden de compra distintos "
            f"({sorted(set(valores_numero_oc))}) -- resolvé la discrepancia antes de confirmar"
        )

    cabecera: dict[str, str] = {"numero_oc": valores_numero_oc[0]}
    advertencias: list[str] = []

    for campo in _CAMPOS_CABECERA_ADVERTENCIA:
        valores = [fila.get(campo, "") for fila in filas_por_miembro]
        cabecera[campo] = _valor_mas_frecuente(valores)
        if len(set(valores)) > 1:
            advertencias.append(
                f"Los archivos del grupo declaran valores distintos de '{campo}' "
                f"-- se precargó el más frecuente (\"{cabecera[campo]}\")"
            )

    return cabecera, advertencias


def agrupar_extracciones(
    client: Client, *, extraction_ids: list[str], drogueria_id: str | None
) -> str:
    """D13 camino (b) -- POST /extracciones/agrupar. Todas las precondiciones
    se verifican ANTES del UPDATE. `drogueria_id` es la droguería del usuario
    que agrupa (None para superadmin, que no tiene una propia -- en ese caso
    se exige igual que los N miembros compartan drogueria_id ENTRE SÍ,
    porque el router ya no filtra por tenant a un superadmin)."""
    if len(extraction_ids) < 2 or len(set(extraction_ids)) != len(extraction_ids):
        raise ValidationError(
            "Hacen falta al menos 2 ids de extracciones distintos para agrupar"
        )

    extracciones: list[dict[str, Any]] = []
    for extraction_id in extraction_ids:
        extraction = repo.buscar_extraction_result(client, extraction_id=extraction_id)
        if extraction is None:
            raise NotFoundError(f"No se encontró la extracción {extraction_id}")
        extracciones.append(extraction)

    drogueria_ids = {extraction["drogueria_id"] for extraction in extracciones}
    if drogueria_id is not None:
        if drogueria_ids != {drogueria_id}:
            raise ForbiddenError(
                "Todas las extracciones a agrupar deben pertenecer a tu droguería"
            )
    elif len(drogueria_ids) > 1:
        raise ValidationError(
            "Las extracciones seleccionadas pertenecen a droguerías distintas"
        )

    for extraction in extracciones:
        if extraction["document_type"] != "orden_compra":
            raise ValidationError(
                "Solo se pueden agrupar extracciones de tipo 'orden_compra'"
            )
        if extraction["validado"]:
            raise ConflictError("No se puede agrupar una extracción ya validada")

    grupos_existentes = {
        extraction["grupo_id"] for extraction in extracciones if extraction.get("grupo_id")
    }
    if len(grupos_existentes) > 1:
        raise ConflictError(
            "Las extracciones ya pertenecen a grupos distintos "
            "-- fusionar grupos existentes no está soportado"
        )

    grupo_id = next(iter(grupos_existentes), None) or str(uuid.uuid4())

    for extraction in extracciones:
        if extraction.get("grupo_id") != grupo_id:
            repo.actualizar_grupo_id(client, extraction_id=extraction["id"], grupo_id=grupo_id)

    return grupo_id


def desagrupar_extracciones(
    client: Client, *, extraction_ids: list[str], drogueria_id: str | None
) -> None:
    """D13 -- POST /extracciones/desagrupar. Deja grupo_id=NULL en cada id
    recibido; si el grupo original queda con un solo miembro restante, ese
    miembro también se desagrupa (no debe existir un "grupo de uno" que se
    comporte distinto a una extracción suelta)."""
    if not extraction_ids:
        raise ValidationError("Hacen falta ids de extracciones para desagrupar")

    extracciones: list[dict[str, Any]] = []
    for extraction_id in extraction_ids:
        extraction = repo.buscar_extraction_result(client, extraction_id=extraction_id)
        if extraction is None:
            raise NotFoundError(f"No se encontró la extracción {extraction_id}")
        extracciones.append(extraction)

    drogueria_ids = {extraction["drogueria_id"] for extraction in extracciones}
    if drogueria_id is not None and drogueria_ids != {drogueria_id}:
        raise ForbiddenError(
            "Todas las extracciones a desagrupar deben pertenecer a tu droguería"
        )

    for extraction in extracciones:
        if extraction["validado"]:
            raise ConflictError("No se puede desagrupar una extracción ya validada")

    grupos_afectados: set[str] = set()
    for extraction in extracciones:
        grupo_id = extraction.get("grupo_id")
        if grupo_id is not None:
            grupos_afectados.add(grupo_id)
        repo.actualizar_grupo_id(client, extraction_id=extraction["id"], grupo_id=None)

    for grupo_id in grupos_afectados:
        restantes = repo.listar_miembros_de_grupo(client, grupo_id=grupo_id)
        if len(restantes) == 1:
            repo.actualizar_grupo_id(client, extraction_id=restantes[0]["id"], grupo_id=None)


def agrupar_extracciones_para_endpoint(
    *, extraction_ids: list[str], drogueria_id: str | None
) -> str:
    """Corre con service_role -- mismo criterio que validar_extraccion_para_endpoint:
    el router nunca importa el service client directamente."""
    return agrupar_extracciones(
        get_service_client(), extraction_ids=extraction_ids, drogueria_id=drogueria_id
    )


def desagrupar_extracciones_para_endpoint(
    *, extraction_ids: list[str], drogueria_id: str | None
) -> None:
    desagrupar_extracciones(
        get_service_client(), extraction_ids=extraction_ids, drogueria_id=drogueria_id
    )


# -- Materialización de orden de compra (D1/D7/D8/D13.1) --------------------

_CENTESIMOS = Decimal("0.01")


def repartir_cantidad(cantidad: Decimal, entregas: int) -> list[Decimal]:
    """Reparte `cantidad` entre `entregas` de la forma más pareja posible (D8).

    Invariante duro: sum(resultado) == cantidad, exactamente, siempre.
    Entero  -> las primeras (cantidad % entregas) reciben base+1, el resto base.
    Decimal -> las primeras entregas-1 reciben floor a centésimos; la última,
    el resto (para no arrastrar el error de redondeo).
    """
    if entregas < 1:
        raise ValueError("entregas debe ser >= 1")

    if cantidad == cantidad.to_integral_value():
        cantidad_entera = int(cantidad)
        base, resto = divmod(cantidad_entera, entregas)
        return [Decimal(base + 1) if i < resto else Decimal(base) for i in range(entregas)]

    base = (cantidad / entregas).quantize(_CENTESIMOS, rounding=ROUND_DOWN)
    partes = [base] * (entregas - 1)
    partes.append(cantidad - base * (entregas - 1))
    return partes


def _a_decimal(valor: str | None) -> Decimal | None:
    try:
        return Decimal((valor or "").strip().replace(",", "."))
    except InvalidOperation:
        return None


def _validar_orden_compra_override(
    client: Client, *, drogueria_id: str, override: OrdenCompraOverride
) -> None:
    """Corre en `validar_extraccion()` ANTES del primer write (D7), igual que
    `_validar_filas_override` para licitación/comparativa. Acumula TODOS los
    errores encontrados en un único ValidationError."""
    errores: list[str] = []

    cliente = repo.buscar_cliente_por_id(client, cliente_id=override.cliente_id)
    if cliente is None or cliente["drogueria_id"] != drogueria_id:
        errores.append(
            f"El cliente '{override.cliente_id}' no existe, no es un cliente o "
            "pertenece a otra droguería"
        )

    for posicion, fila in enumerate(override.filas, start=1):
        if _a_decimal(fila.precio_unitario) is None:
            errores.append(
                f"renglón {posicion}: 'precio_unitario' no es un número válido "
                f"(\"{fila.precio_unitario}\")"
            )

    if errores:
        detalle = "; ".join(errores[:10])
        extra = f" (y {len(errores) - 10} más)" if len(errores) > 10 else ""
        raise ValidationError(f"Orden de compra con datos inválidos — {detalle}{extra}")


# Hardening (revisión RDD de T1+T2, oc-entregas-planificacion): `str.isdigit()`
# acepta dígitos Unicode que `int()` no puede parsear (p.ej. "²", un
# superíndice) y `texto.lstrip("-")` escondía signos repetidos ("--3") del
# chequeo mientras `int("--3")` seguía reventando -- las dos formas hacían que
# esta función, pensada para NUNCA bloquear una confirmación de OC por un dato
# de cabecera raro (D13.1), pudiera lanzar ValueError de todos modos. Un
# regex ASCII estricto (solo "0".."9", sin signo) elimina ambos casos de una
# vez: cualquier texto no numérico, o con signo, cae a 1 sin llamar a int().
_PATRON_ENTERO_POSITIVO = re.compile(r"^[0-9]+$")

# Postgres INTEGER (columna `ordenes_compra.cantidad_entregas`) es int4: un
# valor de cabecera más grande que esto reventaría el insert con "integer out
# of range" en vez de caer a 1 como cualquier otro valor inválido -- mismo
# criterio de "un dato de cabecera nunca bloquea" aplicado también al rango.
_INT4_MAX = 2_147_483_647


def _parsear_cantidad_entregas(valor: str | None) -> int:
    """T2 (oc-entregas-planificacion) -- `cantidad_entregas` viaja como string
    sin validar (igual que el resto de la cabecera, D13.1): un entero positivo
    trimeado, que además entre en el rango de int4 (Postgres INTEGER), se
    persiste tal cual; vacío, no numérico, <= 0 o por encima del tope de int4
    cae a 1 (default histórico de la columna, docs/schema/extractor_final.sql)
    en vez de bloquear la confirmación o reventar el insert -- un valor de
    cabecera NUNCA bloquea (D13.1 § Cabecera inconsistente entre archivos).
    NUNCA lanza: cualquier entrada, por rara que sea, resuelve a un entero."""
    texto = (valor or "").strip()
    if not _PATRON_ENTERO_POSITIVO.match(texto):
        return 1
    numero = int(texto)
    if numero == 0 or numero > _INT4_MAX:
        return 1
    return numero


def _materializar_orden_compra(
    client: Client,
    *,
    extraction: dict[str, Any],
    drogueria_id: str,
    usuario_id: str,
    override: OrdenCompraOverride,
) -> tuple[str, int, int, int]:
    """D1/D7/D13.1 -- inserta ordenes_compra/oc_items a partir de las filas YA
    reconciliadas por el usuario (filas concatenadas del grupo, editadas/
    borradas por el operador).

    `numero_renglon` se asigna por POSICIÓN 1..N sobre `override.filas`
    (D13.1) -- sigue siendo la clave posicional única, sin depender de lo que
    haya impreso el documento. `numero_renglon_documento` (0030) SÍ se
    persiste aparte, trimeado (vacío/whitespace -> NULL), solo para mostrar
    el número que el cliente imprimió; no tiene unicidad, así que filas de
    documentos distintos agrupados en la misma OC pueden repetirlo sin
    conflicto. NUNCA llama a `stock.entregar_stock_producto` -- invariante
    duro del spec ("confirmar no descuenta stock").

    Ajuste post-shipping (2026-09-21): ya NO crea `entregas_oc`/
    `entregas_oc_items` -- esa división se movió a una fase futura de
    matching contra presupuesto, todavía sin diseñar. `cantidad_entregas` SÍ
    se persiste (T2, oc-entregas-planificacion): se toma del header extraído
    del documento (`override.cantidad_entregas`), parseado por
    `_parsear_cantidad_entregas` (entero positivo, o 1 si viene vacío/
    inválido -- la columna conserva `DEFAULT 1` como red de seguridad para
    filas materializadas antes de este fix).

    Devuelve (orden_compra_id, filas_creadas, entregas_creadas,
    renglones_sin_producto) -- `entregas_creadas` siempre 0, se conserva en
    la tupla para no tocar la firma sin necesidad.
    """
    fila_oc: dict[str, Any] = {
        "cliente_id": override.cliente_id,
        "proceso_comercial_id": None,
        "drogueria_id": drogueria_id,
        "extraction_id": extraction["id"],  # el ancla del grupo (D13.1 § Confirmación)
        "numero_oc": override.numero_oc,
        "estado": "emitida",  # D4 -- nace emitida, no pendiente
        "items_cantidad": len(override.filas),
        "fecha_emision": override.fecha_emision.isoformat() if override.fecha_emision else None,
        "direccion_entrega": override.direccion_entrega,
        "codigo_postal_entrega": override.codigo_postal_entrega,
        "notas_entrega": override.notas_entrega,
        "notas": override.notas,
        "cantidad_entregas": _parsear_cantidad_entregas(override.cantidad_entregas),  # T2
    }
    try:
        orden_compra = repo.crear_orden_compra(client, fila_oc)
    except APIError as exc:
        if exc.code == _UNIQUE_VIOLATION_OC:
            raise ConflictError(
                f"Ya existe una orden de compra '{override.numero_oc}' para este cliente (D5)"
            ) from exc
        raise
    orden_compra_id = orden_compra["id"]

    # Bug 2 (no atomicidad): `repo.crear_orden_compra` y todos los inserts que
    # siguen son llamadas REST separadas, sin transacción (limitación de
    # PostgREST -- una RPC real está fuera de alcance de este fix puntual).
    # Si cualquiera de ellas falla, la fila de `ordenes_compra` ya insertada
    # quedaría huérfana (sin oc_items) y bloquearía un reintento
    # futuro vía `uq_oc_por_cliente` con un conflicto que no tiene nada que
    # ver con la causa real. Compensación manual: ante cualquier excepción acá
    # adentro, borrar esa fila y relanzar la excepción original.
    try:
        renglones_sin_producto = 0
        filas_items = []
        for posicion, fila in enumerate(override.filas, start=1):
            if fila.producto_id is None:
                renglones_sin_producto += 1
            # Bug 1 (coma decimal): `fila.cantidad`/`fila.precio_unitario` ya
            # pasaron por `_a_decimal()` en `_validar_orden_compra_override`
            # (falla ANTES del primer write si no son números válidos), así
            # que acá `_a_decimal()` nunca debería devolver None -- pero se
            # aplica de nuevo (no se reutiliza el resultado de la validación)
            # para convertir la coma decimal a punto antes de mandarlo a
            # Postgres, que rechaza "890,75" con invalid input syntax.
            cantidad_decimal_fila = _a_decimal(fila.cantidad)
            precio_decimal_fila = _a_decimal(fila.precio_unitario)
            assert cantidad_decimal_fila is not None, (
                "cantidad ya validada en _validar_orden_compra_override -- no debería ser None acá"
            )
            assert precio_decimal_fila is not None, (
                "precio_unitario ya validado en _validar_orden_compra_override -- no debería ser None acá"
            )
            filas_items.append(
                {
                    "orden_compra_id": orden_compra_id,
                    "drogueria_id": drogueria_id,
                    "numero_renglon": posicion,  # ordinal interno asignado ACÁ -- D13.1
                    # Numero impreso en el documento del cliente, solo para
                    # mostrar (0030) -- NUNCA reemplaza numero_renglon (D13.1
                    # sigue siendo la clave posicional 1..N, sin unicidad
                    # sobre esta columna: dos filas pueden repetir "5").
                    "numero_renglon_documento": (fila.numero_renglon_documento or "").strip() or None,
                    "descripcion": fila.descripcion.strip(),
                    "cantidad": str(cantidad_decimal_fila),
                    "precio_unitario": str(precio_decimal_fila),
                    "producto_id": fila.producto_id,  # opcional (D11)
                }
            )
        items_creados = repo.insertar_oc_items(client, filas_items)

        registrar_evento_ciclo_vida(
            client,
            entidad="orden_compra",
            entidad_id=orden_compra_id,
            drogueria_id=drogueria_id,
            tipo_cambio="creacion",
            origen="usuario",
            usuario_id=usuario_id,
        )
        registrar_cambio(
            client,
            entidad="orden_compra",
            entidad_id=orden_compra_id,
            drogueria_id=drogueria_id,
            campo="estado",
            valor_anterior=None,
            valor_nuevo="emitida",
            origen="usuario",
            usuario_id=usuario_id,
            batch_id=str(uuid.uuid4()),
        )
    except Exception:
        repo.borrar_orden_compra(client, orden_compra_id=orden_compra_id)
        raise

    return orden_compra_id, len(items_creados), 0, renglones_sin_producto


def _validar_y_materializar_orden_compra(
    client: Client,
    *,
    extraction: dict[str, Any],
    usuario_id: str,
    override: OrdenCompraOverride | None,
) -> ResultadoValidarExtraccion:
    """Rama `orden_compra` de `validar_extraccion()` (D13.1 § Confirmación).
    Saltea por completo `_resolver_proceso_comercial_id`: una OC de cliente no
    tiene proceso comercial (D4)."""
    if override is None:
        raise ValidationError(
            "Esta extracción es de tipo 'orden_compra' -- indicá el payload "
            "'orden_compra' para confirmarla"
        )

    drogueria_id = extraction["drogueria_id"]

    _columnas, filas_grupo, miembros = _leer_filas_grupo(client, extraction=extraction)

    ya_validado = [miembro for miembro in miembros if miembro.get("validado")]
    if ya_validado:
        raise ConflictError(
            "Al menos un archivo de este grupo ya fue validado -- no se puede confirmar de nuevo"
        )

    # D13.1 § Cabecera inconsistente -- numero_oc discrepante BLOQUEA la
    # confirmación (re-chequeado acá server-side, no solo en el GET previo).
    filas_representativas = _filas_representativas_por_miembro(filas_grupo, miembros)
    _conciliar_cabecera(filas_representativas)

    _validar_orden_compra_override(client, drogueria_id=drogueria_id, override=override)

    orden_compra_id, filas_creadas, entregas_creadas, renglones_sin_producto = (
        _materializar_orden_compra(
            client,
            extraction=extraction,
            drogueria_id=drogueria_id,
            usuario_id=usuario_id,
            override=override,
        )
    )

    ahora = datetime.now(timezone.utc).isoformat()
    extraction_ids = [miembro["id"] for miembro in miembros]
    repo.marcar_validadas(
        client, extraction_ids=extraction_ids, usuario_id=usuario_id, validado_at=ahora
    )

    # D3.1 -- se aprende SOLO si la materialización tuvo éxito (ver docstring
    # de _registrar_alias_cliente).
    _registrar_alias_cliente(
        client,
        drogueria_id=drogueria_id,
        texto_extraido=override.razon_social_extraida,
        cliente_id=override.cliente_id,
        usuario_id=usuario_id,
    )

    return ResultadoValidarExtraccion(
        extraction_id=extraction["id"],
        document_type="orden_compra",
        proceso_comercial_id=None,
        filas_creadas=filas_creadas,
        orden_compra_id=orden_compra_id,
        entregas_creadas=entregas_creadas,
        renglones_sin_producto=renglones_sin_producto,
        extracciones_validadas=len(extraction_ids),
    )


def _chequear_entero(errores: list[str], numero: int, campo: str, valor: str) -> None:
    try:
        entero = int((valor or "").strip())
    except (TypeError, ValueError):
        errores.append(f"fila {numero}: '{campo}' no es un número entero válido (\"{valor}\")")
        return
    if entero <= 0:
        errores.append(f"fila {numero}: '{campo}' debe ser mayor a cero (\"{valor}\")")


def _chequear_texto(errores: list[str], numero: int, campo: str, valor: str) -> None:
    if not (valor or "").strip():
        errores.append(f"fila {numero}: '{campo}' no puede estar vacío")


def _chequear_decimal(
    errores: list[str], numero: int, campo: str, valor: str, *, minimo: Decimal
) -> None:
    try:
        decimal_valor = Decimal((valor or "").strip().replace(",", "."))
    except (TypeError, InvalidOperation):
        errores.append(f"fila {numero}: '{campo}' no es un número válido (\"{valor}\")")
        return
    if decimal_valor < minimo:
        errores.append(f"fila {numero}: '{campo}' no puede ser negativo (\"{valor}\")")


def _validar_filas_override(
    filas: list[dict[str, str]] | None, *, document_type: str
) -> None:
    """Corre en `validar_extraccion()` ANTES del primer write (§3 -- si esto revienta,
    `_resolver_proceso_comercial_id` nunca corre y la extracción queda intacta)."""
    if filas is None:
        return
    if not filas:
        raise ValidationError("La lista de filas no puede estar vacía")
    # Comparativas: la pantalla pagina el top 3 por renglón (0.11) y manda todas
    # las filas editadas, aunque superen el tope.
    if document_type != "comparativa" and len(filas) > MAX_FILAS_EDITABLES:
        raise ValidationError(
            f"No se pueden editar más de {MAX_FILAS_EDITABLES} filas en una validación "
            f"(recibidas {len(filas)})"
        )

    es_comparativa = document_type == "comparativa"
    esperado = "comparativa" if es_comparativa else "licitación/cotización"
    if es_comparativa != ("renglon" in filas[0]):
        raise ValidationError(
            f"Las filas enviadas no corresponden a un documento de tipo {esperado}"
        )

    errores: list[str] = []
    for numero, fila in enumerate(filas, start=1):
        if es_comparativa:
            _chequear_entero(errores, numero, "renglon", fila["renglon"])
            _chequear_texto(errores, numero, "proveedor", fila["proveedor"])
            _chequear_decimal(errores, numero, "precio", fila["precio"], minimo=Decimal(0))
        else:
            _chequear_entero(errores, numero, "item", fila["item"])
            _chequear_texto(errores, numero, "descripcion", fila["descripcion"])
            _chequear_decimal(errores, numero, "cantidad", fila["cantidad"], minimo=Decimal(0))

    if errores:
        detalle = "; ".join(errores[:10])
        extra = f" (y {len(errores) - 10} más)" if len(errores) > 10 else ""
        raise ValidationError(f"Filas con datos inválidos — {detalle}{extra}")

    # presupuestador-v1 T2b: items_proceso is UNIQUE(proceso_comercial_id,
    # numero_renglon) -- a repeated item would fail mid-validation, after the
    # proceso was created and linked. Reject it here, before any write.
    if not es_comparativa:
        vistos: set[int] = set()
        for fila in filas:
            renglon = int(fila["item"].strip())
            if renglon in vistos:
                raise ValidationError(f"El renglón {renglon} está repetido")
            vistos.add(renglon)


def _filas_a_materializar(
    extraction: dict[str, Any], filas_override: list[dict[str, str]] | None
) -> list[dict[str, str]]:
    """Origen único de las filas. El CSV en disco nunca se reescribe (D2)."""
    if filas_override is not None:
        return filas_override
    return _leer_filas_csv(extraction["csv_disk_path"])


def _resolver_proceso_comercial_id(
    client: Client, *, extraction: dict[str, Any], proceso_comercial_id: str | None
) -> str:
    existente = extraction.get("proceso_comercial_id")
    if existente is not None:
        if proceso_comercial_id is not None and proceso_comercial_id != existente:
            raise ConflictError(
                "Esta extracción ya está vinculada a otro proceso_comercial_id"
            )
        return existente

    if proceso_comercial_id is None:
        raise ValidationError(
            "Esta extracción no tiene proceso_comercial_id — indicalo para poder validarla"
        )

    proceso = repo.buscar_proceso_comercial(client, proceso_comercial_id=proceso_comercial_id)
    if proceso is None:
        raise NotFoundError("No se encontró el proceso comercial indicado")
    if proceso["drogueria_id"] != extraction["drogueria_id"]:
        raise ValidationError(
            "El proceso comercial indicado no pertenece a la misma droguería que la extracción"
        )

    repo.actualizar_extraction_result(
        client,
        extraction_id=extraction["id"],
        campos={"proceso_comercial_id": proceso_comercial_id},
    )
    return proceso_comercial_id


def _crear_proceso_para_extraccion(
    client: Client,
    *,
    extraction: dict[str, Any],
    nuevo_proceso: NuevoProcesoIn,
    proceso_comercial_id: str | None,
    usuario_id: str,
) -> str:
    """presupuestador-v1 T2b (S2, S8): validating a licitación or a directa
    starts its proceso comercial, always with a cliente. Named
    "<cliente> - <nombre>" for a licitación and "<cliente> - <n>" for a
    directa, `n` ascending per cliente. Every check runs before the first
    write. The extraction takes the chosen class as its document_type."""
    if proceso_comercial_id is not None:
        raise ValidationError("Indicá un proceso comercial existente o los datos del nuevo, no ambos")
    if extraction["document_type"] not in _TIPOS_ITEMS_PROCESO:
        raise ValidationError("Solo una licitación o una directa crea su proceso comercial al validarse")
    nombre_licitacion = (nuevo_proceso.nombre_licitacion or "").strip().upper()
    if nuevo_proceso.clase == "licitacion" and not nombre_licitacion:
        raise ValidationError("Falta el nombre de la licitación")

    cliente = repo.buscar_cliente_con_razon_social(client, cliente_id=nuevo_proceso.cliente_id)
    if (
        cliente is None
        or cliente["drogueria_id"] != extraction["drogueria_id"]
        or not cliente.get("terceros")
    ):
        raise ValidationError("El cliente indicado no existe o no pertenece a esta droguería")
    razon_social = cliente["terceros"]["razon_social"]

    # A failure after the proceso was created (e.g. while materializing) leaves
    # the extraction linked but not validated. Confirming again with the same
    # cliente and class reuses that proceso (a licitación takes the name sent
    # now, the user may have fixed it); anything else is a conflict.
    vinculado_id = extraction.get("proceso_comercial_id")
    if vinculado_id is not None:
        vinculado = repo.buscar_proceso_comercial(client, proceso_comercial_id=vinculado_id)
        if (
            vinculado is None
            or vinculado["cliente_id"] != nuevo_proceso.cliente_id
            or vinculado["clase"] != nuevo_proceso.clase
        ):
            raise ConflictError("Esta extracción ya está vinculada a un proceso comercial")
        if nuevo_proceso.clase == "licitacion":
            repo.renombrar_proceso_comercial(
                client,
                proceso_comercial_id=vinculado_id,
                nombre=f"{razon_social} - {nombre_licitacion}",
                usuario_id=usuario_id,
            )
        repo.actualizar_extraction_result(
            client, extraction_id=extraction["id"], campos={"document_type": nuevo_proceso.clase}
        )
        extraction["document_type"] = nuevo_proceso.clase
        return vinculado_id

    if nuevo_proceso.clase == "licitacion":
        nombre = f"{razon_social} - {nombre_licitacion}"
    else:
        numero = repo.contar_procesos_de_cliente(
            client, cliente_id=nuevo_proceso.cliente_id, clase="cotizacion"
        ) + 1
        nombre = f"{razon_social} - {numero}"

    proceso = crear_proceso_comercial(
        client,
        drogueria_id=extraction["drogueria_id"],
        body=ProcesoComercialCreate(
            nombre=nombre, clase=nuevo_proceso.clase, cliente_id=nuevo_proceso.cliente_id
        ),
        usuario_id=usuario_id,
    )
    repo.actualizar_extraction_result(
        client,
        extraction_id=extraction["id"],
        campos={"proceso_comercial_id": proceso["id"], "document_type": nuevo_proceso.clase},
    )
    extraction["document_type"] = nuevo_proceso.clase
    return proceso["id"]


def _materializar_licitacion(
    client: Client,
    *,
    extraction: dict[str, Any],
    proceso_comercial_id: str,
    drogueria_id: str,
    cliente_id: str | None,
    filas_override: list[dict[str, str]] | None,
) -> int:
    filas_csv = _filas_a_materializar(extraction, filas_override)

    filas_items = []
    for fila in filas_csv:
        descripcion = fila["descripcion"].strip()
        filas_items.append(
            {
                "proceso_comercial_id": proceso_comercial_id,
                "drogueria_id": drogueria_id,
                "extraction_id": extraction["id"],
                "numero_renglon": int(fila["item"].strip()),
                "descripcion": descripcion,
                "descripcion_normalizada": normalizar_descripcion(descripcion),
                "cantidad": fila["cantidad"].strip(),
            }
        )

    # The matching is resolved from the descripciones before the insert, so each
    # item is written once with its outcome instead of inserted and then updated
    # one by one (one round trip per renglón).
    resueltos = resolver_matching(
        client,
        descripciones=[fila["descripcion"] for fila in filas_items],
        drogueria_id=drogueria_id,
        cliente_id=cliente_id,
    )
    for fila, resuelto in zip(filas_items, resueltos):
        fila.update({"producto_id": None, "alias_id": None, **resuelto.campos()})

    items_creados = repo.insertar_items_proceso(client, filas_items)

    # The insert's returned order is not guaranteed; numero_renglon is unique per
    # proceso (uq_items_proceso), so it pairs each created item with its matching.
    id_por_renglon = {item["numero_renglon"]: item["id"] for item in items_creados}
    registrar_matching(
        client,
        item_ids=[id_por_renglon[fila["numero_renglon"]] for fila in filas_items],
        resueltos=resueltos,
        drogueria_id=drogueria_id,
    )

    return len(items_creados)


def _computar_posiciones(filas: list[dict[str, Any]]) -> list[tuple[str, int, bool]]:
    """Agrupa por renglon_id, ordena por precio_unitario ascendente y asigna
    posicion_precio (1 = más barato) + adjudicacion_estimada=TRUE al ganador de cada
    renglón (§5)."""
    por_renglon: dict[str, list[dict[str, Any]]] = {}
    for fila in filas:
        por_renglon.setdefault(fila["renglon_id"], []).append(fila)

    actualizaciones: list[tuple[str, int, bool]] = []
    for filas_del_renglon in por_renglon.values():
        ordenadas = sorted(filas_del_renglon, key=lambda f: Decimal(str(f["precio_unitario"])))
        for posicion, fila in enumerate(ordenadas, start=1):
            actualizaciones.append((fila["id"], posicion, posicion == 1))
    return actualizaciones


def _notificar_reemplazo_comparativa(
    client: Client,
    *,
    drogueria_id: str,
    proceso_comercial_id: str,
    comparativa_id: str,
    extraction_id: str,
    actor_id: str,
) -> None:
    """D6 -- corre DESPUÉS del flip de `validado=TRUE` (ver call site en
    `validar_extraccion`), envuelta en try/except: un aviso no es una aprobación y
    no puede revertir ni bloquear una validación ya confirmada en la DB."""
    destinatarios = repo.listar_usuarios_por_rol(
        client,
        drogueria_id=drogueria_id,
        roles=_ROLES_NOTIFICACION_REEMPLAZO,
        excluir_id=actor_id,
    )
    for usuario in destinatarios:  # sin destinatarios -> no pasa nada, no es error
        crear_notificacion(  # notificaciones.service, NO el insert directo del repo local
            client,
            drogueria_id=drogueria_id,
            destinatario_id=usuario["id"],
            tipo="comparativa_disponible",
            titulo="Comparativa reemplazada por una nueva extracción",
            mensaje=(
                "Se validó una nueva extracción que reemplazó la comparativa vigente "
                "de este proceso. La versión anterior quedó invalidada."
            ),
            prioridad="alta",
            url_destino=f"/comparativas/{comparativa_id}",
            origen="sistema",
            relaciones={
                "proceso_comercial_id": proceso_comercial_id,
                "comparativa_id": comparativa_id,
            },
            metadata={
                "extraction_result_id": extraction_id,
                "motivo": "reemplazo_por_validacion",
            },
        )


def _materializar_comparativa(
    client: Client,
    *,
    extraction: dict[str, Any],
    proceso_comercial_id: str,
    drogueria_id: str,
    usuario_id: str,
    filas_override: list[dict[str, str]] | None,
) -> tuple[str, int, bool]:
    filas_csv = _filas_a_materializar(extraction, filas_override)
    if filas_override is None:
        # PA-1 opción B: desde el CSV se materializa el mismo top 3 por renglón que
        # muestra GET .../filas. Las filas editadas ya son ese top 3 corregido por
        # el usuario y se materializan tal cual.
        filas_csv = _top_3_por_renglon(filas_csv)

    items_por_renglon = {
        item["numero_renglon"]: item["id"]
        for item in repo.listar_items_proceso_por_proceso(
            client, proceso_comercial_id=proceso_comercial_id
        )
    }

    vigente_previa = repo.buscar_comparativa_vigente(client, proceso_comercial_id=proceso_comercial_id)
    reemplazo = vigente_previa is not None

    proveedores = {f["proveedor"].strip() for f in filas_csv if f.get("proveedor")}
    renglones = {f["renglon"].strip() for f in filas_csv if f.get("renglon")}

    fila_comparativa: dict[str, Any] = {
        "proceso_comercial_id": proceso_comercial_id,
        "drogueria_id": drogueria_id,
        "extraction_id": extraction["id"],
        "cantidad_proveedores": len(proveedores),
        "items_analizados": len(renglones),
    }
    if reemplazo:
        fila_comparativa["version_numero"] = vigente_previa["version_numero"] + 1
        fila_comparativa["reemplaza_id"] = vigente_previa["id"]
        fila_comparativa["motivo_version"] = "nueva extracción validada"

    comparativa = repo.crear_comparativa(client, fila_comparativa)
    registrar_evento_ciclo_vida(
        client,
        entidad="comparativa",
        entidad_id=comparativa["id"],
        drogueria_id=drogueria_id,
        tipo_cambio="creacion",
        origen="usuario",
        usuario_id=usuario_id,
    )

    if reemplazo:
        repo.invalidar_comparativa(client, comparativa_id=vigente_previa["id"])
        registrar_cambio(
            client,
            entidad="comparativa",
            entidad_id=vigente_previa["id"],
            drogueria_id=drogueria_id,
            campo="es_vigente",
            valor_anterior=True,
            valor_nuevo=False,
            origen="usuario",
            usuario_id=usuario_id,
            batch_id=str(uuid.uuid4()),
        )

    # es_drogueria_propia NO se auto-detecta: el texto de "proveedor" no trae ningún
    # marcador confiable y un falso positivo dispara compras sobre una premisa falsa
    # (ver v_renglones_ganados). Queda para un PATCH manual, fuera de este alcance.
    filas_ofertas = []
    for fila in filas_csv:
        renglon_texto = fila["renglon"].strip()
        try:
            item_proceso_id = items_por_renglon.get(int(renglon_texto))
        except ValueError:
            item_proceso_id = None

        filas_ofertas.append(
            {
                "comparativa_id": comparativa["id"],
                "drogueria_id": drogueria_id,
                "item_proceso_id": item_proceso_id,
                "renglon_id": renglon_texto,
                "proveedor": fila["proveedor"].strip(),
                # No hay columna "marca" en ofertas_items ni "descripcion" en el CSV de
                # comparativa: reusamos marca como descripcion (mejor que perderla).
                "descripcion": (fila.get("marca") or "").strip() or None,
                "precio_unitario": fila["precio"].strip().replace(",", "."),
                "es_drogueria_propia": False,
            }
        )

    ofertas_creadas = repo.insertar_ofertas_items(client, filas_ofertas)

    for oferta_id, posicion, es_ganadora in _computar_posiciones(ofertas_creadas):
        repo.actualizar_oferta_item(
            client,
            oferta_item_id=oferta_id,
            campos={"posicion_precio": posicion, "adjudicacion_estimada": es_ganadora},
        )

    return comparativa["id"], len(ofertas_creadas), reemplazo


def _traza_formato(
    resultado_path: str | None,
) -> tuple[str, dict[str, Any], dict[str, Any]] | None:
    """comparativas 3.3 S4, S6: `traza.huella` (str) and `traza.perfil` (dict, PerfilEstructura dump
    without proveedores) of the result JSON, plus the whole trace (comparativas 3.7 S7: it may carry
    the profile's embedding), or None when huella or perfil is missing (a result stored before 3.3, no
    result file). An unreadable file, or a JSON whose top level is not an object, raises: the caller
    logs it."""
    if not resultado_path:
        return None
    with open(resultado_path, encoding="utf-8") as archivo:
        resultado = json.load(archivo)
    if not isinstance(resultado, dict):
        raise ValueError(f"el resultado no es un objeto JSON: {type(resultado).__name__}")
    traza = resultado.get("traza")
    if not isinstance(traza, dict):
        return None
    huella, perfil = traza.get("huella"), traza.get("perfil")
    if not isinstance(huella, str) or not huella or not isinstance(perfil, dict) or not perfil:
        return None
    return huella, perfil, traza


# comparativas 3.7 S6, S7: gemini-embedding-2 at 768 (migration 0053, formatos_documento.embedding).
_DIMENSION_EMBEDDING = 768


def _vector_literal(valores: list[Any]) -> str:
    """pgvector's text input "[v1,v2,...]", the same text as the extraction's embeddings.vector_literal
    (a copy: no imports across services, comparativas 3.3 S5)."""
    return "[" + ",".join(repr(float(valor)) for valor in valores) + "]"


def _embedding_de_la_traza(traza: dict[str, Any], *, extraction_id: Any) -> dict[str, str]:
    """comparativas 3.7 S5, S7: `{embedding, embedding_modelo}` for the new format row when the trace
    carries a list of exactly 768 finite numbers and a non-empty model name; otherwise `{}` (both stay
    null, ck_fdoc_embedding; the backfill script completes them), with a warning only when the trace
    carried them but they are invalid."""
    embedding, modelo = traza.get("embedding"), traza.get("embedding_modelo")
    if embedding is None and modelo is None:
        return {}
    valido = (
        isinstance(embedding, list)
        and len(embedding) == _DIMENSION_EMBEDDING
        and all(
            isinstance(valor, (int, float)) and not isinstance(valor, bool) and math.isfinite(valor)
            for valor in embedding
        )
        and isinstance(modelo, str)
        and modelo != ""
    )
    if not valido:
        logger.warning(
            "El embedding de la traza no es válido, el formato se guarda sin embedding "
            "(extraction_id=%s, modelo=%r, valores=%s)",
            extraction_id, modelo,
            len(embedding) if isinstance(embedding, list) else type(embedding).__name__,
        )
        return {}
    return {"embedding": _vector_literal(embedding), "embedding_modelo": modelo}


def _describir_perfil(perfil: dict[str, Any]) -> str:
    """Deterministic text of a profile without providers, the same lines as the extraction's
    memoria.describir_perfil (the text task 3.6 embeds), built from the stored dict."""
    columnas_perfil = perfil.get("columnas") or {}
    columnas = ", ".join(f"{rol}: {texto}" for rol, texto in sorted(columnas_perfil.items()))
    lineas = [
        f"clase_documento: {perfil.get('clase_documento')}",
        f"layout: {perfil.get('layout')}",
        f"marca_en: {perfil.get('marca_en')}",
        f"hojas: {perfil.get('hojas')}",
        f"patron_renglon: {perfil.get('patron_renglon')}",
        f"columnas: {columnas}",
        f"ubicacion_marca: {perfil.get('ubicacion_marca')}",
        f"ubicacion_proveedor: {perfil.get('ubicacion_proveedor')}",
        f"no_cotiza: {', '.join(perfil.get('no_cotiza') or [])}",
        f"encabezados_repetidos: {perfil.get('encabezados_repetidos')}",
        f"tablas_partidas_entre_paginas: {perfil.get('tablas_partidas_entre_paginas')}",
        f"numeracion_reinicia_por_seccion: {perfil.get('numeracion_reinicia_por_seccion')}",
    ]
    return "\n".join(lineas)


def _formato_id_de_la_comparativa(client: Client, *, extraction: dict[str, Any]) -> str | None:
    """comparativas 3.3 S6, S7: saves the comparativa's format when its result trace has huella and
    perfil (insert if missing, never update) and returns its id only when it is active. Counters
    (usos / validadas_sin_cambios) are not written (L4). A new row carries the trace's embedding when it
    is valid (comparativas 3.7 S7; an existing row is never updated). Never raises: a failure is a
    warning and the correction is stored without format."""
    try:
        datos = _traza_formato(extraction.get("resultado_path"))
        if datos is None:
            return None
        huella, perfil, traza = datos
        nombre = PurePath(extraction.get("source_filename") or "").stem or extraction["id"]
        formato = repo.guardar_formato_documento(
            client,
            {
                "drogueria_id": extraction["drogueria_id"],
                "doc_type": "comparativa",
                "nombre": nombre,
                "huella": huella,
                "clase_documento": perfil.get("clase_documento"),
                "marca_en": perfil.get("marca_en"),
                "hojas": perfil.get("hojas"),
                "perfil": perfil,
                "descripcion": _describir_perfil(perfil),
                **_embedding_de_la_traza(traza, extraction_id=extraction.get("id")),
            },
        )
    except Exception as exc:  # noqa: BLE001 — the format is learning material, never blocks
        logger.warning(
            "No se pudo guardar el formato de la comparativa (extraction_id=%s) — %s: %s",
            extraction.get("id"), type(exc).__name__, exc,
        )
        return None
    return formato["id"] if formato.get("activo") is True else None


def _guardar_correccion_comparativa(
    client: Client,
    *,
    extraction: dict[str, Any],
    usuario_id: str,
    filas_override: list[dict[str, str]] | None,
) -> None:
    """comparativas stage 3a S3: the difference between the rows shown (top 3 per renglón of
    the CSV, PA-1 option B) and the confirmed ones (the edited rows, or the same rows when
    none were sent) goes to `extraccion_correcciones`, also without changes. The providers
    of every CSV offer are the document's (columna_corrida vs proveedor_distinto)."""
    filas_csv = _leer_filas_csv(extraction["csv_disk_path"])
    mostradas = _top_3_por_renglon(filas_csv)
    confirmadas = filas_override if filas_override is not None else mostradas
    diferencia = calcular_correcciones(
        mostradas,
        confirmadas,
        proveedores_documento=[f.get("proveedor") for f in filas_csv],
    )
    repo.insertar_extraccion_correccion(
        client,
        {
            "drogueria_id": extraction["drogueria_id"],
            "extraction_id": extraction["id"],
            "formato_id": _formato_id_de_la_comparativa(client, extraction=extraction),
            **diferencia,
            "validado_por": usuario_id,
        },
    )


def validar_extraccion(
    client: Client,
    *,
    extraction_id: str,
    usuario_id: str,
    proceso_comercial_id: str | None,
    filas_override: list[dict[str, str]] | None = None,
    orden_compra: OrdenCompraOverride | None = None,
    nuevo_proceso: NuevoProcesoIn | None = None,
) -> ResultadoValidarExtraccion:
    extraction = repo.buscar_extraction_result(client, extraction_id=extraction_id)
    if extraction is None:
        raise NotFoundError("No se encontró la extracción")
    if extraction["validado"]:
        raise ConflictError("Esta extracción ya fue validada")
    # carga-asincrona (T1): el robot corre en background y esta fila puede seguir
    # en 'processing' (todavía no terminó) o haber quedado en 'failed' (el robot
    # o la persistencia fallaron) -- ninguna de las dos tiene datos utilizables
    # para materializar (csv_disk_path es NULL en 'processing'). 'partial' se
    # deja pasar sin cambios (comportamiento previo a esta tarea).
    # T1b: `.get("status")` en vez de `extraction["status"]` -- un dict sin la
    # clave (un select que la haya omitido, o un caller que la arme a mano) ya no
    # hace KeyError, se trata como no validable igual que cualquier otro status
    # fuera de ESTADOS_VALIDABLES.
    status_actual = extraction.get("status")
    if status_actual not in ESTADOS_VALIDABLES:
        raise ConflictError(
            f"Esta extracción está en estado '{status_actual}' -- todavía no se puede validar"
        )

    if nuevo_proceso is not None and extraction["document_type"] not in _TIPOS_ITEMS_PROCESO:
        raise ValidationError("Solo una licitación o una directa crea su proceso comercial al validarse")

    # D13.1 -- orden_compra ancla por cliente_id, no por proceso_comercial_id:
    # saltea por completo _resolver_proceso_comercial_id (D4). _materializar_licitacion
    # NO se toca (D13.2): esta rama es enteramente nueva y separada.
    if extraction["document_type"] == "orden_compra":
        return _validar_y_materializar_orden_compra(
            client, extraction=extraction, usuario_id=usuario_id, override=orden_compra
        )

    # §3 -- puro, sin tocar la DB, y ANTES del primer write (`_resolver_proceso_comercial_id`
    # abajo). Si `filas_override` trae datos inválidos, la extracción queda exactamente
    # como estaba: sin proceso_comercial_id, sin items_proceso/comparativas.
    _validar_filas_override(filas_override, document_type=extraction["document_type"])

    if nuevo_proceso is not None:
        proceso_comercial_id_resuelto = _crear_proceso_para_extraccion(
            client,
            extraction=extraction,
            nuevo_proceso=nuevo_proceso,
            proceso_comercial_id=proceso_comercial_id,
            usuario_id=usuario_id,
        )
    else:
        proceso_comercial_id_resuelto = _resolver_proceso_comercial_id(
            client, extraction=extraction, proceso_comercial_id=proceso_comercial_id
        )
    proceso = repo.buscar_proceso_comercial(
        client, proceso_comercial_id=proceso_comercial_id_resuelto
    )
    if proceso is None:
        raise NotFoundError("No se encontró el proceso comercial")

    document_type = extraction["document_type"]
    comparativa_id: str | None = None
    reemplazo = False

    if document_type in _TIPOS_ITEMS_PROCESO:
        filas_creadas = _materializar_licitacion(
            client,
            extraction=extraction,
            proceso_comercial_id=proceso_comercial_id_resuelto,
            drogueria_id=extraction["drogueria_id"],
            cliente_id=proceso["cliente_id"],
            filas_override=filas_override,
        )
    elif document_type == "comparativa":
        comparativa_id, filas_creadas, reemplazo = _materializar_comparativa(
            client,
            extraction=extraction,
            proceso_comercial_id=proceso_comercial_id_resuelto,
            drogueria_id=extraction["drogueria_id"],
            usuario_id=usuario_id,
            filas_override=filas_override,
        )
    else:
        raise ValidationError(
            f"document_type='{document_type}' todavía no tiene materialización implementada"
        )

    ahora = datetime.now(timezone.utc).isoformat()
    repo.actualizar_extraction_result(
        client,
        extraction_id=extraction_id,
        campos={"validado": True, "validado_por": usuario_id, "validado_at": ahora},
    )

    # Fire-and-forget (S4 of comparativas stage 3a): the correction is learning material, the
    # validation is already confirmed in the DB and nothing here may revert or block it.
    if document_type == "comparativa":
        try:
            _guardar_correccion_comparativa(
                client,
                extraction=extraction,
                usuario_id=usuario_id,
                filas_override=filas_override,
            )
        except Exception:  # noqa: BLE001 — deliberado, ver comentario de arriba
            logger.exception(
                "No se pudo guardar la corrección de la comparativa (extraction_id=%s)",
                extraction_id,
            )

    # Fire-and-forget (D6): un aviso no es una aprobación. Nada de lo que pase acá
    # puede revertir ni bloquear una validación que YA está confirmada en la DB.
    if reemplazo and comparativa_id is not None:
        try:
            _notificar_reemplazo_comparativa(
                client,
                drogueria_id=extraction["drogueria_id"],
                proceso_comercial_id=proceso_comercial_id_resuelto,
                comparativa_id=comparativa_id,
                extraction_id=extraction_id,
                actor_id=usuario_id,
            )
        except Exception:  # noqa: BLE001 — deliberado, ver comentario de arriba
            logger.exception(
                "No se pudo notificar el reemplazo de comparativa "
                "(extraction_id=%s, comparativa_id=%s)",
                extraction_id,
                comparativa_id,
            )

    # Comparativas 3.9b (design 3.9): the unclassified-format notice never blocks a validation; a failure is only
    # logged. It runs inline, and its work is bounded to the droguería's sessions in no notice yet plus the open
    # notices not notified. `client` is the service client (validar_extraccion_para_endpoint), which the view needs.
    try:
        detectar_formatos_sin_clasificar(client, drogueria_id=extraction["drogueria_id"])
    except Exception:  # noqa: BLE001 — deliberado, ver comentario de arriba
        logger.exception(
            "No se pudo detectar formatos sin clasificar (drogueria_id=%s)", extraction["drogueria_id"]
        )

    return ResultadoValidarExtraccion(
        extraction_id=extraction_id,
        document_type=document_type,
        proceso_comercial_id=proceso_comercial_id_resuelto,
        filas_creadas=filas_creadas,
        comparativa_id=comparativa_id,
        reemplazo_version_anterior=reemplazo,
    )


def validar_extraccion_para_endpoint(
    *,
    extraction_id: str,
    usuario_id: str,
    proceso_comercial_id: str | None,
    filas_override: list[dict[str, str]] | None = None,
    orden_compra: OrdenCompraOverride | None = None,
    nuevo_proceso: NuevoProcesoIn | None = None,
) -> ResultadoValidarExtraccion:
    """Corre con service_role: materializar toca items_proceso/comparativas/ofertas_items/
    notificaciones y dispara matching — mismo criterio que pricing/matching/presupuestos,
    el router nunca importa el service client directamente."""
    return validar_extraccion(
        get_service_client(),
        extraction_id=extraction_id,
        usuario_id=usuario_id,
        proceso_comercial_id=proceso_comercial_id,
        filas_override=filas_override,
        orden_compra=orden_compra,
        nuevo_proceso=nuevo_proceso,
    )
