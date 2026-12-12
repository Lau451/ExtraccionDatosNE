-- Down of 0051: drops the two foreign keys on the existing tables, then the three format memory tables in
-- dependency order (their policies and indexes go with them). processing_sessions.formato_documento_id and
-- extraccion_correcciones.formato_id stay (they belong to 0049 / 0050). The memory's rows are lost. Last, the
-- unique key 0051 added to extraccion_correcciones for the lessons' origin correction.
ALTER TABLE processing_sessions DROP CONSTRAINT IF EXISTS fk_ps_fdoc;
ALTER TABLE extraccion_correcciones DROP CONSTRAINT IF EXISTS fk_ecorr_fdoc;
DROP TABLE IF EXISTS formato_ejemplos;
DROP TABLE IF EXISTS formato_lecciones;
DROP TABLE IF EXISTS formatos_documento;
ALTER TABLE extraccion_correcciones DROP CONSTRAINT IF EXISTS uq_ecorr_id_drog;

NOTIFY pgrst, 'reload schema';
