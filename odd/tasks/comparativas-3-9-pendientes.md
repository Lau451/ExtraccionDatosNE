# comparativas 3.9 follow-ups and inherited failures

Small fixes left after tasks 3.9b/3.9c (review advisories) and two inherited failures (unit tests, lint), requested
together by the user.

## Specs

- S1. User 2026-12-22: "Bien vamos a arreglar los detalles de 3.9b 3.9c y los arrastrados de antes, test rotos y
  lint".
- S2. Review review-10985f51079d9b90, R3-003: "listar_avisos_abiertos reads every open notice in a single
  unpaginated PostgREST request. Above the server max-rows limit, the list would be silently truncated and the
  oldest-first screen would hide the newest notices without any error. The same module already pages
  listar_sesiones_sin_aviso with _PAGINA_SIN_AVISO."
- S3. Review review-b541b3f8eb269ade, R3-001: "After a failed close (for example a 404 because the notice was closed
  elsewhere or merged), the list refetch can remove the row while the dialog stays open on the stale notice held in
  aCerrar. The confirm button stays enabled, so the user can resend the same PATCH and get the same 404. Also,
  onSettled now returns the invalidateQueries promise, so the mutation stays pending (\"Cerrando…\") until the
  refetch finishes; the error appears only after that. [...] No test covers a second confirm click after the row
  has disappeared."
- S4. Inherited: 4 failures in tests/extraccion/test_comparativas_agente_fachada.py
  (test_flag_on_writes_the_included_offers_to_the_csv_by_renglon_and_price, test_flag_on_writes_every_offer_and_the_trace_to_the_json,
  test_flag_on_the_result_carries_the_same_trace_as_the_json, test_flag_on_the_trace_survives_a_json_write_error);
  the expected trace lacks the keys {'embedding': None, 'embedding_modelo': None, 'formato_similar': None} that the
  trace gained in tasks 3.7/3.7 T3b. They fail without any 3.9 change too.
- S5. Inherited: `npm run lint` (oxlint) in frontend/ exits 1 with 3 errors `react-hooks(rules-of-hooks)`: React
  Hook "useParams" is called in function "Anonymous" in src/routes/_authenticated.pcp.$pcpId.tsx:7,
  src/routes/_authenticated.pcp.$pcpId.renglones.$renglonId.tsx:8 and src/routes/_authenticated.pcp.consultas.$consultaId.tsx:7.

## Tasks

- T1 [S2, S4] Backend: page listar_avisos_abiertos by key like listar_sesiones_sin_aviso; fix the expectation of the
  four fachada tests after confirming in git history that the trace keys were added on purpose (never weaken what
  the tests assert). Route: gentle-ai-worker, test-first. Risk: none expected. Commit: own.
- T2 [S3, S5] Frontend: after a failed close, the dialog must not stay on a notice that is no longer in the list,
  and the error shows without waiting for the refetch; the three pcp route files call useParams inside a named
  component. Route: gentle-ai-worker, test-first. Risk: none expected. Commit: own.

## Log

- L1. User 2026-12-22: "Bien vamos a arreglar los detalles de 3.9b 3.9c y los arrastrados de antes, test rotos y
  lint". The parent split it in two disjoint writers (backend, frontend), launched together.
- L2. T1 (backend writer, test-first, uncommitted). S2: repository.listar_avisos_abiertos now reads in pages of
  _PAGINA_SIN_AVISO keyed by (created_at, id), oldest first. Later pages filter
  `created_at.gt.X,and(created_at.eq.X,id.gt.Y)` from the last row (X normalized by _iso_utc), and reading stops on an
  empty page, like listar_sesiones_sin_aviso. New tests/notificaciones/test_repository_avisos_abiertos.py (fake
  client): RED 3 failed, GREEN 3 passed. The fake of test_formatos_sin_clasificar_router.py now answers a page queue
  (the rows, then an empty page). Its listing row carries created_at, and every assertion is kept (approved option
  A). S4: git log -S"embedding_modelo" shows 21147bf (3.7, formato_similar) and 644a7a7 (3.7 T3b,
  embedding/embedding_modelo), and comparativas-3-7-similitud.md L11 says Traza.embedding/embedding_modelo default
  to None. So the keys were added on purpose. Only the expected trace of the fachada tests changed (the three keys
  set to None). Reproduced 4 failed/28 passed, now 32 passed. The "Permission denied" log is the write error that
  test_flag_on_the_trace_survives_a_json_write_error provokes on purpose (a directory where the JSON goes). Checks:
  `pytest tests/extraccion tests/notificaciones tests/arquitectura tests/extraccion_validacion tests/extraccion_agente
  -m "not integration"` 1742 passed, 4 skipped, 119 deselected, 0 failed. The integration test
  test_la_pantalla_lista_los_abiertos_y_cierra_solo_un_aviso_abierto passed 1 against the test project.
- L3. T2 [S3, S5] frontend (worker, committed by the parent as 9bdf35a): onSettled no longer returns invalidateQueries,
  so the error shows before the refetch; the dialog is open only while the list still has the notice and closes by
  itself when the refetch drops it, so the same 404 PATCH cannot be resent; the 3 pcp routes call useParams inside
  named components. The old test asserting the dialog stays open after the row is gone contradicted S3 and was
  replaced by 3 tests. RED: 2 of 9 vitest failed; lint exit 1 with the 3 rules-of-hooks errors. GREEN: 9/9; lint exit
  0 (23 warnings, 3 new only-export-components like other route files); vitest 782 in 77 files; tsc exit 0.
- L4. Parent: full backend unit run (extraccion, notificaciones, arquitectura, extraccion_validacion,
  extraccion_agente, shared): 1775 passed, 0 failed. T1 committed separately from T2.
