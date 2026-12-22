-- 0057: notices of formats that keep falling in `otro` (comparativas-agente-formatos task 3.9b, design.md 3.9 /
-- DEC-10; odd/tasks/comparativas-3-9b-aviso-formatos.md T1, S1-S3, S6).
--
-- formatos_sin_clasificar_avisos keeps one open notice per pattern with its counter (notificaciones has no dedup
-- key, open state or counter). The presupuestacion detector (task 3.9b T3) groups the rows of
-- v_formatos_sin_clasificar (0055/0056) by huella and by clave_ejes and registers each pattern of 3 sessions in 90
-- days through registrar_aviso_formato. claves_ejes holds clave_ejes as canonical JSON text (sorted keys).
-- contador = distinct sessions ever absorbed; estado 'cerrado' and cerrado_at/cerrado_por are set by the
-- superadmin screen (task 3.9c). notificado_at is set once every active admin of the droguería has the notice's
-- notification; notificando_desde is a 10-minute lease the detector takes while it delivers, so two detections do not
-- send twice and a lease left by a dead request expires (reviews R4-002 of T1 and R3-001/R4-001/R4-002 of T3).
-- estado 'fusionado' + fusionado_en: a pattern that bridges two open notices folds the newer into the oldest
-- (review R3-001), so one connected pattern keeps one open notice.
-- RLS: admin and superadmin of the same droguería read (0051 pattern); no write policy (deny by default), only the
-- backend writes with service_role. The project's default privileges are revoked first (0055: they grant
-- everything in public to anon, authenticated and service_role).
-- registrar_aviso_formato takes a transaction advisory lock per droguería, so two validations of one droguería
-- cannot open two notices for one pattern. NULL entries of the parameters are dropped (review R3-002). The oldest
-- open notice of the droguería sharing a huella, a clave_ejes or a session absorbs the pattern and every other open
-- notice it overlaps (union of keys and sessions; the others become 'fusionado'), whatever its size; with no such
-- notice, a pattern of at least p_minimo sessions opens one and a smaller one returns no row (review R3-002 of T3:
-- the 90 days only gate opening). It returns the notice, whether it was created, its counter and whether its
-- admins were already notified.
-- sesiones_sin_aviso returns the view's rows of one droguería since p_desde whose session is in no notice of the
-- droguería (any state), so a validation reads only new sessions and never the history of closed notices (reviews
-- R4-003/R4-005 of T3); ix_fsca_sesiones (GIN) serves the containment.
-- SECURITY INVOKER with search_path '' (0054); EXECUTE only for service_role.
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

ALTER TABLE public.notificaciones DROP CONSTRAINT IF EXISTS ck_notif_tipo;
ALTER TABLE public.notificaciones ADD CONSTRAINT ck_notif_tipo CHECK (tipo IN (
    'oc_creada', 'evento_vencido', 'evento_asignado', 'ia_completada',
    'error_automatizacion', 'comparativa_disponible', 'presupuesto_aprobado',
    'presupuesto_pendiente', 'proceso_por_vencer', 'entrega_atrasada',
    'precio_por_vencer', 'sistema', 'otro', 'pcp_cerrada', 'formato_sin_clasificar'
));

NOTIFY pgrst, 'reload schema';
