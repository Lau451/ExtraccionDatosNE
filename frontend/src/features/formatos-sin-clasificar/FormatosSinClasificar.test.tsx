import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/lib/api/formatosSinClasificar', () => ({
  listarAvisosFormato: vi.fn(),
  cerrarAvisoFormato: vi.fn(),
}))
vi.mock('@/lib/api/droguerias', () => ({ listarDroguerias: vi.fn() }))

import { listarDroguerias } from '@/lib/api/droguerias'
import { cerrarAvisoFormato, listarAvisosFormato, type AvisoFormato } from '@/lib/api/formatosSinClasificar'
import { FormatosSinClasificar } from './FormatosSinClasificar'

const HUELLA_LARGA = 'a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6'

const avisos: AvisoFormato[] = [
  {
    id: 'aviso-1',
    drogueria_id: 'drog-1',
    estado: 'abierto',
    contador: 4,
    huellas: [HUELLA_LARGA],
    claves_ejes: ['{"layout":"mixto"}'],
    primera_sesion_at: '2026-12-01T13:00:00+00:00',
    ultima_sesion_at: '2026-12-05T13:00:00+00:00',
    created_at: '2026-12-03T13:00:00+00:00',
    cerrado_at: null,
    cerrado_por: null,
  },
  {
    id: 'aviso-2',
    drogueria_id: 'drog-sin-nombre',
    estado: 'abierto',
    contador: 3,
    huellas: ['corta'],
    claves_ejes: [],
    primera_sesion_at: '2026-12-10T13:00:00+00:00',
    ultima_sesion_at: '2026-12-12T13:00:00+00:00',
    created_at: '2026-12-12T13:00:00+00:00',
    cerrado_at: null,
    cerrado_por: null,
  },
]

function renderizar() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <FormatosSinClasificar />
    </QueryClientProvider>,
  )
}

describe('FormatosSinClasificar (comparativas 3.9c)', () => {
  beforeEach(() => {
    vi.mocked(listarAvisosFormato).mockReset()
    vi.mocked(cerrarAvisoFormato).mockReset()
    vi.mocked(listarDroguerias).mockReset()
    vi.mocked(listarDroguerias).mockResolvedValue([{ id: 'drog-1', nombre: 'Droguería Uno' } as never])
  })

  it('lista los avisos abiertos con droguería, contador, huellas, claves y fechas', async () => {
    vi.mocked(listarAvisosFormato).mockResolvedValue(avisos)
    renderizar()

    const filas = await screen.findAllByRole('row')
    // header + 2 avisos
    expect(filas).toHaveLength(3)
    const primera = within(filas[1])
    expect(await primera.findByText('Droguería Uno')).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Sesiones' })).toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Documentos' })).toBeNull()
    expect(primera.getByText('4')).toBeInTheDocument()
    expect(primera.getByText('a1b2c3d4e5f6…')).toBeInTheDocument()
    expect(primera.getByTitle(HUELLA_LARGA)).toBeInTheDocument()
    expect(primera.getByText('{"layout":"mixto"}')).toBeInTheDocument()
    expect(primera.getByText(new Date('2026-12-01T13:00:00+00:00').toLocaleDateString('es-AR'))).toBeInTheDocument()
    expect(primera.getByText(new Date('2026-12-05T13:00:00+00:00').toLocaleDateString('es-AR'))).toBeInTheDocument()
    // Without a known name the droguería id is shown.
    const segunda = within(filas[2])
    expect(segunda.getByText('drog-sin-nombre')).toBeInTheDocument()
    expect(segunda.getByText('corta')).toBeInTheDocument()
  })

  it('muestra el estado vacío', async () => {
    vi.mocked(listarAvisosFormato).mockResolvedValue([])
    renderizar()

    expect(await screen.findByText('No hay avisos abiertos.')).toBeInTheDocument()
    expect(screen.queryByRole('table')).toBeNull()
  })

  it('muestra el error de carga', async () => {
    vi.mocked(listarAvisosFormato).mockRejectedValue(new Error('falló'))
    renderizar()

    expect(await screen.findByText('No se pudieron cargar los avisos.')).toBeInTheDocument()
  })

  it('cierra un aviso solo después de confirmar y recarga el listado', async () => {
    vi.mocked(listarAvisosFormato).mockResolvedValueOnce(avisos).mockResolvedValueOnce([avisos[1]])
    vi.mocked(cerrarAvisoFormato).mockResolvedValue({ ...avisos[0], estado: 'cerrado' })
    renderizar()

    const filas = await screen.findAllByRole('row')
    fireEvent.click(within(filas[1]).getByRole('button', { name: 'Cerrar' }))
    expect(cerrarAvisoFormato).not.toHaveBeenCalled()

    const dialogo = within(screen.getByRole('dialog'))
    expect(dialogo.getByText(/¿Cerrar el aviso de 4 sesiones\?/)).toBeInTheDocument()
    fireEvent.click(dialogo.getByRole('button', { name: 'Cerrar aviso' }))

    await waitFor(() => expect(cerrarAvisoFormato).toHaveBeenCalledWith('aviso-1'))
    await waitFor(() => expect(screen.queryByText('Droguería Uno')).toBeNull())
    expect(listarAvisosFormato).toHaveBeenCalledTimes(2)
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('si el cierre falla muestra el mensaje del backend sin esperar la recarga del listado', async () => {
    let resolverRecarga: (valor: AvisoFormato[]) => void = () => {}
    vi.mocked(listarAvisosFormato)
      .mockResolvedValueOnce(avisos)
      .mockReturnValueOnce(new Promise<AvisoFormato[]>((resolve) => (resolverRecarga = resolve)))
    vi.mocked(cerrarAvisoFormato).mockRejectedValue(new Error('Aviso no encontrado'))
    renderizar()

    const filas = await screen.findAllByRole('row')
    fireEvent.click(within(filas[1]).getByRole('button', { name: 'Cerrar' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cerrar aviso' }))

    // The refetch is still pending, yet the error is already shown and the mutation is no longer pending.
    expect(await within(screen.getByRole('dialog')).findByText('Aviso no encontrado')).toBeInTheDocument()
    expect(listarAvisosFormato).toHaveBeenCalledTimes(2)
    expect(within(screen.getByRole('dialog')).queryByText('Cerrando…')).toBeNull()

    resolverRecarga(avisos)
  })

  it('si el cierre falla y la recarga ya no trae el aviso, el diálogo se cierra y no se reenvía el cierre', async () => {
    let resolverRecarga: (valor: AvisoFormato[]) => void = () => {}
    vi.mocked(listarAvisosFormato)
      .mockResolvedValueOnce(avisos)
      .mockReturnValueOnce(new Promise<AvisoFormato[]>((resolve) => (resolverRecarga = resolve)))
    vi.mocked(cerrarAvisoFormato).mockRejectedValue(new Error('Aviso no encontrado'))
    renderizar()

    const filas = await screen.findAllByRole('row')
    fireEvent.click(within(filas[1]).getByRole('button', { name: 'Cerrar' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cerrar aviso' }))
    expect(await within(screen.getByRole('dialog')).findByText('Aviso no encontrado')).toBeInTheDocument()

    // The notice was closed elsewhere or merged: the refetch drops it.
    resolverRecarga([avisos[1]])
    await waitFor(() => expect(screen.queryByText('Droguería Uno')).toBeNull())
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(screen.queryByRole('button', { name: 'Cerrar aviso' })).toBeNull()
    expect(cerrarAvisoFormato).toHaveBeenCalledTimes(1)

    // Opening another notice starts clean: no stale error from the failed close.
    fireEvent.click(within(screen.getAllByRole('row')[1]).getByRole('button', { name: 'Cerrar' }))
    const dialogo = within(screen.getByRole('dialog'))
    expect(dialogo.getByText(/¿Cerrar el aviso de 3 sesiones\?/)).toBeInTheDocument()
    expect(dialogo.queryByText('Aviso no encontrado')).toBeNull()
  })

  it('si el cierre falla y el aviso sigue en el listado, el diálogo queda abierto con el error', async () => {
    vi.mocked(listarAvisosFormato).mockResolvedValue(avisos)
    vi.mocked(cerrarAvisoFormato).mockRejectedValue(new Error('Error del servidor'))
    renderizar()

    const filas = await screen.findAllByRole('row')
    fireEvent.click(within(filas[1]).getByRole('button', { name: 'Cerrar' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cerrar aviso' }))

    expect(await within(screen.getByRole('dialog')).findByText('Error del servidor')).toBeInTheDocument()
    await waitFor(() => expect(listarAvisosFormato).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Cerrar aviso' })).toBeEnabled())
    const dialogo = within(screen.getByRole('dialog'))
    expect(dialogo.getByText('Error del servidor')).toBeInTheDocument()
    expect(dialogo.getByText(/¿Cerrar el aviso de 4 sesiones\?/)).toBeInTheDocument()
  })

  it('si el cierre falla sin un Error muestra el mensaje genérico y cancelar limpia el error', async () => {
    vi.mocked(listarAvisosFormato).mockResolvedValue(avisos)
    vi.mocked(cerrarAvisoFormato).mockRejectedValue('boom')
    renderizar()

    const filas = await screen.findAllByRole('row')
    fireEvent.click(within(filas[2]).getByRole('button', { name: 'Cerrar' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cerrar aviso' }))

    expect(await within(screen.getByRole('dialog')).findByText('No se pudo cerrar el aviso.')).toBeInTheDocument()
    expect(cerrarAvisoFormato).toHaveBeenCalledWith('aviso-2')

    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancelar' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())

    // Reopening shows no stale error: cancel reset the mutation.
    fireEvent.click(within(screen.getAllByRole('row')[2]).getByRole('button', { name: 'Cerrar' }))
    const dialogo = within(screen.getByRole('dialog'))
    expect(dialogo.getByText(/¿Cerrar el aviso de 3 sesiones\?/)).toBeInTheDocument()
    expect(dialogo.queryByText('No se pudo cerrar el aviso.')).toBeNull()
  })

  it('cancelar la confirmación no cierra el aviso', async () => {
    vi.mocked(listarAvisosFormato).mockResolvedValue(avisos)
    renderizar()

    const filas = await screen.findAllByRole('row')
    fireEvent.click(within(filas[1]).getByRole('button', { name: 'Cerrar' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancelar' }))

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(cerrarAvisoFormato).not.toHaveBeenCalled()
  })
})
