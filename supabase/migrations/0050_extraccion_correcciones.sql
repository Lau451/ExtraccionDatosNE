-- 0050: extraccion_correcciones (comparativas-agente-formatos, stage 3a, tasks 4.1-4.2b;
-- odd/tasks/comparativas-etapa-3a-correcciones.md S1-S2).
--
-- One row per validation of a comparativa extraction: the difference between the extracted rows
-- shown (top 3 per renglon) and the rows the user confirmed, classified in code without AI
-- (clases_error). A validation without changes is stored too (sin_cambios = TRUE).
-- Owner: services/presupuestacion/extraccion (design.md:347). The extraction agent and the future
-- learning process only read it; raw corrections never reach an extraction prompt (spec.md:171).
-- formato_id has no foreign key yet: formatos_documento is created in stage 3.

CREATE TABLE IF NOT EXISTS extraccion_correcciones (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  drogueria_id UUID NOT NULL REFERENCES droguerias (id),
  extraction_id UUID NOT NULL REFERENCES extraction_results (id) ON DELETE CASCADE,
  formato_id UUID NULL,
  filas_agregadas JSONB NOT NULL DEFAULT '[]',
  filas_eliminadas JSONB NOT NULL DEFAULT '[]',
  filas_modificadas JSONB NOT NULL DEFAULT '[]', -- [{clave, campo, antes, despues}]
  clases_error TEXT[] NOT NULL DEFAULT '{}', -- computed from the diff, without AI (task 4.2b)
  sin_cambios BOOLEAN NOT NULL,
  procesada BOOLEAN NOT NULL DEFAULT FALSE,
  validado_por UUID NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_ecorr_extraction ON extraccion_correcciones (extraction_id);
CREATE INDEX IF NOT EXISTS idx_ecorr_drogueria
    ON extraccion_correcciones (drogueria_id, created_at DESC);

-- ---------- RLS ----------
-- Read: admins of the same droguería, plus superadmin (user: "Admins de su droguería, en lectura").
-- Write: no INSERT/UPDATE/DELETE policy for authenticated (deny by default); only the backend writes
-- with service_role when an extraction is validated (docs/reglas-globales.md 2.3).
ALTER TABLE extraccion_correcciones ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS ecorr_sel ON extraccion_correcciones;
CREATE POLICY ecorr_sel ON extraccion_correcciones FOR SELECT
  USING ((select get_rol()) IN ('superadmin','admin')
         AND (select mismo_tenant(drogueria_id)));

-- ---------- explicit GRANTs ----------
-- Supabase does not expose new tables to the Data API by itself (precedent: 0015, 0043).
GRANT SELECT, INSERT, UPDATE, DELETE ON extraccion_correcciones TO service_role;
GRANT SELECT ON extraccion_correcciones TO authenticated;

NOTIFY pgrst, 'reload schema';
