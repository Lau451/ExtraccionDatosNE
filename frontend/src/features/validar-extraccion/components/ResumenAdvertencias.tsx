import type { ProblemaFila } from '@/lib/api/extracciones'
import { ItemProblema } from './ProblemasRenglon'

interface Props {
  generales: ProblemaFila[]
  sinGrupo: { renglon: string; problemas: ProblemaFila[] }[]
}

/** Comparativas 2.7 -- problemas que no tienen un grupo donde mostrarse: los
 * generales y los de renglones sin filas en la tabla. Solo informa; no bloquea
 * la confirmación. Sin nada que mostrar, no se renderiza. */
export function ResumenAdvertencias({ generales, sinGrupo }: Props) {
  if (generales.length === 0 && sinGrupo.length === 0) return null
  const secciones = [
    ...(generales.length > 0 ? [{ titulo: 'General', problemas: generales }] : []),
    ...sinGrupo.map(({ renglon, problemas }) => ({ titulo: `Renglón ${renglon}`, problemas })),
  ]

  return (
    <section
      role="region"
      aria-label="Problemas detectados fuera de la tabla"
      className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800"
    >
      <h2 className="font-medium">Problemas detectados fuera de la tabla</h2>
      <div className="mt-2 space-y-2">
        {secciones.map(({ titulo, problemas }) => (
          <div key={titulo}>
            <h3 className="text-xs font-semibold">{titulo}</h3>
            <ul className="mt-1 space-y-1 text-slate-700">
              {problemas.map((problema, indice) => (
                <ItemProblema key={indice} problema={problema} />
              ))}
            </ul>
          </div>
        ))}
      </div>
    </section>
  )
}
