import { describe, expect, it } from 'vitest'
import type { ProblemaFila } from '@/lib/api/extracciones'
import {
  contarPorSeveridad,
  etiquetaTipoProblema,
  normalizarRenglon,
  problemasDeRenglon,
  problemasSinGrupo,
} from './advertenciasComparativa'

const error = (detalle: string, tipo = 'cobertura'): ProblemaFila => ({ tipo, severidad: 'error', bloque: 1, detalle })
const advertencia = (detalle: string, tipo = 'escala_precio'): ProblemaFila => ({
  tipo,
  severidad: 'advertencia',
  bloque: null,
  detalle,
})

describe('normalizarRenglon (misma regla que 2.6 _normalizar_renglon)', () => {
  it.each([
    ['01', '1'],
    [' 1.0 ', '1'],
    ['12', '12'],
    ['7.00', '7'],
    ['12-A', '12-A'],
    ['3.1', '3.1'],
    [' B ', 'B'],
  ])('%j -> %j', (entrada, esperado) => {
    expect(normalizarRenglon(entrada)).toBe(esperado)
  })
})

describe('etiquetaTipoProblema', () => {
  it.each([
    ['bloque_sin_extraer', 'Bloque sin extraer'],
    ['cobertura', 'Cobertura'],
    ['duplicado', 'Duplicado'],
    ['esquema', 'Esquema'],
    ['anclaje', 'Anclaje'],
    ['proveedor_fuera_de_lista', 'Proveedor fuera de lista'],
    ['escala_precio', 'Escala de precio'],
    ['desplazamiento', 'Desplazamiento'],
    ['columna_corrida', 'Columna corrida'],
    ['desestimada_sin_nota', 'Desestimada sin nota'],
  ])('%s -> %s', (tipo, etiqueta) => {
    expect(etiquetaTipoProblema(tipo)).toBe(etiqueta)
  })

  it('un tipo desconocido se muestra tal cual', () => {
    expect(etiquetaTipoProblema('tipo_nuevo')).toBe('tipo_nuevo')
  })
})

describe('problemasDeRenglon', () => {
  const porRenglon = { '1': [error('falta')], '12-A': [advertencia('rara')] }

  it('busca por el renglón normalizado del grupo', () => {
    expect(problemasDeRenglon(porRenglon, '01')).toEqual([error('falta')])
    expect(problemasDeRenglon(porRenglon, ' 1.0 ')).toEqual([error('falta')])
    expect(problemasDeRenglon(porRenglon, '12-A')).toEqual([advertencia('rara')])
  })

  it('renglón null (filas agregadas) o sin problemas -> lista vacía', () => {
    expect(problemasDeRenglon(porRenglon, null)).toEqual([])
    expect(problemasDeRenglon(porRenglon, '2')).toEqual([])
    expect(problemasDeRenglon({}, '1')).toEqual([])
  })
})

describe('problemasSinGrupo', () => {
  // Claves numéricas: JS las recorre en orden ascendente (igual que el renglón).
  it('devuelve, en el orden de las claves, los renglones sin grupo en ninguna página', () => {
    const porRenglon = {
      '9': [advertencia('sin filas')],
      '1': [error('falta')],
      '4': [error('duplicado', 'duplicado')],
    }

    expect(problemasSinGrupo(porRenglon, ['01', '2', '3'])).toEqual([
      { renglon: '4', problemas: [error('duplicado', 'duplicado')] },
      { renglon: '9', problemas: [advertencia('sin filas')] },
    ])
    expect(problemasSinGrupo({ 'B-2': [error('b')], 'A-1': [error('a')] }, [])).toEqual([
      { renglon: 'B-2', problemas: [error('b')] },
      { renglon: 'A-1', problemas: [error('a')] },
    ])
  })

  it('sin claves o todas con grupo -> lista vacía', () => {
    expect(problemasSinGrupo({}, ['1'])).toEqual([])
    expect(problemasSinGrupo({ '1': [error('x')] }, ['1.0'])).toEqual([])
  })
})

describe('contarPorSeveridad', () => {
  it('cuenta errores y advertencias', () => {
    expect(contarPorSeveridad([error('a'), advertencia('b'), advertencia('c')])).toEqual({ errores: 1, advertencias: 2 })
    expect(contarPorSeveridad([])).toEqual({ errores: 0, advertencias: 0 })
  })
})
