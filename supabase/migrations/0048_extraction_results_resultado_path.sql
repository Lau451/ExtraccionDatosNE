-- 0048: extraction_results.resultado_path, el resultado completo de la extracción.
--
-- Ruta a un JSON en disco junto al CSV con todas las ofertas leídas y las advertencias
-- (comparativas-agente-formatos, DEC-3 y tarea 0.7). El CSV sigue siendo lo que lee la
-- validación; el JSON es para medición, validadores y aprendizaje. NULL en las
-- extracciones anteriores y en los tipos de documento que no lo generan. Sin cambios de
-- RLS: las políticas de extraction_results son por fila y ya cubren la columna nueva.

ALTER TABLE extraction_results ADD COLUMN IF NOT EXISTS resultado_path TEXT NULL;

COMMENT ON COLUMN extraction_results.resultado_path IS 'Ruta al JSON en disco (junto al CSV) con el resultado completo: todas las ofertas y las advertencias. NULL si el tipo de documento no lo genera o la extracción es anterior a 0048.';
