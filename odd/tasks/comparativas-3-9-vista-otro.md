# comparativas 3.9: view of sessions whose axes fall in `otro`

Task 3.9 of openspec/changes/comparativas-agente-formatos (design 3.9, DEC-10): extraccion_ia exposes a view over
processing_sessions.traza with the sessions that have an axis in `otro`, with the keys 3.9b groups by. Detection
and notification are 3.9b (presupuestacion).

## Specs

- S1. tasks.md 3.9: "Vista en `extraccion_ia` sobre `processing_sessions.traza` con los patrones que caen en `otro`
  (misma huella, o mismos valores en los ejes que sí encajaron), por droguería (design 3.9)."
- S2. User decision 2026-12-16: "Vista cruda, regla en 3.9b (Rec.)" — option text: "Una fila por sesión con algún
  eje en otro; los 90 días y el 3 se ajustan sin migración, como dice el design (valores iniciales, a ajustar)."
- S3. User decision 2026-12-16: "Por sesión con las dos claves (Rec.)" — option text: "Cada fila trae la huella y
  una clave de ejes (los ejes que no están en otro); 3.9b agrupa por una y por otra y une los avisos."
- S4. User decision 2026-12-16: "Los cuatro menos los que están en otro (Rec.)" — option text: "layout (sale de
  traza.perfil), clase_documento, marca_en y hojas; se excluyen los que valen otro. Hoy en la práctica solo
  clase_documento cae en otro."
- S5. User decision 2026-12-16: "Solo service_role (Rec.)" — option text: "security_invoker como todas las vistas,
  sin SELECT para anon ni authenticated: la lee el detector de 3.9b con service_role, filtrando por droguería. La
  traza tiene el perfil del documento."
- S6. User decision 2026-12-16 on verifier advisory A1: "Migración 0056: NULL en vez de {} (Rec.)" — option text:
  "La vista devuelve clave_ejes NULL cuando no queda ningún eje; esas sesiones solo se agrupan por huella. Con
  test. La aplicás en test y en prod".
- S7. User decision 2026-12-16 on the unverified rerun/down: "Lo corrés vos en test (Rec.)" — option text: "En el
  SQL editor de test: 0055 de nuevo, después la down, después la 0055. Yo chequeo cada paso en modo lectura".

## Tasks

- T1 [S1-S5] Migration 0055 view + down + structural test + schema snapshot. Route: worker, test-first. Risk: item
  2 (grants on a service_role-only view). Commit: own. DONE 475aa7d.
- T2 [S1-S5] User applies 0055 on test; read-only check; integration test with seeded sessions; tasks.md/design.md.
  DONE (see L5-L6).
- T3 [S6] Migration 0056 (clave_ejes NULL instead of {}) + down restoring 0055 + structural test + snapshot +
  integration test. Route: inline, test-first. Risk: item 2 (re-creates the service_role-only view). Commit: own.
  DONE d5bf19c, 17f36c6.
- T4 [S6-S7] User runs the one-pass check script on test (0055 twice, its down, 0055, 0056 twice, its down, 0056);
  read-only check; integration test green. DONE (L11).

## Log

- L1. Exploration (gentle-ai-explore): processing_sessions.traza JSONB exists (0049) and formato_documento_id
  (0049, FK 0051); the trace keys huella, clase_documento, marca_en, hojas are top-level, layout only at
  traza->'perfil'->>'layout' (robot_comparativas.py:1257-1265); axes with `otro`: clase_documento and marca_en
  (fijar_marca_en rewrites marca_en otro, so in practice only clase_documento); traces before 2.5/3.0 have null
  axes. Views use `WITH (security_invoker = true)` (0008:318-338) and structural tests
  (tests/extraccion/test_migracion_0049_traza.py). Test project: 164 sessions, 0 with traza. Presupuestacion reads
  no processing_sessions today; the view is the contract (design section 2).
- L2. Parent design for T1: view `public.v_formatos_sin_clasificar` WITH (security_invoker = true), one row per
  processing_sessions row whose traza has clase_documento = 'otro' or marca_en = 'otro' (a null axis is not
  `otro`: old traces drop out); columns session id, drogueria_id, created_at, huella (traza->>'huella', may be
  null), layout (traza->'perfil'->>'layout'), clase_documento, marca_en, hojas, ejes_en_otro text[] (names of the
  axes equal to 'otro', fixed order), clave_ejes jsonb (the four axes minus those in otro and minus nulls; same
  value for equal axes so 3.9b can group by it), formato_documento_id; plus doc type / client columns only if
  processing_sessions has them. REVOKE ALL FROM PUBLIC, anon, authenticated; GRANT SELECT TO service_role.
  Rerunnable; NOTIFY pgrst. No table change, no data change.
- L3. T1 (worker, test-first: RED 6 failed, GREEN 6 passed): 0055 creates public.v_formatos_sin_clasificar
  (security_invoker; one row per session with clase_documento or marca_en = 'otro'; columns session_id,
  drogueria_id, created_at, doc_type, doc_name, huella, layout, clase_documento, marca_en, hojas, ejes_en_otro
  text[], clave_ejes jsonb, formato_documento_id; no client column exists in processing_sessions); down drops it.
  The snapshot gains processing_sessions.traza (missing since 0049). Read-only MCP: the SELECT over a CTE with
  sample traces keeps the otro rows and drops non-otro, null-axis and null-trace rows; EXPLAIN on the live table
  resolves (0 rows today).
- L4. Parent (test-first: RED 2 failed, GREEN 16 passed with 0049/0054): the REVOKE also covers service_role
  before GRANT SELECT, because a simple view is auto-updatable and Supabase's default privileges would let
  service_role write through it.
- L5. User: "aplicada" (0055 on test). Read-only MCP check: the view exists, reloptions security_invoker=true,
  relacl {postgres=arwdDxtm, service_role=r}; has_table_privilege: anon and authenticated nothing, service_role
  SELECT only.
- L6. T2: tests/extraccion/test_v_formatos_sin_clasificar_integration.py (6 tests, seeded sessions on the test
  project): otro rows in, fitting / null-axis / null-trace rows out; columns; ejes_en_otro order and clave_ejes
  without the otro axes; equal clave_ejes for different huellas; authenticated admin gets 42501; service_role
  update/delete through the view get 42501 and the row stays. 12 passed with the structural test; no seeded rows
  left. tasks.md 3.9 checked and design.md 3.9 describes the view. 3.9 closed; next is 3.9b (PA-9 first).
- L7. PA-9 decided by the user: "Vista de administración (Rec.)" (bd25b33). Native review over
  519d0899..bd25b33 (escalated item 2, lenses risk + reliability): approved, lineage review-c3015efc5c2c299c;
  advisory R3-001 (clave_ejes null stripping not proved against the database). gentle-ai-verify: S1-S5 pass,
  12 passed; advisories A1 (a trace with only clase_documento otro gives clave_ejes {} and would group unrelated
  sessions: a 3.9b grouping-rule concern), A2 (no INSERT / anon test). Pinning tests added for R3-001 and A2
  (behavior already in place, so no RED): 15 passed.
- L8. User: "pushea y antes de empezar con la 3.9b arregla los hallazgos". Pushed e0b3b6c. R3-001 and A2 were
  already fixed; A1 and the rerun/down check decided as S6-S7. A3 (integration test needs the workspace .env) is
  not a defect.
- L9. T3 (test-first: RED 7 failed, the 6 structural for missing files and the integration one receiving {}):
  0056 wraps clave_ejes in NULLIF(..., '{}'::jsonb) and says so in the view comment; the down is the 0055
  statements verbatim (CREATE OR REPLACE back). The 0055 structural test now only pins the grants in the
  snapshot, whose view is 0056's. Structural GREEN 21 passed with 0053/0054/0055; integration waits for 0056 on
  test. Check script for T4 written to the OS temp dir (verif-0056/verificar_0055_0056_test.sql): one
  transaction, a RAISE EXCEPTION per step on view presence, clave_ejes form and ACL; ends with 0056 applied.
- L10. Native review of d5bf19c (escalated item 2, lenses risk + reliability): approved, lineage
  review-6e080dad46c2d6fb; advisory R3-001: the check script lives only in the temp dir, so the round-trip proof
  is not reproducible. Fixed: moved to supabase/checks/verificar_0055_0056_test.sql (temp copy removed) with a
  structural test that it contains the committed migrations verbatim in order and six step checks.
- L11. User: "aplicada" (check script run on test; it is one transaction, so finishing means every step check
  passed). Read-only MCP: the view has the 0056 clave_ejes and comment, security_invoker=true, relacl
  {postgres=arwdDxtm, service_role=r}; anon/authenticated no SELECT, service_role SELECT only. Integration +
  structural: 23 passed; no seeded rows left. T3 and T4 DONE. Production: 0055 and 0056 pending (user).
