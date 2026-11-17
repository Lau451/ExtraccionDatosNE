import type { FilaEditable } from './useFilasEditables'

/** Un renglón de la comparativa con sus ofertas (el top 3, PA-1 opción B).
 * `renglon: null` es el grupo de las filas que agregó el usuario. */
export interface GrupoRenglon {
  renglon: string | null
  filas: FilaEditable[]
}

/** 0.11 -- agrupa por renglón en el orden en que aparece cada uno. `renglonDe`
 * devuelve el renglón que trajo la extracción (no el editado: si no, la fila
 * saltaría de grupo mientras se tipea) o `null` para una fila agregada, que va
 * a un grupo propio al final. */
export function agruparPorRenglon(
  filas: FilaEditable[],
  renglonDe: (fila: FilaEditable) => string | null,
): GrupoRenglon[] {
  const grupos = new Map<string, GrupoRenglon>()
  const agregadas: FilaEditable[] = []
  for (const fila of filas) {
    const renglon = renglonDe(fila)
    if (renglon === null) {
      agregadas.push(fila)
      continue
    }
    const grupo = grupos.get(renglon)
    if (grupo) grupo.filas.push(fila)
    else grupos.set(renglon, { renglon, filas: [fila] })
  }
  const resultado = [...grupos.values()]
  if (agregadas.length > 0) resultado.push({ renglon: null, filas: agregadas })
  return resultado
}

/** 0.11 -- reparte los grupos en páginas de hasta `maxFilas` filas sin partir
 * un renglón: el que no entra pasa entero a la página siguiente, y uno que solo
 * ya supera el tope ocupa una página para él. */
export function paginarPorRenglon(grupos: GrupoRenglon[], maxFilas: number): GrupoRenglon[][] {
  const paginas: GrupoRenglon[][] = []
  let actual: GrupoRenglon[] = []
  let filasEnActual = 0
  for (const grupo of grupos) {
    if (actual.length > 0 && filasEnActual + grupo.filas.length > maxFilas) {
      paginas.push(actual)
      actual = []
      filasEnActual = 0
    }
    actual.push(grupo)
    filasEnActual += grupo.filas.length
  }
  if (actual.length > 0) paginas.push(actual)
  return paginas
}
