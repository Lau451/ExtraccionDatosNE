-- Down migration para 0047: vuelve al comentario de 0028.

COMMENT ON COLUMN extraction_results.error_msg IS
  'Mensaje de error legible (espanol) cuando status=''failed''. NULL en cualquier otro estado. Agregada en 0028 (procesamiento asincrono).';
