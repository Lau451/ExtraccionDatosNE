-- Revert 0057: drop registrar_aviso_formato and formatos_sin_clasificar_avisos, and restore ck_notif_tipo without
-- 'formato_sin_clasificar'. If notifications of that type exist, ADD CONSTRAINT fails and the whole down rolls back:
-- nothing is deleted on its own.

DROP FUNCTION IF EXISTS public.registrar_aviso_formato(UUID, TEXT[], TEXT[], UUID[], TIMESTAMPTZ, TIMESTAMPTZ);

DROP TABLE IF EXISTS public.formatos_sin_clasificar_avisos;

ALTER TABLE public.notificaciones DROP CONSTRAINT IF EXISTS ck_notif_tipo;
ALTER TABLE public.notificaciones ADD CONSTRAINT ck_notif_tipo CHECK (tipo IN (
    'oc_creada', 'evento_vencido', 'evento_asignado', 'ia_completada',
    'error_automatizacion', 'comparativa_disponible', 'presupuesto_aprobado',
    'presupuesto_pendiente', 'proceso_por_vencer', 'entrega_atrasada',
    'precio_por_vencer', 'sistema', 'otro', 'pcp_cerrada'
));

NOTIFY pgrst, 'reload schema';
