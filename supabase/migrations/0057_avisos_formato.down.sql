-- Revert 0057: restore ck_notif_tipo without 'formato_sin_clasificar', then drop sesiones_sin_aviso,
-- registrar_aviso_formato and formatos_sin_clasificar_avisos (its notices go with it). The CHECK goes first (review
-- R4-001): it fails while notifications of that type exist, and nothing has been dropped yet. Run the file as one
-- transaction (the Supabase SQL editor does): under autocommit (psql -f without --single-transaction) the DROP
-- CONSTRAINT would already be committed when the ADD fails, leaving notificaciones without its type check.
-- No notification row is deleted on its own.

ALTER TABLE public.notificaciones DROP CONSTRAINT IF EXISTS ck_notif_tipo;
ALTER TABLE public.notificaciones ADD CONSTRAINT ck_notif_tipo CHECK (tipo IN (
    'oc_creada', 'evento_vencido', 'evento_asignado', 'ia_completada',
    'error_automatizacion', 'comparativa_disponible', 'presupuesto_aprobado',
    'presupuesto_pendiente', 'proceso_por_vencer', 'entrega_atrasada',
    'precio_por_vencer', 'sistema', 'otro', 'pcp_cerrada'
));

DROP FUNCTION IF EXISTS public.sesiones_sin_aviso(UUID, TIMESTAMPTZ);

DROP FUNCTION IF EXISTS public.registrar_aviso_formato(UUID, TEXT[], TEXT[], UUID[], TIMESTAMPTZ, TIMESTAMPTZ, INTEGER);

DROP TABLE IF EXISTS public.formatos_sin_clasificar_avisos;

NOTIFY pgrst, 'reload schema';
