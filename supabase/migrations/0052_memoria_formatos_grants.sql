-- 0052: the format memory tables (0051) are read-only from the Data API.
--
-- 0051 granted SELECT to authenticated but never revoked Supabase's default privileges: anon and authenticated
-- kept every privilege (pg_class.relacl arwdDxtm), and only RLS stopped writes (TRUNCATE is not even under RLS).
-- After 0052: authenticated reads (RLS fdoc_sel / flec_sel / fej_sel), anon gets nothing, only the backend writes
-- with service_role (docs/reglas-globales.md 2.3), which keeps its 0051 grants untouched. Policies and RLS do
-- not change. Rerunnable: REVOKE and GRANT are idempotent.
-- (odd/tasks/comparativas-3-5-aislamiento.md T3, S6, S9, L4)

REVOKE ALL ON formatos_documento, formato_lecciones, formato_ejemplos FROM anon, authenticated;
GRANT SELECT ON formatos_documento, formato_lecciones, formato_ejemplos TO authenticated;

NOTIFY pgrst, 'reload schema';
