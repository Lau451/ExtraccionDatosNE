-- 0058: the delivery lease of a formato_sin_clasificar notice is taken with the database clock
-- (comparativas-agente-formatos task 3.9b; odd/tasks/comparativas-3-9b-aviso-formatos.md T5, S7; verifier advisory 3).
--
-- Until now the detector wrote notificando_desde with the time of the Python process and compared it with that same
-- clock, so app instances with different clocks could shift the 10-minute window. tomar_turno_aviso_formato sets
-- and compares notificando_desde with now() of the database: it takes the lease of an open, not yet notified notice
-- when nobody holds it or it is older than p_plazo_segundos, and returns whether it took it. Two concurrent calls:
-- Postgres rechecks the WHERE after the row lock, so only one gets TRUE.
-- SECURITY INVOKER with search_path '' (0054, 0057); EXECUTE only for service_role. Rerunnable; no table change.

CREATE OR REPLACE FUNCTION public.tomar_turno_aviso_formato(
    p_aviso_id        UUID,
    p_plazo_segundos  INTEGER
)
RETURNS BOOLEAN
LANGUAGE sql
VOLATILE
SECURITY INVOKER
SET search_path = ''
AS $$
    WITH tomado AS (
        UPDATE public.formatos_sin_clasificar_avisos AS a
           SET notificando_desde = pg_catalog.now()
         WHERE a.id = p_aviso_id AND a.notificado_at IS NULL
           AND a.estado = 'abierto'
           AND (a.notificando_desde IS NULL OR a.notificando_desde < pg_catalog.now()
                - pg_catalog.make_interval(secs => p_plazo_segundos))
        RETURNING a.id
    )
    SELECT EXISTS (SELECT 1 FROM tomado);
$$;

REVOKE EXECUTE ON FUNCTION public.tomar_turno_aviso_formato(UUID, INTEGER) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.tomar_turno_aviso_formato(UUID, INTEGER) TO service_role;

NOTIFY pgrst, 'reload schema';
