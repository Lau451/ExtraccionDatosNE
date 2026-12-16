-- Revert 0055: drop the view of the sessions whose document fell in `otro`.

DROP VIEW IF EXISTS public.v_formatos_sin_clasificar;

NOTIFY pgrst, 'reload schema';
