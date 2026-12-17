-- Revert 0056: restore the 0055 view (clave_ejes {} when no fitting axis is left), its comment and grants.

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
