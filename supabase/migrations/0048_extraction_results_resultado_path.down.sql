-- Down migration para 0048: quita extraction_results.resultado_path.
-- Los JSON en disco no se borran; solo se pierde la referencia desde la fila.

ALTER TABLE extraction_results DROP COLUMN IF EXISTS resultado_path;
