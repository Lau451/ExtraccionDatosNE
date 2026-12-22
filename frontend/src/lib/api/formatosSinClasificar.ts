import { presupuestacionFetch } from './presupuestacion'

/** A notice of formatos_sin_clasificar_avisos (comparativas 3.9b/3.9c): a document pattern that keeps falling in
 * `otro`. services/presupuestacion/notificaciones/models.py::AvisoFormatoSinClasificarOut. */
export interface AvisoFormato {
  id: string
  drogueria_id: string
  estado: string
  contador: number
  huellas: string[]
  claves_ejes: string[]
  primera_sesion_at: string
  ultima_sesion_at: string
  created_at: string
  cerrado_at: string | null
  cerrado_por: string | null
}

/** Open notices of every droguería, oldest first (superadmin). */
export function listarAvisosFormato(): Promise<AvisoFormato[]> {
  return presupuestacionFetch<AvisoFormato[]>('/notificaciones/formatos-sin-clasificar')
}

/** Closes an open notice; 404 when it is no longer open. */
export function cerrarAvisoFormato(avisoId: string): Promise<AvisoFormato> {
  return presupuestacionFetch<AvisoFormato>(`/notificaciones/formatos-sin-clasificar/${avisoId}/cerrar`, {
    method: 'PATCH',
  })
}
