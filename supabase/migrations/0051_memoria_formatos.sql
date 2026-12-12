-- 0051: format memory of the comparativas agent: formatos_documento, formato_lecciones, formato_ejemplos
-- (comparativas-agente-formatos task 3.1, design.md section 4, lines 286-353, DEC-1;
-- odd/tasks/comparativas-3-1-memoria-tablas.md T1, S1-S7).
--
-- Owner: extraccion_ia. Every table carries drogueria_id NOT NULL and no row is shared between droguerías
-- (design.md:288). Every reference (cliente, formato, replaced lesson, example's formato) is a composite
-- foreign key with the row's drogueria_id, so a row cannot point to another droguería's row.
-- Without embedding / embedding_modelo: both arrive with task 3.6 (pgvector).
-- formato_lecciones.doc_type: lessons are retrieved by doc_type + validada + retirada_en IS NULL
-- (design.md:162-163). The closed axes keep the code values (comparativas_agente/modelos.py: ClaseDocumento,
-- MarcaEn, Hojas, Layout); tests/extraccion/test_migracion_0051_memoria_formatos.py pins them together.
-- It also adds the foreign keys 0049 and 0050 left pending: processing_sessions.formato_documento_id and
-- extraccion_correcciones.formato_id -> formatos_documento, in the same droguería, ON DELETE SET NULL of the
-- column only (drogueria_id stays). aprobada_por / aprobado_por keep no foreign key (as the design).

CREATE TABLE IF NOT EXISTS formatos_documento (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  drogueria_id UUID NOT NULL REFERENCES droguerias (id),
  doc_type TEXT NOT NULL, -- 'comparativa' (leaves room for other types)
  nombre TEXT NOT NULL,
  huella TEXT NOT NULL,
  clase_documento TEXT NOT NULL, -- axes of design 3.2 (layout lives in perfil)
  marca_en TEXT NOT NULL,
  hojas TEXT NOT NULL,
  perfil JSONB NOT NULL, -- PerfilEstructura without the provider list
  descripcion TEXT NOT NULL, -- the text to embed (task 3.6)
  usos INTEGER NOT NULL DEFAULT 0,
  validadas_sin_cambios INTEGER NOT NULL DEFAULT 0,
  activo BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT uq_fdoc_huella UNIQUE (drogueria_id, doc_type, huella),
  CONSTRAINT uq_fdoc_id_drog UNIQUE (id, drogueria_id),
  CONSTRAINT ck_fdoc_clase CHECK (clase_documento IN ('comparativa', 'acta_adjudicacion', 'listado_pedido', 'presupuestos_sueltos', 'otro')),
  CONSTRAINT ck_fdoc_marca_en CHECK (marca_en IN ('columna_propia', 'celda_del_precio', 'fila_aparte', 'no_informada', 'otro')),
  CONSTRAINT ck_fdoc_hojas CHECK (hojas IN ('una', 'varias_una_valida', 'varias_validas'))
);

-- A lesson's origin correction is tied to the same droguería (user 2026-12-12, verify warning 1): the composite
-- foreign key below needs this unique key (extraccion_correcciones was empty when 0051 was written). Added only when
-- missing: on a rerun fk_flec_origen depends on it and a DROP would fail (review R3-rerun-uq-ecorr).
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uq_ecorr_id_drog'
                 AND conrelid = 'extraccion_correcciones'::regclass) THEN
    ALTER TABLE extraccion_correcciones ADD CONSTRAINT uq_ecorr_id_drog UNIQUE (id, drogueria_id);
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS formato_lecciones (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  drogueria_id UUID NOT NULL REFERENCES droguerias (id),
  doc_type TEXT NOT NULL DEFAULT 'comparativa',
  ambito TEXT NOT NULL CHECK (ambito IN ('cliente', 'formato', 'tipo')),
  cliente_id UUID NULL, -- ámbito cliente
  formato_id UUID NULL, -- ámbito formato
  tipo_ejes JSONB NULL, -- ámbito tipo: {layout, clase_documento, marca_en, hojas}
  instruccion TEXT NOT NULL, -- what is injected into the prompt
  problema TEXT NOT NULL, -- which error it solves
  clase_error TEXT NULL, -- class of the diff it came from (task 4.2b)
  contenido_hash TEXT NOT NULL, -- normalized instruction; avoids duplicates
  version INTEGER NOT NULL DEFAULT 1,
  reemplaza_a UUID NULL,
  estado TEXT NOT NULL DEFAULT 'candidata'
    CHECK (estado IN ('candidata', 'validada', 'rechazada', 'retirada')),
  origen_correccion_id UUID NULL,
  aprobada_por UUID NULL,
  aprobada_at TIMESTAMPTZ NULL,
  vigente_desde TIMESTAMPTZ NULL, -- when approved
  retirada_en TIMESTAMPTZ NULL, -- retired, never deleted
  usos INTEGER NOT NULL DEFAULT 0,
  usos_sin_correccion INTEGER NOT NULL DEFAULT 0,
  usos_con_correccion INTEGER NOT NULL DEFAULT 0,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT ck_flec_ambito CHECK ((ambito = 'cliente' AND cliente_id IS NOT NULL)
    OR (ambito = 'formato' AND formato_id IS NOT NULL)
    OR (ambito = 'tipo' AND tipo_ejes IS NOT NULL)),
  -- Exactly the four axes, each with a value of its list (a JSON null or a non-string never matches).
  CONSTRAINT ck_flec_tipo_ejes CHECK (tipo_ejes IS NULL OR (jsonb_typeof(tipo_ejes) = 'object'
    AND tipo_ejes ?& array['layout', 'clase_documento', 'marca_en', 'hojas']
    AND tipo_ejes - array['layout', 'clase_documento', 'marca_en', 'hojas'] = '{}'::jsonb
    AND COALESCE(tipo_ejes->>'layout', '') IN ('proveedores_en_columnas', 'proveedores_en_filas', 'bloque_por_proveedor', 'mixto')
    AND COALESCE(tipo_ejes->>'clase_documento', '') IN ('comparativa', 'acta_adjudicacion', 'listado_pedido', 'presupuestos_sueltos', 'otro')
    AND COALESCE(tipo_ejes->>'marca_en', '') IN ('columna_propia', 'celda_del_precio', 'fila_aparte', 'no_informada', 'otro')
    AND COALESCE(tipo_ejes->>'hojas', '') IN ('una', 'varias_una_valida', 'varias_validas'))),
  CONSTRAINT uq_flec_contenido UNIQUE (drogueria_id, ambito, contenido_hash, version),
  CONSTRAINT uq_flec_id_drog UNIQUE (id, drogueria_id),
  CONSTRAINT fk_flec_cli FOREIGN KEY (cliente_id, drogueria_id) REFERENCES clientes (id, drogueria_id),
  CONSTRAINT fk_flec_fdoc FOREIGN KEY (formato_id, drogueria_id)
    REFERENCES formatos_documento (id, drogueria_id),
  CONSTRAINT fk_flec_reemplaza FOREIGN KEY (reemplaza_a, drogueria_id)
    REFERENCES formato_lecciones (id, drogueria_id),
  CONSTRAINT fk_flec_origen FOREIGN KEY (origen_correccion_id, drogueria_id)
    REFERENCES extraccion_correcciones (id, drogueria_id) ON DELETE SET NULL (origen_correccion_id)
);

CREATE TABLE IF NOT EXISTS formato_ejemplos (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  drogueria_id UUID NOT NULL REFERENCES droguerias (id),
  formato_id UUID NOT NULL,
  fragmento_entrada TEXT NOT NULL, -- with synthetic values
  salida_esperada JSONB NOT NULL, -- with synthetic values
  version_reglas TEXT NOT NULL, -- PROMPT_BASE and CRITERIOS_OFERTA it was validated with
  aprobado_por UUID NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT fk_fej_fdoc FOREIGN KEY (formato_id, drogueria_id)
    REFERENCES formatos_documento (id, drogueria_id) ON DELETE CASCADE
);

-- Lesson retrieval (design.md:162-163): by tenant, doc_type, scope and state, only not retired.
CREATE INDEX IF NOT EXISTS idx_flec_vigentes ON formato_lecciones
    (drogueria_id, doc_type, ambito, estado) WHERE retirada_en IS NULL;
-- Lessons of a cliente / formato (also serve the foreign keys when a cliente or formato is deleted).
CREATE INDEX IF NOT EXISTS idx_flec_cli ON formato_lecciones (cliente_id) WHERE cliente_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_flec_fdoc ON formato_lecciones (formato_id) WHERE formato_id IS NOT NULL;
-- Deleting a correction (SET NULL) or a lesson (replacement chain) does not scan formato_lecciones.
CREATE INDEX IF NOT EXISTS idx_flec_origen ON formato_lecciones (origen_correccion_id)
    WHERE origen_correccion_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_flec_reemplaza ON formato_lecciones (reemplaza_a) WHERE reemplaza_a IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_fej_fdoc ON formato_ejemplos (formato_id);

-- ---------- foreign keys pending from 0049 / 0050 ----------
-- Both columns are NULL in every row (live check 2026-12-12). SET NULL (column) clears only the format
-- column: drogueria_id is NOT NULL and stays. Dropped first so a rerun is safe.
ALTER TABLE processing_sessions DROP CONSTRAINT IF EXISTS fk_ps_fdoc;
ALTER TABLE processing_sessions ADD CONSTRAINT fk_ps_fdoc FOREIGN KEY (formato_documento_id, drogueria_id)
  REFERENCES formatos_documento (id, drogueria_id) ON DELETE SET NULL (formato_documento_id);
ALTER TABLE extraccion_correcciones DROP CONSTRAINT IF EXISTS fk_ecorr_fdoc;
ALTER TABLE extraccion_correcciones ADD CONSTRAINT fk_ecorr_fdoc FOREIGN KEY (formato_id, drogueria_id)
  REFERENCES formatos_documento (id, drogueria_id) ON DELETE SET NULL (formato_id);

-- ---------- RLS ----------
-- Read: admins of the same droguería, plus superadmin (user 2026-12-12: "Admin y superadmin de su
-- droguería"). Write: no INSERT/UPDATE/DELETE policy for authenticated (deny by default); only the backend
-- writes with service_role (docs/reglas-globales.md 2.3), as 0050.
ALTER TABLE formatos_documento ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS fdoc_sel ON formatos_documento;
CREATE POLICY fdoc_sel ON formatos_documento FOR SELECT
  USING ((select get_rol()) IN ('superadmin','admin')
         AND (select mismo_tenant(drogueria_id)));

ALTER TABLE formato_lecciones ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS flec_sel ON formato_lecciones;
CREATE POLICY flec_sel ON formato_lecciones FOR SELECT
  USING ((select get_rol()) IN ('superadmin','admin')
         AND (select mismo_tenant(drogueria_id)));

ALTER TABLE formato_ejemplos ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS fej_sel ON formato_ejemplos;
CREATE POLICY fej_sel ON formato_ejemplos FOR SELECT
  USING ((select get_rol()) IN ('superadmin','admin')
         AND (select mismo_tenant(drogueria_id)));

-- ---------- explicit GRANTs ----------
-- Supabase does not expose new tables to the Data API by itself (precedent: 0015, 0043, 0050).
GRANT SELECT, INSERT, UPDATE, DELETE ON formatos_documento TO service_role;
GRANT SELECT ON formatos_documento TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON formato_lecciones TO service_role;
GRANT SELECT ON formato_lecciones TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON formato_ejemplos TO service_role;
GRANT SELECT ON formato_ejemplos TO authenticated;

NOTIFY pgrst, 'reload schema';
