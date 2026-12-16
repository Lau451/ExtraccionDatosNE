-- Revert 0054: drop the similarity lookup function.

DROP FUNCTION IF EXISTS public.buscar_formato_similar(UUID, TEXT, extensions.vector, TEXT, DOUBLE PRECISION);

NOTIFY pgrst, 'reload schema';
