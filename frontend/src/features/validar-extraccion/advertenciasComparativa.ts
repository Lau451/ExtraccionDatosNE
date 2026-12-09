import type { ProblemaFila } from '@/lib/api/extracciones'

/** Comparativas 2.7 -- misma regla que `_normalizar_renglon` del backend (2.6):
 * "01", " 1.0 " -> "1"; cualquier otra cosa queda como vino (sin espacios). Así
 * el renglón de un grupo coincide con las claves de `advertencias_por_renglon`. */
export function normalizarRenglon(renglon: string): string {
  const limpio = renglon.trim()
  const coincidencia = /^(\d+)(?:\.0+)?$/.exec(limpio)
  return coincidencia ? String(parseInt(coincidencia[1], 10)) : limpio
}

export const ETIQUETA_TIPO_PROBLEMA: Record<string, string> = {
  bloque_sin_extraer: 'Bloque sin extraer',
  cobertura: 'Cobertura',
  duplicado: 'Duplicado',
  esquema: 'Esquema',
  anclaje: 'Anclaje',
  proveedor_fuera_de_lista: 'Proveedor fuera de lista',
  escala_precio: 'Escala de precio',
  desplazamiento: 'Desplazamiento',
  columna_corrida: 'Columna corrida',
  desestimada_sin_nota: 'Desestimada sin nota',
}

/** Un tipo que la pantalla todavía no conoce se muestra tal cual. */
export function etiquetaTipoProblema(tipo: string): string {
  return ETIQUETA_TIPO_PROBLEMA[tipo] ?? tipo
}

/** Problemas del renglón de un grupo; `null` (filas agregadas) no tiene. */
export function problemasDeRenglon(
  porRenglon: Record<string, ProblemaFila[]>,
  renglon: string | null,
): ProblemaFila[] {
  if (renglon === null) return []
  return porRenglon[normalizarRenglon(renglon)] ?? []
}

/** Renglones con problemas que no tienen grupo en ninguna página (p. ej. un
 * renglón sin ofertas extraídas), en el orden de las claves. */
export function problemasSinGrupo(
  porRenglon: Record<string, ProblemaFila[]>,
  renglonesConGrupo: string[],
): { renglon: string; problemas: ProblemaFila[] }[] {
  const conGrupo = new Set(renglonesConGrupo.map(normalizarRenglon))
  return Object.entries(porRenglon)
    .filter(([renglon, problemas]) => problemas.length > 0 && !conGrupo.has(normalizarRenglon(renglon)))
    .map(([renglon, problemas]) => ({ renglon, problemas }))
}

export function contarPorSeveridad(problemas: ProblemaFila[]): { errores: number; advertencias: number } {
  const errores = problemas.filter((problema) => problema.severidad === 'error').length
  return { errores, advertencias: problemas.length - errores }
}
