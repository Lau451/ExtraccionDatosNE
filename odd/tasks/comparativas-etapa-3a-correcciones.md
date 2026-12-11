# Comparativas stage 3a: capture the corrections made when validating (tasks 4.1, 4.2, 4.2b)

When a user validates a comparativa extraction, the difference between the extracted rows shown (top 3 per
renglón) and the confirmed rows is stored in `extraccion_correcciones`, classified without AI. Source:
openspec/changes/comparativas-agente-formatos (tasks.md:1684-1694, design.md:347-361, §6 401-404, §7 419-423, DEC-8).

## Specs

- S1. Migration `supabase/migrations/0050_extraccion_correcciones.sql` (+ `.down.sql`) creates the table with the
  design columns (design.md:348-361): `id UUID PK DEFAULT gen_random_uuid()`, `drogueria_id UUID NOT NULL REFERENCES
  droguerias (id)`, `extraction_id UUID NOT NULL REFERENCES extraction_results (id) ON DELETE CASCADE`, `formato_id
  UUID NULL`, `filas_agregadas JSONB NOT NULL DEFAULT '[]'`, `filas_eliminadas JSONB NOT NULL DEFAULT '[]'`,
  `filas_modificadas JSONB NOT NULL DEFAULT '[]'` (`[{clave, campo, antes, despues}]`), `clases_error TEXT[] NOT NULL
  DEFAULT '{}'`, `sin_cambios BOOLEAN NOT NULL`, `procesada BOOLEAN NOT NULL DEFAULT FALSE`, `validado_por UUID NOT
  NULL`, `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`.
- S2. RLS (user: "Admins de su droguería, en lectura"): RLS enabled; one SELECT policy for roles superadmin and admin
  of the same tenant (`get_rol()` + `mismo_tenant(drogueria_id)`, pattern of 0043); no INSERT/UPDATE/DELETE policy for
  authenticated (only the backend writes with service_role); GRANT SELECT to authenticated, all to service_role;
  PostgREST reload. Raw corrections never reach an extraction prompt (spec.md:171).
- S3. On `POST /extracciones/{id}/validar` of a comparativa, after materializing, the backend computes the
  difference between the extracted rows shown (`_top_3_por_renglon` of the CSV; PA-1 option B, design.md:392-396)
  and the confirmed rows (the edited rows sent, or the same rows when none were sent) and stores one row in
  `extraccion_correcciones`. "guardar la diferencia al validar, también sin cambios": a validation without changes is
  stored with `sin_cambios = TRUE` and empty lists.
- S4. Saving the correction never makes the validation fail: an error is logged (`logger.exception`) and the
  validation result is unchanged (as the notification at service.py:1583-1599).
- S5. Row identity: renglón + proveedor normalized with the same rules as `scripts/medir_comparativas.py`
  (norm_renglon, norm_proveedor, precio in cents, norm_marca). The pure functions move to a services module that the
  measurement script imports; the measurement results stay byte-identical.
- S6. Classes (`clases_error`, computed in code without AI, task 4.2b): "precio distinto, proveedor distinto, oferta
  faltante, oferta inventada, columna corrida, marca". Same renglón and price with another provider (user: "Sí, así
  (Rec.)"): when the confirmed provider also quotes in the document it is `columna_corrida`; when it is a name that
  does not appear in the document (typo, different name) it is `proveedor_distinto`. An extracted row the user
  removed is `oferta_inventada`; a confirmed row the user added is `oferta_faltante`; same key with another price is
  `precio_distinto`; same key and price with another brand is `marca`.
- S7. The migration is applied to the project's Supabase database at the end (user: "Aplicala vos al terminar").

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 | S1, S2 | parent inline | c99e26b |
| T2 | S5, S6, S3, S4 | worker | c500489 |
| T3 | S7 | parent (apply after review) | applied by the user, checked (L8) |

## Log

- L1. User 2026-12-11, after closing presupuestos sueltos: "pushea y deimec on que podemos seguir"; chose "Etapa 3a:
  guardar las correcciones (Rec.)".
- L2. User decisions 2026-12-11: RLS read "Admins de su droguería, en lectura"; classes "Sí, así (Rec.)" (columna
  corrida = the price goes to another provider of the document, proveedor distinto = the provider is renamed);
  migration "Aplicala vos al terminar". Parent decisions: next number 0050 (0049 taken); saving is fire-and-forget
  (S4); identity functions move from scripts to services (S5). Map: validar_extraccion service.py:1485, hook after
  :1581; original rows = _top_3_por_renglon(_leer_filas_csv(csv_disk_path)); usuario_id -> validado_por; formato_id
  NULL until stage 3.
- L3. T1 2026-12-11: `supabase/migrations/0050_extraccion_correcciones.sql` (+ `.down.sql`), static test
  tests/extraccion/test_migracion_0050_correcciones.py (RED 5 failed: files missing; GREEN 5 passed), table and
  policy added to docs/schema/extractor_final.sql and rls_final.sql. Indexes on extraction_id and (drogueria_id,
  created_at DESC). tests/extraccion/test_service.py + tests/pcp/test_matriz_roles.py + new test: 128 passed.
- L4. T2 2026-12-11 (worker, committed by the parent): identity helpers moved unchanged from
  scripts/medir_comparativas.py to services/presupuestacion/extraccion/comparativas_identidad.py (the worker put them
  in services/shared; the parent moved them because docs/reglas-globales.md 1.1 keeps services/shared as the JWT
  kernel without business logic; the script imports and re-exports them, test_medir_comparativas.py untouched).
  `calcular_correcciones` in extraccion/correcciones.py pairs one to one: same key+price+brand unchanged; same
  key+price -> marca; same key -> precio_distinto (+ marca if the brand differs too); same renglón+price with another
  provider -> columna_corrida if it quotes anywhere in the document CSV (all offers, not only the top 3), else
  proveedor_distinto (+ marca if the brand differs too); leftovers oferta_inventada / oferta_faltante. Hook
  `_guardar_correccion_comparativa` after the extraction is marked validado, comparativa only, fire-and-forget;
  `repo.insertar_extraccion_correccion`. RED: collection ModuleNotFoundError, then 8 failed (AttributeError); GREEN:
  tests/extraccion + tests/scripts + test_dependencias 611 passed, 4 skipped; after the move 187 passed (new tests,
  tests/scripts, test_capas, test_dependencias). Docs: extraccion_validacion/flujo.md, base_de_datos.md.
- L5. Verify 2026-12-11 (gentle-ai-verify, Risk items 2 and 3, scratch base 84da430 vs c500489, no network): PASS
  S1-S6 (S7 is T3). Measurement reports byte-identical at base and HEAD (completo and top3 on
  nuevas compas/linea_base/20261211-150320); mismo_tenant lets superadmin read every droguería, as in 0043; writes
  ordered materializa -> validado -> correccion -> notifica, a failing calculation or insert leaves the result.
  Advisory for stage 3: columna_corrida is recorded only when the user changes a row's provider; fixing a shifted
  column by editing prices records oferta_faltante/precio_distinto (medir_comparativas would call it a shift).
  Parent added the verify's S6 boundary pins to test_correcciones_identidad.py: 40 passed.
- L6. Native review 2026-12-11 of 84da430..ca1b410 (lenses risk/resilience/reliability, escalated item 2, lineage
  review-937510b55871e65a): approved, authority burned. Advisories (follow-up): R3-001 `_emparejar` is quadratic and
  runs inside POST validar after validado is committed (about 3000 top-3 rows on a large comparativa could add
  seconds); R3-002 `precio_centavos` raises ValueError on "NaN" (moved unchanged; the hook catches it, the correction
  row is lost); R3-003 no test of "correction insert fails + reemplazo=True still notifies"; R4-001 deploy order:
  apply 0050 before deploying the hook, or corrections of that window are lost (logged only).
- L7. T3 2026-12-11: blocked. The Supabase MCP connection is read-only (`transaction_read_only = on`); no Supabase
  CLI or psql on this machine. Read-only check: 0049 is applied (processing_sessions.traza exists),
  `extraccion_correcciones` does not exist; `list_migrations` stops at 0034, so later migrations were applied by
  hand (SQL editor). The user applies 0050 (supabase/migrations/0050_extraccion_correcciones.sql) before the backend
  with c500489 is deployed; the parent then checks the table and policy with a read-only query.
- L8. T3 2026-12-11: user "ya hice la migracion" (applied 0050 by hand). Read-only check on the project database:
  table present, RLS on, one policy ecorr_sel (SELECT, get_rol() in superadmin/admin AND mismo_tenant), the 12
  design columns with their defaults and nullability, indexes pkey/idx_ecorr_extraction/idx_ecorr_drogueria.
  Table privileges: anon and authenticated also hold INSERT/UPDATE/DELETE from Supabase's default privileges on
  public, the same as progress_archivos and extraction_results; with RLS on and no write policy those writes are
  denied, so RLS is the only guard, as for the existing tables. T3 closed.
