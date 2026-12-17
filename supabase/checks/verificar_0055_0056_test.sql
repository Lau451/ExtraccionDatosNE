-- Verificación de 0055 y 0056 en el proyecto de TEST (grnamollopxdlstcpxhc). Pegar entero en el SQL editor.
-- Todo corre en una transacción: si un paso falla, RAISE EXCEPTION dice cuál y no queda nada cambiado.
-- Al terminar bien, queda aplicada la 0056.

-- 1. 0055 otra vez (reaplicable)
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

REVOKE ALL ON public.v_formatos_sin_clasificar FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.v_formatos_sin_clasificar TO service_role;

NOTIFY pgrst, 'reload schema';
DO $$ BEGIN IF NOT (to_regclass('public.v_formatos_sin_clasificar') IS NOT NULL AND NOT pg_get_viewdef('public.v_formatos_sin_clasificar'::regclass) LIKE '%''{}''::jsonb%' AND NOT has_table_privilege('anon', 'public.v_formatos_sin_clasificar', 'SELECT') AND NOT has_table_privilege('authenticated', 'public.v_formatos_sin_clasificar', 'SELECT')
  AND has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'SELECT') AND NOT has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'INSERT')
  AND NOT has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'UPDATE') AND NOT has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'DELETE')) THEN RAISE EXCEPTION 'paso 1: 0055 reaplicada no quedó igual'; END IF; END $$;

-- 2. down de 0055
DROP VIEW IF EXISTS public.v_formatos_sin_clasificar;

NOTIFY pgrst, 'reload schema';
DO $$ BEGIN IF NOT (to_regclass('public.v_formatos_sin_clasificar') IS NULL) THEN RAISE EXCEPTION 'paso 2: la down de 0055 no borró la vista'; END IF; END $$;

-- 3. 0055 de nuevo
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

REVOKE ALL ON public.v_formatos_sin_clasificar FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.v_formatos_sin_clasificar TO service_role;

NOTIFY pgrst, 'reload schema';
DO $$ BEGIN IF NOT (to_regclass('public.v_formatos_sin_clasificar') IS NOT NULL AND NOT pg_get_viewdef('public.v_formatos_sin_clasificar'::regclass) LIKE '%''{}''::jsonb%' AND NOT has_table_privilege('anon', 'public.v_formatos_sin_clasificar', 'SELECT') AND NOT has_table_privilege('authenticated', 'public.v_formatos_sin_clasificar', 'SELECT')
  AND has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'SELECT') AND NOT has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'INSERT')
  AND NOT has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'UPDATE') AND NOT has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'DELETE')) THEN RAISE EXCEPTION 'paso 3: 0055 después de la down no quedó igual'; END IF; END $$;

-- 4. 0056 dos veces (reaplicable)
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

REVOKE ALL ON public.v_formatos_sin_clasificar FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.v_formatos_sin_clasificar TO service_role;

NOTIFY pgrst, 'reload schema';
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

REVOKE ALL ON public.v_formatos_sin_clasificar FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.v_formatos_sin_clasificar TO service_role;

NOTIFY pgrst, 'reload schema';
DO $$ BEGIN IF NOT (pg_get_viewdef('public.v_formatos_sin_clasificar'::regclass) LIKE '%''{}''::jsonb%' AND NOT has_table_privilege('anon', 'public.v_formatos_sin_clasificar', 'SELECT') AND NOT has_table_privilege('authenticated', 'public.v_formatos_sin_clasificar', 'SELECT')
  AND has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'SELECT') AND NOT has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'INSERT')
  AND NOT has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'UPDATE') AND NOT has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'DELETE')) THEN RAISE EXCEPTION 'paso 4: 0056 no cambió clave_ejes o tocó permisos'; END IF; END $$;

-- 5. down de 0056 (vuelve a 0055)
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

REVOKE ALL ON public.v_formatos_sin_clasificar FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.v_formatos_sin_clasificar TO service_role;

NOTIFY pgrst, 'reload schema';
DO $$ BEGIN IF NOT (NOT pg_get_viewdef('public.v_formatos_sin_clasificar'::regclass) LIKE '%''{}''::jsonb%' AND NOT has_table_privilege('anon', 'public.v_formatos_sin_clasificar', 'SELECT') AND NOT has_table_privilege('authenticated', 'public.v_formatos_sin_clasificar', 'SELECT')
  AND has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'SELECT') AND NOT has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'INSERT')
  AND NOT has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'UPDATE') AND NOT has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'DELETE')) THEN RAISE EXCEPTION 'paso 5: la down de 0056 no restauró 0055'; END IF; END $$;

-- 6. 0056 final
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

REVOKE ALL ON public.v_formatos_sin_clasificar FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.v_formatos_sin_clasificar TO service_role;

NOTIFY pgrst, 'reload schema';
DO $$ BEGIN IF NOT (pg_get_viewdef('public.v_formatos_sin_clasificar'::regclass) LIKE '%''{}''::jsonb%' AND NOT has_table_privilege('anon', 'public.v_formatos_sin_clasificar', 'SELECT') AND NOT has_table_privilege('authenticated', 'public.v_formatos_sin_clasificar', 'SELECT')
  AND has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'SELECT') AND NOT has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'INSERT')
  AND NOT has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'UPDATE') AND NOT has_table_privilege('service_role', 'public.v_formatos_sin_clasificar', 'DELETE')) THEN RAISE EXCEPTION 'paso 6: 0056 final no quedó aplicada'; END IF; END $$;

SELECT 'OK: 0055 y 0056 reaplicables, downs correctas, 0056 aplicada' AS resultado;
