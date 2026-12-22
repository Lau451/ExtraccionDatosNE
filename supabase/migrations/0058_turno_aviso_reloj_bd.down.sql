-- Revert 0058: drop tomar_turno_aviso_formato (the detector of that version takes the lease with the app clock).

DROP FUNCTION IF EXISTS public.tomar_turno_aviso_formato(UUID, INTEGER);

NOTIFY pgrst, 'reload schema';
