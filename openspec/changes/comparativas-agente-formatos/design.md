# Design: Agente de interpretación de formatos para Comparativas

## 1. Vista general

```mermaid
sequenceDiagram
    participant M as main.py (/procesar)
    participant O as orquestador
    participant P as parsers.py
    participant A as analizador
    participant ME as memoria (Supabase)
    participant PB as prompt_builder
    participant E as extractor (Gemini)
    participant V as validadores

    M->>O: procesar_comparativa(ruta, nombre, session_id, drogueria_id, cliente_id)
    O->>P: parse_document -> bloques con procedencia
    O->>A: analizar(muestra) -> PerfilEstructura
    O->>ME: recuperar(cliente_id, huella, embedding)
    ME-->>O: formato + lecciones validadas + ejemplos
    loop por bloque
        O->>PB: construir(base, perfil, lecciones, ejemplos, avisos)
        O->>E: extraer(bloque, prompt)
        O->>V: validar(resultado, texto fuente del bloque)
        alt hay problemas y quedan rondas
            O->>PB: construir(... + problema detectado)
            O->>E: extraer(bloque) (solo ese bloque)
        end
    end
    O->>ME: registrar traza (formato, lecciones, capas, problemas)
    O-->>M: resultado completo + advertencias + estado (completed | partial)
```

El aprendizaje corre aparte, después de la validación humana (sección 7).

## 2. Ubicación y límites

```
services/extraccion/comparativas_agente/
    __init__.py        # expone solo ejecutar(...)
    modelos.py         # PerfilEstructura, Bloque, ResultadoBloque, Problema, Traza (pydantic)
    analizador.py
    memoria.py
    prompt_builder.py
    extractor.py
    validadores.py
    postproceso.py     # criterios de oferta válida y normalizaciones (CRITERIOS_OFERTA_V<n>)
    orquestador.py
    aprendizaje.py
```

- `robot_comparativas.procesar_comparativa(...)` conserva su firma y delega en
  `comparativas_agente.ejecutar(...)`. `main.py` no cambia de contrato.
- El paquete pertenece a la capacidad `extraccion_ia` del mapa de módulos
  (`docs/arquitectura/mapa-modulos.md`). Puede leer tablas de negocio; negocio no lo importa.
- La captura de correcciones vive en `services/presupuestacion/extraccion/`, dueño de la
  validación. El agente solo lee `extraccion_correcciones`.
- Los dos servicios siguen comunicándose por la base, como hoy. No se agrega un endpoint entre
  ellos.
- Se agrega `tests/extraccion_agente/test_dependencias.py` (con `ast`, igual que
  `tests/pcp/test_dependencias.py`): el paquete no importa `services.presupuestacion`.

## 3. Componentes

### 3.1 Bloques con procedencia

Hoy `parse_document` devuelve un solo string. El agente necesita saber de dónde sale cada dato
para reprocesar solo lo que falló.

```python
class Bloque(BaseModel):
    indice: int
    paginas: tuple[int, int] | None   # PDF
    hoja: str | None                  # Excel / ODS
    renglon_desde: str | None
    renglon_hasta: str | None
    texto: str                        # markdown del bloque
    contexto: str                     # encabezados y lista de proveedores, repetidos en cada bloque
```

Reglas de corte:

- El corte usa el `patron_renglon` del perfil (sección 3.2), no "primera celda numérica".
- Nunca se corta un renglón entre sus proveedores.
- El tamaño se fija por salida esperada (renglones × proveedores que cotizan), no por caracteres de
  entrada.
- `contexto` va en todos los bloques, incluidas las mitades de un bloque dividido.

### 3.2 Analizador de estructura

Una llamada a Gemini con `response_schema`, sobre una muestra (primeras páginas u hoja, más una
página del medio y la última), junto con señales que ya da el parser (cantidad de columnas por
tabla, encabezados repetidos, páginas sin tabla).

```python
class PerfilEstructura(BaseModel):
    layout: Literal["proveedores_en_columnas", "proveedores_en_filas", "bloque_por_proveedor", "mixto"]
    patron_renglon: str               # regex o descripción: "^\d+$", "^R\d+", "Renglón N"
    columnas: dict[str, str]          # rol -> cómo reconocerla: renglon, descripcion, cantidad, precio_unitario, precio_total, marca
    ubicacion_marca: str              # "columna propia", "segunda línea de la descripción", "entre paréntesis"
    ubicacion_proveedor: str          # "encabezado de columna", "título sobre la tabla", "primera celda de la fila"
    proveedores: list[str]            # lista global, nombres tal como aparecen
    no_cotiza: list[str]              # textos que significan "no cotiza"
    encabezados_repetidos: bool
    tablas_partidas_entre_paginas: bool
    numeracion_reinicia_por_seccion: bool
    ambiguedades: list[str]
    confianza: float
```

Huella estructural: hash de los encabezados normalizados (minúsculas, sin acentos, sin números,
ordenados) más `layout`. Sirve para reconocer un formato ya visto sin llamar al modelo.

Si la huella coincide con un formato conocido con buena tasa de acierto, se usa el perfil guardado
y se omite la llamada de análisis.

**Ejes de estructura (catálogo cerrado, DEC-9; resuelve el nivel 2 de PA-8).** Además del perfil, el
analizador clasifica el documento en unos pocos ejes con valores fijos. Gemini solo elige de la lista
(enum en `response_schema`); no inventa categorías.

| Eje | Valores | Hoy |
|---|---|---|
| `layout` | `proveedores_en_columnas`, `proveedores_en_filas`, `bloque_por_proveedor`, `mixto` | Ya existe (`modelos.py`, `Layout`) |
| `clase_documento` | `comparativa`, `acta_adjudicacion`, `listado_pedido`, `otro` | Nuevo (ejemplo: F-LPR-034-26 es un acta) |
| `marca_en` | `columna_propia`, `celda_del_precio`, `fila_aparte`, `no_informada`, `otro` | Nuevo; `ubicacion_marca` sigue como descripción libre para la capa 2 |
| `hojas` | `una`, `varias_una_valida`, `varias_validas` | Nuevo (ejemplo: c10150_sept tiene los precios en la segunda hoja) |

- La combinación de ejes es el **tipo de estructura** del documento. Las lecciones de ámbito `tipo`
  cuelgan de esa combinación (sección 3.3) y cada tipo tiene sus documentos de control.
- Un documento que no encaja en un eje queda en `otro` y se procesa igual, con su huella y las
  instrucciones del cliente. `otro` nunca crea un valor nuevo: agregar un valor es un cambio de código
  con sus documentos de control, decidido por una persona a partir del aviso de la sección 3.9.
- Los ejes van en la traza de cada sesión (tarea 2.5) y en `formatos_documento`.
- **Cambio a DEC-9 para `marca_en` (usuario, 2026-12-12, tarea 3.0 T6):** si hay marca lo decide el
  código, no el modelo. Sin encabezado de columna de marca (`SenalesParser.columna_de_marca`, la misma
  regla con la que el post-proceso conserva o descarta la marca, decisión 1.16) el eje es `no_informada`.
  Con encabezado, el modelo elige dónde: se respetan `columna_propia`, `celda_del_precio` y `fila_aparte`,
  y su `otro` o `no_informada` pasa a `columna_propia` (`analizador.fijar_marca_en`). Motivo: el modelo
  contestaba dónde está escrita la marca en el texto (por ejemplo dentro de la descripción, `otro`) y el
  pipeline descarta esa marca; además un `otro` apagaba la recuperación de lecciones de tipo. En la
  medición de la 3.0, `marca_en` fue el único eje inestable entre corridas.

### 3.3 Memoria

Toda la memoria es de una droguería (DEC-1, reconfirmada el 2026-11-30): cada fila lleva
`drogueria_id NOT NULL` y RLS. Dentro de la droguería, lo aprendido con un cliente se usa con otros
clientes que tengan la misma plantilla o el mismo tipo de estructura.

Recuperación en cascada, de más específico a más general:

1. **Formato del cliente**: `cliente_formato_documentos` por `cliente_id` + `doc_type` (lo que hoy
   hace `main.py:_buscar_formato`).
2. **Huella exacta**: `formatos_documento.huella` dentro de la droguería. El cliente es solo una pista
   de prioridad, no un filtro: un cliente cambia de planilla y varios clientes comparten la misma.
3. **Tipo de estructura**: lecciones de ámbito `tipo` cuya combinación de ejes (sección 3.2)
   coincide con la del documento. Un eje en `otro` no recupera lecciones de tipo.
4. **Similitud** (tarea 3.7): pgvector sobre el embedding de la descripción del perfil (`describir_perfil`,
   gemini-embedding-2 a 768 con el prefijo `task: sentence similarity | query: `), con umbral mínimo
   (`UMBRAL_SIMILITUD` 0,85 en `memoria.py`). **Apagada desde la 3.8** (`SIMILITUD_ACTIVA = False`): el texto de
   `describir_perfil` no separa plantillas (odd/mediciones/reconocimiento-comparativas-3-8.md); la 3.7b embebe
   texto del propio documento y vuelve a medir. Corre solo cuando la huella no
   encuentra un formato activo, también sin huella; trae las lecciones de formato del formato más parecido en el
   nivel `similitud` (cupo 3, entre formato y tipo) y sus ejemplos. Si no supera el umbral, no se recupera nada.
   El formato parecido no es el del documento: `formato_documento_id` queda vacío y la traza lo anota aparte
   (`formato_similar`). La búsqueda es la función `buscar_formato_similar` (migración 0054, solo `service_role`,
   búsqueda exacta entre los formatos de la droguería). El embedding calculado viaja en la traza y la validación
   lo copia al formato nuevo; `scripts/embeber_formatos_comparativas.py` completa los que no lo tienen.

Reglas de selección:

- Filtros duros en todos los niveles: droguería (RLS), `doc_type`, estado `validada` y vigente
  (`retirada_en IS NULL`).
- Cupos por nivel (lecciones de cliente, de formato y de tipo) y hasta 2 ejemplos. Es mejor no traer
  nada que traer ruido.
- Orden dentro de cada nivel, determinístico: coincide el cliente, `usos_sin_correccion`, recencia.
- Si una lección más específica contradice a una más general, gana la más específica; la regla base
  (capa 1) gana siempre.

Devuelve: el formato, sus lecciones en estado `validada` y hasta 2 ejemplos. La traza guarda el id y
la versión de cada lección y ejemplo recuperado.

### 3.4 Constructor de prompt

Capas en orden fijo, cada una con tope de tokens:

| # | Capa | Origen | Puede faltar |
|---|---|---|---|
| 1 | Reglas base | Constante versionada en código (`PROMPT_BASE_V<n>`) | No |
| 2 | Estructura de este documento | Generada desde `PerfilEstructura` con plantillas | No |
| 3 | Instrucciones del cliente | `cliente_formato_documentos.instrucciones_prompt` | Sí |
| 4 | Lecciones validadas | `formato_lecciones` | Sí |
| 5 | Ejemplos | `formato_ejemplos` | Sí |
| 6 | Avisos | `PerfilEstructura.ambiguedades` y, en reprocesos, el problema detectado | Sí |

- La capa 1 no se modifica nunca en tiempo de ejecución. Las demás agregan, no reemplazan.
- Si una lección contradice una regla base, gana la regla base y el conflicto se registra.
- La salida del modelo cambia respecto de hoy para achicar tokens: proveedores por índice, solo los
  que cotizan, `response_schema` y `temperature=0`.

```json
{"renglones": [{"renglon": "12", "ofertas": [{"p": 0, "precio": "12.50", "marca": "ELEA", "nota": "Vto 4/27", "alt": false, "desestimada": false}]}]}
```

- `marca` es el texto crudo de la celda, la celda entera (tarea 1.33e, decisión del usuario: "Copiar
  la celda tal cual": el modelo no saca una marca de ella), y `nota` el texto propio de esa oferta (observación del
  proveedor en ese renglón), sin interpretar. `alt` y `desestimada` solo reflejan lo que dice el
  documento. El modelo no excluye ni normaliza: eso es del post-proceso (sección 3.7).

### 3.5 Extractor

- Envuelve `_llamar_gemini_json` (reintentos y rotación de claves ya existentes).
- Ante truncamiento divide el bloque de forma recursiva hasta 1 renglón. Las dos mitades conservan
  `contexto`.
- Un bloque que no se pudo extraer no se reemplaza por vacío: queda como `Problema(tipo="bloque_sin_extraer")`.

### 3.6 Validadores (código, sin IA)

| Validador | Detecta | Severidad inicial |
|---|---|---|
| Cobertura | Renglones del parseo que faltan en el resultado; saltos en la numeración | Error |
| Duplicados | Mismo renglón + proveedor más de una vez con valores distintos | Error |
| Anclaje | Precio, marca o proveedor que no aparece en el texto fuente del bloque (comparando valores normalizados) | Advertencia |
| Proveedor fuera de lista | Proveedor que no está en `PerfilEstructura.proveedores` | Advertencia |
| Escala de precio | Precio muy por encima o por debajo de la mediana del renglón (posible total en vez de unitario) | Advertencia |
| Desplazamiento | Mismo precio en proveedores contiguos en muchos renglones; marca igual al nombre de un proveedor | Advertencia |
| Esquema | Precio no numérico, renglón vacío | Error |

Cada problema lleva `bloque`, `renglon`, `tipo` y `detalle`.

- Cada regla es una función pura que devuelve `pass`, `fail` o `skip`. Sin los datos que necesita, da
  `skip`, no `fail`, para no llenar de falsos positivos los formatos que no traen ese dato.
- Cobertura también al revés: un renglón del resultado que no está en el bloque parseado es error.
- Los precios se normalizan con formato argentino (`1.234,56`) antes de anclar.
- Validador aritmético (`cantidad × unitario ≈ total`): pendiente de evidencia (tarea 2.2b). Si se adopta,
  la tolerancia crece con la cantidad de términos, no con el monto.

### 3.7 Post-proceso determinístico

Corre después de unir los bloques y antes de los validadores de escala y desplazamiento. Es código
puro, sin IA, y aplica los criterios CO-1 a CO-11 y las normalizaciones de la spec.

- Entrada: ofertas crudas del modelo (`marca`, `nota`, `alt`, `desestimada`), el `PerfilEstructura`
  (textos de "no cotiza") y la señal del parser `columna_de_marca`: hay una celda de encabezado
  Marca, Laboratorio u Observaciones en las tablas del documento. Esa señal es la única que decide la
  marca (decisión 1.16, estricta; tarea 1.29): sin ella todas las ofertas van `sin marca`, y los roles
  de `perfil.columnas` (texto libre del modelo) no cuentan. Una marca dentro de la descripción no cuenta.
- Salida: cada oferta con `incluida`, `motivo_exclusion` (`alt`, `desestimada`, `vencimiento`,
  `duplicada`) y la marca normalizada: la celda con los espacios colapsados, el mapa de tipeos solo si
  la celda entera es una entrada, `sin marca` si está vacía (tarea 1.33e). Las excluidas quedan en el
  JSON para revisarlas.
- Los criterios viven en `CRITERIOS_OFERTA_V<n>` y el mapa de errores de tipeo de marca en un
  archivo versionado en el repo. La traza registra ambas versiones.
- Cambiar un criterio no exige volver a extraer: se re-aplica el post-proceso sobre el JSON
  (`reaplicar_postproceso`). La decisión de marca se guarda en `traza.columna_de_marca` y se usa al
  re-aplicar; un resultado guardado antes de la 1.29 no la tiene y se toma la que muestran sus marcas
  guardadas (alguna distinta de `sin marca`), así re-aplicar no las cambia.

### 3.8 Orquestador y reproceso

- Reprocesa solo los bloques con problemas, agregando el problema a la capa 6.
- Máximo 2 rondas por bloque.
- Una reextracción reemplaza a la anterior solo si baja la cantidad de errores sin agregar problemas
  nuevos; si no, queda la anterior. La traza guarda las dos y la decisión.
- El aviso pide releer el bloque; nunca pide que los números "cierren". `PerfilEstructura.confianza` no
  decide reprocesos.
- Si quedan errores, la extracción termina en `partial` (estado que ya existe en
  `extraction_results` y es validable) con las advertencias adjuntas.
- Si no quedó ningún renglón, falla como hoy (`failed`).
- Unión entre bloques: proveedores normalizados contra la lista global del perfil; clave de renglón
  normalizada (`"1"`, `1` y `1.0` son el mismo); con `numeracion_reinicia_por_seccion`, la clave
  incluye la sección.

### 3.9 Aviso de formatos sin clasificar (DEC-10)

Si un mismo patrón cae en `otro` varias veces, alguien tiene que enterarse; si no, los `otro` se
acumulan sin que nadie decida si hace falta un valor nuevo en un eje.

- **Patrón**: dos sesiones de la misma droguería son el mismo patrón si tienen la misma huella, o los
  mismos valores en los ejes que sí encajaron.
- **Regla**: 3 documentos del mismo patrón con algún eje en `otro` en 90 días, dentro de la droguería.
  Valores iniciales, a ajustar con datos reales.
- **Un aviso por patrón**, no por documento: si siguen llegando documentos, se actualiza el contador
  del aviso abierto.
- **Destinatarios**: el admin de la droguería, por el módulo de notificaciones existente
  (`services/presupuestacion/notificaciones/`, tipo nuevo `formato_sin_clasificar`), y el equipo de
  desarrollo, que decide si se agrega un valor (canal en PA-9: una vista de administración).
- **Dónde corre**: `extraccion_ia` expone una vista sobre `processing_sessions.traza`; la detección y
  la notificación corren en `presupuestacion`, dueño de las notificaciones. Respeta la regla de
  dependencias de la sección 2.
- **Vista** (`public.v_formatos_sin_clasificar`, migración 0055): cruda, una fila por sesión con
  `clase_documento` o `marca_en` en `otro` (un eje NULL no cuenta, así que las trazas anteriores a
  2.5/3.0 quedan afuera). Columnas: `session_id`, `drogueria_id`, `created_at`, `doc_type`, `doc_name`,
  `huella`, `layout` (de `traza.perfil`), los tres ejes, `ejes_en_otro` (en orden fijo), `clave_ejes`
  (los cuatro ejes sin los que valen `otro` ni los NULL; NULL si no queda ninguno, migración 0056, para no
  agrupar sesiones sin relación por una clave vacía) y `formato_documento_id`. La regla (90 días,
  3 documentos) vive en el detector de 3.9b, que agrupa por `huella` y por `clave_ejes` y une los
  avisos; se ajusta sin migración. Solo la lee `service_role`, filtrando por droguería.
- El aviso no bloquea la extracción. La confianza que declara el modelo no dispara avisos: no está
  calibrada (sección 3.8).
- **Avisos** (`formatos_sin_clasificar_avisos`, migración 0057): un aviso abierto por patrón con sus huellas,
  claves de ejes, sesiones y contador (sesiones distintas absorbidas, acumulativo: los 90 días solo gatillan la
  apertura). El detector corre en `presupuestacion` al validar una extracción, con try/except: lee las sesiones
  que todavía no están en ningún aviso (`sesiones_sin_aviso`), las agrupa por huella o `clave_ejes` y las
  registra con `registrar_aviso_formato` (lock por droguería; si un patrón une dos avisos abiertos, el más viejo
  absorbe al otro, que queda `fusionado`). Cada admin activo recibe una sola notificación por aviso, con un turno
  de entrega de 10 minutos (`notificando_desde`) y reintento en la validación siguiente si falla. Un aviso
  `cerrado` (pantalla de superadmin, 3.9c) no absorbe más sesiones: el mismo patrón abre uno nuevo.
- Al revisar el aviso: si era un tipo existente mal clasificado, se corrige el analizador con un test;
  si es un formato nuevo, se agrega el valor al eje con sus documentos de control.

## 4. Datos

Todas las tablas llevan `drogueria_id NOT NULL`, RLS por droguería y `.down.sql` (DEC-1). No hay
filas compartidas entre droguerías.

```sql
-- Dueño: extraccion_ia
CREATE TABLE formatos_documento (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    drogueria_id       UUID NOT NULL REFERENCES droguerias (id),
    doc_type           TEXT NOT NULL,              -- 'comparativa' (deja lugar a otros tipos)
    nombre             TEXT NOT NULL,
    huella             TEXT NOT NULL,
    clase_documento    TEXT NOT NULL,              -- ejes de la sección 3.2 (layout va en perfil)
    marca_en           TEXT NOT NULL,
    hojas              TEXT NOT NULL,
    perfil             JSONB NOT NULL,             -- PerfilEstructura sin la lista de proveedores
    descripcion        TEXT NOT NULL,              -- texto que se embebe
    embedding          vector(768) NULL,           -- 0053 (tarea 3.6): gemini-embedding-2 a 768 (PA-2)
    embedding_modelo   TEXT NULL,                  -- cambiar de modelo obliga a re-embeber todo
    usos               INTEGER NOT NULL DEFAULT 0,
    validadas_sin_cambios INTEGER NOT NULL DEFAULT 0,
    activo             BOOLEAN NOT NULL DEFAULT TRUE,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (drogueria_id, doc_type, huella)
);

CREATE TABLE formato_lecciones (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    drogueria_id       UUID NOT NULL REFERENCES droguerias (id),
    ambito             TEXT NOT NULL CHECK (ambito IN ('cliente', 'formato', 'tipo')),
    cliente_id         UUID NULL REFERENCES clientes (id),            -- ámbito cliente
    formato_id         UUID NULL REFERENCES formatos_documento (id),  -- ámbito formato
    tipo_ejes          JSONB NULL,                 -- ámbito tipo: {layout, clase_documento, marca_en, hojas}
    instruccion        TEXT NOT NULL,              -- lo que se inyecta al prompt
    problema           TEXT NOT NULL,              -- qué error resuelve
    clase_error        TEXT NULL,                  -- clase del diff que la originó (tarea 4.2b)
    contenido_hash     TEXT NOT NULL,              -- instrucción normalizada; evita duplicados
    version            INTEGER NOT NULL DEFAULT 1,
    reemplaza_a        UUID NULL REFERENCES formato_lecciones (id),
    estado             TEXT NOT NULL DEFAULT 'candidata'
                       CHECK (estado IN ('candidata', 'validada', 'rechazada', 'retirada')),
    origen_correccion_id UUID NULL,
    aprobada_por       UUID NULL,
    aprobada_at        TIMESTAMPTZ NULL,
    vigente_desde      TIMESTAMPTZ NULL,           -- al aprobarse
    retirada_en        TIMESTAMPTZ NULL,           -- se retira, nunca se borra
    usos               INTEGER NOT NULL DEFAULT 0,
    usos_sin_correccion INTEGER NOT NULL DEFAULT 0,
    usos_con_correccion INTEGER NOT NULL DEFAULT 0,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK ((ambito = 'cliente' AND cliente_id IS NOT NULL)
        OR (ambito = 'formato' AND formato_id IS NOT NULL)
        OR (ambito = 'tipo' AND tipo_ejes IS NOT NULL)),
    UNIQUE (drogueria_id, ambito, contenido_hash, version)
);

CREATE TABLE formato_ejemplos (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    drogueria_id       UUID NOT NULL REFERENCES droguerias (id),
    formato_id         UUID NOT NULL REFERENCES formatos_documento (id) ON DELETE CASCADE,
    fragmento_entrada  TEXT NOT NULL,              -- con valores sintéticos
    salida_esperada    JSONB NOT NULL,             -- con valores sintéticos
    version_reglas     TEXT NOT NULL,              -- PROMPT_BASE y CRITERIOS_OFERTA con que se validó
    aprobado_por       UUID NULL,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Dueño: presupuestacion/extraccion (validación)
CREATE TABLE extraccion_correcciones (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    drogueria_id       UUID NOT NULL REFERENCES droguerias (id),
    extraction_id      UUID NOT NULL REFERENCES extraction_results (id) ON DELETE CASCADE,
    formato_id         UUID NULL,
    filas_agregadas    JSONB NOT NULL DEFAULT '[]',
    filas_eliminadas   JSONB NOT NULL DEFAULT '[]',
    filas_modificadas  JSONB NOT NULL DEFAULT '[]', -- [{clave, campo, antes, despues}]
    clases_error       TEXT[] NOT NULL DEFAULT '{}', -- calculadas del diff, sin IA (tarea 4.2b)
    sin_cambios        BOOLEAN NOT NULL,
    procesada          BOOLEAN NOT NULL DEFAULT FALSE,
    validado_por       UUID NOT NULL,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

Columnas nuevas en `processing_sessions` (ya tiene `formato_usado_id`, que apunta a
`cliente_formato_documentos`):

- `formato_documento_id UUID NULL`
- `traza JSONB NULL`: versión del prompt base, capas usadas, ejes de estructura, ids y versiones de
  lecciones y ejemplos recuperados, problemas por bloque, rondas de reproceso, y las páginas donde el
  parser perdió precios (`precios_perdidos`: página -> cantidad, tarea 1.33a).

Resultado completo: nueva columna `extraction_results.resultado_path TEXT NULL`, que apunta a un
JSON en disco junto al CSV, con todas las ofertas y las advertencias.

### Separación entre estructura y datos sensibles

| Dato | Dónde vive | Llega a un prompt |
|---|---|---|
| Perfil de estructura, lecciones | `formatos_documento`, `formato_lecciones` | Sí |
| Ejemplos | `formato_ejemplos`, con precios, marcas y proveedores reemplazados por valores sintéticos | Sí |
| Lista de proveedores del documento | Solo en memoria durante la extracción y en la traza de esa sesión | Solo en el prompt de ese mismo documento |
| Correcciones crudas (precios reales) | `extraccion_correcciones` | No. Solo las lee el proceso de aprendizaje, que devuelve una instrucción estructural |

## 5. Top 3 fuera del extractor (DEC-3)

- El extractor guarda todas las ofertas con precio válido en el JSON de resultado.
- Durante la transición el CSV se sigue escribiendo, pero con todas las ofertas ordenadas por
  renglón y precio, no solo 3.
- `_materializar_comparativa` ya calcula posiciones por precio (`_computar_posiciones`,
  `presupuestacion/extraccion/service.py:1228`), así que el orden comercial queda donde corresponde.
- Cuántas ofertas se muestran o se usan es decisión de `presupuestacion`, no del extractor.
- Decisión (PA-1, opción B): `presupuestacion` corta en las 3 más baratas por renglón al armar
  `GET /extracciones/{id}/filas` y al materializar en `ofertas_items`. La pantalla agrupa por
  renglón y pagina cuando el top 3 supera `MAX_FILAS_EDITABLES`.
- El resultado completo (JSON) queda disponible para validadores, medición y aprendizaje. La
  diferencia de la sección 6 se calcula sobre las filas mostradas (top 3).

## 6. Cambios en validación (`presupuestacion/extraccion`)

- `GET /extracciones/{id}/filas`: suma `advertencias` por renglón, leídas del JSON de resultado.
- `POST /extracciones/{id}/validar`: después de materializar, calcula la diferencia entre las filas
  extraídas y las confirmadas y la guarda en `extraccion_correcciones`. Una validación sin cambios
  se guarda con `sin_cambios = TRUE`.
- Clave de comparación de filas: `renglon` + `proveedor` normalizado.

## 7. Aprendizaje

```mermaid
flowchart LR
    V[Usuario valida] --> C[extraccion_correcciones]
    C -->|sin cambios| S[suma confianza al formato]
    C -->|con cambios| J[proceso de aprendizaje]
    J --> L[lección candidata]
    L --> R{admin o líder comercial}
    R -->|aprueba| OK[validada: se usa en prompts]
    R -->|rechaza| NO[rechazada]
```

- La captura de correcciones (tareas 4.1, 4.2 y 4.2b) va antes que la memoria (DEC-8): sin
  diferencias guardadas no hay nada de qué aprender, y capturarlas no toca la extracción.
- Cada corrección se clasifica en código, sin IA, desde el diff: precio distinto, proveedor
  distinto, oferta faltante, oferta inventada, columna corrida, marca. Usa la misma identidad
  renglón + proveedor que `medir_comparativas.py`.
- Una clase de error que se repite en tipos de estructura distintos es un defecto del parser: va a
  una tarea de código con test (nivel 1 de PA-8), no a la memoria.
- El proceso de aprendizaje corre fuera de línea (tarea periódica en el servicio de extracción,
  igual que `_sweep_periodico` en `main.py`). Toma correcciones no procesadas, agrupa por formato y
  pide a Gemini una instrucción estructural que hubiera evitado el error, con el ámbito sugerido
  (`cliente`, `formato` o `tipo`). Quien aprueba confirma o cambia el ámbito.
- Prueba antes de aprobar, sobre fragmentos guardados: una lección de cliente o de formato tiene que
  corregir el documento que la originó; una lección de tipo no puede empeorar los documentos de
  control de ese tipo.
- Una lección nunca se edita ni se borra: un cambio crea una versión nueva (`reemplaza_a`) y retira
  la anterior (`retirada_en`). Los ejemplos guardan la versión de reglas con que se validaron.
- La instrucción se valida en código antes de guardarla: sin números que parezcan precios, sin
  nombres de proveedores ni de clientes.
- Para ayudar a quien aprueba, se muestra el resultado de re-ejecutar la extracción con la lección
  sobre documentos ya validados de ese formato (antes y después).
- Una lección validada se retira si, después de N usos, las extracciones que la usaron requieren
  más correcciones que antes.
- Capacidades nuevas en `services/shared/permisos.py`: `formatos.lecciones.ver` y
  `formatos.lecciones.aprobar`, para admin y líder comercial (DEC-2).

## 8. Medición

- Set de referencia (DEC-7): carpeta local fuera del repo, indicada por
  `COMPARATIVAS_REFERENCIA_DIR`. Contiene 15 a 20 comparativas reales que hoy fallan, cada una con
  su resultado esperado completo. Si la carpeta queda dentro de OneDrive, se sincroniza a la nube
  de Microsoft; elegir la ruta según eso.
- `tests/fixtures/` solo guarda ejemplos sintéticos para los tests unitarios, nunca archivos reales.
- `scripts/linea_base_comparativas.py` corre el pipeline y guarda la salida;
  `scripts/medir_comparativas.py` la compara contra los esperados (no llama a Gemini) y reporta, por documento y en total,
  renglones recuperados, ofertas correctas (renglón + proveedor + precio), marcas correctas (desde la
  versión 3 de la medición, la marca extraída es correcta si es igual a la esperada o la contiene como
  palabras completas, normalizadas; `sin marca` solo con `sin marca` o vacío; tarea 1.33e) y
  ofertas inventadas. Compara las ofertas **incluidas** contra el esperado, que ya aplica los
  criterios de oferta válida. Una oferta del esperado que el sistema excluyó cuenta como faltante y
  se informa con su `motivo_exclusion`.
- No corre en CI (usa la API real). Los tests unitarios siguen con Gemini simulado.
- Cada etapa se acepta solo si mejora la línea de base sin empeorar ningún documento.
- Desde la etapa 2 (tareas 2.0a-2.0c): los errores críticos (precio distinto y columna corrida) se
  informan aparte; un documento sin salida o con salida ilegible cuenta todas sus ofertas como faltantes;
  hay totales por tamaño y `VERSION_MEDICION`; "empeorar" significa caer fuera de la banda de ruido medida
  con 3 corridas, y el set de control se mide al cerrar cada etapa.
- Los validadores se pueden correr sobre una corrida guardada sin llamar a Gemini (tarea 2.2c), y los
  scripts de medición pueden reusar la respuesta de un bloque sin cambios (tarea 2.9; nunca en producción).

Los archivos reales contienen datos comerciales, por eso no se versionan (PA-3 resuelto).
`scripts/medir_comparativas.py` falla con un mensaje claro si `COMPARATIVAS_REFERENCIA_DIR` no está
definida o no existe.

## 9. Costo y rendimiento

| Concepto | Hoy | Con el agente |
|---|---|---|
| Llamadas por documento | 1 por chunk | 1 de análisis (0 si la huella es conocida) + 1 por bloque + reprocesos |
| Tokens de salida | Todos los proveedores por renglón, con nombre repetido | Solo los que cotizan, por índice |
| Reintento ante falla | Chunk entero, o se pierde | Solo el bloque, máximo 2 rondas |

Se mantiene `_MAX_PARALLEL_CHUNKS = 3` y el semáforo global de `main.py`.

## 10. Puntos abiertos

| ID | Tema | Propuesta |
|---|---|---|
| PA-1 | Con todos los proveedores, comparativas grandes superan `MAX_FILAS_EDITABLES = 500` y dejan de ser editables | **Resuelto (opción B):** el resultado completo se guarda; validación y materialización llevan el top 3 por renglón, agrupado y paginado (sección 5) |
| PA-2 | Modelo y dimensión de embeddings | **Resuelto (2026-12-15, tarea 3.6, decisión del usuario):** `gemini-embedding-2` a 768 dimensiones ([docs, Embeddings](https://aistudio.google.com/docs/embeddings), consultado 2026-12-15): estable, 8.192 tokens de entrada, recomienda 768/1536/3072 y normaliza solo al recortar; no acepta `task_type` (la tarea va como instrucción en el texto). Su espacio es incompatible con el de `gemini-embedding-001`: `embedding_modelo` registra el modelo y cambiarlo obliga a re-embeber. 768 entra en un índice HNSW sobre `vector` (hasta 2000 dimensiones). Migración 0053 |
| PA-3 | Dónde guardar el set de referencia | **Resuelto:** carpeta local fuera del repo, `COMPARATIVAS_REFERENCIA_DIR` (DEC-7) |
| PA-4 | Si el presupuesto de "thinking" de gemini-2.5-flash consume del límite de salida | **Resuelto:** sí, `max_output_tokens` incluye los tokens de thinking y al llegar al tope corta con `MAX_TOKENS` ([docs, generateContent](https://aistudio.google.com/docs/thinking.md?generate-content=true), "Token limits" y "Thinking budgets", consultado 2026-11-17). En 2.5 Flash el default es dinámico (`-1`, hasta 24576) y `thinking_budget=0` lo apaga; 2.5 no acepta `thinking_level` y mandar ambos da 400. Primario (gemini-2.5-flash): `temperature=0` y `thinking_budget=0` (extracción literal: todo el límite de salida queda para el JSON). Fallback (`gemini-3-flash-preview`) con config propio (`fallback_config` de `generate_with_fallback`): temperatura por defecto (1.0), porque en Gemini 3 bajarla puede generar bucles y degradar el resultado ([docs Gemini 3](https://ai.google.dev/gemini-api/docs/gemini-3)), y `thinking_level=MINIMAL`, el más bajo de Gemini 3 Flash, que no permite apagar el thinking ([Vertex thinking](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/thinking)). Ambos usan el mismo `response_schema` y `max_output_tokens`. Revisar con la medición de 0.12. **Actualizado en 1.27** (medición de 1.26, `linea_base/20261119-162906`): el agente usa sus propios modelos (`comparativas_agente/modelo_ia.py`, parámetros `primary_model`/`fallback_model` de `generate_with_fallback`): primario `gemini-3.8-flash` con `thinking_level=LOW` (rechaza MINIMAL con 400) y respaldo `gemini-3-flash-preview` con MINIMAL, sin `temperature=0` ni `thinking_budget=0`. Los demás extractores siguen con gemini-2.5-flash y la configuración de arriba |
| PA-5 | pgvector disponible en el proyecto Supabase | Consultado el 2026-11-30 en el proyecto que ve el MCP de Supabase: `vector` 0.8.0, `pg_trgm` y `unaccent` disponibles, sin instalar. `pg_cron` tampoco figura instalado ahí, aunque la tabla de tecnologías del proposal dice que lo activan las migraciones. Confirmar que ese proyecto es la base de producción antes de la tarea 3.6. **2026-12-15 (tarea 3.6):** el proyecto del MCP es el de pruebas (`grnamollopxdlstcpxhc`), no producción: ahí `vector` 0.8.0 está disponible y las extensiones viven en el schema `extensions`. La 0053 instala `vector` en `extensions`. **Resuelto:** el usuario consultó producción el 2026-12-15: `vector` 0.8.0 disponible e instalada en el schema `extensions` |
| PA-6 | El mapa de errores de tipeo de marca es global o por droguería | Arranca como archivo versionado en el repo; pasarlo a la memoria por droguería en la etapa 3 si crece |
| PA-7 | Los ejemplos reales viven bajo OneDrive y se sincronizan a la nube de Microsoft | Elegir otra ruta para `COMPARATIVAS_REFERENCIA_DIR` antes de pasar al servidor de la empresa |
| PA-8 | La memoria de la etapa 3 guarda formatos y lecciones por cliente y huella, pero el cliente no define la estructura (un cliente cambia de planilla y muchos clientes comparten la que genera un mismo sistema, como las IPre de Santa Fe) | **Resuelto (2026-11-30):** nivel 1 en la sección 7; nivel 2 como ejes cerrados (sección 3.2, DEC-9); nivel 3 por huella (sección 3.3). Nada se comparte entre droguerías por ahora (DEC-1). Propuesta original (2026-11-21): tres niveles. (1) Clases de defecto del parser: código con tests, no memoria (1.33). (2) Tipos de estructura: catálogo chico y cerrado (5 a 8, por ejemplo matriz con proveedores en columnas, una oferta por fila, acta de preadjudicación, columna por oferente con marca, varias hojas con una válida); el analizador clasifica cada documento y las reglas, validadores y lecciones cuelgan del tipo; una lección de tipo se aprueba solo si no empeora los documentos de control de ese tipo; lo que no encaja no crea un tipo nuevo. (3) Particularidades de una plantilla (hoja a ignorar, columnas que no son ofertas): por huella, el cliente solo como pista, aisladas por droguería. Las reglas estructurales sin precios, nombres ni datos de una droguería pueden compartirse (filtro de 4.5). Afecta 3.1-3.8 y la sección 7 |
| PA-9 | Por qué canal le llega al equipo de desarrollo el aviso de formatos sin clasificar (sección 3.9) | Decidido 2026-12-16 por el usuario: una vista de administración con los avisos abiertos y su contador (descartados el correo a una dirección configurada y el log estructurado con reporte) |
