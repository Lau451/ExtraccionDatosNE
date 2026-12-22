import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { listarDroguerias } from '@/lib/api/droguerias'
import { cerrarAvisoFormato, listarAvisosFormato, type AvisoFormato } from '@/lib/api/formatosSinClasificar'

const QUERY_KEY = ['formatos-sin-clasificar']
const LARGO_HUELLA = 12

function acortar(huella: string): string {
  return huella.length > LARGO_HUELLA ? `${huella.slice(0, LARGO_HUELLA)}…` : huella
}

function fecha(valor: string): string {
  return new Date(valor).toLocaleDateString('es-AR')
}

/** comparativas 3.9c: the development team reviews the open notices of every droguería and closes them. Closing
 * only marks the notice; fixing the analyzer or adding the new format stays manual (design 3.9). */
export function FormatosSinClasificar() {
  const queryClient = useQueryClient()
  const [aCerrar, setACerrar] = useState<AvisoFormato | null>(null)
  const { data: avisos, isPending, isError } = useQuery({ queryKey: QUERY_KEY, queryFn: listarAvisosFormato })
  const { data: droguerias } = useQuery({ queryKey: ['droguerias'], queryFn: listarDroguerias })
  const nombres = new Map((droguerias ?? []).map((d) => [d.id, d.nombre]))

  const cerrarMutation = useMutation({
    mutationFn: (id: string) => cerrarAvisoFormato(id),
    onSuccess: () => setACerrar(null),
    // On failure too (e.g. 404: another superadmin closed it or the detector merged it) the list is refetched so
    // a stale row does not keep a Cerrar button that keeps failing. The promise is not returned: the mutation
    // settles (and shows its error) without waiting for the refetch.
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: QUERY_KEY })
    },
  })

  // The dialog only stays on a notice the list still holds: when the refetch after a failed close drops it, the
  // dialog closes by itself so the same failing close cannot be resent.
  const avisoEnDialogo = aCerrar && avisos?.some((aviso) => aviso.id === aCerrar.id) ? aCerrar : null

  function abrirDialogo(aviso: AvisoFormato) {
    cerrarMutation.reset()
    setACerrar(aviso)
  }

  function cerrarDialogo(open: boolean) {
    if (!open) {
      setACerrar(null)
      cerrarMutation.reset()
    }
  }

  return (
    <div className="p-8">
      <h1 className="mb-6 text-xl font-semibold text-navy">Formatos sin clasificar</h1>

      {isPending ? (
        <p className="text-sm text-slate-500">Cargando…</p>
      ) : isError ? (
        <p className="text-sm text-red-600">No se pudieron cargar los avisos.</p>
      ) : avisos.length === 0 ? (
        <p className="text-sm text-slate-500">No hay avisos abiertos.</p>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-slate-500">
              <th className="py-2 font-medium">Droguería</th>
              <th className="py-2 font-medium">Sesiones</th>
              <th className="py-2 font-medium">Huellas</th>
              <th className="py-2 font-medium">Claves de ejes</th>
              <th className="py-2 font-medium">Primera sesión</th>
              <th className="py-2 font-medium">Última sesión</th>
              <th className="py-2 font-medium" />
            </tr>
          </thead>
          <tbody>
            {avisos.map((aviso) => (
              <tr key={aviso.id} className="border-b border-slate-100 align-top">
                <td className="py-2">{nombres.get(aviso.drogueria_id) ?? aviso.drogueria_id}</td>
                <td className="py-2">{aviso.contador}</td>
                <td className="py-2 font-mono text-xs">
                  {aviso.huellas.map((huella) => (
                    <div key={huella} title={huella}>
                      {acortar(huella)}
                    </div>
                  ))}
                </td>
                <td className="py-2 font-mono text-xs text-slate-600">
                  {aviso.claves_ejes.map((clave) => (
                    <div key={clave} className="break-all">
                      {clave}
                    </div>
                  ))}
                </td>
                <td className="py-2 text-slate-500">{fecha(aviso.primera_sesion_at)}</td>
                <td className="py-2 text-slate-500">{fecha(aviso.ultima_sesion_at)}</td>
                <td className="py-2 text-right">
                  <button
                    type="button"
                    onClick={() => abrirDialogo(aviso)}
                    className="text-sm font-medium text-accent hover:underline"
                  >
                    Cerrar
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <ConfirmDialog
        open={avisoEnDialogo !== null}
        onOpenChange={cerrarDialogo}
        title="Cerrar aviso"
        description={`¿Cerrar el aviso de ${avisoEnDialogo?.contador ?? 0} sesiones? Si el mismo formato vuelve a aparecer se abre un aviso nuevo.`}
        confirmLabel="Cerrar aviso"
        pendingLabel="Cerrando…"
        isPending={cerrarMutation.isPending}
        error={
          cerrarMutation.isError
            ? cerrarMutation.error instanceof Error
              ? cerrarMutation.error.message
              : 'No se pudo cerrar el aviso.'
            : null
        }
        onConfirm={() => avisoEnDialogo && cerrarMutation.mutate(avisoEnDialogo.id)}
      />
    </div>
  )
}
