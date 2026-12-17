-- 0056: v_formatos_sin_clasificar gives clave_ejes NULL instead of {} when no fitting axis is left
-- (odd/tasks/comparativas-3-9-vista-otro.md T3, S6; verifier advisory A1). A trace with only clase_documento = 'otro'
-- and no other axis gave {}, and task 3.9b, which groups by clave_ejes, would have put unrelated sessions in one
-- pattern; such sessions are grouped by huella only. Same view, columns and grants as 0055 otherwise.
-- Rerunnable (CREATE OR REPLACE keeps the column type jsonb; REVOKE and GRANT are idempotent); no table, no data.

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
    NULLIF(jsonb_strip_nulls(jsonb_build_object(
        'layout', ps.traza -> 'perfil' ->> 'layout',
        'clase_documento', NULLIF(ps.traza ->> 'clase_documento', 'otro'),
        'marca_en', NULLIF(ps.traza ->> 'marca_en', 'otro'),
        'hojas', ps.traza ->> 'hojas'
    )), '{}'::jsonb)                        AS clave_ejes,
    ps.formato_documento_id
FROM public.processing_sessions ps
WHERE ps.traza ->> 'clase_documento' = 'otro'
   OR ps.traza ->> 'marca_en' = 'otro';

COMMENT ON VIEW public.v_formatos_sin_clasificar IS 'Sesiones de extracción con algún eje de la traza en otro (clase_documento o marca_en; un eje NULL no cuenta), una fila por sesión. ejes_en_otro: los ejes que valen otro, en orden fijo. clave_ejes: layout (traza.perfil), clase_documento, marca_en y hojas sin los que valen otro ni los NULL; NULL cuando no queda ningún eje, para no agrupar sesiones sin relación por una clave vacía. La lee solo service_role (detector de la tarea 3.9b, filtra por drogueria_id). Agregada en 0055; clave_ejes NULL en vez de {} desde 0056.';

-- service_role too: a simple view is auto-updatable, so Supabase's default privileges would let it write through it.
REVOKE ALL ON public.v_formatos_sin_clasificar FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.v_formatos_sin_clasificar TO service_role;

NOTIFY pgrst, 'reload schema';
