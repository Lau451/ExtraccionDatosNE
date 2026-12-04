# Specification: Agente de interpretación de formatos para Comparativas

Palabras clave según RFC 2119. Las decisiones DEC-n están en `proposal.md`.

## Contrato público

- `procesar_comparativa(ruta_archivo, nombre_original, *, session_id, drogueria_id, instrucciones_extra)`
  MUST conservar su firma y seguir devolviendo el `Path` del CSV.
- `POST /procesar` MUST NOT cambiar su contrato HTTP.
- Con `COMPARATIVAS_AGENTE=off` el sistema MUST comportarse como antes de este cambio.

## Extracción

### Requisito: sin pérdida silenciosa

El sistema MUST NOT entregar un resultado incompleto como si fuera completo.

- **Given** una comparativa en la que un bloque no pudo extraerse tras los reintentos
  **When** termina el procesamiento
  **Then** la extracción queda en `partial` y las advertencias identifican los renglones o páginas
  afectados.

- **Given** una respuesta truncada del modelo
  **When** el extractor la detecta
  **Then** divide el bloque de forma recursiva hasta un renglón, y cada parte conserva encabezados
  y lista de proveedores.

### Requisito: resultado completo (DEC-3)

- El extractor MUST guardar todas las ofertas con precio válido, no solo las 3 más baratas.
- El extractor MUST NOT aplicar filtros ni órdenes de carácter comercial. Los criterios de oferta
  válida (sección siguiente) no son un filtro del modelo: los aplica el post-proceso en código y la
  oferta excluida se guarda igual, con su motivo.
- El CSV y lo que recibe `presupuestacion` MUST llevar solo las ofertas incluidas.
- El orden por precio y cualquier límite de cantidad MUST vivir en `presupuestacion`.
- `presupuestacion` MUST entregar a la pantalla de validación y materializar en `ofertas_items`
  solo las 3 ofertas más baratas de cada renglón (PA-1, opción B).
- La pantalla de validación MUST agrupar las filas por renglón y paginar cuando superen
  `MAX_FILAS_EDITABLES`.

- **Given** un renglón con 7 proveedores que cotizan
  **When** se procesa la comparativa
  **Then** el JSON y el CSV de resultado contienen las 7 ofertas, y la pantalla de validación y
  `ofertas_items` contienen solo las 3 más baratas.

- **Given** una comparativa cuyo top 3 por renglón supera `MAX_FILAS_EDITABLES` filas
  **When** el usuario abre la validación
  **Then** las filas se muestran agrupadas por renglón en varias páginas y todas siguen siendo
  editables.

### Requisito: criterios de oferta válida

El modelo extrae; el post-proceso determinístico decide. Cada oferta del JSON de resultado lleva
`incluida` y, si no lo está, `motivo_exclusion`. Los criterios están versionados en código
(`CRITERIOS_OFERTA_V<n>`) y cada extracción registra la versión usada. Son los mismos criterios con
los que se armaron los esperados del set de referencia.

| ID | Criterio | Resultado |
|---|---|---|
| CO-1 | Una celda sin precio, con precio 0 o "no cotiza" | No es oferta |
| CO-2 | Oferta alternativa (ALT) | Excluida (`alt`), salvo que sea la adjudicada en una planilla de preadjudicación o adjudicación |
| CO-3 | Dos o más precios del mismo proveedor en la misma fila, sin rótulo ALT. "EN EL CASO QUE COTICEN DOS MARCAR Y NO SE REFIERA A UNA ALTERNATIVA VA LA MAS BARATA" (usuario, 2026-12-04) | Se incluye la adjudicada si la hay; si no, con dos o más marcas distintas (sin contar `sin marca`, sin distinguir mayúsculas) la más barata; con la misma marca o `sin marca`, el primero. Los demás son `alt` (`CRITERIOS_OFERTA_V5`) |
| CO-4 | Oferta desestimada o rechazada en el documento | Excluida (`desestimada`) |
| CO-5 | El texto propio de la oferta (marca u observación de ese proveedor en ese renglón) dice VTO, VENC, vencimiento, SIN CANJE o SIN DEVOLUCION, con cualquier fecha o sin fecha | Excluida (`vencimiento`) |
| CO-6 | Fecha futura suelta en la observación del proveedor ("31/7/2027.", "v. 7/26", "10/26") o precio marcado con `*` como corto vencimiento | Excluida (`vencimiento`) |
| CO-7 | "+ de 1 año"; una nota a nivel renglón ("1° OFERTA CORTO VTO"); la descripción del comprador; encabezados del documento ("Vencimiento: 29/05/2026" = cierre) | No cuentan para CO-5/CO-6 |
| CO-8 | Si el primer precio de un proveedor se excluye por vencimiento y en la misma fila hay otro precio sin nota | El segundo precio es su oferta |
| CO-9 | Fila de proveedor repetida en un renglón cuyo precio copia el de un renglón vecino | Excluida (`duplicada`) |
| CO-10 | Renglón con cantidad 0 o con nota de "no se compra" | Sus ofertas se incluyen |
| CO-11 | Precio muy lejos del resto del renglón | Se incluye tal cual (puede ser precio por caja); solo genera advertencia de escala |

Normalizaciones del post-proceso (no excluyen, corrigen):

- Precio tal cual el documento, con 2 decimales y redondeo half-up.
- Proveedor con el nombre completo del encabezado.
- Marca solo desde la columna Marca/Laboratorio, o desde Observaciones si no hay columna Marca.
  Si tampoco hay Observaciones, `sin marca`: la marca no se infiere de la descripción del producto.
- Una columna Marca de un bloque de adjudicación (una fila por renglón con el proveedor adjudicado, su
  marca y su precio, al costado de la comparativa) da la marca solo a la oferta del adjudicado en ese
  renglón; las demás ofertas del renglón quedan `sin marca`. El adjudicado se reconoce aunque su nombre
  esté escrito distinto que en el encabezado de su columna.
- Con columna de marca, la marca de la oferta es el contenido de su celda tal como está escrito, con
  los espacios colapsados: sin recortar, sin elegir una palabra ni interpretar (tarea 1.33e, decisión
  del usuario: "Copiar la celda tal cual"). Una celda "CATETER INTRAV TEFLON N 24 JELCO" da esa marca
  completa, no "JELCO". Reemplaza la marca corta de la 0.1c (sin sufijos de empresa, la primera de
  varias, el laboratorio de una descripción, lista de 10 o más laboratorios → `sin marca`).
- Errores de tipeo de marca corregidos contra un mapa versionado (DENVAER → DENVER), solo cuando la
  celda entera es una entrada del mapa; una entrada dentro de una celda más larga no se toca.
- Marca vacía → `sin marca`; nunca un campo vacío.

Un informe de adjudicación (una oferta ganadora por renglón) es una comparativa válida. Los
renglones sin adjudicar no cuentan como faltantes para el validador de cobertura.

- **Given** un renglón donde el proveedor X escribe "Vto 4/27" junto a su precio
  **When** corre el post-proceso
  **Then** el JSON guarda la oferta con `incluida = false` y `motivo_exclusion = vencimiento`, y el
  CSV no la lleva.

- **Given** una oferta con observación "+ de 1 año"
  **When** corre el post-proceso
  **Then** la oferta queda incluida.

- **Given** un documento con columna Marca cuya celda dice "CATETER INTRAV TEFLON N 24 JELCO"
  **When** corre el post-proceso
  **Then** la oferta lleva la marca "CATETER INTRAV TEFLON N 24 JELCO".

- **Given** un documento sin columna Marca ni Observaciones
  **When** corre el post-proceso
  **Then** todas las ofertas llevan `sin marca`.

### Requisito: análisis de estructura

- Antes de extraer, el sistema MUST producir un `PerfilEstructura` del documento.
- Si la huella estructural coincide con un formato conocido y activo, el sistema SHOULD reutilizar
  su perfil sin llamar al modelo.
- El corte en bloques MUST usar el patrón de renglón del perfil y MUST NOT separar un renglón de
  sus proveedores.

- El parseo de Excel MUST leer todas las hojas, incluidas las filas y columnas ocultas.

- **Given** una comparativa con renglones identificados como "R1", "R2"
  **When** se divide en bloques
  **Then** cada bloque empieza en un renglón completo y ningún renglón queda repartido.

## Prompt dinámico

- El prompt MUST componerse en este orden: reglas base, estructura del documento, instrucciones del
  cliente, lecciones validadas, ejemplos, avisos.
- Las reglas base MUST NOT modificarse en tiempo de ejecución.
- Solo lecciones en estado `validada` MAY inyectarse.
- Cada extracción MUST registrar la versión del prompt base y los ids de formato y lecciones usados.

- **Given** un formato con una lección `candidata` y otra `validada`
  **When** se construye el prompt
  **Then** solo aparece la `validada`.

- **Given** una lección que contradice una regla base
  **When** se construye el prompt
  **Then** prevalece la regla base y el conflicto queda registrado en la traza.

## Validación del resultado

- El sistema MUST validar en código, sin IA: cobertura de renglones, duplicados, esquema, anclaje al
  texto fuente, proveedores fuera de lista, escala de precio y desplazamiento.
- Cada problema MUST identificar bloque y renglón.

- **Given** un precio que no aparece en el texto fuente de su bloque
  **When** corre el validador de anclaje
  **Then** se registra una advertencia para ese renglón y proveedor.

- **Given** un documento con renglones 1 a 40 y un resultado sin el 17
  **When** corre el validador de cobertura
  **Then** se registra un error que nombra el renglón 17 y su bloque.

## Reproceso

- El sistema MUST reprocesar solo los bloques con problemas.
- El sistema MUST NOT superar 2 rondas de reproceso por bloque.
- El reproceso MUST incluir en el prompt el problema detectado.

- **Given** una comparativa de 10 bloques con un error de cobertura en el bloque 4
  **When** se dispara el reproceso
  **Then** solo se vuelve a llamar al modelo para el bloque 4.

## Memoria de formatos

- Todas las tablas de memoria MUST llevar `drogueria_id` y RLS por droguería (DEC-1).
- La recuperación MUST seguir este orden: formato del cliente, huella exacta, similitud.
- Una recuperación por similitud por debajo del umbral MUST devolver vacío.
- Los ejemplos guardados MUST NOT contener precios, marcas ni proveedores reales.
- Las correcciones crudas MUST NOT inyectarse en ningún prompt de extracción.

- **Given** dos droguerías con el mismo formato de comparativa
  **When** una de ellas aprueba una lección
  **Then** la otra no la recibe.

- **Given** un cliente con `cliente_formato_documentos` activo
  **When** se procesa su comparativa
  **Then** sus instrucciones se incluyen en el prompt, como hoy.

## Aprendizaje

- Al validar una comparativa, el sistema MUST guardar la diferencia entre las filas extraídas y las
  confirmadas, también cuando no hay cambios.
- Una lección MUST nacer en estado `candidata`.
- Solo un usuario con la capacidad `formatos.lecciones.aprobar` MAY pasarla a `validada` (DEC-2).
- El sistema MUST NOT crear conocimiento a partir de extracciones no validadas (DEC-6).
- Una instrucción que contenga valores con forma de precio o nombres de proveedores o clientes MUST
  rechazarse antes de guardarse.

- **Given** una extracción validada con correcciones en la columna marca
  **When** corre el proceso de aprendizaje
  **Then** se crea una lección `candidata` asociada al formato, y no se usa en ningún prompt hasta
  su aprobación.

- **Given** una extracción que nadie validó
  **When** corre el proceso de aprendizaje
  **Then** no se genera ninguna lección ni ejemplo a partir de ella.

## Impacto en el flujo de datos

| Tramo | Antes | Después |
|---|---|---|
| Parseo | Un string de Markdown | Bloques con procedencia (páginas, hoja, rango de renglones) |
| Extracción | Prompt genérico por chunk | Prompt por capas por bloque |
| Resultado | CSV con top 3 | JSON completo con advertencias y ofertas excluidas con su motivo, más CSV con todas las ofertas incluidas |
| Estado | `completed` aunque falten datos | `partial` con advertencias cuando falta algo |
| Validación | Filas corregidas se materializan | Además se guarda la diferencia |
| Validación (pantalla) | Top 3 que dejó el extractor | Top 3 calculado por `presupuestacion`, agrupado por renglón y paginado |
| Materialización | Recibe 3 ofertas por renglón | Calcula posiciones sobre todas y materializa el top 3 |

## Archivos

| Archivo | Estado |
|---|---|
| `services/extraccion/comparativas_agente/*` | Nuevo |
| `services/extraccion/robot_comparativas.py` | Modificado: fachada |
| `services/extraccion/parsers.py` | Modificado: bloques con procedencia y correcciones de parseo |
| `services/extraccion/persistent_output.py` | Modificado: guarda `resultado_path` |
| `services/presupuestacion/extraccion/{service,repository,models,router}.py` | Modificado: advertencias y diferencia al validar |
| `services/shared/permisos.py` | Modificado: capacidades de lecciones |
| `frontend/src/features/validar-extraccion/` | Modificado: top 3 agrupado por renglón, paginación y advertencias |
| `frontend/src/features/formatos-lecciones/` | Nuevo: aprobación de lecciones |
| `supabase/migrations/00NN_*.sql` + `.down.sql` | Nuevo: tablas y columnas de la sección 4 de design.md |
| `docs/schema/extractor_final.sql`, `docs/schema/rls_final.sql` | Modificado |
| `docs/modulos/extraccion_ia/`, `docs/ia/README.md` | Modificado |
| `scripts/medir_comparativas.py` | Nuevo |
