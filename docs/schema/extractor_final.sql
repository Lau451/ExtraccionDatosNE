-- =============================================================================
-- EXTRACTOR IA — DDL v15
-- =============================================================================
-- Cambios de la revisión completa:
--   - procesos_comerciales reemplaza a licitaciones, con clase:
--       cotizacion  → entrega inmediata, sin seguimiento, el motor VALIDA stock
--       licitacion  → con seguimiento completo, el motor NO valida stock
--   - Separación extracción/negocio: extraction_results guarda lo documental
--     (archivo, sha256, status). Las tablas de negocio (comparativas, OC) se
--     crean recién al validar la extracción y solo llevan datos de negocio.
--   - droguerias: + provincia, codigo_postal
--   - clientes: + ciudad, provincia, codigo_postal, plazo_pago_dias,
--     condiciones_pago. Tabla nueva cliente_contactos (múltiples contactos).
--   - Migración 0008 (terceros-modelo): clientes/proveedores pasan a ser
--     tablas de ROL angostas; la identidad se muda a terceros (nueva),
--     compartida con la clave primaria de ambas. cliente_contactos se
--     reemplaza por terceros_contactos. Ver CAPA 1B — TERCEROS más abajo.
--   - categorias: tabla normalizada (medicamentos, descartables, etc.)
--     usada por productos, reglas_pricing y procesos.
--   - productos: campos de medicamento opcionales (descartables no los usan)
--   - items_proceso (ex items_licitacion): sin unidad_medida
--   - oc_items: + producto_id (trazabilidad producto→entrega)
--   - compras_proveedor: NUEVA — a quién le compraste realmente al ganar
--   - Todo en pesos (sin multi-moneda)
--   - Se mantienen: historial de costos con vigencia, multi-depósito,
--     precios_proveedor con mantenimiento, versionado de comparativas y OC,
--     adjudicacion_estimada vs adjudicada, CRM, formato para prompt
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "vector" WITH SCHEMA extensions;   -- 0053, embedding de formatos_documento


-- =============================================================================
-- CAPA 1 — IDENTIDAD Y CRM
-- =============================================================================

CREATE TABLE droguerias (
    id                  UUID            NOT NULL DEFAULT gen_random_uuid(),
    nombre              TEXT            NOT NULL,
    razon_social        TEXT            NOT NULL,
    cuit                TEXT            NOT NULL,
    ciudad              TEXT            NOT NULL,
    provincia           TEXT            NOT NULL,
    codigo_postal       TEXT            NULL,
    contacto_email      TEXT            NOT NULL,
    contacto_telefono   TEXT            NOT NULL,
    activa              BOOLEAN         NOT NULL DEFAULT TRUE,
    plan_id             UUID            NULL,
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_droguerias_cuit UNIQUE (cuit)
);

-- Migración 0007 (supabase/migrations/). Solo estructura: sin lógica de
-- facturación ni enforcement de límites todavía.
CREATE TABLE planes (
    id                    UUID            NOT NULL DEFAULT gen_random_uuid(),
    nombre                TEXT            NOT NULL,
    max_usuarios          INT             NULL,
    max_documentos_mes    INT             NULL,
    almacenamiento_mb     INT             NULL,
    funcionalidades       JSONB           NOT NULL DEFAULT '{}'::jsonb,
    activo                BOOLEAN         NOT NULL DEFAULT TRUE,
    created_at            TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at            TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id)
);

-- =============================================================================
-- CAPA 1B — TERCEROS (migración 0008, supabase/migrations/)
-- Identidad única de cliente/proveedor. Ver
-- openspec/changes/terceros-modelo/design.md (D1-D6) para las decisiones.
-- =============================================================================

CREATE TABLE sectores_contacto (
    id              UUID        NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id    UUID        NOT NULL,
    nombre          TEXT        NOT NULL,
    descripcion     TEXT        NULL,
    activo          BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (id),
    CONSTRAINT uq_sec_id_drog  UNIQUE (id, drogueria_id),
    CONSTRAINT uq_sec_nombre   UNIQUE (drogueria_id, nombre),
    CONSTRAINT fk_sec_drog     FOREIGN KEY (drogueria_id) REFERENCES droguerias (id)
);

CREATE TABLE condiciones_pago (
    id              UUID        NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id    UUID        NOT NULL,
    nombre          TEXT        NOT NULL,
    plazos_dias     SMALLINT[]  NOT NULL DEFAULT '{}'::smallint[],
    descripcion     TEXT        NULL,
    activo          BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (id),
    CONSTRAINT uq_cp_id_drog   UNIQUE (id, drogueria_id),
    CONSTRAINT uq_cp_nombre    UNIQUE (drogueria_id, nombre),
    CONSTRAINT ck_cp_plazos    CHECK (0 <= ALL (plazos_dias)),
    CONSTRAINT fk_cp_drog      FOREIGN KEY (drogueria_id) REFERENCES droguerias (id)
);
COMMENT ON COLUMN condiciones_pago.plazos_dias IS 'Reemplaza plazo_pago_dias (INTEGER) de clientes/proveedores: {30,60,90}.';

CREATE TABLE formas_pago (
    id              UUID        NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id    UUID        NOT NULL,
    nombre          TEXT        NOT NULL,
    tipo            TEXT        NOT NULL DEFAULT 'otro',
    descripcion     TEXT        NULL,
    activo          BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (id),
    CONSTRAINT uq_fp_id_drog   UNIQUE (id, drogueria_id),
    CONSTRAINT uq_fp_nombre    UNIQUE (drogueria_id, nombre),
    CONSTRAINT ck_fp_tipo      CHECK (tipo IN ('transferencia','cheque','echeq','efectivo','deposito','otro')),
    CONSTRAINT fk_fp_drog      FOREIGN KEY (drogueria_id) REFERENCES droguerias (id)
);

CREATE TABLE terceros (
    id              UUID        NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id    UUID        NOT NULL,
    codigo_interno  TEXT        NULL,
    razon_social    TEXT        NOT NULL,
    nombre_fantasia TEXT        NULL,
    cuit            TEXT        NULL,
    email           TEXT        NULL,
    telefono        TEXT        NULL,
    sitio_web       TEXT        NULL,
    notas           TEXT        NULL,
    activo          BOOLEAN     NOT NULL DEFAULT TRUE,
    created_by      UUID        NULL,
    updated_by      UUID        NULL,
    deleted_at      TIMESTAMPTZ NULL,
    deleted_by      UUID        NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (id),
    CONSTRAINT uq_terceros_id_drog UNIQUE (id, drogueria_id),
    CONSTRAINT uq_terceros_codigo  UNIQUE (drogueria_id, codigo_interno),
    CONSTRAINT ck_terceros_cuit    CHECK (cuit IS NULL OR cuit ~ '^[0-9]{11}$'),
    CONSTRAINT fk_terceros_drog      FOREIGN KEY (drogueria_id) REFERENCES droguerias (id),
    CONSTRAINT fk_terceros_createdby FOREIGN KEY (created_by) REFERENCES usuarios (id),
    CONSTRAINT fk_terceros_updatedby FOREIGN KEY (updated_by) REFERENCES usuarios (id),
    CONSTRAINT fk_terceros_deletedby FOREIGN KEY (deleted_by) REFERENCES usuarios (id)
);
CREATE UNIQUE INDEX uq_terceros_cuit ON terceros (drogueria_id, cuit) WHERE cuit IS NOT NULL AND deleted_at IS NULL;
CREATE INDEX idx_terceros_drog_activo ON terceros (drogueria_id) WHERE activo AND deleted_at IS NULL;

CREATE TABLE terceros_legacy_map (
    id              UUID        NOT NULL DEFAULT gen_random_uuid(),
    tercero_id      UUID        NOT NULL,
    drogueria_id    UUID        NOT NULL,
    sistema_origen  TEXT        NOT NULL DEFAULT 'legacy',
    entidad_legacy  TEXT        NOT NULL,
    codigo_legacy   TEXT        NOT NULL,
    datos_legacy    JSONB       NULL,
    importado_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (id),
    CONSTRAINT uq_tlm_id_drog  UNIQUE (id, drogueria_id),
    CONSTRAINT uq_tlm_codigo   UNIQUE (drogueria_id, sistema_origen, entidad_legacy, codigo_legacy),
    CONSTRAINT ck_tlm_entidad  CHECK (entidad_legacy IN ('cliente','proveedor')),
    CONSTRAINT fk_tlm_tercero  FOREIGN KEY (tercero_id, drogueria_id) REFERENCES terceros (id, drogueria_id) ON DELETE CASCADE,
    CONSTRAINT fk_tlm_drog     FOREIGN KEY (drogueria_id) REFERENCES droguerias (id)
);

CREATE TABLE tercero_direcciones (
    id              UUID        NOT NULL DEFAULT gen_random_uuid(),
    tercero_id      UUID        NOT NULL,
    drogueria_id    UUID        NOT NULL,
    etiqueta        TEXT        NULL,
    calle           TEXT        NOT NULL,
    numero          TEXT        NULL,
    piso_depto      TEXT        NULL,
    ciudad          TEXT        NULL,
    provincia       TEXT        NULL,
    codigo_postal   TEXT        NULL,
    pais            TEXT        NOT NULL DEFAULT 'AR',
    observaciones   TEXT        NULL,
    activo          BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (id),
    CONSTRAINT uq_tdir_id_drog    UNIQUE (id, drogueria_id),
    CONSTRAINT uq_tdir_id_tercero UNIQUE (id, tercero_id),
    CONSTRAINT fk_tdir_tercero    FOREIGN KEY (tercero_id, drogueria_id) REFERENCES terceros (id, drogueria_id) ON DELETE CASCADE,
    CONSTRAINT fk_tdir_drog       FOREIGN KEY (drogueria_id) REFERENCES droguerias (id)
);
CREATE INDEX idx_tdir_tercero ON tercero_direcciones (tercero_id) WHERE activo;

CREATE TABLE direccion_usos (
    id              UUID        NOT NULL DEFAULT gen_random_uuid(),
    direccion_id    UUID        NOT NULL,
    tercero_id      UUID        NOT NULL,
    drogueria_id    UUID        NOT NULL,
    uso             TEXT        NOT NULL,
    es_principal    BOOLEAN     NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (id),
    CONSTRAINT uq_du_id_drog      UNIQUE (id, drogueria_id),
    CONSTRAINT uq_du_dir_uso      UNIQUE (direccion_id, uso),
    CONSTRAINT ck_du_uso          CHECK (uso IN ('facturacion','entrega','documentacion','otra')),
    CONSTRAINT fk_du_dir_drog     FOREIGN KEY (direccion_id, drogueria_id) REFERENCES tercero_direcciones (id, drogueria_id) ON DELETE CASCADE,
    CONSTRAINT fk_du_dir_tercero  FOREIGN KEY (direccion_id, tercero_id) REFERENCES tercero_direcciones (id, tercero_id) ON DELETE CASCADE,
    CONSTRAINT fk_du_drog         FOREIGN KEY (drogueria_id) REFERENCES droguerias (id)
);
CREATE UNIQUE INDEX uq_du_principal ON direccion_usos (tercero_id, uso) WHERE es_principal;
CREATE INDEX idx_du_uso ON direccion_usos (tercero_id, uso);

CREATE TABLE terceros_contactos (
    id              UUID        NOT NULL DEFAULT gen_random_uuid(),
    tercero_id      UUID        NOT NULL,
    drogueria_id    UUID        NOT NULL,
    nombre          TEXT        NOT NULL,
    apellido        TEXT        NULL,
    sector_id       UUID        NULL,
    cargo           TEXT        NULL,
    email           TEXT        NULL,
    telefono        TEXT        NULL,
    celular         TEXT        NULL,
    es_principal    BOOLEAN     NOT NULL DEFAULT FALSE,
    notas           TEXT        NULL,
    activo          BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (id),
    CONSTRAINT uq_tc_id_drog   UNIQUE (id, drogueria_id),
    CONSTRAINT fk_tc_tercero   FOREIGN KEY (tercero_id, drogueria_id) REFERENCES terceros (id, drogueria_id) ON DELETE CASCADE,
    CONSTRAINT fk_tc_sector    FOREIGN KEY (sector_id, drogueria_id) REFERENCES sectores_contacto (id, drogueria_id),
    CONSTRAINT fk_tc_drog      FOREIGN KEY (drogueria_id) REFERENCES droguerias (id)
);
CREATE UNIQUE INDEX uq_tc_principal ON terceros_contactos (tercero_id) WHERE es_principal AND activo;
CREATE INDEX idx_tc_tercero ON terceros_contactos (tercero_id) WHERE activo;

-- Migración 0008 (supabase/migrations/): clientes pasa a ser tabla de ROL.
-- La identidad (nombre → razon_social, direccion, ciudad, provincia,
-- codigo_postal, codigo_interno) y los contactos se mudan a terceros/
-- terceros_contactos; plazo_pago_dias/condiciones_pago (texto libre) se
-- reemplazan por FKs a condiciones_pago/formas_pago. Ver
-- openspec/changes/terceros-modelo/design.md sección "Interfaces / Contracts".
CREATE TABLE clientes (
    id                  UUID            NOT NULL,
    drogueria_id        UUID            NOT NULL,
    tipo                TEXT            NOT NULL,
    condicion_pago_id   UUID            NULL,
    forma_pago_id       UUID            NULL,
    activo              BOOLEAN         NOT NULL DEFAULT TRUE,
    created_by          UUID            NULL,
    updated_by          UUID            NULL,
    deleted_at          TIMESTAMPTZ     NULL,
    deleted_by          UUID            NULL,
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_cli_id_drog UNIQUE (id, drogueria_id),
    CONSTRAINT ck_clientes_tipo
        CHECK (tipo IN ('hospital', 'obra_social', 'municipio', 'provincia', 'nacional', 'otro')),
    CONSTRAINT fk_cli_tercero   FOREIGN KEY (id, drogueria_id) REFERENCES terceros (id, drogueria_id) ON DELETE CASCADE,
    CONSTRAINT fk_cli_condpago  FOREIGN KEY (condicion_pago_id, drogueria_id) REFERENCES condiciones_pago (id, drogueria_id),
    CONSTRAINT fk_cli_formapago FOREIGN KEY (forma_pago_id, drogueria_id) REFERENCES formas_pago (id, drogueria_id)
);

-- cliente_contactos fue reemplazada por terceros_contactos (0008); ver
-- sección "CAPA — TERCEROS" más abajo.

-- CRM: bitácora de notas. Se acumulan, no se editan.
CREATE TABLE cliente_observaciones (
    id                  UUID            NOT NULL DEFAULT gen_random_uuid(),
    cliente_id          UUID            NOT NULL,
    drogueria_id        UUID            NOT NULL,
    categoria           TEXT            NOT NULL DEFAULT 'general',
    observacion         TEXT            NOT NULL,
    creado_por          UUID            NULL,
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT ck_cobs_categoria
        CHECK (categoria IN ('general', 'pago', 'contacto', 'logistica', 'historial', 'alerta', 'otro'))
);

-- Perfil de formato por cliente y tipo de documento (se inyecta al prompt del LLM)
CREATE TABLE cliente_formato_documentos (
    id                      UUID            NOT NULL DEFAULT gen_random_uuid(),
    cliente_id              UUID            NOT NULL,
    drogueria_id            UUID            NOT NULL,
    doc_type                TEXT            NOT NULL,
    descripcion_estructura  TEXT            NULL,
    instrucciones_prompt    TEXT            NULL,
    archivo_ejemplo_path    TEXT            NULL,
    archivo_ejemplo_nombre  TEXT            NULL,
    activo                  BOOLEAN         NOT NULL DEFAULT TRUE,
    actualizado_por         UUID            NULL,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_cliente_formato UNIQUE (cliente_id, doc_type),
    CONSTRAINT ck_cfmt_doc_type
        CHECK (doc_type IN ('comparativa', 'licitacion', 'cotizacion', 'orden_compra'))
);

-- Proveedores: competidores en comparativas y/o proveedores de compra
-- Migración 0008: proveedores pasa a ser tabla de ROL. La identidad
-- (codigo_interno, razon_social, nombre_comercial → nombre_fantasia, cuit) se
-- muda a terceros; plazo_pago_dias/condiciones_pago se reemplazan por FKs.
CREATE TABLE proveedores (
    id                  UUID            NOT NULL,
    drogueria_id        UUID            NOT NULL,
    tipo                TEXT            NOT NULL DEFAULT 'otro',
    es_competidor       BOOLEAN         NOT NULL DEFAULT TRUE,
    es_proveedor_compra BOOLEAN         NOT NULL DEFAULT FALSE,
    condicion_pago_id   UUID            NULL,
    forma_pago_id       UUID            NULL,
    activo              BOOLEAN         NOT NULL DEFAULT TRUE,
    created_by          UUID            NULL,
    updated_by          UUID            NULL,
    deleted_at          TIMESTAMPTZ     NULL,
    deleted_by          UUID            NULL,
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_prov_id_drog UNIQUE (id, drogueria_id),
    CONSTRAINT ck_prov_tipo
        CHECK (tipo IN ('laboratorio', 'drogueria', 'distribuidor', 'cooperativa', 'otro')),
    CONSTRAINT fk_prov_tercero   FOREIGN KEY (id, drogueria_id) REFERENCES terceros (id, drogueria_id) ON DELETE CASCADE,
    CONSTRAINT fk_prov_condpago  FOREIGN KEY (condicion_pago_id, drogueria_id) REFERENCES condiciones_pago (id, drogueria_id),
    CONSTRAINT fk_prov_formapago FOREIGN KEY (forma_pago_id, drogueria_id) REFERENCES formas_pago (id, drogueria_id)
);


-- =============================================================================
-- CAPA 2 — CATÁLOGO
-- =============================================================================

-- Categorías normalizadas: medicamentos, descartables, soluciones, pañales…
-- Usadas por productos, reglas_pricing y procesos_comerciales.
CREATE TABLE categorias (
    id              UUID            NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id    UUID            NOT NULL,
    nombre          TEXT            NOT NULL,
    descripcion     TEXT            NULL,
    activa          BOOLEAN         NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_categorias UNIQUE (drogueria_id, nombre)
);

COMMENT ON TABLE categorias IS 'Rubros normalizados (medicamentos, descartables, soluciones, pañales, fórmulas…). Evita texto libre inconsistente en productos, reglas y procesos.';

-- Catálogo de productos. Los campos de medicamento son opcionales:
-- un descartable (jeringa, guantes) simplemente no los completa.
CREATE TABLE productos (
    id                  UUID            NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id        UUID            NOT NULL,
    codigo_interno      TEXT            NOT NULL,
    nombre              TEXT            NOT NULL,
    categoria_id        UUID            NULL,
    clasificacion       TEXT            NULL,
    -- específicos de medicamentos (NULL para descartables y otros rubros)
    droga               TEXT            NULL,
    presentacion        TEXT            NULL,
    forma_farmaceutica  TEXT            NULL,
    laboratorio         TEXT            NULL,
    codigo_anmat        TEXT            NULL,
    -- 0031: tamaño de pack numérico inferido de presentacion (solo cuando
    -- coincide EXACTAMENTE con "Presentación x N"); NULL para cualquier otro
    -- formato -- ver COMMENT ON COLUMN más abajo.
    unidades_por_presentacion INTEGER   NULL,
    activo              BOOLEAN         NOT NULL DEFAULT TRUE,
    datos_sistema       JSONB           NULL,
    -- auditoría + soft delete
    created_by          UUID            NULL,
    updated_by          UUID            NULL,
    deleted_at          TIMESTAMPTZ     NULL,
    deleted_by          UUID            NULL,
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_productos UNIQUE (drogueria_id, codigo_interno),
    CONSTRAINT ck_productos_clasificacion CHECK (
        clasificacion IS NULL OR clasificacion IN (
            'medicamento', 'descartable', 'insumo', 'equipamiento', 'perfumeria', 'otro'
        )
    ),
    CONSTRAINT ck_productos_unidades_por_presentacion CHECK (
        unidades_por_presentacion IS NULL OR unidades_por_presentacion > 0
    )
);

COMMENT ON COLUMN productos.categoria_id IS 'FK a categorias. Clasifica el producto (medicamentos, descartables…) para reglas de pricing y análisis.';
COMMENT ON COLUMN productos.clasificacion IS 'Clasificación del sistema (enum fijo), distinta de categoria_id que es libre por droguería. Facilita reglas transversales y reportes.';
COMMENT ON COLUMN productos.unidades_por_presentacion IS 'Tamaño de pack numérico inferido de presentacion cuando coincide EXACTAMENTE con "Presentación x N" (ej. "Presentación x 25" -> 25). NULL si presentacion usa otro formato o está vacía -- no hay forma confiable de interpretarlo (0031). Usado para advertir divisibilidad no bloqueante en la planificación de entregas de OC.';

-- Historial de costos con vigencia.
-- fecha_hasta NO es predicción: se completa automáticamente cuando entra el
-- costo siguiente. El vigente siempre tiene fecha_hasta = NULL.
CREATE TABLE costos_productos (
    id                  UUID            NOT NULL DEFAULT gen_random_uuid(),
    producto_id         UUID            NOT NULL,
    drogueria_id        UUID            NOT NULL,
    costo_unitario      NUMERIC(15, 2)  NOT NULL,
    fecha_desde         DATE            NOT NULL,
    fecha_hasta         DATE            NULL,
    origen              TEXT            NOT NULL DEFAULT 'import_sistema',
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT ck_costos_vigencia CHECK (fecha_hasta IS NULL OR fecha_hasta >= fecha_desde),
    CONSTRAINT ck_costos_origen CHECK (origen IN ('import_sistema', 'manual')),
    CONSTRAINT ck_costos_valor CHECK (costo_unitario >= 0)
);

COMMENT ON COLUMN costos_productos.fecha_hasta IS 'NULL = costo vigente. Al importar un costo nuevo, la app cierra el anterior (fecha_hasta = fecha_desde nueva - 1). Sirve para que los reportes históricos usen el costo correcto de cada época.';
COMMENT ON COLUMN costos_productos.origen      IS 'import_sistema: vino del export del sistema de la droguería. manual: lo cargó una persona.';

-- Stock por depósito, sincronizado desde el sistema interno.
CREATE TABLE stock_productos (
    id                      UUID            NOT NULL DEFAULT gen_random_uuid(),
    producto_id             UUID            NOT NULL,
    drogueria_id            UUID            NOT NULL,
    deposito                TEXT            NULL,
    cantidad_disponible     NUMERIC(12, 2)  NOT NULL DEFAULT 0,
    cantidad_comprometida   NUMERIC(12, 2)  NOT NULL DEFAULT 0,
    fecha_actualizacion     TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_stock UNIQUE (producto_id, deposito),
    CONSTRAINT ck_stock_cant CHECK (cantidad_disponible >= 0 AND cantidad_comprometida >= 0)
);

COMMENT ON COLUMN stock_productos.deposito              IS 'En qué depósito físico está la mercadería. La droguería maneja varios.';
COMMENT ON COLUMN stock_productos.cantidad_comprometida IS 'Mantenida por la APP (no viene del sistema): al presentar un presupuesto se suma lo ofertado; al entregar o perder, se resta. Actualizar siempre con UPDATE ... SET x = x + N (atómico).';

-- Memoria de matching descripción→producto por cliente.
CREATE TABLE cliente_producto_alias (
    id                          UUID            NOT NULL DEFAULT gen_random_uuid(),
    cliente_id                  UUID            NOT NULL,
    drogueria_id                UUID            NOT NULL,
    producto_id                 UUID            NOT NULL,
    descripcion_original        TEXT            NOT NULL,
    descripcion_normalizada     TEXT            NOT NULL,
    veces_usado                 INTEGER         NOT NULL DEFAULT 1,
    ultimo_uso_at               TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    vigente                     BOOLEAN         NOT NULL DEFAULT TRUE,
    creado_por                  UUID            NULL,
    created_at                  TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at                  TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id)
);

CREATE UNIQUE INDEX uq_alias_vigente
    ON cliente_producto_alias (cliente_id, descripcion_normalizada)
    WHERE vigente = TRUE;

COMMENT ON TABLE cliente_producto_alias IS 'Cuando un humano confirma que "IBUPROFENO 600MG X30" del Hospital X es el producto MED-483, queda acá. La próxima vez que ese cliente use esa descripción, el matching es automático. El sistema aprende el vocabulario de cada cliente.';

-- Precios especiales de proveedores de compra, con mantenimiento de oferta.
CREATE TABLE precios_proveedor (
    id                  UUID            NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id        UUID            NOT NULL,
    proveedor_id        UUID            NOT NULL,
    producto_id         UUID            NOT NULL,
    item_proceso_id     UUID            NULL,
    precio_unitario     NUMERIC(15, 2)  NOT NULL,
    cantidad_minima     NUMERIC(12, 2)  NULL,
    cantidad_maxima     NUMERIC(12, 2)  NULL,
    plazo_pago_dias     INTEGER         NULL,
    fecha_oferta        DATE            NOT NULL DEFAULT (now() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date,
    mantenimiento_hasta DATE            NOT NULL,
    activa              BOOLEAN         NOT NULL DEFAULT TRUE,
    notas               TEXT            NULL,
    creado_por          UUID            NULL,
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    condicion_pago_id   UUID            NULL,
    forma_pago_id       UUID            NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_pp_precio CHECK (precio_unitario >= 0),
    CONSTRAINT ck_pp_mant CHECK (mantenimiento_hasta >= fecha_oferta),
    CONSTRAINT fk_pp_condpago  FOREIGN KEY (condicion_pago_id, drogueria_id) REFERENCES condiciones_pago (id, drogueria_id),
    CONSTRAINT fk_pp_formapago FOREIGN KEY (forma_pago_id, drogueria_id) REFERENCES formas_pago (id, drogueria_id)
);

COMMENT ON TABLE precios_proveedor IS 'Precios especiales cotizados por proveedores. Vigente = activa AND mantenimiento_hasta >= hoy. item_proceso_id NOT NULL = precio puntual para ese renglón; NULL = precio general del producto. El motor lo usa como costo si es más barato que el estándar.';
COMMENT ON COLUMN precios_proveedor.mantenimiento_hasta IS 'Hasta cuándo el proveedor mantiene el precio. Si vence antes que el vencimiento del proceso, el aprobador ve la alerta.';
COMMENT ON COLUMN precios_proveedor.condicion_pago_id IS 'Migración 0012 (D5): reemplaza plazo_pago_dias. plazo_pago_dias sobrevive nullable y sin uso por un release para permitir rollback code-only.';
COMMENT ON COLUMN precios_proveedor.plazo_pago_dias IS 'DEPRECADO desde 0012 (D5): reemplazado por condicion_pago_id. Nullable, sin escritura de código nuevo; se retira en un release posterior.';


-- =============================================================================
-- CAPA 3 — PROCESOS COMERCIALES (cotizaciones + licitaciones)
-- =============================================================================

CREATE TABLE procesos_comerciales (
    id                  UUID            NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id        UUID            NOT NULL,
    cliente_id          UUID            NULL,
    clase               TEXT            NOT NULL,
    nombre              TEXT            NOT NULL,
    categoria_id        UUID            NULL,
    fecha               DATE            NOT NULL DEFAULT (now() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date,
    estado              TEXT            NOT NULL DEFAULT 'abierto',
    monto_estimado      NUMERIC(15, 2)  NULL,
    notas               TEXT            NULL,
    -- seguimiento (solo clase = 'licitacion'; NULL/FALSE en cotizaciones)
    apertura            DATE            NULL,
    vencimiento         DATE            NULL,
    tipo_gestion        TEXT            NULL,
    modalidad           TEXT            NULL,
    comparativa_pedida  BOOLEAN         NOT NULL DEFAULT FALSE,
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_proc_id_drog UNIQUE (id, drogueria_id),
    CONSTRAINT ck_proc_clase CHECK (clase IN ('cotizacion', 'licitacion')),
    CONSTRAINT ck_proc_estado CHECK (estado IN (
        'abierto', 'presupuestado', 'presentado',
        'en_evaluacion', 'adjudicado', 'perdido', 'cerrado', 'cancelado'
    )),
    CONSTRAINT ck_proc_modalidad CHECK (modalidad IS NULL OR modalidad IN ('mail', 'pliego')),
    CONSTRAINT ck_proc_cotizacion_sin_seguimiento CHECK (
        clase = 'licitacion' OR
        (apertura IS NULL AND vencimiento IS NULL AND tipo_gestion IS NULL
         AND modalidad IS NULL AND comparativa_pedida = FALSE)
    )
);

COMMENT ON COLUMN procesos_comerciales.clase IS 'DETERMINA EL FLUJO: cotizacion = entrega inmediata, rápida, sin seguimiento, el motor VALIDA STOCK. licitacion = con seguimiento completo (apertura, vencimiento, comparativa), el motor NO valida stock porque hay plazo de entrega.';
COMMENT ON COLUMN procesos_comerciales.apertura IS 'Solo licitaciones. NULL en cotizaciones.';
COMMENT ON COLUMN procesos_comerciales.comparativa_pedida IS 'Se pidió la comparativa al organismo y todavía no llegó. Que YA esté cargada se deriva de la existencia de una fila en comparativas (es_vigente=TRUE) — no se guarda acá, es información derivable.';


-- =============================================================================
-- CAPA 4 — EXTRACCIÓN (documental, separada del negocio)
-- =============================================================================
-- La extracción es el dato CRUDO que el programa saca del documento.
-- Las tablas de negocio (comparativas, ordenes_compra) se crean recién
-- cuando la extracción se valida. Acá queda todo lo documental:
-- archivo, hash, estado del procesamiento.
-- =============================================================================

CREATE TABLE processing_sessions (
    id                      UUID            NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id            UUID            NOT NULL,
    proceso_comercial_id    UUID            NULL,
    doc_name                TEXT            NOT NULL,
    doc_type                TEXT            NOT NULL,
    total_chunks            INTEGER         NOT NULL DEFAULT 0,
    status                  TEXT            NOT NULL DEFAULT 'running',
    error_msg               TEXT            NULL,
    formato_usado_id        UUID            NULL,
    traza                   JSONB           NULL,             -- 0049; la lee v_formatos_sin_clasificar (0055)
    formato_documento_id    UUID            NULL,             -- 0049; FK fk_ps_fdoc a formatos_documento (0051)
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    completed_at            TIMESTAMPTZ     NULL,
    updated_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_ps_id_drog UNIQUE (id, drogueria_id),
    CONSTRAINT ck_ps_doc_type CHECK (doc_type IN ('comparativa', 'licitacion', 'cotizacion', 'orden_compra')),
    CONSTRAINT ck_ps_status CHECK (status IN ('running', 'completed', 'partial', 'failed'))
);

CREATE TABLE extraction_results (
    id                      UUID            NOT NULL DEFAULT gen_random_uuid(),
    session_id              UUID            NULL,
    drogueria_id            UUID            NOT NULL,
    proceso_comercial_id    UUID            NULL,
    document_type           TEXT            NOT NULL,
    source_filename         TEXT            NOT NULL,
    source_sha256           TEXT            NOT NULL,
    row_count               INTEGER         NOT NULL DEFAULT 0,
    csv_disk_path           TEXT            NULL,
    resultado_path          TEXT            NULL,
    archivo_path            TEXT            NULL,
    status                  TEXT            NOT NULL DEFAULT 'completed',
    error_msg               TEXT            NULL,
    validado                BOOLEAN         NOT NULL DEFAULT FALSE,
    validado_por            UUID            NULL,
    validado_at             TIMESTAMPTZ     NULL,
    grupo_id                UUID            NULL,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_er_drog_sha UNIQUE (drogueria_id, source_sha256),
    CONSTRAINT ck_er_doc_type CHECK (document_type IN ('comparativa', 'licitacion', 'cotizacion', 'orden_compra')),
    CONSTRAINT ck_er_status CHECK (status IN ('completed', 'partial', 'failed', 'processing'))
);

COMMENT ON COLUMN extraction_results.validado IS 'FALSE = extracción cruda sin revisar. TRUE = un humano validó y los datos se materializaron en las tablas de negocio (items_proceso / comparativas / ordenes_compra).';
COMMENT ON COLUMN extraction_results.archivo_path IS 'El documento original. Los datos documentales viven acá, NO en las tablas de negocio.';
COMMENT ON COLUMN extraction_results.grupo_id IS 'NULL = extracción suelta (caso normal). No NULL = esta fila es una parte de un documento repartido en varios archivos; todas las filas con el mismo grupo_id se validan juntas y producen UNA sola orden_compra (design.md D13). Agregada en 0025.';
COMMENT ON COLUMN extraction_results.error_msg IS 'Mensaje legible (español): el error cuando status=''failed'', o las partes que no se pudieron extraer cuando status=''partial''. NULL en cualquier otro estado. Agregada en 0028 (procesamiento asíncrono); uso en partial desde 0047.';
COMMENT ON COLUMN extraction_results.resultado_path IS 'Ruta al JSON en disco (junto al CSV) con el resultado completo: todas las ofertas y las advertencias. NULL si el tipo de documento no lo genera o la extracción es anterior a 0048. Agregada en 0048.';

-- extraccion_correcciones (0050): una fila por validación de una comparativa, con la diferencia entre
-- las filas extraídas mostradas (top 3 por renglón) y las confirmadas, clasificada sin IA. La escribe
-- solo el backend (presupuestacion/extraccion) al validar; nunca va a un prompt de extracción.
CREATE TABLE extraccion_correcciones (
    id                  UUID            PRIMARY KEY DEFAULT gen_random_uuid(),
    drogueria_id        UUID            NOT NULL REFERENCES droguerias (id),
    extraction_id       UUID            NOT NULL REFERENCES extraction_results (id) ON DELETE CASCADE,
    formato_id          UUID            NULL,             -- FK fk_ecorr_fdoc a formatos_documento (0051)
    filas_agregadas     JSONB           NOT NULL DEFAULT '[]',
    filas_eliminadas    JSONB           NOT NULL DEFAULT '[]',
    filas_modificadas   JSONB           NOT NULL DEFAULT '[]',   -- [{clave, campo, antes, despues}]
    clases_error        TEXT[]          NOT NULL DEFAULT '{}',   -- precio_distinto, proveedor_distinto, oferta_faltante, oferta_inventada, columna_corrida, marca
    sin_cambios         BOOLEAN         NOT NULL,
    procesada           BOOLEAN         NOT NULL DEFAULT FALSE,
    validado_por        UUID            NOT NULL,
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);
-- (0051) unique key for the composite foreign key of formato_lecciones.origen_correccion_id
ALTER TABLE extraccion_correcciones ADD CONSTRAINT uq_ecorr_id_drog UNIQUE (id, drogueria_id);
CREATE INDEX idx_ecorr_extraction ON extraccion_correcciones (extraction_id);
CREATE INDEX idx_ecorr_drogueria ON extraccion_correcciones (drogueria_id, created_at DESC);

-- Memoria de formatos del agente de comparativas (0051, design.md sección 4): formatos_documento,
-- formato_lecciones y formato_ejemplos. Dueño: extraccion_ia. Todas por droguería, sin filas compartidas;
-- cada referencia es una FK compuesta con el drogueria_id de la fila. embedding y embedding_modelo: 0053. Los ejes
-- cerrados repiten los valores de comparativas_agente/modelos.py (ClaseDocumento, MarcaEn, Hojas, Layout).
-- Las escribe solo el backend (service_role).
CREATE TABLE formatos_documento (
    id                      UUID            PRIMARY KEY DEFAULT gen_random_uuid(),
    drogueria_id            UUID            NOT NULL REFERENCES droguerias (id),
    doc_type                TEXT            NOT NULL,         -- 'comparativa' (deja lugar a otros tipos)
    nombre                  TEXT            NOT NULL,
    huella                  TEXT            NOT NULL,
    clase_documento         TEXT            NOT NULL,         -- ejes de la sección 3.2 (layout va en perfil)
    marca_en                TEXT            NOT NULL,
    hojas                   TEXT            NOT NULL,
    perfil                  JSONB           NOT NULL,         -- PerfilEstructura sin la lista de proveedores
    descripcion             TEXT            NOT NULL,         -- texto que se embebe (tarea 3.6)
    usos                    INTEGER         NOT NULL DEFAULT 0,
    validadas_sin_cambios   INTEGER         NOT NULL DEFAULT 0,
    activo                  BOOLEAN         NOT NULL DEFAULT TRUE,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    embedding               extensions.vector(768) NULL,      -- 0053: gemini-embedding-2 a 768 de descripcion (PA-2)
    embedding_modelo        TEXT            NULL,             -- 0053: cambiar de modelo obliga a re-embeber todo
    CONSTRAINT uq_fdoc_huella UNIQUE (drogueria_id, doc_type, huella),
    CONSTRAINT uq_fdoc_id_drog UNIQUE (id, drogueria_id),
    CONSTRAINT ck_fdoc_clase CHECK (clase_documento IN ('comparativa', 'acta_adjudicacion', 'listado_pedido', 'presupuestos_sueltos', 'otro')),
    CONSTRAINT ck_fdoc_marca_en CHECK (marca_en IN ('columna_propia', 'celda_del_precio', 'fila_aparte', 'no_informada', 'otro')),
    CONSTRAINT ck_fdoc_hojas CHECK (hojas IN ('una', 'varias_una_valida', 'varias_validas')),
    CONSTRAINT ck_fdoc_embedding CHECK ((embedding IS NULL AND embedding_modelo IS NULL)
        OR (embedding IS NOT NULL AND embedding_modelo IS NOT NULL AND embedding_modelo <> ''))
);
-- 0053: similitud por coseno (tarea 3.7); HNSW se construye sobre la tabla vacía.
CREATE INDEX idx_fdoc_embedding ON formatos_documento USING hnsw (embedding extensions.vector_cosine_ops);

CREATE TABLE formato_lecciones (
    id                      UUID            PRIMARY KEY DEFAULT gen_random_uuid(),
    drogueria_id            UUID            NOT NULL REFERENCES droguerias (id),
    doc_type                TEXT            NOT NULL DEFAULT 'comparativa',
    ambito                  TEXT            NOT NULL CHECK (ambito IN ('cliente', 'formato', 'tipo')),
    cliente_id              UUID            NULL,             -- ámbito cliente
    formato_id              UUID            NULL,             -- ámbito formato
    tipo_ejes               JSONB           NULL,             -- ámbito tipo: {layout, clase_documento, marca_en, hojas}
    instruccion             TEXT            NOT NULL,         -- lo que se inyecta al prompt
    problema                TEXT            NOT NULL,         -- qué error resuelve
    clase_error             TEXT            NULL,             -- clase del diff que la originó (tarea 4.2b)
    contenido_hash          TEXT            NOT NULL,         -- instrucción normalizada; evita duplicados
    version                 INTEGER         NOT NULL DEFAULT 1,
    reemplaza_a             UUID            NULL,
    estado                  TEXT            NOT NULL DEFAULT 'candidata'
                            CHECK (estado IN ('candidata', 'validada', 'rechazada', 'retirada')),
    origen_correccion_id    UUID            NULL,
    aprobada_por            UUID            NULL,
    aprobada_at             TIMESTAMPTZ     NULL,
    vigente_desde           TIMESTAMPTZ     NULL,             -- al aprobarse
    retirada_en             TIMESTAMPTZ     NULL,             -- se retira, nunca se borra
    usos                    INTEGER         NOT NULL DEFAULT 0,
    usos_sin_correccion     INTEGER         NOT NULL DEFAULT 0,
    usos_con_correccion     INTEGER         NOT NULL DEFAULT 0,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_flec_ambito CHECK ((ambito = 'cliente' AND cliente_id IS NOT NULL)
        OR (ambito = 'formato' AND formato_id IS NOT NULL)
        OR (ambito = 'tipo' AND tipo_ejes IS NOT NULL)),
    -- Exactamente los cuatro ejes, cada uno con un valor de su lista.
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
    CONSTRAINT fk_flec_fdoc FOREIGN KEY (formato_id, drogueria_id) REFERENCES formatos_documento (id, drogueria_id),
    CONSTRAINT fk_flec_reemplaza FOREIGN KEY (reemplaza_a, drogueria_id) REFERENCES formato_lecciones (id, drogueria_id),
    CONSTRAINT fk_flec_origen FOREIGN KEY (origen_correccion_id, drogueria_id) REFERENCES extraccion_correcciones (id, drogueria_id)
        ON DELETE SET NULL (origen_correccion_id)
);

CREATE TABLE formato_ejemplos (
    id                      UUID            PRIMARY KEY DEFAULT gen_random_uuid(),
    drogueria_id            UUID            NOT NULL REFERENCES droguerias (id),
    formato_id              UUID            NOT NULL,
    fragmento_entrada       TEXT            NOT NULL,         -- con valores sintéticos
    salida_esperada         JSONB           NOT NULL,         -- con valores sintéticos
    version_reglas          TEXT            NOT NULL,         -- PROMPT_BASE y CRITERIOS_OFERTA con que se validó
    aprobado_por            UUID            NULL,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_fej_fdoc FOREIGN KEY (formato_id, drogueria_id) REFERENCES formatos_documento (id, drogueria_id) ON DELETE CASCADE
);
CREATE INDEX idx_flec_vigentes ON formato_lecciones (drogueria_id, doc_type, ambito, estado) WHERE retirada_en IS NULL;
CREATE INDEX idx_flec_cli ON formato_lecciones (cliente_id) WHERE cliente_id IS NOT NULL;
CREATE INDEX idx_flec_fdoc ON formato_lecciones (formato_id) WHERE formato_id IS NOT NULL;
CREATE INDEX idx_flec_origen ON formato_lecciones (origen_correccion_id) WHERE origen_correccion_id IS NOT NULL;
CREATE INDEX idx_flec_reemplaza ON formato_lecciones (reemplaza_a) WHERE reemplaza_a IS NOT NULL;
CREATE INDEX idx_fej_fdoc ON formato_ejemplos (formato_id);

CREATE TABLE chunk_results (
    id              UUID            NOT NULL DEFAULT gen_random_uuid(),
    session_id      UUID            NOT NULL,
    drogueria_id                UUID            NOT NULL,
    chunk_number    INTEGER         NOT NULL,
    resultado       JSONB           NOT NULL,
    status          TEXT            NOT NULL DEFAULT 'completed',
    attempts        INTEGER         NOT NULL DEFAULT 1,
    created_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_chunk UNIQUE (session_id, chunk_number),
    CONSTRAINT ck_chunk_status CHECK (status IN ('completed', 'failed'))
);


-- =============================================================================
-- CAPA 5 — RENGLONES Y MATCHING
-- =============================================================================

CREATE TABLE items_proceso (
    id                      UUID            NOT NULL DEFAULT gen_random_uuid(),
    proceso_comercial_id    UUID            NOT NULL,
    drogueria_id                UUID            NOT NULL,
    extraction_id           UUID            NULL,
    numero_renglon          INTEGER         NOT NULL,
    descripcion             TEXT            NOT NULL,
    descripcion_normalizada TEXT            NULL,
    cantidad                NUMERIC(12, 2)  NOT NULL,
    monto_estimado          NUMERIC(15, 2)  NULL,
    -- matching contra catálogo
    producto_id             UUID            NULL,
    alias_id                UUID            NULL,
    estado_matching         TEXT            NOT NULL DEFAULT 'pendiente',
    confianza_matching      NUMERIC(5, 2)   NULL,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_ip_id_drog UNIQUE (id, drogueria_id),
    CONSTRAINT uq_items_proceso UNIQUE (proceso_comercial_id, numero_renglon),
    CONSTRAINT ck_ip_matching
        CHECK (estado_matching IN ('pendiente', 'automatico', 'sugerido', 'confirmado', 'sin_match'))
);

COMMENT ON COLUMN items_proceso.monto_estimado   IS 'Precio referencial del organismo por renglón (cuando el pliego lo publica). Sirve para validar que la oferta esté en rango. NULL si no viene.';
COMMENT ON COLUMN items_proceso.alias_id         IS 'Si el matching se resolvió por un alias existente, cuál. Trazabilidad de por qué se matcheó automáticamente.';
COMMENT ON COLUMN items_proceso.estado_matching  IS 'pendiente → automatico (alias lo resolvió solo) / sugerido (IA propone, falta confirmar) → confirmado / sin_match (no vendemos ese producto).';

-- Top-K de productos candidatos cuando no hay alias. El humano elige uno
-- → se matchea el renglón Y se crea el alias para el futuro.
CREATE TABLE matching_candidatos (
    id                  UUID            NOT NULL DEFAULT gen_random_uuid(),
    item_proceso_id     UUID            NOT NULL,
    drogueria_id                UUID            NOT NULL,
    producto_id         UUID            NOT NULL,
    confianza           NUMERIC(5, 2)   NOT NULL,
    metodo              TEXT            NOT NULL,
    detalle_scoring     JSONB           NULL,
    elegido             BOOLEAN         NOT NULL DEFAULT FALSE,
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_mc UNIQUE (item_proceso_id, producto_id),
    CONSTRAINT ck_mc_conf CHECK (confianza >= 0 AND confianza <= 100),
    CONSTRAINT ck_mc_metodo CHECK (metodo IN ('exact', 'fuzzy', 'embedding', 'manual'))
);


-- =============================================================================
-- CAPA 6 — MOTOR DE PRICING Y PRESUPUESTO AUTOMÁTICO
-- =============================================================================

CREATE TABLE reglas_pricing (
    id                          UUID            NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id                UUID            NOT NULL,
    nombre                      TEXT            NOT NULL,
    -- alcance (NULL = aplica a todo)
    cliente_id                  UUID            NULL,
    clase_proceso               TEXT            NULL,
    categoria_id                UUID            NULL,
    -- estrategia combinada: mercado como referencia, margen mínimo como piso
    margen_minimo_pct           NUMERIC(7, 2)   NOT NULL,
    descuento_vs_mercado_pct    NUMERIC(5, 2)   NULL,
    margen_objetivo_pct         NUMERIC(7, 2)   NULL,
    meses_ventana_mercado       INTEGER         NOT NULL DEFAULT 6,
    prioridad                   INTEGER         NOT NULL DEFAULT 0,
    activa                      BOOLEAN         NOT NULL DEFAULT TRUE,
    created_at                  TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at                  TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT ck_rp_clase CHECK (clase_proceso IS NULL OR clase_proceso IN ('cotizacion', 'licitacion')),
    CONSTRAINT ck_rp_margen CHECK (margen_minimo_pct >= 0)
);

COMMENT ON TABLE reglas_pricing IS 'Instrucciones del motor. Cálculo: precio_ref = mediana del mercado (comparativas) × (1 - descuento_vs_mercado/100); piso = costo × (1 + margen_minimo/100); precio = MAX(ref, piso). Sin mercado: costo × (1 + margen_objetivo/100). La regla más específica (mayor prioridad) gana.';

CREATE TABLE presupuestos (
    id                      UUID            NOT NULL DEFAULT gen_random_uuid(),
    proceso_comercial_id    UUID            NOT NULL,
    drogueria_id            UUID            NOT NULL,
    estado                  TEXT            NOT NULL DEFAULT 'generado',
    monto_total             NUMERIC(15, 2)  NULL,
    cantidad_items          INTEGER         NOT NULL DEFAULT 0,
    items_sin_precio        INTEGER         NOT NULL DEFAULT 0,
    generado_at             TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    aprobado_por            UUID            NULL,
    aprobado_at             TIMESTAMPTZ     NULL,
    presentado_por          UUID            NULL,
    presentado_at           TIMESTAMPTZ     NULL,
    notas                   TEXT            NULL,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_pre_id_drog UNIQUE (id, drogueria_id),
    CONSTRAINT ck_pre_estado
        CHECK (estado IN ('generado', 'en_revision', 'aprobado', 'presentado', 'adjudicado', 'rechazado', 'vencido')),
    CONSTRAINT ck_pre_aprobado CHECK (
        estado IN ('generado', 'en_revision', 'vencido') OR
        (aprobado_at IS NOT NULL AND aprobado_por IS NOT NULL)
    )
);

CREATE TABLE presupuesto_items (
    id                          UUID            NOT NULL DEFAULT gen_random_uuid(),
    presupuesto_id              UUID            NOT NULL,
    drogueria_id                UUID            NOT NULL,
    item_proceso_id             UUID            NOT NULL,
    producto_id                 UUID            NULL,
    precio_unitario             NUMERIC(15, 2)  NULL,
    cantidad_ofertada           NUMERIC(12, 2)  NULL,
    monto_total                 NUMERIC(15, 2)  GENERATED ALWAYS AS (precio_unitario * cantidad_ofertada) STORED,
    -- trazabilidad del cálculo
    regla_pricing_id            UUID            NULL,
    metodo_precio               TEXT            NULL,
    costo_usado                 NUMERIC(15, 2)  NULL,
    origen_costo                TEXT            NULL,
    precio_proveedor_id         UUID            NULL,
    mantenimiento_hasta_usado   DATE            NULL,
    precio_mercado_usado        NUMERIC(15, 2)  NULL,
    margen_resultante_pct       NUMERIC(7, 2)   NULL,
    detalle_calculo             JSONB           NULL,
    -- stock (solo procesos clase = cotizacion)
    stock_verificado            BOOLEAN         NOT NULL DEFAULT FALSE,
    stock_al_generar            NUMERIC(12, 2)  NULL,
    -- intervención humana
    precio_ajustado_por         UUID            NULL,
    precio_original_motor       NUMERIC(15, 2)  NULL,
    excluido                    BOOLEAN         NOT NULL DEFAULT FALSE,
    motivo_exclusion            TEXT            NULL,
    created_at                  TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at                  TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_pi UNIQUE (presupuesto_id, item_proceso_id),
    -- 0026: faltaba respecto de sus hermanas (uq_pre_id_drog, uq_ip_id_drog,
    -- uq_oc_id_drog). Objetivo de fk_oci_presupuesto_item (design.md C2/D1).
    CONSTRAINT uq_pi_id_drog UNIQUE (id, drogueria_id),
    CONSTRAINT ck_pi_metodo CHECK (metodo_precio IS NULL OR metodo_precio IN ('mercado', 'piso_margen', 'margen_objetivo', 'manual', 'sin_precio')),
    CONSTRAINT ck_pi_origen CHECK (origen_costo IS NULL OR origen_costo IN ('costo_estandar', 'precio_especial'))
);

COMMENT ON COLUMN presupuesto_items.stock_verificado IS 'TRUE solo en procesos clase = cotizacion (entrega inmediata). En licitaciones no se valida stock.';


-- =============================================================================
-- CAPA 6B — PCP: gestor de mejora de precios de compra (migraciones 0011 +
-- 0012, gestor-pcp PR1+PR2). Ver openspec/changes/gestor-pcp/design.md D1-D9.
-- Las nueve tablas del módulo completas: pcp, pcp_renglones,
-- producto_proveedores, pcp_renglon_resultados (0011/PR1) + pcp_historial,
-- reglas_pcp, pcp_legacy_map, pcp_consultas, pcp_consulta_renglones
-- (0012/PR2). RLS y GRANTs de las nueve viven en rls_final.sql (mismo
-- criterio que terceros/proveedores/precios_proveedor).
-- =============================================================================

CREATE TABLE pcp (
    id                          UUID            NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id                UUID            NOT NULL,
    presupuesto_id              UUID            NOT NULL,
    proceso_comercial_id        UUID            NOT NULL,   -- denormalizado: filtro de listado sin JOIN
    estado                      TEXT            NOT NULL DEFAULT 'nueva',
    fecha_entrega_solicitada    DATE            NULL,
    solicitante_id              UUID            NULL,
    sector_id                   UUID            NULL,
    origen                      TEXT            NULL,
    regla_pcp_id                UUID            NULL,
    notas                       TEXT            NULL,
    cerrada_at                  TIMESTAMPTZ     NULL,
    cerrada_por                 UUID            NULL,
    created_by                  UUID            NULL,
    updated_by                  UUID            NULL,
    created_at                  TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at                  TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_pcp_id_drog      UNIQUE (id, drogueria_id),
    CONSTRAINT ck_pcp_estado       CHECK (estado IN ('nueva', 'en_gestion', 'esperando_respuesta', 'cerrada')),
    CONSTRAINT ck_pcp_origen       CHECK (origen IS NULL OR origen IN ('manual', 'regla', 'import_legado')),
    CONSTRAINT fk_pcp_drog         FOREIGN KEY (drogueria_id) REFERENCES droguerias (id),
    CONSTRAINT fk_pcp_presupuesto  FOREIGN KEY (presupuesto_id, drogueria_id) REFERENCES presupuestos (id, drogueria_id),
    CONSTRAINT fk_pcp_proceso      FOREIGN KEY (proceso_comercial_id) REFERENCES procesos_comerciales (id),
    CONSTRAINT fk_pcp_sector       FOREIGN KEY (sector_id, drogueria_id) REFERENCES sectores_contacto (id, drogueria_id)
);
COMMENT ON TABLE pcp IS 'PCP: pedido de mejora de precio elevado a Compras a partir de un presupuesto. Un solo PCP abierto por presupuesto (índice único parcial uq_pcp_presupuesto_abierto). Ver design.md D2.';

CREATE UNIQUE INDEX uq_pcp_presupuesto_abierto ON pcp (presupuesto_id) WHERE estado <> 'cerrada';
CREATE INDEX idx_pcp_listado ON pcp (drogueria_id, estado, fecha_entrega_solicitada) WHERE estado <> 'cerrada';

CREATE TABLE pcp_renglones (
    id                  UUID            NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id        UUID            NOT NULL,
    pcp_id              UUID            NOT NULL,
    item_proceso_id     UUID            NOT NULL,           -- ancla estable; NUNCA presupuesto_items.id (RN-PRICING-008)
    producto_id         UUID            NULL,
    cantidad            NUMERIC(12, 2)  NULL,                -- snapshot al momento de la selección
    precio_referencia   NUMERIC(15, 2)  NULL,                -- snapshot al momento de la selección
    origen              TEXT            NOT NULL,
    regla_pcp_id        UUID            NULL,
    estado              TEXT            NOT NULL DEFAULT 'pendiente',
    created_by          UUID            NULL,
    updated_by          UUID            NULL,
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_pcpr_id_drog  UNIQUE (id, drogueria_id),
    CONSTRAINT uq_pcpr_pcp_item UNIQUE (pcp_id, item_proceso_id),
    CONSTRAINT ck_pcpr_origen   CHECK (origen IN ('manual', 'regla', 'import_legado')),
    CONSTRAINT ck_pcpr_estado   CHECK (estado IN ('pendiente', 'resuelto', 'descartado')),
    CONSTRAINT fk_pcpr_drog     FOREIGN KEY (drogueria_id) REFERENCES droguerias (id),
    CONSTRAINT fk_pcpr_pcp      FOREIGN KEY (pcp_id, drogueria_id) REFERENCES pcp (id, drogueria_id) ON DELETE CASCADE,
    CONSTRAINT fk_pcpr_item     FOREIGN KEY (item_proceso_id, drogueria_id) REFERENCES items_proceso (id, drogueria_id),
    CONSTRAINT fk_pcpr_producto FOREIGN KEY (producto_id) REFERENCES productos (id)
);
COMMENT ON TABLE pcp_renglones IS 'Renglón de un PCP, anclado en item_proceso_id (nunca presupuesto_items.id). cantidad/precio_referencia son snapshots al momento de la selección. Ver design.md D2.';

CREATE INDEX idx_pcpr_producto ON pcp_renglones (drogueria_id, producto_id);

CREATE TABLE producto_proveedores (
    id                  UUID        NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id        UUID        NOT NULL,
    producto_id         UUID        NOT NULL,
    proveedor_id        UUID        NOT NULL,
    codigo_proveedor    TEXT        NULL,
    preferido           BOOLEAN     NOT NULL DEFAULT FALSE,
    activo              BOOLEAN     NOT NULL DEFAULT TRUE,
    notas               TEXT        NULL,
    created_by          UUID        NULL,
    updated_by          UUID        NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_ppv_id_drog       UNIQUE (id, drogueria_id),
    CONSTRAINT uq_ppv_producto_prov UNIQUE (drogueria_id, producto_id, proveedor_id),
    CONSTRAINT fk_ppv_drog          FOREIGN KEY (drogueria_id) REFERENCES droguerias (id),
    CONSTRAINT fk_ppv_producto      FOREIGN KEY (producto_id) REFERENCES productos (id),
    CONSTRAINT fk_ppv_proveedor     FOREIGN KEY (proveedor_id, drogueria_id) REFERENCES proveedores (id, drogueria_id)
);
COMMENT ON TABLE producto_proveedores IS 'Asociación producto↔proveedor: catálogo real de "proveedores disponibles" para un producto. Arranca vacío (D3); NO se deriva de precios_proveedor.';

CREATE UNIQUE INDEX uq_ppv_preferido ON producto_proveedores (drogueria_id, producto_id) WHERE preferido AND activo;
CREATE INDEX idx_ppv_producto_activo ON producto_proveedores (drogueria_id, producto_id) WHERE activo;

CREATE TABLE pcp_renglon_resultados (
    id                      UUID        NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id            UUID        NOT NULL,
    pcp_renglon_id          UUID        NOT NULL,
    proveedor_id            UUID        NOT NULL,
    consulta_id             UUID        NULL,
    resultado               TEXT        NOT NULL,
    precio_proveedor_id     UUID        NULL,
    motivo                  TEXT        NULL,
    registrado_por          UUID        NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_ppr_id_drog       UNIQUE (id, drogueria_id),
    CONSTRAINT uq_ppr_renglon_prov  UNIQUE (pcp_renglon_id, proveedor_id),
    CONSTRAINT ck_ppr_resultado_val CHECK (resultado IN ('precio_obtenido', 'no_cotiza', 'sin_respuesta')),
    CONSTRAINT ck_ppr_resultado     CHECK ((resultado = 'precio_obtenido') = (precio_proveedor_id IS NOT NULL)),
    CONSTRAINT fk_ppr_drog          FOREIGN KEY (drogueria_id) REFERENCES droguerias (id),
    CONSTRAINT fk_ppr_renglon       FOREIGN KEY (pcp_renglon_id, drogueria_id) REFERENCES pcp_renglones (id, drogueria_id) ON DELETE CASCADE,
    CONSTRAINT fk_ppr_proveedor     FOREIGN KEY (proveedor_id, drogueria_id) REFERENCES proveedores (id, drogueria_id),
    CONSTRAINT fk_ppr_precio_prov   FOREIGN KEY (precio_proveedor_id) REFERENCES precios_proveedor (id)
);
COMMENT ON TABLE pcp_renglon_resultados IS 'Resultado de negociación por renglón-proveedor. Solo precio_obtenido escribe una fila en precios_proveedor; no_cotiza/sin_respuesta son outcome puro. Ver design.md D4.';

-- ---- Tablas de 0012_pcp_extras.sql (PR2) ----

CREATE TABLE pcp_historial (
    id              UUID        NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id    UUID        NOT NULL,
    pcp_id          UUID        NOT NULL,
    pcp_renglon_id  UUID        NULL,
    tipo_evento     TEXT        NOT NULL,
    payload         JSONB       NOT NULL DEFAULT '{}'::jsonb,
    origen          TEXT        NULL,
    usuario_id      UUID        NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_pcph_id_drog     UNIQUE (id, drogueria_id),
    CONSTRAINT ck_pcph_tipo_evento CHECK (tipo_evento IN ('creada', 'estado_cambiado', 'renglon_agregado', 'renglon_quitado', 'consulta_enviada', 'resultado_registrado', 'sugerencia_aplicada', 'notificacion_enviada', 'importada')),
    CONSTRAINT fk_pcph_drog        FOREIGN KEY (drogueria_id) REFERENCES droguerias (id),
    CONSTRAINT fk_pcph_pcp         FOREIGN KEY (pcp_id, drogueria_id) REFERENCES pcp (id, drogueria_id) ON DELETE CASCADE,
    CONSTRAINT fk_pcph_renglon     FOREIGN KEY (pcp_renglon_id, drogueria_id) REFERENCES pcp_renglones (id, drogueria_id) ON DELETE CASCADE
);
COMMENT ON TABLE pcp_historial IS 'Auditoría dedicada y append-only de PCP: nunca escribe en historial_cambios ni extiende EntidadAuditable. Ver design.md D6. Sin UPDATE/DELETE via API (RLS + GRANTs).';

CREATE INDEX idx_pcph_pcp ON pcp_historial (drogueria_id, pcp_id, created_at DESC);

CREATE TABLE reglas_pcp (
    id              UUID        NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id    UUID        NOT NULL,
    nombre          TEXT        NOT NULL,
    cliente_id      UUID        NULL,
    categoria_id    UUID        NULL,
    producto_id     UUID        NULL,
    clase_proceso   TEXT        NULL,
    condicion       JSONB       NOT NULL DEFAULT '{}'::jsonb,
    prioridad       INTEGER     NOT NULL DEFAULT 0,
    activa          BOOLEAN     NOT NULL DEFAULT TRUE,
    created_by      UUID        NULL,
    updated_by      UUID        NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_rpcp_id_drog   UNIQUE (id, drogueria_id),
    CONSTRAINT ck_rpcp_clase     CHECK (clase_proceso IS NULL OR clase_proceso IN ('cotizacion', 'licitacion')),
    CONSTRAINT fk_rpcp_drog      FOREIGN KEY (drogueria_id) REFERENCES droguerias (id),
    CONSTRAINT fk_rpcp_cliente   FOREIGN KEY (cliente_id, drogueria_id) REFERENCES clientes (id, drogueria_id),
    CONSTRAINT fk_rpcp_categoria FOREIGN KEY (categoria_id) REFERENCES categorias (id),
    CONSTRAINT fk_rpcp_producto  FOREIGN KEY (producto_id) REFERENCES productos (id)
);
COMMENT ON TABLE reglas_pcp IS 'Seam de reglas automáticas de PCP: solo forma de tabla, sin motor ni filas. NULL en cliente_id/categoria_id/producto_id/clase_proceso = alcance por defecto; prioridad desempata. Ver design.md D7.';

CREATE TABLE pcp_legacy_map (
    id              UUID        NOT NULL DEFAULT gen_random_uuid(),
    pcp_id          UUID        NOT NULL,
    drogueria_id    UUID        NOT NULL,
    sistema_origen  TEXT        NOT NULL DEFAULT 'legacy',
    codigo_legacy   TEXT        NOT NULL,
    datos_legacy    JSONB       NULL,
    importado_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_pcplm_id_drog UNIQUE (id, drogueria_id),
    CONSTRAINT uq_pcplm_codigo  UNIQUE (drogueria_id, sistema_origen, codigo_legacy),
    CONSTRAINT fk_pcplm_pcp     FOREIGN KEY (pcp_id, drogueria_id) REFERENCES pcp (id, drogueria_id) ON DELETE CASCADE,
    CONSTRAINT fk_pcplm_drog    FOREIGN KEY (drogueria_id) REFERENCES droguerias (id)
);
COMMENT ON TABLE pcp_legacy_map IS 'Clave de idempotencia del import legado de PCP (ver design.md D8). uq_pcplm_codigo es la que usa upsert_pcp_legacy vía ON CONFLICT.';

CREATE TABLE pcp_consultas (
    id                          UUID        NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id                UUID        NOT NULL,
    proveedor_id                UUID        NOT NULL,
    contacto_id                 UUID        NULL,
    estado                      TEXT        NOT NULL DEFAULT 'borrador',
    canal                       TEXT        NULL,
    fecha_envio                 TIMESTAMPTZ NULL,
    fecha_respuesta_esperada    DATE        NULL,
    documento_path              TEXT        NULL,
    created_by                  UUID        NULL,
    updated_by                  UUID        NULL,
    created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_pcpc_id_drog   UNIQUE (id, drogueria_id),
    CONSTRAINT ck_pcpc_estado    CHECK (estado IN ('borrador', 'enviada', 'respondida', 'cancelada')),
    CONSTRAINT fk_pcpc_drog      FOREIGN KEY (drogueria_id) REFERENCES droguerias (id),
    CONSTRAINT fk_pcpc_proveedor FOREIGN KEY (proveedor_id, drogueria_id) REFERENCES proveedores (id, drogueria_id),
    CONSTRAINT fk_pcpc_contacto  FOREIGN KEY (contacto_id, drogueria_id) REFERENCES terceros_contactos (id, drogueria_id)
);
COMMENT ON TABLE pcp_consultas IS 'Consulta agrupada a un proveedor. Sin pcp_id a propósito: el agrupamiento many-to-many vive en pcp_consulta_renglones. Ver design.md D9.';

CREATE TABLE pcp_consulta_renglones (
    id                      UUID            NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id            UUID            NOT NULL,
    consulta_id             UUID            NOT NULL,
    pcp_renglon_id          UUID            NOT NULL,
    cantidad_consultada     NUMERIC(12, 2)  NULL,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_pcpcr_id_drog  UNIQUE (id, drogueria_id),
    CONSTRAINT uq_pcpcr_consulta_renglon UNIQUE (consulta_id, pcp_renglon_id),
    CONSTRAINT fk_pcpcr_drog     FOREIGN KEY (drogueria_id) REFERENCES droguerias (id),
    CONSTRAINT fk_pcpcr_consulta FOREIGN KEY (consulta_id, drogueria_id) REFERENCES pcp_consultas (id, drogueria_id) ON DELETE CASCADE,
    CONSTRAINT fk_pcpcr_renglon  FOREIGN KEY (pcp_renglon_id, drogueria_id) REFERENCES pcp_renglones (id, drogueria_id) ON DELETE CASCADE
);
COMMENT ON TABLE pcp_consulta_renglones IS 'Fila de asociación N:M entre pcp_consultas y pcp_renglones (de PCPs potencialmente distintos). Ver design.md D9.';


-- =============================================================================
-- CAPA 7 — COMPARATIVAS (negocio, se crean al validar la extracción)
-- =============================================================================

CREATE TABLE comparativas (
    id                      UUID            NOT NULL DEFAULT gen_random_uuid(),
    proceso_comercial_id    UUID            NOT NULL,
    drogueria_id            UUID            NOT NULL,
    extraction_id           UUID            NULL,
    cantidad_proveedores    INTEGER         NOT NULL DEFAULT 0,
    items_analizados        INTEGER         NOT NULL DEFAULT 0,
    participamos            BOOLEAN         NOT NULL DEFAULT FALSE,
    version_numero          INTEGER         NOT NULL DEFAULT 1,
    es_vigente              BOOLEAN         NOT NULL DEFAULT TRUE,
    reemplaza_id            UUID            NULL,
    motivo_version          TEXT            NULL,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_comp_id_drog UNIQUE (id, drogueria_id),
    CONSTRAINT ck_comp_version CHECK (version_numero >= 1),
    CONSTRAINT ck_comp_motivo CHECK ((reemplaza_id IS NULL AND motivo_version IS NULL) OR (reemplaza_id IS NOT NULL))
);

COMMENT ON TABLE comparativas IS 'Entidad de NEGOCIO: se crea al validar la extracción. Lo documental (archivo, hash, estado de procesamiento) vive en extraction_results, referenciado por extraction_id.';

CREATE TABLE ofertas_items (
    id                      UUID            NOT NULL DEFAULT gen_random_uuid(),
    comparativa_id          UUID            NOT NULL,
    drogueria_id                UUID            NOT NULL,
    item_proceso_id         UUID            NULL,
    renglon_id              TEXT            NULL,
    proveedor               TEXT            NOT NULL,
    proveedor_id            UUID            NULL,
    es_drogueria_propia     BOOLEAN         NOT NULL DEFAULT FALSE,
    descripcion             TEXT            NULL,
    precio_unitario         NUMERIC(15, 2)  NOT NULL,
    cantidad_ofertada       NUMERIC(12, 2)  NULL,
    adjudicacion_estimada   BOOLEAN         NOT NULL DEFAULT FALSE,
    adjudicada              BOOLEAN         NOT NULL DEFAULT FALSE,
    posicion_precio         INTEGER         NULL,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id)
);

COMMENT ON COLUMN ofertas_items.adjudicacion_estimada IS 'TRUE en el más barato del renglón (anticipación de compras). adjudicada = confirmado oficial por OC.';


-- =============================================================================
-- CAPA 8 — ÓRDENES DE COMPRA Y ENTREGAS (negocio)
-- =============================================================================

CREATE TABLE ordenes_compra (
    id                      UUID            NOT NULL DEFAULT gen_random_uuid(),
    proceso_comercial_id    UUID            NULL,
    cliente_id              UUID            NULL,
    drogueria_id            UUID            NOT NULL,
    extraction_id           UUID            NULL,
    numero_oc               TEXT            NOT NULL,
    estado                  TEXT            NOT NULL DEFAULT 'pendiente',
    monto_total             NUMERIC(15, 2)  NULL,
    items_cantidad          INTEGER         NOT NULL DEFAULT 0,
    fecha_emision           DATE            NULL,
    fecha_entrega_estimada  DATE            NULL,
    cantidad_entregas       INTEGER         NOT NULL DEFAULT 1,
    direccion_entrega       TEXT            NULL,
    codigo_postal_entrega   TEXT            NULL,
    notas_entrega           TEXT            NULL,
    notas                   TEXT            NULL,
    version_numero          INTEGER         NOT NULL DEFAULT 1,
    es_vigente              BOOLEAN         NOT NULL DEFAULT TRUE,
    reemplaza_id            UUID            NULL,
    motivo_version          TEXT            NULL,
    -- 0032: marca de exportación a Progress (estado NO cambia al exportar).
    exportado_at            TIMESTAMPTZ     NULL,
    exportado_por           UUID            NULL,
    archivo_exportado       TEXT            NULL,
    created_by              UUID            NULL,
    updated_by              UUID            NULL,
    deleted_at              TIMESTAMPTZ     NULL,
    deleted_by              UUID            NULL,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_oc_id_drog UNIQUE (id, drogueria_id),
    CONSTRAINT ck_oc_estado
        CHECK (estado IN ('pendiente', 'emitida', 'en_entrega', 'parcialmente_entregada', 'entregada', 'cancelada')),
    CONSTRAINT ck_oc_version CHECK (version_numero >= 1),
    CONSTRAINT ck_oc_motivo CHECK ((reemplaza_id IS NULL AND motivo_version IS NULL) OR (reemplaza_id IS NOT NULL)),
    -- 0025: una OC extraída de un documento de cliente se ancla por cliente_id
    -- en vez de proceso_comercial_id (no tiene proceso comercial). Al menos uno
    -- de los dos anclajes siempre está presente.
    CONSTRAINT ck_oc_anclaje CHECK (proceso_comercial_id IS NOT NULL OR cliente_id IS NOT NULL),
    -- 0032: marca de exportación a Progress; las tres columnas van juntas.
    CONSTRAINT ck_oc_exportacion CHECK (
        (exportado_at IS NULL AND exportado_por IS NULL AND archivo_exportado IS NULL)
        OR (exportado_at IS NOT NULL AND exportado_por IS NOT NULL AND archivo_exportado IS NOT NULL)
    )
);

COMMENT ON COLUMN ordenes_compra.proceso_comercial_id IS
  'NULL cuando la OC se origina en una extracción de documento de cliente; en ese caso el anclaje es cliente_id. Garantizado por ck_oc_anclaje (0025).';

COMMENT ON COLUMN ordenes_compra.exportado_at IS
  'Momento en que la OC se exportó a Progress. NULL = no exportada. Es la marca de exportación: el estado de la OC NO cambia al exportar (oc-export-progress, design C1). Las tres columnas exportado_* van juntas (ck_oc_exportacion). Agregada en 0032.';
COMMENT ON COLUMN ordenes_compra.exportado_por IS
  'Usuario que ejecutó la exportación a Progress. NULL si la OC no se exportó (ck_oc_exportacion). Agregada en 0032.';
COMMENT ON COLUMN ordenes_compra.archivo_exportado IS
  'Nombre del CSV generado en la carpeta de integración con Progress (OC_{cliente}_{numero_oc}_v{version}_{timestamp}.csv). NULL si la OC no se exportó (ck_oc_exportacion). Agregada en 0032.';
COMMENT ON COLUMN ordenes_compra.direccion_entrega IS
  'Domicilio de entrega: solo calle y número (ej. FRENCH 5090) desde 0042. Las OC anteriores a 0042 tienen la dirección completa.';
COMMENT ON COLUMN ordenes_compra.codigo_postal_entrega IS
  'Código postal de la dirección de entrega. NULL si el documento no lo trae. Agregada en 0042.';
COMMENT ON COLUMN ordenes_compra.notas_entrega IS
  'Resto de la dirección de entrega que no es calle, número ni código postal (lugar, sector, localidad, horario). Agregada en 0042.';

CREATE TABLE oc_items (
    id                  UUID            NOT NULL DEFAULT gen_random_uuid(),
    orden_compra_id     UUID            NOT NULL,
    drogueria_id                UUID            NOT NULL,
    oferta_item_id      UUID            NULL,
    producto_id         UUID            NULL,
    numero_renglon      INTEGER         NOT NULL,
    numero_renglon_documento TEXT       NULL,
    descripcion         TEXT            NOT NULL,
    cantidad            NUMERIC(12, 2)  NOT NULL,
    precio_unitario     NUMERIC(15, 2)  NOT NULL,
    monto_total         NUMERIC(15, 2)  GENERATED ALWAYS AS (precio_unitario * cantidad) STORED,
    -- 0026: vinculo renglon de OC <-> renglon de presupuesto (design.md D4).
    -- El estado de 3 valores (pendiente/confirmado/sin_presupuesto) que expone
    -- la API se DERIVA de (presupuesto_item_id, vinculo_descartado); no se
    -- guarda como columna propia.
    presupuesto_item_id    UUID        NULL,
    vinculo_descartado     BOOLEAN     NOT NULL DEFAULT FALSE,
    vinculo_origen         TEXT        NULL,
    vinculo_confirmado_por UUID        NULL,
    vinculo_confirmado_at  TIMESTAMPTZ NULL,
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_oci UNIQUE (orden_compra_id, numero_renglon),
    -- 0026: impide que un renglon de OC quede vinculado a un renglon de
    -- presupuesto de OTRA drogueria aunque la RLS falle. ON DELETE SET NULL:
    -- borrar un presupuesto no puede borrar un renglon de OC real del cliente
    -- (design.md D4).
    CONSTRAINT fk_oci_presupuesto_item
        FOREIGN KEY (presupuesto_item_id, drogueria_id)
        REFERENCES presupuesto_items (id, drogueria_id) ON DELETE SET NULL,
    -- 0026: un renglon no puede estar vinculado Y descartado a la vez.
    CONSTRAINT ck_oci_vinculo_excluyente
        CHECK (NOT (vinculo_descartado AND presupuesto_item_id IS NOT NULL)),
    -- 0026: el origen existe si y solo si existe el vinculo.
    CONSTRAINT ck_oci_vinculo_origen
        CHECK ((presupuesto_item_id IS NULL) = (vinculo_origen IS NULL)),
    CONSTRAINT ck_oci_vinculo_origen_val
        CHECK (vinculo_origen IS NULL OR vinculo_origen IN ('precio_exacto', 'manual'))
);

COMMENT ON COLUMN oc_items.producto_id IS 'Link al catálogo. Cierra la trazabilidad producto → oferta → OC → entrega y permite descontar stock del producto correcto.';
COMMENT ON COLUMN oc_items.numero_renglon_documento IS 'Número de línea impreso en el documento del cliente (7, 38, 41...), solo para mostrar. Distinto de numero_renglon (ordinal interno 1..N asignado por posición, D13.1): sin unicidad -- filas de documentos agrupados pueden repetirlo sin conflicto. NULL si la extracción no lo detectó, o en filas materializadas antes de esta migración (0030); la pantalla cae a numero_renglon en ese caso.';
COMMENT ON COLUMN oc_items.presupuesto_item_id IS
  'Renglon del presupuesto del que este renglon hereda producto_id. NULL = sin vinculo. N renglones de OC pueden apuntar al MISMO renglon de presupuesto (N:1 permitido y avisado, nunca bloqueado -- design.md D5). No hay tabla puente: 1:N y M:N no son casos de negocio de este cambio (design.md D4).';
COMMENT ON COLUMN oc_items.vinculo_descartado IS
  'TRUE = un humano afirmo que este renglon NO esta en el presupuesto elegido. Es distinto de FALSE+FK NULL, que significa "todavia no se miro". Es el unico bit que la FK no puede expresar; por eso existe esta columna y NO una columna estado de 3 valores, que duplicaria el hecho que la FK ya guarda (design.md D4).';
COMMENT ON COLUMN oc_items.vinculo_origen IS
  'precio_exacto = el precio del renglon coincidia exacto con el del presupuesto. manual = el humano vinculo igual, sin coincidencia de precio (legitimo: el precio sugiere, no autoriza). Se congela al confirmar porque presupuesto_items.precio_unitario es mutable y derivarlo despues daria la respuesta equivocada (design.md D4).';

-- 0026 (D5): parcial -- la enorme mayoria de las filas tiene NULL y sigue
-- teniendolo. El acceso es siempre "quien mas apunta a este renglon de
-- presupuesto" (aviso N:1).
CREATE INDEX idx_oci_presupuesto_item
  ON oc_items (presupuesto_item_id)
  WHERE presupuesto_item_id IS NOT NULL;

CREATE TABLE entregas_oc (
    id                          UUID            NOT NULL DEFAULT gen_random_uuid(),
    orden_compra_id             UUID            NOT NULL,
    drogueria_id                UUID            NOT NULL,
    numero_entrega              INTEGER         NOT NULL,
    fecha_entrega_planificada   DATE            NULL,
    fecha_entrega_real          DATE            NULL,
    cantidad_items              INTEGER         NOT NULL DEFAULT 0,
    estado                      TEXT            NOT NULL DEFAULT 'pendiente',
    observaciones               TEXT            NULL,
    comprobante_entrega         TEXT            NULL,
    created_at                  TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at                  TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_eoc_id_drog UNIQUE (id, drogueria_id),
    CONSTRAINT uq_eoc UNIQUE (orden_compra_id, numero_entrega),
    CONSTRAINT ck_eoc_estado CHECK (estado IN ('pendiente', 'en_transito', 'entregada', 'rechazada', 'parcial'))
);

CREATE TABLE entregas_oc_items (
    id                     UUID            NOT NULL DEFAULT gen_random_uuid(),
    entrega_oc_id          UUID            NOT NULL,
    drogueria_id                UUID            NOT NULL,
    oc_item_id             UUID            NOT NULL,
    cantidad_planificada   NUMERIC(12, 2)  NOT NULL DEFAULT 0,
    cantidad_entregada     NUMERIC(12, 2)  NOT NULL,
    cantidad_rechazada     NUMERIC(12, 2)  NOT NULL DEFAULT 0,
    motivo_rechazo         TEXT            NULL,
    lote                   TEXT            NULL,
    vencimiento            DATE            NULL,
    created_at             TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_eoci UNIQUE (entrega_oc_id, oc_item_id),
    CONSTRAINT ck_eoci_cant CHECK (cantidad_entregada >= 0 AND cantidad_rechazada >= 0),
    -- 0025: el plan y el hecho comparten fila (design.md D1). crear_entrega no
    -- la escribe -> 0 = "registrada directo, sin plan previo".
    CONSTRAINT ck_eoci_planificada CHECK (cantidad_planificada >= 0)
);

COMMENT ON COLUMN entregas_oc_items.cantidad_planificada IS
  'Lo que se prometió entregar en esta entrega. Se escribe al confirmar la OC (stock SIN tocar) y se compara contra cantidad_entregada al importar el retorno de Progress. 0 = entrega registrada directo, sin plan previo (camino de crear_entrega). Agregada en 0025.';

-- 0025 (D3.1): la OC la redacta el cliente y nunca puede traer nuestro
-- codigo_interno (C5). El único dato confiable para anclar es el que un
-- humano YA confirmó. Esta tabla persiste ese aprendizaje: encabezado
-- normalizado -> cliente, por droguería. RLS habilitada, políticas
-- oca_sel/ins/upd/del (misma convención que terceros / tercero_direcciones).
CREATE TABLE oc_cliente_alias (
    id                          UUID            NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id                UUID            NOT NULL,
    texto_extraido_normalizado  TEXT            NOT NULL,
    texto_extraido_original     TEXT            NOT NULL,
    cliente_id                  UUID            NOT NULL,
    veces_confirmado            INTEGER         NOT NULL DEFAULT 1,
    created_by                  UUID            NULL,
    updated_by                  UUID            NULL,
    created_at                  TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at                  TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_oca UNIQUE (drogueria_id, texto_extraido_normalizado),
    CONSTRAINT ck_oca_texto CHECK (length(trim(texto_extraido_normalizado)) > 0),
    CONSTRAINT ck_oca_veces CHECK (veces_confirmado >= 1),
    CONSTRAINT fk_oca_drogueria FOREIGN KEY (drogueria_id)
        REFERENCES droguerias (id) ON DELETE CASCADE,
    CONSTRAINT fk_oca_cliente FOREIGN KEY (cliente_id, drogueria_id)
        REFERENCES clientes (id, drogueria_id) ON DELETE CASCADE
);

COMMENT ON TABLE oc_cliente_alias IS
  'Aprendizaje del pipeline de OC: qué texto de encabezado de un documento de cliente corresponde a qué cliente nuestro. Se escribe por UPSERT en cada confirmación humana de la pantalla de validación (design.md D3.1). La última confirmación gana y resetea veces_confirmado. Agregada en 0025.';
COMMENT ON COLUMN oc_cliente_alias.texto_extraido_normalizado IS
  'Clave de match del nivel 1. Producida por services/presupuestacion/core/texto.py::normalizar_descripcion (NFKD -> ascii, puntuación -> espacio, espacios colapsados, UPPER).';
COMMENT ON COLUMN oc_cliente_alias.veces_confirmado IS
  'Cuántas veces se reconfirmó este mapeo. Se resetea a 1 cuando el usuario CORRIGE el cliente.';

-- Compras reales a proveedores: a quién le compraste efectivamente al ganar.
-- Cierra el círculo: precio especial ofertado → compra concreta.
CREATE TABLE compras_proveedor (
    id                      UUID            NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id            UUID            NOT NULL,
    proveedor_id            UUID            NOT NULL,
    producto_id             UUID            NOT NULL,
    proceso_comercial_id    UUID            NULL,
    oc_item_id              UUID            NULL,
    precio_proveedor_id     UUID            NULL,
    cantidad                NUMERIC(12, 2)  NOT NULL,
    precio_unitario         NUMERIC(15, 2)  NOT NULL,
    monto_total             NUMERIC(15, 2)  GENERATED ALWAYS AS (precio_unitario * cantidad) STORED,
    fecha_compra            DATE            NOT NULL DEFAULT (now() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date,
    numero_documento        TEXT            NULL,
    plazo_pago_dias         INTEGER         NULL,
    notas                   TEXT            NULL,
    creado_por              UUID            NULL,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT ck_cp_cant CHECK (cantidad > 0),
    CONSTRAINT ck_cp_precio CHECK (precio_unitario >= 0)
);

COMMENT ON TABLE compras_proveedor IS 'La compra efectiva al proveedor una vez ganado el proceso. precio_proveedor_id linkea a la oferta especial si la hubo: permite comparar precio cotizado vs precio real de compra.';


-- =============================================================================
-- INTEGRACIÓN PROGRESS: REGISTRO DE ARCHIVOS (migración 0043)
-- =============================================================================

-- Cada archivo que entra o sale por la carpeta de Progress. fk_parch_usuario
-- va en rls_final.sql (usuarios recién existe ahí).
CREATE TABLE progress_archivos (
    id              UUID        NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id    UUID        NOT NULL,
    sentido         TEXT        NOT NULL,
    tipo            TEXT        NOT NULL,
    nombre_archivo  TEXT        NOT NULL,
    sha256          TEXT        NOT NULL,
    origen          TEXT        NULL,
    estado          TEXT        NOT NULL DEFAULT 'recibido',
    filas           INTEGER     NULL,
    errores         JSONB       NULL,
    usuario_id      UUID        NOT NULL,
    intentos        INTEGER     NOT NULL DEFAULT 0,
    procesado_at    TIMESTAMPTZ NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_parch_id_drog    UNIQUE (id, drogueria_id),
    CONSTRAINT uq_parch_contenido  UNIQUE (drogueria_id, sentido, tipo, sha256),
    CONSTRAINT ck_parch_sentido    CHECK (sentido IN ('entrada', 'salida')),
    CONSTRAINT ck_parch_origen     CHECK (
        (sentido = 'entrada' AND origen IN ('carpeta', 'manual'))
        OR (sentido = 'salida' AND origen IS NULL)
    ),
    CONSTRAINT ck_parch_estado     CHECK (estado IN ('recibido', 'procesado', 'error')),
    CONSTRAINT ck_parch_procesado  CHECK ((estado = 'procesado') = (procesado_at IS NOT NULL)),
    CONSTRAINT ck_parch_sha256     CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_parch_filas      CHECK (filas IS NULL OR filas >= 0),
    CONSTRAINT ck_parch_intentos   CHECK (intentos >= 0),
    CONSTRAINT ck_parch_errores    CHECK (errores IS NULL OR jsonb_typeof(errores) = 'array'),
    CONSTRAINT fk_parch_drog       FOREIGN KEY (drogueria_id) REFERENCES droguerias (id)
);

COMMENT ON TABLE progress_archivos IS
  'Registro de archivos intercambiados con Progress 9.1D (entrada y salida). uq_parch_contenido (drogueria_id, sentido, tipo, sha256) impide procesar dos veces el mismo contenido; un archivo en estado error se puede reprocesar. Agregada en 0043.';
COMMENT ON COLUMN progress_archivos.sha256 IS
  'SHA-256 en hexadecimal (minúsculas) de los bytes crudos del archivo, antes de decodificar. Agregada en 0043.';
COMMENT ON COLUMN progress_archivos.origen IS
  'Solo entradas: carpeta (escaneo automático) o manual (subida desde la pantalla). NULL en las salidas (ck_parch_origen). Agregada en 0043.';
COMMENT ON COLUMN progress_archivos.errores IS
  'Errores por línea del último intento: lista JSON de {linea, mensaje}. NULL si no hubo errores. Agregada en 0043.';
COMMENT ON COLUMN progress_archivos.intentos IS
  'Cantidad de intentos de procesamiento fallidos (se incrementa al marcar error). Agregada en 0043.';

CREATE INDEX idx_parch_drog_created ON progress_archivos (drogueria_id, created_at DESC);


-- =============================================================================
-- MOTOR DE EVENTOS OPERATIVOS
-- =============================================================================

CREATE TABLE eventos (
    id                      UUID            NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id            UUID            NOT NULL,
    tipo                    TEXT            NOT NULL,
    titulo                  TEXT            NOT NULL,
    descripcion             TEXT            NULL,
    estado                  TEXT            NOT NULL DEFAULT 'pendiente',
    prioridad               TEXT            NOT NULL DEFAULT 'media',
    origen                  TEXT            NOT NULL DEFAULT 'usuario',
    -- relaciones opcionales (un evento puede colgar de varias)
    proceso_comercial_id    UUID            NULL,
    comparativa_id          UUID            NULL,
    orden_compra_id         UUID            NULL,
    cliente_id              UUID            NULL,
    proveedor_id            UUID            NULL,
    responsable_id          UUID            NULL,
    -- dependencia lineal: un evento espera a UN evento anterior
    depende_de_id           UUID            NULL,
    -- si nació de una plantilla recurrente
    evento_recurrente_id    UUID            NULL,
    -- fechas
    fecha_programada        TIMESTAMPTZ     NULL,
    fecha_limite            TIMESTAMPTZ     NULL,
    fecha_real              TIMESTAMPTZ     NULL,
    -- extensibilidad
    metadata                JSONB           NULL,
    regla_automatizacion_id UUID            NULL,
    -- auditoría + soft delete
    created_by              UUID            NULL,
    updated_by              UUID            NULL,
    deleted_at              TIMESTAMPTZ     NULL,
    deleted_by              UUID            NULL,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_ev_id_drog UNIQUE (id, drogueria_id),
    CONSTRAINT ck_eventos_tipo CHECK (tipo IN (
        'compra', 'recepcion', 'entrega', 'seguimiento', 'reclamo',
        'facturacion', 'pago', 'llamada', 'reunion', 'recordatorio',
        'vencimiento', 'observacion', 'otro'
    )),
    CONSTRAINT ck_eventos_estado CHECK (estado IN (
        'pendiente', 'bloqueado', 'en_progreso', 'completado', 'cancelado', 'vencido'
    )),
    CONSTRAINT ck_eventos_prioridad CHECK (prioridad IN ('baja', 'media', 'alta', 'urgente')),
    CONSTRAINT ck_eventos_origen CHECK (origen IN ('usuario', 'ia', 'sistema', 'automatico')),
    CONSTRAINT ck_eventos_fechas CHECK (
        fecha_limite IS NULL OR fecha_programada IS NULL OR fecha_limite >= fecha_programada
    ),
    CONSTRAINT ck_eventos_no_self CHECK (depende_de_id IS NULL OR depende_de_id != id)
);

COMMENT ON TABLE eventos IS 'Motor de eventos operativos. Cada evento es una tarea/acción dentro del proceso comercial, no una simple entrada de calendario. El calendario del sistema es una vista sobre esta tabla.';
COMMENT ON COLUMN eventos.origen         IS 'usuario: lo creó una persona. ia: lo generó un agente de IA. sistema: lo generó el backend. automatico: lo disparó una regla_automatizacion.';
COMMENT ON COLUMN eventos.estado         IS 'bloqueado: el evento no puede avanzar porque depende de otro sin completar (ver depende_de_id). Lo setea el backend, no la BD.';
COMMENT ON COLUMN eventos.depende_de_id  IS 'Evento que debe completarse ANTES que este. NULL = no depende de nadie. Flujos reales son lineales; si algún día se necesita esperar a VARIOS, se migra a una tabla evento_dependencias sin tocar el resto.';
COMMENT ON COLUMN eventos.metadata       IS 'JSONB para datos específicos del tipo de evento sin cambiar el esquema (ej: número de factura, monto, teléfono llamado).';


-- =============================================================================
-- EVENTOS RECURRENTES (plantilla → instancias en "eventos")
-- =============================================================================

CREATE TABLE eventos_recurrentes (
    id                      UUID            NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id            UUID            NOT NULL,
    tipo                    TEXT            NOT NULL,
    titulo                  TEXT            NOT NULL,
    descripcion             TEXT            NULL,
    prioridad               TEXT            NOT NULL DEFAULT 'media',
    responsable_id          UUID            NULL,
    cliente_id              UUID            NULL,
    proveedor_id            UUID            NULL,
    metadata                JSONB           NULL,
    rrule                   TEXT            NOT NULL,
    fecha_inicio            DATE            NOT NULL,
    fecha_fin               DATE            NULL,
    proxima_ejecucion       TIMESTAMPTZ     NULL,
    ultima_generacion       TIMESTAMPTZ     NULL,
    instancias_generadas    INTEGER         NOT NULL DEFAULT 0,
    activa                  BOOLEAN         NOT NULL DEFAULT TRUE,
    created_by              UUID            NULL,
    updated_by              UUID            NULL,
    deleted_at              TIMESTAMPTZ     NULL,
    deleted_by              UUID            NULL,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT ck_er_tipo CHECK (tipo IN (
        'compra', 'recepcion', 'entrega', 'seguimiento', 'reclamo',
        'facturacion', 'pago', 'llamada', 'reunion', 'recordatorio',
        'vencimiento', 'observacion', 'otro'
    )),
    CONSTRAINT ck_er_prioridad CHECK (prioridad IN ('baja', 'media', 'alta', 'urgente')),
    CONSTRAINT ck_er_fechas CHECK (fecha_fin IS NULL OR fecha_fin >= fecha_inicio),
    CONSTRAINT ck_er_instancias CHECK (instancias_generadas >= 0)
);

COMMENT ON TABLE eventos_recurrentes IS 'Plantilla de eventos que se repiten (revisar stock los lunes, control mensual). Un job del backend lee proxima_ejecucion, materializa una instancia en "eventos" y recalcula la próxima con la rrule (dateutil.rrule).';
COMMENT ON COLUMN eventos_recurrentes.rrule IS 'Regla de repetición en formato RFC 5545 (iCalendar). Ej: FREQ=WEEKLY;BYDAY=MO.';
COMMENT ON COLUMN eventos_recurrentes.proxima_ejecucion IS 'Cuándo generar la próxima instancia. Única columna que el scheduler consulta, por eso indexada.';


-- =============================================================================
-- HISTORIAL DE CAMBIOS (auditoría unificada, INSERT-only)
-- FKs específicas nullable + CHECK de exactamente una entidad.
-- =============================================================================

CREATE TABLE historial_cambios (
    id                      UUID            NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id            UUID            NOT NULL,
    proceso_comercial_id    UUID            NULL,
    comparativa_id          UUID            NULL,
    orden_compra_id         UUID            NULL,
    presupuesto_id          UUID            NULL,
    evento_id               UUID            NULL,
    tipo_cambio             TEXT            NOT NULL,
    campo                   TEXT            NULL,
    valor_anterior          TEXT            NULL,
    valor_nuevo             TEXT            NULL,
    batch_id                UUID            NULL,
    usuario_id              UUID            NULL,
    origen                  TEXT            NOT NULL DEFAULT 'usuario',
    observaciones           TEXT            NULL,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT ck_hc_una_entidad CHECK (
        (proceso_comercial_id IS NOT NULL)::int +
        (comparativa_id IS NOT NULL)::int +
        (orden_compra_id IS NOT NULL)::int +
        (presupuesto_id IS NOT NULL)::int +
        (evento_id IS NOT NULL)::int = 1
    ),
    CONSTRAINT ck_hc_tipo_cambio CHECK (tipo_cambio IN ('estado', 'campo', 'creacion', 'eliminacion', 'restauracion')),
    CONSTRAINT ck_hc_campo CHECK (
        tipo_cambio IN ('creacion', 'eliminacion', 'restauracion') OR campo IS NOT NULL
    ),
    CONSTRAINT ck_hc_origen CHECK (origen IN ('usuario', 'ia', 'automatizacion', 'webhook', 'api', 'sistema'))
);

COMMENT ON TABLE historial_cambios IS 'Auditoría unificada. El historial de estados es un caso particular (tipo_cambio=estado, campo=estado). Un UPDATE que toca N campos genera N filas con el mismo batch_id. valor_anterior/valor_nuevo son TEXT: común denominador de cualquier tipo de columna auditada. Tabla INSERT-only, nunca se actualiza ni borra una fila.';
COMMENT ON COLUMN historial_cambios.batch_id IS 'Agrupa todas las filas generadas por un mismo guardado/UPDATE.';
COMMENT ON COLUMN historial_cambios.origen   IS 'Desde dónde se originó el cambio. usuario_id responde QUIÉN, origen responde CÓMO.';


-- =============================================================================
-- MOTOR DE REGLAS DE AUTOMATIZACIÓN (modelo, sin lógica en la BD)
-- =============================================================================

CREATE TABLE reglas_automatizacion (
    id                  UUID            NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id        UUID            NOT NULL,
    nombre              TEXT            NOT NULL,
    descripcion         TEXT            NULL,
    evento_disparador   TEXT            NOT NULL,
    entidad_objetivo    TEXT            NOT NULL,
    condicion           JSONB           NULL,
    tipo_accion         TEXT            NOT NULL,
    parametros_accion   JSONB           NULL,
    modo_ejecucion      TEXT            NOT NULL DEFAULT 'cola',
    max_reintentos      INTEGER         NOT NULL DEFAULT 3,
    activa              BOOLEAN         NOT NULL DEFAULT TRUE,
    prioridad           INTEGER         NOT NULL DEFAULT 0,
    created_by          UUID            NULL,
    updated_by          UUID            NULL,
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT ck_ra_entidad CHECK (entidad_objetivo IN (
        'proceso_comercial', 'comparativa', 'orden_compra', 'presupuesto',
        'evento', 'extraction_result', 'entrega'
    )),
    CONSTRAINT ck_ra_tipo_accion CHECK (tipo_accion IN (
        'crear_evento', 'crear_oc', 'enviar_notificacion', 'enviar_email',
        'enviar_whatsapp', 'ejecutar_agente_ia', 'cambiar_estado', 'webhook'
    )),
    CONSTRAINT ck_ra_modo CHECK (modo_ejecucion IN ('inmediato', 'cola')),
    CONSTRAINT ck_ra_reintentos CHECK (max_reintentos >= 0 AND max_reintentos <= 10),
    CONSTRAINT ck_ra_prioridad CHECK (prioridad >= 0)
);

COMMENT ON TABLE reglas_automatizacion IS 'Reglas "cuando ocurre X → ejecutar Y". Sin versionado (deliberado: no hay reglas en producción para justificarlo — acciones_ejecutadas.regla_id ya apunta a la FILA de la regla, así que agregar versionado después no requiere migrar datos).';
COMMENT ON COLUMN reglas_automatizacion.modo_ejecucion IS 'inmediato: el backend ejecuta sincrónicamente. cola: se inserta en acciones_ejecutadas con estado=pendiente y lo toma un worker.';


-- =============================================================================
-- ACCIONES EJECUTADAS (cola + log + métricas)
-- =============================================================================

CREATE TABLE acciones_ejecutadas (
    id                      UUID            NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id            UUID            NOT NULL,
    regla_id                UUID            NULL,
    proceso_comercial_id    UUID            NULL,
    comparativa_id          UUID            NULL,
    orden_compra_id         UUID            NULL,
    presupuesto_id          UUID            NULL,
    evento_id               UUID            NULL,
    tipo_accion             TEXT            NOT NULL,
    estado                  TEXT            NOT NULL DEFAULT 'pendiente',
    resultado               JSONB           NULL,
    error_msg               TEXT            NULL,
    intentos                INTEGER         NOT NULL DEFAULT 0,
    -- métricas
    iniciado_at             TIMESTAMPTZ     NULL,
    finalizado_at           TIMESTAMPTZ     NULL,
    duracion_ms             INTEGER         NULL,
    proximo_intento_at      TIMESTAMPTZ     NULL,
    ejecutado_at            TIMESTAMPTZ     NULL,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT ck_ae_estado CHECK (estado IN ('pendiente', 'ejecutando', 'completada', 'fallida', 'cancelada')),
    CONSTRAINT ck_ae_una_entidad CHECK (
        (proceso_comercial_id IS NOT NULL)::int +
        (comparativa_id IS NOT NULL)::int +
        (orden_compra_id IS NOT NULL)::int +
        (presupuesto_id IS NOT NULL)::int +
        (evento_id IS NOT NULL)::int = 1
    ),
    CONSTRAINT ck_ae_duracion CHECK (duracion_ms IS NULL OR duracion_ms >= 0),
    CONSTRAINT ck_ae_intentos CHECK (intentos >= 0),
    CONSTRAINT ck_ae_fechas CHECK (
        finalizado_at IS NULL OR iniciado_at IS NULL OR finalizado_at >= iniciado_at
    )
);

COMMENT ON TABLE acciones_ejecutadas IS 'Log de acciones disparadas por reglas. estado=pendiente permite que un worker las procese; completada/fallida evita re-ejecución.';
COMMENT ON COLUMN acciones_ejecutadas.duracion_ms        IS 'Duración de la ejecución en milisegundos, completada por el backend al terminar. Permite medir rendimiento de agentes/automatizaciones.';
COMMENT ON COLUMN acciones_ejecutadas.proximo_intento_at IS 'Cuándo reintentar si falló (backoff exponencial). El worker levanta pendientes con proximo_intento_at <= NOW().';


-- =============================================================================
-- ALIAS DE PROVEEDORES (espejo de cliente_producto_alias)
-- =============================================================================

CREATE TABLE proveedor_producto_alias (
    id                          UUID            NOT NULL DEFAULT gen_random_uuid(),
    proveedor_id                UUID            NOT NULL,
    drogueria_id                UUID            NOT NULL,
    producto_id                 UUID            NOT NULL,
    descripcion_original        TEXT            NOT NULL,
    descripcion_normalizada     TEXT            NOT NULL,
    veces_usado                 INTEGER         NOT NULL DEFAULT 1,
    ultimo_uso_at               TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    vigente                     BOOLEAN         NOT NULL DEFAULT TRUE,
    creado_por                  UUID            NULL,
    created_at                  TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at                  TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT ck_ppa_veces CHECK (veces_usado >= 0)
);

COMMENT ON TABLE proveedor_producto_alias IS 'Memoria de matching descripción→producto por PROVEEDOR (espejo de cliente_producto_alias). Distintos proveedores nombran el mismo producto de formas diferentes; mejora el matching de comparativas.';


-- =============================================================================
-- CENTRO DE NOTIFICACIONES (separado de eventos: evento=trabajo, notificación=aviso)
-- =============================================================================

CREATE TABLE notificaciones (
    id                      UUID            NOT NULL DEFAULT gen_random_uuid(),
    drogueria_id            UUID            NOT NULL,
    destinatario_id         UUID            NOT NULL,
    tipo                    TEXT            NOT NULL,
    titulo                  TEXT            NOT NULL,
    mensaje                 TEXT            NULL,
    prioridad               TEXT            NOT NULL DEFAULT 'media',
    url_destino             TEXT            NULL,
    origen                  TEXT            NOT NULL DEFAULT 'sistema',
    proceso_comercial_id    UUID            NULL,
    comparativa_id          UUID            NULL,
    orden_compra_id         UUID            NULL,
    presupuesto_id          UUID            NULL,
    evento_id               UUID            NULL,
    accion_ejecutada_id     UUID            NULL,
    leida_at                TIMESTAMPTZ     NULL,
    archivada_at            TIMESTAMPTZ     NULL,
    metadata                JSONB           NULL,
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    -- 'pcp_cerrada' agregado por gestor-pcp PR11 (0013_pcp_notificacion_tipo.sql,
    -- tasks.md 11.9, design.md D10) -- feedback loop Comercial, Fase B.
    CONSTRAINT ck_notif_tipo CHECK (tipo IN (
        'oc_creada', 'evento_vencido', 'evento_asignado', 'ia_completada',
        'error_automatizacion', 'comparativa_disponible', 'presupuesto_aprobado',
        'presupuesto_pendiente', 'proceso_por_vencer', 'entrega_atrasada',
        'precio_por_vencer', 'sistema', 'otro', 'pcp_cerrada', 'formato_sin_clasificar'
    )),  -- 0057: formato_sin_clasificar (comparativas 3.9b)
    CONSTRAINT ck_notif_prioridad CHECK (prioridad IN ('baja', 'media', 'alta', 'urgente')),
    CONSTRAINT ck_notif_origen CHECK (origen IN ('usuario', 'ia', 'automatizacion', 'webhook', 'api', 'sistema'))
);

COMMENT ON TABLE notificaciones IS 'Centro de notificaciones. Un EVENTO es trabajo (tiene responsable, fechas, estado); una NOTIFICACIÓN es un aviso (se lee y se archiva). Las entregas por canal viven en notificacion_entregas.';

CREATE TABLE notificacion_entregas (
    id                  UUID            NOT NULL DEFAULT gen_random_uuid(),
    notificacion_id     UUID            NOT NULL,
    drogueria_id        UUID            NOT NULL,
    canal               TEXT            NOT NULL,
    estado              TEXT            NOT NULL DEFAULT 'pendiente',
    destino             TEXT            NULL,
    proveedor_externo   TEXT            NULL,
    referencia_externa  TEXT            NULL,
    intentos            INTEGER         NOT NULL DEFAULT 0,
    enviado_at          TIMESTAMPTZ     NULL,
    error_msg           TEXT            NULL,
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_notif_canal UNIQUE (notificacion_id, canal),
    CONSTRAINT ck_ne_canal CHECK (canal IN ('web', 'email', 'whatsapp', 'sms', 'push', 'webhook')),
    CONSTRAINT ck_ne_estado CHECK (estado IN ('pendiente', 'enviando', 'enviada', 'fallida', 'cancelada')),
    CONSTRAINT ck_ne_intentos CHECK (intentos >= 0)
);

COMMENT ON TABLE notificacion_entregas IS 'Una fila por canal de envío. Permite que la misma notificación esté leída en la web, enviada por mail y fallida en WhatsApp, cada una con su estado.';

CREATE TABLE notificacion_preferencias (
    id                  UUID            NOT NULL DEFAULT gen_random_uuid(),
    usuario_id          UUID            NOT NULL,
    drogueria_id        UUID            NOT NULL,
    tipo                TEXT            NOT NULL,
    canal               TEXT            NOT NULL,
    habilitada          BOOLEAN         NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    PRIMARY KEY (id),
    CONSTRAINT uq_notif_pref UNIQUE (usuario_id, tipo, canal),
    CONSTRAINT ck_np_canal CHECK (canal IN ('web', 'email', 'whatsapp', 'sms', 'push', 'webhook'))
);

COMMENT ON TABLE notificacion_preferencias IS 'Qué notificaciones quiere recibir cada usuario y por qué canal. Sin fila = default del backend.';


-- =============================================================================
-- FOREIGN KEYS
-- =============================================================================

ALTER TABLE droguerias                  ADD CONSTRAINT fk_drog_plan   FOREIGN KEY (plan_id)      REFERENCES planes (id);
ALTER TABLE clientes                    ADD CONSTRAINT fk_cli_drog    FOREIGN KEY (drogueria_id) REFERENCES droguerias (id);
ALTER TABLE cliente_observaciones       ADD CONSTRAINT fk_cobs_cli    FOREIGN KEY (cliente_id)   REFERENCES clientes (id) ON DELETE CASCADE;
ALTER TABLE cliente_observaciones       ADD CONSTRAINT fk_cobs_drog   FOREIGN KEY (drogueria_id) REFERENCES droguerias (id);
ALTER TABLE cliente_formato_documentos  ADD CONSTRAINT fk_cfmt_cli    FOREIGN KEY (cliente_id)   REFERENCES clientes (id) ON DELETE CASCADE;
ALTER TABLE cliente_formato_documentos  ADD CONSTRAINT fk_cfmt_drog   FOREIGN KEY (drogueria_id) REFERENCES droguerias (id);
ALTER TABLE proveedores                 ADD CONSTRAINT fk_prov_drog   FOREIGN KEY (drogueria_id) REFERENCES droguerias (id);

ALTER TABLE categorias                  ADD CONSTRAINT fk_cat_drog    FOREIGN KEY (drogueria_id) REFERENCES droguerias (id);
ALTER TABLE productos                   ADD CONSTRAINT fk_prod_drog   FOREIGN KEY (drogueria_id) REFERENCES droguerias (id);
ALTER TABLE productos                   ADD CONSTRAINT fk_prod_cat    FOREIGN KEY (categoria_id) REFERENCES categorias (id);
ALTER TABLE costos_productos            ADD CONSTRAINT fk_cost_prod   FOREIGN KEY (producto_id)  REFERENCES productos (id) ON DELETE CASCADE;
ALTER TABLE costos_productos            ADD CONSTRAINT fk_cost_drog   FOREIGN KEY (drogueria_id) REFERENCES droguerias (id);
ALTER TABLE stock_productos             ADD CONSTRAINT fk_stock_prod  FOREIGN KEY (producto_id)  REFERENCES productos (id) ON DELETE CASCADE;
ALTER TABLE stock_productos             ADD CONSTRAINT fk_stock_drog  FOREIGN KEY (drogueria_id) REFERENCES droguerias (id);
ALTER TABLE cliente_producto_alias      ADD CONSTRAINT fk_alias_cli   FOREIGN KEY (cliente_id, drogueria_id) REFERENCES clientes (id, drogueria_id) ON DELETE CASCADE;
ALTER TABLE cliente_producto_alias      ADD CONSTRAINT fk_alias_prod  FOREIGN KEY (producto_id)  REFERENCES productos (id);
ALTER TABLE precios_proveedor           ADD CONSTRAINT fk_pp_drog     FOREIGN KEY (drogueria_id) REFERENCES droguerias (id);
ALTER TABLE precios_proveedor           ADD CONSTRAINT fk_pp_prov     FOREIGN KEY (proveedor_id) REFERENCES proveedores (id);
ALTER TABLE precios_proveedor           ADD CONSTRAINT fk_pp_prod     FOREIGN KEY (producto_id)  REFERENCES productos (id);
ALTER TABLE precios_proveedor           ADD CONSTRAINT fk_pp_item     FOREIGN KEY (item_proceso_id) REFERENCES items_proceso (id) ON DELETE CASCADE;

ALTER TABLE procesos_comerciales        ADD CONSTRAINT fk_proc_drog   FOREIGN KEY (drogueria_id) REFERENCES droguerias (id);
ALTER TABLE procesos_comerciales        ADD CONSTRAINT fk_proc_cli    FOREIGN KEY (cliente_id)   REFERENCES clientes (id);
ALTER TABLE procesos_comerciales        ADD CONSTRAINT fk_proc_cat    FOREIGN KEY (categoria_id) REFERENCES categorias (id);

ALTER TABLE processing_sessions         ADD CONSTRAINT fk_ps_drog     FOREIGN KEY (drogueria_id)         REFERENCES droguerias (id);
ALTER TABLE processing_sessions         ADD CONSTRAINT fk_ps_proc     FOREIGN KEY (proceso_comercial_id) REFERENCES procesos_comerciales (id);
ALTER TABLE processing_sessions         ADD CONSTRAINT fk_ps_fmt      FOREIGN KEY (formato_usado_id)     REFERENCES cliente_formato_documentos (id);
ALTER TABLE extraction_results          ADD CONSTRAINT fk_er_sess     FOREIGN KEY (session_id)           REFERENCES processing_sessions (id);
ALTER TABLE extraction_results          ADD CONSTRAINT fk_er_drog     FOREIGN KEY (drogueria_id)         REFERENCES droguerias (id);
ALTER TABLE extraction_results          ADD CONSTRAINT fk_er_proc     FOREIGN KEY (proceso_comercial_id) REFERENCES procesos_comerciales (id);
ALTER TABLE chunk_results               ADD CONSTRAINT fk_ch_sess     FOREIGN KEY (session_id, drogueria_id) REFERENCES processing_sessions (id, drogueria_id) ON DELETE CASCADE;
-- 0051: el formato reconocido, en la misma droguería; borrar el formato solo limpia la columna.
ALTER TABLE processing_sessions         ADD CONSTRAINT fk_ps_fdoc     FOREIGN KEY (formato_documento_id, drogueria_id) REFERENCES formatos_documento (id, drogueria_id) ON DELETE SET NULL (formato_documento_id);
ALTER TABLE extraccion_correcciones     ADD CONSTRAINT fk_ecorr_fdoc  FOREIGN KEY (formato_id, drogueria_id) REFERENCES formatos_documento (id, drogueria_id) ON DELETE SET NULL (formato_id);

ALTER TABLE items_proceso               ADD CONSTRAINT fk_ip_proc     FOREIGN KEY (proceso_comercial_id, drogueria_id) REFERENCES procesos_comerciales (id, drogueria_id) ON DELETE CASCADE;
ALTER TABLE items_proceso               ADD CONSTRAINT fk_ip_extr     FOREIGN KEY (extraction_id)        REFERENCES extraction_results (id);
ALTER TABLE items_proceso               ADD CONSTRAINT fk_ip_prod     FOREIGN KEY (producto_id)          REFERENCES productos (id);
ALTER TABLE items_proceso               ADD CONSTRAINT fk_ip_alias    FOREIGN KEY (alias_id)             REFERENCES cliente_producto_alias (id);
ALTER TABLE matching_candidatos         ADD CONSTRAINT fk_mc_item     FOREIGN KEY (item_proceso_id, drogueria_id) REFERENCES items_proceso (id, drogueria_id) ON DELETE CASCADE;
ALTER TABLE matching_candidatos         ADD CONSTRAINT fk_mc_prod     FOREIGN KEY (producto_id)          REFERENCES productos (id);

ALTER TABLE reglas_pricing              ADD CONSTRAINT fk_rp_drog     FOREIGN KEY (drogueria_id) REFERENCES droguerias (id);
ALTER TABLE reglas_pricing              ADD CONSTRAINT fk_rp_cli      FOREIGN KEY (cliente_id)   REFERENCES clientes (id);
ALTER TABLE reglas_pricing              ADD CONSTRAINT fk_rp_cat      FOREIGN KEY (categoria_id) REFERENCES categorias (id);

ALTER TABLE presupuestos                ADD CONSTRAINT fk_pre_proc    FOREIGN KEY (proceso_comercial_id) REFERENCES procesos_comerciales (id);
ALTER TABLE presupuestos                ADD CONSTRAINT fk_pre_drog    FOREIGN KEY (drogueria_id)         REFERENCES droguerias (id);
ALTER TABLE presupuesto_items           ADD CONSTRAINT fk_pi_pre      FOREIGN KEY (presupuesto_id, drogueria_id) REFERENCES presupuestos (id, drogueria_id) ON DELETE CASCADE;
ALTER TABLE presupuesto_items           ADD CONSTRAINT fk_pi_item     FOREIGN KEY (item_proceso_id)      REFERENCES items_proceso (id);
ALTER TABLE presupuesto_items           ADD CONSTRAINT fk_pi_prod     FOREIGN KEY (producto_id)          REFERENCES productos (id);
ALTER TABLE presupuesto_items           ADD CONSTRAINT fk_pi_regla    FOREIGN KEY (regla_pricing_id)     REFERENCES reglas_pricing (id);
ALTER TABLE presupuesto_items           ADD CONSTRAINT fk_pi_pp       FOREIGN KEY (precio_proveedor_id)  REFERENCES precios_proveedor (id);

ALTER TABLE comparativas                ADD CONSTRAINT fk_comp_proc   FOREIGN KEY (proceso_comercial_id) REFERENCES procesos_comerciales (id);
ALTER TABLE comparativas                ADD CONSTRAINT fk_comp_drog   FOREIGN KEY (drogueria_id)         REFERENCES droguerias (id);
ALTER TABLE comparativas                ADD CONSTRAINT fk_comp_extr   FOREIGN KEY (extraction_id)        REFERENCES extraction_results (id);
ALTER TABLE comparativas                ADD CONSTRAINT fk_comp_reempl FOREIGN KEY (reemplaza_id)         REFERENCES comparativas (id);
ALTER TABLE ofertas_items               ADD CONSTRAINT fk_oi_comp     FOREIGN KEY (comparativa_id, drogueria_id) REFERENCES comparativas (id, drogueria_id) ON DELETE CASCADE;
ALTER TABLE ofertas_items               ADD CONSTRAINT fk_oi_item     FOREIGN KEY (item_proceso_id)      REFERENCES items_proceso (id);
ALTER TABLE ofertas_items               ADD CONSTRAINT fk_oi_prov     FOREIGN KEY (proveedor_id)         REFERENCES proveedores (id);

ALTER TABLE ordenes_compra              ADD CONSTRAINT fk_oc_proc     FOREIGN KEY (proceso_comercial_id) REFERENCES procesos_comerciales (id);
ALTER TABLE ordenes_compra              ADD CONSTRAINT fk_oc_cli      FOREIGN KEY (cliente_id)           REFERENCES clientes (id);
ALTER TABLE ordenes_compra              ADD CONSTRAINT fk_oc_drog     FOREIGN KEY (drogueria_id)         REFERENCES droguerias (id);
ALTER TABLE ordenes_compra              ADD CONSTRAINT fk_oc_extr     FOREIGN KEY (extraction_id)        REFERENCES extraction_results (id);
ALTER TABLE ordenes_compra              ADD CONSTRAINT fk_oc_reempl   FOREIGN KEY (reemplaza_id)         REFERENCES ordenes_compra (id);
ALTER TABLE ordenes_compra              ADD CONSTRAINT fk_oc_exportadopor FOREIGN KEY (exportado_por)    REFERENCES usuarios (id);  -- 0032
ALTER TABLE oc_items                    ADD CONSTRAINT fk_oci_oc      FOREIGN KEY (orden_compra_id, drogueria_id) REFERENCES ordenes_compra (id, drogueria_id) ON DELETE CASCADE;
ALTER TABLE oc_items                    ADD CONSTRAINT fk_oci_oferta  FOREIGN KEY (oferta_item_id)       REFERENCES ofertas_items (id);
ALTER TABLE oc_items                    ADD CONSTRAINT fk_oci_prod    FOREIGN KEY (producto_id)          REFERENCES productos (id);
ALTER TABLE entregas_oc                 ADD CONSTRAINT fk_eoc_oc      FOREIGN KEY (orden_compra_id, drogueria_id) REFERENCES ordenes_compra (id, drogueria_id) ON DELETE CASCADE;
ALTER TABLE entregas_oc_items           ADD CONSTRAINT fk_eoci_ent    FOREIGN KEY (entrega_oc_id, drogueria_id) REFERENCES entregas_oc (id, drogueria_id) ON DELETE CASCADE;
ALTER TABLE entregas_oc_items           ADD CONSTRAINT fk_eoci_oci    FOREIGN KEY (oc_item_id)           REFERENCES oc_items (id);

ALTER TABLE compras_proveedor           ADD CONSTRAINT fk_cp_drog     FOREIGN KEY (drogueria_id)         REFERENCES droguerias (id);
ALTER TABLE compras_proveedor           ADD CONSTRAINT fk_cp_prov     FOREIGN KEY (proveedor_id)         REFERENCES proveedores (id);
ALTER TABLE compras_proveedor           ADD CONSTRAINT fk_cp_prod     FOREIGN KEY (producto_id)          REFERENCES productos (id);
ALTER TABLE compras_proveedor           ADD CONSTRAINT fk_cp_proc     FOREIGN KEY (proceso_comercial_id) REFERENCES procesos_comerciales (id);
ALTER TABLE compras_proveedor           ADD CONSTRAINT fk_cp_oci      FOREIGN KEY (oc_item_id)           REFERENCES oc_items (id);
ALTER TABLE compras_proveedor           ADD CONSTRAINT fk_cp_pp       FOREIGN KEY (precio_proveedor_id)  REFERENCES precios_proveedor (id);

-- Eventos, automatizaciones, notificaciones: FKs que NO dependen de "usuarios"
-- (usuarios se crea en rls_final.sql; las FKs hacia usuarios están ahí también,
-- en una sección aparte que corre después de crear esa tabla).
ALTER TABLE eventos                     ADD CONSTRAINT fk_ev_drog     FOREIGN KEY (drogueria_id)         REFERENCES droguerias (id);
ALTER TABLE eventos                     ADD CONSTRAINT fk_ev_proc     FOREIGN KEY (proceso_comercial_id) REFERENCES procesos_comerciales (id);
ALTER TABLE eventos                     ADD CONSTRAINT fk_ev_comp     FOREIGN KEY (comparativa_id)       REFERENCES comparativas (id);
ALTER TABLE eventos                     ADD CONSTRAINT fk_ev_oc       FOREIGN KEY (orden_compra_id)      REFERENCES ordenes_compra (id);
ALTER TABLE eventos                     ADD CONSTRAINT fk_ev_cli      FOREIGN KEY (cliente_id)           REFERENCES clientes (id);
ALTER TABLE eventos                     ADD CONSTRAINT fk_ev_prov     FOREIGN KEY (proveedor_id)         REFERENCES proveedores (id);
ALTER TABLE eventos                     ADD CONSTRAINT fk_ev_depende  FOREIGN KEY (depende_de_id)        REFERENCES eventos (id);
ALTER TABLE eventos                     ADD CONSTRAINT fk_ev_recurr   FOREIGN KEY (evento_recurrente_id) REFERENCES eventos_recurrentes (id);
ALTER TABLE eventos                     ADD CONSTRAINT fk_ev_regla    FOREIGN KEY (regla_automatizacion_id) REFERENCES reglas_automatizacion (id);

ALTER TABLE eventos_recurrentes         ADD CONSTRAINT fk_evr_drog    FOREIGN KEY (drogueria_id) REFERENCES droguerias (id);
ALTER TABLE eventos_recurrentes         ADD CONSTRAINT fk_evr_cli     FOREIGN KEY (cliente_id)   REFERENCES clientes (id);
ALTER TABLE eventos_recurrentes         ADD CONSTRAINT fk_evr_prov    FOREIGN KEY (proveedor_id) REFERENCES proveedores (id);

ALTER TABLE historial_cambios           ADD CONSTRAINT fk_hc_drog     FOREIGN KEY (drogueria_id)         REFERENCES droguerias (id);
ALTER TABLE historial_cambios           ADD CONSTRAINT fk_hc_proc     FOREIGN KEY (proceso_comercial_id) REFERENCES procesos_comerciales (id);
ALTER TABLE historial_cambios           ADD CONSTRAINT fk_hc_comp     FOREIGN KEY (comparativa_id)       REFERENCES comparativas (id);
ALTER TABLE historial_cambios           ADD CONSTRAINT fk_hc_oc       FOREIGN KEY (orden_compra_id)      REFERENCES ordenes_compra (id);
ALTER TABLE historial_cambios           ADD CONSTRAINT fk_hc_pre      FOREIGN KEY (presupuesto_id)       REFERENCES presupuestos (id);
ALTER TABLE historial_cambios           ADD CONSTRAINT fk_hc_ev       FOREIGN KEY (evento_id)            REFERENCES eventos (id);

ALTER TABLE reglas_automatizacion       ADD CONSTRAINT fk_ra_drog     FOREIGN KEY (drogueria_id) REFERENCES droguerias (id);

ALTER TABLE acciones_ejecutadas         ADD CONSTRAINT fk_ae_drog     FOREIGN KEY (drogueria_id)         REFERENCES droguerias (id);
ALTER TABLE acciones_ejecutadas         ADD CONSTRAINT fk_ae_regla    FOREIGN KEY (regla_id)             REFERENCES reglas_automatizacion (id);
ALTER TABLE acciones_ejecutadas         ADD CONSTRAINT fk_ae_proc     FOREIGN KEY (proceso_comercial_id) REFERENCES procesos_comerciales (id);
ALTER TABLE acciones_ejecutadas         ADD CONSTRAINT fk_ae_comp     FOREIGN KEY (comparativa_id)       REFERENCES comparativas (id);
ALTER TABLE acciones_ejecutadas         ADD CONSTRAINT fk_ae_oc       FOREIGN KEY (orden_compra_id)      REFERENCES ordenes_compra (id);
ALTER TABLE acciones_ejecutadas         ADD CONSTRAINT fk_ae_pre      FOREIGN KEY (presupuesto_id)       REFERENCES presupuestos (id);
ALTER TABLE acciones_ejecutadas         ADD CONSTRAINT fk_ae_ev       FOREIGN KEY (evento_id)            REFERENCES eventos (id);

ALTER TABLE proveedor_producto_alias    ADD CONSTRAINT fk_ppa_prov    FOREIGN KEY (proveedor_id, drogueria_id) REFERENCES proveedores (id, drogueria_id) ON DELETE CASCADE;
ALTER TABLE proveedor_producto_alias    ADD CONSTRAINT fk_ppa_prod    FOREIGN KEY (producto_id) REFERENCES productos (id);

ALTER TABLE notificaciones              ADD CONSTRAINT fk_no_drog     FOREIGN KEY (drogueria_id)         REFERENCES droguerias (id);
ALTER TABLE notificaciones              ADD CONSTRAINT fk_no_proc     FOREIGN KEY (proceso_comercial_id) REFERENCES procesos_comerciales (id);
ALTER TABLE notificaciones              ADD CONSTRAINT fk_no_comp     FOREIGN KEY (comparativa_id)       REFERENCES comparativas (id);
ALTER TABLE notificaciones              ADD CONSTRAINT fk_no_oc       FOREIGN KEY (orden_compra_id)      REFERENCES ordenes_compra (id);
ALTER TABLE notificaciones              ADD CONSTRAINT fk_no_pre      FOREIGN KEY (presupuesto_id)       REFERENCES presupuestos (id);
ALTER TABLE notificaciones              ADD CONSTRAINT fk_no_ev       FOREIGN KEY (evento_id)            REFERENCES eventos (id);
ALTER TABLE notificaciones              ADD CONSTRAINT fk_no_accion   FOREIGN KEY (accion_ejecutada_id)  REFERENCES acciones_ejecutadas (id);

ALTER TABLE notificacion_entregas       ADD CONSTRAINT fk_ne_notif    FOREIGN KEY (notificacion_id) REFERENCES notificaciones (id) ON DELETE CASCADE;
ALTER TABLE notificacion_entregas       ADD CONSTRAINT fk_ne_drog     FOREIGN KEY (drogueria_id)    REFERENCES droguerias (id);

ALTER TABLE notificacion_preferencias   ADD CONSTRAINT fk_np_drog     FOREIGN KEY (drogueria_id) REFERENCES droguerias (id);


-- =============================================================================
-- ÍNDICES
-- =============================================================================

CREATE INDEX idx_clientes_drog          ON clientes (drogueria_id);
CREATE INDEX idx_cobs_cliente           ON cliente_observaciones (cliente_id, created_at DESC);
CREATE INDEX idx_cfmt_cliente           ON cliente_formato_documentos (cliente_id, doc_type) WHERE activo = TRUE;
CREATE INDEX idx_prov_drog              ON proveedores (drogueria_id);
CREATE INDEX idx_prov_compra            ON proveedores (drogueria_id) WHERE es_proveedor_compra = TRUE;

CREATE INDEX idx_cat_drog               ON categorias (drogueria_id) WHERE activa = TRUE;
CREATE INDEX idx_prod_drog              ON productos (drogueria_id);
CREATE INDEX idx_prod_codigo            ON productos (drogueria_id, codigo_interno);
CREATE INDEX idx_prod_cat               ON productos (categoria_id) WHERE activo = TRUE;
CREATE INDEX idx_cost_prod              ON costos_productos (producto_id);
CREATE INDEX idx_cost_vigente           ON costos_productos (producto_id) WHERE fecha_hasta IS NULL;
CREATE INDEX idx_stock_prod             ON stock_productos (producto_id);
CREATE INDEX idx_alias_busq             ON cliente_producto_alias (cliente_id, descripcion_normalizada) WHERE vigente = TRUE;
CREATE INDEX idx_alias_prod             ON cliente_producto_alias (producto_id);
CREATE INDEX idx_pp_prod                ON precios_proveedor (producto_id) WHERE activa = TRUE;
CREATE INDEX idx_pp_item                ON precios_proveedor (item_proceso_id) WHERE item_proceso_id IS NOT NULL;
CREATE INDEX idx_pp_vigentes            ON precios_proveedor (producto_id, mantenimiento_hasta) WHERE activa = TRUE;

CREATE INDEX idx_proc_drog              ON procesos_comerciales (drogueria_id);
CREATE INDEX idx_proc_cli               ON procesos_comerciales (cliente_id);
CREATE INDEX idx_proc_clase             ON procesos_comerciales (drogueria_id, clase);
CREATE INDEX idx_proc_estado            ON procesos_comerciales (estado);
CREATE INDEX idx_proc_venc              ON procesos_comerciales (vencimiento) WHERE vencimiento IS NOT NULL;

CREATE INDEX idx_ps_drog                ON processing_sessions (drogueria_id);
CREATE INDEX idx_ps_proc                ON processing_sessions (proceso_comercial_id);
CREATE INDEX idx_er_drog                ON extraction_results (drogueria_id);
CREATE INDEX idx_er_proc                ON extraction_results (proceso_comercial_id);
CREATE INDEX idx_er_sin_validar         ON extraction_results (drogueria_id, created_at DESC) WHERE validado = FALSE;
CREATE INDEX idx_ch_sess                ON chunk_results (session_id);

CREATE INDEX idx_ip_proc                ON items_proceso (proceso_comercial_id);
CREATE INDEX idx_ip_prod                ON items_proceso (producto_id) WHERE producto_id IS NOT NULL;
CREATE INDEX idx_ip_matching            ON items_proceso (proceso_comercial_id, estado_matching);
CREATE INDEX idx_mc_item                ON matching_candidatos (item_proceso_id);

CREATE INDEX idx_rp_drog                ON reglas_pricing (drogueria_id, prioridad DESC) WHERE activa = TRUE;
CREATE INDEX idx_pre_proc               ON presupuestos (proceso_comercial_id);
CREATE INDEX idx_pre_estado             ON presupuestos (estado);
CREATE INDEX idx_pi_pre                 ON presupuesto_items (presupuesto_id);
CREATE INDEX idx_pi_item                ON presupuesto_items (item_proceso_id);

CREATE INDEX idx_comp_proc              ON comparativas (proceso_comercial_id);
CREATE INDEX idx_comp_vigente           ON comparativas (proceso_comercial_id) WHERE es_vigente = TRUE;
CREATE INDEX idx_oi_comp                ON ofertas_items (comparativa_id);
CREATE INDEX idx_oi_item                ON ofertas_items (item_proceso_id);
CREATE INDEX idx_oi_adjudicada          ON ofertas_items (adjudicada);
CREATE INDEX idx_oi_estimada            ON ofertas_items (adjudicacion_estimada);
CREATE INDEX idx_oi_propia              ON ofertas_items (es_drogueria_propia);
CREATE INDEX idx_oi_sin_match           ON ofertas_items (proveedor) WHERE proveedor_id IS NULL AND es_drogueria_propia = FALSE;

CREATE INDEX idx_oc_proc                ON ordenes_compra (proceso_comercial_id);
CREATE INDEX idx_oc_estado              ON ordenes_compra (estado);
CREATE INDEX idx_oc_vigente             ON ordenes_compra (proceso_comercial_id) WHERE es_vigente = TRUE;
-- 0025: reemplaza a uq_oc (numero_oc, version_numero) GLOBAL. Un índice único
-- parcial por ruta de anclaje: dos clientes distintos pueden numerar sus OC
-- igual, y ck_oc_anclaje garantiza que cliente_id IS NULL implica
-- proceso_comercial_id IS NOT NULL dentro de uq_oc_por_proceso.
CREATE UNIQUE INDEX uq_oc_por_cliente   ON ordenes_compra (drogueria_id, cliente_id, numero_oc, version_numero)
    WHERE cliente_id IS NOT NULL;
CREATE UNIQUE INDEX uq_oc_por_proceso   ON ordenes_compra (drogueria_id, proceso_comercial_id, numero_oc, version_numero)
    WHERE cliente_id IS NULL;
CREATE INDEX idx_oci_oc                 ON oc_items (orden_compra_id);
CREATE INDEX idx_oci_prod               ON oc_items (producto_id) WHERE producto_id IS NOT NULL;
CREATE INDEX idx_eoc_oc                 ON entregas_oc (orden_compra_id);
CREATE INDEX idx_eoc_estado             ON entregas_oc (estado);
CREATE INDEX idx_eoci_ent               ON entregas_oc_items (entrega_oc_id);
CREATE INDEX idx_eoci_lote              ON entregas_oc_items (lote) WHERE lote IS NOT NULL;
-- uq_oca (arriba) ES el índice del nivel 1 (igualdad exacta). Este otro existe
-- solo para listar/limpiar los alias de un cliente dado (0025).
CREATE INDEX idx_oca_cliente            ON oc_cliente_alias (drogueria_id, cliente_id);
-- 0025 (D13): parcial, solo indexa las filas agrupadas (minoría). El acceso es
-- siempre "dame los miembros de este grupo".
CREATE INDEX idx_er_grupo               ON extraction_results (grupo_id) WHERE grupo_id IS NOT NULL;

CREATE INDEX idx_cp_prov                ON compras_proveedor (proveedor_id);
CREATE INDEX idx_cp_prod                ON compras_proveedor (producto_id);
CREATE INDEX idx_cp_proc                ON compras_proveedor (proceso_comercial_id) WHERE proceso_comercial_id IS NOT NULL;

-- Índices adicionales sobre columnas de FK que quedaron sin cubrir arriba.
-- Postgres no indexa FKs automáticamente; sin esto, los JOIN contra estas
-- columnas (incluidas las políticas RLS con EXISTS(...JOIN...)) escanean
-- la tabla completa a medida que crece.
CREATE INDEX idx_cobs_drog      ON cliente_observaciones (drogueria_id);
CREATE INDEX idx_cfmt_drog      ON cliente_formato_documentos (drogueria_id);
CREATE INDEX idx_cost_drog      ON costos_productos (drogueria_id);
CREATE INDEX idx_stock_drog     ON stock_productos (drogueria_id);
CREATE INDEX idx_pp_drog        ON precios_proveedor (drogueria_id);
CREATE INDEX idx_pp_prov        ON precios_proveedor (proveedor_id);
CREATE INDEX idx_proc_categoria ON procesos_comerciales (categoria_id) WHERE categoria_id IS NOT NULL;
CREATE INDEX idx_ps_formato     ON processing_sessions (formato_usado_id) WHERE formato_usado_id IS NOT NULL;
CREATE INDEX idx_er_session     ON extraction_results (session_id) WHERE session_id IS NOT NULL;
CREATE INDEX idx_ip_extraction  ON items_proceso (extraction_id) WHERE extraction_id IS NOT NULL;
CREATE INDEX idx_ip_alias       ON items_proceso (alias_id) WHERE alias_id IS NOT NULL;
CREATE INDEX idx_mc_producto    ON matching_candidatos (producto_id);
CREATE INDEX idx_rp_cliente     ON reglas_pricing (cliente_id) WHERE cliente_id IS NOT NULL;
CREATE INDEX idx_rp_categoria   ON reglas_pricing (categoria_id) WHERE categoria_id IS NOT NULL;
CREATE INDEX idx_pre_drog       ON presupuestos (drogueria_id);
CREATE INDEX idx_pi_producto    ON presupuesto_items (producto_id) WHERE producto_id IS NOT NULL;
CREATE INDEX idx_pi_regla       ON presupuesto_items (regla_pricing_id) WHERE regla_pricing_id IS NOT NULL;
CREATE INDEX idx_pi_precio_prov ON presupuesto_items (precio_proveedor_id) WHERE precio_proveedor_id IS NOT NULL;
CREATE INDEX idx_comp_drog      ON comparativas (drogueria_id);
CREATE INDEX idx_comp_extract   ON comparativas (extraction_id) WHERE extraction_id IS NOT NULL;
CREATE INDEX idx_comp_reemplaza ON comparativas (reemplaza_id) WHERE reemplaza_id IS NOT NULL;
CREATE INDEX idx_oi_proveedor   ON ofertas_items (proveedor_id) WHERE proveedor_id IS NOT NULL;
CREATE INDEX idx_oc_cliente     ON ordenes_compra (cliente_id) WHERE cliente_id IS NOT NULL;
CREATE INDEX idx_oc_drog        ON ordenes_compra (drogueria_id);
CREATE INDEX idx_oc_extraction  ON ordenes_compra (extraction_id) WHERE extraction_id IS NOT NULL;
CREATE INDEX idx_oc_reemplaza   ON ordenes_compra (reemplaza_id) WHERE reemplaza_id IS NOT NULL;
CREATE INDEX idx_oci_oferta     ON oc_items (oferta_item_id) WHERE oferta_item_id IS NOT NULL;
CREATE INDEX idx_eoci_ocitem    ON entregas_oc_items (oc_item_id);
CREATE INDEX idx_cp_drog        ON compras_proveedor (drogueria_id);
CREATE INDEX idx_cp_ocitem      ON compras_proveedor (oc_item_id) WHERE oc_item_id IS NOT NULL;
CREATE INDEX idx_cp_precio_prov ON compras_proveedor (precio_proveedor_id) WHERE precio_proveedor_id IS NOT NULL;

-- drogueria_id denormalizado en las 10 tablas hijas (evita JOIN en cada política RLS)
CREATE INDEX idx_ip_drog   ON items_proceso (drogueria_id);
CREATE INDEX idx_mc_drog   ON matching_candidatos (drogueria_id);
CREATE INDEX idx_pi_drog   ON presupuesto_items (drogueria_id);
CREATE INDEX idx_oi_drog   ON ofertas_items (drogueria_id);
CREATE INDEX idx_oci_drog  ON oc_items (drogueria_id);
CREATE INDEX idx_eoc_drog  ON entregas_oc (drogueria_id);
CREATE INDEX idx_eoci_drog ON entregas_oc_items (drogueria_id);
CREATE INDEX idx_ch_drog   ON chunk_results (drogueria_id);
CREATE INDEX idx_cpa_drog  ON cliente_producto_alias (drogueria_id);
CREATE INDEX idx_tc_drog   ON terceros_contactos (drogueria_id);
CREATE INDEX idx_tdir_drog ON tercero_direcciones (drogueria_id);

-- eventos
CREATE INDEX idx_ev_drog        ON eventos (drogueria_id) WHERE deleted_at IS NULL;
CREATE INDEX idx_ev_calendario  ON eventos (drogueria_id, fecha_programada) WHERE deleted_at IS NULL AND estado != 'cancelado';
CREATE INDEX idx_ev_pendientes  ON eventos (drogueria_id, estado, fecha_limite) WHERE deleted_at IS NULL AND estado IN ('pendiente', 'bloqueado', 'en_progreso');
CREATE INDEX idx_ev_responsable ON eventos (responsable_id, estado) WHERE deleted_at IS NULL;
CREATE INDEX idx_ev_proc        ON eventos (proceso_comercial_id) WHERE proceso_comercial_id IS NOT NULL;
CREATE INDEX idx_ev_comp        ON eventos (comparativa_id) WHERE comparativa_id IS NOT NULL;
CREATE INDEX idx_ev_oc          ON eventos (orden_compra_id) WHERE orden_compra_id IS NOT NULL;
CREATE INDEX idx_ev_cli         ON eventos (cliente_id) WHERE cliente_id IS NOT NULL;
CREATE INDEX idx_ev_prov        ON eventos (proveedor_id) WHERE proveedor_id IS NOT NULL;
CREATE INDEX idx_ev_tipo        ON eventos (drogueria_id, tipo) WHERE deleted_at IS NULL;
CREATE INDEX idx_ev_depende     ON eventos (depende_de_id) WHERE depende_de_id IS NOT NULL;
CREATE INDEX idx_ev_recurrente  ON eventos (evento_recurrente_id) WHERE evento_recurrente_id IS NOT NULL;
CREATE INDEX idx_ev_createdby   ON eventos (created_by) WHERE created_by IS NOT NULL;
CREATE INDEX idx_ev_updatedby   ON eventos (updated_by) WHERE updated_by IS NOT NULL;
CREATE INDEX idx_ev_deletedby   ON eventos (deleted_by) WHERE deleted_by IS NOT NULL;

-- eventos_recurrentes
CREATE INDEX idx_evr_scheduler ON eventos_recurrentes (proxima_ejecucion) WHERE activa = TRUE AND deleted_at IS NULL AND proxima_ejecucion IS NOT NULL;
CREATE INDEX idx_evr_drog      ON eventos_recurrentes (drogueria_id) WHERE deleted_at IS NULL;
CREATE INDEX idx_evr_resp      ON eventos_recurrentes (responsable_id) WHERE responsable_id IS NOT NULL;
CREATE INDEX idx_evr_cli       ON eventos_recurrentes (cliente_id) WHERE cliente_id IS NOT NULL;
CREATE INDEX idx_evr_prov      ON eventos_recurrentes (proveedor_id) WHERE proveedor_id IS NOT NULL;
CREATE INDEX idx_evr_createdby ON eventos_recurrentes (created_by) WHERE created_by IS NOT NULL;
CREATE INDEX idx_evr_updatedby ON eventos_recurrentes (updated_by) WHERE updated_by IS NOT NULL;
CREATE INDEX idx_evr_deletedby ON eventos_recurrentes (deleted_by) WHERE deleted_by IS NOT NULL;

-- historial_cambios
CREATE INDEX idx_hc_proc  ON historial_cambios (proceso_comercial_id, created_at DESC) WHERE proceso_comercial_id IS NOT NULL;
CREATE INDEX idx_hc_comp  ON historial_cambios (comparativa_id, created_at DESC) WHERE comparativa_id IS NOT NULL;
CREATE INDEX idx_hc_oc    ON historial_cambios (orden_compra_id, created_at DESC) WHERE orden_compra_id IS NOT NULL;
CREATE INDEX idx_hc_pre   ON historial_cambios (presupuesto_id, created_at DESC) WHERE presupuesto_id IS NOT NULL;
CREATE INDEX idx_hc_ev    ON historial_cambios (evento_id, created_at DESC) WHERE evento_id IS NOT NULL;
CREATE INDEX idx_hc_batch ON historial_cambios (batch_id) WHERE batch_id IS NOT NULL;
CREATE INDEX idx_hc_drog  ON historial_cambios (drogueria_id, created_at DESC);
CREATE INDEX idx_hc_user  ON historial_cambios (usuario_id) WHERE usuario_id IS NOT NULL;

-- reglas_automatizacion / acciones_ejecutadas
CREATE INDEX idx_ra_vigentes    ON reglas_automatizacion (drogueria_id, entidad_objetivo, evento_disparador) WHERE activa = TRUE;
CREATE INDEX idx_ra_createdby   ON reglas_automatizacion (created_by) WHERE created_by IS NOT NULL;
CREATE INDEX idx_ra_updatedby   ON reglas_automatizacion (updated_by) WHERE updated_by IS NOT NULL;
CREATE INDEX idx_ev_regla       ON eventos (regla_automatizacion_id) WHERE regla_automatizacion_id IS NOT NULL;
CREATE INDEX idx_ae_drog        ON acciones_ejecutadas (drogueria_id);
CREATE INDEX idx_ae_cola        ON acciones_ejecutadas (proximo_intento_at) WHERE estado = 'pendiente';
CREATE INDEX idx_ae_metricas    ON acciones_ejecutadas (regla_id, finalizado_at) WHERE estado = 'completada';
CREATE INDEX idx_ae_proc        ON acciones_ejecutadas (proceso_comercial_id) WHERE proceso_comercial_id IS NOT NULL;
CREATE INDEX idx_ae_comp        ON acciones_ejecutadas (comparativa_id) WHERE comparativa_id IS NOT NULL;
CREATE INDEX idx_ae_oc          ON acciones_ejecutadas (orden_compra_id) WHERE orden_compra_id IS NOT NULL;
CREATE INDEX idx_ae_pre         ON acciones_ejecutadas (presupuesto_id) WHERE presupuesto_id IS NOT NULL;
CREATE INDEX idx_ae_ev          ON acciones_ejecutadas (evento_id) WHERE evento_id IS NOT NULL;

-- proveedor_producto_alias
CREATE INDEX idx_ppa_busqueda   ON proveedor_producto_alias (proveedor_id, descripcion_normalizada) WHERE vigente = TRUE;
CREATE INDEX idx_ppa_producto   ON proveedor_producto_alias (producto_id);
CREATE INDEX idx_ppa_drog       ON proveedor_producto_alias (drogueria_id);
CREATE INDEX idx_ppa_creadopor  ON proveedor_producto_alias (creado_por) WHERE creado_por IS NOT NULL;

-- productos.clasificacion
CREATE INDEX idx_prod_clasificacion ON productos (drogueria_id, clasificacion) WHERE deleted_at IS NULL;

-- índices parciales de soft delete en entidades de negocio
CREATE INDEX idx_cli_activos  ON clientes (drogueria_id) WHERE deleted_at IS NULL;
CREATE INDEX idx_prod_activos ON productos (drogueria_id) WHERE deleted_at IS NULL;
CREATE INDEX idx_prov_activos ON proveedores (drogueria_id) WHERE deleted_at IS NULL;
CREATE INDEX idx_proc_activos ON procesos_comerciales (drogueria_id, estado) WHERE deleted_at IS NULL;
CREATE INDEX idx_pre_activos  ON presupuestos (drogueria_id, estado) WHERE deleted_at IS NULL;
CREATE INDEX idx_comp_activos ON comparativas (drogueria_id) WHERE deleted_at IS NULL;
CREATE INDEX idx_oc_activos   ON ordenes_compra (drogueria_id, estado) WHERE deleted_at IS NULL;
-- 0032: parcial, soporta el filtro de v_compromisos_entregas.
CREATE INDEX idx_oc_exportadas ON ordenes_compra (drogueria_id) WHERE exportado_at IS NOT NULL;

-- FKs de auditoría (*_by / *_por) en entidades de negocio
CREATE INDEX idx_cli_createdby   ON clientes (created_by) WHERE created_by IS NOT NULL;
CREATE INDEX idx_cli_updatedby   ON clientes (updated_by) WHERE updated_by IS NOT NULL;
CREATE INDEX idx_cli_deletedby   ON clientes (deleted_by) WHERE deleted_by IS NOT NULL;
CREATE INDEX idx_prod_createdby  ON productos (created_by) WHERE created_by IS NOT NULL;
CREATE INDEX idx_prod_updatedby  ON productos (updated_by) WHERE updated_by IS NOT NULL;
CREATE INDEX idx_prod_deletedby  ON productos (deleted_by) WHERE deleted_by IS NOT NULL;
CREATE INDEX idx_prov_createdby  ON proveedores (created_by) WHERE created_by IS NOT NULL;
CREATE INDEX idx_prov_updatedby  ON proveedores (updated_by) WHERE updated_by IS NOT NULL;
CREATE INDEX idx_prov_deletedby  ON proveedores (deleted_by) WHERE deleted_by IS NOT NULL;
CREATE INDEX idx_proc_createdby  ON procesos_comerciales (created_by) WHERE created_by IS NOT NULL;
CREATE INDEX idx_proc_updatedby  ON procesos_comerciales (updated_by) WHERE updated_by IS NOT NULL;
CREATE INDEX idx_proc_deletedby  ON procesos_comerciales (deleted_by) WHERE deleted_by IS NOT NULL;
CREATE INDEX idx_pre_createdby   ON presupuestos (created_by) WHERE created_by IS NOT NULL;
CREATE INDEX idx_pre_updatedby   ON presupuestos (updated_by) WHERE updated_by IS NOT NULL;
CREATE INDEX idx_pre_deletedby   ON presupuestos (deleted_by) WHERE deleted_by IS NOT NULL;
CREATE INDEX idx_comp_createdby  ON comparativas (created_by) WHERE created_by IS NOT NULL;
CREATE INDEX idx_comp_updatedby  ON comparativas (updated_by) WHERE updated_by IS NOT NULL;
CREATE INDEX idx_comp_deletedby  ON comparativas (deleted_by) WHERE deleted_by IS NOT NULL;
CREATE INDEX idx_oc_createdby    ON ordenes_compra (created_by) WHERE created_by IS NOT NULL;
CREATE INDEX idx_oc_updatedby    ON ordenes_compra (updated_by) WHERE updated_by IS NOT NULL;
CREATE INDEX idx_oc_deletedby    ON ordenes_compra (deleted_by) WHERE deleted_by IS NOT NULL;
CREATE INDEX idx_cobs_creadopor  ON cliente_observaciones (creado_por) WHERE creado_por IS NOT NULL;
CREATE INDEX idx_cfmt_actualiz   ON cliente_formato_documentos (actualizado_por) WHERE actualizado_por IS NOT NULL;
CREATE INDEX idx_alias_creadopor ON cliente_producto_alias (creado_por) WHERE creado_por IS NOT NULL;
CREATE INDEX idx_pp_creadopor    ON precios_proveedor (creado_por) WHERE creado_por IS NOT NULL;
CREATE INDEX idx_er_validadopor  ON extraction_results (validado_por) WHERE validado_por IS NOT NULL;
CREATE INDEX idx_pre_aprobadopor ON presupuestos (aprobado_por) WHERE aprobado_por IS NOT NULL;
CREATE INDEX idx_pre_presentapor ON presupuestos (presentado_por) WHERE presentado_por IS NOT NULL;
CREATE INDEX idx_pi_ajustadopor  ON presupuesto_items (precio_ajustado_por) WHERE precio_ajustado_por IS NOT NULL;
CREATE INDEX idx_cp_creadopor    ON compras_proveedor (creado_por) WHERE creado_por IS NOT NULL;

-- notificaciones
CREATE INDEX idx_no_no_leidas ON notificaciones (destinatario_id, created_at DESC) WHERE leida_at IS NULL AND archivada_at IS NULL;
CREATE INDEX idx_no_dest      ON notificaciones (destinatario_id, created_at DESC);
CREATE INDEX idx_no_drog      ON notificaciones (drogueria_id, created_at DESC);
CREATE INDEX idx_no_proc      ON notificaciones (proceso_comercial_id) WHERE proceso_comercial_id IS NOT NULL;
CREATE INDEX idx_no_comp      ON notificaciones (comparativa_id) WHERE comparativa_id IS NOT NULL;
CREATE INDEX idx_no_oc        ON notificaciones (orden_compra_id) WHERE orden_compra_id IS NOT NULL;
CREATE INDEX idx_no_pre       ON notificaciones (presupuesto_id) WHERE presupuesto_id IS NOT NULL;
CREATE INDEX idx_no_ev        ON notificaciones (evento_id) WHERE evento_id IS NOT NULL;
CREATE INDEX idx_no_accion    ON notificaciones (accion_ejecutada_id) WHERE accion_ejecutada_id IS NOT NULL;
CREATE INDEX idx_ne_cola      ON notificacion_entregas (canal, created_at) WHERE estado = 'pendiente';
CREATE INDEX idx_ne_notif     ON notificacion_entregas (notificacion_id);
CREATE INDEX idx_ne_drog      ON notificacion_entregas (drogueria_id);
CREATE INDEX idx_np_user      ON notificacion_preferencias (usuario_id);
CREATE INDEX idx_np_drog      ON notificacion_preferencias (drogueria_id);


-- =============================================================================
-- TRIGGERS updated_at
-- =============================================================================

CREATE OR REPLACE FUNCTION trg_set_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$;

CREATE TRIGGER t_u_drog   BEFORE UPDATE ON droguerias                 FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_cli    BEFORE UPDATE ON clientes                   FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_cfmt   BEFORE UPDATE ON cliente_formato_documentos FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER trg_sectores_contacto_updated_at   BEFORE UPDATE ON sectores_contacto   FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER trg_condiciones_pago_updated_at    BEFORE UPDATE ON condiciones_pago    FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER trg_formas_pago_updated_at         BEFORE UPDATE ON formas_pago         FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER trg_terceros_updated_at            BEFORE UPDATE ON terceros            FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER trg_tercero_direcciones_updated_at BEFORE UPDATE ON tercero_direcciones FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER trg_terceros_contactos_updated_at  BEFORE UPDATE ON terceros_contactos  FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_prov   BEFORE UPDATE ON proveedores                FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_prod   BEFORE UPDATE ON productos                  FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_stock  BEFORE UPDATE ON stock_productos            FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_alias  BEFORE UPDATE ON cliente_producto_alias     FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_pp     BEFORE UPDATE ON precios_proveedor          FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_proc   BEFORE UPDATE ON procesos_comerciales       FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_ps     BEFORE UPDATE ON processing_sessions        FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_er     BEFORE UPDATE ON extraction_results         FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_ip     BEFORE UPDATE ON items_proceso              FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_rp     BEFORE UPDATE ON reglas_pricing             FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_pre    BEFORE UPDATE ON presupuestos               FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_pi     BEFORE UPDATE ON presupuesto_items          FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_comp   BEFORE UPDATE ON comparativas               FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_oc     BEFORE UPDATE ON ordenes_compra             FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_eoc    BEFORE UPDATE ON entregas_oc                FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_eventos BEFORE UPDATE ON eventos                   FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_evr    BEFORE UPDATE ON eventos_recurrentes        FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_ra     BEFORE UPDATE ON reglas_automatizacion      FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_ppa    BEFORE UPDATE ON proveedor_producto_alias   FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();
CREATE TRIGGER t_u_np     BEFORE UPDATE ON notificacion_preferencias  FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at();

-- 0033: cierre de la carrera exportación vs replanificado (hash del plan, CAS atómico
-- de la exportación y guard que congela el plan de una OC exportada).
CREATE OR REPLACE FUNCTION hash_plan_oc(p_orden_compra_id UUID)
RETURNS TEXT
LANGUAGE sql
STABLE
SET search_path = public, pg_temp
AS $$
    SELECT md5(COALESCE(string_agg(
        e.numero_entrega::text
        || '|' || COALESCE(to_char(e.fecha_entrega_planificada, 'YYYY-MM-DD'), '')
        || '|' || COALESCE(ei.oc_item_id::text, '')
        || '|' || COALESCE(ei.cantidad_planificada::text, ''),
        E'\n' ORDER BY e.numero_entrega, ei.oc_item_id
    ), ''))
    FROM entregas_oc e
    LEFT JOIN entregas_oc_items ei
           ON ei.entrega_oc_id = e.id AND ei.drogueria_id = e.drogueria_id
    WHERE e.orden_compra_id = p_orden_compra_id;
$$;

COMMENT ON FUNCTION hash_plan_oc(UUID) IS
  'md5 canónico del plan de entregas de una OC (numero_entrega, fecha planificada, oc_item_id, cantidad_planificada, ordenados). Única definición de "el plan" para marcar_oc_exportada y el service de exportación. Agregada en 0033.';

CREATE OR REPLACE FUNCTION marcar_oc_exportada(
    p_orden_compra_id UUID,
    p_drogueria_id    UUID,
    p_usuario_id      UUID,
    p_archivo         TEXT,
    p_plan_hash       TEXT
)
RETURNS TEXT
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_exportado_at TIMESTAMPTZ;
BEGIN
    SELECT exportado_at INTO v_exportado_at
      FROM ordenes_compra
     WHERE id = p_orden_compra_id AND drogueria_id = p_drogueria_id
       FOR UPDATE;
    IF NOT FOUND THEN
        RETURN 'no_encontrada';
    END IF;
    IF v_exportado_at IS NOT NULL THEN
        RETURN 'ya_exportada';
    END IF;
    IF hash_plan_oc(p_orden_compra_id) IS DISTINCT FROM p_plan_hash THEN
        RETURN 'plan_cambiado';
    END IF;

    UPDATE ordenes_compra
       SET exportado_at = now(),
           exportado_por = p_usuario_id,
           archivo_exportado = p_archivo
     WHERE id = p_orden_compra_id AND drogueria_id = p_drogueria_id;
    RETURN 'ok';
END;
$$;

COMMENT ON FUNCTION marcar_oc_exportada(UUID, UUID, UUID, TEXT, TEXT) IS
  'CAS de la exportación a Progress: con la OC bloqueada FOR UPDATE, verifica exportado_at IS NULL y que hash_plan_oc coincida con p_plan_hash antes de marcar exportado_at/exportado_por/archivo_exportado. Devuelve ok | ya_exportada | plan_cambiado | no_encontrada. Agregada en 0033.';

REVOKE EXECUTE ON FUNCTION hash_plan_oc(UUID) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION hash_plan_oc(UUID) FROM anon;
REVOKE EXECUTE ON FUNCTION hash_plan_oc(UUID) FROM authenticated;
GRANT  EXECUTE ON FUNCTION hash_plan_oc(UUID) TO service_role;
REVOKE EXECUTE ON FUNCTION marcar_oc_exportada(UUID,UUID,UUID,TEXT,TEXT) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION marcar_oc_exportada(UUID,UUID,UUID,TEXT,TEXT) FROM anon;
REVOKE EXECUTE ON FUNCTION marcar_oc_exportada(UUID,UUID,UUID,TEXT,TEXT) FROM authenticated;
GRANT  EXECUTE ON FUNCTION marcar_oc_exportada(UUID,UUID,UUID,TEXT,TEXT) TO service_role;

-- 0054 (tarea 3.7): el formato activo más parecido por coseno, solo sobre el umbral; solo service_role.
CREATE OR REPLACE FUNCTION public.buscar_formato_similar(
    p_drogueria_id     UUID,
    p_doc_type         TEXT,
    p_embedding        extensions.vector,
    p_embedding_modelo TEXT,
    p_umbral           DOUBLE PRECISION
)
RETURNS TABLE (id UUID, similitud DOUBLE PRECISION)
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = ''
-- Exact search over the droguería's own formats: the MATERIALIZED CTE filters first, so the HNSW index of 0053
-- is not used here. An index scan would take its first ef_search neighbours of every droguería and filter them
-- afterwards, so other droguerías' formats could hide this one's; hnsw.iterative_scan would fix that, but a
-- function SET clause for it needs a superuser on Supabase (error 42501 applying the first 0054).
AS $$
    WITH candidatos AS MATERIALIZED (
        SELECT f.id, f.embedding OPERATOR(extensions.<=>) p_embedding AS distancia
          FROM public.formatos_documento f
         WHERE f.drogueria_id = p_drogueria_id
           AND f.doc_type = p_doc_type
           AND f.activo
           AND f.embedding IS NOT NULL
           AND f.embedding_modelo = p_embedding_modelo
    )
    SELECT c.id, 1 - c.distancia AS similitud
      FROM candidatos c
     WHERE c.distancia <= 1 - p_umbral
     ORDER BY c.distancia, c.id
     LIMIT 1;
$$;

REVOKE EXECUTE ON FUNCTION public.buscar_formato_similar(UUID, TEXT, extensions.vector, TEXT, DOUBLE PRECISION) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION public.buscar_formato_similar(UUID, TEXT, extensions.vector, TEXT, DOUBLE PRECISION) FROM anon;
REVOKE EXECUTE ON FUNCTION public.buscar_formato_similar(UUID, TEXT, extensions.vector, TEXT, DOUBLE PRECISION) FROM authenticated;
GRANT  EXECUTE ON FUNCTION public.buscar_formato_similar(UUID, TEXT, extensions.vector, TEXT, DOUBLE PRECISION) TO service_role;

CREATE OR REPLACE FUNCTION trg_oc_exportada_congela_plan()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_oc_id        UUID;
    v_cambia_plan  BOOLEAN := FALSE;
    v_exportado_at TIMESTAMPTZ;
BEGIN
    IF TG_TABLE_NAME = 'entregas_oc' THEN
        IF TG_OP = 'INSERT' THEN
            v_oc_id := NEW.orden_compra_id;
            v_cambia_plan := NEW.estado = 'pendiente' AND NEW.fecha_entrega_real IS NULL;
        ELSIF TG_OP = 'DELETE' THEN
            v_oc_id := OLD.orden_compra_id;
            v_cambia_plan := OLD.estado = 'pendiente' AND OLD.fecha_entrega_real IS NULL;
        ELSE
            v_oc_id := OLD.orden_compra_id;
            v_cambia_plan :=
                (OLD.orden_compra_id, OLD.numero_entrega, OLD.fecha_entrega_planificada)
                IS DISTINCT FROM
                (NEW.orden_compra_id, NEW.numero_entrega, NEW.fecha_entrega_planificada);
        END IF;
    ELSE  -- entregas_oc_items
        IF TG_OP = 'INSERT' THEN
            v_cambia_plan := NEW.cantidad_planificada > 0;
            SELECT orden_compra_id INTO v_oc_id FROM entregas_oc WHERE id = NEW.entrega_oc_id;
        ELSIF TG_OP = 'DELETE' THEN
            v_cambia_plan := OLD.cantidad_planificada > 0;
            -- En un DELETE en cascada desde entregas_oc la entrega padre ya no existe:
            -- v_oc_id queda NULL y no hay nada que bloquear (el DELETE de la entrega ya
            -- pasó por este mismo guard).
            SELECT orden_compra_id INTO v_oc_id FROM entregas_oc WHERE id = OLD.entrega_oc_id;
        ELSE
            v_cambia_plan :=
                (OLD.entrega_oc_id, OLD.oc_item_id, OLD.cantidad_planificada)
                IS DISTINCT FROM
                (NEW.entrega_oc_id, NEW.oc_item_id, NEW.cantidad_planificada);
            SELECT orden_compra_id INTO v_oc_id FROM entregas_oc WHERE id = OLD.entrega_oc_id;
        END IF;
    END IF;

    IF v_cambia_plan AND v_oc_id IS NOT NULL THEN
        SELECT exportado_at INTO v_exportado_at
          FROM ordenes_compra
         WHERE id = v_oc_id
           FOR UPDATE;
        IF v_exportado_at IS NOT NULL THEN
            RAISE EXCEPTION 'La orden de compra ya fue exportada a Progress -- no se puede replanificar.'
                USING ERRCODE = 'OC409';
        END IF;
    END IF;

    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$;

COMMENT ON FUNCTION trg_oc_exportada_congela_plan() IS
  'Guard de entregas_oc / entregas_oc_items: bloquea la OC FOR UPDATE y rechaza (SQLSTATE OC409) todo cambio del PLAN de una OC con exportado_at. No toca los registros de entregas reales ni los cambios de estado. Agregada en 0033.';

REVOKE EXECUTE ON FUNCTION trg_oc_exportada_congela_plan() FROM PUBLIC;

CREATE TRIGGER trg_eoc_congela_plan
    BEFORE INSERT OR UPDATE OR DELETE ON entregas_oc
    FOR EACH ROW EXECUTE FUNCTION trg_oc_exportada_congela_plan();

CREATE TRIGGER trg_eoci_congela_plan
    BEFORE INSERT OR UPDATE OR DELETE ON entregas_oc_items
    FOR EACH ROW EXECUTE FUNCTION trg_oc_exportada_congela_plan();
-- historial_cambios, acciones_ejecutadas, notificaciones, notificacion_entregas:
-- sin trigger, no tienen columna updated_at (son tablas append/log, no de estado editable)


-- =============================================================================
-- VISTAS
-- =============================================================================

-- Insumo clave del motor: precio ganador histórico por producto
CREATE VIEW v_precio_mercado_producto AS
SELECT
    ip.producto_id,
    c.drogueria_id,
    COUNT(*)                          AS muestras,
    MIN(oi.precio_unitario)           AS precio_min,
    MAX(oi.precio_unitario)           AS precio_max,
    ROUND(AVG(oi.precio_unitario), 2) AS precio_promedio,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY oi.precio_unitario) AS precio_mediana,
    MAX(c.created_at)                 AS ultima_muestra
FROM ofertas_items oi
JOIN comparativas c   ON c.id = oi.comparativa_id AND c.es_vigente = TRUE
JOIN items_proceso ip ON ip.id = oi.item_proceso_id
WHERE ip.producto_id IS NOT NULL
  AND (oi.adjudicada OR oi.adjudicacion_estimada)
GROUP BY ip.producto_id, c.drogueria_id;

-- Pantalla de aprobación del presupuesto
-- Migración 0008: WITH (security_invoker = true) (antes evadía RLS); cliente/
-- proveedor leen razon_social desde terceros y el plazo desde
-- condiciones_pago.plazos_dias (primer término como valor representativo).
-- Migración 0012 (D5): plazo_pago_proveedor ahora prioriza la condición
-- puntual del precio (cp_pp, vía precios_proveedor.condicion_pago_id) sobre
-- el entero legado y la condición general del proveedor.
CREATE VIEW v_presupuesto_revision WITH (security_invoker = true) AS
SELECT
    p.id                        AS presupuesto_id,
    p.proceso_comercial_id,
    proc.nombre                 AS proceso,
    proc.clase,
    t_cli.razon_social          AS cliente,
    p.estado,
    pi.id                       AS presupuesto_item_id,
    ip.numero_renglon,
    ip.descripcion,
    ip.cantidad                 AS cantidad_solicitada,
    prod.nombre                 AS producto,
    pi.precio_unitario,
    pi.cantidad_ofertada,
    pi.monto_total,
    pi.metodo_precio,
    pi.costo_usado,
    pi.origen_costo,
    pi.precio_mercado_usado,
    pi.margen_resultante_pct,
    pi.stock_verificado,
    pi.stock_al_generar,
    pi.excluido,
    pi.motivo_exclusion,
    (pi.precio_ajustado_por IS NOT NULL) AS ajustado_por_humano,
    COALESCE(t_prov.nombre_fantasia, t_prov.razon_social) AS proveedor_compra,
    COALESCE((cp_pp.plazos_dias[1])::integer, pp.plazo_pago_dias, (cp_prov.plazos_dias[1])::integer) AS plazo_pago_proveedor,
    (cp_cli.plazos_dias[1])::integer AS plazo_pago_cliente,
    pi.mantenimiento_hasta_usado,
    (pi.mantenimiento_hasta_usado IS NOT NULL
     AND proc.vencimiento IS NOT NULL
     AND pi.mantenimiento_hasta_usado < proc.vencimiento) AS alerta_mantenimiento
FROM presupuestos p
JOIN procesos_comerciales proc     ON proc.id = p.proceso_comercial_id
LEFT JOIN clientes cl              ON cl.id = proc.cliente_id
LEFT JOIN terceros t_cli           ON t_cli.id = cl.id AND t_cli.drogueria_id = cl.drogueria_id
LEFT JOIN condiciones_pago cp_cli  ON cp_cli.id = cl.condicion_pago_id
JOIN presupuesto_items pi          ON pi.presupuesto_id = p.id
JOIN items_proceso ip              ON ip.id = pi.item_proceso_id
LEFT JOIN productos prod           ON prod.id = pi.producto_id
LEFT JOIN precios_proveedor pp     ON pp.id = pi.precio_proveedor_id
LEFT JOIN proveedores prov         ON prov.id = pp.proveedor_id
LEFT JOIN terceros t_prov          ON t_prov.id = prov.id AND t_prov.drogueria_id = prov.drogueria_id
LEFT JOIN condiciones_pago cp_prov ON cp_prov.id = prov.condicion_pago_id
LEFT JOIN condiciones_pago cp_pp   ON cp_pp.id = pp.condicion_pago_id
ORDER BY p.id, ip.numero_renglon;

-- Cola de matching pendiente
CREATE VIEW v_matching_pendiente WITH (security_invoker = true) AS
SELECT
    ip.id                       AS item_proceso_id,
    ip.proceso_comercial_id,
    proc.nombre                 AS proceso,
    proc.clase,
    proc.cliente_id,
    t_cli.razon_social          AS cliente,
    ip.numero_renglon,
    ip.descripcion,
    ip.estado_matching,
    ip.confianza_matching,
    (SELECT COUNT(*) FROM matching_candidatos mc WHERE mc.item_proceso_id = ip.id) AS candidatos
FROM items_proceso ip
JOIN procesos_comerciales proc ON proc.id = ip.proceso_comercial_id
LEFT JOIN clientes cl          ON cl.id = proc.cliente_id
LEFT JOIN terceros t_cli       ON t_cli.id = cl.id AND t_cli.drogueria_id = cl.drogueria_id
WHERE ip.estado_matching IN ('pendiente', 'sugerido')
  AND proc.estado IN ('abierto', 'presupuestado')
ORDER BY proc.vencimiento NULLS FIRST, ip.numero_renglon;

-- Precios especiales vigentes (costo alternativo del motor)
-- Migración 0012 (D5): plazo_pago_dias ahora prioriza la condición puntual
-- del precio (cp_pp, vía precios_proveedor.condicion_pago_id) sobre el
-- entero legado y la condición general del proveedor.
CREATE VIEW v_precios_especiales_vigentes WITH (security_invoker = true) AS
SELECT
    pp.id                       AS precio_proveedor_id,
    pp.drogueria_id,
    pp.producto_id,
    prod.nombre                 AS producto,
    pp.item_proceso_id,
    pp.precio_unitario,
    pp.cantidad_minima,
    pp.cantidad_maxima,
    COALESCE(t_prov.nombre_fantasia, t_prov.razon_social) AS proveedor,
    COALESCE((cp_pp.plazos_dias[1])::integer, pp.plazo_pago_dias, (cp_prov.plazos_dias[1])::integer) AS plazo_pago_dias,
    pp.mantenimiento_hasta,
    pp.mantenimiento_hasta - (now() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date AS dias_restantes
FROM precios_proveedor pp
JOIN proveedores prov ON prov.id = pp.proveedor_id
JOIN terceros t_prov  ON t_prov.id = prov.id AND t_prov.drogueria_id = prov.drogueria_id
JOIN productos prod   ON prod.id = pp.producto_id
LEFT JOIN condiciones_pago cp_prov ON cp_prov.id = prov.condicion_pago_id
LEFT JOIN condiciones_pago cp_pp   ON cp_pp.id = pp.condicion_pago_id
WHERE pp.activa = TRUE AND pp.mantenimiento_hasta >= (now() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date
ORDER BY pp.producto_id, pp.precio_unitario;

-- Renglones ganados (oficial o estimado) para anticipar compras
CREATE VIEW v_renglones_ganados WITH (security_invoker = true) AS
SELECT
    c.proceso_comercial_id,
    proc.nombre                 AS proceso,
    t_cli.razon_social          AS cliente,
    oi.id                       AS oferta_item_id,
    oi.renglon_id,
    oi.descripcion,
    oi.precio_unitario,
    oi.cantidad_ofertada,
    oi.adjudicada               AS ganado_oficial,
    oi.adjudicacion_estimada    AS ganado_estimado,
    CASE WHEN oi.adjudicada THEN 'oficial'
         WHEN oi.adjudicacion_estimada THEN 'estimado' END AS nivel
FROM ofertas_items oi
JOIN comparativas c            ON c.id = oi.comparativa_id AND c.es_vigente = TRUE
JOIN procesos_comerciales proc ON proc.id = c.proceso_comercial_id
LEFT JOIN clientes cl          ON cl.id = proc.cliente_id
LEFT JOIN terceros t_cli       ON t_cli.id = cl.id AND t_cli.drogueria_id = cl.drogueria_id
WHERE oi.es_drogueria_propia = TRUE
  AND (oi.adjudicada OR oi.adjudicacion_estimada);

-- Entregas pendientes con atraso
CREATE VIEW v_entregas_pendientes WITH (security_invoker = true) AS
SELECT
    oc.numero_oc,
    t_cli.razon_social AS cliente,
    e.numero_entrega,
    e.fecha_entrega_planificada,
    e.estado,
    (now() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date - e.fecha_entrega_planificada AS dias_atraso
FROM entregas_oc e
JOIN ordenes_compra oc  ON oc.id = e.orden_compra_id
LEFT JOIN clientes cl   ON cl.id = oc.cliente_id
LEFT JOIN terceros t_cli ON t_cli.id = cl.id AND t_cli.drogueria_id = cl.drogueria_id
WHERE e.estado NOT IN ('entregada', 'rechazada');

-- 0032/0034/0035/0036: compromisos de entrega de OC exportadas a Progress
CREATE VIEW v_compromisos_entregas WITH (security_invoker = true) AS
SELECT
    oc.drogueria_id,
    oc.id AS orden_compra_id,
    oc.numero_oc,
    oc.version_numero,
    oc.exportado_at,
    t.razon_social AS cliente,
    e.id AS entrega_oc_id,
    e.numero_entrega,
    e.fecha_entrega_planificada,
    oi.numero_renglon,
    p.codigo_interno AS codigo_articulo,
    oi.descripcion,
    ei.cantidad_planificada,
    CASE WHEN e.fecha_entrega_planificada
              < (now() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date
         THEN 'vencida' ELSE 'futura' END AS situacion,
    GREATEST((now() AT TIME ZONE 'America/Argentina/Buenos_Aires')::date
             - e.fecha_entrega_planificada, 0) AS dias_atraso,
    plan.posicion_en_plan,
    plan.entregas_en_plan,
    t.codigo_interno AS cliente_codigo,
    COALESCE(
        (SELECT array_agg(tlm.codigo_legacy ORDER BY tlm.codigo_legacy)
         FROM terceros_legacy_map tlm
         WHERE tlm.tercero_id = t.id
           AND tlm.drogueria_id = t.drogueria_id
           AND tlm.entidad_legacy = 'cliente'),
        '{}'::text[]
    ) AS cliente_codigos_legacy
FROM entregas_oc e
JOIN ordenes_compra oc    ON oc.id = e.orden_compra_id AND oc.drogueria_id = e.drogueria_id
JOIN entregas_oc_items ei ON ei.entrega_oc_id = e.id AND ei.drogueria_id = e.drogueria_id
JOIN oc_items oi          ON oi.id = ei.oc_item_id AND oi.drogueria_id = ei.drogueria_id
JOIN (
    SELECT
        ep.id,
        (row_number() OVER (PARTITION BY ep.orden_compra_id ORDER BY ep.numero_entrega))::int
            AS posicion_en_plan,
        (count(*) OVER (PARTITION BY ep.orden_compra_id))::int AS entregas_en_plan
    FROM entregas_oc ep
    WHERE EXISTS (
        SELECT 1 FROM entregas_oc_items eip
        WHERE eip.entrega_oc_id = ep.id
          AND eip.drogueria_id = ep.drogueria_id
          AND eip.cantidad_planificada > 0
    )
) plan                    ON plan.id = e.id
LEFT JOIN productos p     ON p.id = oi.producto_id AND p.drogueria_id = oi.drogueria_id
LEFT JOIN terceros t      ON t.id = oc.cliente_id AND t.drogueria_id = oc.drogueria_id
WHERE oc.exportado_at IS NOT NULL
  AND oc.deleted_at IS NULL
  AND oc.es_vigente
  AND oc.estado <> 'cancelada'
  AND e.estado NOT IN ('entregada', 'rechazada')
  AND ei.cantidad_planificada > 0;

COMMENT ON VIEW v_compromisos_entregas IS
  'Compromisos de entrega: una fila por ítem de entrega abierta (estado distinto de entregada/rechazada, mismo criterio que v_entregas_pendientes) de una OC exportada a Progress (exportado_at), vigente y no cancelada. situacion = vencida si la fecha planificada es anterior a hoy (hora Argentina), futura en otro caso (hoy cuenta como futura); dias_atraso >= 0. Solo ítems con cantidad_planificada > 0: las entregas reales de compras (cantidad_planificada = 0) no son compromisos. posicion_en_plan / entregas_en_plan: lugar de la entrega entre las entregas del plan de la OC (con algún ítem cantidad_planificada > 0, cualquier estado, por numero_entrega) y cuántas son. cliente_codigo: terceros.codigo_interno del cliente; cliente_codigos_legacy: sus códigos de Progress (terceros_legacy_map, entidad cliente, ordenados; vacío si no tiene). Agregada en 0032, ajustada en 0034, 0035 y 0036.';

-- Proveedores sin matchear
CREATE VIEW v_ofertas_sin_matchear AS
SELECT
    oi.proveedor AS texto_crudo,
    c.drogueria_id,
    COUNT(*)     AS apariciones,
    COUNT(*) FILTER (WHERE oi.adjudicada) AS veces_ganador
FROM ofertas_items oi
JOIN comparativas c ON c.id = oi.comparativa_id
WHERE oi.proveedor_id IS NULL AND oi.es_drogueria_propia = FALSE
GROUP BY oi.proveedor, c.drogueria_id
ORDER BY apariciones DESC;

-- Instrucciones de formato para el prompt
CREATE VIEW v_formato_para_prompt AS
SELECT
    cf.cliente_id,
    cl.nombre AS cliente,
    cf.doc_type,
    cf.instrucciones_prompt,
    cf.archivo_ejemplo_path
FROM cliente_formato_documentos cf
JOIN clientes cl ON cl.id = cf.cliente_id
WHERE cf.activo = TRUE AND cf.instrucciones_prompt IS NOT NULL;

-- Comparación: precio especial cotizado vs precio real de compra
CREATE VIEW v_compras_vs_cotizado AS
SELECT
    cp.id                       AS compra_id,
    prod.nombre                 AS producto,
    COALESCE(prov.nombre_comercial, prov.razon_social) AS proveedor,
    cp.cantidad,
    cp.precio_unitario          AS precio_compra_real,
    pp.precio_unitario          AS precio_cotizado,
    cp.precio_unitario - pp.precio_unitario AS diferencia,
    cp.fecha_compra,
    pp.mantenimiento_hasta,
    (cp.fecha_compra > pp.mantenimiento_hasta) AS comprado_fuera_de_mantenimiento
FROM compras_proveedor cp
JOIN productos prod            ON prod.id = cp.producto_id
JOIN proveedores prov          ON prov.id = cp.proveedor_id
LEFT JOIN precios_proveedor pp ON pp.id = cp.precio_proveedor_id
WHERE cp.precio_proveedor_id IS NOT NULL;

COMMENT ON VIEW v_compras_vs_cotizado IS 'Compara el precio que el proveedor cotizó vs lo que efectivamente cobró al comprar. comprado_fuera_de_mantenimiento = TRUE indica que se compró después de vencida la oferta (riesgo de sobreprecio).';

-- Eventos con su situación de bloqueo resuelta (dependencia lineal, autoreferencia)
CREATE VIEW v_eventos_bloqueo AS
SELECT
    e.id                AS evento_id,
    e.drogueria_id,
    e.tipo,
    e.titulo,
    e.estado,
    e.prioridad,
    e.fecha_limite,
    e.responsable_id,
    e.depende_de_id,
    dep.titulo          AS depende_de,
    dep.estado          AS estado_dependencia,
    (e.depende_de_id IS NULL OR dep.estado = 'completado') AS puede_avanzar
FROM eventos e
LEFT JOIN eventos dep ON dep.id = e.depende_de_id AND dep.deleted_at IS NULL
WHERE e.deleted_at IS NULL;

COMMENT ON VIEW v_eventos_bloqueo IS 'puede_avanzar=TRUE cuando el evento no depende de nadie, o su dependencia ya está completada. El backend lo usa para desbloquear eventos automáticamente.';

-- Rendimiento de las automatizaciones
CREATE VIEW v_metricas_automatizacion AS
SELECT
    r.id                                                AS regla_id,
    r.drogueria_id,
    r.nombre,
    r.tipo_accion,
    r.modo_ejecucion,
    COUNT(a.id)                                         AS ejecuciones,
    COUNT(a.id) FILTER (WHERE a.estado = 'completada')  AS exitosas,
    COUNT(a.id) FILTER (WHERE a.estado = 'fallida')     AS fallidas,
    ROUND(AVG(a.duracion_ms) FILTER (WHERE a.estado = 'completada'), 0) AS duracion_promedio_ms,
    MAX(a.duracion_ms) FILTER (WHERE a.estado = 'completada')           AS duracion_max_ms,
    ROUND(AVG(a.intentos), 2)                           AS intentos_promedio,
    MAX(a.finalizado_at)                                AS ultima_ejecucion
FROM reglas_automatizacion r
LEFT JOIN acciones_ejecutadas a ON a.regla_id = r.id
GROUP BY r.id, r.drogueria_id, r.nombre, r.tipo_accion, r.modo_ejecucion;

COMMENT ON VIEW v_metricas_automatizacion IS 'Rendimiento por regla: cuánto tarda, cuántas veces falla, cuántos reintentos necesita. Base para medir agentes de IA.';

-- 0055 (tarea 3.9): sesiones con algún eje de la traza en otro, una fila por sesión; solo service_role.
CREATE OR REPLACE VIEW public.v_formatos_sin_clasificar WITH (security_invoker = true) AS
SELECT
    ps.id                                   AS session_id,
    ps.drogueria_id,
    ps.created_at,
    ps.doc_type,
    ps.doc_name,
    ps.traza ->> 'huella'                   AS huella,
    ps.traza -> 'perfil' ->> 'layout'       AS layout,
    ps.traza ->> 'clase_documento'          AS clase_documento,
    ps.traza ->> 'marca_en'                 AS marca_en,
    ps.traza ->> 'hojas'                    AS hojas,
    array_remove(ARRAY[
        CASE WHEN ps.traza ->> 'clase_documento' = 'otro' THEN 'clase_documento' END,
        CASE WHEN ps.traza ->> 'marca_en' = 'otro' THEN 'marca_en' END
    ]::text[], NULL)                        AS ejes_en_otro,
    NULLIF(jsonb_strip_nulls(jsonb_build_object(
        'layout', ps.traza -> 'perfil' ->> 'layout',
        'clase_documento', NULLIF(ps.traza ->> 'clase_documento', 'otro'),
        'marca_en', NULLIF(ps.traza ->> 'marca_en', 'otro'),
        'hojas', ps.traza ->> 'hojas'
    )), '{}'::jsonb)                        AS clave_ejes,  -- 0056: NULL en vez de {}
    ps.formato_documento_id
FROM public.processing_sessions ps
WHERE ps.traza ->> 'clase_documento' = 'otro'
   OR ps.traza ->> 'marca_en' = 'otro';

COMMENT ON VIEW public.v_formatos_sin_clasificar IS 'Sesiones de extracción con algún eje de la traza en otro (clase_documento o marca_en; un eje NULL no cuenta), una fila por sesión. ejes_en_otro: los ejes que valen otro, en orden fijo. clave_ejes: layout (traza.perfil), clase_documento, marca_en y hojas sin los que valen otro ni los NULL; NULL cuando no queda ningún eje, para no agrupar sesiones sin relación por una clave vacía. La lee solo service_role (detector de la tarea 3.9b, filtra por drogueria_id). Agregada en 0055; clave_ejes NULL en vez de {} desde 0056.';

REVOKE ALL ON public.v_formatos_sin_clasificar FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.v_formatos_sin_clasificar TO service_role;

-- 0057: avisos de formatos sin clasificar (comparativas 3.9b; ver supabase/migrations/0057_avisos_formato.sql)

CREATE TABLE IF NOT EXISTS public.formatos_sin_clasificar_avisos (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  drogueria_id UUID NOT NULL REFERENCES public.droguerias (id),
  estado TEXT NOT NULL DEFAULT 'abierto',
  huellas TEXT[] NOT NULL DEFAULT '{}',
  claves_ejes TEXT[] NOT NULL DEFAULT '{}',
  sesiones UUID[] NOT NULL,
  contador INTEGER NOT NULL,
  primera_sesion_at TIMESTAMPTZ NOT NULL,
  ultima_sesion_at TIMESTAMPTZ NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  cerrado_at TIMESTAMPTZ NULL,
  cerrado_por UUID NULL, -- usuario superadmin (task 3.9c); no foreign key, as aprobada_por in 0051
  notificado_at TIMESTAMPTZ NULL,
  notificando_desde TIMESTAMPTZ NULL,
  fusionado_en UUID NULL REFERENCES public.formatos_sin_clasificar_avisos (id),
  CONSTRAINT ck_fsca_estado CHECK (estado IN ('abierto', 'cerrado', 'fusionado')),
  CONSTRAINT ck_fsca_contador CHECK (contador = cardinality(sesiones) AND contador > 0),
  CONSTRAINT ck_fsca_cerrado CHECK ((estado = 'cerrado') = (cerrado_at IS NOT NULL)),
  CONSTRAINT ck_fsca_fusionado CHECK ((estado = 'fusionado') = (fusionado_en IS NOT NULL)),
  CONSTRAINT ck_fsca_sin_nulos CHECK (array_position(huellas, NULL) IS NULL AND array_position(claves_ejes, NULL) IS NULL AND array_position(sesiones, NULL) IS NULL)
);

CREATE INDEX IF NOT EXISTS ix_fsca_drogueria_abiertos
  ON public.formatos_sin_clasificar_avisos (drogueria_id, created_at) WHERE estado = 'abierto';
CREATE INDEX IF NOT EXISTS ix_fsca_sesiones ON public.formatos_sin_clasificar_avisos USING gin (sesiones);

COMMENT ON TABLE public.formatos_sin_clasificar_avisos IS 'Avisos de formatos sin clasificar (tarea 3.9b): un aviso abierto por patrón de documentos con algún eje en otro (misma huella o misma clave_ejes), con su contador de sesiones. Lo escribe el detector de presupuestación con service_role (registrar_aviso_formato); lo cierra la pantalla de superadmin (3.9c). Agregada en 0057.';

ALTER TABLE public.formatos_sin_clasificar_avisos ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS fsca_sel ON public.formatos_sin_clasificar_avisos;
CREATE POLICY fsca_sel ON public.formatos_sin_clasificar_avisos FOR SELECT
  USING ((select get_rol()) IN ('superadmin','admin')
         AND (select mismo_tenant(drogueria_id)));

REVOKE ALL ON public.formatos_sin_clasificar_avisos FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.formatos_sin_clasificar_avisos TO service_role;
GRANT SELECT ON public.formatos_sin_clasificar_avisos TO authenticated;

CREATE OR REPLACE FUNCTION public.registrar_aviso_formato(
    p_drogueria_id      UUID,
    p_huellas           TEXT[],
    p_claves_ejes       TEXT[],
    p_sesiones          UUID[],
    p_primera_sesion_at TIMESTAMPTZ,
    p_ultima_sesion_at  TIMESTAMPTZ,
    p_minimo            INTEGER
)
RETURNS TABLE (aviso_id UUID, creado BOOLEAN, contador INTEGER, notificado BOOLEAN)
LANGUAGE plpgsql
VOLATILE
SECURITY INVOKER
SET search_path = ''
AS $$
#variable_conflict use_column
DECLARE
    v_huellas       TEXT[];
    v_claves        TEXT[];
    v_sesiones      UUID[];
    v_ids           UUID[];
    v_id            UUID;
    v_primera       TIMESTAMPTZ;
    v_ultima        TIMESTAMPTZ;
    v_notificado_at TIMESTAMPTZ;
BEGIN
    -- One detection per droguería at a time (risk item 4): released at the end of the caller's transaction.
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('registrar_aviso_formato:' || p_drogueria_id::text, 0));

    -- NULL entries never reach a notice (review R3-002): a NULL session would inflate contador.
    SELECT COALESCE(pg_catalog.array_agg(DISTINCT x ORDER BY x), '{}') INTO v_huellas
      FROM pg_catalog.unnest(p_huellas) x WHERE x IS NOT NULL;
    SELECT COALESCE(pg_catalog.array_agg(DISTINCT x ORDER BY x), '{}') INTO v_claves
      FROM pg_catalog.unnest(p_claves_ejes) x WHERE x IS NOT NULL;
    SELECT pg_catalog.array_agg(DISTINCT x ORDER BY x) INTO v_sesiones
      FROM pg_catalog.unnest(p_sesiones) x WHERE x IS NOT NULL;
    IF v_sesiones IS NULL THEN
        RAISE EXCEPTION 'registrar_aviso_formato: el patrón no trae ninguna sesión';
    END IF;

    -- Every open notice the pattern overlaps, oldest first (review R3-001: a pattern may bridge two of them).
    SELECT pg_catalog.array_agg(t.id ORDER BY t.created_at, t.id) INTO v_ids
      FROM (SELECT a.id, a.created_at
              FROM public.formatos_sin_clasificar_avisos a
             WHERE a.drogueria_id = p_drogueria_id
               AND a.estado = 'abierto'
               AND (a.huellas && v_huellas OR a.claves_ejes && v_claves OR a.sesiones && v_sesiones)
             ORDER BY a.created_at, a.id
               FOR UPDATE) t;

    IF v_ids IS NULL THEN
        -- No open notice of this pattern: only p_minimo sessions open one (S2: 3 documents in 90 days).
        IF pg_catalog.cardinality(v_sesiones) < p_minimo THEN
            RETURN;
        END IF;
        INSERT INTO public.formatos_sin_clasificar_avisos
               (drogueria_id, huellas, claves_ejes, sesiones, contador, primera_sesion_at, ultima_sesion_at)
        VALUES (p_drogueria_id, v_huellas, v_claves, v_sesiones, pg_catalog.cardinality(v_sesiones),
                p_primera_sesion_at, p_ultima_sesion_at)
        RETURNING id INTO v_id;
        RETURN QUERY SELECT v_id, TRUE, pg_catalog.cardinality(v_sesiones), FALSE;
        RETURN;
    END IF;

    -- The oldest notice absorbs the pattern and every other overlapped notice: union of keys and sessions; it
    -- counts as notified when any of them was.
    v_id := v_ids[1];
    SELECT COALESCE(pg_catalog.array_agg(DISTINCT u.x ORDER BY u.x), '{}') INTO v_huellas
      FROM (SELECT pg_catalog.unnest(b.huellas) AS x
              FROM public.formatos_sin_clasificar_avisos b WHERE b.id = ANY (v_ids)
            UNION ALL SELECT pg_catalog.unnest(v_huellas)) u;
    SELECT COALESCE(pg_catalog.array_agg(DISTINCT u.x ORDER BY u.x), '{}') INTO v_claves
      FROM (SELECT pg_catalog.unnest(b.claves_ejes) AS x
              FROM public.formatos_sin_clasificar_avisos b WHERE b.id = ANY (v_ids)
            UNION ALL SELECT pg_catalog.unnest(v_claves)) u;
    SELECT pg_catalog.array_agg(DISTINCT u.x ORDER BY u.x) INTO v_sesiones
      FROM (SELECT pg_catalog.unnest(b.sesiones) AS x
              FROM public.formatos_sin_clasificar_avisos b WHERE b.id = ANY (v_ids)
            UNION ALL SELECT pg_catalog.unnest(v_sesiones)) u;
    SELECT LEAST(pg_catalog.min(b.primera_sesion_at), p_primera_sesion_at),
           GREATEST(pg_catalog.max(b.ultima_sesion_at), p_ultima_sesion_at),
           pg_catalog.min(b.notificado_at)
      INTO v_primera, v_ultima, v_notificado_at
      FROM public.formatos_sin_clasificar_avisos b WHERE b.id = ANY (v_ids);

    UPDATE public.formatos_sin_clasificar_avisos AS a
       SET huellas = v_huellas, claves_ejes = v_claves, sesiones = v_sesiones,
           contador = pg_catalog.cardinality(v_sesiones),
           primera_sesion_at = v_primera, ultima_sesion_at = v_ultima,
           notificado_at = v_notificado_at, updated_at = pg_catalog.now()
     WHERE a.id = v_id;

    UPDATE public.formatos_sin_clasificar_avisos AS a
       SET estado = 'fusionado', fusionado_en = v_id, updated_at = pg_catalog.now()
     WHERE a.id = ANY (v_ids[2:]);

    RETURN QUERY SELECT v_id, FALSE, pg_catalog.cardinality(v_sesiones), v_notificado_at IS NOT NULL;
END;
$$;

REVOKE EXECUTE ON FUNCTION public.registrar_aviso_formato(UUID, TEXT[], TEXT[], UUID[], TIMESTAMPTZ, TIMESTAMPTZ, INTEGER) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.registrar_aviso_formato(UUID, TEXT[], TEXT[], UUID[], TIMESTAMPTZ, TIMESTAMPTZ, INTEGER) TO service_role;

CREATE OR REPLACE FUNCTION public.sesiones_sin_aviso(
    p_drogueria_id UUID,
    p_desde        TIMESTAMPTZ
)
RETURNS TABLE (session_id UUID, created_at TIMESTAMPTZ, huella TEXT, clave_ejes JSONB)
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = ''
AS $$
    SELECT v.session_id, v.created_at, v.huella, v.clave_ejes
      FROM public.v_formatos_sin_clasificar v
     WHERE v.drogueria_id = p_drogueria_id AND v.created_at >= p_desde
       AND NOT EXISTS (
           SELECT 1
             FROM public.formatos_sin_clasificar_avisos a
            WHERE a.drogueria_id = p_drogueria_id AND a.sesiones @> ARRAY[v.session_id]
       )
     ORDER BY v.created_at, v.session_id;
$$;

REVOKE EXECUTE ON FUNCTION public.sesiones_sin_aviso(UUID, TIMESTAMPTZ) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.sesiones_sin_aviso(UUID, TIMESTAMPTZ) TO service_role;


-- 0058: turno de entrega del aviso con el reloj de la base (comparativas 3.9b)

CREATE OR REPLACE FUNCTION public.tomar_turno_aviso_formato(
    p_aviso_id        UUID,
    p_plazo_segundos  INTEGER
)
RETURNS BOOLEAN
LANGUAGE sql
VOLATILE
SECURITY INVOKER
SET search_path = ''
AS $$
    WITH tomado AS (
        UPDATE public.formatos_sin_clasificar_avisos AS a
           SET notificando_desde = pg_catalog.now()
         WHERE a.id = p_aviso_id AND a.notificado_at IS NULL
           AND a.estado = 'abierto'
           AND (a.notificando_desde IS NULL OR a.notificando_desde < pg_catalog.now()
                - pg_catalog.make_interval(secs => p_plazo_segundos))
        RETURNING a.id
    )
    SELECT EXISTS (SELECT 1 FROM tomado);
$$;

REVOKE EXECUTE ON FUNCTION public.tomar_turno_aviso_formato(UUID, INTEGER) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.tomar_turno_aviso_formato(UUID, INTEGER) TO service_role;


-- =============================================================================
-- SECURITY INVOKER — obligatorio en vistas dentro de un sistema con RLS
-- Sin esto, las vistas corren con los privilegios de quien las creó (owner)
-- en vez de aplicar el RLS del usuario que consulta.
-- =============================================================================

ALTER VIEW v_precio_mercado_producto     SET (security_invoker = on);
ALTER VIEW v_presupuesto_revision        SET (security_invoker = on);
ALTER VIEW v_matching_pendiente          SET (security_invoker = on);
ALTER VIEW v_precios_especiales_vigentes SET (security_invoker = on);
ALTER VIEW v_renglones_ganados           SET (security_invoker = on);
ALTER VIEW v_entregas_pendientes         SET (security_invoker = on);
ALTER VIEW v_ofertas_sin_matchear        SET (security_invoker = on);
ALTER VIEW v_formato_para_prompt         SET (security_invoker = on);
ALTER VIEW v_compras_vs_cotizado         SET (security_invoker = on);
ALTER VIEW v_eventos_bloqueo             SET (security_invoker = on);
ALTER VIEW v_metricas_automatizacion     SET (security_invoker = on);
