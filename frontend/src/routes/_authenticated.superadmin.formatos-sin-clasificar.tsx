import { createFileRoute } from '@tanstack/react-router'
import { FormatosSinClasificar } from '@/features/formatos-sin-clasificar/FormatosSinClasificar'
import { requireCapacidad } from '@/features/auth/routeGuards'

export const Route = createFileRoute('/_authenticated/superadmin/formatos-sin-clasificar')({
  beforeLoad: requireCapacidad('formatos_sin_clasificar.gestionar'),
  component: FormatosSinClasificar,
})
