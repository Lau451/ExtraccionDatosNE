import { describe, expect, it } from 'vitest'
import { agruparPorRenglon, paginarPorRenglon } from './paginacionComparativa'
import type { FilaEditable } from './useFilasEditables'

function fila(id: string, renglon: string, nueva = false): FilaEditable {
  return { _id: id, _nueva: nueva, _borrada: false, renglon, proveedor: 'A', marca: '', precio: '1' }
}

/** `cantidad` renglones de `porRenglon` filas cada uno, numerados desde 1. */
function filasDe(cantidad: number, porRenglon = 3): FilaEditable[] {
  const filas: FilaEditable[] = []
  for (let renglon = 1; renglon <= cantidad; renglon += 1) {
    for (let oferta = 0; oferta < porRenglon; oferta += 1) {
      filas.push(fila(`original-${filas.length}`, String(renglon)))
    }
  }
  return filas
}

const renglonActual = (f: FilaEditable) => (f._nueva ? null : String(f.renglon))

function renglonesPorPagina(paginas: ReturnType<typeof paginarPorRenglon>) {
  return paginas.map((pagina) => pagina.map((grupo) => grupo.renglon))
}

describe('agruparPorRenglon', () => {
  it('arma un grupo por renglón en el orden en que aparecen, con sus filas', () => {
    const filas = [fila('a', '12'), fila('b', '12'), fila('c', '3'), fila('d', '12')]

    const grupos = agruparPorRenglon(filas, renglonActual)

    expect(grupos.map((g) => g.renglon)).toEqual(['12', '3'])
    expect(grupos[0].filas.map((f) => f._id)).toEqual(['a', 'b', 'd'])
    expect(grupos[1].filas.map((f) => f._id)).toEqual(['c'])
  })

  it('agrupa por el renglón que devuelve `renglonDe`, no por el valor editado', () => {
    const filas = [fila('a', '1'), { ...fila('b', '1'), renglon: '9' }]

    const grupos = agruparPorRenglon(filas, (f) => (f._id === 'b' ? '1' : String(f.renglon)))

    expect(grupos).toHaveLength(1)
    expect(grupos[0].filas.map((f) => f._id)).toEqual(['a', 'b'])
  })

  it('las filas agregadas van a un grupo propio, al final', () => {
    const filas = [fila('nueva-1', '', true), fila('a', '1')]

    const grupos = agruparPorRenglon(filas, renglonActual)

    expect(grupos.map((g) => g.renglon)).toEqual(['1', null])
    expect(grupos[1].filas.map((f) => f._id)).toEqual(['nueva-1'])
  })
})

describe('paginarPorRenglon', () => {
  it('sin filas no hay páginas', () => {
    expect(paginarPorRenglon([], 500)).toEqual([])
  })

  it('exactamente 500 filas entran en una sola página', () => {
    const grupos = agruparPorRenglon(filasDe(250, 2), renglonActual)

    const paginas = paginarPorRenglon(grupos, 500)

    expect(paginas).toHaveLength(1)
    expect(paginas[0]).toHaveLength(250)
  })

  it('501 filas pasan a dos páginas', () => {
    const grupos = agruparPorRenglon([...filasDe(250, 2), fila('extra', '251')], renglonActual)

    const paginas = paginarPorRenglon(grupos, 500)

    expect(renglonesPorPagina(paginas).map((p) => p.length)).toEqual([250, 1])
    expect(paginas[1][0].renglon).toBe('251')
  })

  it('un renglón que cruzaría el límite pasa entero a la página siguiente', () => {
    // 166 renglones x 3 = 498 filas; el renglón 167 (3 filas) no entra en la primera.
    const grupos = agruparPorRenglon(filasDe(167), renglonActual)

    const paginas = paginarPorRenglon(grupos, 500)

    expect(paginas).toHaveLength(2)
    expect(paginas[0].flatMap((g) => g.filas)).toHaveLength(498)
    expect(renglonesPorPagina(paginas)[1]).toEqual(['167'])
    expect(paginas[1][0].filas).toHaveLength(3)
  })

  it('un renglón que solo ya supera el límite ocupa una página entera, sin partirse', () => {
    const filas = [
      fila('a', '1'),
      ...Array.from({ length: 5 }, (_, i) => fila(`g${i}`, '2')),
      fila('z', '3'),
    ]
    const grupos = agruparPorRenglon(filas, renglonActual)

    const paginas = paginarPorRenglon(grupos, 4)

    expect(renglonesPorPagina(paginas)).toEqual([['1'], ['2'], ['3']])
    expect(paginas[1][0].filas).toHaveLength(5)
  })

  it('todas las filas quedan en alguna página, en orden, una sola vez', () => {
    const filas = filasDe(400)
    const paginas = paginarPorRenglon(agruparPorRenglon(filas, renglonActual), 500)

    expect(paginas.flatMap((p) => p.flatMap((g) => g.filas)).map((f) => f._id)).toEqual(
      filas.map((f) => f._id),
    )
    expect(paginas.every((p) => p.flatMap((g) => g.filas).length <= 500)).toBe(true)
  })
})
