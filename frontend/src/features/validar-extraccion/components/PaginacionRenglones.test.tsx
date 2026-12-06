import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { PaginacionRenglones, type PaginaRenglones } from './PaginacionRenglones'

const pagina = (overrides: Partial<PaginaRenglones> = {}): PaginaRenglones => ({
  primerRenglon: '1',
  ultimoRenglon: '2',
  tieneErrores: false,
  ...overrides,
})

describe('PaginacionRenglones — marca de problemas detectados (2.7)', () => {
  it('una página con problemas lleva un punto ámbar y lo dice en su aria-label', () => {
    render(
      <PaginacionRenglones
        paginas={[pagina(), pagina({ tieneAdvertencias: true })]}
        actual={0}
        onCambiar={vi.fn()}
      />,
    )

    const boton = screen.getByRole('button', { name: 'Ir a la página 2 (tiene problemas detectados)' })
    expect(boton).toHaveClass('border-amber-300')
    expect(boton.querySelector('.text-amber-500')).not.toBeNull()
    expect(screen.getByRole('button', { name: 'Ir a la página 1' }).querySelector('.text-amber-500')).toBeNull()
  })

  it('con errores de celda: el estilo rojo tiene precedencia y se ven ambas marcas', () => {
    render(
      <PaginacionRenglones
        paginas={[pagina(), pagina({ tieneErrores: true, tieneAdvertencias: true })]}
        actual={0}
        onCambiar={vi.fn()}
      />,
    )

    const boton = screen.getByRole('button', {
      name: 'Ir a la página 2 (tiene errores) (tiene problemas detectados)',
    })
    expect(boton).toHaveClass('border-red-300', 'text-red-600')
    expect(boton).not.toHaveClass('border-amber-300')
    expect(boton.querySelector('.text-amber-500')).not.toBeNull()
  })

  it('sin tieneAdvertencias, la marca de errores queda como antes', () => {
    render(<PaginacionRenglones paginas={[pagina(), pagina({ tieneErrores: true })]} actual={0} onCambiar={vi.fn()} />)

    const boton = screen.getByRole('button', { name: 'Ir a la página 2 (tiene errores)' })
    expect(boton).toHaveClass('border-red-300')
    expect(boton.querySelector('.text-amber-500')).toBeNull()
  })

  it('la página actual con problemas no pierde el estilo de actual', () => {
    render(<PaginacionRenglones paginas={[pagina({ tieneAdvertencias: true }), pagina()]} actual={0} onCambiar={vi.fn()} />)

    const boton = screen.getByRole('button', { name: 'Ir a la página 1 (tiene problemas detectados)' })
    expect(boton).toHaveClass('border-navy', 'bg-navy')
    expect(boton).not.toHaveClass('border-amber-300')
  })
})
