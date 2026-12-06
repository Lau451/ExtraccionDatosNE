import clsx from 'clsx'

export interface PaginaRenglones {
  /** Primer y último renglón de la página; `null` si solo tiene filas agregadas. */
  primerRenglon: string | null
  ultimoRenglon: string | null
  tieneErrores: boolean
  /** Comparativas 2.7 -- algún renglón de la página tiene problemas del
   * agente (marca ámbar, informativa: no bloquea). */
  tieneAdvertencias?: boolean
}

interface Props {
  paginas: PaginaRenglones[]
  actual: number
  onCambiar: (pagina: number) => void
}

/** 0.11 -- navegación entre páginas de renglones de una comparativa. Marca las
 * páginas con celdas a corregir: "Confirmar validación" queda bloqueado por un
 * error aunque esté en otra página. */
export function PaginacionRenglones({ paginas, actual, onCambiar }: Props) {
  const { primerRenglon, ultimoRenglon } = paginas[actual] ?? { primerRenglon: null, ultimoRenglon: null }
  const rango = primerRenglon === null ? 'filas agregadas' : `renglones ${primerRenglon} a ${ultimoRenglon}`
  const botonNavegacion =
    'cursor-pointer rounded-md px-2 py-1 text-sm font-medium text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-1 disabled:cursor-not-allowed disabled:text-slate-400 disabled:no-underline'

  return (
    <nav aria-label="Páginas de renglones" className="flex flex-wrap items-center gap-2 text-sm text-slate-600">
      <span className="mr-auto">
        Página {actual + 1} de {paginas.length} · {rango}
      </span>
      <button type="button" disabled={actual === 0} onClick={() => onCambiar(actual - 1)} className={botonNavegacion}>
        Anterior
      </button>
      {paginas.map((pagina, indice) => (
        <button
          key={indice}
          type="button"
          aria-label={`Ir a la página ${indice + 1}${pagina.tieneErrores ? ' (tiene errores)' : ''}${
            pagina.tieneAdvertencias ? ' (tiene problemas detectados)' : ''
          }`}
          aria-current={indice === actual ? 'page' : undefined}
          onClick={() => onCambiar(indice)}
          className={clsx(
            'min-w-8 cursor-pointer rounded-md border px-2 py-1 text-sm tabular-nums focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-1',
            indice === actual ? 'border-navy bg-navy text-white' : 'border-slate-200 bg-white text-slate-700',
            pagina.tieneErrores && indice !== actual && 'border-red-300 text-red-600',
            pagina.tieneAdvertencias && !pagina.tieneErrores && indice !== actual && 'border-amber-300',
          )}
        >
          {indice + 1}
          {pagina.tieneErrores && <span aria-hidden="true"> •</span>}
          {pagina.tieneAdvertencias && (
            <span aria-hidden="true" className="text-amber-500">
              {' '}
              •
            </span>
          )}
        </button>
      ))}
      <button
        type="button"
        disabled={actual >= paginas.length - 1}
        onClick={() => onCambiar(actual + 1)}
        className={botonNavegacion}
      >
        Siguiente
      </button>
    </nav>
  )
}
