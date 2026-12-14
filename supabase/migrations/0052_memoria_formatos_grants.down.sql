-- Down of 0052: gives anon and authenticated back every privilege they held before (Supabase's defaults,
-- pg_class.relacl arwdDxtm on PostgreSQL 17, where ALL includes MAINTAIN). RLS denies their INSERT, UPDATE and
-- DELETE (no write policy), but not TRUNCATE, which RLS does not govern: this is the pre-0052 exposure, back.
-- service_role is untouched.

GRANT ALL ON formatos_documento, formato_lecciones, formato_ejemplos TO anon, authenticated;

NOTIFY pgrst, 'reload schema';
