# comparativas 3.5: one droguería never retrieves another's formats, lessons or examples

Task 3.5 of openspec/changes/comparativas-agente-formatos: isolation tests for the format memory (migration 0051
tables formatos_documento, formato_lecciones, formato_ejemplos), on fakes and against the Supabase test project.

## Specs

- S1. tasks.md 3.5 as written: "Test de aislamiento: una droguería no recupera formatos ni lecciones de otra."
  design.md:288-289: "Todas las tablas llevan `drogueria_id NOT NULL`, RLS por droguería y `.down.sql` (DEC-1). No
  hay filas compartidas entre droguerías."
- S2. User decision 2026-12-14: "Simulado + base real (Rec.)" — option text: "Tests simulados para el hueco del nivel
  formato y ejemplos, más tests `integration` contra el proyecto Supabase de pruebas: un admin de A no ve filas de B
  en las 3 tablas, no puede escribir, y la base rechaza una lección o ejemplo que apunte a un formato de otra
  droguería. Crean y borran sus propias filas."
- S3. User answer 2026-12-14: "Sí, es de pruebas" — the `.env` Supabase is a test project, separate from production;
  the `integration` tests may run against it.
- S4. Fake gap: memoria.recuperar for droguería A that finds its own format must return no formato-level lesson and
  no example belonging to droguería B, even when B's rows carry A's formato_id (the formato-level and examples
  queries run only when a format is found).
- S5. Real DB, RLS read: an authenticated admin of A, querying each of the 3 tables with no filter, sees A's rows and
  none of B's.
- S6. Real DB, RLS write: an authenticated admin (A) cannot INSERT, UPDATE or DELETE in the 3 tables (grants are
  SELECT only); B's and A's rows stay unchanged after the attempts.
- S7. Real DB, composite FKs: with the service_role client, inserting a formato_lecciones or formato_ejemplos row of
  droguería B whose formato_id belongs to A is rejected, and nothing is stored.
- S9. User decision 2026-12-14: "Migración 0052 ahora (Rec.)" — option text: "Agrego 0052 (+ .down.sql): REVOKE ALL
  a anon y authenticated en las 3 tablas, GRANT SELECT a authenticated, como el patrón de terceros/pcp/marcas. El
  test exige error de permiso en toda escritura. Vos aplicás la migración en pruebas y producción."
  service_role keeps its privileges (the backend writes with it). Once 0052 is applied, S6 requires a permission
  error (42501) on every INSERT, UPDATE and DELETE attempt.
- S8. Every integration test creates its own droguerías, users and rows and removes them afterwards; it never reads
  or changes rows it did not create.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 | S1-S8 | gentle-ai-worker (context backstop): fake test in test_memoria.py + integration test file | ff13010 |
| T3 | S6, S9 | gentle-ai-worker: migration 0052 + .down.sql, static SQL test, tighten S6 (own commit, Risk item 2) | 4ad4e7e, 021985b |
| T4 | S6, S9 | gentle-ai-verify (Risk item 2) + native review of the T3 commit; integration run after the user applies 0052 | review-386962d70da59433; L7, L8 |
| T2 | S1-S9 | close: tasks.md 3.5, this document, mirror | this commit |

## Log

- L1. User 2026-12-14: "SI" (push 3.4 and start 3.5).
- L2. Map (gentle-ai-explore 2026-12-14): isolation is proven only on fakes. tests/extraccion_agente/test_memoria.py
  test_nada_de_otra_drogueria (:357-374, B's format is never found so formato-level lessons and examples queries
  never run), test_cada_consulta_filtra_por_drogueria (:376-393, filter only), test_la_misma_huella_en_otra_drogueria
  (:236-244); tests/extraccion_validacion/test_formato_al_validar.py :248-285 (repository). 0051 RLS checked only
  as SQL text (tests/extraccion/test_migracion_0051_memoria_formatos.py). DB pattern to copy:
  tests/conftest.py:181-222 crear_usuario_autenticado (service_client, seed_drogueria), example
  tests/notificaciones/test_service.py:138-167 (@pytest.mark.integration), second droguería created in-test as in
  tests/comparativas/test_service.py:76-91. RLS policy: get_rol() IN ('superadmin','admin') AND
  mismo_tenant(drogueria_id). Production reads use service_role (bypasses RLS): the code filters are the real
  isolation there.
- L3. User decisions 2026-12-14: S2, S3.
- L4. T1 2026-12-14 (worker): S4 fake test (meaningful: skipping the drogueria_id filter breaks it), integration file
  tests/extraccion_agente/test_memoria_aislamiento_rls.py 8 passed on project grnamollopxdlstcpxhc (0051 present),
  test_memoria.py 30 passed, full suite 3112 passed. No isolation defect. Cleanup checked by read-only SQL. Finding:
  pg_class.relacl of the 3 tables is authenticated=arwdDxtm and anon=arwdDxtm (Supabase default privileges; 0051's
  GRANT SELECT never revokes them); RLS alone blocks writes (INSERT 42501, UPDATE/DELETE 0 rows), so S6 was relaxed
  to "error or 0 rows, rows unchanged". Commit ff13010. (Correction, T4 verify: terceros / pcp / marcas have
  REVOKE ALL only in their .down.sql, not in the up; the closest up precedent is 0044 REVOKE DELETE. Live
  terceros and marcas show the same anon=arwdDxtm default exposure, out of this task's scope.)
- L5. User decision 2026-12-14: S9.
- L6. T3 2026-12-14 (worker): 0052 up REVOKE ALL FROM anon, authenticated + GRANT SELECT TO authenticated, down GRANT
  ALL TO anon, authenticated; static test RED 3 (file missing) -> GREEN; S6 now requires 42501 on every write;
  integration before applying 0052: 3 failed (S6, UPDATE returns 0 rows), 5 passed; full suite 3115 passed. Commit
  4ad4e7e.
- L7. T4 2026-12-14: native review review-386962d70da59433 (risk, reliability; escalated item 2) approved with
  R1-001 (down also restores TRUNCATE, not governed by RLS; comment overstated) and R3-001 (docs snapshot service_role
  line under the 0052 comment, no drift test). gentle-ai-verify: S6 and S9 pass-pending-apply; live PostgreSQL 17.6,
  relacl arwdDxtm for anon/authenticated/service_role on the 3 tables, grantor postgres; no other writer (only
  memoria.py and presupuestacion repository, both service_role; no functions or triggers); its pytest run was blocked
  in scratch (.env is a protected path). Parent fix 021985b: accurate comments, snapshot attributes service_role to
  0051, tests pin the down roles and the snapshot (mutant caught); 0051+0052 static tests 15 passed in the workspace.
  Pending: the user applies 0052 on the test project, then the integration file must give 8 passed; then production.
- L8. User 2026-12-14: "APLICADA" (0052 on the test project). Read-only check: relacl of the 3 tables is
  {postgres=arwdDxtm, service_role=arwdDxtm, authenticated=r}, anon gone. Integration file 8 passed (S5 x3, strict S6
  x3, S7 x2). Task 3.5 DONE. Pending: apply 0052 in production. Out of scope: terceros and marcas keep anon=arwdDxtm.
