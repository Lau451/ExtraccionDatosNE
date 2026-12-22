import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('./presupuestacion', () => ({ presupuestacionFetch: vi.fn() }))

import { presupuestacionFetch } from './presupuestacion'
import { cerrarAvisoFormato, listarAvisosFormato } from './formatosSinClasificar'

describe('formatosSinClasificar (comparativas 3.9c)', () => {
  beforeEach(() => {
    vi.mocked(presupuestacionFetch).mockReset()
  })

  it('lista los avisos abiertos con GET', async () => {
    vi.mocked(presupuestacionFetch).mockResolvedValue([])
    await expect(listarAvisosFormato()).resolves.toEqual([])
    expect(presupuestacionFetch).toHaveBeenCalledWith('/notificaciones/formatos-sin-clasificar')
  })

  it('cierra un aviso con PATCH', async () => {
    vi.mocked(presupuestacionFetch).mockResolvedValue({ id: 'a-1', estado: 'cerrado' })
    await expect(cerrarAvisoFormato('a-1')).resolves.toEqual({ id: 'a-1', estado: 'cerrado' })
    expect(presupuestacionFetch).toHaveBeenCalledWith('/notificaciones/formatos-sin-clasificar/a-1/cerrar', {
      method: 'PATCH',
    })
  })
})
