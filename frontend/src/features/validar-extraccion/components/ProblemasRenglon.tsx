import { useId, useState } from 'react'
import clsx from 'clsx'
import type { ProblemaFila } from '@/lib/api/extracciones'
import { contarPorSeveridad, etiquetaTipoProblema } from '../advertenciasComparativa'

const BADGE = 'rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset'
const BADGE_ERROR = 'bg-red-50 text-red-700 ring-red-200'
const BADGE_ADVERTENCIA = 'bg-amber-50 text-amber-800 ring-amber-200'

/** Comparativas 2.7 -- marca de severidad de un problema: `error` en rojo,
 * `advertencia` en ámbar. Ninguno bloquea la confirmación (S2). */
export function MarcaSeveridad({ severidad }: { severidad: ProblemaFila['severidad'] }) {
  return (
    <span className={clsx(BADGE, 'mr-1.5', severidad === 'error' ? BADGE_ERROR : BADGE_ADVERTENCIA)}>
      {severidad === 'error' ? 'Error' : 'Advertencia'}
    </span>
  )
}

/** Un problema: severidad, tipo legible y detalle. `bloque` no se muestra. */
export function ItemProblema({ problema }: { problema: ProblemaFila }) {
  return (
    <li className="font-normal">
      <MarcaSeveridad severidad={problema.severidad} />
      {etiquetaTipoProblema(problema.tipo)}: {problema.detalle}
    </li>
  )
}

interface Props {
  problemas: ProblemaFila[]
}

/** Comparativas 2.7 -- en el encabezado de un grupo de renglón: contadores de
 * errores/advertencias que despliegan el detalle. Sin problemas, nada. */
export function ProblemasRenglon({ problemas }: Props) {
  const [abierto, setAbierto] = useState(false)
  const idLista = useId()
  if (problemas.length === 0) return null
  const { errores, advertencias } = contarPorSeveridad(problemas)
  const textoErrores = `${errores} ${errores === 1 ? 'error' : 'errores'}`
  const textoAdvertencias = `${advertencias} ${advertencias === 1 ? 'advertencia' : 'advertencias'}`
  // Nombre accesible con separador: sin él, los badges se leen pegados ("1 error1 advertencia").
  const nombre = [errores > 0 && textoErrores, advertencias > 0 && textoAdvertencias].filter(Boolean).join(', ')

  return (
    <>
      <button
        type="button"
        aria-label={nombre}
        aria-expanded={abierto}
        aria-controls={abierto ? idLista : undefined}
        onClick={() => setAbierto((valor) => !valor)}
        className="ml-2 inline-flex cursor-pointer items-center gap-1.5 rounded-md align-middle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-1"
      >
        {errores > 0 && (
          <span className={clsx(BADGE, BADGE_ERROR)}>{textoErrores}</span>
        )}
        {advertencias > 0 && (
          <span className={clsx(BADGE, BADGE_ADVERTENCIA)}>{textoAdvertencias}</span>
        )}
        <span aria-hidden="true">{abierto ? '▴' : '▾'}</span>
      </button>
      {abierto && (
        <ul id={idLista} className="mt-1.5 space-y-1 text-slate-700">
          {problemas.map((problema, indice) => (
            <ItemProblema key={indice} problema={problema} />
          ))}
        </ul>
      )}
    </>
  )
}
