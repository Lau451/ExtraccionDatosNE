-- 0055: view of the extraction sessions whose document fell in `otro` (comparativas-agente-formatos task 3.9,
-- design.md 3.9 / DEC-10; odd/tasks/comparativas-3-9-vista-otro.md T1, S1-S5).
--
-- One row per processing_sessions row whose traza has clase_documento = 'otro' or marca_en = 'otro' (the only
-- axes with an `otro` value; layout and hojas have none). A null axis is not `otro`, so traces made before tasks
-- 2.5 / 3.0 drop out. Raw view: the grouping rule (90 days, 3 sessions) lives in the detector of task 3.9b, which
-- groups by huella and by clave_ejes (the four axes minus those in otro and minus nulls; equal axes give an equal
-- value) and merges the notices. Layout comes from traza.perfil; the other axes are top-level trace keys.
-- WITH (security_invoker = true) like every view (0008). Only service_role reads it (the detector, filtering by
-- drogueria_id): the trace carries the document profile, so no SELECT for anon or authenticated.
-- Rerunnable (CREATE OR REPLACE; REVOKE and GRANT are idempotent); no table, no data change.

CREATE OR REPLACE VIEW public.v_formatos_sin_clasificar WITH (security_invoker = true) AS
SELECT
    ps.id                                   AS session_id,
    ps.drogueria_id,
    ps.created_at,
    ps.doc_type,
    ps.doc_name,
    ps.traza ->> 'huella'                   AS huella,
    ps.traza -> 'perfil' ->> 'layout'       AS layout,
    ps.traza ->> 'clase_documento'          AS clase_documento,
    ps.traza ->> 'marca_en'                 AS marca_en,
    ps.traza ->> 'hojas'                    AS hojas,
    array_remove(ARRAY[
        CASE WHEN ps.traza ->> 'clase_documento' = 'otro' THEN 'clase_documento' END,
        CASE WHEN ps.traza ->> 'marca_en' = 'otro' THEN 'marca_en' END
    ]::text[], NULL)                        AS ejes_en_otro,
    jsonb_strip_nulls(jsonb_build_object(
        'layout', ps.traza -> 'perfil' ->> 'layout',
        'clase_documento', NULLIF(ps.traza ->> 'clase_documento', 'otro'),
        'marca_en', NULLIF(ps.traza ->> 'marca_en', 'otro'),
        'hojas', ps.traza ->> 'hojas'
    ))                                      AS clave_ejes,
    ps.formato_documento_id
FROM public.processing_sessions ps
WHERE ps.traza ->> 'clase_documento' = 'otro'
   OR ps.traza ->> 'marca_en' = 'otro';

COMMENT ON VIEW public.v_formatos_sin_clasificar IS 'Sesiones de extracción con algún eje de la traza en otro (clase_documento o marca_en; un eje NULL no cuenta), una fila por sesión. ejes_en_otro: los ejes que valen otro, en orden fijo. clave_ejes: layout (traza.perfil), clase_documento, marca_en y hojas sin los que valen otro ni los NULL. La lee solo service_role (detector de la tarea 3.9b, filtra por drogueria_id). Agregada en 0055.';

-- service_role too: a simple view is auto-updatable, so Supabase's default privileges would let it write through it.
REVOKE ALL ON public.v_formatos_sin_clasificar FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.v_formatos_sin_clasificar TO service_role;

NOTIFY pgrst, 'reload schema';
