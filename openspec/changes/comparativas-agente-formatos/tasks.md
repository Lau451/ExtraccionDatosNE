# Tasks: Agente de interpretación de formatos para Comparativas

> Nada de esto está implementado. Cada etapa es entregable por separado y se acepta solo si mejora
> la medición de la etapa 0 sin empeorar ningún documento del set de referencia.
> `strict_tdd: true` (ver `openspec/config.yaml`): cada tarea de código empieza por su test, con
> Gemini simulado.

## Antes de empezar

- [x] 0.0 Reunir 15 a 20 comparativas reales que hoy fallan (largas y de estructura compleja) y sus
      resultados correctos. Sin esto no se puede arrancar. Hecho: 21 archivos con esperado.
- [x] 0.0b Resolver los puntos abiertos PA-1 (límite de 500 filas editables) y PA-3 (dónde se
      guarda el set de referencia) de `design.md`. PA-1: opción B. PA-3: carpeta local (DEC-7).

## Etapa 0 — Base

- [x] 0.1 Armar la carpeta local fuera del repo (`COMPARATIVAS_REFERENCIA_DIR`, DEC-7) con cada
      archivo y su resultado esperado completo. Carpeta y 21 esperados listos; la variable (junto
      con `COMPARATIVAS_AGENTE`) queda documentada en `docs/modulos/extraccion_ia/api.md`.
- [x] 0.1c Pasar la corrección de errores de tipeo de marca a los esperados armados antes de esa
      regla, para que la métrica de marcas no tenga ruido. Hecho: 183 filas en 8 archivos (primera
      marca, sin sufijo de empresa, mapa de tipeos); las mayúsculas quedan como están escritas.
- [x] 0.1d Escribir los criterios de oferta válida en la spec (CO-1 a CO-11) y el post-proceso en
      el design (sección 3.7).
- [x] 0.1b Correr `scripts/linea_base_comparativas.py` sobre la carpeta: guarda la salida actual
      (completa y top 3) en `linea_base/<fecha>/` y deja un borrador por archivo en `esperado/`, que
      el usuario corrige a mano. Los originales no se tocan. Ruta local actual:
      `Escritorio\ejemplos-comparativas`; se cambia al pasar al servidor de la empresa.
- [x] 0.2 Escribir `scripts/medir_comparativas.py`: renglones recuperados, ofertas correctas, marcas
      correctas, ofertas inventadas. Guardar la línea de base. Compara solo las ofertas incluidas
      (design §8) y las marcas sin distinguir mayúsculas.
      Línea de base `linea_base/20261112-093711` (16 docs, completo): renglones 1476/2010, ofertas
      5666/12677 (44.7%), marcas 4841/5666 (85.4%), faltan 6794, inventadas 1645, precio 217; top3
      22.5%. Reproceso `20261112-114800` (2 docs): ofertas 297/537 (55.3%), marcas 86.9%.
- [x] 0.3 Agregar la variable `COMPARATIVAS_AGENTE` en `services/extraccion/config.py` (default
      `off`). Se lee con `comparativas_agente_activo()` en cada llamada; un valor desconocido queda en `off` con aviso.
- [x] 0.4 Test + cambio: un chunk fallido deja de reemplazarse por vacío; se registra como problema
      y la extracción termina en `partial`.
      `procesar_comparativa` devuelve `ResultadoComparativa(csv_path, advertencias)`: una advertencia
      por bloque (flujo markdown) o rango de páginas (flujo por páginas) fallido. Con advertencias,
      `extraction_results` y la sesión quedan en `partial` con "Extracción incompleta. ..." en
      `error_msg` (decisión del usuario; migración 0047 solo cambia el comentario de la columna).
- [x] 0.5 Test + cambio: división recursiva ante truncamiento, también en el flujo por páginas
      (`_procesar_chunk_pdf`), conservando el contexto en ambas mitades.
      `_extraer_con_division` divide en mitades hasta un renglón; cada mitad lleva encabezados y
      lista de proveedores. Si una parte de un renglón sigue truncada se conservan las demás y se
      avisa "Se extrajo solo parte del bloque/de las páginas ..."; si no salió ninguna, falla (0.4).
- [x] 0.6 Test + cambio: salida compacta del modelo (proveedores por índice, solo los que cotizan),
      `response_schema`, `temperature=0`. Verificar PA-4.
      El modelo devuelve `renglones[].ofertas` con `p` (índice en los `proveedores` de esa misma
      respuesta); `_expandir_ofertas` lo vuelve al formato interno (`proveedores_precios`) después de
      cada llamada, así la unión entre bloques, el top 3, el CSV y la persistencia no cambian. Una
      oferta con `p` inválido se descarta con aviso. `nota`, `alt` y `desestimada` llegan con la
      etapa 1 (1.10b). PA-4: el thinking consume de `max_output_tokens`. Primario
      gemini-2.5-flash: `temperature=0`, `thinking_budget=0`. Fallback gemini-3-flash-preview
      (`fallback_config`): temperatura por defecto y `thinking_level=MINIMAL`, porque en Gemini 3
      bajar la temperatura puede generar bucles (ver PA-4 en `design.md` con las fuentes).
      Prueba real (2026-11-17, `linea_base/20261117-131710`): Pliego 461-2026 78/79 ofertas (98,7 %;
      línea de base 73/79), Muni Rivadavia c1449 258/258 (100 %), 51 s en total (antes ~220 s). La
      primera corrida dio 0/258 en Rivadavia: sin número de renglón en el documento, el modelo puso la
      descripción; `_numero_de_renglon` deja solo números de ítem y el resto se numera por posición.
- [x] 0.7 Migración: `extraction_results.resultado_path` (+ `.down.sql`, esquema y RLS en `docs/schema/`).
      `0048_extraction_results_resultado_path`: columna `TEXT NULL`; RLS sin cambios (políticas por fila).
      Falta aplicarla en Supabase.
- [x] 0.8 Test + cambio: guardar el JSON de resultado completo con advertencias
      (`persistent_output.py`).
      El robot escribe `<csv>.json` junto al CSV (misma carpeta y nombre): `version` (1),
      `tipo_documento`, `archivo`, `cliente`, `proveedores`, `advertencias` y `ofertas`
      (`renglon`, `proveedor`, `marca`, `precio`): todas las ofertas con precio válido, en orden
      de lectura, con la misma limpieza y numeración que el CSV. `ResultadoComparativa.resultado_path`
      llega por `main.py` y `_retry_persist` a `persistir_output_final`, que lo guarda en
      `extraction_results.resultado_path` (licitaciones y órdenes no lo mandan). Si el JSON no se
      puede escribir se registra el error y la extracción sigue igual, sin `resultado_path`.
      El CSV sigue con el top 3 hasta 0.9. `linea_base_comparativas.py` no cambia: el JSON queda
      en su carpeta temporal.
- [x] 0.9 Test + cambio: sacar `_filtrar_top_3_por_renglon` del extractor; el CSV lleva todas las
      ofertas ordenadas por renglón y precio (DEC-3).
      `_filas_csv` reemplaza al filtro: todas las ofertas de `_ofertas_con_precio` (mismas columnas
      y limpieza), renglones en el orden del documento (números como "12", "3.1" o "12-A" no se
      ordenan bien como texto ni como número) y, dentro de cada renglón, por precio ascendente
      (empates en orden de lectura). Sin ofertas válidas falla con `json.JSONDecodeError`
      "No offer with a valid price in the document". `linea_base_comparativas.py` ya no reemplaza el
      filtro: arma `.completo.csv` desde el JSON de resultado y `.top3.csv` con el mismo corte de
      antes sobre el CSV del pipeline, con el mismo formato.
      Hasta que esté 0.10 la pantalla de validación muestra todas las ofertas: 0.9 y 0.10 salen juntas.
- [x] 0.10 Test + cambio en `presupuestacion/extraccion`: `GET /extracciones/{id}/filas` y la
       materialización aplican el top 3 por renglón sobre todas las ofertas; confirmar que
       `_computar_posiciones` sigue correcto (PA-1, opción B).
       `_top_3_por_renglon` (service.py) aplica la misma regla que el extractor antes de 0.9 (precio
       numérico ascendente, empates en orden de lectura, renglones en orden de aparición). GET
       `.../filas` la usa solo para comparativas y `filas_leidas`/`editable` miden el top 3. La
       materialización desde el CSV inserta ese top 3; las filas editadas se materializan tal cual.
       `cantidad_proveedores` e `items_analizados` cuentan las filas materializadas (proveedores
       del top 3, como antes de 0.9). `_computar_posiciones` no cambia. Los CSV viejos (solo top 3)
       dan lo mismo que antes. Todavía no hay diferencia de correcciones (sección 6). Pendiente en
       0.11: la pantalla bloquea por `row_count` (todas las ofertas) antes de pedir las filas.
- [x] 0.11 Frontend: `validar-extraccion` muestra el top 3 agrupado por renglón y pagina cuando
       supera `MAX_FILAS_EDITABLES` (PA-1, opción B).
       Comparativas: `GET .../filas` devuelve todo el top 3 con `editable=true` y validar acepta
       listas editadas de más de `MAX_FILAS_EDITABLES`; licitación, directa y orden de compra
       siguen con el tope. El listado manda `rowCount=0` para comparativas (ya no bloquea por
       `row_count`). La pantalla agrupa por renglón y pagina de a `MAX_FILAS_EDITABLES` filas
       (constante del frontend, sin paginación en el backend) sin partir un renglón; las
       ediciones se conservan entre páginas y se confirman todas.
- [x] 0.12 Correr la medición y comparar contra la línea de base.
       Corrida `linea_base/20261118-084327` (21 archivos, 19 con salida). Sobre los 18 documentos
       con salida en ambas (base = `093711` + reproceso `114800`): renglones 1745 -> 2112 de 2293,
       ofertas 5963 -> 7271 de 13214 (45.1% -> 55.0%), marcas 85.5% -> 78.2%, faltan 7034 -> 5568,
       inventadas 1648 -> 2022, precio 217 -> 375; top 3 3155 -> 3567. Total de la corrida nueva
       (19 docs): ofertas 54.8%, marcas 79.3%, top 3 27.1%.
       Mejoran ANAULA (759 -> 1495), Comparativa (3) (1244 -> 1727), CP 30-26, LIC PRIV 12-26 y
       Faltas Ocasa (antes sin salida). Empeoran PEDIDO 725 (159 -> 56: el proveedor sale como
       "sin proveedor"), medicamentos_nov_26 (182 -> 0: proveedor "9" contra "Proveedor 9",
       precios iguales) y marcas (variantes completas como "DENVER FARMA" contra "DENVER").
       Siguen sin salida c10150 (filas ocultas, 1.5b) y F-LPR-034-26 (sin proveedores detectados);
       Descartables y Medicamentos JUNIO siguen cerca de 1%.
       Corregido después: un proveedor sin nombre sale como "Proveedor N" por posición y uno que es
       solo un número como "Proveedor <número>" (`_nombre_de_proveedor`). Reproceso
       `20261118-091901`: PEDIDO 725 56 -> 80 de 160 (el modelo agrega una columna de más con
       precios divididos por mil), nov_26 0 -> 638 de 992 (proveedores cruzados entre filas).

## Etapa 1 — Estructura y prompt por capas

- [x] 1.1 Crear `services/extraccion/comparativas_agente/` con `modelos.py` (`PerfilEstructura`,
      `Bloque`, `ResultadoBloque`, `Problema`, `Traza`).
      Se suma `OfertaExtraida` (oferta cruda del modelo, design 3.4) que lleva `ResultadoBloque`.
      `Problema.tipo` es uno por validador de 3.6 más `bloque_sin_extraer`; `ResultadoBloque.ronda`
      va de 0 (primera pasada) a 2 reprocesos; `Traza.capas` solo admite 1 a 6. Tests en
      `tests/extraccion_agente/test_modelos.py`.
- [x] 1.2 `tests/extraccion_agente/test_dependencias.py`: el paquete no importa
      `services.presupuestacion`.
      Recorre el paquete con `ast` y resuelve los imports relativos; casos aparte prueban que el
      guard detecta cada forma de importar (absoluto, `from services import presupuestacion`,
      relativo, dentro de una función) y que no marca `services.presupuestacion_extra`.
- [x] 1.3 Test + cambio en `parsers.py`: devolver bloques con procedencia (páginas, hoja), sin romper
      `parse_document` para los otros pipelines.
      Función nueva `parse_document_fragmentos` -> `list[Fragmento]` (`paginas`, `hoja`, `texto`);
      `parse_document` y `parse_document_orden_compra` no cambian (tests de caracterización en
      `tests/extraccion_agente/test_parse_document_sin_cambios.py`). PDF nativo: un fragmento por
      página no vacía; Docling: uno por tramo de 15 páginas; Excel/ODS: la primera hoja con su
      nombre; HTML e imagen: uno sin procedencia. `parsers.py` no importa el paquete del agente.
- [x] 1.4 Test + cambio en `parsers.py`: conservar el texto fuera de las tablas en páginas con tablas.
      Solo en `parse_document_fragmentos` (PDF nativo, `_page_text_and_tables`): el texto fuera de
      los recuadros de `find_tables()` va junto a las tablas en orden vertical (título, tabla, nota);
      el texto de las celdas no se repite. `parse_document` sigue descartando ese texto.
- [x] 1.5 Test + cambio en `parsers.py`: leer todas las hojas de Excel/ODS.
      Solo en `parse_document_fragmentos` (`_parse_spreadsheet_fragmentos`): un fragmento por hoja
      en el orden del libro, con su nombre, incluidas las ocultas; las hojas vacías se saltean. La
      primera hoja sale con el mismo texto que `parse_document`, que sigue leyendo solo esa.
- [x] 1.5b Test + cambio en `parsers.py`: leer filas y columnas ocultas de Excel (c10150 falló por
       esto).
       La causa real de c10150 no eran las filas ocultas: pandas ya las lee (y las columnas
       ocultas, agrupadas y filtradas). La primera hoja del libro está oculta y no es la
       comparativa; los precios están en la segunda hoja, que no se leía. Lo resuelve 1.5. Tests
       con filas, columnas, grupos y autofiltro ocultos en `.xlsx`; en `.xls` y `.ods` pandas
       tampoco mira la visibilidad, sin test para `.xls` (no hay `xlwt` para generarlo).
- [x] 1.6 Test + cambio en `parsers.py`: `is_scanned_pdf` muestrea páginas repartidas, no solo las 3
      primeras.
      Función nueva `is_scanned_pdf_spread`, usada solo por `parse_document_fragmentos`: 5 páginas
      repartidas (primera, medio, última e intermedias), mismo umbral (>50 caracteres) y misma regla
      (escaneado si menos de la mitad tiene texto). Por decisión del usuario, `is_scanned_pdf` queda
      igual para licitaciones, directas y órdenes de compra.
- [x] 1.7 Test + `analizador.py`: muestra del documento, llamada con `response_schema`, cálculo de
      huella.
      `analizar_estructura(fragmentos)` -> `ResultadoAnalisis(perfil, huella, senales)`. Muestra de hasta
      24.000 caracteres: mitad para los primeros fragmentos, un cuarto para el del medio y otro para el
      último, con su procedencia. `columnas` viaja como lista `{rol, como_reconocerla}` y `layout` con
      enum; una respuesta inválida es `AnalisisEstructuraError` (sin reintento). La huella sale de la
      primera fila de cada tabla markdown del documento, sin filas con mayoría de números ni nombres
      de proveedores del perfil. Tests en `tests/extraccion_agente/test_analizador.py`, Gemini simulado.
- [x] 1.8 Test + corte en bloques según `patron_renglon`, con `contexto` repetido en cada bloque.
      `bloques.py` (no está en design 2: lo compone el orquestador entre analizador y extractor):
      `cortar_en_bloques(fragmentos, perfil, max_ofertas_por_bloque=400)`. 400 ofertas compactas
      (~40 tokens) son ~16k, un cuarto de `max_output_tokens`; un renglón más grande va solo. Si
      `patron_renglon` no compila o no coincide con ninguna fila, se corta por número de ítem
      (la columna de renglón es la primera de la izquierda que coincide); el texto suelto solo
      abre renglones si no hay tablas. El encabezado repetido por página (misma cantidad de
      columnas, mayoría de celdas iguales) se descarta y las filas del inicio de una página
      siguen al renglón anterior; en páginas de continuación pdfplumber pone la primera fila de
      datos como encabezado: si parece dato o coincide con el patrón vuelve a las filas (PEDIDO
      725 perdía los renglones 28 y 59). No se mezclan hojas ni tablas con encabezados distintos. `contexto` (hasta 4.000 caracteres): texto previo de la hoja,
      encabezado y proveedores.
- [x] 1.9 Test + `prompt_builder.py`: capas 1, 2, 3 y 6, con tope de tokens por capa.
      `construir_prompt(perfil, bloque, instrucciones_cliente=None, problemas=())` -> `PromptArmado`
      (`texto`, `capas`, `truncadas`, `version`): capas 1, 2, 3, 6 (3 y 6 se omiten vacías; 4 y 5 irán
      entre 3 y 6) y al final `contexto` y `texto` del bloque. Topes (caracteres / 4): 1.000 / 2.000 /
      1.000 / 500, menos de 4.500 tokens por bloque; la 1 (~620) no se corta, las demás con marca.
      En la 2 nunca se corta la lista de proveedores (`p` la indexa): se cortan los otros campos y,
      si la lista sola supera el tope, queda entera y la capa igual figura en `truncadas`.
      `PROMPT_BASE_V1` conserva las reglas de `_PROMPT_UNIFIED`; `p` apunta a la lista numerada de la
      capa 2 (sin nombre queda en su posición) y el modelo informa `nota`/`alt`/`desestimada` sin excluir.
- [x] 1.10 Test + `extractor.py` y unión entre bloques (normalización de proveedor y de renglón,
       secciones con numeración reiniciada).
       `extraer_bloques(bloques, perfil, instrucciones_cliente=None)` -> `ResultadoExtraccion(resultados,
       ofertas, problemas, capas, version_prompt)`: una llamada por bloque (3 en paralelo, orden de
       bloque) con `response_schema` armado desde `EJEMPLO_SALIDA`; `p` indexa `perfil.proveedores`.
       Truncamiento o JSON inválido: `bloques.dividir_bloque` parte por renglones (mitades con el mismo
       `contexto`) hasta uno; la parte perdida es `bloque_sin_extraer` y se conservan las demás. Un
       bloque sin ninguna parte (error de API tras reintentos, forma inválida sin reintento) queda sin
       ofertas con un solo problema. `unir_resultados`: proveedor al nombre del perfil (sin mayúsculas,
       acentos ni sufijos de empresa), renglón `"1"`/`1`/`"1.0"`/`"01"` -> `"1"`, mismo renglón y
       proveedor en un bloque posterior se descarta; los renglones sin número toman su posición entre
       todos los del documento. Con `numeracion_reinicia_por_seccion` la sección cambia con la hoja o
       cuando vuelve un número ya visto; el renglón de salida no lleva la sección (pendiente en 1.11).
- [x] 1.10b Test + `postproceso.py`: criterios CO-1 a CO-11 y normalizaciones, con un caso por
       criterio; versión registrada en la traza.
       `aplicar_postproceso(ofertas, perfil)` -> `list[OfertaProcesada]` (oferta cruda + `precio_normalizado`,
       `marca_normalizada`, `incluida`, `motivo_exclusion`), en el orden de entrada; re-aplicarlo da lo mismo.
       `CRITERIOS_OFERTA_V1`/`CRITERIOS_OFERTA_VERSION` y `MARCAS_TIPEO_VERSION` para la traza. `marcas_tipeo.json`
       reúne las reglas con que se armaron los esperados (0.1b/0.1c, `revision/_scratch`: pasada global de
       marcas, tipeos por documento, palabras de la auditoría de vencimientos); deja todas las marcas de los 21
       esperados igual. Interpretaciones: CO-1 no sale en el resultado; CO-2 usa `OfertaExtraida.adjudicada`
       (nuevo; el prompt todavía no lo pide); CO-3 vale también con la misma marca; CO-6 cuenta cualquier fecha
       suelta (sin comparar con hoy); CO-9 = misma fila repetida que copia el precio del renglón anterior o
       siguiente; con Observaciones y sin Marca la marca sigue saliendo de `marca`. El extractor descarta hoy
       "57*" (`_limpiar_precio`): el `*` de CO-6 no llega hasta 1.11.
       Interpretaciones confirmadas por el usuario el 18/11/2026 (CO-6 queda con cualquier fecha suelta).
- [x] 1.11 Test + `orquestador.py` mínimo y fachada en `robot_comparativas.py` detrás de
       `COMPARATIVAS_AGENTE`.
       El paquete expone solo `ejecutar(ruta_archivo, instrucciones_cliente=None)` -> `ResultadoAgente(ofertas,
       advertencias, proveedores, traza, huella, marcas_tipeo)`: `parse_document_fragmentos` -> `analizar_estructura`
       -> `cortar_en_bloques` -> `extraer_bloques` -> `aplicar_postproceso`. Cada problema del extractor es una
       advertencia (la extracción queda en `partial`, 0.4); sin ninguna oferta incluida falla como antes
       (`json.JSONDecodeError` "No offer with a valid price in the document"). `Traza` lleva prompt base, criterios,
       capas y problemas; la versión del mapa de tipeos y la huella van en el resultado (`Traza` no tiene campo).
       Con `COMPARATIVAS_AGENTE=on`, `procesar_comparativa` (misma firma, pasa `instrucciones_extra`) delega en
       `ejecutar` y escribe el mismo CSV (solo incluidas, mismas columnas, limpieza, orden y ruta), el JSON al lado
       (`version` 2: los campos de la 1, `ofertas` = incluidas, `excluidas` con `motivo_exclusion`, cada una con lo
       leído por el modelo en `extraida` para re-aplicar el post-proceso, y `traza`), `resultado_path` y
       `advertencias`. `ofertas` sigue siendo lo que lleva el CSV, así `linea_base_comparativas.py` mide solo las
       incluidas. Con `off` (o un valor desconocido) el flujo anterior queda igual byte a byte (tests de
       caracterización en `tests/extraccion/test_comparativas_agente_fachada.py`, en verde antes del cambio).
       Huecos de 1.10b cerrados: el extractor deja el precio como está escrito ("57*" llega a CO-6) y descarta
       con la misma lectura del post-proceso (`es_oferta`, CO-1) contando en el log; `adjudicada` está en la capa 1
       (regla y ejemplo) y en el `response_schema`. `PROMPT_BASE_V1` se cambió sin subir la versión: ninguna
       extracción corrió ni guardó traza con ella. Con `numeracion_reinicia_por_seccion` el renglón de salida es
       `"<sección>-<n>"` con el ordinal de la sección desde 1 ("1-1", "2-1"), en todos los renglones del documento;
       el ordinal y no la hoja porque una sección abierta por un número repetido no tiene nombre.
       Falta: validadores y reproceso (etapa 2), memoria (etapa 3), persistir la traza (2.5), resultados
       parciales por chunk en Supabase (`guardar_chunk`) y la copia del Markdown (`_guardar_docling_output`) en el
       flujo del agente, y `NoProvidersDetectedError` (sin proveedores falla por falta de ofertas incluidas).
- [x] 1.12 Medición contra la etapa 0.
       Corrida `linea_base/20261119-083653` con `COMPARATIVAS_AGENTE=on` (21 archivos, 19 con salida,
       43 min). Etapa 0 = `20261118-084327` con el reproceso `20261118-091901`. Sobre los 17 documentos
       con salida en ambas: renglones 2074 -> 1932 de 2251, ofertas 7828 -> 8352 de 12879
       (60.8% -> 64.8%), marcas 81.3% -> 85.8%, faltan 4656 -> 3927, inventadas 1313 -> 2699,
       precio 395 -> 600; top 3 3613 -> 3930. Total de la corrida (19 docs): ofertas 62.0%, marcas 86.3%.
       **La etapa 1 no se acepta todavía**: mejora el total pero empeoran documentos.
       Mejoran Descartables (18 -> 1586 de 1666), 06-26 FARMACIA (144 -> 472), ANAULA (1495 -> 1582)
       y salen c10150 (311/311, antes sin salida) y F-LPR-034-26 (antes sin salida, 0/64).
       Empeoran, con causa leída en el CSV:
       - Pliego 461-2026 (78 -> 0 de 79) y Medicamentos JUNIO (17 -> 0): el analizador marca
         `numeracion_reinicia_por_seccion` y los renglones salen "1-1"; en 461 proveedor, marca y
         precio coinciden, solo falla el renglón. En JUNIO además lee otra columna como precio (800000).
       - 066-2026 MED (142 -> 0): proveedores como "OFERENTE Nº 10" en vez del nombre de la leyenda.
       - medicamentos_nov_26 (638 -> 0): toma la marca como proveedor ("mircosul") en vez del número
         de proveedor ("Proveedor 9").
       - LIC PRIV 12-26 (64 -> 5) y PEDIDO 725 (80 -> 18): proveedores cruzados con marca y precio
         entre columnas; nombres recortados ("Drog Centenar").
       - F-LPR-034-26: un adjudicado por renglón, pero con otro proveedor y otro precio (166315 contra 18.23).
       - CP 30-26 (963 -> 750), PRECIOS LIC 05 (1470 -> 1318), Faltas Ocasa (123 -> 81): menos
         renglones recuperados o precio distinto.
       - COMP 93-458-011 (59/59) y PlanillaPreAdj (429/660) quedan sin salida:
         `AnalisisEstructuraError: roles de columna repetidos` (`['marca', 'precio_unitario']` y
         `['otro']`); el analizador rechaza cualquier perfil con un rol repetido, y en 93-458-011 hay
         un par marca/precio por proveedor.
- [x] 1.13 Test + `analizador.py`: un rol de columna repetido en la respuesta (un par marca/precio por
       proveedor) deja de ser error; las descripciones de ese rol se unen en una sola entrada de
       `columnas`. Sigue siendo error un `rol` vacío o que no es texto.
- [x] 1.14 Test + `extractor.py`: con `numeracion_reinicia_por_seccion`, el renglón lleva la sección
       ("1-1") solo si el documento termina con más de una sección; con una sola sale como está ("1").
       Medición de 1.13 y 1.14 (commit `e402758`, corrida `linea_base/20261119-092902`, 4 docs):
       COMP 93-458-011 sin salida -> 59/59 (marcas 72.9%), Medicamentos JUNIO 0 -> 1636/1645,
       Pliego 461 0 -> 79/79, PlanillaPreAdj sin salida -> 62/660 (etapa 0: 429/660; el modelo
       arranca en el renglón 4 con otros proveedores y sin marcas).
- [x] 1.15 Test + `analizador.py`: el prompt pide la lista de proveedores con el nombre propio (no la
       etiqueta genérica "OFERENTE Nº N" cuando el nombre está debajo), una entrada por columna o bloque
       en orden, `""` para una columna sin nombre, el código cuando el proveedor es solo un número de
       vendedor, y nunca una marca o una nota.
       Diagnóstico (perfiles reales, una llamada al analizador por documento): 066-2026 MED da
       `["OFERENTE Nº 1", ...]` aunque los nombres están en la fila de abajo; PEDIDO 725 da `["NUEVA ERA"]`
       (la única columna con nombre, todas las ofertas caen en ella); nov_26 da marcas
       (`["mircosul", "ROSPAW", ...]`) y el rol `proveedor` en `Observacion`, cuando el proveedor es `IDVen`.
       Medición (`linea_base/20261119-094506`): PEDIDO 725 18 -> 160/160. 066-2026 MED sigue en 0/142: la
       hoja tiene 1.156.751 caracteres por el relleno de las celdas Markdown, y la fila con los nombres
       no entra en la muestra (1.15b). nov_26 sale sin ofertas: el perfil trae 0 proveedores y el
       extractor descarta las 1085 por fuera de lista (antes 0/992 correctas también; 1.17).
- [x] 1.15b Test + `analizador.py`: la muestra colapsa los espacios de relleno de las celdas Markdown
       antes de recortar, para que una hoja ancha muestre sus filas de encabezado completas.
       La huella y las señales siguen leyendo el texto original. En 066 el primer fragmento pasa de
       1.156.751 a 111.292 caracteres en la muestra. Medición (`linea_base/20261119-095312`): 066-2026 MED
       0 -> 141/142, marcas 68.1% (algunas marcas salen con la descripción entera).
- [~] 1.16 Marca de PlanillaPreAdj: viene como "Observaciones : X" dentro de la descripción, sin columna
       propia; el post-proceso decide por el nombre del rol (`_hay_columna_de_marca`) y deja todo en
       `sin marca`. **Decisión del usuario (2026-11-19): queda estricto**, la marca sale solo de una columna
       Marca/Laboratorio/Observaciones; no se cambia nada. Sigue abierto que falta el 80% de sus
       ofertas (causa sin ver), se mira en la corrida completa.
- [x] 1.17 Test + `extractor.py`/`prompt_builder.py`: proveedor abierto cuando la lista no alcanza.
       Con layout `proveedores_en_filas` o con la lista de proveedores del perfil vacía, el modelo escribe
       el proveedor de cada oferta tal como está en la fila (nombre o código) en vez de un índice, y el
       extractor no la descarta por "fuera de lista". Con proveedores en columnas sigue el índice de 0.6.
       Nombres (decisión del usuario, 2026-11-19): con código de vendedor sale "Proveedor <código>"
       (`_nombre_de_proveedor`, identifica al mismo vendedor en todos los renglones); sin nombre ni código,
       "Sin proveedor 1", "Sin proveedor 2"... numerados dentro de cada renglón en el orden del documento
       (la entidad a veces oculta quién cotizó). Una columna sin nombre en el layout por columnas sigue
       siendo "Proveedor N" por posición. nov_26: 1085 ofertas descartadas por fuera de lista con 0 proveedores
       en el perfil (`linea_base/20261119-094506`).
       Hecho: `prompt_builder.proveedor_abierto(perfil)` decide el modo. En modo abierto la capa 2 dice
       `MODO_PROVEEDOR_ABIERTO` con un ejemplo y la lista conocida sin números, y la llamada usa
       `RESPONSE_SCHEMA_ABIERTO` (de `EJEMPLO_SALIDA_ABIERTO`: `proveedor` texto obligatorio en lugar de `p`; un
       schema por modo y no un campo opcional, así el modelo no inventa un `p`). El modo índice no cambia
       (mismo schema, mismo texto de capa 2). `PROMPT_BASE_V1` suma una regla ("PROVIDER MODE: open" ->
       `proveedor`) sin subir la versión: ninguna extracción guardó traza con ella. `unir_resultados`
       renumera los "Sin proveedor N" por renglón entre bloques y nunca los toma por el mismo proveedor;
       los demás siguen con nombre canónico y primer bloque gana. Sin medir contra el set de referencia.
- [x] 1.17b Medición completa después de 1.13 a 1.17 (corrida `linea_base/20261119-100631`, 50 min). Sobre
       los 19 documentos con salida en la etapa 0 y en esta: ofertas 8316 -> 7645 de 13598 (61.2% -> 56.2%),
       marcas 79.6% -> 55.9%, inventadas 1413 -> 4916. Mejoran respecto de la etapa 0: nov_26 638 -> 992/992,
       066 142 -> 141, PEDIDO 725 80 -> 132, Pliego 461 78 -> 79, FARMACIA 144 -> 670, c10150 311/311.
       Empeoran por cosas nuevas:
       - CP 30-26 963 -> 0/1066: el modo abierto de 1.17 (layout en filas) escribe el proveedor con el
         código delante ("2982 PROVIMED LA PLATA SRL") y el esperado lo tiene sin código (1.20).
       - ANAULA (marcas 47% -> 0%) y PRECIOS LIC 05 (99% -> 0%): todas las ofertas en `sin marca`; el perfil
         de esta corrida no trajo un rol de marca y `_hay_columna_de_marca` decide por el rol (1.21).
       - Descartables 1586 -> 0/1666 y Medicamentos JUNIO 1636 -> 0/1645: vuelven los renglones "1-1";
         una primera tabla que no es de ofertas ("1;Alquimia S.R.L.;sin marca;800000.00") abre una segunda
         sección. El analizador da `numeracion_reinicia_por_seccion` distinto en cada corrida (1.22).
       - Faltas Ocasa 123 -> 39, PlanillaPreAdj 429 -> 58, LIC PRIV 12-26 64 -> 5 (1.18).
       - Cerrada (decisión del usuario, 2026-11-30): superada por la medición de `linea_base/20261130-094925`, gemini-3.8-flash, set completo de 26 documentos: ofertas 15252/16225 (94.0%), críticos 511, contra `20261120-085647` remedida con la versión 3: 13959 (86.0%), críticos 1116.
- [x] 1.20 Test + `extractor.py`/`prompt_builder.py`: el modo abierto de 1.17 solo con la lista de proveedores
       del perfil vacía o hecha solo de códigos (todos números); con nombres en la lista, aunque el layout
       sea en filas, vuelve el índice de 0.6. Las reglas de nombres de 1.17 no cambian.
       Hecho: `proveedor_abierto` = lista vacía (cualquier layout) o layout en filas con lista solo de códigos
       (las entradas en blanco no cuentan; una lista solo de blancos no es de códigos). Con proveedores en
       columnas y lista de códigos sigue el índice: los códigos de un encabezado son una lista cerrada.
- [x] 1.21 Test + `analizador.py`/`postproceso.py`/`orquestador.py`: si hay columna de marca se decide también
       por los encabezados de las tablas del documento (una celda de encabezado con Marca, Laboratorio u
       Observaciones), no solo por el rol que devuelve el modelo. Misma regla de 1.16 (solo columnas).
       Hecho: `SenalesParser.columna_de_marca` (cualquier fila con forma de encabezado, porque las planillas
       se leen con `header=None`; la celda empieza con marca/laboratorio/observacion, hasta 4 palabras y sin
       ":valor") -> `aplicar_postproceso(..., columna_de_marca=)` desde el orquestador. La señal no se guarda
       en el JSON: re-aplicar el post-proceso sobre un resultado guardado vuelve a decidir solo por el rol.
- [x] 1.22 Test + `prompt_builder.py`/`analizador.py`: secciones falsas por una tabla inicial que no es de
       ofertas (Descartables, Medicamentos JUNIO). Es el reporte de Bionexo: la página 1 numera los
       proveedores 1..26 con su "Facturación Mínima" ("$ 800.000,0000"), validez, condiciones de pago, flete
       e IVA; el modelo la lee como renglones y abre una segunda sección. Capa 1 (sin subir la versión, ninguna
       traza guardada todavía): "A table that only lists the providers and their terms (...) is not an offer
       table: return no renglones for it"; el prompt del analizador dice que esa tabla no es una sección ni
       reinicia la numeración. Pendiente de medir.
- [x] 1.23 Test + `extractor.py`/`analizador.py`, por la remedición de 1.20 y 1.21 (`linea_base/20261119-110318`):
       nov_26 992/992 (marcas 91.9%), ANAULA 1578/1587 (marcas 46.8%), PRECIOS LIC 05 1439/1475 pero marcas
       0.4%, CP 30-26 sigue en 0/1066, PlanillaPreAdj 17/660.
       - CP 30-26: el documento escribe el proveedor con el código de vendedor delante ("2982 PROVIMED LA PLATA
         SRL") y el esperado sin él. `_nombre_de_proveedor` saca un código de 3 o más dígitos seguido de
         espacio y letra ("3M ARGENTINA" y "9 DE JULIO SRL" quedan igual). Ningún esperado tiene un proveedor
         con código delante.
       - PRECIOS LIC 05: el encabezado es "IDENTIFICACIÓN DE MARCA Y/O MODELO, O ESPECIFICACIÓN TÉCNICA"; la
         señal de 1.21 pedía que la celda empezara con la palabra. Ahora alcanza con la palabra en cualquier
         lugar de una celda de hasta 12 palabras, sin ":valor" y no después de "sin". Señal real:
         ANAULA, PRECIOS LIC 05 y Descartables True; PlanillaPreAdj False (decisión 1.16).
       Medición de 1.22 y 1.23 (`linea_base/20261119-112254`, etapa 0 -> ahora): CP 30-26 963 -> 832/1066
       (marcas 95.2%; faltan 196, 10 renglones sin leer), PRECIOS LIC 05 1470 -> 1474/1475 (marcas 91.5%),
       Descartables 18 -> 1630/1666 (marcas 88.5%), Medicamentos JUNIO 17 -> 1473/1645 (marcas 73.3%).
       Siguen por debajo de la etapa 0: CP 30-26, PlanillaPreAdj, LIC PRIV 12-26 y Faltas Ocasa; diferencias
       de 1 a 7 ofertas en COMP 93-458-011, Comparativa (3), 05-26 y Muni Rivadavia (a confirmar en la
       corrida completa).
- [x] 1.24 Test + `bloques.py`: CP 30-26 (139 páginas, `proveedores_en_filas`, `patron_renglon` "Item: - (\d+) -",
       renglones en filas de una sola celda "| Item: - 1 - UTILES MENORES ... |") sale en UN solo bloque de
       301.600 caracteres con renglones "00..1"; el extractor lo parte por truncamiento y pierde 10 renglones
       (832/1066 contra 963 en la etapa 0). PlanillaPreAdj (118 páginas) también sale en un bloque de 133.584.
       Diagnosticar por qué el corte no abre los renglones y corregirlo; además ningún bloque debe pasar un
       tope de caracteres (cortar entre renglones, nunca dentro de uno). Evidencia sin Gemini en
       `%TEMP%/diag/<doc>/` (fragmentos.md, perfil.json, bloques.txt).
       - Causa: el renglón vive en una fila de una sola celda y `patron_renglon` solo se probaba desde el
         inicio de la celda; pdfplumber pega la última fila de proveedor del renglón anterior en la misma
         celda ("| 3277 NUEVA ERA ... Item: - 2 - ... |"), así que esos renglones nunca abrían.
       - Con un patrón etiquetado (empieza con una letra, sin ancla), una fila de una celda abre el renglón
         donde aparece la etiqueta; el texto anterior queda como fila propia del renglón previo. "^\d+$",
         "\d+" y las filas de varias celdas siguen probando solo desde el inicio. La clave del renglón es
         el primer grupo del patrón del perfil ("Item: - 1 -" -> "1"); el respaldo `_RE_NUMERO_ITEM` no cambia.
       - `max_caracteres_por_bloque` (por defecto `MAX_CARACTERES_POR_BLOQUE` = 40.000, ~400 filas de
         proveedor): el bloque cierra antes de pasarlo; un renglón más grande va solo. PlanillaPreAdj puede
         seguir mal por el aplanado de celdas de 1.19. Los archivos de `%TEMP%/diag/` ya no estaban:
         pendiente de medir con la corrida.
       Medición de 1.24 y 1.25 (`linea_base/20261119-151938`, 21 archivos, 27 min; etapa 0 -> corrida previa
       de cada documento -> ahora, ofertas correctas/inventadas): CP 30-26 963/91 -> 832/25 -> 1064/0 de 1066,
       Faltas Ocasa 123/112 -> 39/47 -> 93/1 de 313, PlanillaPreAdj 429/99 -> 17/18 -> 61/32 de 660,
       LIC PRIV 12-26 64 -> 5 -> 40 de 114. Sobre los 18 documentos comunes con la etapa 0: 8299 -> 9589 de
       11953, inventadas 1299 -> 1166, marcas 6605 -> 8111.
       Empeoran respecto de la corrida previa, sin causa todavía: PRECIOS LIC 05 1474/1 -> 653/544 (precios
       correctos con el proveedor cambiado: 279.00 DUNCAN sale como MEDPHAMA y se esperaba LUMA), PEDIDO 725
       132/2 -> 65/34 (precios cruzados entre "Proveedor 2/3/5"), 066 MED 141 -> 111, FARMACIA 670 -> 593.
       Medicamentos JUNIO quedó sin salida: GeminiTruncationError en el analizador (perfil truncado en
       14.424 caracteres, MAX_TOKENS); en `112254` dio 1473/1645. Siguen por debajo de la etapa 0: Faltas
       Ocasa, PlanillaPreAdj, LIC PRIV 12-26, PEDIDO 725, 066 MED, PRECIOS LIC 05; de 1 a 7 ofertas en COMP
       93-458-011, Comparativa (3), 05-26 y Muni Rivadavia.
- [x] 1.25 Test + `extractor.py`/`prompt_builder.py`: proveedor fuera de la lista en modo índice. Faltas Ocasa
       (60 páginas, proveedores en columnas) tiene 18 proveedores en el esperado y el perfil lista 5 (los de la
       muestra): cada tabla trae su grupo de proveedores en el encabezado y el extractor descarta todo lo que no
       está en la lista (39 a 123 de 313 correctas, solo salen los 3 listados). En modo índice el modelo puede
       dejar `p` vacío y escribir `proveedor` cuando el proveedor de la oferta no está en la lista; ese nombre
       pasa por `_nombre_de_proveedor` y por la unión como los demás. Con un `p` válido, `proveedor` se ignora.
       El schema del modo índice deja `p` nullable y no requerido, con `proveedor` opcional; capa 2 agrega
       PROVEEDOR_FUERA_DE_LISTA después de la lista numerada (sin subir la versión, ninguna traza guardada).
       Sin `p` válido ni `proveedor` (o "Sin proveedor"), la oferta sigue contando como fuera de lista.
       Pendiente de medir.
- [x] 1.26 Diagnóstico de los retrocesos de `20261119-151938` (PRECIOS LIC 05 1474 -> 653 con proveedores
       cambiados, PEDIDO 725 132 -> 65 con precios cruzados, 066 MED, FARMACIA, Medicamentos JUNIO sin
       perfil por MAX_TOKENS): ¿se repiten al volver a correr?, ¿cambian el perfil o los bloques (1.24) o el
       prompt (1.25)? Pedido del usuario: "VAMOS CON EL 1,26, TAMBIEN PODES VE SI CAMBIANDO EL MODELO A
       COMPARATIVAS PUEDE LLEGAR A FUNCIONAR": comparar con `gemini-3-flash-preview` como modelo principal
       sobre los mismos documentos (hoy `gemini-2.5-flash`, sin thinking y temperatura 0, PA-4).
       Corridas de los 5 documentos (ofertas correctas/inventadas; script de diagnóstico fuera del repo):
       | documento | etapa 0 | 2.5 flash `155552` | 3-flash-preview `160236` | 3.8 flash LOW `161550` |
       | PRECIOS LIC 05 | 1470/169 | 744/385 | 1475/0 | 1475/0 |
       | PEDIDO 725 | 80/27 | 65/34 | 159/0 | 159/0 |
       | 066 MED | 142/4 | 111/43 | 130/54 | 142/2 |
       | FARMACIA | 144/234 | 583/345 | 881/173 (marcas 1.8%) | 982/114 (marcas 69.1%) |
       | Medicamentos JUNIO | 17/114 | sin salida (perfil MAX_TOKENS) | 1595/5 | 1638/33 |
       - Con 2.5 flash los retrocesos se repiten (PEDIDO 725 y 066 MED dan lo mismo que en `151938`).
       - Bloques con el mismo perfil, antes y después de 1.24: PRECIOS LIC 05 pasa de 5 bloques de ~61k
         caracteres a 8 de ~40k (el tope de 1.24); PEDIDO 725 y FARMACIA quedan iguales (su retroceso no viene
         del corte). 066 MED: el analizador devuelve `patron_renglon` "^\[0-9]+\s*$" (corchete escapado) y
         queda un bloque de 1,1M caracteres con y sin 1.24.
       - `gemini-3.8-flash` rechaza `thinking_level` MINIMAL (400 INVALID_ARGUMENT); con LOW anda. La primera
         prueba (`160916`) cayó al respaldo `gemini-3-flash-preview` en las 36 llamadas: no cuenta.
       - Con 3.8 flash (LOW) ningún documento queda por debajo de la etapa 0; tarda ~11 min contra ~6,5 de
         3-flash-preview en estos 5 documentos.
       Corrida completa con 3.8 flash LOW (`linea_base/20261119-162906`, 21 archivos, 41 min, sin caídas al
       respaldo): sobre los 19 documentos comunes con la etapa 0, ofertas 8316 -> 12684 de 13598 (61.2% ->
       93.3%), inventadas 1413 -> 330, marcas 6622 -> 9692. Medicamentos JUNIO 17 -> 1639/1645, PRECIOS LIC 05
       1475/1475, PEDIDO 725 159/160, FARMACIA 144 -> 1006/1037, Descartables 18 -> 1661/1666.
       Siguen por debajo de la etapa 0: PlanillaPreAdj 429 -> 81/660 (1.19), Faltas Ocasa 123 -> 90/313,
       066 MED 142 -> 139, Comparativa (3) 1727 -> 1720, Muni Rivadavia 258 -> 256. Nuevo: CP 30-26 queda
       1065/1066 pero con marcas 0.9% (95% con 2.5 flash); F-LPR-034-26 sigue en 0/64 (1.19).
- [x] 1.27 Test + `comparativas_agente`: modelo propio del agente. Decisión del usuario (1.26): "Sí, solo el
       agente de comparativas": el analizador y el extractor del agente usan `gemini-3.8-flash` con
       `thinking_level` LOW (rechaza MINIMAL con 400 INVALID_ARGUMENT) y, si falla, `gemini-3-flash-preview` con
       MINIMAL (su configuración de respaldo actual). `config.PRIMARY_MODEL`/`FALLBACK_MODEL` y
       `generate_with_fallback` no cambian para los demás extractores (órdenes de compra, robot clásico),
       que siguen con `gemini-2.5-flash`. Medición de referencia: `linea_base/20261119-162906`.
       Hecho: `comparativas_agente/modelo_ia.py` reúne los modelos y el config JSON (LOW / MINIMAL, sin
       `thinking_budget` ni temperatura) y `generate_with_fallback` suma `primary_model`/`fallback_model` opcionales
       (sin ellos, igual que antes); analizador y extractor los pasan.
- [x] 1.28 Set de control contra el sobreajuste. Los arreglos 1.13-1.27 se midieron siempre sobre los mismos 21
       documentos, así que el 93% de `20261119-162906` es optimista. El usuario junta comparativas nuevas, de
       clientes y sistemas distintos y que no estén en el set de referencia, en la carpeta "nuevas compas"
       (8 a 10 si se puede). Se corre el agente sobre ellas, el usuario corrige los esperados contra el
       documento original (no contra el borrador) y se mide. Regla: el set de control se mide al cerrar cada
       etapa y nunca se arregla mirando sus fallas; solo se corrigen fallas que respondan a una forma de
       documento esperable en otras comparativas.
       Carpeta `Escritorio\nuevas compas` (10 archivos). Corrida inicial con 3.8 flash y la regla de 1.29
       (`nuevas compas\linea_base\20261119-211339`, 13 min, 10 ok): borradores en `nuevas compas\esperado\`,
       pendientes de que el usuario los corrija contra el original. De formatos ya vistos en el set de
       referencia: Pliego LIC PRIV 1058, PEDIDO 2099, Lic. Acelerada 34-26 y medicamentos OCTUBRE; el resto
       son formatos nuevos. Se informan por separado.
       Esperados armados sin el agente (lectores determinísticos por documento en `data/control_128/`, LA 48
       transcripto desde imágenes; borradores en `nuevas compas\revision\*.borrador.csv`). Decisiones del
       usuario: 624.26 toma la marca de "Precio, marca y comentario"; VTO en texto sin "*" se excluye; IPre
       queda con la oferta preadjudicada; LA 48 se transcribe; C1163 numera por "Ítem PDF"; PEDIDO 2099 solo
       Hoja2; Precios_minimos sale del set (no es comparativa). 9 documentos, 2606 ofertas esperadas.
       Medición del set de control (`20261119-211339`): ofertas 1214/2606 (46.6%), inventadas 673, marcas
       90.1%; formatos ya vistos 858/1809 (47.4%), nuevos 356/797 (44.7%). Contra 93.3% en el set de
       referencia: hay sobreajuste o un problema general que el set de referencia no muestra. Clases de falla:
       columnas de precio corridas en tablas anchas con muchas celdas vacías (624.26, 34-26, OCTUBRE,
       PEDIDO 2099; misma clase que PEDIDO 725/PRECIOS LIC 05/LIC PRIV 12-26 en referencia), renglones finales
       que no salen (624.26 50-61, PEDIDO 2099 2-39), y documentos que no son cuadro comparativo (IPre
       preadjudicación con proveedores y precios que no están en el documento, LA 48 cotizaciones sueltas).
       Estado (2026-12-02): tras la rotación de 1.30 el control tiene 4 documentos (5.1, C1163, Pliego 1058,
       LA 48). Decisión del usuario: "Traigo comparativas nuevas"; la medición de cierre espera a que estén en
       `nuevas compas` con sus esperados corregidos contra el original.
       Cierre (2026-12-03, detalle en `odd/tasks/comparativas-control-128.md`). El usuario agregó 9 archivos.
       Esperados armados sin el agente (lectores en `data/control_128/D-G/`), cruzados con la salida del
       agente y revisados por el usuario contra el original en cada diferencia. Decisiones del usuario: sale
       C1644 (resumen de menor precio sin proveedores) y CamScanner (dos cotizaciones de trámites distintos);
       queda Garay; Comparativa med queda con "sin proveedor" (la medición la empareja por renglón y precio,
       d5e87b7) y marca corta; "Todo VTO excluye, sin excepción" (incluye "vto 13 meses"); PEDIDO 1924 se
       convirtió a PDF (el sistema no acepta .docx), marca = valor de "LAB:", NOVARUM cuenta y en el renglón
       21 DEL LITORAL queda con la oferta adjudicada (KLONAL 198.00; FABRA 319.50 es alternativa). `linea_base_comparativas` copia la salida del
       agente a `esperado/` cuando no hay esperado: esas copias se movieron a `revision/<stem>.agente.csv`.
       Medición de cierre, 11 documentos (corridas `nuevas compas\linea_base\20261203-104654` y
       `20261203-114726`, 3.8 flash; reporte `20261203-114726\medicion.cierre11.json`): ofertas 4602/4804
       (95.8%), marcas 99.9%, inventadas 146, críticos 116. Formatos del set de referencia (Pliego 1058,
       F-LPR-037) 100/105; formatos que no están en referencia 4502/4699 (95.8%). Por documento: COTI 2204
       2576/2578, LIC. PUBLICA 03-26 707/707, Comparativa med 768/768, C1163 255/255, Garay 60/60, Pliego 1058
       45/45, 5.1-217 16/17, F-LPR-037 55/60 (5 adjudicaciones de NUEVA ERA salen como BIOMED), PEDIDO 1924
       111/241 (102 columnas corridas, tabla ancha: clase de 2.2d), 5.1-222 9/36 (faltan 27), LA 48 0/37
       (renglones "1-k" por numeración por sección falsa y precios OCR x100). Cortos (<=200) 185/255 (72.5%):
       las fallas están en los documentos chicos. Por la regla de 1.28 no se arreglan mirando estas fallas.
- [x] 1.29 Test + `postproceso.py` (y lo que haga falta para re-aplicarlo): la decisión de si un documento tiene
       marca deja de depender de cómo el modelo nombra los roles de `perfil.columnas`. Diagnóstico (2026-11-19):
       con 3.8 flash el extractor lee bien las marcas del CP 30-26 (CORONET, EUROMIX...), pero el analizador
       ya no inventa un rol "marca" para el final del Detalle (lo pone en `ubicacion_marca`), `_hay_columna_de_marca`
       da False y el post-proceso deja las 1055 en `sin marca` (con 2.5 el rol inventado las dejaba pasar: 95%).
       **Decisión del usuario: "Mantener estricto (1.16)"**: marca solo de una columna Marca/Laboratorio/
       Observaciones del documento; una marca dentro de la descripción no cuenta. La columna se reconoce por los
       encabezados del documento (señal del parser de 1.21), no por el texto libre del perfil, y la decisión tiene
       que sobrevivir a re-aplicar el post-proceso sobre un resultado guardado. El esperado del CP 30-26 pasa a
       `sin marca` (copia del anterior en `revision/`).
       Esperados corregidos a `sin marca` por la misma regla (decisión del usuario: "Pasarlos a 'sin marca'";
       copias en `revision/<doc>.antes_estricto.csv`), sin columna de marca en sus encabezados: CP 30-26
       (1066), PlanillaPreAdj (655 de 660), Pliego 461 (79), Comparativa (2) (4) y 11-26 Medicamentos (1).
       Hecho: `aplicar_postproceso(..., columna_de_marca=)` es obligatorio y es lo único que decide la marca
       (`SenalesParser.columna_de_marca` desde el orquestador); `_hay_columna_de_marca` se borró (un perfil con
       rol "marca" y señal False da `sin marca`). La decisión queda en `Traza.columna_de_marca` (sale en el JSON
       del robot) y `reaplicar_postproceso` la usa; un resultado guardado antes no la tiene y se toma la que
       muestran sus marcas guardadas. Ninguna parte del código re-aplica hoy sobre un JSON guardado.
       Señal sin Gemini sobre los 21 archivos: pierden marcas del esperado con la regla estricta Comparativa (2)
       4/4, Pliego 461 79/79, Lic. Acelerada 11-26 1/384 y PlanillaPreAdj 655/660 (ninguno tiene una celda
       Marca/Laboratorio/Observaciones); señal True con esperado todo `sin marca`: Comparativa (3), FARMACIA
       y PEDIDO 725. Sin medir con Gemini.
- [x] 1.30 Diagnóstico de "columnas corridas" (precio correcto bajo otro proveedor), solo con el set de
       referencia (`20261119-162906`; evidencia en `data/diag_columnas/`, 2 llamadas a Gemini). Con 3.8 flash son
       pocas: LIC PRIV 12-26 29 (28 por un cruce de dos proveedores), PlanillaPreAdj 26 (1.19), Faltas Ocasa 2,
       c10150 1; FARMACIA 0 (sus 119 inventadas son las columnas "<PROVEEDOR> 5%", decisión de criterio),
       066 MED 0 y ANAULA 2. Las planillas anchas no corren columnas.
       - Causa en LIC PRIV 12-26: `parsers._page_text_and_tables` descarta los caracteres dentro de la caja de la
         tabla (`outside_tables`) y `table.extract()` no tiene celda para el nombre de proveedor de la celda
         combinada del borde derecho de la página; solo sobreviven pedazos cortados como texto suelto después
         de la tabla, el analizador arma la lista con fragmentos ("GyC al", "del Litor") y el modelo cruza los
         nombres. Los precios los lee bien.
       - Propuesta general (sin implementar): ubicar las palabras de encabezado que caen dentro de la caja pero
         en ninguna celda por su posición x; repetir el nombre del proveedor en todas las columnas de su bloque
         combinado (PDF y Excel); unir páginas partidas por columnas (1.18).
       - El set de referencia ya no reproduce la falla principal del set de control (columnas corridas en
         624.26, 34-26, OCTUBRE y PEDIDO 2099, que no se miraron por la regla de 1.28).
       - Decisión del usuario: "Rotar los sets". Pasan al set de referencia (original y esperado) 624.26,
         Lic. Acelerada 34-26, PEDIDO 2099, medicamentos OCTUBRE e IPre (26 archivos en referencia); quedan en
         el control 5.1, C1163, Pliego 1058 y LA 48, y el usuario junta 8-10 comparativas nuevas para el control.
       - Línea de base para el arreglo (`linea_base/20261120-085647`, 26 documentos, 53 min, medición v2): 26 ok,
         ofertas 13959/16225 (86.0%), inventadas 1206, críticos 1116 (corridas 1106); largos 99.2%, medios 61.3%,
         cortos 81.8%. Seis documentos suman 1095 críticos: PlanillaPreAdj 326, 34-26 312, PEDIDO 2099 214 (0/467),
         624.26 153, LIC PRIV 12-26 47, OCTUBRE 43. Contra `20261119-162906` en los mismos documentos:
         F-LPR-034-26 pasa de 0 a 62/64, PlanillaPreAdj sube de 34 a 300 inventadas con las mismas ofertas correctas
         (variación entre corridas, ver 2.0b) y FARMACIA baja marcas de 844 a 363.
       - Causa de FARMACIA (no es una regresión de lectura): la hoja tiene a la derecha un bloque de adjudicación
         (`PROVEEDOR`, `MARCA`, `PRECIO UNITARIO`, `PRECIO TOTAL`) con la marca de la oferta ganadora, una por
         renglón. El encabezado `MARCA` (y `OBSERVACIONES`, que trae "SE DESESTIMA...") prende la señal de 1.29 y
         3.8 flash copia la marca del ganador en todas las ofertas del renglón (renglón 3: IVAX en los 5
         proveedores); la corrida anterior las dejaba vacías y coincidían con el esperado `sin marca`. Pendiente
         de decisión: señal de marca solo por oferta (no una columna única de un bloque resumen), regla en el
         post-proceso o advertencia "misma marca en todos los proveedores del renglón" en 2.2.
         Decidido (usuario, 2026-12-04): advertencia de desplazamiento con 3 o más proveedores en el renglón
         (tarea 2.2). Revertido en 2.8 ronda 2 (usuario, 2026-12-04, "Sacarla"): casi siempre eran casos
         legítimos (varias droguerías con el mismo laboratorio).
       - Decisión del usuario sobre las columnas "<PROVEEDOR> 5%" (precio del proveedor anterior + 5%, compre
         santafesino; FARMACIA, 34-26): "No son ofertas"; el esperado no cambia y el agente las tiene que ignorar.
       - Diagnóstico de 34-26 (2026-11-30, sin Gemini; scripts y salidas en `data/diag_3426/`; corrida
         `linea_base/20261130-094925`: 502/822, 312 críticos):
         - Hoja: 24 proveedores más 8 columnas con el mismo título genérico "5% (NO ADHIERE LEY COMPRE
           SANTAFESINO)" (H, K, T, W, AB, AE, AG, AJ), cada una después del proveedor al que le suma 5%.
         - Las 312 son precios reales del renglón bajo otro proveedor (196 cuentan como inventadas y 116 como
           precio distinto); ninguna sale de una columna 5%. Bloque 0 (renglones 1-24): 0 corridas. Bloques
           1-3: corrimiento de +1/+2/-1..-3 en los proveedores del medio, distinto en cada bloque y estable
           dentro de cada uno. Las primeras y últimas columnas quedan bien.
         - Causa: `parsers.py` lee la hoja con `header=None` y `to_markdown` escribe un encabezado falso
           `| 0 | 1 | ... | 36 |`. Con `patron_renglon` `^\d+$`, `bloques` abre el renglón "0" con esa fila y
           guarda adentro la numeración, los nombres y el título de sección: no queda preámbulo ni encabezado
           activo y `_contexto` lleva solo `Proveedores: ...` (408 caracteres). Solo el bloque 0 ve la fila
           que dice qué columnas son 5%; en los demás el modelo adivina qué 8 de las 32 columnas saltear.
         - Es general: el renglón "0" abre el primer bloque en las 10 planillas del set. Solo daña cuando la
           cantidad de nombres no coincide con la de columnas de valores (en FARMACIA las 5% tienen nombre
           propio y caen en la lista: son sus 118 inventadas, ya decididas).
         - Aparte, 8 faltantes de NEW DROG y COMARSA en renglones con fila `ALT1` debajo (20-23, 83-84,
           93-94): probablemente el modelo marca `alt` la oferta principal y CO-2 la excluye. Sin confirmar:
           la corrida no guardó la salida cruda del modelo.
         - Opciones de arreglo: (1) en `bloques`, un encabezado markdown 0..n-1 cuenta como ausente y la
           primera fila de encabezado real queda como encabezado activo en el contexto de todos los bloques
           (cuidar el tope de 4000 caracteres: cada fila mide unos 953); (2) en el parser, escribir la planilla
           sin ese encabezado falso y con el relleno colapsado; (3) una línea determinística por bloque que
           diga qué columna es de qué proveedor y cuáles son 5%.
       - Hecho, opciones 1 y 2 juntas (decisión del usuario: "Opciones 1 y 2 juntas"; sin medir con Gemini por
         el tope de gasto mensual):
         - Parser (`_parse_spreadsheet_fragmentos`, `_tabla_de_hoja`): cada hoja sale con encabezado en blanco
           y sin relleno; cada celda, vacías incluidas, queda en su columna. `parse_document` y
           `parse_document_orden_compra` no cambian.
         - `bloques`, solo en planillas: un encabezado 0..n-1 o en blanco cuenta como ausente y nunca abre el
           renglón "0". Las filas antes del primer renglón van en el `contexto` de todos los bloques de la hoja
           (si no entran, por prioridad: fila de nombres de proveedor, títulos de columna, el resto) y
           también abren el `texto` del primer bloque, porque pueden ser datos (c1449: la fila ALPRAZOLAM).
           PDF y HTML igual que antes.
         - Verificación independiente: un bloqueo (con ese perfil, las ofertas de c1449 quedaban solo en el
           contexto), corregido. Comparación sin Gemini contra HEAD en los 26 documentos: PDF y HTML idénticos;
           en las 10 planillas solo salen del `texto` los encabezados 0..n-1; señales y huella iguales; 34-26
           repite la fila de nombres en los 4 bloques. El texto de las planillas baja de 3.059.131 a 620.566
           caracteres (-80%) y los bloques de 54 a 39.
         - Falta: medir con Gemini 34-26 y el resto del set cuando se suba el tope.
         - Medido con Gemini (`linea_base/20261201-115653`, gemini-3.8-flash, las 10 planillas y Medicamentos
           JUNIO; 35 min; sin 429 ni modelo de respaldo; contra `20261130-094925`): en los 11, ofertas
           7391 -> 7679 de 7757, críticos 324 -> 13, corridas 321 -> 11, faltantes 247 -> 76, inventadas
           385 -> 265, marcas 7325 -> 7292.
           - 34-26: 502 -> 811/822, críticos 312 -> 4, inventadas 196 -> 81.
           - c10150 310 -> 311/311, críticos 1 -> 0; 11-26, nov_26, 05-26 PRE ADJ y c1449 iguales.
           - Bajas: FARMACIA ofertas 1017 -> 995 y marcas 1015 -> 673 (322 ofertas `sin marca` en el esperado
             salen con la marca del bloque de adjudicación, p. ej. renglón 1 ELEA en los 5 proveedores; 42
             faltantes en los renglones 5, 6, 88 y 91). Es la clase de 1.31: hipótesis sin verificar, antes el
             encabezado falso le ocultaba a los bloques 1..n el encabezado `MARCA` del bloque de adjudicación y
             ahora todos lo ven. PEDIDO 2099 466 -> 454 (10 faltantes en el renglón 42, 2 corridas en el 53);
             066 MED críticos 1 -> 4; PRECIOS LIC 05 1475 -> 1474. Sin la banda de ruido de 2.0b no se puede
             separar ruido de efecto en esas tres.
           - Queda abierta por FARMACIA (1.31 vuelve a fallar) y por 624.26 (HTML, su texto no cambió).
           - Hipótesis de FARMACIA verificada sin Gemini (bloques con perfil sintético, código `d851627` contra
             HEAD): antes solo el bloque 0 veía la fila `PROVEEDOR | MARCA | PRECIO UNITARIO` del bloque de
             adjudicación (dentro del renglón falso "0") y los bloques 1-5 no; ahora los 5 bloques la tienen en el
             `contexto`. Pero no alcanza como causa única: las 322 marcas distintas caen en los renglones 1-36
             (160) y 69-103 (152), 10 en 37-68 y ninguna desde el 104; el viejo bloque 0 también veía el
             encabezado y no copiaba, y en `20261120-085647`, con el código viejo, ya había pasado (marcas 844 ->
             363). El modelo copia la marca de adjudicación de forma no determinística; mostrar el encabezado a
             todos los bloques lo hace más probable. El arreglo es el pendiente de 1.31 (regla en el agente), no
             volver a ocultar el encabezado.
           - 624.26, diagnóstico sin Gemini (`data/diag_62426/`, `NOTAS.md`): no es una regresión. El camino HTML
             no cambió entre corridas (`_parse_html_fragmentos` desde e7717ad). Remedidas con v3 las 10 corridas
             con 624.26 (416 ofertas): con el texto actual da entre 0 y 142 correctas; con el experimento
             `excel-lineas` (`data/exp_representacion/`, cada celda rotulada "<proveedor> / <subcolumna>", no
             registrado antes) da 399-401 con 0-2 críticos, mismo modelo y día.
             - Causa (verificada): el parser HTML (`parsers.py:759-781`) hace `get_text(separator="\n")`; sin
               colspan ni rowspan y sin las celdas vacías, cada celda queda en una línea suelta y con 1 a 16
               ofertas por fila no se puede saber de qué proveedor es cada precio. Los 160 críticos de
               `20261130-094925` son todos columnas corridas (el modelo lee bien los precios y su orden, pero no
               sabe qué proveedores dejaron la celda vacía).
             - También: faltan mitades enteras según la corrida (26-61 en una, 1-25 en otra); con `^\d+$` las
               cantidades abren renglones falsos (sin verificar con el perfil real). Marcas 0/415 en todas las
               corridas: sin tabla markdown no hay señal de marca (`analizador.py:323`).
             - Opciones: (A) leer las tablas HTML como tablas markdown con todas las celdas, colspan repetido y
               rowspan rellenado; (B) una línea por fila con celdas rotuladas, la representación ya medida;
               (C) A más una línea determinística por bloque columna -> proveedor. Alcance: los 2 HTML del set
               (Comparativa (2) es una fila por proveedor y hoy da 4/4).
             - Decisión del usuario: "A: tablas HTML como tablas markdown" (todas las celdas, el nombre del
               proveedor repetido en sus columnas combinadas; hay que medirlo con Gemini).
             - Hecho (sin medir con Gemini): `parse_document_fragmentos` lee el HTML con
               `parsers._parse_html_con_tablas`: cada tabla de datos es una tabla markdown con el formato del
               camino PDF (`_rows_to_markdown`: la primera fila no vacía es el encabezado, después el
               separador; filas todas vacías afuera). Todas las celdas quedan, también las vacías; colspan=n
               repite la celda en sus n columnas, rowspan=n rellena las de abajo (0: hasta la última fila);
               celdas fuera de un `<tr>` (`<thead><th>` de Comparativa (2)) son una fila. Texto de la celda en
               una línea (espacios, saltos y `<br>` a un espacio) y `|` como `/`. El texto fuera de las tablas
               queda como lo escribe `_parse_html`, en orden, con una línea en blanco entre partes; un HTML
               sin tablas de datos da el mismo texto que antes. Tabla de diagramación (queda texto): menos de
               2 columnas o menos de 2 filas con 2 o más celdas llenas (señales geométricas). Una tabla con
               tablas adentro es diagramación y cada tabla de adentro se lee sola. Una grilla de más de
               200.000 celdas (`_MAX_CELDAS_HTML`; spans que inflan unos pocos bytes) también queda texto.
               Código en `61d0d48`.
             - Medido con Gemini (`linea_base/20261201-201114`, gemini-3.8-flash, los 2 HTML, 6 min, sin 429):
               624.26 393/416 ofertas (antes 0-142 según la corrida), marcas 392/393 (antes 0), críticos 8
               (columnas corridas; antes 64-189), faltantes 23, inventadas 8; Comparativa (2) 4/4, marcas 4/4.
               De los 23 faltantes, 14 están en `excluidas` como `vencimiento` ("VTO" dentro de la celda
               "Precio, marca y comentario", p. ej. "ROSPAW C55760 *VTO 10/27*") y 1 como `alt`; el esperado
               los cuenta (decisión de 1.28 sobre VTO en 624.26). Es una diferencia de criterio entre CO-5 y
               ese esperado, no del parser: queda para decidir.
             - Decisión del usuario (2026-12-01): "El del agente: todo VTO excluye" (con o sin asterisco;
               reemplaza lo de 1.28 para 624.26). Esperado corregido: el HTML tiene 18 celdas con VTO bajo un
               proveedor; las 14 que estaban en el esperado salen (renglones 6, 10, 23, 27 x2, 32, 34, 38, 42
               x2, 43, 50 x2, 62; copia en `revision/624.26.antes_vto.csv`), 416 -> 402 ofertas. Remedido
               `20261201-201114`: 624.26 393/402 (97.8%), marcas 392/393, faltantes 9, críticos 8.
               `parse_document` y
               `parse_document_orden_compra` no cambian. Encabezado de 624.26: la fila 0 (proveedores, cada
               uno en sus 2 columnas) es el encabezado markdown; la fila 1 (`Item | Cant. | Artículo | Unidad |
               Cant. | Precio, marca y comentario` x16) es una fila antes del primer renglón, así que `bloques`
               la pone en el preámbulo y las dos llegan al `contexto` de cada bloque (la fila 1 queda antes del
               encabezado). Pruebas: `tests/extraccion_agente/test_parsers_html_tabla.py` (13; rojo 9 fallas,
               verde); `tests/extraccion_agente` 556 pasan. Chequeos sin Gemini (`data/diag_62426/`, perfil
               sintético `^\d+$` y proveedores del esperado):
               1. Diferencial HEAD contra el cambio en los 26 archivos de referencia (`d1_dump.py`,
                  `d1_head.json`, `d1_nuevo.json`): solo cambian 624.26.html y Comparativa (2).html; los 24
                  PDF y planillas dan fragmentos idénticos (sha1).
               2. Ofertas legibles (`c2_recuperables.py`, `c2_salida.txt`): 624.26 416/416 con el precio (y
                  la marca) bajo una columna cuyo encabezado es su proveedor, en una fila de su renglón (10 y
                  15 tienen una segunda fila); Comparativa (2) 4/4 (proveedor y precio en la misma fila).
               3. Señales (`c3_salida.txt`): 624.26 `columna_de_marca` False -> True, `columnas_por_tabla`
                  {} -> {36: 1}, deja de ser fragmento sin tabla. Comparativa (2) `columna_de_marca` sigue False
                  (encabezado Proveedor, Item, Cant, Descripción, PU, Importe), `columnas_por_tabla` {} -> {6: 1}.
               4. Bloques de 624.26: antes 186 renglones (cantidades como renglones falsos) en 8 bloques, ahora
                  62 (1..62, sin falsos) en 2 bloques, 1-49 (18.021 caracteres, 45% de
                  MAX_CARACTERES_POR_BLOQUE) y 50-62 (4.624); los dos `contexto` (2.229) tienen la fila de
                  proveedores y la de subcolumnas. Comparativa (2): 1 renglón (antes 3: "1", "500", "0").
               Pendiente: medir con Gemini. Riesgo: el nombre "Compańia Farmaceutica SRL" sale con ń (la
               lectura del archivo, igual que antes).
         - CO-3 y CO-9 por hoja (encontrado en el diagnóstico de FARMACIA, 2026-12-02): CO-3 agrupaba por
           `(renglón, proveedor)` sin la hoja, así que el mismo proveedor y número de renglón en dos hojas
           dejaba la segunda oferta como `alt`; CO-9 tomaba como vecino el último renglón de la hoja anterior.
           Hecho: el renglón es `(hoja, número)` para CO-3 y CO-9, y los vecinos de CO-9 son de la misma hoja.
           PDF y HTML (hoja None) no cambian; el texto de los criterios tampoco (es un error, no un criterio
           nuevo), sigue `CRITERIOS_OFERTA_V3`. Tests en `test_postproceso.py` (2, rojos antes del cambio);
           `tests/extraccion_agente` + `tests/extraccion` + `tests/scripts`: 971 pasan. Libros con varias hojas
           en los sets: 066 MED (7), c10150 (2), PEDIDO 2099 (2) y C1163 (2, control). Sin el JSON del resultado
           (no se guarda en la corrida) no hay diferencial sin Gemini: se mide en la corrida de cierre de 1.30.
         - Corrida de cierre (`linea_base/20261202-094206`, gemini-3.8-flash, 5 documentos, 9 min, sin 429 ni
           modelo de respaldo; commit `3d31ef7`). Ofertas correctas / esperadas, críticos, contra la última
           corrida de cada uno:
           - FARMACIA 1001 -> 997/1037, marcas 997/997, críticos 14 -> 27. CO-4b funciona: los renglones 88 y
             91 ya no faltan y los 5, 6 y 34 tampoco. Faltan otros: 18 (5) y 133 (7) salen `desestimada` y su
             fila no tiene ninguna nota de desestimación en la planilla (el modelo la inventa); 63 y 65 son
             columnas corridas nuevas (12). Los renglones 167-170 tienen columnas corridas en las dos últimas
             corridas (20 y 24): no es ruido, sin diagnosticar.
           - 624.26 393 -> 386/402, críticos 8 -> 15 (sueltos en 13 renglones, 4 en el 45).
           - PEDIDO 2099 454 -> 456/467, críticos 3 -> 11 (renglones 46 y 47, 7 cada uno).
           - 066 MED 138 -> 135/142, críticos 4 -> 7. c10150 311/311 igual.
           - Diagnóstico de 167-170, sin Gemini (2026-12-02): desde LIDER cada precio cae un proveedor a la
             izquierda (LIDER recibe el de NUEVA ERA, NUEVA ERA el de COMPAÑIA, ...); las marcas no se mueven y
             las columnas hasta NUTRI CARE 5% están bien. No es el parser ni el corte: las filas 165-172 no tienen
             saltos de línea ni celdas combinadas, las 8 tienen 33 `|` con los precios en las mismas columnas, y
             167-172 caen en el mismo bloque (4, renglones 141-172, mismo `contexto`). 171 y 172, con la misma
             forma, salen bien. Es lectura del modelo sobre texto alineado (tabla de 30 columnas con muchas
             vacías), la misma clase que 34-26 antes de su arreglo, ahora en filas sueltas.
           - Cerrada (decisión del usuario, 2026-12-02: "Cerrar 1.30 y pasar lo que queda a Etapa 2"). Las
             causas de parser y bloques están arregladas (34-26, 624.26, FARMACIA marcas y CO-4b, CO-3 por hoja).
             Lo que queda es lectura del modelo y pasa a 2.2d y 2.2e.
           - CO-3 por hoja: sin efecto visible (PEDIDO 2099 0 `alt`, 066 MED 1). Las demás variaciones caen en
             documentos donde el cambio no actúa (FARMACIA una hoja, 624.26 HTML): es variación entre corridas,
             que sin la banda de 2.0b no se puede separar de un efecto.
- [x] 1.32 PEDIDO 2099 da 0/467 sin ser un problema del parser. La Hoja2 (la comparativa, 92 filas, decisión
       1.28: solo Hoja2) no tiene nombres de proveedor (encabezados en blanco), por eso el esperado usa
       "Proveedor N". La Hoja1 es otra planilla (17 ítems; 0 de 86 celdas coinciden con la Hoja2 por número de
       ítem y columna) que sí tiene nombres, y el agente se los pone a las columnas de la Hoja2 por posición
       (renglón 1: 3655 queda como MILENIUM, que en el esperado es Proveedor 3). Los precios del renglón 1
       son correctos; el error es el nombre. Pendiente de decidir: nombres de proveedor solo de la misma hoja o
       tabla que el bloque (señal del parser o validador "proveedor fuera de lista" por hoja), y si la Hoja1
       se extrae o se ignora.
       Hecho (sin medir): nombres de proveedor solo de la misma hoja. En un libro con varias hojas,
       `bloques._proveedores_por_hoja` deja en blanco, para los bloques de una hoja, el nombre del perfil que no
       está en el texto de esa hoja y sí en el de otra (misma posición; comparación de `_clave_proveedor`, sin
       mayúsculas ni acentos). Viaja en `Bloque.proveedores` (también la línea "Proveedores:" del contexto) y el
       extractor arma la capa 2 y lee "p" con esa lista, así la columna queda "Proveedor N" (1.17). Un nombre que
       no aparece en ninguna hoja se conserva; un libro de una sola hoja y los PDF no cambian. Sin campo en la
       Traza (queda en el log). PEDIDO 2099, con la lista de la Hoja1 (12 nombres) como perfil: los bloques de la
       Hoja2 reciben 12 blancos y los de la Hoja1 sus nombres. Riesgo: la Hoja2 tiene 14 columnas de proveedor;
       si el perfil trae 12, las columnas 13 y 14 quedan fuera de lista.
       Hecho (sin medir): Hoja1 fuera del set (decisión del usuario: "Sacarla del set"; el original no se
       edita). Cada oferta lleva su hoja (`OfertaExtraida.hoja`, de `Bloque.hoja`, también en las mitades de un
       bloque truncado; None en PDF/HTML) y el JSON de resultado completo la guarda como campo nuevo `hoja` (sin
       subir la versión; un JSON anterior sin `hoja` se sigue leyendo y `reaplicar_postproceso` no cambia).
       `linea_base_comparativas.py` lee `<ref>/hojas_ignoradas.json` (`{"<archivo>": ["<hoja>"]}`): deja fuera de
       `.completo.csv` y `.top3.csv` las ofertas de esas hojas (el CSV del pipeline no tiene hoja: se sacan las
       filas iguales a las ofertas dejadas fuera) y `resumen.json` anota `hojas_ignoradas` y `ofertas_ignoradas`.
       Sin el archivo, igual que antes; mal formado, código 2 antes de procesar. Falta crear el archivo en el
       set con `{"COMPARATIVA PEDIDO Nº 2099 (N).xlsx": ["Hoja1"]}` y medir.
       Medición con Gemini (`20261120-144607`, `hojas_ignoradas.json` con la Hoja1 creado en el set de
       referencia): 0 -> 345/467, marcas 345/345, 43 ofertas de la Hoja1 fuera. Quedan 81 críticos (80
       columnas corridas) y 93 faltantes, sigue en 1.32b.
- [x] 1.32b PEDIDO 2099: la Hoja2 tiene 14 columnas de proveedor y el perfil trae 12 (los nombres de la Hoja1,
       que 1.32 deja en blanco para la Hoja2). El modelo acomoda 14 columnas en 12 posiciones: columnas
       corridas hacia la derecha en los últimos proveedores (Proveedor 9 -> 10, 11 -> 13, 12 -> 14) y 33
       ofertas descartadas "con proveedor fuera de la lista (12 proveedores)". Propuesta: cuando a una hoja
       no le queda ningún nombre, la cantidad de columnas de proveedor sale de la propia hoja, no del perfil.
       - Cerrada (decisión del usuario, 2026-11-30) con 1.33d. Medido con Gemini (`linea_base/20261130-094925`, gemini-3.8-flash, set completo de 26 documentos): PEDIDO 2099 0 -> 466/467, 1 crítico.
- [x] 1.33 pdfplumber pierde datos en algunos PDF nativos; usar Docling solo cuando su salida viene rota.
       Pregunta del usuario: "PUEDE SER QUE DOCLING DEFORME MUCHO EL ARCHIVO? POR ESO LE CUESTA A GEMINI
       EXTRAER?". Comparación local, sin Gemini (2026-11-21, script y salidas en la carpeta temporal, fuera del
       repo): los 14 PDF del set de referencia por `_extract_native_pdf_fragmentos` (camino de producción) y
       por `_docling_convert(lightweight=True)` en tramos de 15 páginas. Medida: precios del esperado (en
       centavos, por valor, en cualquier lugar del texto) y nombres de proveedor presentes en cada texto.
       - `is_scanned_pdf_spread` da nativo en los 14: en producción ninguno pasa por Docling. El que pierde
         datos es pdfplumber, en documentos puntuales.
       - Precios, pdfplumber vs Docling: IPre-2026-00135782 1/72 vs 72/72 (texto partido en una letra por
         línea; hay texto superpuesto o girado, el sello de firma repetido); Faltas Ocasa 82/313 vs 309/313 (el
         agente da 90/313); LIC PRIV 12-26 67/114 vs 114/114 (pierde el encabezado "Drog Centenario" de la celda
         combinada y parte valores como "$ 5 8.340,00", ver 1.18); PEDIDO 725 159/160 vs 160/160.
       - OCTUBRE 375/475 vs 468/475 es en buena parte de la medida: pdfplumber deja espacios dentro de los
         números ("$ 4 .253,97") y el script no los reconoce, pero Gemini dio 475/475 en 1.19.
       - En los grandes pdfplumber trae casi todo y Docling pierde 1-2% (Comparativa (3) 1698/1733,
         Medicamentos JUNIO 1607/1645, Descartables 1649/1666) y algún proveedor (F-LPR 8/12, CP 30-26
         17/19). Docling tarda de 20 a 100 veces más (Comparativa (3): 33 min contra 26 s) y su texto es 2 a
         5 veces más largo (tablas rellenas con espacios): más tokens y más truncamiento. No conviene pasar
         todo a Docling.
       - Límite de la medida: no ve si el precio quedó bajo el proveedor correcto (columnas corridas).
       Diagnóstico (sin Gemini, sin cambios en el código): para Faltas Ocasa, IPre y LIC PRIV 12-26, ubicar
       por página qué renglones y precios se pierden; mirar en esas páginas la capa de texto del PDF
       (caracteres con posición y giro, texto superpuesto) y las tablas que detecta `find_tables()`;
       clasificar la causa (se arregla en pdfplumber / necesita Docling / es de la medida); y definir una
       señal de "salida rota" que no se prenda en los 10 PDF que pdfplumber lee bien.
       Después, con la propuesta aprobada: test + cambio y medición con Gemini solo sobre esos documentos.
       Resultado del diagnóstico (2026-11-21, sin Gemini; precios del esperado presentes en el texto):
       - IPre: un sello de firma girado 45° (Helvetica-Bold, matriz `[0.71, 0.71, -0.71, 0.71]`, 1593
         caracteres por página) se mete entre las letras de la tabla, que es de 5-6 pt. `upright` no lo marca.
         Sacando los caracteres con matriz no alineada a los ejes antes de extraer: 1/72 -> 72/72, con líneas
         limpias ("1 1 1 GRUPO BOSCH S.C 8000 8000 Peso Argentino 364,78 2.918.240,0"). Proporción máxima de
         esos caracteres por página: 33-87% en IPre y 0,0% en los otros 13 PDF. Se arregla en pdfplumber, sin
         Docling; la proporción sirve como señal sin falsos positivos en el set.
       - LIC PRIV 12-26: los precios están todos, con espacios adentro que vienen del propio PDF ("$ 4 .087,97",
         "$ 1 61,53"); sacando esos espacios da 114/114. La pérdida real es el encabezado: la fila de
         proveedores de `find_tables()` trae 2 de 4 ("Drog Nueva Era", "Drog Bosch"; faltan Centenario y GyC)
         y "Drog Centenar..." sale como texto suelto después de la tabla. Es la relación proveedor-columna,
         sigue en 1.18. Además una celda junta dos precios ("$ 1.625.000,00 $ 183.750,00") que
         `_split_merged_rows` no separa.
       - Faltas Ocasa: la columna de precio de cada oferente sale vacía en la tabla ("| TEVA |  |") aunque el
         texto crudo tiene el precio ("$ 7 11,42"). Esos caracteres caen dentro del recuadro de la tabla pero
         fuera de toda celda: `table.extract()` no los trae y `_page_text_and_tables` los saca del texto libre
         por estar dentro del recuadro (en la página 6, 382 caracteres entre x 468 y 577). Recuperarlos: 82 ->
         91; con los espacios de adentro sacados: 217/313 (Docling 309). Faltan 96 sin explicar todavía.
       - En común: precios con espacios internos en OCTUBRE, LIC PRIV y Faltas Ocasa. Gemini los leyó bien en
         OCTUBRE (475/475 en 1.19); falta saber si también en los otros.
       **Decisión del usuario (2026-11-21): cambiar el enfoque, de arreglos por documento a clases de
       defecto.** Cada arreglo nombra la clase que corrige; el documento que la mostró es solo un ejemplo; la
       regla tiene que ser general y se decide midiendo en el set de control (que nunca se usa para ajustar).
       Los pendientes por documento (1.18, 1.32b, el resto de Faltas Ocasa) se reubican en su clase o se
       posponen. Sub-tareas:
       - Cerrada (decisión del usuario, 2026-11-30): sus clases 1.33a a 1.33h están cerradas o con su resto en otra tarea (1.33a espera el set de control, 1.33i). La parte PDF de 1.33d ("OFERENTE Nº k" de Faltas Ocasa) no se hizo.
- [x] 1.33a Control del parser y clase "texto girado o superpuesto". Solo en `_extract_native_pdf_fragmentos`
       (`parse_document` y `parse_document_orden_compra` sin cambios):
       - Antes de extraer, descartar los caracteres cuyo giro no es múltiplo de 90° (sellos de firma, marcas
         de agua). El texto girado 90° (encabezados verticales) se conserva. Ejemplo: IPre.
       - Control por página: los precios del texto crudo de la página (ya sin esos caracteres) tienen que
         estar en el fragmento que recibe el modelo. Si faltan, la página queda marcada con la cantidad
         perdida (log y traza). Sin reproceso todavía: la acción se decide en 1.33b con lo que muestre el
         control.
       - Medir el control sobre los 26 documentos del set y los del set de control, sin Gemini: tiene que
         marcar IPre (antes del filtro), Faltas Ocasa y LIC PRIV 12-26, y nada en los que se leen bien.
       Hecho (sin Gemini, sobre los 14 PDF del set; falta el set de control): `_giro_recto` descarta un
       carácter si min(|a|,|b|) de su matriz supera el 1% de max(|a|,|b|) (0/90/180/270° y cursiva se
       conservan); una página sin caracteres girados se lee igual que antes. `precios_perdidos(crudo,
       fragmento)` cuenta los montos con `$` y decimales con coma del texto crudo de la página que faltan en el
       fragmento (multiconjunto, sin espacios internos); queda en el log y en `Fragmento.precios_perdidos`
       (0 por defecto). Tests en `tests/extraccion_agente/test_parsers_control.py`.
       - IPre 1/72 -> 72/72. Los otros 13 PDF dan fragmentos idénticos byte a byte a los de antes.
       - El control marca Faltas Ocasa (37 de 60 páginas, 220 precios) y dos pérdidas reales que no
         conocíamos: Medicamentos JUNIO pág. 3 (10 precios, 5 ofertas de Pharmasur, "$ 8.481,0000 $
         169.620,0000") y COMP 93-458-011 pág. 3 (la fila "Total $ 762.927,50", no es oferta). Van a 1.33b.
       - Dos marcas esperadas no aparecen, y es correcto: LIC PRIV 12-26 tiene todos los precios (pierde
         nombres de proveedor del encabezado, que un control de precios no ve: 1.33d). IPre sin el filtro
         tampoco se marca: el sello rompe el texto crudo igual que el fragmento, y el control solo ve lo que
         pierde nuestro paso de tablas, no los defectos de la capa de texto del PDF. Para esa clase la señal
         es la proporción de caracteres girados (33-87% en IPre, 0% en los demás).
       - Pendiente: llevar la marca a la traza del agente (`Traza` en `comparativas_agente/modelos.py`)
         cuando 1.33b defina la acción.
       - Hecho (2026-11-30; 1.33b ya definió la acción, ubicar los caracteres en su celda):
         `Traza.precios_perdidos` (primera página -> precios perdidos, solo las páginas con pérdida) lo
         arma el orquestador desde `Fragmento.precios_perdidos`. Llega al JSON del resultado dentro de
         `traza`; un resultado guardado antes no tiene la clave y vale `{}`. No genera advertencia ni
         reproceso. Tests en `tests/extraccion_agente/test_orquestador.py` (3). Falta medir el control
         sobre el set de control (1.28).
       - Medido sobre el set de control (2026-12-02, sin Gemini, los 3 PDF que quedan tras la rotación de
         1.30): 5.1 Comparativa 2026-217 (5 fragmentos), Pliego LIC PRIV 1058 (4) y LA 48 (1, va por OCR y el
         control no aplica) no marcan ninguna página. Se vuelve a medir con las comparativas nuevas de 1.28.
       - Medido sobre los PDF nuevos de 1.28 (2026-12-03, sin Gemini, `parse_document_fragmentos`): 5.1-222
         (1 fragmento), F-LPR-037-26 (4), LIC. PUBLICA 03-26 (30), COTI 2204 (304) y PEDIDO 1924 (5) no marcan
         ninguna página. Cerrada.
- [x] 1.33b Clase "caracteres dentro del recuadro de la tabla y fuera de toda celda" (ejemplos: Faltas Ocasa,
       el encabezado de LIC PRIV 12-26). Con la señal de 1.33a, elegir la acción: ubicar esos caracteres en
       su fila y columna, usar el texto plano de la página o Docling solo para la página marcada. Explicar
       antes los 96 precios de Faltas Ocasa que siguen faltando.
       Diagnóstico (2026-11-21, sin Gemini): se clasificó cada oferta del esperado según dónde está su precio
       (en el fragmento / en caracteres dentro del recuadro de una tabla y fuera de toda celda / en una celda
       pero perdido por nuestros pasos / en el texto fuera de tablas / en ningún lado).
       - Faltas Ocasa: 132 en el fragmento y **181 en caracteres sin celda; 0 en otro lado**. Los 96 "sin
         explicar" eran de la medida anterior (no contaba precios con espacios en los decimales ni sin `$`).
         Las columnas del último oferente de cada página (x 468-580) tienen bordes verticales, pero
         `find_tables()` no arma sus celdas: `extract()` da `None` en esa columna y el texto queda suelto.
         Las filas sí existen (las arman las otras columnas).
       - Medicamentos JUNIO (formato Bionexo): 1620 en el fragmento, 4 sin celda, 21 "en ningún lado". Los 4
         son el renglón 1 de la pág. 3: la columna "Respuestas" es una sub-tabla dentro de una celda
         combinada (`None`), con 469 caracteres sueltos ("Pharmasur S.A. $ 8.481,0000 $ 169.620,0000
         aeropiel"). Los 21 son de la medida: precios con 4 decimales que el script trunca (2.166,6667 da
         2166.66 y el esperado redondea a 2166.67).
       - Misma clase en los dos: la celda no existe (`None`) y sus caracteres quedan dentro del recuadro.
       Propuesta: en `_page_text_and_tables`, solo para las tablas con caracteres sin celda, (1) si caen en
       una sola franja de fila (de `table.rows`) y una sola columna (bordes de las celdas) y esa celda está
       vacía o es `None`, ponerlos en esa celda; (2) si no (sub-tabla que abarca varias filas, como Bionexo),
       agregarlos como texto después de la tabla, en orden de lectura, para que el modelo los reciba. El
       control de 1.33a tiene que dar 0 en esas páginas y las tablas sin caracteres sueltos no cambian.
       Hecho (sin Gemini; aprobado por el usuario: "dale al arreglo"): `_caracteres_sueltos` (por tabla, los
       caracteres dentro del recuadro y en ninguna celda de ninguna tabla; si hay tablas anidadas, van a la
       más chica) y el argumento opcional `sueltos` de `_split_merged_rows`. Regla más estricta que la
       propuesta: no se llena una celda si en esa columna hay otro grupo suelto que abarca varias filas.
       Tests en `tests/extraccion_agente/test_parsers_celdas_sueltas.py`; `tests/extraccion_agente` y
       `tests/extraccion`: 789 passed. Verificación independiente: sin bloqueos; en los 14 PDF, caracteres
       sueltos = ubicados + agregados en todas las páginas (ni pérdidas ni duplicados).
       - Control de 1.33a: Faltas Ocasa 37 páginas / 220 precios -> 0; Medicamentos JUNIO 10 -> 0; COMP 93
         1 -> 0. Clasificación de ofertas: Ocasa 313/313 en el fragmento (antes 132).
       - Cambia el texto de 7 de los 14 PDF; en todos los casos revisados recupera datos que se perdían:
         ANAULA (marcas que faltaban, 146 de 155 páginas), Descartables (texto Bionexo), LIC PRIV 12-26
         ("Drog Centenar", "Drog GyC", "Drog del Litor" en el encabezado, parte de 1.33d), PEDIDO 725
         ("5,716.00" en su celda), COMP 93. Los otros 7 dan el mismo texto byte a byte.
       - Efectos a vigilar: en COMP 93 pág. 1 un glifo suelto "h" (gris, de los números de fila de la
         planilla) pasa a ser la fila de encabezado (riesgo bajo; regla posible: un grupo de un solo carácter
         en una fila vacía va al texto agregado). El texto agregado de Bionexo junta palabras
         ("PharmasurS.A.", x_tolerance 2) sin romper precios. ANAULA agrega 9168 caracteres de texto suelto
         sin contexto de fila. Documentos grandes 20-36% más lentos (ANAULA 47 -> 64 s).
       - Medición con Gemini de los 7 documentos que cambian (`20261121-191722`, 16 min; antes: última
         corrida de cada uno, `20261120-085647`, `-102204`, `-152617`). Ofertas correctas 5260 -> 5466,
         marcas 3923 -> 4499, inventadas 168 -> 113, errores críticos 51 -> 54:
         - Faltas Ocasa 89 -> 279/313 (faltantes 224 -> 34; columnas corridas 2 -> 17, a revisar).
         - LIC PRIV 12-26 66 -> 83/114 (columnas corridas 47 -> 31).
         - ANAULA marcas 748 -> 1305 (inventadas 115 -> 61). PEDIDO 725 159 -> 160 (marcas 159 -> 154).
         - Medicamentos JUNIO: las 4 "columnas corridas" nuevas son las ofertas rescatadas de Pharmasur con
           el precio bien y el nombre pegado ("PharmasurS.A.", "DNMFarmaS.A."): el texto agregado junta
           palabras. Marcas 1417 -> 1380.
         - Descartables: marcas 1416 -> 1364, sobre todo VI FARMA y Comarsa (toman la descripción de la celda
           de marca, "CATETER INTRAV TEFLON N 24 JELCO"). El texto de esos renglones es idéntico antes y
           después; sí cambió la muestra del análisis de formato (primeros 24k caracteres, primer cambio en
           el carácter ~10k), así que puede ser el perfil o ruido entre corridas: sin banda de ruido (2.0b) no
           se puede separar.
       - Pendiente: palabras pegadas en el texto agregado; decidir la baja de marcas de Descartables y JUNIO
         (repetir esas corridas o medir la banda de ruido); revisar las 17 columnas corridas de Ocasa; tests sugeridos por el verificador (conservación de caracteres, celda ya
         llena, camino por defecto de `_split_merged_rows`); llevar la marca a la traza.
       - Cerrada (decisión del usuario, 2026-11-30). Medido con Gemini (`linea_base/20261130-094925`, gemini-3.8-flash, set completo de 26 documentos): Faltas Ocasa 88 -> 279/313; faltan 34 y hay 17 columnas corridas, del modelo (diagnóstico de 1.33b2).
- [x] 1.33b2 Palabras pegadas en el texto agregado de 1.33b ("PharmasurS.A.", "DNMFarmaS.A.",
       "ACEITEDE"): el texto suelto que va después de la tabla tiene que conservar los espacios entre palabras
       como el texto crudo de la página. Diagnóstico aparte, sin Gemini: las 17 columnas corridas de Faltas
       Ocasa en `20261121-191722` (qué páginas, qué oferente, si el precio rescatado quedó en la celda de
       otro oferente o si es el modelo).
       Hecho (sin Gemini): las palabras se pegaban porque `_caracteres_sueltos` descartaba los espacios del
       propio PDF; en Bionexo la letra es de 6 pt y el espacio mide 1,87 pt, menos que `_X_TOLERANCIA_TEXTO`.
       Ahora el texto agregado conserva un espacio suelto solo si está en la misma línea (1 pt) entre dos
       caracteres sueltos (`_espacios_entre`); conservar todos partía palabras de ANAULA con espacios de la
       línea de arriba ("prell ena"). Los espacios nunca van a una celda. En los 14 PDF solo cambia
       Medicamentos JUNIO ("Pharmasur S.A. $ 8.481,0000", "DNM Farma S.A."); los otros 13 dan el mismo texto y
       `precios_perdidos` es 0 en todas las páginas. Descartables no tenía palabras pegadas. Tests en
       `test_parsers_celdas_sueltas.py` (también conservación de caracteres, celda ya llena, camino por
       defecto de `_split_merged_rows`); `tests/extraccion_agente` y `tests/extraccion`: 797 passed.
       Diagnóstico de las 17 columnas corridas de Faltas Ocasa: **las 17 son del modelo**; el parser dejó
       cada precio bajo su oferente. 9 son precios rescatados por 1.33b (pág. 21, AUSTRAL FARMA, el modelo
       dice MEDICAL PRO) y 8 estaban en celdas propias antes de 1.33b (pág. 21 ERCO y pág. 31 PILOÑA, el
       modelo dice PHARMAKON). Cada página tiene su encabezado "OFERENTE Nº k"; el modelo usa los nombres
       de los oferentes 1 y 2 de las páginas 1-5, o sea que asigna por posición de columna. Va con 1.33d
       (los proveedores salen del encabezado de la propia página).
       - Cerrada (decisión del usuario, 2026-11-30) con 1.33b, misma medición (`linea_base/20261130-094925`, gemini-3.8-flash, set completo de 26 documentos).
- [x] 1.33e Clase "celda de marca con descripción" (ejemplos: Descartables y Medicamentos JUNIO, formato
       Bionexo; VI FARMA "CATETER INTRAV TEFLON N 24 JELCO", Comarsa "ATROPINA 1 MG AMP. BIOL C:3938"). Con
       el mismo texto el modelo a veces saca la marca ("JELCO") y a veces copia la celda: la marca cambia
       entre corridas (Descartables -52, JUNIO -37 en `20261121-191722`). **Decisión del usuario:
       "Copiar la celda tal cual"**: cuando hay columna de marca, la marca es el contenido de la celda, sin
       recortar ni interpretar (sigue la regla de 1.16/1.29: sin columna de marca, `sin marca`). La
       medición da la marca por buena si la celda extraída contiene la marca esperada (normalizada, palabra
       completa), con una nueva versión de medición.
       Segunda decisión del usuario, sobre las reglas de "marca corta" de 0.1c: **"Sacarlas todas: celda tal
       cual"**. Hecho (sin Gemini): regla del prompt en `prompt_builder.py` (copiar la celda de marca
       completa, sin elegir, acortar, corregir ni interpretar); `postproceso.normalizar_marca` solo colapsa
       espacios, pasa vacío y textos de "sin marca" (S/M...) a `sin marca` y aplica el mapa de tipeo cuando
       la celda entera coincide; ya no quita formas societarias, no parte por "/" o " - " ni aplica la regla
       de 10 laboratorios. Sin columna de marca sigue `sin marca`. `medir_comparativas.marca_correcta`:
       igual o contiene la marca esperada como palabras completas ("ELEA" no entra en "ELEANOR"); `sin marca`
       solo con `sin marca` o vacío; `VERSION_MEDICION` 3. spec.md y design.md (3.4, 3.7, medición)
       actualizados. `tests/extraccion_agente` y `tests/scripts`: 495 passed.
       - Solo por la medición nueva, sobre las mismas corridas: `20261121-191722` marcas 4499 -> 4984 de
         5466; `20261120-085647` 11761 -> 12396 de 13959. El cambio del prompt falta medirlo con Gemini.
       - Ojo: celdas con 10 o más laboratorios cuyo esperado dice `sin marca` ahora cuentan como error;
         `PROMPT_BASE_V1` y `MARCAS_TIPEO_V1` no cambiaron de versión, así que la traza no distingue
         resultados con la regla vieja; la lista `una_marca` de `marcas_tipeo.json` queda sin uso. La regla
         1.31 (marca del bloque de adjudicación) sigue sin implementar.
       - Medición con Gemini, dos corridas iguales (`20261121-205642` y `-210647`, medición v3) contra
         `20261121-191722` (antes de 1.33b2 y 1.33e):
         - Descartables: ofertas 1659 -> 1661 / 1659 de 1666; marcas 1503 -> 1573 / 1631.
         - Medicamentos JUNIO: ofertas 1639 -> 1642 / 1643 de 1645; marcas 1604 -> 1626 / 1628; columnas
           corridas 4 -> 0 (Pharmasur con el nombre bien, 1.33b2), errores críticos 6 -> 2.
         - Ruido entre las dos corridas nuevas: la marca difiere en 88 de 1659 ofertas en Descartables y en
           73 de 1644 en JUNIO (contra 222 y 361 entre la corrida vieja y la nueva). Casi todo es Comarsa y VI
           FARMA en Descartables, y Comarsa en JUNIO. En Bionexo la sub-tabla de respuestas llega al modelo como
           texto suelto, no como tabla, y la celda de marca ocupa varias líneas mezcladas con las de otras
           columnas ("CATETER I.V. N24 / DC TEFLON / PM:661-116"). El modelo decide cuántas líneas son la celda:
           una corrida da "DC" y la otra "CATETER I.V. N24 DC TEFLON PM:661-116". La regla del prompt no lo
           resuelve porque el límite de la celda no está en el texto. Clase nueva para el parser: sub-tabla sin
           líneas leída como texto (armar las columnas con las posiciones del encabezado "Proveedor | Precio
           Unitario | Valor Total | Marca | Embalaje | Comentario | Estado").
       - Cerrada (decisión del usuario, 2026-11-30). Medido con Gemini (`linea_base/20261130-094925`, gemini-3.8-flash, set completo): marcas Descartables 1573 -> 1636 de 1663, ANAULA 772 -> 1343, FARMACIA 523 -> 1015 (resolvió también 1.31); JUNIO 1620 de 1631, parecido a las corridas anteriores.
- [x] 1.33f Clase "sub-tabla sin líneas leída como texto" (elección del usuario: "Nuevo tipo en el parser:
       sub-tablas sin líneas"; ejemplos: Descartables y Medicamentos JUNIO, formato Bionexo). Se reconoce por
       la estructura, no por el cliente: una tabla con bordes de una sola fila, con 3 o más celdas llenas (el
       encabezado), y debajo texto sin bordes cuyas palabras empiezan dentro de las franjas de columna de ese
       encabezado. Diagnóstico local (sin Gemini), JUNIO página 4: el encabezado "Proveedor | Precio Unitario |
       Valor Total | Marca | Embalaje | Comentario | Estado" es una tabla de una fila (un rect por celda) y las
       filas de respuestas van debajo sin líneas, con celdas de varias líneas centradas en vertical; hoy llegan
       al modelo como líneas sueltas mezcladas (texto libre, no los caracteres sueltos de 1.33b). En los dos
       PDFs hay 410 encabezados de este tipo y 77 páginas donde la sub-tabla sigue arriba sin encabezado.
       Regla: cada palabra va a la columna en cuya franja empieza; una palabra que pisa la columna siguiente
       deja el texto como antes. Las filas salen de la columna ancla (la de más líneas entre las que tienen una
       sola línea por celda); cada bloque de líneas de otra columna va a la fila de ancla más cercana a su
       centro; un bloque que abarca dos anclas deja el texto como antes. La región termina en la próxima tabla
       de abajo que se superpone en horizontal o en la primera palabra que empieza a la izquierda de la tabla.
       Prototipo fuera del repo sobre las ofertas emparejadas por proveedor y precio: marca contenida en la
       celda 1293/1336 (JUNIO) y 1075/1185 (Descartables); casi todas las diferencias son de tipeo (VENT-3,
       BBRAUN) o de emparejar con otro renglón del mismo precio.
       - a) Sub-tabla debajo de su encabezado en la misma página. Hecho (sin Gemini):
         `parsers._subtabla_sin_lineas` y `_page_text_and_tables`; una palabra que cruza el inicio de una
         columna se parte ahí solo si hay un hueco entre dos de sus caracteres ("169.620,00DC": precio
         alineado a la derecha a 2 pt de la marca). Tests en
         `tests/extraccion_agente/test_parsers_subtabla_sin_lineas.py` (6); `tests/extraccion_agente` y
         `tests/extraccion`: 809 passed. Diff del parser contra HEAD sobre los 14 PDFs de referencia: solo
         cambian Descartables (66 de 70 páginas; filas de tabla 1103 -> 2291) y Medicamentos JUNIO (64 de 68;
         1959 -> 3445); los otros 12 salen iguales y ningún documento pierde precios. Falta medir con Gemini.
       - b) Continuación en la página siguiente con el encabezado de la página anterior. Diagnóstico (JUNIO
         página 5): arriba está la línea de cabecera de la página ("1/6/26, 9:50 a.m. ... Bionexo", empieza a la
         izquierda de la tabla), después el resto de la celda de marca de la última fila de la página anterior
         ("ALCOHOL AL 96° / PURO X 1 LT / BIALCOHOL", sin ancla propia) y después filas completas, hasta la
         primera tabla. Regla: el encabezado pasa a la página siguiente cuando la región de la última sub-tabla
         de la página llega al final (no hay tabla debajo). En la página siguiente la región empieza después de
         las líneas de arriba que tienen una palabra a la izquierda de la tabla y termina en la próxima línea así
         o en la primera tabla que se superpone en horizontal. Las filas salen como en a), con el encabezado
         repetido. Los bloques que quedan enteros arriba de la primera ancla (resto de una celda de la página
         anterior) van como texto antes de la tabla. Una página sin tablas que es toda continuación también se
         arma y sigue pasando el encabezado. Hecho (sin Gemini): `_continuacion_sin_lineas`,
         `_encabezado_que_pasa` y el pase de encabezado en `_extract_native_pdf_fragmentos`; 4 tests más
         (10 en el archivo); `tests/extraccion_agente` y `tests/extraccion`: 813 passed. Diff del parser contra
         antes de 1.33f en los 14 PDFs: siguen cambiando solo Descartables (filas de tabla 1103 -> 2744) y
         JUNIO (1959 -> 3727); los otros 12 iguales y 0 precios perdidos. Filas armadas contra el esperado
         (emparejadas por proveedor y precio, sin Gemini): JUNIO 1516 de 1645 con marca contenida en 1479;
         Descartables 1526 de 1666 con marca en 1389 (solo a: 1336/1291 y 1185/1075).
       - Medición con Gemini, dos corridas iguales (`20261122-213617` y `-214654`, medición v3) contra
         `20261121-205642` / `-210647`:
         - Ruido de marca entre las dos corridas: Descartables 88 -> 8 de 1592; JUNIO 73 -> 3 de 1609.
         - Pero bajan las ofertas: Descartables 1661 / 1659 -> 1590 / 1590 de 1666 (marcas 1564 / 1563);
           JUNIO 1642 / 1643 -> 1591 / 1589 de 1645 (marcas 1581 / 1578), errores críticos 2 -> 18 / 20.
         - Causa (diagnóstico determinista, sin Gemini): `bloques._columna_de_renglon` toma la columna más a la
           izquierda donde alguna fila coincide con `patron_renglon`; en la sub-tabla armada es Embalaje ("12",
           "1"). Aparecen renglones falsos (JUNIO 304 -> 652 inicios), el encabezado de la sub-tabla pasa a ser
           el activo y los cortes de bloque caen entre la fila del renglón y sus ofertas: las ofertas que
           quedan al principio del bloque siguiente no tienen renglón. Coincide exacto con los renglones que
           pierden ofertas (JUNIO 3, 5, 36, 108, 186, 225; Descartables 2, 59, 82, 111). Las 12 ofertas del
           renglón 5 de JUNIO salen en el 6 y CO-3 marca `alt` las propias del 6.
         - Defecto secundario del parser: en JUNIO página 3 (renglón 3) la sub-tabla armada pierde la columna
           Proveedor (filas de 6 celdas, los nombres quedan como texto suelto); en Descartables página 29
           (renglón 59) parte de las filas queda como texto.
         - Hasta corregir esto, 1.33f empeora la etapa en estos dos documentos.
       - Cerrada (decisión del usuario, 2026-11-30); lo que queda pasa a 1.33i. Medido con Gemini (`linea_base/20261130-094925`, gemini-3.8-flash, set completo), con 1.33g: Descartables 1663/1666, 0 críticos (Descartables página 29 ya no falla); JUNIO 1631/1645, 9 críticos: el renglón 3 (página 3, la sub-tabla pierde la columna Proveedor) da 7 de los 12 faltantes y 2 de las 7 corridas ("Sin proveedor 1", "Sin proveedor 2"); el resto son casos sueltos (105-107, 126, 129) que sin 2.0b no se separan del ruido.
- [x] 1.33g Clase "número de otra columna tomado como renglón" (ejemplos: Descartables y Medicamentos JUNIO
       después de 1.33f, columna Embalaje "12", "1"). **Decisión del usuario: "Un número que se repite en la
       columna no es renglón"**. La columna de renglón se elige entre las columnas cuyos valores que
       coinciden con `patron_renglon` no se repiten; los valores se cuentan en todas las tablas del documento
       con el mismo encabezado (así una sub-tabla de una sola fila con Embalaje "12" tampoco cuenta, porque
       en las otras sub-tablas con ese encabezado el "12" se repite). Si ninguna columna cumple, la tabla no
       abre renglones.
       - Hecho (sin Gemini), con un ajuste: la repetición se cuenta dentro de cada tabla (sin contar filas
         seguidas con el mismo número, que son proveedores del mismo renglón) y la columna excluida vale para
         todas las tablas del documento con ese encabezado. Contar en todas las tablas juntas rompía la
         numeración que vuelve a empezar por sección (`test_numbering_restarting_by_section_is_kept_as_written`).
         Las tablas sin encabezado cuentan juntas. `bloques._columnas_repetidas`, `_grupo_y_filas`,
         `_columna_de_renglon`, `_hay_inicios`, `_recorrer`; tests en
         `tests/extraccion_agente/test_bloques_columna_renglon.py` (7); suites: 820 passed.
       - Diferencial del corte (bloques de antes contra el nuevo, patrones `^\d+$`, `^\d{1,3}$` y descripción,
         sobre los 25 archivos de referencia): cambian los dos Bionexo; ANULA Y REEMPLAZA pierde un renglón
         falso ('60', de la columna Cant); Faltas Ocasa, solo con el patrón de descripción, pierde 120
         renglones falsos de los encabezados de página; los otros 21 iguales. Con el parser de antes los
         Bionexo salen iguales que antes.
       - Inicios de renglón y filas de oferta huérfanas al principio de un bloque, parser nuevo: JUNIO 671 ->
         306 (huérfanas 43 -> 5), Descartables 603 -> 195 (44 -> 2). Quedan: JUNIO '1'/'12' de la sub-tabla
         de la página 3 que pierde la columna Proveedor (defecto de 1.33f); Descartables números únicos de
         Comentario ('7300', '2009', ...).
       - Verificación independiente: FAIL por dos casos sintéticos que pierden renglones reales: (P3) tablas sin
         encabezado que se contagian la exclusión (un anexo "1, 2, 1" hace perder los renglones 3 y 4 de una
         página de continuación) y (P1) una sola tabla cuya numeración vuelve a empezar ("1, 2, SECCIÓN B, 1,
         2") ya no abre renglones. **Decisión del usuario sobre P1: "Sí, si vuelven a empezar en orden (1,
         2... 1, 2)"**: una repetición que reinicia la secuencia desde 1 no cuenta como repetición; Embalaje
         "12, 1, 12" se sigue descartando. P3 (decisión técnica): cada tabla sin encabezado se mira sola, sin
         grupo; vuelven los 120 renglones falsos de los encabezados de página de Ocasa, como antes de 1.33g.
         Queda como aviso (igual que antes de 1.33g): Embalaje con repeticiones solo en filas seguidas no se
         distingue de proveedores que repiten el número de su renglón.
       - Hecho P1 y P3 (`bloques._reinicia_en_orden`, `_repite`, `_columnas_repetidas`): reinicio en orden =
         valores numéricos, cada tramo sube de a 1, empieza en el mismo valor que el primero y tiene al menos
         dos valores ("1, 2, 1" sigue contando como repetido, lo piden dos tests anteriores; "1, 2, SECCIÓN B,
         1" también). Cada tabla sin encabezado (o con una fila de datos en su lugar) se mira sola; esto
         reemplaza el "cuentan juntas" de arriba. 4 tests más (11); suites: 824 passed. Diferencial contra
         antes de 1.33g: cambian los dos Bionexo (inicios JUNIO 671 -> 306, Descartables 603 -> 195) y ANULA
         (solo el '60' falso); Faltas Ocasa y los otros 21 iguales.
       - Segunda verificación independiente: FAIL. Una tabla partida por página cuya numeración vuelve a
         empezar en una página posterior (página 1: 1-8; página 2: "9, 10, SECCIÓN B, 1..10") pierde los 20
         renglones, porque la exclusión se comparte entre las tablas con el mismo encabezado; un resumen con el
         mismo encabezado y "1, 3, 1" también borra la tabla principal. **Decisión del usuario: "La primera
         columna como antes; tu regla en las demás"**: la primera columna de cada tabla nunca se excluye (se
         comporta como antes de 1.33g); "si se repite no es renglón" se aplica solo a las otras columnas.
       - Hecho (sin Gemini): `bloques._columnas_repetidas` nunca excluye la columna 0 de una tabla. 3 tests
         nuevos (tabla partida que reinicia la numeración en una página posterior, resumen con el mismo
         encabezado y "1, 3, 1", números repetidos en la primera columna cortan como antes); 3 tests anteriores
         ponían la columna repetida primera y pasan a tenerla en la segunda o tercera (14 en el archivo).
         Diferencial del corte contra el commit anterior (patrones `^\d+$` y `^\d{1,3}$`, un renglón por
         bloque, 26 archivos de referencia): 26 iguales, 0 distintos; se conservan las mejoras de 1.33g en los
         dos Bionexo y en ANULA. Suite completa (`tests/`): 2826 passed.
       - Cerrada (decisión del usuario, 2026-11-30). Medido con Gemini (`linea_base/20261130-094925`, gemini-3.8-flash, set completo): Descartables 1663/1666 sin críticos y JUNIO recupera lo que había perdido con 1.33f (1590 -> 1631).
- [x] 1.33c Clase "números con espacios internos" (`$ 4 .087,97`; ejemplos: OCTUBRE, LIC PRIV 12-26, Faltas
       Ocasa). Primero medir con Gemini si los lee bien en LIC PRIV y Faltas Ocasa; si no, normalizar solo
       los números que siguen a `$` (sacar todos los espacios entre dígitos rompe "8000 8000" en IPre).
       - Medido con Gemini (gemini-3.8-flash, 2 corridas, `linea_base/20261123-104618` y `20261123-104846`,
         después de 19ce748): el parser deja 106 precios con espacios internos en LIC PRIV 12-26 (`$ 4 .087,97`,
         `$ 7 76.714,30`) y 94 en Faltas Ocasa (`$ 1 1.650,00`, `$ 7 60,00`), y `precio` (precio distinto) da 0 en
         los dos documentos y las dos corridas: Gemini los lee bien. Las dos corridas salieron iguales.
         LIC PRIV 83/114 ofertas, marcas 100%, 31 críticos: todos son el nombre del proveedor cortado ("Drog
         Centenar" por "Drog Centenario", "Drog del Litor"), no precios (clase de 1.33d). Faltas Ocasa 279/313,
         marcas 89,6%, 34 faltantes y 17 columnas corridas (precio bajo otro proveedor): otra clase.
       - Cerrada sin código (decisión del usuario, 2026-11-23).
- [x] 1.33h Clase "palabra cortada por el borde de la celda" (ejemplos: LIC PRIV 12-26, COMPARA CP 30-26).
       Diagnóstico (2026-11-23): los 31 críticos de LIC PRIV en 1.33c son "Drog Centenar" y "Drog del Litor";
       el texto de la página tiene "Drog Centenario" y "Drog del Litoral" enteros (pdfplumber, p1 x 667-717 de
       792): la extracción de tablas del parser deja solo las letras que caen dentro de la celda. Con
       `find_tables()` por defecto la misma clase aparece en COMPARA CP 30-26 (44 palabras: `PRESENTACI` por
       `PRESENTACION`, `DESAGO` por `DESAGOTE`) y en ningún otro PDF del set; en LIC PRIV el corte viene del
       camino propio del parser. **Decisión del usuario: "Nueva clase 1.33h: palabra cortada por el borde"**:
       completar la palabra con las letras que no caen en ninguna celda, sin duplicar texto de celdas vecinas;
       1.33d queda para PEDIDO 2099.
       - Hecho (worker; verificación independiente PASS): `parsers._colas_cortadas` y `_texto_con_colas`; los
         caracteres fuera de toda tabla que siguen una palabra en el borde derecho (hueco <= `_COLA_TOL` = 1 pt) van
         a su celda y su línea, y salen del texto libre; filas partidas, sub-tablas, continuaciones o cantidad de
         líneas distinta: como antes. `_split_merged_rows` (`colas`, `usados`) y `_page_text_and_tables` (tablas
         antes que el texto libre, mismo orden). Tests en
         `tests/extraccion_agente/test_parsers_palabra_cortada.py` (10); `tests/extraccion_agente` 479 passed;
         suite completa `tests/` 2833 passed (con 7 de los 10; los 3 últimos pasan aparte).
         Diferencial del texto del parser (PDF del set de referencia): cambian LIC PRIV ("Drog Centenario", "Drog
         del Litoral", sin las líneas "io"/"al"), COMPARA CP 30-26 (58 palabras completas: PRESENTACION, DESAGOTE,
         C/U., 400; precios perdidos 0 y 0) y Medicamentos JUNIO 2026 (la URL del pie de Bionexo); el resto igual.
         7 PDF de `tests/` y `data/`: iguales. Avisos del verificador (sin casos en el set): una marca a menos de
         1 pt de un valor en el borde se pega (`$ 4.087,97(*)`); con letra de menos de 4 pt la palabra siguiente
         puede pegarse.
       - Medido con Gemini (gemini-3.8-flash, `linea_base/20261123-122614`): LIC PRIV 12-26 83/114 -> 113/114,
         marcas 100%, críticos 31 -> 0; falta renglón 7 Drog Monumento (Abbott, 2132.14).
- [x] 1.33i Medicamentos JUNIO página 3 (renglón 3): la sub-tabla sin líneas armada por 1.33f pierde la
       columna Proveedor (filas de 6 celdas; los nombres quedan como texto suelto) y las ofertas salen como
       "Sin proveedor N". En `linea_base/20261130-094925` da 7 de los 12 faltantes de JUNIO y 2 de sus 7
       columnas corridas. Diagnóstico sin Gemini primero (resto de 1.33f).
       - Diagnóstico (2026-11-30, sin Gemini; `data/diag_133i/`): la página 3 dibuja la celda Proveedor del
         encabezado igual que la 4 (x 146.37-204.03), pero tiene dos bordes verticales más (x 143.17 y 144.45,
         de la fila "Producto | Respuestas" del renglón 1). `page.find_tables()` (`parsers.py:1951`, valores
         por defecto) junta en cadena los bordes a menos de 3 pt (141.89 ... 146.37 -> 142.51); el encabezado
         queda a 3.86 pt, fuera de la tolerancia, y pierde la celda Proveedor en los 3 encabezados de la página
         (6 celdas en vez de 7). `_subtabla_sin_lineas` (`:1585`) descarta los nombres que quedan a la
         izquierda; el encabezado de 6 columnas pasa a la página 4 y Capdevila (2210.50) queda como texto
         suelto. En `bloques`, el Embalaje "1, 1, 12" de esa tabla abre un renglón falso "1" que corta el
         renglón 3 entre dos bloques: de ahí "Sin proveedor 1/2".
       - Los 10 precios perdidos de 1.33a en la página 3 son las 5 ofertas del renglón 1; ya vuelven como
         texto desde 1.33b (0 perdidos hoy) y el renglón 1 sale bien.
       - Errores sueltos de JUNIO, ninguno del parser: 105, 106, 107, 126 y 129 son ruido del modelo (escribe
         "Droguer<á ... Soldini"); 32 y 229 son redondeo del esperado (`$ 40,6250` y `$ 4,5950`: el
         post-proceso da 40.63 y 4.60 mitad hacia arriba, el esperado 40.62 y 4.59); 144 y 259 son ofertas
         alternativas ("SE OFRECE ALT.") que el esperado deja afuera.
       - Opciones: (1) volver a detectar cada encabezado de una fila con `find_tables()` sobre el recorte de
         su propia franja y usarlo solo si tiene más celdas con los mismos bordes (simulado: renglón 3 sale
         con los 7 proveedores; en los 14 PDF solo cambian los 3 encabezados de la página 3 de JUNIO;
         Descartables y CP 30-26 iguales); (2) bajar `snap_x_tolerance` en toda la página (descartada: cambia
         todos los documentos); (3) resguardo: si hay palabras sueltas a la izquierda del encabezado, no armar
         la sub-tabla y dejar el texto como antes de 1.33f.
       - Hecho, opción 1 (decisión del usuario: "Opción 1"; sin medir con Gemini por el tope de gasto mensual,
         queda abierta hasta medir, decisión del usuario 2026-12-01): `parsers._encabezado_recortado` vuelve a
         correr `find_tables()` sobre el recorte de la franja de cada encabezado de una fila (70 pt a su
         izquierda, 1 pt de margen) y usa el resultado solo si es un encabezado de una fila con más celdas y el
         mismo borde superior, inferior y derecho (tolerancia 1 pt); si no, la tabla queda igual. Solo en
         `_extract_native_pdf_fragmentos`. Tests en `tests/extraccion_agente/test_parsers_encabezado_recortado.py`
         (5; 2 fallan sin el cambio); `tests/extraccion_agente` + `tests/extraccion`: 871 passed.
       - Diferencial sin Gemini contra HEAD en los 14 PDF del set: 13 dan fragmentos idénticos; solo cambia
         Medicamentos JUNIO, fragmentos 2 y 3 (páginas 3 y 4): los 3 encabezados recuperan la celda Proveedor,
         las ofertas del renglón 3 salen como tabla con su proveedor y Capdevila (2210.50) deja de quedar como
         texto suelto. Precios perdidos 0 -> 0 en todos.
       - Medido con Gemini (`linea_base/20261201-115653`, gemini-3.8-flash, contra `20261130-094925`):
         JUNIO 1631 -> 1645/1645 ofertas, marcas 1620 -> 1634, faltantes 12 -> 0, corridas 7 -> 0, críticos
         9 -> 0, inventadas 9 -> 1 (renglón 144, oferta alternativa que el esperado deja afuera). Cerrada.
- [x] 1.33d Clase "encabezado de proveedores en celdas combinadas" (ejemplos: LIC PRIV 12-26, PEDIDO 2099
       Hoja2). Reúne 1.18 y 1.32b: la cantidad y el orden de las columnas de proveedor salen de la propia
       página u hoja.
       - Alcance (decisión del usuario, 2026-11-24): "Solo PEDIDO 2099 (XLSX, la hoja cuenta sus columnas)".
         La parte PDF (encabezado "OFERENTE Nº k" por página de Faltas Ocasa, 1.18) queda para otra tarea.
       - Diagnóstico: Hoja2 tiene `Nº | CANT. | ITEMS` y 28 columnas sin encabezado, precio unitario y total
         (cantidad × unitario) por proveedor: 14 proveedores; el perfil trae los 12 nombres de Hoja1 y
         `_proveedores_por_hoja` los blanqueaba conservando 12 posiciones.
       - Hecho: `bloques._columnas_de_proveedor`. A una hoja que queda sin ningún nombre, su lista es tantos
         blancos como columnas de proveedor propias: columnas con monto después de la descripción, menos los
         totales (columna = la de su izquierda × la misma columna de la fila, en todas las filas) y menos esa
         columna de cantidad; si no se puede contar, el largo del perfil. El tamaño de bloque de la hoja
         (`_ofertas_esperadas`) usa la lista de la hoja. Cuenta en el set: 2099 Hoja2 14, Hoja1 12. Solo
         aplica a libros con varias hojas donde una hoja queda sin nombres (en el set: 2099, y las hojas
         auxiliares de 066-2026 MED y c10150_sept si el perfil las deja sin nombres). Tests en
         `tests/extraccion_agente/test_extractor.py` (3); `tests/extraccion_agente` 482 passed.
       - Cerrada la parte XLSX (decisión del usuario, 2026-11-30; código en `da6e112`). Medido con Gemini (`linea_base/20261130-094925`, gemini-3.8-flash, set completo de 26 documentos): PEDIDO 2099 0 -> 466/467. La parte PDF (Faltas Ocasa, "OFERENTE Nº k") no se hizo.
- [x] 1.31 Marca de un bloque de adjudicación (diagnóstico de FARMACIA en 1.30). **Decisión del usuario:
       "Marca solo para la oferta ganadora"**: el original no se edita (el usuario propuso borrar la columna
       MONUMENTO, pero es un proveedor con 7 ofertas en el esperado, y en producción el archivo llega tal
       cual). Requisito nuevo en la spec (marca de un bloque de adjudicación).
       - Hecho: esperado de FARMACIA corregido (copia en `revision/<doc>.antes_adjudicacion.csv`): 162 ofertas
         adjudicadas con la marca del bloque, normalizada con `normalizar_marca`; el resto sigue `sin marca`;
         solo cambia la columna marca. Adjudicado encontrado por nombre exacto (136), nombre parecido (23:
         KELLERHOFF/KELLERHOF, COMPAÑIA FARMAC/COMPAÑIA FARMACEUTICA, RIGONI/RIGONI (LABELEC)) o precio (3:
         FEDERAL PHARMA = REGIONAL MED, confirmado por el usuario).
       - Pendiente: test + cambio en el agente para que la marca del bloque vaya solo a la oferta del
         adjudicado (señal del parser, prompt o post-proceso; decidir con evidencia). Con el esperado nuevo,
         `20261120-085647` da marcas 523/981 en FARMACIA (antes 363): acierta la del adjudicado y sigue
         copiándola en los demás proveedores.
       - Cerrada sin código propio (decisión del usuario, 2026-11-30): en `linea_base/20261130-094925` FARMACIA da marcas 1015/1017; la salida trae marca en 162 ofertas, exactamente las 162 adjudicadas del esperado, y `sin marca` en las otras 973. Lo resolvió la regla de 1.33e (copiar la celda de marca tal cual). Queda un error: renglón 37, CELTYC en DROG DEL LITORAL en vez de BOSCH. Lo decide el modelo, así que lo protege la medición, no un test con Gemini simulado; se reabre si cae fuera de la banda de ruido (2.0b).
       - Hecho (sin medir con Gemini; decisión del usuario 2026-12-01: "Post-proceso determinístico"). Se reabrió
         porque en `linea_base/20261201-115653` FARMACIA volvió a copiar la marca del bloque en todos los
         proveedores (marcas 673/995). Ahora es una regla en código, después del modelo:
         `analizador.bloque_de_adjudicacion` lee, solo en hojas de cálculo (`Fragmento.hoja`), una fila de
         encabezado con celdas contiguas PROVEEDOR | MARCA | PRECIO UNITARIO y, debajo, una fila por renglón
         (renglón = primera celda llena con dígito, `normalizar_renglon`) con proveedor, marca y precio. Es
         bloque solo si los renglones no se repiten y los adjudicados nombran (igual o parecido) al menos 2
         columnas de encabezado a su izquierda en al menos la mitad de las filas; si no, Proveedor | Marca |
         Precio son la comparativa misma (05-26 PRE ADJUDICACIÓN). Viaja en `SenalesParser.adjudicaciones` y
         en `Traza.adjudicaciones` (modelo `Adjudicacion`; vacío en resultados anteriores = regla no
         aplicada). `postproceso.aplicar_postproceso(..., adjudicaciones=)`: en cada renglón de la hoja, la
         oferta del adjudicado (misma `_clave_proveedor`, si no nombre parecido `claves_parecidas`: prefijo,
         una letra o palabras contenidas, si no único precio igual; varias por nombre se separan por precio)
         toma la marca del bloque (`normalizar_marca`) y las demás del renglón quedan `sin marca`; sin
         adjudicado único el renglón no cambia. `reaplicar_postproceso` usa el bloque guardado. Criterios
         `CRITERIOS_OFERTA_V2` (V1 + "MARCA-ADJUDICACION"). Archivos: `analizador.py`, `postproceso.py`,
         `orquestador.py`, `modelos.py`; tests en `test_analizador.py` (6), `test_postproceso.py` (15) y
         `test_orquestador.py` (3); `tests/extraccion_agente` 537 passed.
         Detector sobre las 10 planillas del set: solo FARMACIA (162 filas, = las 162 adjudicadas del
         esperado). Encabezado PROVEEDOR | MARCA | PRECIO UNITARIO aparece en FARMACIA y en 05-26 PRE
         ADJUDICACIÓN (descartada: no hay columnas de proveedor antes); 0 en c10150_sept, Muni Rivadavia
         c1449, 066-2026 MED, 11-26 Medicamentos, 34-26, PEDIDO 2099, PRECIOS LIC 05 2026 y
         medicamentos_nov_26.xls. Reaplicada la regla, sin Gemini, a la salida de FARMACIA de
         `20261201-115653` (`completo.csv`, con el bloque leído del documento; comparación de
         `scripts/medir_comparativas`): marcas 673 -> 995 de 995 ofertas correctas (con marca 508 -> 162);
         ofertas correctas, faltantes (42), inventadas (118) y críticos (1) no cambian.
       - Medido con Gemini (`linea_base/20261201-163107`, gemini-3.8-flash, solo FARMACIA, 3 min, sin 429):
         marcas 987/987 ofertas correctas (0 marcas distintas; `20261201-115653` 673/995, `20261130-094925`
         1015/1017). La regla de marca queda resuelta. Aparte, y no por esta regla: ofertas 987/1037 (50
         faltantes) contra 1017 el 30/11. Los renglones 5 (9), 6 (8) y 34 (4) faltan en las dos corridas
         posteriores al arreglo de 1.30 y no faltaban antes, así que no es ruido; 88 (11) y 91 (7) faltan en
         las tres. Queda dentro de 1.30.
       - Diagnóstico sin Gemini (`data/diag_farmacia/`, scripts d1-d4): no es el corte de 1.30. Los renglones 5,
         6, 34, 88 y 91 son 5 de las 6 filas con "SE DESESTIMA POR PROVISION CENTRAL" en OBSERVACIONES (columna
         F, a la izquierda de los proveedores; sin adjudicación en AC-AF). Con el código viejo y con el nuevo
         entran enteros al `texto` de su bloque y se reconocen como renglón; las filas son idénticas. Sus precios
         no aparecen corridos a otro renglón. En las 17 corridas guardadas de FARMACIA esos renglones aparecen y
         desaparecen también con el código viejo (0/5, solo el 34, los 5, el 5-6-34): es variación del
         modelo, no el arreglo. Causa más probable: el modelo lee la nota del renglón como `desestimada` para
         todas sus ofertas (`prompt_builder.py:86`) y CO-4 las excluye (`postproceso.py:300`). No se puede
         confirmar: `scripts/linea_base_comparativas.py` lee solo `ofertas` y el JSON con `excluidas` se borra
         con el directorio temporal.
       - Criterio (decisión del usuario, 2026-12-01: "Sí, salen como ofertas normales"): una nota del renglón
         fuera de las columnas de proveedor ("SE DESESTIMA POR PROVISION CENTRAL") no rechaza a ningún
         proveedor; sus ofertas cuentan y el esperado de FARMACIA queda como está. Falta el cambio en el agente
         (prompt o post-proceso), a decidir con la evidencia de la próxima corrida.
       - Evidencia (decisión del usuario: "Sí, agregalo"): `linea_base_comparativas` escribe
         `<stem>.excluidas.csv` (renglon;proveedor;marca;precio;motivo) desde `excluidas` del JSON, sin las de
         una hoja ignorada, y `resumen.json` cuenta `excluidas`; `medir_comparativas` no mide ese archivo.
         Tests en `tests/scripts` (4 nuevos; 54 passed).
       - Confirmado con Gemini (`linea_base/20261201-172929`, solo FARMACIA, 4 min, sin 429): 23 excluidas, 22
         `desestimada`: renglones 88 (13) y 91 (7) enteros, que son filas con la nota del renglón, más 125 y
         128 (1 cada una); 1 `vencimiento` (96). Esta vez 5, 6 y 34 salieron. Ofertas 1001/1037, marcas
         1001/1001, faltantes 29, inventadas 125, críticos 14.
       - Hecho, post-proceso (decisión del usuario: "Post-proceso (recomendado)"): CO-4b en
         `postproceso.aplicar_postproceso` y `CRITERIOS_OFERTA_V3`. Si todas las ofertas con precio de un
         renglón de la misma hoja vienen `desestimada` y son de 2 o más proveedores, es una nota del renglón: CO-4
         no se aplica y siguen valiendo las demás reglas (alt, vencimiento). Una desestimación de algunas
         ofertas del renglón (066 MED R13) o de un solo proveedor sigue excluida. Contra: un renglón con todas
         las ofertas rechazadas de verdad también sale. Tests en `test_postproceso.py` (6 nuevos; 134 passed).
         Reaplicado sin Gemini a `20261201-172929`: vuelven los renglones 88 (13) y 91 (7); 125 y 128 (una
         desestimada con otras ofertas incluidas) siguen excluidas; ofertas 1001 -> 1019/1037, inventadas 125
         -> 127.
         - Aparte, sin tocar: CO-3 agrupa por (renglón, proveedor) sin la hoja; el mismo proveedor en el mismo
           número de renglón de dos hojas hace `alt` a la segunda oferta. Lo mostró un test de CO-4b.
- [x] 1.18 LIC PRIV 12-26: tabla ancha partida por columnas entre páginas; las páginas de continuación
       no tienen número de renglón y `bloques` las pega al último renglón abierto.
       Criterios sugeridos para unir un fragmento con la tabla de la página anterior (referencia externa,
       damnlens-ai-agent; solo la idea, el código es AGPL): misma cantidad de columnas, encabezados
       parecidos (comparación aproximada sobre casi todas las columnas), encabezado repetido descartado y fila
       de descripción partida unida a su renglón. Cada unión queda marcada en la traza; si los criterios no se
       cumplen, no se une y se informa, en vez de pegar al último renglón abierto.
       - Cerrada sin código propio (decisión del usuario, 2026-11-30): con los arreglos de 1.33 LIC PRIV 12-26 da 114/114 sin críticos (`linea_base/20261130-094925`, gemini-3.8-flash, set completo de 26 documentos; 113/114 en `20261123-122614`). Los criterios de unión de arriba no se implementaron; si la tabla partida vuelve a fallar se reabre. La variación entre corridas no está medida (2.0b).
- [x] 1.19 F-LPR-034-26: el parser aplana las celdas por columna (ya fallaba en la etapa 0). PlanillaPreAdj
       tiene lo mismo: pdfplumber junta varias filas en una ("| 4 4 4 4 4 4 4 | | 2 3 4 5 6 7 8 | PILOÑA S.A. |").
       Hecho (sin medir; solo `parse_document_fragmentos`, PDF nativo). Eran dos causas distintas:
       - PlanillaPreAdj: la tabla tiene solo líneas verticales, así que `find_tables()` da una fila por renglón
         con todas las ofertas apiladas en cada celda ("1\n1\n1…", un proveedor por línea). Además
         `_distribute_brands` tomaba la columna 3 (razón social) como lista de marcas y dejaba un solo
         proveedor: de ahí "| 4 4 4 … | PILOÑA S.A. |". Ahora `_split_merged_rows` rearma esas filas por la
         posición de las líneas de texto: cada línea de la columna ancla (la primera con texto) abre una
         fila y las demás líneas ("Observaciones :", la marca) siguen la fila anterior. Solo parte si las
         columnas tienen un valor por fila (con 2 filas, todas; con 3 o más, al menos 3, para aceptar una
         columna rala como "Alter."); las celdas que solo cortan su texto en varias líneas no se tocan.
         Resultado: 309 -> 1328 filas de tabla, una oferta por fila, sin caracteres perdidos ni repetidos.
       - F-LPR-034-26: no son filas juntadas sino recuadros alrededor de la cantidad (y de algún precio)
         dentro de líneas de texto; `find_tables()` los daba como tablas de una columna y sacaba esos valores
         de su línea ("| 1,200 50 |" arriba y la línea sin cantidad abajo). Ahora una tabla con más texto al
         costado que adentro, y cuyas líneas siguen afuera en la misma base, se lee como texto
         (`_table_inside_text_lines`); un recuadro al lado de un bloque de texto (Bionexo) sigue como tabla.
       En el set de referencia cambian solo 4 PDF: estos dos, Comparativa medicamentos OCTUBRE (el mismo
       problema de recuadros: precios resaltados que salían de su renglón) y COMPARA CP 30-26 (solo el bloque
       de encabezado de cada página, "Cotización / Nº 3265" pasa a dos filas; ninguna fila de ofertas). Los
       otros 9 dan los mismos fragmentos. `parse_document` y `parse_document_orden_compra` no cambian.
       Medición con Gemini (`20261120-134030` y `20261120-135055`): PlanillaPreAdj 83 -> 659 y después 660/660
       con marcas 660/660; OCTUBRE 475/475 (antes 355 y 0); CP 30-26 sin cambios (1065/1066).
       Ajuste en `analizador._hay_encabezado_de_marca`: con las filas separadas, la página 6 de PlanillaPreAdj
       abre con la continuación de una descripción en una sola celda ("-SE PREADJUDICA MARCA DRAWER O
       LARJAN") y prendía la señal de marca (5/659 marcas). En una fila con una sola celda llena, la celda
       tiene que empezar con la palabra de marca: ANAULA sigue con su señal ("LABORATORIOS RICHET" sobre sus
       productos). Comparado con la regla anterior sobre los 26 documentos (sin Gemini), solo cambia
       PlanillaPreAdj.
       F-LPR-034-26 daba 0/64 en dos corridas: precios bien pero numerados por posición, porque el renglón y
       el código del producto están en columnas a 2.2 pt y pdfplumber (x_tolerance 3) los une ("56FM0584");
       ya pasaba antes de 1.19, por eso alternaba 62 y 0. Arreglo: las páginas sin tablas del camino de
       comparativas usan `extract_text(x_tolerance=2)` (`_X_TOLERANCIA_TEXTO`). En los 13 PDF nativos solo
       cambia F-LPR (sus 64 líneas de oferta: un espacio entre renglón y código). Dos corridas con Gemini
       (`20261120-140425`, `-140523`): 59/64 en las dos, marcas 59/59; quedan 5 columnas corridas, las mismas
       en ambas corridas.

## Etapa 2 — Validación y reproceso

> Las tareas 2.0a-2.0c, 2.2b, 2.2c, 2.9 y los agregados a 2.1-2.3 salen de la revisión de referencias
> externas (DocExtract, damnlens-ai-agent, ParseBench, ExtractBench, DocuBench; 2026-11-20). Se toman
> patrones, no dependencias ni código.

- [x] 2.0a Test + `scripts/medir_comparativas.py`: separar los errores graves de los faltantes.
      - `columna_corrida`: oferta inventada cuyo precio coincide con una faltante del mismo renglón bajo
        otro proveedor. Hoy esa falla cuenta como una faltante más una inventada y se diagnosticó a mano en
        1.30 (`data/diag_columnas/`).
      - `errores_criticos` = precio distinto + columna corrida, informado aparte de faltantes e inventadas:
        un precio cambiado no puede quedar escondido detrás de un porcentaje alto de ofertas correctas.
      - Un CSV de salida que no se puede leer hoy queda fuera del total (`estado: error`); tiene que contar
        todas sus ofertas esperadas como faltantes, igual que un documento sin salida.
      - Totales por tamaño de documento (ofertas esperadas; umbrales fijos en el script) y
        `VERSION_MEDICION` en el reporte: cambiar una regla del medidor cambia la versión y las mediciones de
        versiones distintas no se comparan entre sí.
      Hecho (`VERSION_MEDICION = 2`). La definición quedó más amplia que la de arriba: en un renglón donde
      cotizan todos, la columna corrida aparece como precio distinto y no como inventada, así que cuenta como
      `columna_corrida` toda oferta de salida errónea (precio distinto o inventada) cuyo precio es el de una
      oferta esperada de otro proveedor del mismo renglón que quedó sin acertar; cada esperada explica una
      sola. `errores_criticos` = precio distinto + inventadas que son columna corrida, cada oferta una vez.
      Columnas nuevas `corrida` y `critic` en la tabla, líneas `corto (<=200)`, `medio (<=1000)` y
      `largo (>1000)` después de TOTAL, y `por_tamano` en el JSON. Una salida ilegible cuenta como
      faltante total; un esperado ilegible sigue fuera del total.
      Medición sobre `20261119-162906` (sin Gemini): las métricas de antes no cambian en ningún
      documento. Críticos 135 (corridas 122): PlanillaPreAdj 67, LIC PRIV 12-26 47, F-LPR-034-26 6,
      Comparativa (3) 4, c10150 4, ANAULA 2, Faltas Ocasa 2, JUNIO 2, CP 30-26 1. Por tamaño, los largos
      quedan en 99.4% y los medios en 43.8%. Los 5 documentos rotados en 1.30 no tienen salida en esa corrida
      y cuentan como faltantes. LIC PRIV 12-26 da 47 corridas contra las 29 del diagnóstico de 1.30, que
      clasificó de otra forma (`data/diag_columnas/`); queda para revisar a mano.
- [x] 2.0b Variación entre corridas. Correr 3 veces el agente sobre un subconjunto fijo del set de
      referencia (5 documentos, mezcla de tamaños y formatos) y reportar por documento mínimo, mediana y
      máximo de ofertas correctas, marcas e inventadas. Con eso se fija una banda de ruido por documento: la
      regla "sin empeorar ningún documento" aplica a caídas fuera de la banda. Motivo: las marcas ya variaron
      entre corridas (67-70/78 en Pliego 461 con temperatura 0) y 3.8 flash corre sin temperatura 0.
      Ninguna de las referencias revisadas mide esto. Costo: 3 corridas del subconjunto.
      Hecho (2026-12-03, detalle en `odd/tasks/comparativas-2-0b-banda-ruido.md`). Subconjunto: Pliego 461
      (corto, PDF), LIC PRIV 12-26 (corto, PDF), 624.26 (medio, HTML), PEDIDO 2099 (medio, planilla) y FARMACIA
      (largo, planilla). Corridas `linea_base/20261203-131542`, `-132450` y `-133322` (3.8 flash, 27 min en
      total, mismo código que `20261202-094206`). `scripts/banda_ruido_comparativas.py` (757f072) arma la banda
      desde los `medicion.json`: `linea_base/banda_2_0b.json`. Mínimo/mediana/máximo:
      | Documento | Esperadas | Ofertas | Marcas | Inventadas | Críticos |
      |---|---|---|---|---|---|
      | Pliego 461 | 79 | 79/79/79 | 79/79/79 | 0/0/0 | 0/0/0 |
      | LIC PRIV 12-26 | 114 | 114/114/114 | 114/114/114 | 0/0/0 | 0/0/0 |
      | 624.26 | 402 | 400/400/401 | 398/399/400 | 0/1/1 | 0/1/1 |
      | PEDIDO 2099 | 467 | 380/444/455 | 380/444/455 | 4/5/44 | 12/13/77 |
      | FARMACIA | 1037 | 997/1003/1031 | 994/1003/1030 | 123/130/134 | 2/25/30 |
      - Tres corridas dan una banda angosta de más: `20261202-094206`, con el mismo código, dio 624.26 386 y
        críticos 15, debajo del mínimo de 400. La banda se amplía con cada corrida nueva del mismo código; una
        caída se juzga contra el mínimo de todas las corridas conocidas, no solo de estas tres.
      - PEDIDO 2099 es el documento inestable: una de tres corridas cae a 380 con 44 inventadas y 77 críticos.
        Es candidato directo a 2.2d y al reproceso de 2.3.
      - FARMACIA tiene 123-134 inventadas en todas las corridas: no es ruido, es una diferencia sistemática
        con el esperado. Diagnóstico sin Gemini (`data/diag_farmacia_inventadas/NOTAS.md`): de 145 inventadas
        distintas en las 3 corridas, 114 salen en las tres y son todas columnas "<PROVEEDOR> 5%" (J, M, O, Q,
        AA; las 120 celdas numéricas son exactamente el precio de la columna anterior x 1.05). Es la decisión
        de 1.30 "No son ofertas", que nunca se implementó: ningún criterio de `postproceso.py` las excluye.
        Las otras 31 (3-17 por corrida) son columnas corridas (2.2d), por ejemplo los renglones 63, 116 y 170.
      - Decisión del usuario (2026-12-03), reemplaza la de 1.30 sobre las columnas 5%: "LA COLUMNA DEL 5% ES LA
        QUE VA PORQUE SE LE SUMA EL 5 POR NO SER DE LA PROVINCIA"; opción elegida "Solo el precio con 5%": un
        proveedor con columna 5% tiene una sola oferta, con el precio de la columna 5% (ej. FARMACIA renglón 1,
        VI FARMA 548.10 y no 522). Cambian los esperados de los documentos con columnas 5% (FARMACIA, 34-26) y
        el agente tiene que tomar ese precio. Pendiente de plan (ver la tarea 2.0e).
      - Los cortos (Pliego 461, LIC PRIV 12-26) no varían.
- [x] 2.0c El set de control de 1.28 se mide al cerrar la etapa 2 con la misma regla (no se arregla
      mirando sus fallas) y se informa junto con el set de referencia.
      - Medido el 2026-12-07 (`nuevas compas\linea_base\20261207-082617`, código actual, 60 llamadas a Gemini,
        11/11 ok; el caché queda en `nuevas compas\cache_modelo`). Base: el cierre de la etapa 1 rearmado
        (104654 + PEDIDO 1924 de 114726), medida v3: 4602/4804, 117 críticos (116 en 1.28 se midió antes de un
        cambio de esperado). Nueva: 4536/4804, marcas 4534, inventadas 211, críticos 182. 9 de 11 documentos
        idénticos; LA 48 sigue 0/37 (inventadas 15 -> 22, 0 críticos).
      - Toda la suba es PEDIDO 1924 (tabla ancha, columnas corridas, clase 2.2d): 45/241 y 174 críticos. Dos
        corridas más sin caché con el mismo código (`20261207-090627`, `-091435`): 104 y 92 correctas, 120 y
        133 críticos; la etapa 1 tuvo una sola muestra, 111 y 109. Decisión del usuario: "Aceptar como ruido".
- [x] 2.0e Columnas 5% (compre santafesino): la oferta de un proveedor con columna 5% es el precio de esa
      columna (decisión del 2026-12-03 en 2.0b). Plan propuesto:
      - Inventario sin Gemini: qué documentos del set de referencia y de control tienen columnas 5% y cómo
        se titulan ("<PROVEEDOR> 5%" en FARMACIA, título genérico en 34-26).
      - Esperados: rehacer los de esos documentos desde la planilla (el precio base del proveedor se
        reemplaza por el de su columna 5%), con copia de los anteriores en `revision/`; el usuario los revisa.
      - Agente: detección determinística de las columnas 5% en el análisis (como el bloque de adjudicación de
        1.31) y regla de post-proceso que deja una sola oferta por proveedor con el precio 5%
        (CRITERIOS_OFERTA_V4). Test primero.
      - Medición: simulación sin Gemini sobre las corridas de 2.0b y una corrida de FARMACIA y 34-26.
      Hecho (2026-12-03, detalle en `odd/tasks/comparativas-2-0e-columnas-5.md` y `data/diag_columnas_5/`):
      - Inventario: solo FARMACIA (5 columnas "<PROVEEDOR> 5%", 120 celdas) y 34-26 (8 columnas de título
        genérico, 175 celdas, 1 ALT); ningún documento del set de control. Decisiones del usuario: "El 5%
        siempre" (también en los 10 renglones de FARMACIA adjudicados al precio base) y AB31 de 34-26 "Lo que
        muestra la celda: 1696275".
      - Esperados: 120 + 174 precios reemplazados por el de la columna 5% (cantidad de ofertas igual);
        anteriores en `ejemplos-comparativas/revision/<stem>.antes_5pct.csv`. Las mediciones anteriores de
        FARMACIA y 34-26 no se comparan con las nuevas.
      - Agente (c7aea1c): `analizador.precios_de_columnas_5` detecta las columnas 5% de las planillas y guarda
        el valor mostrado de cada celda (`SenalesParser.precios_5`, `Traza.precios_5`); CO-12
        (CRITERIOS_OFERTA_V4) deja una oferta por proveedor con ese precio. Diferencial sin Gemini sobre las
        15 planillas de los dos sets: solo FARMACIA y 34-26 tienen señales, igual al inventario celda por
        celda. Suite extraccion_agente + extraccion + scripts: 1004 passed.
      - Gemini (contra los esperados nuevos): FARMACIA `20261203-142728` 1020/1037, marcas 100%, inventadas 7
        (antes 123-134). 34-26 con CO-12: 769, 695 y 691/822 (`20261203-142728`, `-143244`, `-143446`); A/B con el
        código anterior (1a4a6a3, mismo esperado): 588 y 552/822 (`20261203-143801`, `-144000`) con 138-153
        precios 5% como precio distinto. Las ofertas de proveedores sin columna 5% se pierden igual con los dos
        códigos (faltan 35-88 con CO-12, 59-83 sin CO-12, por columnas corridas): es la variación del modelo en
        34-26 (clase 2.2d), no CO-12.
- [ ] 2.0d Estrategia multi-modelo (propuesta del usuario: 3.8 flash principal y Gemini 4 como especialista
      con escalamiento por indicadores objetivos). Experimento sin tocar el agente
      (`data/exp_multimodelo/correr.py` y `comparar.py`, fuera del repo por `.gitignore`): 11 documentos (los 6
      críticos más 624.26, PEDIDO 725, Pliego 461, Muni Rivadavia, c10150 y FARMACIA), tokens medidos por llamada.
      Ofertas correctas sobre 4799 esperadas y críticos:
      | Corrida | Ofertas | Críticos | USD hoy / 2027 |
      |---|---|---|---|
      | 3.8 flash `20261120-085647` | 2866 | 1099 | - |
      | 3.8 flash `20261120-102144` | 2472 | 1372 | 1.31 / 2.62 |
      | análisis gemini-4-argon, extracción 3.8 `20261120-102201` | 2990 | 1218 | 1.48 / 2.96 |
      | todo gemini-4-hydrogen `20261120-102204` | 3004 (624.26 falló) | 691 | 3.80 / 3.80 |
      - La variación entre dos corridas de 3.8 es del mismo orden que las diferencias entre modelos (OCTUBRE
        355 -> 0, FARMACIA marcas 523 -> 1002): una sola corrida no decide; hacen falta repeticiones (2.0b).
      - Diferencias grandes y consistentes: con Argon en el análisis LIC PRIV 12-26 da 114/114 sin críticos (3.8:
        58 y 67) y c10150 311/311; Hydrogen da 34-26 645/822 (3.8: 484 y 501) y FARMACIA 1037/1037.
        Corrige lo dicho en 1.30: en LIC PRIV un análisis más fuerte reconstruye la lista de proveedores.
      - Fallan con todos los modelos: PlanillaPreAdj (66-83/660, parser, 1.19), PEDIDO 2099 (0/467 en 3 de 4) y
        624.26 (0-79/416).
      - Costo: análisis con Argon +13% y +110 s en total; Hydrogen 2.9x hoy y 1.45x desde 2027 (3.8 duplica su
        precio). Caché implícita: 0 tokens en todas las corridas. 3.8 y Argon reportan 0 tokens de thinking y
        Hydrogen 141k: el costo de 3.8 y Argon puede estar subestimado.
      - Pendiente: decidir con repeticiones antes de cambiar el agente.
- [x] 2.1 Test + `validadores.py`: cobertura, duplicados y esquema (errores).
      - Cada regla es una función pura que devuelve `pass`, `fail` o `skip`, con severidad. Si a la regla
        le faltan datos de entrada (por ejemplo, el bloque no tiene renglones numerados), da `skip`, no
        `fail`.
      - Cobertura también en sentido inverso: un renglón del resultado que no está en el bloque parseado es
        error (guarda contra renglones repetidos o inventados al dividir un bloque).
      Hecho (20a73cc, detalle en `odd/tasks/comparativas-2-1-validadores.md`). Funciones puras por bloque en
      `services/extraccion/comparativas_agente/validadores.py` (`validar_cobertura`, `validar_duplicados`,
      `validar_esquema`, `validar_bloque`), cada una devuelve `ResultadoRegla` con `pass`/`fail`/`skip`,
      severidad error y un `Problema` por hallazgo. Todavía no las llama el orquestador (2.3); la salida CSV no
      cambia. Datos nuevos, opcionales para que los JSON guardados sigan cargando: `Bloque.renglones` (claves
      del parseo), `ResultadoBloque.renglones` (números que devolvió el modelo, también sin ofertas, antes de
      numerar por posición) y `ResultadoBloque.precios_ilegibles` (ofertas que el extractor ya descartaba por
      precio que no es precio ni "no cotiza"; siguen fuera de `ofertas`).
      - Cobertura compara por número de renglón ("R1", "01" y "1" son uno); falla por faltante, por renglón
        del resultado que no está en el parseo y por salto de numeración que el resultado tampoco tiene;
        `exentos` deja afuera los renglones sin adjudicar (spec), se conecta en 2.3. Skip sin renglones
        parseados, con una clave sin número, con un bloque sin extraer o con un renglón del modelo sin número.
      - Duplicados: mismo renglón y proveedor con precio o marca distintos; las alternativas no se comparan y
        las repeticiones idénticas pasan (CO-9). Skip con numeración que reinicia por sección.
      - Esquema: precio ilegible y renglón vacío en un bloque con renglones numerados.
      - A revisar en 2.8 (falsos positivos): un salto grande del parseo (10 a 500) da un error por cada
        número; un renglón que el parser perdió y el modelo leyó cuenta como error inverso.
      - Tests: 44 nuevos; suite extraccion_agente + extraccion + scripts: 1075 passed.
- [x] 2.2 Test + `validadores.py`: anclaje, proveedor fuera de lista, escala de precio y
      desplazamiento (advertencias).
      - Anclaje: los precios se comparan normalizados con formato argentino (`1.234,56`, `1234.56`,
        `$ 1.234`), sin confundir separador de miles con decimal. Marca y proveedor anclan si aparecen en el
        texto del bloque normalizado (sin acentos, minúsculas, espacios colapsados) o si comparten al menos
        el 85% de sus palabras con un tramo del texto.
      Hecho (d7ff2d8, detalle en `odd/tasks/comparativas-2-2-validadores-advertencia.md`). Reglas puras con
      severidad advertencia en `validadores.py`; todavía no las llama el orquestador (2.3), la salida CSV no
      cambia. Por bloque: `validar_anclaje` y `validar_proveedor_fuera_de_lista` (`validar_advertencias_bloque`);
      sobre las ofertas ya unidas y post-procesadas (design 3.7): `validar_escala_precio` y
      `validar_desplazamiento` (`validar_advertencias_ofertas`), con un mapa (hoja, renglón) -> bloque para
      nombrar el bloque de cada problema.
      - Anclaje: precio, marca y proveedor de cada oferta contra `texto` + `contexto` del bloque. Precios en
        centavos en todas sus lecturas; "1.234" y "1,234" son ambiguos y anclan como miles y como decimal;
        "1 234,56" se lee junto. Un precio ilegible es de esquema (2.1). Skip sin texto.
      - Proveedor fuera de lista: clave del extractor (sin mayúsculas, acentos, puntuación ni S.A./S.R.L.)
        que no está en `perfil.proveedores` ni en `bloque.proveedores`. Skip sin listas.
      - Escala (usuario, 2026-12-04): con 3 o más ofertas en el renglón, precio >= 10 veces la mediana o
        <= mediana / 10.
      - Desplazamiento (usuario, 2026-12-04): par de proveedores contiguos (orden del perfil, solo con
        proveedores en columnas o mixto) con el mismo precio en 3 o más renglones y en el 50% o más de los que
        cotizan los dos, un aviso por renglón; marca igual al nombre de otro proveedor; misma marca en 3 o más
        proveedores del renglón (decisión pendiente de 1.30, FARMACIA renglón 3). Las dos verificaciones de marca
        se sacaron en 2.8 ronda 2 (usuario, 2026-12-04); queda solo la de pares contiguos.
      - A revisar en 2.8: umbrales de escala y desplazamiento, y el anclaje por subcadena (laxo: "elea"
        ancla dentro de "telea").
      - Tests: 49 nuevos; suite completa `tests`: 3073 passed.
- [x] 2.2b Evaluar un validador aritmético: `cantidad × precio unitario ≈ total` para detectar un total
      tomado como precio unitario. Primero contar cuántos documentos del set de referencia y de control
      tienen columnas de cantidad y total; el modelo hoy no devuelve la cantidad, así que habría que sumarla
      una vez por renglón. Si son pocos documentos, se descarta y queda la advertencia de escala. Si se
      adopta: la tolerancia crece con la cantidad de términos y no con el monto, y se suma al requisito de
      validación de la spec.
      - 2026-12-10, descartado (usuario: "Descartarlo y cerrar 2.2b (Rec.)"). Conteo sobre los encabezados
        (markdown en caché y perfiles del modelo): entre 14 y 18 de 37 documentos tienen cantidad y un total por
        oferta (referencia: 10 seguros, hasta 13); la familia "R / CANT / Menor / Proveedor / Total" solo trae el
        total de la ganadora. Pero una reproducción solo con caché (sin llamadas a Gemini) con el código de
        72b786c no encontró ningún precio leído como total: 37 documentos medidos (26 de referencia, 11 de
        control), 21.014 ofertas esperadas, 133 ofertas de salida sin pareja exacta (renglón, proveedor, precio)
        y ninguna igual a un precio esperado del mismo renglón × k entero (k ≥ 2), ni del mismo proveedor ni de
        otro. Los 6 cercanos (razón 2,985 a 114,6; Comparativa (3) renglones 9 y 53, ANAULA 2, 26, 78 y 103)
        no son múltiplos exactos: son otros precios. LA 48 (0/37, cotizaciones sueltas por OCR, ya conocido)
        tiene precios × 100 (8189.00 se lee 818900.00): decimales perdidos, no un total. Sin caché quedaron
        C1644_medicamentos_menores_precios.xlsx y Precios_minimos_noviembre.xlsx (fuera del set: no es
        comparativa). Queda la advertencia de escala (`escala_precio`, validadores.py).
- [x] 2.2d Columnas corridas por lectura del modelo sobre texto alineado (de 1.30: FARMACIA 167-170 en dos
      corridas seguidas, sueltas en 624.26, PEDIDO 2099 46-47 y 066 MED). Detectarlas con un validador (precio
      bajo un proveedor cuya celda en el texto del bloque está vacía) y reprocesar el bloque (2.3); evaluar
      también una línea determinística columna -> proveedor por bloque. Medir contra la banda de 2.0b.
      - Ronda 1 (2026-12-07, detalle en `odd/tasks/comparativas-2-2d-columnas-corridas.md`). Usuario: "Medir las
        dos opciones sin Gemini primero (Rec.)"; PEDIDO 1924 (PDF, encabezado partido) queda como tarea aparte.
        Mapa columna -> proveedor (`analizador.mapa_de_columnas`) y regla `columna_corrida` (error), sin
        conectar al orquestador. Medición solo caché (`validacion.2-2d.json`): referencia 238 problemas, 188 con
        diferencia, 50 falsos positivos; detecta 70/70 en 34-26, 22/22 en FARMACIA, 5/5 en 066 MED, 0/17 en
        Faltas Ocasa (PDF). Falsos positivos: c10150_sept 42 (la celda del nombre de DROG NUEVA ERA está una
        columna a la derecha de sus precios). Corrección simulada: 236 corregibles, 182 quedan correctas, 54 mal
        (45 de c10150). Control: 99 problemas, 3 falsos positivos, 0 corregibles (PEDIDO 1924 69/170 detectadas).
        Decisión del usuario: "Corregir y avisar, arreglando antes c10150 (Recomendado)".
      - Ronda 2: c10150 sin falsos positivos (nombre del proveedor una columna a la derecha de sus precios,
        `_nombres_corridos`). Corrección en el agente (`correccion_columnas.py`, al final de
        `validar_y_reprocesar`, sin cambiar los pedidos al modelo): la oferta pasa al único proveedor cuya celda
        tiene el precio y queda un aviso "Columna corrida" (advertencia, nunca reproceso) en la traza y en la
        pantalla. Medición desde el caché, 0 llamadas: referencia `20261207-111334` críticos 126 -> 29,
        correctas 15978 -> 16128, inventadas 240 -> 111; solo cambian 34-26 (+121), FARMACIA (+24) y 066 MED (+5),
        ningún documento pierde. Control `20261207-111737` idéntico.
      - Quedan las columnas corridas de PDF y de documentos sin mapa (PEDIDO 1924, Faltas Ocasa 17, F-LPR-034
        5, PEDIDO 2099 2): tarea 2.2f.
- [x] 2.2f Columnas corridas en PDF y documentos sin mapa columna -> proveedor (de 2.2d; usuario 2026-12-07:
      "Después, como tarea aparte"): PEDIDO 1924 (encabezado del PDF partido, 45-104/241), Faltas Ocasa 17,
      F-LPR-034 5, PEDIDO 2099 2. Diagnosticar primero el texto que recibe el modelo.
      - PEDIDO 1924 (2026-12-07, detalle en `odd/tasks/comparativas-2-2f-columnas-corridas-pdf.md`): el encabezado
        del PDF venía en 6 filas apiladas. Usuario: "Sí, y además leer los precios sin el modelo". El parser de
        comparativas rearma las tablas con encabezado apilado por bandas entre reglas horizontales (un
        encabezado limpio y una fila por renglón; si algo no cierra, la tabla sale como antes; licitación y OC
        sin cambios en 22 PDFs) y el mapa de 2.2d lee el precio del principio de la celda solo en esas tablas.
        Tres corridas con Gemini: 230, 222 y 230/241 correctas, críticos 9, 0 y 9 (antes 45-104/241 y 120-174
        críticos; etapa 1: 111 y 109). Pendiente: renglones 8 y 32 quedan como texto suelto; Faltas Ocasa 17,
        F-LPR-034 5 y PEDIDO 2099 2 sin cambio; observaciones de la revisión (R3-002 extensión de banda,
        R3-003 sin protección ante errores, R4-001 sin log del fallback, R1-001 ruta local en tests).
      - 2026-12-07/08: observaciones R1-001, R3-002, R3-003, R4-001 y R3-004 arregladas. Renglones 8 y 32 de
        PEDIDO 1924 rearmados (la tabla se extiende renglón por renglón mientras las reglas de columna siguen).
        Faltas Ocasa y F-LPR-034 no eran del parser sino del corte de bloques: cada bloque arranca ahora con su
        encabezado real y el título de proveedor abre el renglón siguiente. Ocasa: el analizador solo veía una
        muestra (5 de 18 oferentes); la lista se completa con los nombres bajo "OFERENTE Nº n". PEDIDO 2099
        (usuario: "A: corregir por posición de columna"): la corrección de 2.2d también trabaja por posición en
        planillas sin nombres de proveedor. Corridas con Gemini: Ocasa 313/313 (antes 279), F-LPR-034 64/64
        (antes 59), F-LPR-037 60/60, PEDIDO 1924 237/241 con 4 críticos; PEDIDO 2099 sin llamadas nuevas
        (repetición: renglones 11 y 61 pasan a Proveedor 10). Suite 3373 passed. Detalle en
        `odd/tasks/comparativas-2-2f-columnas-corridas-pdf.md`.
- [ ] 2.2g Planillas: `_tabla_de_hoja` (parsers.py) deja 6 cifras significativas en columnas numéricas
      (PEDIDO 2099 renglón 6: 46600.72 se lee 46600.7). Usuario 2026-12-08: "Solo anotarlo". Medir antes
      cuántas planillas cambian (cada bloque que cambia es una llamada nueva).
- [x] 2.2e `desestimada` sin nota en el documento (de 1.30: FARMACIA renglones 18 y 133, 12 ofertas, sin ninguna
      nota de desestimación en su fila). Validador de anclaje: una oferta `desestimada` necesita el texto de
      la desestimación en su fila o su renglon; sin él, advertencia y reproceso.
      - 2026-12-08 (usuario: "Corregir y advertir (sin llamadas)"): sin reproceso. En el paso final, junto a las
        columnas corridas, una oferta `desestimada` cuyo renglón no tiene "desestim", "rechaz" ni "descalific" en
        su fila (o en una línea suelta del bloque) pierde la marca, con una advertencia `desestimada_sin_nota` por
        renglón (`correccion_desestimadas.py`; pantalla: "Desestimada sin nota"). Las filas de 18 y 133 dicen
        "PRIMERAS OFERTAS NO CUMPLEN CON LAS ESPECIFICACIONES" y el esperado incluye todas sus ofertas: "no cumple"
        no es desestimación. Repetición desde la caché, 26 documentos, sin Gemini: FARMACIA 1031 -> 1035/1037 (RIGONI
        en 159, 163, 169 y 170); los otros 25 sin cambio (PlanillaPreAdj conserva sus 14 desestimadas con nota).
        Detalle en `odd/tasks/comparativas-2-2e-desestimada-sin-nota.md`.
- [x] 2.2c Test + script que corre los validadores sobre los JSON de una corrida guardada en
      `linea_base/`, sin llamar a Gemini (los bloques se regeneran desde el original con el parser, que no usa
      IA). Cruza cada problema con las diferencias de `medir_comparativas.py`: un problema sobre una oferta
      correcta es un falso positivo. Es la herramienta de 2.8.
      Hecho (8a6d3f7, detalle en `odd/tasks/comparativas-2-2c-validar-corrida.md`). Las corridas guardadas no
      tienen el JSON por bloque ni el perfil, así que (usuario, 2026-12-04) el script repite la corrida con la
      caché de 2.9 en modo solo caché (una respuesta que falta frena el documento, nunca llama a Gemini):
      `python -m scripts.validar_corrida_comparativas <corrida> [--cache-dir] [--salida] [--documento]`. Cruza
      por renglón con `medicion.json`: `con_diferencia`, `falso_positivo`, `sin_renglon`, y `no_detectados`.
      - Primera medición (2026-12-04, `linea_base/20261203-152010`, 5 min, 0 llamadas a Gemini): 26 ok, 0
        sin caché, ninguno desfasado. Por regla (problemas / con diferencia / falso positivo): cobertura
        8.129.474 / 64 / 8.129.410; duplicados 63 / 25 / 38; esquema 33 / 1 / 0 (32 sin renglón); anclaje
        7.223 / 1.316 / 5.907 (marca 4.883, proveedor 2.138, precio 202); proveedor fuera de lista 1.841 / 638 /
        1.203; escala 197 / 62 / 135; desplazamiento 63 / 9 / 54. El `validacion.json` pesa 2,9 GB por la
        cobertura.
      - Clases de falso positivo para 2.8: (a) saltos de cobertura explotan con claves del parseo que no son
        renglones (Descartables 8.078.958, "falta el 1872 entre 148 y 1873"; IPre 49.202 con "2026"); (b) anclaje
        de la marca "sin marca" que devuelve el modelo; (c) proveedores anónimos "Proveedor N" en anclaje y
        fuera de lista (PEDIDO 2099); (d) precios con espacios internos ("3 .210,00", "5 99,00", Faltas Ocasa).
- [x] 2.3 Test + orquestador: reproceso solo de bloques con problemas, máximo 2 rondas, problema
      incluido en la capa 6.
      - Hecho (detalle y medición en `odd/tasks/comparativas-2-3-reproceso.md`).
      - La segunda extracción reemplaza a la primera solo si baja la cantidad de errores sin agregar
        problemas nuevos; si no, queda la primera. La traza guarda las dos y la decisión.
      - El aviso de la capa 6 pide releer el bloque señalando el problema; nunca pide que los números
        "cierren" (en DocExtract ese pedido produjo resultados coherentes pero equivocados).
      - `PerfilEstructura.confianza` no decide reprocesos: la confianza que declara el modelo no está
        calibrada; deciden los validadores.
      - Medición (b86871b, corrida `linea_base/20261205-131217`, 39 llamadas a Gemini): 39 bloques
        reprocesados en 14 documentos, 77 rondas; 76 "conserva" y 1 "reemplaza" (34-26 bloque 0, 1 -> 0
        errores). Ningún reproceso cambió la cantidad de errores salvo ese. medir: solo cambia 34-26 (689 ->
        693 correctas, -5 inventadas, +1 precio distinto, +1 crítico); total 15978/16210, marcas 97.7%.
        Validadores: cobertura 8/0/8, duplicados 62/22/40, esquema 33/1/0, resto igual. La ronda 2 después de
        un "conserva" repite el pedido de la ronda 1 (misma lectura y mismos problemas): salió del caché en
        la medición, pero en producción es una llamada pagada. 066-2026 MED reprocesa su hoja resumen
        (107 errores de cobertura) aunque la medición la ignore.
- [x] 2.4 Migración: `processing_sessions.formato_documento_id` y `processing_sessions.traza`.
      - `supabase/migrations/0049_processing_sessions_traza.sql` (+ `.down.sql`, guard
        `tests/extraccion/test_migracion_0049_traza.py`): las dos columnas NULL, sin FK (formatos_documento
        es de la etapa 3). Usuario 2026-12-05: la traza va en processing_sessions como dice el design.
        Estado de la BD antes de aplicar (solo lectura): pg_cron no está instalado (el TTL de 0003 nunca
        corrió); schema_migrations registra hasta 0034 (0035-0048 aplicadas a mano); formato_usado_id
        existe en la BD sin migración en el repo. Verificación independiente: pasa con notas; review nativo
        aprobado (review-6fd945250aab64c0, 4 observaciones no bloqueantes). Aplicada a mano por el usuario
        en Supabase (SQL Editor) el 2026-12-05; verificado en la BD: traza jsonb NULL y
        formato_documento_id uuid NULL, sin default (los COMMENT quedaron con un salto de línea del copiado).
- [x] 2.5 Test + cambio: persistir la traza por sesión.
      - Ver `odd/tasks/comparativas-2-5-traza-sesion.md`: la traza del JSON viaja en `ResultadoComparativa` y
        `cerrar_sesion` la escribe en `processing_sessions.traza` en el UPDATE de cierre (solo si existe).
- [x] 2.6 Test + cambio en `presupuestacion/extraccion`: `GET /extracciones/{id}/filas` devuelve
      advertencias por renglón.
      - Ver `odd/tasks/comparativas-2-6-advertencias-filas.md`: `advertencias_por_renglon` (renglón normalizado ->
        problemas de `traza.problemas`, errores y advertencias, también renglones sin fila visible) y
        `advertencias_generales` (sin renglón); vacíos si no hay JSON o traza utilizable, nunca falla.
- [x] 2.7 Frontend: advertencias visibles por renglón en `validar-extraccion`.
      - Ver `odd/tasks/comparativas-2-7-advertencias-pantalla.md`: contadores desplegables en el encabezado de cada
        renglón, panel arriba de la tabla para problemas generales y de renglones sin fila, marca ámbar en la
        paginación; nunca bloquean "Confirmar validación".
- [x] 2.8 Medición. Revisar falsos positivos del anclaje sobre el set de referencia y ajustar (con 2.2c,
      sin llamar a Gemini). La etapa se acepta con 2.0a-2.0c: errores críticos que no suben y ningún
      documento que caiga fuera de su banda de ruido.
      - Ronda 1 (a497d37, detalle en `odd/tasks/comparativas-2-8-falsos-positivos.md`): un problema por salto
        de numeración; claves del parseo > 10 veces la mediana del bloque fuera de cobertura (códigos y años);
        sin anclaje para la marca "sin marca" ni para los "Proveedor N" que genera el extractor (tampoco fuera
        de lista); un precio ancla también tal como está escrito ("3 .210,00").
        Medición (2026-12-04, `linea_base/20261203-152010`, solo caché, `validacion.2-8a.json` 785 KB contra
        2,9 GB), problemas / con diferencia / falso positivo, antes -> después: cobertura 8.129.474/64/8.129.410
        -> 265/41/224; anclaje 7.223/1.316/5.907 -> 79/29/50; fuera de lista 1.841/638/1.203 -> 189/123/66;
        duplicados 63/25/38, esquema 33/1/0, escala 197/62/135 y desplazamiento 63/9/54 sin cambios. Los
        "con diferencia" que se perdieron eran coincidencias de renglón (el cruce es por renglón), no
        detecciones: "sin marca" y "Proveedor N" no señalaban el error de ese renglón.
        Falsos positivos que quedan: cobertura 066-2026 MED 119, Medicamentos JUNIO 32, Descartables 28;
        escala Descartables 31, ANAULA 28; desplazamiento ANAULA 28, PRECIOS LICITACION 05 13; duplicados
        Comparativa (3) 34; fuera de lista solo Faltas Ocasa 66 (nombres reales que el perfil no tiene: 123
        con diferencia).
      - Ronda 2 (293578b; decisiones del usuario 2026-12-04: escala "Aviso informativo, sin reprocesar",
        sacar "misma marca en 3+ proveedores" y "marca igual al nombre de otro proveedor"). Cobertura por
        documento (un renglón que devolvió otro bloque de la misma hoja no falta; mediana del documento; la clave
        "0" nunca cuenta); duplicados no compara la oferta que el post-proceso excluye como `alt`; anclaje no
        revisa ofertas excluidas y el proveedor ancla también contra `perfil.proveedores`; precios partidos en
        celdas con "$" ("$ 2 95,00", Faltas Ocasa); `REGLAS_INFORMATIVAS = {escala_precio}`.
        Medición (2026-12-04, `validacion.2-8b.json`), ronda 1 -> ronda 2: cobertura 265/41/224 -> 141/24/117;
        duplicados 63/25/38 -> 19/16/3; anclaje 79/29/50 -> 47/11/36; desplazamiento 63/9/54 -> 0/0/0 (la
        verificación de pares contiguos no salta en ningún documento); fuera de lista 189/123/66, esquema 33/1/0
        y escala 197/62/135 (informativa) sin cambios. Falsos positivos que quedan: cobertura 066-2026 MED 94
        (el parseo del bloque 2 da claves 1-107 en un documento de 36 renglones) y COMP 93-458-011 15 (el
        patrón de renglón del parser corta en 13), los dos del parser; anclaje 36 repartidos.
        Perdidos con diferencia: duplicados 9 reales (624.26 r15 Del Litoral, CP 30-26 r10, ANAULA r108/248/294,
        nov_26 r2/6/7/22: la segunda oferta que el post-proceso marca `alt` el esperado la cuenta como oferta);
        desplazamiento 9 y anclaje 18 eran coincidencias de renglón.
        Revertido (42b675d, usuario 2026-12-04 "Volver a compararlas, como antes"): duplicados vuelve a comparar
        las ofertas que el post-proceso excluye como `alt`. Medición `validacion.2-8c.json`: duplicados
        63/25/38; el resto igual a la ronda 2 (cobertura 141/24/117, anclaje 47/11/36, fuera de lista
        189/123/66, esquema 33/1/0, escala 197/62/135 informativa, desplazamiento 0/0/0).
        Corrección: de los 9 duplicados "reales" de arriba solo 2 eran desacuerdos de CO-3 (624.26 r15, CP 30-26
        r10); 4 coincidían con el esperado. Parser de columna de renglón (c9df990), CO-3 la marca más barata
        (40b6161) y "UI" sin marca (4d8afd1), odd/tasks/comparativas-parser-columna-co3.md: corrida
        `linea_base/20261205-094028` (COMPARATIVAS_AGENTE=on, 26/26 del caché, 0 llamadas a Gemini: el texto de
        los bloques no cambió). Medición igual a 20261203-152010 medida contra los esperados corregidos en todos
        los documentos (15974/16210 ofertas, 97.7% marcas; ningún documento fuera de la banda 2.0b).
        Validadores (`validacion.json`): cobertura 115/17/98 (COMP 93-458-011 21 -> 0; 066-2026 MED 112 -> 107,
        el bloque 2 sigue dando claves 1-107), duplicados 63/23/40 (624.26 r15 y CP 30-26 r10 ya coinciden con
        el esperado), el resto igual (anclaje 47/11/36, fuera de lista 189/123/66, esquema 33/1/0, escala
        197/62/135 informativa, desplazamiento 0/0/0).
        066-2026 MED: el bloque 2 es la hoja resumen "COMPA KAIROS " (con espacio final; Referencia 1-107,
        datos hasta 36) y los bloques 3-6 hojas auxiliares OP/OP 2/OP 3/Par: el parser está bien. Por decisión
        del usuario (2026-12-05) la hoja se ignora en la medición (`hojas_ignoradas.json`, nombre exacto).
        `validacion.t4.json`: cobertura 8/0/8 (nov_26 3, F-LPR-034-26 2, c10150 2, IPre 1); el resto igual.
      - Cierre y aceptación de la etapa 2 (2026-12-07, detalle en `odd/tasks/comparativas-2-8-falsos-positivos.md`
        L11-L17). Reglas del usuario: base de referencia `20261205-131217` (2.3); los 21 documentos sin banda,
        "Que no suban críticos ni bajen ofertas"; umbrales "Quedan como seguimiento".
        Referencia: `linea_base/20261207-082617`, código actual desde el caché (188 aciertos, 0 llamadas a Gemini):
        15978/16210, marcas 15608, críticos 126, idéntica documento por documento a 131217 (medida v3 de las
        dos). Con banda: Pliego 461, LIC PRIV 12-26 y 624.26 adentro; PEDIDO 2099 464 (mejor que la banda);
        FARMACIA 1007/22 críticos, igual a la muestra del caché `152010` (la otra muestra después de 2.0e,
        `142728`, dio 1020/15): variación del modelo.
        Control: ver 2.0c. Decisión del usuario sobre PEDIDO 1924: "Aceptar como ruido". Etapa 2 aceptada.
        Seguimiento (no bloquean): umbrales de escala de precio y desplazamiento; anclaje por subcadena flojo
        ("elea" ancla dentro de "telea"); banda de FARMACIA posterior a 2.0e (dos muestras, 1007-1020); banda de
        PEDIDO 1924 (2.2d, 45-104 en 3 muestras).
- [x] 2.9 Caché por bloque solo para los scripts de medición (nunca en producción): clave = texto y
      contexto del bloque, versión del prompt base, modelo y config. Si se cambia un criterio o un
      validador, se vuelven a pedir solo los bloques cuya clave cambió (hoy una corrida completa tarda de 40
      min a 2 h). Opción `--sin-cache` para las corridas de 2.0b, porque el caché congela una sola muestra
      del modelo.
      Hecho (1d8e585, detalle en `odd/tasks/comparativas-2-9-cache-bloques.md`). Todo en
      `scripts/linea_base_comparativas.py`; `services/` no cambia: `instalar_cache` reemplaza durante la
      corrida `get_next_client` de `analizador` y `extractor` por un cliente con caché y deja los originales
      al salir. Clave: sha256 de modelo + config + contenido completo de la llamada (prompt base, bloque y
      contexto; en el análisis, prompt + señales + muestra), así que cubre el análisis y cada bloque. Solo se
      guardan respuestas STOP con JSON; escritura atómica. Opciones `--sin-cache` y `--cache-dir` (por defecto
      `<referencia>/cache_modelo/`); `resumen.json` informa aciertos y fallos totales y por documento. Tests con
      cliente falso (26 nuevos); suite extraccion_agente + extraccion + scripts: 1031 passed.
      - Verificación con Gemini (Pliego 461 y 624.26, caché vacío): primera corrida `20261203-150233` 0
        aciertos / 5 llamadas; segunda `20261203-150554` 5 aciertos / 0 llamadas y los dos CSV idénticos byte a
        byte.
      - Límite: un JSON válido que el pipeline rechaza después igual se guarda y se repite al reproducir;
        se borra la entrada o se corre con `--sin-cache`.
      - Con el caché, un cambio de post-proceso o de validador se mide sin Gemini (antes las corridas no
        guardaban la respuesta del modelo).
      - Línea de base de la etapa 2 con el caché lleno (2026-12-03, `linea_base/20261203-152010`, 26 documentos,
        57 min, 149 llamadas guardadas en `ejemplos-comparativas/cache_modelo/`, costo estimado US$ 4-6): ofertas
        15973/16211 (98.5%), marcas 97.7%, inventadas 245, críticos 126 (corridas 120); cortos 98.6%, medios
        96.6%, largos 99.5%. Esperados vigentes: 624.26 sin VTO (1.30) y FARMACIA/34-26 con precio 5% (2.0e).
        Peores: 34-26 689/822 (69 corridas), FARMACIA 1007/1037 (22), Faltas Ocasa 279/313 (17), F-LPR-034-26
        59/64 (5), 066 MED 137/142 (5). Marcas bajas: COMP 93-458-011 79.7%, ANAULA 85.5%, Faltas Ocasa 89.6%,
        066 MED 89.1%.

## Etapa 3a — Captura de correcciones (adelantada, DEC-8)

> Va antes que la etapa 3: sin diferencias guardadas no hay nada de qué aprender, y capturarlas no
> toca la extracción. Las tareas conservan su número de la etapa 4.

- [x] 4.1 Migración: `extraccion_correcciones` con RLS (incluye `clases_error`, design sección 4).
- [x] 4.2 Test + cambio en `presupuestacion/extraccion/service.py`: guardar la diferencia al validar,
      también sin cambios.
- [x] 4.2b Test + clasificación de la diferencia en código, sin IA: precio distinto, proveedor distinto,
      oferta faltante, oferta inventada, columna corrida, marca. Misma identidad renglón + proveedor que
      `medir_comparativas.py`; se guarda en `clases_error`.
      Hecho 2026-12-11 (odd/tasks/comparativas-etapa-3a-correcciones.md): 4.1 c99e26b (migración 0050,
      aplicada y comprobada), 4.2 y 4.2b c500489 + ca1b410; review nativo aprobado sobre 84da430..ca1b410.

## Etapa 3 — Memoria de formatos

- [x] 3.0 Test + analizador: ejes cerrados `clase_documento`, `marca_en` y `hojas` (design 3.2, DEC-9),
      con `otro` donde corresponde; `layout` no cambia y `ubicacion_marca` sigue como descripción libre.
      Los ejes van en la traza (2.5). Medir que la clasificación del set de referencia sea estable entre
      corridas.
      Hecho 2026-12-12 (odd/tasks/comparativas-3-0-ejes.md): dc2e88f (marca_en y hojas en perfil, schema,
      prompt y traza; perfiles viejos cargan otro/una), 475f192 + 1cb0509 (scripts/estabilidad_ejes_comparativas.py:
      solo el análisis, sin cache, N corridas), 8502998 (un ajuste de definiciones). Medición 3 corridas sobre los
      26 documentos de referencia: antes del ajuste 23 estables (t3-20261212.json), después 23 estables
      (t4-20261212.json); los 23 conservan sus valores. clase_documento 26/26 estable (PlanillaPreAdj ya no salta a
      acta_adjudicacion). Pendiente: marca_en sigue inestable en 3 documentos (ANAULA, PEDIDO 2099,
      medicamentos_nov_26: otro contra columna_propia/no_informada) y da otro o columna_propia en varios documentos
      sin marca; columna_propia y celda_del_precio no marcan bien su límite. Revisar antes de usar marca_en para
      recuperar formatos (3.2) y en la medición 3.8.
      Resuelto 2026-12-12 (T6, 2da7bd8; design 3.2, cambio a DEC-9): el código decide si hay marca
      (sin encabezado de marca -> no_informada) y el modelo dónde (su otro/no_informada con encabezado ->
      columna_propia). Medición t6-20261212.json: 26/26 estables, sin otro en marca_en.
- [x] 3.1 Migración: `formatos_documento`, `formato_lecciones`, `formato_ejemplos` con RLS por
      droguería (sin la columna `embedding`). Incluye ejes, ámbito de la lección (`cliente`, `formato`,
      `tipo`), versión, vigencia y `contenido_hash` (design sección 4).
      Hecho 2026-12-13 (odd/tasks/comparativas-3-1-memoria-tablas.md): a8cecd6 (0051 + down + test estático +
      docs/schema), f4735da (correcciones de la revisión: se puede volver a correr, índices de las FK de
      lecciones). RLS solo SELECT para superadmin/admin de la misma droguería; escrituras por service_role.
      Aplicada a mano por el usuario; chequeo de solo lectura OK: 3 tablas con RLS, políticas fdoc_sel/flec_sel/
      fej_sel, CHECK de ejes y tipo_ejes, FK compuestas por droguería (fk_ps_fdoc, fk_ecorr_fdoc, fk_flec_origen
      con SET NULL de la columna; fk_fej_fdoc CASCADE). Pendiente: test contra base del CHECK de tipo_ejes.
- [x] 3.2 Test + `memoria.py`: guardar formato nuevo; recuperar por cliente, por huella y por tipo de
      estructura, con cupos por nivel y solo lecciones `validada` y vigentes (design 3.3).
      Hecho 2026-12-13 (odd/tasks/comparativas-3-2-memoria.md): 3af2e7f (memoria.py: guardar_formato con
      upsert idempotente por huella y perfil sin proveedores; recuperar por cliente, huella y tipo con cupos
      3/3/2 y hasta 2 ejemplos, filtro de droguería en cada consulta), 3ab54a8 (orden determinístico, lecciones
      sin vigente_desde al final, tests del guardado concurrente y con el builder real de postgrest). Antes,
      58d6953 + 329cc95: main.py busca el formato del cliente filtrando por droguería. Decisiones del usuario:
      cupos 3/3/2; el formato nuevo se guarda al validar la extracción (se cablea en 3.3). Pendientes: una
      lección del mismo cliente fuera de las 50 candidatas no se ve; textos libres del perfil pueden nombrar
      un proveedor; guardar_formato devuelve un formato inactivo de la misma huella (3.3).
- [x] 3.3 Test + orquestador: omitir el análisis cuando la huella es conocida.
      Hecho 2026-12-14, reducida por el usuario (odd/tasks/comparativas-3-3-formato-conocido.md): "Analizar
      igual; la huella solo reconoce el formato". 43b134e (el agente busca la memoria después del análisis con
      droguería, cliente_id como pista y cliente Supabase; anota formato_documento_id en la traza y en
      processing_sessions; la traza lleva el perfil sin proveedores), c2c9914 + 04d5422 (al validar,
      presupuestacion inserta el formato si falta, sin pisar ni reactivar un inactivo, y anota formato_id en la
      corrección), 8ebc913 (si la base rechaza el formato se reintenta conservando la traza; un cliente_id que
      no es UUID se descarta como pista). Verify S1-S8 pass; suite 3084 passed. Pendientes: un fallo de la
      búsqueda queda igual que un formato desconocido en la traza (importa para medir en 3.8); el análisis
      no se saltea (queda para después de medir en 3.8).
- [x] 3.4 Test + `prompt_builder.py`: capas 4 y 5; solo lecciones `validada`. La traza guarda id y
      versión de cada lección y ejemplo recuperado.
      Hecho 2026-12-14 (odd/tasks/comparativas-3-4-capas-memoria.md): 5790f17. Capa 4 = lecciones de la
      memoria (cliente, formato, tipo) con nota de precedencia, tope 800 tokens; capa 5 = hasta 2 ejemplos con
      nota de valores sintéticos, tope 1500; entran enteros o no entran. Sin memoria el prompt es idéntico
      byte a byte. Los reprocesos usan las mismas capas. Visión: solo lecciones (decisión del usuario). Traza:
      lecciones {id, version, nivel} y ids de ejemplos, solo los que entraron. Conflictos: precedencia en el
      prompt; registrarlos queda para 4.4b. Pendiente: medir la redacción cuando haya lecciones (etapa 4).
- [x] 3.5 Test de aislamiento: una droguería no recupera formatos ni lecciones de otra.
      Hecho 2026-12-14 (odd/tasks/comparativas-3-5-aislamiento.md), decisión del usuario "Simulado + base
      real": ff13010 (test simulado del nivel formato y ejemplos de otra droguería colgados del formato propio;
      tests `integration` contra el proyecto de pruebas: un admin de A no ve filas de B, no puede escribir, y
      la FK compuesta rechaza una lección o ejemplo de B con formato de A). Hallazgo: anon y authenticated
      tenían todos los privilegios por defecto en las 3 tablas (solo el RLS frenaba las escrituras); migración
      0052 (4ad4e7e, 021985b) los revoca y deja SELECT a authenticated. Aplicada en pruebas: 8/8 integration.
      Pendientes: aplicar 0052 en producción; terceros y marcas tienen la misma exposición (fuera de alcance).
- [x] 3.5b Huella estructural que separe plantillas (tarea nueva antes de 3.6, decisión del usuario "Arreglar la
      huella primero"). Hecho 2026-12-15 (odd/tasks/comparativas-3-5b-huella.md; medición en
      odd/mediciones/huella-comparativas-3-6.md): 67e8e96 (sin encabezados no hay huella: no se busca ni se guarda
      formato; la huella sale de la fila de encabezados real y los PDF de texto de su línea de encabezado),
      798f822 (entran todas las palabras del encabezado, encabezados de dos niveles, nombres parciales de
      proveedor, N°/Nº unificados). Re-medido desde el caché (prompt de f78a2bf, sin Gemini): colisiones 2 → 0
      (F5+F10 una sola plantilla), familias partidas 6 → 4 (F1, F2, F8, F9, con columnas que de verdad difieren),
      3/39 sin huella. Revisión nativa aprobada (review-bf6d11abbd256624). Pendientes para medir en 3.8: palabras
      de encabezado que aparecen en los datos, voto por mayoría entre bloques distintos y líneas de PDF de texto
      sin filtro de proveedor (R3-001..R3-004, sin tests).
- [x] 3.6 Verificar PA-2 y PA-5. Migración: `CREATE EXTENSION vector`, columna `embedding` e índice.
      Hecho 2026-12-15 (odd/tasks/comparativas-3-6-pgvector.md): PA-2 gemini-embedding-2 a 768 (decisión del
      usuario); PA-5 producción tiene `vector` 0.8.0 en el schema `extensions` (consulta del usuario). Migración
      0053 (5669e67, 2a2fc9f, 8304285): `vector` en `extensions` (frena si está en otro schema),
      `embedding extensions.vector(768)` y `embedding_modelo` en formatos_documento (los dos o ninguno, con modelo
      no vacío), índice HNSW por coseno; el down no borra la extensión. Aplicada en pruebas (verificada por
      solo lectura) y en producción (el usuario, 2026-12-15). Para 3.7: el operador `<=>` vive en `extensions` (un RPC con `search_path=''` necesita
      `OPERATOR(extensions.<=>)`); gemini-embedding-2 no usa `task_type` (la tarea va como instrucción en el texto).
- [x] 3.7 Test + `memoria.py`: recuperación por similitud con umbral; vacío por debajo del umbral.
      Hecho 2026-12-16 (odd/tasks/comparativas-3-7-similitud.md): bef2afd + 192f39b (migración 0054
      `buscar_formato_similar`: el formato activo más parecido de la droguería, tipo y modelo, en o sobre el umbral;
      solo `service_role`; búsqueda exacta con un CTE MATERIALIZED porque Supabase rechaza `SET hnsw.iterative_scan`
      en una función sin superusuario), 21147bf (embeddings.py y nivel `similitud` en memoria.recuperar; también sin
      huella), 644a7a7 (embedding y modelo en la traza), 45eecdd (la validación copia el embedding de la traza al
      formato nuevo, sin import cruzado; script de backfill). Decisiones del usuario: umbral provisorio 0,85 a
      calibrar en 3.8; solo cuando la huella no encuentra formato; también sin huella; el embedding viaja en la
      traza. Aplicada en pruebas; tests de integración contra pruebas (umbral inclusivo, filtros, empate por id,
      sin EXECUTE para authenticated, recuperar de punta a punta). Pendientes: aplicar 0054 en producción y correr
      el backfill; calibrar el umbral en 3.8.
      Si la medición 3.8 muestra que la huella y la similitud no alcanzan, evaluar búsqueda híbrida
      (embedding + texto completo con configuración `spanish`, combinadas por posición); no antes.
- [x] 3.7b Test + texto propio del documento para la similitud (decisión del usuario 2026-12-16, tras la 3.8):
      embeber la apertura del primer fragmento + la fila de encabezados (donde difieren emisor y sistema) en vez
      de `describir_perfil`, y volver a medir con `scripts/reconocimiento_formatos_comparativas.py`. Hasta
      entonces la similitud queda apagada (`memoria.SIMILITUD_ACTIVA = False`).
      Hecho 2026-12-16 (odd/tasks/comparativas-3-7b-texto-similitud.md): 2f4f84b (`analizador.texto_de_similitud`:
      apertura del primer fragmento + títulos del encabezado, sin dígitos ni proveedores; `--texto documento` en el
      script). Medición (odd/mediciones/reconocimiento-comparativas-3-8.md, ~US$0,09): separa mucho mejor (distintas
      familias mediana 0,848 contra 0,969), pero en este set recupera 1 de 4 posibles con 0,97 y margen de milésimas.
      Decisión del usuario: "Dejarla apagada; volver con más datos": la similitud sigue apagada y se reevalúa en la
      etapa 4; no se cableó el texto nuevo en el producto.
- [x] 3.8 Medición: procesar dos veces el set y comparar la segunda pasada.
      Hecho 2026-12-16, redefinida por el usuario ("Medir reconocimiento y calibrar el umbral"; sin lecciones
      la segunda pasada de extracción no cambia nada y queda para después de la etapa 4)
      (odd/tasks/comparativas-3-8-reconocimiento.md; reporte odd/mediciones/reconocimiento-comparativas-3-8.md):
      2124fa9 (script + 30 tests; familias en odd/mediciones/familias-comparativas.json). Corrida 15 min,
      ~US$0,57: la huella no cambió entre pasadas y sus aciertos son correctos (2 "errores" son F5/F10); la
      similitud de `describir_perfil` no separa plantillas (distintas familias hasta 0,990, misma familia desde
      0,959; con 0,85 erra 27 de 29). Decisión del usuario: apagar la similitud y rehacer el texto (3.7b).
- [x] 3.9 Vista en `extraccion_ia` sobre `processing_sessions.traza` con los patrones que caen en `otro`
      (misma huella, o mismos valores en los ejes que sí encajaron), por droguería (design 3.9).
      Hecho 2026-12-16 (odd/tasks/comparativas-3-9-vista-otro.md): 475aa7d (migración 0055
      `public.v_formatos_sin_clasificar`, aplicada en test). Vista cruda, una fila por sesión con
      `clase_documento` o `marca_en` en `otro` (un eje NULL no cuenta); trae `huella`, los ejes, `ejes_en_otro`
      y `clave_ejes` (los cuatro ejes sin los que valen `otro` ni los NULL); 3.9b agrupa por una y por otra.
      Solo `service_role` la lee (sin escritura a través de la vista). Test de integración contra test con
      sesiones sembradas. Migración 0056 (d5bf19c): `clave_ejes` NULL en vez de `{}` cuando no queda ningún
      eje (hallazgo del verificador). Reaplicar y downs de 0055/0056 probados en test con
      `supabase/checks/verificar_0055_0056_test.sql`.
- [x] 3.9b Test + aviso `formato_sin_clasificar` en `presupuestacion/notificaciones`: 3 documentos del
      mismo patrón en 90 días, un aviso abierto por patrón con contador, al admin de la droguería y al
      equipo de desarrollo (canal en PA-9: vista de administración, decidido 2026-12-16). No bloquea la extracción.
      Hecho 2026-12-22 (odd/tasks/comparativas-3-9b-aviso-formatos.md): migración 0057 (tabla
      `formatos_sin_clasificar_avisos`, funciones `registrar_aviso_formato` y `sesiones_sin_aviso`, tipo
      `formato_sin_clasificar` en `ck_notif_tipo`; aplicada en test) y detector
      `notificaciones/formatos_sin_clasificar.py`, que corre al validar una extracción (decisión del usuario) con
      try/except. El equipo de desarrollo ve los avisos en la pantalla de superadmin: tarea 3.9c.
- [x] 3.9c Pantalla `/superadmin/formatos-sin-clasificar` (patrón de `/superadmin/empresas`, capacidad de
      superadmin): listado de avisos abiertos de todas las droguerías con contador, huellas y fechas, y acción de
      cerrar el aviso (`estado = 'cerrado'`, `cerrado_at`, `cerrado_por`). Decidido 2026-12-16: "Partir: 3.9b
      backend, 3.9c pantalla (Rec.)".
      Hecho 2026-12-22 (odd/tasks/comparativas-3-9c-pantalla-avisos.md): capacidad
      `formatos_sin_clasificar.gestionar` (solo superadmin); `GET /notificaciones/formatos-sin-clasificar` (avisos
      abiertos de todas las droguerías, del más viejo al más nuevo) y `PATCH
      /notificaciones/formatos-sin-clasificar/{aviso_id}/cerrar` (UPDATE condicionado a `abierto`, 404 si no hay
      aviso abierto con ese id); pantalla con confirmación y link en el sidebar. Cerrar no notifica; el arreglo
      del analizador o el formato nuevo siguen siendo trabajo manual.

## Etapa 4 — Aprendizaje

> 4.1, 4.2 y 4.2b se movieron a la etapa 3a (DEC-8).

- [x] 4.3 Capacidades `formatos.lecciones.ver` y `formatos.lecciones.aprobar` en
      `services/shared/permisos.py` (admin y líder comercial).
      Hecho 2026-12-22: en la matriz, su copia en `tests/shared/test_permisos.py` y las dos listas del frontend
      (`features/auth/capacidades.ts`, `test/capacidades.ts`). Todavía ningún endpoint las usa (4.7). Decisión del
      usuario 2026-12-22: "Superadmin solo ve, no aprueba (Rec.)": `ver` = superadmin, admin y líder comercial;
      `aprobar` = admin y líder comercial. Para la 4.7: la RLS de `formato_lecciones` (0051, `flec_sel`) deja
      leer a admin y superadmin, no a líder comercial; hay que alinearla a `ver` (sumar líder comercial) sin leer
      con el cliente de servicio por fuera del filtro de droguería.
- [ ] 4.4 Test + `aprendizaje.py`: tarea periódica que agrupa correcciones por formato y propone
      lecciones `candidata` con ámbito sugerido. Una clase de error que se repite en tipos distintos se
      reporta como defecto del parser, no como lección (design sección 7).
- [ ] 4.4b Test + prueba antes de aprobar, sobre fragmentos guardados: la lección de cliente o de formato
      corrige el documento que la originó; la de tipo no empeora los documentos de control de ese tipo.
- [ ] 4.5 Test + filtro de instrucciones: rechazar las que contengan precios o nombres de
      proveedores o clientes.
- [ ] 4.6 Test + generación de ejemplos con valores sintéticos a partir de extracciones validadas.
- [ ] 4.7 Endpoints para listar, aprobar y rechazar lecciones.
- [ ] 4.8 Frontend: pantalla de aprobación con el antes y después de la re-ejecución.
- [ ] 4.9 Test + retiro automático de lecciones que empeoran la tasa de corrección. Se retiran
      (`retirada_en`), nunca se borran; un cambio crea una versión nueva.
- [ ] 4.10 Medición final y decisión de dejar `COMPARATIVAS_AGENTE=on` por defecto.

## Cierre

- [ ] 5.1 Actualizar `docs/modulos/extraccion_ia/`, `docs/modulos/extraccion_validacion/`,
      `docs/modulos/comparativas/` y `docs/ia/README.md`.
- [ ] 5.2 Archivar `openspec/changes/parser-router-comparatives-refactor` como reemplazado.
- [ ] 5.3 Quitar el flujo anterior y la variable cuando el agente lleve un período estable.
