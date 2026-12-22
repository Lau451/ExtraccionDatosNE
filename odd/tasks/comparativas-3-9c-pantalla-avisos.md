# comparativas 3.9c: superadmin screen of unclassified-format notices

Task 3.9c of openspec/changes/comparativas-agente-formatos (design 3.9, PA-9): the development team (superadmin) sees
the open notices of formatos_sin_clasificar_avisos (migration 0057, task 3.9b) of every droguería and closes them.

## Specs

- S1. tasks.md 3.9c: "Pantalla `/superadmin/formatos-sin-clasificar` (patrón de `/superadmin/empresas`, capacidad de
  superadmin): listado de avisos abiertos de todas las droguerías con contador, huellas y fechas, y acción de
  cerrar el aviso (`estado = 'cerrado'`, `cerrado_at`, `cerrado_por`)."
- S2. PA-9 (design.md, decided 2026-12-16 by the user): "Vista de administración (Rec.)" — option text: "Pantalla/
  listado interno con los avisos abiertos y su contador; sin infraestructura nueva de correo".
- S3. User 2026-12-16: "Partir: 3.9b backend, 3.9c pantalla (Rec.)" — option text: "3.9b: migración, detector,
  avisos y notificación al admin. 3.9c: listado en /superadmin con contador y acción de cerrar el aviso".
- S4. design.md 3.9: "Al revisar el aviso: si era un tipo existente mal clasificado, se corrige el analizador con un
  test; si es un formato nuevo, se agrega el valor al eje con sus documentos de control." (the screen only closes the
  notice; the follow-up work stays manual). A closed notice no longer absorbs sessions: the same pattern opens a new
  one (3.9b, test_las_sesiones_de_un_aviso_cerrado_no_vuelven_a_contar).

## Tasks

- T1 [S1-S4] Backend + frontend in one unit: capability `formatos_sin_clasificar.gestionar` (superadmin only) in the
  four synced places; `GET /notificaciones/formatos-sin-clasificar` (open notices of every droguería, oldest first)
  and `PATCH /notificaciones/formatos-sin-clasificar/{aviso_id}/cerrar` (service client, only an open notice; 404
  otherwise) guarded by `require_capacidad`; route `/superadmin/formatos-sin-clasificar`, sidebar link, screen with
  droguería name, contador, huellas, claves de ejes, first/last session dates and a confirmed "Cerrar" action; tests
  on both sides; docs. Route: gentle-ai-worker, test-first. Risk: item 2 (new capability and guarded endpoints).
  Commit: own.
- T2 [S1] Parent: review, independent verify, integration check against the test project.

## Log

- L1. User 2026-12-22: "hacxe los arreglos y despues empeza la 3.9" (after the 3.9b fixes, start 3.9c).
- L2. Exploration (gentle-ai-explore): /superadmin/empresas = route
  frontend/src/routes/_authenticated.superadmin.empresas.tsx (beforeLoad requireCapacidad('droguerias.gestionar')),
  feature frontend/src/features/gestion-empresas/GestionEmpresas.tsx (react-query, plain Tailwind table,
  ConfirmDialog), API client frontend/src/lib/api/droguerias.ts (presupuestacionFetch), sidebar
  frontend/src/features/shell/Sidebar.tsx:54 (tested in Sidebar.test.tsx). Capabilities: services/shared/permisos.py
  MATRIZ, tests/shared/test_permisos.py literal copy, frontend/src/features/auth/capacidades.ts CAPACIDADES,
  frontend/src/test/capacidades.ts MATRIZ_ESPEJO (tests/arquitectura/test_capacidades_frontend.py keeps them equal).
  Guards: Depends(require_capacidad(...)) (services/shared/auth.py:96), never role tuples
  (tests/arquitectura/test_permisos_centralizados.py); guarded routes need no entry in test_guards_por_ruta.py
  _SIN_GUARD. notificaciones/router.py is mounted by services/presupuestacion/modulos.py:67. Caller id: usuario.id.
  Writes to formatos_sin_clasificar_avisos only with service_role; superadmin reads every droguería by RLS
  (mismo_tenant). listarDroguerias() gives the names. Docs: docs/modulos/frontend_login/casos_de_uso.md:45 (guarded
  routes table), docs/modulos/notificaciones/README.md.
- L3. Parent design (agent-owned): list only open notices (closed and fusionado are history, not work); no
  notification on close; the list is read with the service client filtered estado='abierto' behind the guard (the
  guard is the authorization; RLS would also allow it with the user client, either is fine), close is a conditional
  UPDATE estado='abierto' -> 'cerrado' with cerrado_at = now and cerrado_por = caller.
- L4. T1 done (gentle-ai-worker, S1-S4). Capability `formatos_sin_clasificar.gestionar` = {superadmin} in
  services/shared/permisos.py, tests/shared/test_permisos.py, frontend capacidades.ts and test/capacidades.ts.
  Backend: repository.listar_avisos_abiertos / cerrar_aviso (conditional UPDATE estado='abierto' -> 'cerrado',
  cerrado_at/updated_at = now UTC, cerrado_por = caller; None when no row changed), formatos_sin_clasificar.py
  listar_avisos_abiertos_para_endpoint / cerrar_aviso_para_endpoint (service client; NotFoundError -> 404),
  models.AvisoFormatoSinClasificarOut, router GET /notificaciones/formatos-sin-clasificar and PATCH
  .../{aviso_id}/cerrar (aviso_id: UUID, so a non-UUID is 422 before touching the database) guarded by
  require_capacidad; declared before /notificaciones/{notificacion_id}/... routes. Frontend: lib/api/
  formatosSinClasificar.ts, features/formatos-sin-clasificar/FormatosSinClasificar.tsx (droguería name from
  listarDroguerias, falls back to the id; huellas shortened to 12 chars with the full value as title; dates
  es-AR; "Cerrar" behind ConfirmDialog "Cerrar aviso", invalidates the list; empty "No hay avisos abiertos.";
  error "No se pudieron cargar los avisos."), route _authenticated.superadmin.formatos-sin-clasificar.tsx,
  Sidebar link. routeTree.gen.ts regenerated with the project's @tanstack/router-generator (same as the vite
  plugin, tmpDir outside the repo); it also reordered existing entries (content-identical apart from the new route).
  Docs: frontend_login/casos_de_uso.md row, notificaciones/README.md, openspec tasks.md 3.9c checked.
  RED: backend 6 failed + 11 errors (missing repo functions / capability), frontend 2 files failing to import the
  new modules + Sidebar case failing. GREEN: tests/notificaciones/test_formatos_sin_clasificar_router.py 15 passed;
  `pytest tests/notificaciones tests/arquitectura tests/shared -m "not integration"` 148 passed, 30 deselected;
  `npm --prefix frontend run test` 77 files / 778 tests passed; `tsc -b --noEmit` exit 0; `npm run lint` exit 1
  with 3 pre-existing rules-of-hooks errors in untouched pcp routes, none in the changed files. No router
  integration-test pattern exists in tests/notificaciones, so no integration test was added (left to T2).
- L5. Parent: the worker's partial status came only from `npm run lint` (oxlint): 3 rules-of-hooks errors in
  src/routes/_authenticated.pcp.*.tsx, untouched by this change (git diff empty), none in the new or changed files.
  Reviewed the conditional close (only estado='abierto'; ck_fsca_cerrado satisfied). T2: integration test
  test_la_pantalla_lista_los_abiertos_y_cierra_solo_un_aviso_abierto against the test project (open notices of both
  droguerías listed, merged one not; close sets estado/cerrado_at/cerrado_por; second close and closing a merged
  notice are 404 and change nothing; the pattern opens a new notice): 1 passed. Unit suites (notificaciones,
  arquitectura, shared, extraccion, extraccion_validacion, extraccion_agente): 1768 passed, the same 4 pre-existing
  failures of test_comparativas_agente_fachada.py.
- L6. Review fixes of 099d7a7 (gentle-ai-worker, S1-S4; lineage review-d8106cce8f09c0ba). R3-001: the close
  mutation invalidates the list in onSettled (also on a failed PATCH, e.g. 404 after another close or a merge), the
  dialog closes only on success. R3-002: tests of the failure path (backend message, fallback "No se pudo cerrar el
  aviso." for a non-Error rejection, dialog stays open, cancel resets the mutation so reopening shows no error).
  R2-004: column "Sesiones" and confirm text "aviso de N sesiones". R2-001: the router-test `tabla` fixture returns
  a Tabla dataclass (filas, clientes) instead of a "_clientes" sentinel key. R2-003: formatos_sin_clasificar.gestionar
  moved after extraccion.validar in the four synced lists (order only). R2-002 not applied: models.py has 4 Pydantic
  classes (NotificacionOut, NotificacionPreferenciaUpsert, NotificacionPreferenciaOut, AvisoFormatoSinClasificarOut),
  so the README's "4 modelos Pydantic" is already right (it was stale before 099d7a7, when there were 3).
  RED: 4 of 7 FormatosSinClasificar tests failed (no "Sesiones" header / "sesiones" text; listarAvisosFormato called
  1 time instead of 2 after a rejected close). GREEN: 7 passed. `pytest tests/notificaciones tests/arquitectura
  tests/shared -m "not integration"` 148 passed, 31 deselected; `npm run test -- --run` 77 files / 780 tests passed;
  `tsc -b --noEmit` exit 0; oxlint on the changed frontend files exit 0 (the 3 pcp rules-of-hooks errors are
  pre-existing).
- L7. Reviews: 099d7a7 approved (review-d8106cce8f09c0ba, 6 advisories; fixed in bbf2858 except R2-002, a false
  positive: models.py has 4 Pydantic models); 09aafaa..099d7a7 approved (review-10985f51079d9b90; its advisories are
  the same screen ones, plus R3-003 unpaginated list of open notices, left as a follow-up for the expected volume);
  bbf2858 approved (review-b541b3f8eb269ade; R3-001 suggestion: after a failed close the dialog may stay on a notice
  the refetch removed, and a second confirm repeats the 404; follow-up). gentle-ai-verify (b18c243..HEAD): S1-S4 pass,
  no blockers; 179 passed (notificaciones, arquitectura, shared with integration), frontend 77 files / 780 tests,
  tsc ok; its own probes of the real guard: 10 backend + 9 frontend passed. 0058 applied on test by the user;
  notificaciones integration after it: 93 passed. Pushed at the user's request ("cuando termine el verificador
  pushea").
