-- Down migration para 0049: quita processing_sessions.traza y formato_documento_id.
-- Se pierden las trazas guardadas en las sesiones.

ALTER TABLE processing_sessions DROP COLUMN IF EXISTS traza;
ALTER TABLE processing_sessions DROP COLUMN IF EXISTS formato_documento_id;
