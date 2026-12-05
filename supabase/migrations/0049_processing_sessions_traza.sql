-- 0049: processing_sessions.traza y processing_sessions.formato_documento_id.
--
-- comparativas-agente-formatos, tarea 2.4 (design.md sección 4). Solo agrega columnas
-- NULL: las sesiones existentes quedan sin traza.
--
-- traza: la traza de la extracción con el agente de comparativas (versión del prompt base,
-- capas, problemas por bloque, rondas de reproceso con su decisión, precios perdidos por el
-- parser, adjudicaciones). La escribe la tarea 2.5; las sesiones del flujo anterior quedan
-- en NULL. Tamaño medido sobre el set de referencia: 0,4 a 27 KB por documento.
--
-- formato_documento_id: el formato de documento reconocido (etapa 3). Sin clave foránea
-- todavía porque formatos_documento se crea en la etapa 3; esa migración la agrega. Es
-- distinto de formato_usado_id, que apunta a cliente_formato_documentos.
--
-- Sin cambios de RLS: las políticas de processing_sessions son por fila y cubren las
-- columnas nuevas. Ojo: el job de 0003 (pg_cron) borra sesiones terminadas con más de 7
-- días; hoy pg_cron no está instalado, pero si se activa la traza se pierde con la sesión.

ALTER TABLE processing_sessions ADD COLUMN IF NOT EXISTS traza JSONB NULL;
ALTER TABLE processing_sessions ADD COLUMN IF NOT EXISTS formato_documento_id UUID NULL;

COMMENT ON COLUMN processing_sessions.traza IS 'Traza de la extracción con el agente de comparativas (prompt, capas, problemas por bloque, rondas de reproceso y su decisión). NULL en sesiones del flujo anterior o previas a 0049.';
COMMENT ON COLUMN processing_sessions.formato_documento_id IS 'Formato de documento reconocido (formatos_documento, etapa 3 de comparativas-agente-formatos). Sin clave foránea hasta que exista esa tabla. NULL si no se reconoció ninguno.';
