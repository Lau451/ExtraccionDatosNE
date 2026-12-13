# comparativas 3.2: memoria.py (save and retrieve formats)

Task 3.2 of openspec/changes/comparativas-agente-formatos: functions only, over the 0051 tables
(formatos_documento, formato_lecciones, formato_ejemplos). Wiring into the orchestrator is 3.3/3.4.

## Specs

- S1. tasks.md 3.2: "Test + `memoria.py`: guardar formato nuevo; recuperar por cliente, por huella y por tipo de
  estructura, con cupos por nivel y solo lecciones `validada` y vigentes (design 3.3)."
- S2. Isolation (design 3.3): "Toda la memoria es de una droguería (DEC-1, reconfirmada el 2026-11-30)". The
  extraction service writes and reads with service_role (no RLS), so every query of memoria.py filters by
  `drogueria_id` explicitly.
- S3. Save (user 2026-12-13: "Al validar la extracción (Rec.)"): `guardar_formato` stores a new format with its
  huella, the axes `clase_documento`, `marca_en`, `hojas` and the profile "PerfilEstructura sin la lista de
  proveedores" (design 4). Unique per (drogueria_id, doc_type, huella): saving a known huella returns the stored
  format and does not overwrite it. The call at validation is wired in 3.3.
- S4. Retrieval levels (design 3.3): "1. Formato del cliente" -> lessons of ámbito `cliente` for that cliente_id;
  "2. Huella exacta: `formatos_documento.huella` dentro de la droguería. El cliente es solo una pista de prioridad,
  no un filtro" -> the active format with that huella and its lessons of ámbito `formato`; "3. Tipo de estructura:
  lecciones de ámbito `tipo` cuya combinación de ejes (sección 3.2) coincide con la del documento. Un eje en `otro`
  no recupera lecciones de tipo." (The client's `cliente_formato_documentos.instrucciones_prompt` is already layer 3,
  resolved by main.py.)
- S5. Hard filters: "Filtros duros en todos los niveles: droguería (RLS), `doc_type`, estado `validada` y vigente
  (`retirada_en IS NULL`)."
- S6. Quotas (user 2026-12-13: "Cliente 3, formato 3, tipo 2 (Rec.)") and "hasta 2 ejemplos" of the format.
  "Es mejor no traer nada que traer ruido."
- S7. Order: "Orden dentro de cada nivel, determinístico: coincide el cliente, `usos_sin_correccion`, recencia."
- S8. "Si una lección más específica contradice a una más general, gana la más específica": the result keeps the
  levels in order cliente, formato, tipo; a lesson whose `contenido_hash` already came from a more specific level
  is dropped.
- S9. "Devuelve: el formato, sus lecciones en estado `validada` y hasta 2 ejemplos. La traza guarda el id y la
  versión de cada lección y ejemplo recuperado." -> the result exposes (id, version) of each lesson and the id of
  each example (examples have no version column).

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 | S1-S9 | inline TDD: services/extraccion/comparativas_agente/memoria.py + tests/extraccion_agente/test_memoria.py | |
| T2 | S2, S5 | gentle-ai-verify (Risk item 2: tenant filter with service_role) + native review | |

## Log

- L1. User 2026-12-13: "ssi pushea y arranca" (start 3.2 after closing 3.1).
- L2. Map (gentle-ai-explore 2026-12-13): agent has no drogueria_id/cliente_id today (orquestador.ejecutar only gets
  instrucciones_cliente); huella from analizador.huella_estructural (analizador.py:727); service_role sync client
  (supabase_client.get_client), callers in to_thread; module-level repository functions with keyword-only
  drogueria_id; no quota numbers in the design.
- L3. User decisions 2026-12-13: quotas "Cliente 3, formato 3, tipo 2 (Rec.)"; save "Al validar la extracción
  (Rec.)"; main.py `_buscar_formato` without droguería filter "Arreglarlo antes, commit aparte (Rec.)" -> fixed in
  58d6953 (+ 329cc95 review R3-001), verify PASS, native review review-212e4e5b1800885b approved.
- L4. Parent design choices: sync functions taking the client (callers run in to_thread); lookup errors propagate
  (3.3 decides how a failure degrades); `tipo_ejes` matched with PostgREST `contains` (the 0051 CHECK forces exactly
  the 4 keys, so containment equals equality); candidates fetched per level, sorted in Python (PostgREST cannot
  order by "coincide el cliente"), then cut to the quota.
- L5. T1 2026-12-13: parent wrote the RED tests (collection error: module missing); worker wrote memoria.py
  (frozen dataclasses LeccionRecuperada/EjemploRecuperado, MemoriaRecuperada.referencias(), describir_perfil,
  guardar_formato with select + upsert(on_conflict drogueria_id,doc_type,huella, ignore_duplicates) + read-back,
  recuperar with drogueria_id on all 5 queries, 50 candidates per level sorted in SQL then in Python) and fixed the
  fake's sort key (int 0 became ""), no assertion changed. Parent: repeated content is now dropped before the quota
  is cut (RED 1 failed / 19 passed, GREEN 20 passed). tests/extraccion_agente + 0051 test: 987 passed.
  Worker risks kept as follow-ups: free-text profile fields (ubicacion_*, columnas, ambiguedades) may still name a
  provider; a same-client lesson beyond the top 50 by usage can be missed; two validated versions with the same hash
  inside one level are both kept.
