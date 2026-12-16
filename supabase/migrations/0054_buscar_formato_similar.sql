-- 0054: similarity lookup of formatos_documento (comparativas-agente-formatos task 3.7, spec.md:168-169,
-- design.md:157-158; odd/tasks/comparativas-3-7-similitud.md T1, S1, S2, S6).
--
-- Returns the most similar active format of one droguería and doc_type whose embedding comes from the given model
-- (the spaces of two models are incompatible, design.md:304), only when its cosine similarity (1 - distance) is at
-- or above p_umbral; below it the result is empty. PostgREST cannot order a table query by <=>, hence a function.
-- SECURITY INVOKER with search_path '' (every name schema-qualified; <=> lives in schema extensions, task 3.6):
-- the extraction service calls it with service_role, which bypasses RLS, so the droguería filter is a parameter
-- and EXECUTE is revoked from PUBLIC, anon and authenticated (same as hash_plan_oc, 0033).
-- Rerunnable (CREATE OR REPLACE); no table, no data change.

CREATE OR REPLACE FUNCTION public.buscar_formato_similar(
    p_drogueria_id     UUID,
    p_doc_type         TEXT,
    p_embedding        extensions.vector,
    p_embedding_modelo TEXT,
    p_umbral           DOUBLE PRECISION
)
RETURNS TABLE (id UUID, similitud DOUBLE PRECISION)
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = ''
-- Exact search over the droguería's own formats: the MATERIALIZED CTE filters first, so the HNSW index of 0053
-- is not used here. An index scan would take its first ef_search neighbours of every droguería and filter them
-- afterwards, so other droguerías' formats could hide this one's; hnsw.iterative_scan would fix that, but a
-- function SET clause for it needs a superuser on Supabase (error 42501 applying the first 0054).
AS $$
    WITH candidatos AS MATERIALIZED (
        SELECT f.id, f.embedding OPERATOR(extensions.<=>) p_embedding AS distancia
          FROM public.formatos_documento f
         WHERE f.drogueria_id = p_drogueria_id
           AND f.doc_type = p_doc_type
           AND f.activo
           AND f.embedding IS NOT NULL
           AND f.embedding_modelo = p_embedding_modelo
    )
    SELECT c.id, 1 - c.distancia AS similitud
      FROM candidatos c
     WHERE c.distancia <= 1 - p_umbral
     ORDER BY c.distancia, c.id
     LIMIT 1;
$$;

REVOKE EXECUTE ON FUNCTION public.buscar_formato_similar(UUID, TEXT, extensions.vector, TEXT, DOUBLE PRECISION) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION public.buscar_formato_similar(UUID, TEXT, extensions.vector, TEXT, DOUBLE PRECISION) FROM anon;
REVOKE EXECUTE ON FUNCTION public.buscar_formato_similar(UUID, TEXT, extensions.vector, TEXT, DOUBLE PRECISION) FROM authenticated;
GRANT  EXECUTE ON FUNCTION public.buscar_formato_similar(UUID, TEXT, extensions.vector, TEXT, DOUBLE PRECISION) TO service_role;

NOTIFY pgrst, 'reload schema';
