import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { ProblemaFila } from '@/lib/api/extracciones'
import { ProblemasRenglon } from './ProblemasRenglon'

const error = (detalle: string, tipo = 'cobertura'): ProblemaFila => ({ tipo, severidad: 'error', bloque: 3, detalle })
const advertencia = (detalle: string, tipo = 'escala_precio'): ProblemaFila => ({
  tipo,
  severidad: 'advertencia',
  bloque: 4,
  detalle,
})

describe('ProblemasRenglon (2.7, encabezado del grupo)', () => {
  it('el botón se anuncia con los contadores separados y apunta a la lista solo cuando está abierta', () => {
    render(<ProblemasRenglon problemas={[error('a'), advertencia('b'), advertencia('c')]} />)
    const boton = screen.getByRole('button', { name: '1 error, 2 advertencias' })
    expect(boton).not.toHaveAttribute('aria-controls')

    fireEvent.click(boton)
    const lista = screen.getByRole('list')
    expect(boton).toHaveAttribute('aria-controls', lista.id)
  })

  it('sin problemas no renderiza nada', () => {
    const { container } = render(<ProblemasRenglon problemas={[]} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('muestra contadores en singular y plural, solo los que no son cero', () => {
    const { rerender } = render(<ProblemasRenglon problemas={[error('a'), advertencia('b'), advertencia('c')]} />)
    const boton = screen.getByRole('button')
    expect(within(boton).getByText('1 error')).toHaveClass('bg-red-50', 'text-red-700', 'ring-red-200')
    expect(within(boton).getByText('2 advertencias')).toHaveClass('bg-amber-50', 'text-amber-800', 'ring-amber-200')

    rerender(<ProblemasRenglon problemas={[error('a'), error('b'), advertencia('c')]} />)
    expect(screen.getByText('2 errores')).toBeInTheDocument()
    expect(screen.getByText('1 advertencia')).toBeInTheDocument()

    rerender(<ProblemasRenglon problemas={[advertencia('c')]} />)
    expect(screen.getByText('1 advertencia')).toBeInTheDocument()
    expect(screen.queryByText(/error/)).not.toBeInTheDocument()
  })

  it('arranca plegado; un click despliega tipo + detalle sin mostrar el bloque', () => {
    render(<ProblemasRenglon problemas={[error('Falta la oferta del proveedor B'), advertencia('Precio x1000', 'tipo_raro')]} />)
    const boton = screen.getByRole('button')
    expect(boton).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('list')).not.toBeInTheDocument()

    fireEvent.click(boton)

    expect(boton).toHaveAttribute('aria-expanded', 'true')
    const lista = screen.getByRole('list')
    expect(boton).toHaveAttribute('aria-controls', lista.id)
    const items = within(lista).getAllByRole('listitem')
    expect(items).toHaveLength(2)
    expect(items[0]).toHaveTextContent('Cobertura: Falta la oferta del proveedor B')
    expect(items[1]).toHaveTextContent('tipo_raro: Precio x1000')
    expect(lista).not.toHaveTextContent(/bloque/i)
    expect(lista).not.toHaveTextContent('3')

    fireEvent.click(boton)
    expect(screen.queryByRole('list')).not.toBeInTheDocument()
  })
})
