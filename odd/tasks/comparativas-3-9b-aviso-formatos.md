# comparativas 3.9b: notice `formato_sin_clasificar` when a pattern keeps falling in `otro`

Task 3.9b of openspec/changes/comparativas-agente-formatos (design 3.9, DEC-10): presupuestacion detects, from the
view v_formatos_sin_clasificar (0055/0056), patterns of 3 documents in `otro` within 90 days, keeps one open notice
per pattern with a counter and notifies the droguería's admins. The superadmin screen is task 3.9c.

## Specs

- S1. tasks.md 3.9b: "Test + aviso `formato_sin_clasificar` en `presupuestacion/notificaciones`: 3 documentos del
  mismo patrón en 90 días, un aviso abierto por patrón con contador, al admin de la droguería y al equipo de
  desarrollo (canal en PA-9: vista de administración, decidido 2026-12-16). No bloquea la extracción."
- S2. design.md 3.9: "**Patrón**: dos sesiones de la misma droguería son el mismo patrón si tienen la misma huella, o
  los mismos valores en los ejes que sí encajaron." / "**Regla**: 3 documentos del mismo patrón con algún eje en
  `otro` en 90 días, dentro de la droguería. Valores iniciales, a ajustar con datos reales." / "**Un aviso por
  patrón**, no por documento: si siguen llegando documentos, se actualiza el contador del aviso abierto."
- S3. 3.9 S3 (user 2026-12-16): "Cada fila trae la huella y una clave de ejes (los ejes que no están en otro); 3.9b
  agrupa por una y por otra y une los avisos." 0056 (S6 of 3.9): clave_ejes NULL "esas sesiones solo se agrupan por
  huella".
- S4. User decision 2026-12-16: "Al validar una extracción (Rec.)" — option text: "Junto a la notificación de
  comparativa disponible, con try/except. Mira los últimos 90 días de la droguería, así que cuenta también sesiones
  nunca validadas".
- S5. User decision 2026-12-16: "Partir: 3.9b backend, 3.9c pantalla (Rec.)" — option text: "3.9b: migración,
  detector, avisos y notificación al admin. 3.9c: listado en /superadmin con contador y acción de cerrar el aviso".
- S6. design.md 3.9: "El aviso no bloquea la extracción." design.md 4: "Todas las tablas llevan `drogueria_id NOT
  NULL`, RLS por droguería y `.down.sql` (DEC-1)."
- S7. User 2026-12-22 on the verifier's advisories 2 and 3: "hacxe los arreglos y despues empeza la 3.9" (the
  duplicate notification after a merge; the lease measured with the app clock).

## Tasks

- T1 [S1-S3, S6] Migration 0057: table formatos_sin_clasificar_avisos + RLS + grants, function
  registrar_aviso_formato (advisory lock per droguería), ck_notif_tipo widened with formato_sin_clasificar; down;
  structural test; snapshot. Route: inline, test-first. Risk: items 2 (RLS/grants) and 4 (concurrent detections).
  Commit: own.
- T2 [S1-S3] User applies 0057 on test; read-only check; integration test of registrar_aviso_formato.
- T3 [S1-S4, S6] Detector + notification to the droguería's active admins + TipoNotificacion literal + hook in
  validar_extraccion (try/except, service client); unit tests of the grouping; integration test end to end.
  Route: inline, test-first. Risk: item 4 (via T1's function). Commit: own.
- T4 [S1, S5] tasks.md 3.9b checked, 3.9c line added; design.md 3.9 describes the notice table and rule.
- T5 [S7] Migration 0058 tomar_turno_aviso_formato (lease with the database clock) + down + structural test +
  snapshot; detector dedup over the notice and every notice merged into it; unit + integration tests. Route: inline,
  test-first. Risk: item 2 (service_role-only function) and 4 (lease). Commit: own.

## Log

- L1. User: "dale si" (start 3.9b after closing 3.9).
- L2. Exploration (gentle-ai-explore): notificaciones has no dedup key, open state or counter; one row per
  recipient; ck_notif_tipo in the base schema, widened before by 0013 (DROP + ADD) and mirrored in the
  TipoNotificacion Literal (models.py:6-16). Producers run inline; _notificar_reemplazo_comparativa
  (presupuestacion/extraccion/service.py:1340, called after validation at :1757 in try/except) is the
  non-blocking precedent; recipients via repo.listar_usuarios_por_rol (active users by role). The extraction
  service closes sessions (persistent_chunking.cerrar_sesion) and cannot call presupuestacion (design 2).
  "Equipo de desarrollo" = superadmin; the only cross-droguería screen is /superadmin/empresas.
- L3. Parent design (agent-owned technical choices, within S1-S6):
  - Table formatos_sin_clasificar_avisos: id, drogueria_id NOT NULL, estado abierto|cerrado, huellas text[],
    claves_ejes text[] (canonical JSON text of clave_ejes), sesiones uuid[], contador int, primera_sesion_at,
    ultima_sesion_at, created_at, updated_at, cerrado_at, cerrado_por (3.9c). RLS: SELECT for admin and
    superadmin of the same droguería (0051 pattern); writes only service_role.
  - Function registrar_aviso_formato(drogueria, huellas, claves, sesiones, primera, ultima): takes
    pg_advisory_xact_lock per droguería; the oldest open notice of the droguería sharing a huella or a clave
    absorbs the pattern (union of sessions/huellas/claves, contador = distinct sessions, ultima = greatest),
    else inserts one; returns the notice id and whether it was created. EXECUTE service_role only.
  - Detector: view rows of the droguería within 90 days, minus sessions already in a closed notice; sessions
    linked by equal huella or equal non-null clave_ejes are one pattern (connected groups, "une los avisos");
    a pattern with >= 3 sessions is registered; a created notice notifies each active admin once; a growing
    counter does not notify again. The counter is cumulative (distinct sessions ever absorbed); the 90 days
    only gate opening.
- L4. T1 (test-first: RED 8 failed, GREEN 8 passed; 31 with the 0053-0056 structural tests): 0057 creates
  formatos_sin_clasificar_avisos (CHECKs: estado, contador = cardinality(sesiones) > 0, cerrado iff cerrado_at;
  partial index of open notices), RLS SELECT for admin/superadmin of the same droguería, REVOKE ALL from PUBLIC,
  anon and authenticated before the grants; registrar_aviso_formato (plpgsql, SECURITY INVOKER, search_path '',
  advisory xact lock per droguería, oldest open notice sharing huella/clave/session absorbs, else insert; returns
  aviso_id, creado, contador); ck_notif_tipo and TipoNotificacion gain formato_sin_clasificar (moved here from T3
  so the CHECK and the Literal are pinned together). The down drops both and restores the CHECK without deleting
  rows (fails if such notifications exist). Snapshot updated.
- L5. Native review of 0e7bb64 (escalated item 2, item 4 named; lenses risk, resilience, reliability): approved,
  lineage review-a44b1a6c63f20a39, 5 warnings, all fixed before 0057 is applied anywhere (test-first: RED 5,
  GREEN 34 with 0053-0056): R3-001 a pattern bridging two open notices left two open -> the oldest absorbs every
  overlapped open notice, the others become estado 'fusionado' with fusionado_en; R3-002 NULL entries are
  filtered (and ck_fsca_sin_nulos forbids them), no session -> RAISE; R4-001 the down restores the CHECK before
  dropping anything; R4-002 creado is one-shot -> column notificado_at and the function returns notificado, so
  the detector (T3) claims the notification (conditional UPDATE where notificado_at IS NULL), sends it and
  clears the claim on failure. R3-003 (no behavioral test of the function) is T2.
- L6. T2 test written ahead (tests/notificaciones/test_registrar_aviso_formato_integration.py, 9 tests: create,
  absorb by huella/clave/session, bridge merge, NULLs, closed notice, notificado, other droguería, 4 concurrent
  calls -> one notice, admin RLS read / comercial nothing / no execute, insert or update): RED against test (no
  table/function yet); waits for the user to apply 0057.
- L7. T3 (test-first: RED import error and 2 hook failures; GREEN): notificaciones/formatos_sin_clasificar.py
  (agrupar_patrones union-find over huella and canonical clave_ejes, clave_canonica, detectar_formatos_sin_clasificar:
  paginated view read of the last 90 days, minus sessions of closed notices, registrar_aviso_formato per pattern,
  claim -> notify each active admin -> release on failure; no admins leaves it pending); repository functions;
  hook in validar_extraccion after the comparativa notice, try/except, same service client. The OC validation
  returns early (_validar_y_materializar_orden_compra) and does not trigger it: formats come from comparativas.
  test_formato_al_validar.py's fake client records every query, so its fixture stubs the detector. Unit suites
  (extraccion, notificaciones, arquitectura, extraccion_validacion, extraccion_agente): 1693 passed; 4 failures in
  test_comparativas_agente_fachada.py exist without these changes too (expected trace lacks the embedding keys of
  3.7 T3b), out of scope. End-to-end test tests/notificaciones/test_formatos_sin_clasificar_integration.py (5
  tests) waits for 0057 on test. docs/modulos/notificaciones/README.md updated.
- L8. Native review of fa06587 (escalated item 4; lenses resilience, reliability): approved, lineage
  review-26e253ccb7b7e8ce, 10 findings (6 warnings, 4 suggestions). User standing instruction (3.9): "arregla los
  hallazgos". Fixed by a small redesign while 0057 is still unapplied (test-first: RED 8 structural + import
  error; GREEN):
  - R3-002 (window gated the counter), R4-003 (every pattern re-registered on every validation), R4-005 (unbounded
    read of closed notices): new sesiones_sin_aviso(drogueria, desde) returns the view's rows in no notice (any
    state), GIN index ix_fsca_sesiones; registrar_aviso_formato gains p_minimo: an overlapping open notice absorbs
    any size, otherwise p_minimo sessions open one, else no row. The detector registers only components of new
    sessions that reach 3 or share a key with an open notice; nothing new -> no RPC.
  - R3-001/R4-001 (partial delivery duplicated), R4-002 (claim stuck forever): notificando_desde is a 10-minute
    lease (LEASE_NOTIFICACION) taken with a conditional UPDATE; each admin is skipped when a notification with
    metadata->>aviso_id already exists; notificado_at is set after every admin got it; a failure releases the lease
    and a failed release is logged without hiding the delivery error. Every open notice not notified is retried
    on each validation (avisos_pendientes_de_notificar).
  - R4-004: a registration failure is logged per pattern and the others go on. R3-005: pagination until an empty
    page (500 per page). R3-003: tests/notificaciones/test_formatos_sin_clasificar_detector.py (13 tests, mocked
    repo) pins the orchestration. R3-004: the end-to-end fixture uses a per-test huella and layout.
  Unit suites: 1708 passed; the same 4 pre-existing failures of test_comparativas_agente_fachada.py.
- L9. User applied 0057 on test: "ERROR: 42601: syntax error at or near \"$\" LINE 185: AS $". Native review of
  6623b7c found the same blocker (R3-001/R4-001: sesiones_sin_aviso dollar-quoted with a lone $; the structural
  helper split on "$;" and hid it). Nothing was applied (read-only check). Corrected in 23129c4 with a test that
  rejects a lone $ (RED, then GREEN); correction validated, review approved (lineage review-69680384919dcd6f).
- L10. User reapplied 0057: the SQL editor reported "Connection terminated due to connection timeout", but the
  read-only check showed everything applied (table, both functions, CHECK with formato_sin_clasificar, RLS with
  fsca_sel only, indexes pkey / ix_fsca_drogueria_abiertos / ix_fsca_sesiones, anon nothing, authenticated SELECT
  only and no EXECUTE) and nothing running or waiting on a lock. Integration (function 10, end to end 8,
  notificaciones service, view 0055/0056): 36 passed. T2 done.
- L11. Review advisories of 6623b7c: R3-002 already handled (listar_admins_activos orders by id); R3-003 fixed with
  keyset pagination on (created_at, session_id) in listar_sesiones_sin_aviso; R4-002 fixed: reading the new
  sessions is wrapped on its own, so the delivery of pending notices always runs. Test-first (RED 3, GREEN 27).
  tasks.md 3.9b checked and 3.9c added; design.md 3.9 describes the notice table, detector and delivery.
- L12. User 2026-12-22: "bien pushea, las migraciones ya estan en produccion" (0055, 0056 and 0057 applied in
  production by the user).
- L13. User left the accumulated branch candidate since 1c5cac8 (target sha256:40886f45...) unreviewed again:
  "Dejarlo sin revisar (Rec.)".
- L14. gentle-ai-verify (e1ddf25..9355650): S1-S6 met, no blockers; 65 passed (0057 structural + tests/notificaciones
  with integration). Not run by it: the hook tests (run by the parent: 27 passed, and inside the 1712-passed unit
  suite) and executing the down (read only). Advisories: (1) the down header overstated statement-by-statement
  safety -> rewritten to require one transaction; (2) a narrow duplicate when a partially delivered newer notice is
  merged into an older never-notified one; (3) lease times come from the app clock. Regression tests added: two
  concurrent detections notify once; a superadmin reads every droguería and still cannot execute.
- L15. T5 (test-first: RED 18, GREEN 44 structural + unit): 0058 adds tomar_turno_aviso_formato(aviso, plazo
  segundos), which sets and compares notificando_desde with now() of the database (only open, not notified notices);
  repository.tomar_turno_notificacion calls it and no longer passes the app time; avisos_fusionados_en follows
  fusionado_en transitively and admin_ya_notificado checks the notice and all of them, so an admin who got a notice
  later merged into another is not notified again. Integration tests (merge dedup, lease with the database clock)
  wait for 0058 on test.
- L16. Native review of 09aafaa (escalated item 2; lenses risk, resilience, reliability): approved, lineage
  review-6a741852a1516e69, 4 advisories, fixed (test-first: RED 2, GREEN 24): R3-001/R4-001 code deployed before 0058
  (or 0058 reverted) would fail every lease -> tomar_turno_notificacion falls back to the 0057 conditional UPDATE with
  the app clock on PGRST202 and logs a warning, any other RPC error still raises; R3-002 the 0058 down header now
  describes that fallback; R3-003 the clock integration test no longer depends on the runner's clock (live lease
  right after taking it; a one-hour-old one is taken over).
