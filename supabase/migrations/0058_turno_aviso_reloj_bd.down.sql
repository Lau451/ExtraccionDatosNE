-- Revert 0058: drop tomar_turno_aviso_formato. The detector then takes the delivery lease with its own fallback
-- (repository.tomar_turno_notificacion: the 0057 conditional UPDATE with the app clock, plus a warning in the log).

DROP FUNCTION IF EXISTS public.tomar_turno_aviso_formato(UUID, INTEGER);

NOTIFY pgrst, 'reload schema';
