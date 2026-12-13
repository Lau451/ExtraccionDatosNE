# Comparativas 3.1: tables for the format memory (formatos_documento, formato_lecciones, formato_ejemplos)

Task 3.1 of openspec `comparativas-agente-formatos` (design section 4, lines ~286-353; DEC-1). Migration 0051 with RLS
by droguería, without `embedding` (task 3.6). The user applies it by hand (the Supabase MCP is read-only), as 0050.

## Specs

- S1. Task text (openspec tasks.md 3.1): "3.1 Migración: `formatos_documento`, `formato_lecciones`, `formato_ejemplos`
  con RLS por droguería (sin la columna `embedding`). Incluye ejes, ámbito de la lección (`cliente`, `formato`,
  `tipo`), versión, vigencia y `contenido_hash` (design sección 4)."
- S2. Columns: as design.md section 4 DDL, with these changes: no `embedding` and no `embedding_modelo` (both go in
  3.6; user 2026-12-12 "doc_type en lecciones; embedding_modelo en 3.6 (Rec.)"); `formato_lecciones.doc_type TEXT NOT
  NULL DEFAULT 'comparativa'` (same user answer). Design: "Todas las tablas llevan `drogueria_id NOT NULL`, RLS por
  droguería y `.down.sql` (DEC-1). No hay filas compartidas entre droguerías."
- S3. RLS (user 2026-12-12, "Admin y superadmin de su droguería (Rec.)"): SELECT only, for roles superadmin/admin of
  the same droguería, exactly as 0050 (`(select get_rol()) IN ('superadmin','admin') AND (select
  mismo_tenant(drogueria_id))`); no write policy for authenticated; grants SELECT/INSERT/UPDATE/DELETE to
  service_role, SELECT to authenticated; `NOTIFY pgrst, 'reload schema'`.
- S4. CHECK on the closed axes (user 2026-12-12, "Sí, en columnas y en tipo_ejes (Rec.)"): `clase_documento` in the
  code values (`comparativa`, `acta_adjudicacion`, `listado_pedido`, `presupuestos_sueltos`, `otro`; modelos.py
  ClaseDocumento — presupuestos_sueltos exists in code and is routed); `marca_en` in (`columna_propia`,
  `celda_del_precio`, `fila_aparte`, `no_informada`, `otro`); `hojas` in (`una`, `varias_una_valida`,
  `varias_validas`). `tipo_ejes`, when not null, is an object with exactly the keys `layout`, `clase_documento`,
  `marca_en`, `hojas`, each holding a value of its list (`layout` in `proveedores_en_columnas`,
  `proveedores_en_filas`, `bloque_por_proveedor`, `mixto`; check modelos.py Layout). The design's ámbito and estado
  CHECKs stay.
- S5. Foreign keys (user 2026-12-12, "Completas (Rec.)"): `cliente_id`, `formato_id` and `reemplaza_a` tied to the
  same droguería with composite FKs `(x, drogueria_id) REFERENCES t (id, drogueria_id)` (clientes has
  uq_cli_id_drog; add UNIQUE (id, drogueria_id) to formatos_documento and formato_lecciones);
  `formato_ejemplos.formato_id` composite too, keeping the design's ON DELETE CASCADE; `origen_correccion_id` -> extraccion_correcciones
  composite with drogueria_id, ON DELETE SET NULL (origen_correccion_id), adding UNIQUE (id, drogueria_id) to
  extraccion_correcciones (user 2026-12-12, L7); and the FKs promised by 0049/0050: `processing_sessions.formato_documento_id` and
  `extraccion_correcciones.formato_id` -> formatos_documento, composite with the row's drogueria_id, `ON DELETE SET
  NULL (<column>)` (Postgres 17.6). Live check 2026-12-12: both columns are NULL in every row, so the FKs add cleanly.
  `aprobada_por`/`aprobado_por` keep no FK (as the design).
- S6. Down migration drops what 0051 adds, in dependency order (the two FKs on the existing tables first, then
  formato_ejemplos, formato_lecciones, formatos_documento), then NOTIFY; it never drops the existing tables or their
  columns.
- S7. Tests and docs as 0050: static test `tests/extraccion/test_migracion_0051_memoria_formatos.py` (exact CREATE
  TABLE columns and constraints, policies and their count, grants, NOTIFY, indexes, FKs on the existing tables,
  touches no other table, exact down file); tables, constraints and policies added to `docs/schema/extractor_final.sql`
  and `docs/schema/rls_final.sql`.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 | S1-S7 | worker (migration 0051 + down + static test + schema docs) | a8cecd6, f4735da (review fixes) |
| T2 | S3, S5, S6 | gentle-ai-verify (Risk items 1 and 2: schema and RLS) | PASS (L6); native review approved (L8) |
| T3 | S1 | user applies 0051; parent checks the live schema read-only and records tasks.md 3.1 | DONE 2026-12-13 (L9) |

## Log

- L1. User 2026-12-12: "resolvamos el pendiente y luego 3.1" (marca_en follow-up closed in 04b77b4).
- L2. Map (gentle-ai-explore 2026-12-12): design.md:286-353 DDL; :288 DEC-1; :162-163 retrieval filters doc_type +
  validada + retirada_en IS NULL; no RLS text in the design; 0050 conventions (header comment, IF NOT EXISTS, short
  index prefixes, `<prefix>_sel` policy, service_role writes, static test with `_sentencias()`); next number 0051;
  extraction service writes with service_role (supabase_client.py:77-80), so 3.2/3.5 isolation relies on code filters.
  Live DB read-only: clientes UNIQUE (id, drogueria_id) = uq_cli_id_drog; processing_sessions drogueria_id NOT NULL and
  uq_ps_id_drog; none of the three tables exists; Postgres 17.6.
- L3. User decisions 2026-12-12: RLS "Admin y superadmin de su droguería (Rec.)"; CHECK "Sí, en columnas y en
  tipo_ejes (Rec.)"; FKs "Completas (Rec.)"; columns "doc_type en lecciones; embedding_modelo en 3.6 (Rec.)".
- L4. T1 2026-12-12 (worker): supabase/migrations/0051_memoria_formatos.sql (+ .down.sql), static test
  tests/extraccion/test_migracion_0051_memoria_formatos.py (9 tests; SQL value lists == modelos.py Literals), docs in
  docs/schema/extractor_final.sql (also added the missing processing_sessions.formato_documento_id; processing_sessions.traza
  from 0049 still missing there) and rls_final.sql. Names: ck_fdoc_clase/marca_en/hojas, ck_flec_tipo_ejes (COALESCE so a
  JSON null fails instead of passing as NULL), uq_fdoc_id_drog, uq_flec_id_drog, fk_flec_cli/fdoc/reemplaza, fk_fej_fdoc
  (CASCADE), fk_ps_fdoc and fk_ecorr_fdoc (ON DELETE SET NULL (col), DROP CONSTRAINT IF EXISTS first); policies
  fdoc_sel, flec_sel, fej_sel. Indexes: idx_flec_vigentes (drogueria_id, doc_type, ambito, estado) WHERE retirada_en IS
  NULL, idx_flec_cli / idx_flec_fdoc partial WHERE NOT NULL, idx_fej_fdoc. Lesson UNIQUE kept as the design (without
  doc_type). RED 9 failed (files missing), GREEN 9 passed; 0050 + 0051 + test_matriz_roles 73 passed. SQL not executed
  (no Docker daemon, no psql).
- L5. Parent 2026-12-12: ck_flec_tipo_ejes expression evaluated read-only on the live Postgres 17.6 (pure SELECT over
  literals, no table): NULL true; '{}' false; array false; 4 valid keys true; extra key false; 3 keys false; key with
  JSON null false; value outside list false; number value false; JSON string false. No case evaluates to NULL.
- L6. T2 verify 2026-12-12 (gentle-ai-verify, Risk items 1 and 2): S1-S7 PASS, no critical. pglast 8.9 (PG 18 grammar)
  parses 0051 (27 statements) and the down file (6); both new FKs parse as SET NULL of the format column only. RLS
  isolation: mismo_tenant = es_superadmin() OR p = get_drogueria_id(); pending-password users get get_rol() NULL ->
  denied. Only existing writer of the FK columns is presupuestacion/extraccion/service.py:1510 ("formato_id": None).
  Warnings: (1) origen_correccion_id plain FK could link another droguería's correction and block its cascade delete;
  (2) fk_flec_cli NO ACTION blocks deleting a cliente with lessons (as designed). Suggestions not taken: indexes on the
  two existing FK columns (format deletes are rare, formats are deactivated); hermetic Literal import. The exact pytest
  command needed .env: parent ran it in the workspace, 14 passed.
- L7. User 2026-12-12 on warning 1: "Sí, FK compuesta con SET NULL (Rec.)". Added uq_ecorr_id_drog UNIQUE (id,
  drogueria_id) on extraccion_correcciones (before formato_lecciones) and fk_flec_origen (origen_correccion_id,
  drogueria_id) -> extraccion_correcciones (id, drogueria_id) ON DELETE SET NULL (origen_correccion_id); down drops
  uq_ecorr_id_drog last. RED 3 failed / 7 passed, GREEN 0050 + 0051 15 passed. Docs updated.
- L8. Native review 2026-12-12 of 04b77b4..a8cecd6 (lenses risk/reliability, escalated item 2, lineage
  review-caebcd2ee7776205): approved, authority burned. Fixed before handing 0051 to the user: R3-rerun-uq-ecorr (a
  rerun failed at DROP CONSTRAINT uq_ecorr_id_drog because fk_flec_origen depends on it -> added only when missing, DO
  block over pg_constraint); R3-origen-fk-unindexed (partial indexes idx_flec_origen, idx_flec_reemplaza). RED 2 failed /
  8 passed, GREEN 15 passed; pglast parses 0051 (30 statements), down (7) and the PL/pgSQL block. Not taken:
  R3-tipo-ejes-unproved (CHECK truth table pinned only by the L5 manual probe; a DB-gated test is a follow-up).
- L9. User 2026-12-13: "aplicada". Parent read-only check on the live DB: the three tables exist with RLS enabled
  (15, 23 and 8 columns as the migration); policies fdoc_sel, flec_sel, fej_sel (SELECT, get_rol() in superadmin/admin
  AND mismo_tenant(drogueria_id)); CHECKs ck_fdoc_clase/marca_en/hojas, ck_flec_ambito, ck_flec_tipo_ejes (definition
  as written); uniques uq_fdoc_huella, uq_fdoc_id_drog, uq_flec_contenido, uq_flec_id_drog, uq_ecorr_id_drog; FKs
  fk_ps_fdoc, fk_ecorr_fdoc, fk_flec_origen composite with ON DELETE SET NULL of the single column, fk_fej_fdoc CASCADE,
  fk_flec_cli/fdoc/reemplaza NO ACTION; indexes idx_fej_fdoc, idx_flec_cli/fdoc/origen/reemplaza/vigentes. tasks.md 3.1
  checked. Task 3.1 DONE.
