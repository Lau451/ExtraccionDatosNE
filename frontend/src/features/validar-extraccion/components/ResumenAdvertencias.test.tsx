import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { ProblemaFila } from '@/lib/api/extracciones'
import { ResumenAdvertencias } from './ResumenAdvertencias'

const error = (detalle: string, tipo = 'bloque_sin_extraer'): ProblemaFila => ({ tipo, severidad: 'error', bloque: 2, detalle })
const advertencia = (detalle: string, tipo = 'cobertura'): ProblemaFila => ({
  tipo,
  severidad: 'advertencia',
  bloque: null,
  detalle,
})

describe('ResumenAdvertencias (2.7, problemas fuera de la tabla)', () => {
  it('sin generales ni renglones sin grupo no renderiza nada', () => {
    const { container } = render(<ResumenAdvertencias generales={[]} sinGrupo={[]} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('agrupa "General" y "Renglón N" con tipo, detalle y marca de severidad', () => {
    render(
      <ResumenAdvertencias
        generales={[error('No se extrajo el bloque de la página 2')]}
        sinGrupo={[{ renglon: '7', problemas: [advertencia('El renglón 7 no tiene ofertas')] }]}
      />,
    )

    const panel = screen.getByRole('region', { name: 'Problemas detectados fuera de la tabla' })
    expect(panel).toHaveClass('border-amber-200', 'bg-amber-50')
    expect(within(panel).getByText('General')).toBeInTheDocument()
    expect(within(panel).getByText('Renglón 7')).toBeInTheDocument()
    const items = within(panel).getAllByRole('listitem')
    expect(items).toHaveLength(2)
    expect(items[0]).toHaveTextContent('Bloque sin extraer: No se extrajo el bloque de la página 2')
    expect(items[1]).toHaveTextContent('Cobertura: El renglón 7 no tiene ofertas')
    expect(within(items[0]).getByText('Error')).toHaveClass('text-red-700')
    expect(within(items[1]).getByText('Advertencia')).toHaveClass('text-amber-800')
  })

  it('solo generales: sin sección de renglones', () => {
    render(<ResumenAdvertencias generales={[advertencia('x')]} sinGrupo={[]} />)
    expect(screen.getByText('General')).toBeInTheDocument()
    expect(screen.queryByText(/^Renglón/)).not.toBeInTheDocument()
  })
})
