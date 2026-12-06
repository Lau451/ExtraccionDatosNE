import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import {
  obtenerFilasExtraccion,
  validarExtraccion,
  type FilaComparativaIn,
  type FilaLicitacionIn,
  type ValidarExtraccionPayload,
} from '@/lib/api/extracciones'
import { listarProcesosComerciales } from '@/lib/api/procesosComerciales'
import type { Tercero } from '@/lib/api/terceros'
import { CabeceraOrdenCompra, type CabeceraOrdenCompraValores } from './components/CabeceraOrdenCompra'
import { ConfirmarValidacionDialog } from './components/ConfirmarValidacionDialog'
import { DocumentoDemasiadoGrande } from './components/DocumentoDemasiadoGrande'
import { NuevoProcesoForm, type ClaseProceso } from './components/NuevoProcesoForm'
import { OrdenCompraSelector } from './components/OrdenCompraSelector'
import { PaginacionRenglones } from './components/PaginacionRenglones'
import { ProcesoComercialSelector } from './components/ProcesoComercialSelector'
import { ResumenAdvertencias } from './components/ResumenAdvertencias'
import { TablaEditable } from './components/TablaEditable'
import { problemasDeRenglon, problemasSinGrupo } from './advertenciasComparativa'
import { MAX_FILAS_EDITABLES } from './constants'
import { agruparPorRenglon, paginarPorRenglon } from './paginacionComparativa'
import { useFilasEditables } from './useFilasEditables'

const EXTRACCIONES_KEY = ['extracciones'] as const

/** D6: el extractor normaliza `fecha_emision` a `DD/MM/AAAA`. El backend la
 * tipa como `date` (Pydantic v2 solo acepta ISO `YYYY-MM-DD` para strings) --
 * sin esta conversión, cualquier fecha detectada rompería la confirmación con
 * un 422. `null`/vacío/formato inesperado -> `null` (el backend cae a la
 * fecha de confirmación por default, D6). */
function fechaCsvAIso(valor: string): string | null {
  const limpio = (valor ?? '').trim()
  const coincidencia = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(limpio)
  if (!coincidencia) return null
  const [, dia, mes, anio] = coincidencia
  return `${anio}-${mes}-${dia}`
}

interface Props {
  extractionId: string
  /** row_count conocido desde el listado (search param de la ruta, ver
   * routes/_authenticated.validar-extraccion.$extractionId.tsx). Permite
   * decidir el gate D7 SIN llamar a /filas primero (design.md §7: "gate duro
   * antes de pedir las filas"). Si llega en 0 (navegación directa sin pasar
   * por el listado), el backend igual protege: FilasExtraccionOut ya viene con
   * editable=false + filas=[] cuando filas_leidas > 500. Una comparativa llega
   * con 0 (0.11): su row_count cuenta todas las ofertas del CSV, la pantalla
   * muestra el top 3 por renglón y lo pagina en vez de bloquearlo. */
  rowCountHint: number
}

export function ValidarExtraccionDetalle({ extractionId, rowCountHint }: Props) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [procesoComercialId, setProcesoComercialId] = useState<string | null>(null)
  const [confirmando, setConfirmando] = useState(false)

  // Estado de la rama orden_compra (D3/D8/D13.1) -- cada componente de las
  // Phases 6/7 reporta su estado por callback (`onClienteConfirmado`/
  // `onCambio`), el container (acá) es quien decide `puedeConfirmar` y arma
  // el payload final, igual que ya hace con `procesoComercialId`.
  const [clienteId, setClienteId] = useState<string | null>(null)
  const [razonSocialExtraida, setRazonSocialExtraida] = useState<string | null>(null)
  const [cabecera, setCabecera] = useState<CabeceraOrdenCompraValores | null>(null)
  const [cabeceraBloqueada, setCabeceraBloqueada] = useState(false)

  // presupuestador-v1 T2b (S2, S8) -- a licitación/directa creates its proceso
  // comercial on validation instead of joining an existing one.
  const [claseNueva, setClaseNueva] = useState<ClaseProceso | null>(null)
  const [clienteNuevo, setClienteNuevo] = useState<Tercero | null>(null)
  const [nombreLicitacion, setNombreLicitacion] = useState('')

  // 0.11 -- página de renglones de una comparativa (se ajusta a la última si
  // queda fuera de rango, p. ej. al agregar una fila).
  const [pagina, setPagina] = useState(0)

  const bloqueadoPorHint = rowCountHint > MAX_FILAS_EDITABLES

  const filasQuery = useQuery({
    queryKey: [...EXTRACCIONES_KEY, extractionId, 'filas'],
    queryFn: () => obtenerFilasExtraccion(extractionId),
    enabled: !bloqueadoPorHint,
  })

  const procesosQuery = useQuery({
    queryKey: ['procesos-comerciales'],
    queryFn: listarProcesosComerciales,
    enabled: !bloqueadoPorHint,
  })

  const hook = useFilasEditables(filasQuery.data?.document_type ?? '', filasQuery.data?.filas)
  const esOrdenCompra = filasQuery.data?.document_type === 'orden_compra'
  const creaProceso =
    filasQuery.data?.document_type === 'licitacion' || filasQuery.data?.document_type === 'cotizacion'

  const mutation = useMutation({
    mutationFn: (payload: ValidarExtraccionPayload) => validarExtraccion(extractionId, payload),
    onSuccess: (resultado) => {
      queryClient.invalidateQueries({ queryKey: EXTRACCIONES_KEY })
      // D10: mismo patrón que subir -> validar (carga-documentos) -- la fase
      // siguiente (matching OC<->presupuesto) se abre sola en vez de dejar al
      // operador de vuelta en el listado sin saber que falta un paso.
      // `orden_compra_id` es null para licitación/comparativa (el mecanismo
      // no aplica), que conservan la navegación de siempre.
      if (resultado.orden_compra_id) {
        navigate({
          to: '/ordenes-compra/$ordenCompraId/matching',
          params: { ordenCompraId: resultado.orden_compra_id },
        })
        return
      }
      // presupuestador-v1 S1: a validated licitación/directa goes on to the
      // catalog matching of the proceso it just created. A comparativa keeps
      // going back to the listado.
      const esLicitacionODirecta =
        resultado.document_type === 'licitacion' || resultado.document_type === 'cotizacion'
      if (esLicitacionODirecta && resultado.proceso_comercial_id) {
        navigate({
          to: '/procesos-comerciales/$procesoId/matching',
          params: { procesoId: resultado.proceso_comercial_id },
        })
        return
      }
      navigate({ to: '/validar-extraccion' })
    },
  })

  // Bloqueado por el hint del listado, o por la red de seguridad del server
  // (editable=false cuando filas_leidas > 500 aunque el hint no haya llegado).
  const bloqueadoPorServidor = filasQuery.data ? !filasQuery.data.editable : false
  if (bloqueadoPorHint || bloqueadoPorServidor) {
    return (
      <div className="mx-auto max-w-2xl space-y-4 px-6 py-10">
        <h1 className="text-xl font-semibold text-slate-900">Validar extracción</h1>
        <DocumentoDemasiadoGrande
          rowCount={filasQuery.data?.row_count ?? rowCountHint}
          isPending={mutation.isPending}
          onConfirmarSinEditar={() =>
            mutation.mutate({ proceso_comercial_id: procesoComercialId, filas: null })
          }
        />
        {mutation.isError && (
          <p className="text-sm text-red-600">
            {mutation.error instanceof Error ? mutation.error.message : 'No se pudo validar.'}
          </p>
        )}
      </div>
    )
  }

  if (filasQuery.isPending) {
    return <div className="px-6 py-10 text-sm text-slate-500">Cargando filas…</div>
  }

  if (filasQuery.isError || !filasQuery.data) {
    return (
      <div className="px-6 py-10 text-sm text-red-600">
        {filasQuery.error instanceof Error
          ? filasQuery.error.message
          : 'No se pudieron cargar las filas de esta extracción.'}
      </div>
    )
  }

  // T2 (extraccion-duplicado-link) -- abrir una extracción ya validada (desde
  // el link del 409 duplicado, o navegación directa a la URL) no debe ofrecer
  // una segunda confirmación: el backend la rechaza igual (una OC solo se
  // ancla una vez, ck_oc_extraction_unica), pero mostrarla como pendiente
  // confunde. Corte temprano ANTES de armar el resto de la pantalla -- ningún
  // selector de cliente, cabecera editable, tabla ni "Confirmar validación" se
  // renderiza en este caso (licitación/directa validadas: el aviso y el link
  // al matching de su proceso; comparativa: solo el aviso).
  if (filasQuery.data.validado) {
    const ordenCompraId = filasQuery.data.orden_compra_id
    // presupuestador-v1 T3: a validated licitación/directa leads to the catalog
    // matching of its proceso; a comparativa has nothing to match.
    const procesoMatchingId = creaProceso ? filasQuery.data.proceso_comercial_id : null
    return (
      <div className="mx-auto max-w-2xl space-y-4 px-6 py-10">
        <h1 className="text-xl font-semibold text-slate-900">Validar extracción</h1>
        <p className="rounded-md border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">
          Esta extracción ya fue validada.
        </p>
        {ordenCompraId && (
          <button
            type="button"
            onClick={() =>
              navigate({
                to: '/ordenes-compra/$ordenCompraId/matching',
                params: { ordenCompraId },
              })
            }
            className="rounded-md bg-navy px-4 py-2 text-sm font-medium text-white"
          >
            Ir a la orden de compra
          </button>
        )}
        {procesoMatchingId && (
          <button
            type="button"
            onClick={() =>
              navigate({
                to: '/procesos-comerciales/$procesoId/matching',
                params: { procesoId: procesoMatchingId },
              })
            }
            className="rounded-md bg-navy px-4 py-2 text-sm font-medium text-white"
          >
            Ir al matching
          </button>
        )}
      </div>
    )
  }

  /** Arma `OrdenCompraOverride` (design.md § Interfaces) desde el estado del
   * container + el estado de `useFilasEditables`. `numero_renglon_documento`
   * viaja tal cual el documento lo declaró (o `null` si vino vacío, C10) --
   * nunca es lo que se persiste como `oc_items.numero_renglon` (D13.1, lo
   * asigna el backend por posición). `producto_id` queda `null`: no hay
   * selector de producto en esta pantalla (D11, fuera de alcance de Phase 8). */
  function construirOrdenCompraOverride() {
    return {
      numero_oc: cabecera?.numero_oc ?? '',
      cliente_id: clienteId ?? '',
      razon_social_extraida: razonSocialExtraida,
      fecha_emision: fechaCsvAIso(cabecera?.fecha_emision ?? ''),
      direccion_entrega: cabecera?.direccion_entrega || null,
      codigo_postal_entrega: (cabecera?.codigo_postal_entrega ?? '').trim() || null,
      notas_entrega: (cabecera?.notas_entrega ?? '').trim() || null,
      notas: (cabecera?.observaciones ?? '').trim() || null, // T2
      cantidad_entregas: (cabecera?.cantidad_entregas ?? '').trim() || null, // oc-entregas-planificacion T2
      filas: hook.filas
        .filter((fila) => !fila._borrada)
        .map((fila) => ({
          numero_renglon_documento: String(fila.numero_renglon ?? '').trim() || null,
          descripcion: String(fila.descripcion ?? ''),
          cantidad: String(fila.cantidad ?? ''),
          precio_unitario: String(fila.precio_unitario ?? ''),
          producto_id: null,
        })),
    }
  }

  /** What is still missing before confirming a licitación/directa or a
   * comparativa (null when nothing is). The orden de compra keeps its own
   * checks below. */
  function motivoSinConfirmar(): string | null {
    if (creaProceso) {
      if (claseNueva === null) return 'Elegí si es una licitación o una directa'
      if (clienteNuevo === null) return 'Elegí el cliente'
      if (claseNueva === 'licitacion' && !nombreLicitacion.trim()) {
        return 'Escribí el nombre de la licitación'
      }
    } else if (procesoComercialId === null) {
      return 'Elegí el proceso comercial'
    }
    if (hook.tieneErrores) return 'Corregí las celdas marcadas'
    return null
  }

  function construirNuevoProceso() {
    const clienteNuevoId = clienteNuevo?.id ?? ''
    return claseNueva === 'licitacion'
      ? { clase: claseNueva, cliente_id: clienteNuevoId, nombre_licitacion: nombreLicitacion.trim() }
      : { clase: 'cotizacion' as const, cliente_id: clienteNuevoId }
  }

  // 0.11 (PA-1, opción B) -- la comparativa se agrupa por el renglón que trajo
  // la extracción y se pagina de a MAX_FILAS_EDITABLES filas sin partir un
  // renglón. Las ediciones viven en `hook` para todas las filas: cambiar de
  // página no pierde nada y se confirman todas.
  const esComparativa = filasQuery.data.document_type === 'comparativa'
  const paginas = esComparativa
    ? paginarPorRenglon(
        agruparPorRenglon(hook.filas, (fila) =>
          fila._nueva ? null : (hook.valorOriginal(fila._id, 'renglon') ?? '').trim(),
        ),
        MAX_FILAS_EDITABLES,
      )
    : []
  const paginaActual = Math.max(0, Math.min(pagina, paginas.length - 1))
  const gruposPagina = paginas[paginaActual] ?? []
  const filasPagina = gruposPagina.flatMap((grupo) => grupo.filas)
  const filasAntesDePagina = paginas
    .slice(0, paginaActual)
    .reduce((total, gruposAnteriores) => total + gruposAnteriores.reduce((n, g) => n + g.filas.length, 0), 0)
  const filasConError = new Set(Object.keys(hook.erroresPorCelda).map((clave) => clave.split(':')[0]))
  // Comparativas 2.7 -- problemas del agente (2.6): solo informan, nunca
  // bloquean "Confirmar validación" (S2). Ausentes en extracciones viejas.
  const porRenglon = (esComparativa && filasQuery.data.advertencias_por_renglon) || {}
  const generales = (esComparativa && filasQuery.data.advertencias_generales) || []
  const resumenPaginas = paginas.map((grupos) => {
    const renglones = grupos.flatMap((grupo) => (grupo.renglon === null ? [] : [grupo.renglon]))
    return {
      primerRenglon: renglones[0] ?? null,
      ultimoRenglon: renglones[renglones.length - 1] ?? null,
      tieneErrores: grupos.some((grupo) => grupo.filas.some((fila) => filasConError.has(fila._id))),
      tieneAdvertencias: grupos.some((grupo) => problemasDeRenglon(porRenglon, grupo.renglon).length > 0),
    }
  })
  const sinGrupo = problemasSinGrupo(
    porRenglon,
    paginas.flatMap((grupos) => grupos.flatMap((grupo) => (grupo.renglon === null ? [] : [grupo.renglon]))),
  )

  const motivo = esOrdenCompra ? null : motivoSinConfirmar()
  const puedeConfirmar = esOrdenCompra
    ? !hook.tieneErrores && clienteId !== null && !cabeceraBloqueada
    : motivo === null

  return (
    // T3: la tabla de orden_compra tiene 7+ columnas -- max-w-4xl la apretaba
    // (descripción truncada, Borrar/Deshacer detrás del scroll horizontal).
    <div className="mx-auto max-w-7xl space-y-6 px-6 py-10">
      <header>
        <h1 className="text-xl font-semibold text-slate-900">Validar extracción</h1>
        <p className="text-sm text-slate-500">
          {filasQuery.data.filas_leidas} filas leídas del documento
        </p>
      </header>

      {esOrdenCompra ? (
        <>
          <CabeceraOrdenCompra
            filas={filasQuery.data.filas}
            onCambio={(valores, bloqueado) => {
              setCabecera(valores)
              setCabeceraBloqueada(bloqueado)
            }}
          />
          <OrdenCompraSelector
            extractionId={extractionId}
            onClienteConfirmado={(id, razonSocial) => {
              setClienteId(id)
              setRazonSocialExtraida(razonSocial)
            }}
            onClienteDesconfirmado={() => {
              setClienteId(null)
              setRazonSocialExtraida(null)
            }}
          />
        </>
      ) : creaProceso ? (
        <NuevoProcesoForm
          clase={claseNueva}
          onClase={setClaseNueva}
          cliente={clienteNuevo}
          onCliente={setClienteNuevo}
          nombreLicitacion={nombreLicitacion}
          onNombreLicitacion={setNombreLicitacion}
        />
      ) : (
        <ProcesoComercialSelector
          documentType={filasQuery.data.document_type}
          procesoComercialId={procesoComercialId}
          procesos={procesosQuery.data ?? []}
          onChange={setProcesoComercialId}
        />
      )}

      {esComparativa ? (
        <div className="space-y-3">
          <ResumenAdvertencias generales={generales} sinGrupo={sinGrupo} />
          {paginas.length > 1 && (
            <PaginacionRenglones paginas={resumenPaginas} actual={paginaActual} onCambiar={setPagina} />
          )}
          <TablaEditable
            campos={hook.campos}
            filas={filasPagina}
            grupos={gruposPagina}
            indiceInicial={filasAntesDePagina}
            advertenciasPorRenglon={porRenglon}
            erroresPorCelda={hook.erroresPorCelda}
            onActualizarCelda={hook.actualizarCelda}
            onRevertirCelda={hook.revertirCelda}
            onBorrarFila={hook.borrarFila}
            onAgregarFila={() => {
              // La fila nueva va al grupo "Filas agregadas", en la última página.
              hook.agregarFila()
              setPagina(Number.MAX_SAFE_INTEGER)
            }}
          />
        </div>
      ) : (
        <TablaEditable
          campos={hook.campos}
          filas={hook.filas}
          erroresPorCelda={hook.erroresPorCelda}
          onActualizarCelda={hook.actualizarCelda}
          onRevertirCelda={hook.revertirCelda}
          onBorrarFila={hook.borrarFila}
          onAgregarFila={hook.agregarFila}
        />
      )}

      {/* T3: barra de acción sticky -- con tablas largas, "Confirmar
       * validación" quedaba fuera de vista sin scrollear hasta el final. */}
      <div className="sticky bottom-0 z-20 -mx-6 flex flex-wrap items-center justify-end gap-3 border-t border-slate-200 bg-white/95 px-6 py-3 backdrop-blur">
        {mutation.isError ? (
          <p className="mr-auto text-sm text-red-600">
            {mutation.error instanceof Error ? mutation.error.message : 'No se pudo validar.'}
          </p>
        ) : (
          motivo && <p className="mr-auto text-sm text-slate-500">{motivo}</p>
        )}

        <button
          type="button"
          disabled={!puedeConfirmar}
          onClick={() => setConfirmando(true)}
          className="cursor-pointer rounded-md bg-navy px-4 py-2 text-sm font-medium text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-1 disabled:cursor-not-allowed disabled:opacity-40"
        >
          Confirmar validación
        </button>
      </div>

      <ConfirmarValidacionDialog
        open={confirmando}
        onOpenChange={setConfirmando}
        modificadas={hook.modificadas}
        borradas={hook.borradas}
        agregadas={hook.agregadas}
        documentType={filasQuery.data.document_type}
        isPending={mutation.isPending}
        onConfirm={() =>
          esOrdenCompra
            ? mutation.mutate({ orden_compra: construirOrdenCompraOverride() })
            : creaProceso
              ? mutation.mutate({
                  nuevo_proceso: construirNuevoProceso(),
                  filas: hook.filasParaEnviar() as unknown as FilaLicitacionIn[],
                })
              : mutation.mutate({
                  proceso_comercial_id: procesoComercialId,
                  filas: hook.filasParaEnviar() as unknown as FilaLicitacionIn[] | FilaComparativaIn[],
                })
        }
      />
    </div>
  )
}
