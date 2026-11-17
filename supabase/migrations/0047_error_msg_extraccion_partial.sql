-- 0047: extraction_results.error_msg también se usa en status='partial'.
--
-- Una comparativa con bloques que no se pudieron extraer queda en 'partial' (antes
-- se marcaba 'completed' con esos renglones faltantes) y error_msg dice qué partes
-- faltan (comparativas-agente-formatos, tarea 0.4). Solo cambia el comentario.

COMMENT ON COLUMN extraction_results.error_msg IS 'Mensaje legible (español): el error cuando status=''failed'', o las partes que no se pudieron extraer cuando status=''partial''. NULL en cualquier otro estado. Agregada en 0028 (procesamiento asíncrono); uso en partial desde 0047.';
