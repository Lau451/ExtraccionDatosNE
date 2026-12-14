-- Down of 0052: gives anon and authenticated back every privilege they held before (Supabase's defaults,
-- pg_class.relacl arwdDxtm). RLS still denies their writes (no INSERT/UPDATE/DELETE policy). service_role is
-- untouched.

GRANT ALL ON formatos_documento, formato_lecciones, formato_ejemplos TO anon, authenticated;

NOTIFY pgrst, 'reload schema';
