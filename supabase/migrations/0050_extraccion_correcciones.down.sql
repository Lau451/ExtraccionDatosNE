-- Down of 0050: drops extraccion_correcciones (its policy and indexes go with it).
DROP TABLE IF EXISTS extraccion_correcciones;

NOTIFY pgrst, 'reload schema';
