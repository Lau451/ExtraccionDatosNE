-- 0057: notices of formats that keep falling in `otro` (comparativas-agente-formatos task 3.9b, design.md 3.9 /
-- DEC-10; odd/tasks/comparativas-3-9b-aviso-formatos.md T1, S1-S3, S6).
--
-- formatos_sin_clasificar_avisos keeps one open notice per pattern with its counter (notificaciones has no dedup
-- key, open state or counter). The presupuestacion detector (task 3.9b T3) groups the rows of
-- v_formatos_sin_clasificar (0055/0056) by huella and by clave_ejes and registers each pattern of 3 sessions in 90
-- days through registrar_aviso_formato. claves_ejes holds clave_ejes as canonical JSON text (sorted keys).
-- contador = distinct sessions ever absorbed; estado 'cerrado' and cerrado_at/cerrado_por are set by the
-- superadmin screen (task 3.9c).
-- RLS: admin and superadmin of the same droguería read (0051 pattern); no write policy (deny by default), only the
-- backend writes with service_role. The project's default privileges are revoked first (0055: they grant
-- everything in public to anon, authenticated and service_role).
-- registrar_aviso_formato takes a transaction advisory lock per droguería, so two validations of one droguería
-- cannot open two notices for one pattern; the oldest open notice of the droguería sharing a huella, a clave_ejes
-- or a session absorbs the pattern (union of keys and sessions), else a notice is inserted. SECURITY INVOKER with
-- search_path '' (0054); EXECUTE only for service_role.
-- ck_notif_tipo gains 'formato_sin_clasificar' (DROP + ADD as 0013; additive, no existing row changes); the
-- TipoNotificacion Literal in services/presupuestacion/notificaciones/models.py carries the same values.
-- Rerunnable (IF NOT EXISTS / OR REPLACE / IF EXISTS; REVOKE and GRANT are idempotent); no existing data changes.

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
  CONSTRAINT ck_fsca_estado CHECK (estado IN ('abierto', 'cerrado')),
  CONSTRAINT ck_fsca_contador CHECK (contador = cardinality(sesiones) AND contador > 0),
  CONSTRAINT ck_fsca_cerrado CHECK ((estado = 'cerrado') = (cerrado_at IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS ix_fsca_drogueria_abiertos
  ON public.formatos_sin_clasificar_avisos (drogueria_id, created_at) WHERE estado = 'abierto';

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
    p_ultima_sesion_at  TIMESTAMPTZ
)
RETURNS TABLE (aviso_id UUID, creado BOOLEAN, contador INTEGER)
LANGUAGE plpgsql
VOLATILE
SECURITY INVOKER
SET search_path = ''
AS $$
#variable_conflict use_column
DECLARE
    v_id       UUID;
    v_contador INTEGER;
BEGIN
    -- One detection per droguería at a time (risk item 4): released at the end of the caller's transaction.
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('registrar_aviso_formato:' || p_drogueria_id::text, 0));

    SELECT a.id INTO v_id
      FROM public.formatos_sin_clasificar_avisos a
     WHERE a.drogueria_id = p_drogueria_id
       AND a.estado = 'abierto'
       AND (a.huellas && p_huellas OR a.claves_ejes && p_claves_ejes OR a.sesiones && p_sesiones)
     ORDER BY a.created_at, a.id
     LIMIT 1
       FOR UPDATE;

    IF v_id IS NULL THEN
        INSERT INTO public.formatos_sin_clasificar_avisos AS a
               (drogueria_id, huellas, claves_ejes, sesiones, contador, primera_sesion_at, ultima_sesion_at)
        SELECT p_drogueria_id,
               COALESCE((SELECT pg_catalog.array_agg(DISTINCT h ORDER BY h) FROM pg_catalog.unnest(p_huellas) h), '{}'),
               COALESCE((SELECT pg_catalog.array_agg(DISTINCT c ORDER BY c) FROM pg_catalog.unnest(p_claves_ejes) c), '{}'),
               s.sesiones, pg_catalog.cardinality(s.sesiones), p_primera_sesion_at, p_ultima_sesion_at
          FROM (SELECT pg_catalog.array_agg(DISTINCT x ORDER BY x) AS sesiones
                  FROM pg_catalog.unnest(p_sesiones) x) s
        RETURNING a.id, a.contador INTO v_id, v_contador;
        RETURN QUERY SELECT v_id, TRUE, v_contador;
    ELSE
        UPDATE public.formatos_sin_clasificar_avisos AS a
           SET huellas = COALESCE((SELECT pg_catalog.array_agg(DISTINCT h ORDER BY h)
                                     FROM pg_catalog.unnest(a.huellas || p_huellas) h), '{}'),
               claves_ejes = COALESCE((SELECT pg_catalog.array_agg(DISTINCT c ORDER BY c)
                                         FROM pg_catalog.unnest(a.claves_ejes || p_claves_ejes) c), '{}'),
               sesiones = s.sesiones,
               contador = pg_catalog.cardinality(s.sesiones),
               primera_sesion_at = LEAST(a.primera_sesion_at, p_primera_sesion_at),
               ultima_sesion_at = GREATEST(a.ultima_sesion_at, p_ultima_sesion_at),
               updated_at = pg_catalog.now()
          FROM (SELECT pg_catalog.array_agg(DISTINCT x ORDER BY x) AS sesiones
                  FROM public.formatos_sin_clasificar_avisos b, pg_catalog.unnest(b.sesiones || p_sesiones) x
                 WHERE b.id = v_id) s
         WHERE a.id = v_id
        RETURNING a.contador INTO v_contador;
        RETURN QUERY SELECT v_id, FALSE, v_contador;
    END IF;
END;
$$;

REVOKE EXECUTE ON FUNCTION public.registrar_aviso_formato(UUID, TEXT[], TEXT[], UUID[], TIMESTAMPTZ, TIMESTAMPTZ) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.registrar_aviso_formato(UUID, TEXT[], TEXT[], UUID[], TIMESTAMPTZ, TIMESTAMPTZ) TO service_role;

ALTER TABLE public.notificaciones DROP CONSTRAINT IF EXISTS ck_notif_tipo;
ALTER TABLE public.notificaciones ADD CONSTRAINT ck_notif_tipo CHECK (tipo IN (
    'oc_creada', 'evento_vencido', 'evento_asignado', 'ia_completada',
    'error_automatizacion', 'comparativa_disponible', 'presupuesto_aprobado',
    'presupuesto_pendiente', 'proceso_por_vencer', 'entrega_atrasada',
    'precio_por_vencer', 'sistema', 'otro', 'pcp_cerrada', 'formato_sin_clasificar'
));

NOTIFY pgrst, 'reload schema';
