"""Task 3.2 (odd/tasks/comparativas-3-2-memoria.md): memoria.py saves a format and retrieves the memory of a
document by client, by huella and by structure type, with quotas, only validated and current lessons, and always
inside one droguería (the extraction service uses service_role, so the filter is in every query)."""

from __future__ import annotations

import functools
import itertools
import logging
import math
from collections import deque
from types import SimpleNamespace

import pytest

from services.extraccion.comparativas_agente import memoria
from services.extraccion.comparativas_agente.modelos import PerfilEstructura

DROG = "drog-a"
OTRA = "drog-b"


# ---------------------------------------------------------------------------
# In-memory fake of the supabase-py query builder (the subset memoria.py uses)
# ---------------------------------------------------------------------------


class _Consulta:
    def __init__(self, fake: "_FakeSupabase", tabla: str):
        self.fake, self.tabla = fake, tabla
        self.filtros: list[tuple[str, str, object]] = []
        self.orden: list[tuple[str, bool, bool | None]] = []
        self.tope: int | None = None
        self.fila_nueva: dict | None = None
        self.ignorar_duplicados = False
        self.columnas: list[str] | None = None

    def select(self, columnas="*", *_a, **_k):
        # Like PostgREST, only the selected columns come back ("*" = all of them).
        self.columnas = None if columnas.strip() == "*" else [c.strip() for c in columnas.split(",")]
        return self

    def eq(self, columna, valor):
        self.filtros.append(("eq", columna, valor))
        return self

    def is_(self, columna, valor):
        assert valor == "null"
        self.filtros.append(("is", columna, None))
        return self

    def contains(self, columna, valor):
        self.filtros.append(("contains", columna, valor))
        return self

    def order(self, columna, *, desc=False, nullsfirst=None, **_k):
        self.orden.append((columna, desc, nullsfirst))
        return self

    def limit(self, n):
        self.tope = n
        return self

    def upsert(self, fila, *, on_conflict, ignore_duplicates=False, **_k):
        self.fila_nueva = dict(fila)
        self.ignorar_duplicados = ignore_duplicates
        self.conflicto = [c.strip() for c in on_conflict.split(",")]
        return self

    def _cumple(self, fila):
        for op, columna, valor in self.filtros:
            if op == "eq" and fila.get(columna) != valor:
                return False
            if op == "is" and fila.get(columna) is not None:
                return False
            if op == "contains":
                actual = fila.get(columna) or {}
                if any(actual.get(k) != v for k, v in valor.items()):
                    return False
        return True

    def _comparar(self, a, b):
        """Postgres ORDER BY: NULLS FIRST by default for desc, NULLS LAST for asc, unless nullsfirst says."""
        for columna, desc, nulos_primero in self.orden:
            va, vb = a.get(columna), b.get(columna)
            if nulos_primero is None:
                nulos_primero = desc
            if va is None and vb is None:
                continue
            if va is None:
                return -1 if nulos_primero else 1
            if vb is None:
                return 1 if nulos_primero else -1
            if va == vb:
                continue
            antes = va > vb if desc else va < vb
            return -1 if antes else 1
        return 0

    @staticmethod
    def _disparar(fake, nombre):
        gancho = getattr(fake, nombre)
        if gancho is not None:
            setattr(fake, nombre, None)  # fires once
            gancho()

    def execute(self):
        self.fake.consultas.append(self)
        filas = self.fake.tablas.setdefault(self.tabla, [])
        if self.fila_nueva is not None:
            self._disparar(self.fake, "antes_de_upsert")
            try:
                clave = tuple(self.fila_nueva[c] for c in self.conflicto)
                if any(tuple(f.get(c) for c in self.conflicto) == clave for f in filas):
                    assert self.ignorar_duplicados
                    return SimpleNamespace(data=[])
                fila = {"id": f"{self.tabla}-{next(self.fake.ids)}", "activo": True, **self.fila_nueva}
                filas.append(fila)
                return SimpleNamespace(data=[fila])
            finally:
                self._disparar(self.fake, "despues_de_upsert")
        resultado = sorted(
            (f for f in filas if self._cumple(f)), key=functools.cmp_to_key(self._comparar)
        )
        if self.tope is not None:
            resultado = resultado[: self.tope]
        if self.columnas is None:
            return SimpleNamespace(data=[dict(f) for f in resultado])
        return SimpleNamespace(data=[{c: f[c] for c in self.columnas} for f in resultado])


class _FakeSupabase:
    def __init__(self, **tablas):
        self.tablas = {k: [dict(f) for f in v] for k, v in tablas.items()}
        self.consultas: list[_Consulta] = []
        self.ids = itertools.count(1)
        # One-shot hooks around the next upsert: what another save or a delete does in between.
        self.antes_de_upsert = None
        self.despues_de_upsert = None
        # RPC calls as (name, params); falla_rpc makes the next one raise (task 3.7).
        self.rpcs: list[tuple[str, dict]] = []
        self.falla_rpc: Exception | None = None

    def table(self, nombre):
        return _Consulta(self, nombre)

    def rpc(self, nombre, params):
        """Emulates public.buscar_formato_similar (migration 0054): one droguería and doc_type, active, with an
        embedding of the given model, similarity (1 - cosine distance) at or above p_umbral, the nearest first
        (then id), limit 1; a vector of another dimension raises as pgvector does."""
        assert nombre == "buscar_formato_similar", nombre
        self.rpcs.append((nombre, dict(params)))
        if self.falla_rpc is not None:
            error, self.falla_rpc = self.falla_rpc, None
            raise error
        consulta = _vector(params["p_embedding"])
        candidatos = []
        for fila in self.tablas.get("formatos_documento", []):
            if (fila["drogueria_id"] != params["p_drogueria_id"] or fila["doc_type"] != params["p_doc_type"]
                    or not fila.get("activo") or fila.get("embedding") is None
                    or fila.get("embedding_modelo") != params["p_embedding_modelo"]):
                continue
            guardado = _vector(fila["embedding"])
            if len(guardado) != len(consulta):
                raise RuntimeError(f"different vector dimensions {len(guardado)} and {len(consulta)}")
            distancia = 1 - _coseno(guardado, consulta)
            if distancia <= 1 - params["p_umbral"]:
                candidatos.append((distancia, fila["id"]))
        datos = [{"id": id_, "similitud": 1 - distancia} for distancia, id_ in sorted(candidatos)[:1]]
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=datos))


def _vector(literal: str) -> list[float]:
    assert literal.startswith("[") and literal.endswith("]"), literal
    return [float(v) for v in literal[1:-1].split(",")] if literal != "[]" else []


def _coseno(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def _perfil(**ejes) -> PerfilEstructura:
    base = dict(
        layout="proveedores_en_columnas",
        patron_renglon="^\\d+$",
        columnas={"renglon": "Renglón", "precio": "P. Unit."},
        ubicacion_marca="columna Marca",
        ubicacion_proveedor="encabezado de columna",
        proveedores=["DROGUERIA SECRETA SA", "LAB ACME"],
        no_cotiza=["No cotiza"],
        encabezados_repetidos=False,
        tablas_partidas_entre_paginas=False,
        numeracion_reinicia_por_seccion=False,
        confianza=0.9,
        clase_documento="comparativa",
        marca_en="columna_propia",
        hojas="una",
    )
    base.update(ejes)
    return PerfilEstructura(**base)


EJES = {
    "layout": "proveedores_en_columnas",
    "clase_documento": "comparativa",
    "marca_en": "columna_propia",
    "hojas": "una",
}


def _leccion(id_, ambito, *, drog=DROG, estado="validada", retirada_en=None, doc_type="comparativa",
             usos=0, vigente="2026-12-01", hash_=None, version=1, **extra):
    return {
        "id": id_, "drogueria_id": drog, "doc_type": doc_type, "ambito": ambito, "estado": estado,
        "retirada_en": retirada_en, "usos_sin_correccion": usos, "vigente_desde": vigente,
        "created_at": vigente, "contenido_hash": hash_ or f"h-{id_}", "version": version,
        "instruccion": f"instrucción {id_}", "problema": "p", "cliente_id": None, "formato_id": None,
        "tipo_ejes": None, **extra,
    }


def _formato(id_="fmt-1", *, drog=DROG, huella="huella-1", activo=True, doc_type="comparativa"):
    return {"id": id_, "drogueria_id": drog, "doc_type": doc_type, "huella": huella, "activo": activo,
            "clase_documento": "comparativa", "marca_en": "columna_propia", "hojas": "una",
            "perfil": {}, "nombre": "n", "descripcion": "d"}


def _recuperar(fake, *, cliente_id="cli-1", huella="huella-1", perfil=None, drogueria_id=DROG, **extra):
    return memoria.recuperar(
        fake, drogueria_id=drogueria_id, doc_type="comparativa", huella=huella,
        perfil=perfil or _perfil(), cliente_id=cliente_id, **extra,
    )


# ---------------------------------------------------------------------------
# S3: save a format
# ---------------------------------------------------------------------------


class TestGuardarFormato:
    def test_guarda_huella_ejes_y_perfil_sin_proveedores(self):
        fake = _FakeSupabase()

        formato_id = memoria.guardar_formato(
            fake, drogueria_id=DROG, doc_type="comparativa", nombre="Planilla X",
            huella="huella-1", perfil=_perfil(marca_en="no_informada", hojas="varias_validas"),
        )

        [fila] = fake.tablas["formatos_documento"]
        assert formato_id == fila["id"]
        assert fila["drogueria_id"] == DROG
        assert fila["doc_type"] == "comparativa"
        assert fila["nombre"] == "Planilla X"
        assert fila["huella"] == "huella-1"
        assert (fila["clase_documento"], fila["marca_en"], fila["hojas"]) == (
            "comparativa", "no_informada", "varias_validas"
        )
        assert "proveedores" not in fila["perfil"]
        assert fila["perfil"]["layout"] == "proveedores_en_columnas"
        assert "DROGUERIA SECRETA SA" not in repr(fila)
        assert fila["descripcion"]

    def test_huella_conocida_devuelve_el_formato_guardado_sin_pisarlo(self):
        existente = {**_formato("fmt-viejo"), "nombre": "Original"}
        fake = _FakeSupabase(formatos_documento=[existente])

        formato_id = memoria.guardar_formato(
            fake, drogueria_id=DROG, doc_type="comparativa", nombre="Otro nombre",
            huella="huella-1", perfil=_perfil(),
        )

        assert formato_id == "fmt-viejo"
        assert fake.tablas["formatos_documento"] == [existente]

    def test_la_misma_huella_en_otra_drogueria_es_otro_formato(self):
        fake = _FakeSupabase(formatos_documento=[_formato("fmt-ajeno", drog=OTRA)])

        formato_id = memoria.guardar_formato(
            fake, drogueria_id=DROG, doc_type="comparativa", nombre="n", huella="huella-1", perfil=_perfil(),
        )

        assert formato_id != "fmt-ajeno"
        assert {f["drogueria_id"] for f in fake.tablas["formatos_documento"]} == {DROG, OTRA}

    def test_otro_guardado_entre_la_busqueda_y_el_insert_deja_una_fila_y_el_mismo_id(self):
        """Review R3-002: the first select finds nothing, another save of the same huella inserts the row
        before this upsert runs, the upsert is ignored and both callers get the stored id."""
        fake = _FakeSupabase()
        ids_del_otro = []

        def otro_guardado():
            ids_del_otro.append(memoria.guardar_formato(
                fake, drogueria_id=DROG, doc_type="comparativa", nombre="El otro",
                huella="huella-1", perfil=_perfil(),
            ))

        fake.antes_de_upsert = otro_guardado

        formato_id = memoria.guardar_formato(
            fake, drogueria_id=DROG, doc_type="comparativa", nombre="Este", huella="huella-1", perfil=_perfil(),
        )

        [fila] = fake.tablas["formatos_documento"]
        assert ids_del_otro == [fila["id"]]
        assert formato_id == fila["id"]
        assert fila["nombre"] == "El otro"
        upserts = [c for c in fake.consultas if c.fila_nueva is not None]
        assert len(upserts) == 2 and all(c.ignorar_duplicados for c in upserts)

    def test_sin_fila_al_releer_despues_de_guardar_es_un_error(self):
        """Review R3-002: if the read-back after the upsert finds no row (deleted in between), the save fails
        loudly instead of returning nothing."""
        fake = _FakeSupabase()
        fake.despues_de_upsert = lambda: fake.tablas["formatos_documento"].clear()

        with pytest.raises(RuntimeError, match="formato con huella 'huella-1' no encontrado después de guardarlo"):
            memoria.guardar_formato(
                fake, drogueria_id=DROG, doc_type="comparativa", nombre="n", huella="huella-1", perfil=_perfil(),
            )


# ---------------------------------------------------------------------------
# R3-004: the profile text (the description, embedded by task 3.6)
# ---------------------------------------------------------------------------


class TestDescribirPerfil:
    def test_texto_exacto_sin_proveedores(self):
        assert memoria.describir_perfil(_perfil()) == (
            "clase_documento: comparativa\n"
            "layout: proveedores_en_columnas\n"
            "marca_en: columna_propia\n"
            "hojas: una\n"
            "patron_renglon: ^\\d+$\n"
            "columnas: precio: P. Unit., renglon: Renglón\n"
            "ubicacion_marca: columna Marca\n"
            "ubicacion_proveedor: encabezado de columna\n"
            "no_cotiza: No cotiza\n"
            "encabezados_repetidos: False\n"
            "tablas_partidas_entre_paginas: False\n"
            "numeracion_reinicia_por_seccion: False"
        )

    def test_las_columnas_no_dependen_del_orden_del_dict(self):
        a = _perfil(columnas={"renglon": "Renglón", "precio": "P. Unit.", "marca": "Marca"})
        b = _perfil(columnas={"marca": "Marca", "precio": "P. Unit.", "renglon": "Renglón"})

        assert memoria.describir_perfil(a) == memoria.describir_perfil(b)
        assert "columnas: marca: Marca, precio: P. Unit., renglon: Renglón\n" in memoria.describir_perfil(a)


# ---------------------------------------------------------------------------
# S4-S9: retrieve
# ---------------------------------------------------------------------------


class TestRecuperar:
    def test_sin_memoria_devuelve_vacio(self):
        resultado = _recuperar(_FakeSupabase())

        assert resultado.formato_id is None
        assert resultado.lecciones == []
        assert resultado.ejemplos == []

    def test_niveles_cliente_formato_y_tipo_en_ese_orden(self):
        fake = _FakeSupabase(
            formatos_documento=[_formato()],
            formato_lecciones=[
                _leccion("tipo-1", "tipo", tipo_ejes=EJES),
                _leccion("fmt-l1", "formato", formato_id="fmt-1"),
                _leccion("cli-l1", "cliente", cliente_id="cli-1"),
            ],
        )

        resultado = _recuperar(fake)

        assert resultado.formato_id == "fmt-1"
        assert [(l.id, l.nivel) for l in resultado.lecciones] == [
            ("cli-l1", "cliente"), ("fmt-l1", "formato"), ("tipo-1", "tipo")
        ]

    def test_solo_lecciones_validadas_vigentes_y_del_doc_type(self):
        fake = _FakeSupabase(
            formatos_documento=[_formato()],
            formato_lecciones=[
                _leccion("ok", "formato", formato_id="fmt-1"),
                _leccion("candidata", "formato", formato_id="fmt-1", estado="candidata"),
                _leccion("rechazada", "formato", formato_id="fmt-1", estado="rechazada"),
                _leccion("retirada", "formato", formato_id="fmt-1", retirada_en="2026-12-10"),
                _leccion("otro-doc", "formato", formato_id="fmt-1", doc_type="orden_compra"),
            ],
        )

        assert [l.id for l in _recuperar(fake).lecciones] == ["ok"]

    def test_nada_de_otra_drogueria(self):
        fake = _FakeSupabase(
            formatos_documento=[_formato("fmt-ajeno", drog=OTRA)],
            formato_lecciones=[
                _leccion("cli-ajena", "cliente", drog=OTRA, cliente_id="cli-1"),
                _leccion("tipo-ajena", "tipo", drog=OTRA, tipo_ejes=EJES),
                _leccion("fmt-ajena", "formato", drog=OTRA, formato_id="fmt-ajeno"),
            ],
            formato_ejemplos=[{"id": "ej-ajeno", "drogueria_id": OTRA, "formato_id": "fmt-ajeno",
                               "created_at": "2026-12-01", "fragmento_entrada": "x",
                               "salida_esperada": {}, "version_reglas": "v"}],
        )

        resultado = _recuperar(fake)

        assert resultado.formato_id is None
        assert resultado.lecciones == []
        assert resultado.ejemplos == []

    def test_formato_propio_no_trae_lecciones_ni_ejemplos_de_otra_drogueria_con_el_mismo_formato_id(self):
        """Task 3.5 S4: A finds its own format, so the formato-level and examples queries run; B's rows carry
        A's formato_id and must still stay out (only the drogueria_id filter separates them)."""
        fake = _FakeSupabase(
            formatos_documento=[_formato("fmt-1")],
            formato_lecciones=[
                _leccion("fmt-propia", "formato", formato_id="fmt-1"),
                _leccion("fmt-ajena", "formato", drog=OTRA, formato_id="fmt-1", usos=99),
                _leccion("fmt-ajena-del-cliente", "formato", drog=OTRA, formato_id="fmt-1", cliente_id="cli-1"),
            ],
            formato_ejemplos=[
                {"id": "ej-propio", "drogueria_id": DROG, "formato_id": "fmt-1", "created_at": "2026-12-01",
                 "fragmento_entrada": "x", "salida_esperada": {}, "version_reglas": "v"},
                {"id": "ej-ajeno", "drogueria_id": OTRA, "formato_id": "fmt-1", "created_at": "2026-12-09",
                 "fragmento_entrada": "secreto de B", "salida_esperada": {}, "version_reglas": "v"},
            ],
        )

        resultado = _recuperar(fake)

        assert resultado.formato_id == "fmt-1"
        assert [l.id for l in resultado.lecciones] == ["fmt-propia"]
        assert [e.id for e in resultado.ejemplos] == ["ej-propio"]
        consultadas = {c.tabla for c in fake.consultas}
        assert {"formato_lecciones", "formato_ejemplos"} <= consultadas

    def test_cada_consulta_filtra_por_drogueria(self):
        fake = _FakeSupabase(
            formatos_documento=[_formato()],
            formato_lecciones=[_leccion("fmt-l1", "formato", formato_id="fmt-1")],
        )

        _recuperar(fake)
        memoria.guardar_formato(
            fake, drogueria_id=DROG, doc_type="comparativa", nombre="n", huella="huella-2", perfil=_perfil(),
        )

        assert len(fake.consultas) >= 5
        for consulta in fake.consultas:
            if consulta.fila_nueva is not None:
                assert consulta.fila_nueva["drogueria_id"] == DROG
                assert "drogueria_id" in consulta.conflicto
            else:
                assert ("eq", "drogueria_id", DROG) in consulta.filtros, consulta.tabla

    def test_formato_inactivo_no_se_recupera(self):
        fake = _FakeSupabase(
            formatos_documento=[_formato(activo=False)],
            formato_lecciones=[_leccion("fmt-l1", "formato", formato_id="fmt-1")],
        )

        resultado = _recuperar(fake)

        assert resultado.formato_id is None
        assert resultado.lecciones == []

    def test_el_cliente_es_pista_no_filtro_para_la_huella(self):
        """A format found by huella applies whatever the client (several clients share a template)."""
        fake = _FakeSupabase(
            formatos_documento=[_formato()],
            formato_lecciones=[_leccion("fmt-l1", "formato", formato_id="fmt-1")],
        )

        assert [l.id for l in _recuperar(fake, cliente_id=None).lecciones] == ["fmt-l1"]
        assert [l.id for l in _recuperar(fake, cliente_id="otro-cliente").lecciones] == ["fmt-l1"]

    def test_lecciones_de_cliente_solo_de_ese_cliente(self):
        fake = _FakeSupabase(
            formato_lecciones=[
                _leccion("mio", "cliente", cliente_id="cli-1"),
                _leccion("de-otro", "cliente", cliente_id="cli-2"),
            ],
        )

        assert [l.id for l in _recuperar(fake).lecciones] == ["mio"]
        assert _recuperar(fake, cliente_id=None).lecciones == []

    def test_tipo_solo_con_los_cuatro_ejes_iguales(self):
        fake = _FakeSupabase(
            formato_lecciones=[
                _leccion("igual", "tipo", tipo_ejes=EJES),
                _leccion("otra-marca", "tipo", tipo_ejes={**EJES, "marca_en": "fila_aparte"}),
                _leccion("otras-hojas", "tipo", tipo_ejes={**EJES, "hojas": "varias_validas"}),
                _leccion("otro-layout", "tipo", tipo_ejes={**EJES, "layout": "proveedores_en_filas"}),
            ],
        )

        assert [l.id for l in _recuperar(fake).lecciones] == ["igual"]

    @pytest.mark.parametrize("eje", [{"clase_documento": "otro"}, {"marca_en": "otro"}])
    def test_un_eje_en_otro_no_recupera_lecciones_de_tipo(self, eje):
        ejes_otro = {**EJES, **eje}
        fake = _FakeSupabase(formato_lecciones=[_leccion("tipo-otro", "tipo", tipo_ejes=ejes_otro)])

        assert _recuperar(fake, perfil=_perfil(**eje)).lecciones == []
        assert not [c for c in fake.consultas if ("eq", "ambito", "tipo") in c.filtros]

    def test_cupos_por_nivel_3_3_2(self):
        fake = _FakeSupabase(
            formatos_documento=[_formato()],
            formato_lecciones=(
                [_leccion(f"c{i}", "cliente", cliente_id="cli-1") for i in range(5)]
                + [_leccion(f"f{i}", "formato", formato_id="fmt-1") for i in range(5)]
                + [_leccion(f"t{i}", "tipo", tipo_ejes=EJES) for i in range(5)]
            ),
        )

        niveles = [l.nivel for l in _recuperar(fake).lecciones]

        assert niveles == ["cliente"] * 3 + ["formato"] * 3 + ["tipo"] * 2
        assert (memoria.CUPO_CLIENTE, memoria.CUPO_FORMATO, memoria.CUPO_TIPO, memoria.MAX_EJEMPLOS) == (3, 3, 2, 2)

    def test_orden_coincide_cliente_luego_usos_luego_recencia(self):
        fake = _FakeSupabase(
            formatos_documento=[_formato()],
            formato_lecciones=[
                _leccion("vieja-muchos-usos", "formato", formato_id="fmt-1", usos=9, vigente="2026-01-01"),
                _leccion("nueva-pocos-usos", "formato", formato_id="fmt-1", usos=1, vigente="2026-12-01"),
                _leccion("nueva-muchos-usos", "formato", formato_id="fmt-1", usos=9, vigente="2026-12-01"),
                _leccion("del-cliente", "formato", formato_id="fmt-1", usos=0, vigente="2025-01-01",
                         cliente_id="cli-1"),
            ],
        )

        ids = [l.id for l in _recuperar(fake).lecciones]

        assert ids == ["del-cliente", "nueva-muchos-usos", "vieja-muchos-usos"]

    def test_sin_vigente_desde_queda_debajo_de_cualquier_leccion_con_fecha(self):
        """Review R3-003: SQL orders vigente_desde desc nulls last; Python ranks the same way (a NULL
        vigente_desde is older than any date, whatever its created_at), then created_at, then id."""
        fake = _FakeSupabase(
            formatos_documento=[_formato()],
            formato_lecciones=[
                _leccion("sin-fecha-creada-hace-poco", "formato", formato_id="fmt-1", vigente=None,
                         created_at="2026-12-10"),
                _leccion("con-fecha-vieja", "formato", formato_id="fmt-1", vigente="2026-01-01"),
                _leccion("sin-fecha-creada-antes", "formato", formato_id="fmt-1", vigente=None,
                         created_at="2026-11-01"),
            ],
        )

        ids = [l.id for l in _recuperar(fake).lecciones]

        assert ids == ["con-fecha-vieja", "sin-fecha-creada-hace-poco", "sin-fecha-creada-antes"]

    def test_orden_sql_de_las_candidatas(self):
        """Review R3-001(b)/R3-003: the 50-candidate pre-cut is deterministic (id last) and its recency
        agrees with the Python order (vigente_desde desc nulls last)."""
        fake = _FakeSupabase(formatos_documento=[_formato()])

        _recuperar(fake)

        lecciones = [c for c in fake.consultas if c.tabla == "formato_lecciones"]
        assert len(lecciones) == 3
        for consulta in lecciones:
            assert consulta.orden == [
                ("usos_sin_correccion", True, None),
                ("vigente_desde", True, False),
                ("created_at", True, None),
                ("id", True, None),
            ]
        [ejemplos] = [c for c in fake.consultas if c.tabla == "formato_ejemplos"]
        assert ejemplos.orden == [("created_at", True, None), ("id", True, None)]

    def test_el_corte_de_50_candidatas_desempata_por_id(self):
        """Review R3-001(b): with more than 50 tied candidates the SQL cut keeps the highest ids, the same
        ones the Python tiebreaker picks, whatever the physical order of the rows."""
        empatadas = [_leccion(f"f{i:02d}", "formato", formato_id="fmt-1") for i in range(60)]
        fake = _FakeSupabase(formatos_documento=[_formato()], formato_lecciones=list(reversed(empatadas))[5:]
                             + list(reversed(empatadas))[:5])

        assert [l.id for l in _recuperar(fake).lecciones] == ["f59", "f58", "f57"]

    def test_la_mas_especifica_gana_ante_el_mismo_contenido(self):
        fake = _FakeSupabase(
            formatos_documento=[_formato()],
            formato_lecciones=[
                _leccion("cli", "cliente", cliente_id="cli-1", hash_="mismo"),
                _leccion("fmt", "formato", formato_id="fmt-1", hash_="mismo"),
                _leccion("tipo", "tipo", tipo_ejes=EJES, hash_="mismo"),
                _leccion("tipo-propia", "tipo", tipo_ejes=EJES),
            ],
        )

        assert [l.id for l in _recuperar(fake).lecciones] == ["cli", "tipo-propia"]

    def test_un_contenido_repetido_no_le_quita_lugar_al_nivel_general(self):
        """The repeated content is dropped before the quota is cut, so the type level still fills its 2 places."""
        fake = _FakeSupabase(
            formato_lecciones=[
                _leccion("cli", "cliente", cliente_id="cli-1", hash_="mismo"),
                _leccion("tipo-repetida", "tipo", tipo_ejes=EJES, hash_="mismo", usos=9),
                _leccion("tipo-a", "tipo", tipo_ejes=EJES, usos=5),
                _leccion("tipo-b", "tipo", tipo_ejes=EJES, usos=1),
            ],
        )

        assert [l.id for l in _recuperar(fake).lecciones] == ["cli", "tipo-a", "tipo-b"]

    def test_hasta_dos_ejemplos_del_formato_los_mas_recientes(self):
        def ejemplo(id_, fecha, formato="fmt-1", drog=DROG):
            return {"id": id_, "drogueria_id": drog, "formato_id": formato, "created_at": fecha,
                    "fragmento_entrada": f"in {id_}", "salida_esperada": {"r": id_}, "version_reglas": "V1"}

        fake = _FakeSupabase(
            formatos_documento=[_formato()],
            formato_ejemplos=[
                ejemplo("e1", "2026-10-01"), ejemplo("e2", "2026-12-01"), ejemplo("e3", "2026-11-01"),
                ejemplo("de-otro-formato", "2026-12-05", formato="fmt-2"),
            ],
        )

        ejemplos = _recuperar(fake).ejemplos

        assert [e.id for e in ejemplos] == ["e2", "e3"]
        assert ejemplos[0].fragmento_entrada == "in e2"
        assert ejemplos[0].salida_esperada == {"r": "e2"}

    def test_ejemplos_con_la_misma_fecha_desempatan_por_id(self):
        def ejemplo(id_):
            return {"id": id_, "drogueria_id": DROG, "formato_id": "fmt-1", "created_at": "2026-12-01",
                    "fragmento_entrada": "x", "salida_esperada": {}, "version_reglas": "V1"}

        fake = _FakeSupabase(
            formatos_documento=[_formato()],
            formato_ejemplos=[ejemplo("e1"), ejemplo("e3"), ejemplo("e2")],
        )

        assert [e.id for e in _recuperar(fake).ejemplos] == ["e3", "e2"]

    def test_referencias_para_la_traza(self):
        fake = _FakeSupabase(
            formatos_documento=[_formato()],
            formato_lecciones=[_leccion("fmt-l1", "formato", formato_id="fmt-1", version=3)],
            formato_ejemplos=[{"id": "e1", "drogueria_id": DROG, "formato_id": "fmt-1",
                               "created_at": "2026-12-01", "fragmento_entrada": "x",
                               "salida_esperada": {}, "version_reglas": "V1"}],
        )

        referencias = _recuperar(fake).referencias()

        assert referencias == {
            "formato_documento_id": "fmt-1",
            "lecciones": [{"id": "fmt-l1", "version": 3, "nivel": "formato"}],
            "ejemplos": ["e1"],
        }


# ---------------------------------------------------------------------------
# Task 3.7 T2 (odd comparativas-3-7-similitud S1-S4, S6): the similarity level when the huella finds no format
# ---------------------------------------------------------------------------

# Unit vectors in 3 dimensions: cos(CONSULTA, CERCANO) = 0.96, cos(CONSULTA, LEJANO) = 0.6.
CONSULTA = [1.0, 0.0, 0.0]
CERCANO = "[0.96,0.28,0.0]"
LEJANO = "[0.6,0.8,0.0]"


class _Embeber:
    """A fake embeber: records the descriptions and returns CONSULTA, or raises."""

    def __init__(self, vector=CONSULTA, error: Exception | None = None):
        self.vector, self.error = vector, error
        self.descripciones: list[str] = []

    def __call__(self, descripcion: str) -> list[float]:
        self.descripciones.append(descripcion)
        if self.error is not None:
            raise self.error
        return list(self.vector)


def _similar(id_="fmt-sim", *, embedding=CERCANO, drog=DROG, huella="huella-otra", activo=True,
             modelo="gemini-embedding-2", doc_type="comparativa"):
    return {**_formato(id_, drog=drog, huella=huella, activo=activo, doc_type=doc_type),
            "embedding": embedding, "embedding_modelo": modelo}


def _ejemplo_de(id_, formato_id, fecha="2026-12-01", drog=DROG):
    return {"id": id_, "drogueria_id": drog, "formato_id": formato_id, "created_at": fecha,
            "fragmento_entrada": f"in {id_}", "salida_esperada": {"r": id_}, "version_reglas": "V1"}


def _memoria_similar(**formato):
    """A droguería with a client lesson, a type lesson and a similar format (no format with huella-1)."""
    return _FakeSupabase(
        formatos_documento=[_similar(**formato)],
        formato_lecciones=(
            [_leccion("cli-l1", "cliente", cliente_id="cli-1", hash_="mismo"),
             _leccion("sim-repetida", "formato", formato_id="fmt-sim", hash_="mismo", usos=9)]
            + [_leccion(f"sim-{i}", "formato", formato_id="fmt-sim", usos=5 - i) for i in range(5)]
            + [_leccion("tipo-1", "tipo", tipo_ejes=EJES)]
        ),
        formato_ejemplos=[_ejemplo_de("e1", "fmt-sim", "2026-10-01"), _ejemplo_de("e2", "fmt-sim", "2026-12-01"),
                          _ejemplo_de("e3", "fmt-sim", "2026-11-01"), _ejemplo_de("e-otro", "fmt-otro")],
    )


class TestRecuperarPorSimilitud:
    def test_constantes(self):
        assert (memoria.UMBRAL_SIMILITUD, memoria.CUPO_SIMILITUD) == (0.85, 3)

    def test_la_huella_encuentra_un_formato_activo_no_se_embebe_ni_se_busca_por_similitud(self):
        fake = _FakeSupabase(formatos_documento=[_formato(), _similar()],
                             formato_lecciones=[_leccion("fmt-l1", "formato", formato_id="fmt-1")])
        embeber = _Embeber()

        resultado = _recuperar(fake, embeber=embeber)

        assert embeber.descripciones == []
        assert fake.rpcs == []
        assert resultado.formato_id == "fmt-1"
        assert resultado.formato_similar is None
        assert [(l.id, l.nivel) for l in resultado.lecciones] == [("fmt-l1", "formato")]

    def test_sin_formato_por_huella_trae_lecciones_y_ejemplos_del_formato_mas_parecido(self):
        fake = _memoria_similar()
        embeber = _Embeber()
        perfil = _perfil()

        resultado = _recuperar(fake, perfil=perfil, embeber=embeber)

        assert embeber.descripciones == [memoria.describir_perfil(perfil)]
        assert fake.rpcs == [("buscar_formato_similar", {
            "p_drogueria_id": DROG, "p_doc_type": "comparativa", "p_embedding": "[1.0,0.0,0.0]",
            "p_embedding_modelo": "gemini-embedding-2", "p_umbral": 0.85,
        })]
        assert resultado.formato_id is None
        assert (resultado.formato_similar.id, resultado.formato_similar.similitud) == ("fmt-sim", pytest.approx(0.96))
        # cliente, then the similar format's lessons (quota 3, the content already seen at cliente dropped), tipo.
        assert [(l.id, l.nivel) for l in resultado.lecciones] == [
            ("cli-l1", "cliente"), ("sim-0", "similitud"), ("sim-1", "similitud"), ("sim-2", "similitud"),
            ("tipo-1", "tipo"),
        ]
        assert [e.id for e in resultado.ejemplos] == ["e2", "e3"]
        referencias = resultado.referencias()
        assert referencias["formato_documento_id"] is None
        assert referencias["formato_similar"] == {"id": "fmt-sim", "similitud": pytest.approx(0.96)}
        assert {"id": "sim-0", "version": 1, "nivel": "similitud"} in referencias["lecciones"]
        assert referencias["ejemplos"] == ["e2", "e3"]

    def test_por_debajo_del_umbral_no_trae_nada_del_formato_parecido(self):
        fake = _memoria_similar(embedding=LEJANO)

        resultado = _recuperar(fake, embeber=_Embeber())

        assert len(fake.rpcs) == 1
        assert resultado.formato_similar is None
        assert resultado.ejemplos == []
        assert [(l.id, l.nivel) for l in resultado.lecciones] == [("cli-l1", "cliente"), ("tipo-1", "tipo")]

    def test_el_umbral_es_un_parametro(self):
        fake = _memoria_similar(embedding=LEJANO)

        resultado = _recuperar(fake, embeber=_Embeber(), umbral=0.5)

        assert fake.rpcs[0][1]["p_umbral"] == 0.5
        assert (resultado.formato_similar.id, resultado.formato_similar.similitud) == ("fmt-sim", pytest.approx(0.6))

    def test_sin_huella_no_consulta_por_huella_y_busca_por_similitud(self):
        fake = _memoria_similar()

        resultado = _recuperar(fake, huella=None, embeber=_Embeber())

        assert not [c for c in fake.consultas if any(f[1] == "huella" for f in c.filtros)]
        assert len(fake.rpcs) == 1
        assert resultado.formato_id is None
        assert resultado.formato_similar is not None and resultado.formato_similar.id == "fmt-sim"
        assert [l.nivel for l in resultado.lecciones] == ["cliente", "similitud", "similitud", "similitud", "tipo"]

    def test_sin_huella_y_sin_embeber_solo_cliente_y_tipo(self):
        fake = _memoria_similar()

        resultado = _recuperar(fake, huella=None)

        assert fake.rpcs == []
        assert not [c for c in fake.consultas if c.tabla == "formatos_documento"]
        assert [l.id for l in resultado.lecciones] == ["cli-l1", "tipo-1"]

    @pytest.mark.parametrize("falla", ["embeber", "rpc", "dimension"])
    def test_una_falla_del_embedding_o_de_la_busqueda_deja_cliente_y_tipo(self, falla, caplog):
        fake = _memoria_similar()
        embeber = _Embeber(error=TimeoutError("gemini lento")) if falla == "embeber" else _Embeber()
        if falla == "rpc":
            fake.falla_rpc = ConnectionError("postgrest caído")
        if falla == "dimension":
            embeber = _Embeber(vector=[1.0, 0.0])  # the stored vectors have 3: the function raises

        with caplog.at_level(logging.WARNING, logger=memoria.__name__):
            resultado = _recuperar(fake, embeber=embeber)

        assert resultado.formato_id is None
        assert resultado.formato_similar is None
        assert resultado.ejemplos == []
        assert [(l.id, l.nivel) for l in resultado.lecciones] == [("cli-l1", "cliente"), ("tipo-1", "tipo")]
        esperado = {"embeber": "TimeoutError", "rpc": "ConnectionError", "dimension": "RuntimeError"}[falla]
        [registro] = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert esperado in registro.getMessage()
        assert "similitud" in registro.getMessage()

    def test_sin_embeber_no_hay_busqueda_por_similitud(self):
        fake = _memoria_similar()

        resultado = _recuperar(fake)

        assert fake.rpcs == []
        assert resultado.formato_similar is None
        assert [l.id for l in resultado.lecciones] == ["cli-l1", "tipo-1"]

    def test_no_devuelve_el_formato_parecido_de_otra_drogueria(self):
        fake = _FakeSupabase(
            formatos_documento=[_similar("fmt-ajeno", drog=OTRA)],
            formato_lecciones=[_leccion("fmt-ajena", "formato", drog=OTRA, formato_id="fmt-ajeno")],
            formato_ejemplos=[_ejemplo_de("ej-ajeno", "fmt-ajeno", drog=OTRA)],
        )

        resultado = _recuperar(fake, embeber=_Embeber())

        assert fake.rpcs[0][1]["p_drogueria_id"] == DROG
        assert resultado.formato_similar is None
        assert (resultado.lecciones, resultado.ejemplos) == ([], [])

    @pytest.mark.parametrize("formato", [{"activo": False}, {"modelo": "otro-modelo"}, {"embedding": None},
                                         {"doc_type": "orden_compra"}])
    def test_solo_formatos_activos_del_doc_type_con_embedding_del_modelo_actual(self, formato):
        fake = _memoria_similar(**formato)

        assert _recuperar(fake, embeber=_Embeber()).formato_similar is None

    def test_el_mas_parecido_gana(self):
        fake = _FakeSupabase(formatos_documento=[_similar("fmt-a", embedding="[0.9,0.4359,0.0]", huella="h-a"),
                                                 _similar("fmt-b", embedding=CERCANO, huella="h-b")])

        resultado = _recuperar(fake, embeber=_Embeber())

        assert resultado.formato_similar.id == "fmt-b"


# Task 3.7 T3b (odd comparativas-3-7-similitud S7): the vector recuperar computed and its model travel on the
# memory (and from there on the trace) only when the embedding call succeeded.


class TestEmbeddingCalculado:
    def test_embebido_y_con_formato_parecido_lleva_el_vector_y_el_modelo(self):
        resultado = _recuperar(_memoria_similar(), embeber=_Embeber())

        assert resultado.formato_similar is not None
        assert (resultado.embedding, resultado.embedding_modelo) == (CONSULTA, "gemini-embedding-2")

    @pytest.mark.parametrize("huella", ["huella-1", None])
    def test_embebido_pero_debajo_del_umbral_igual_lleva_el_vector_y_el_modelo(self, huella):
        resultado = _recuperar(_memoria_similar(embedding=LEJANO), huella=huella, embeber=_Embeber())

        assert resultado.formato_similar is None
        assert (resultado.embedding, resultado.embedding_modelo) == (CONSULTA, "gemini-embedding-2")

    def test_embebido_pero_la_busqueda_falla_igual_lleva_el_vector_y_el_modelo(self):
        fake = _memoria_similar()
        fake.falla_rpc = ConnectionError("postgrest caído")

        resultado = _recuperar(fake, embeber=_Embeber())

        assert resultado.formato_similar is None
        assert (resultado.embedding, resultado.embedding_modelo) == (CONSULTA, "gemini-embedding-2")

    def test_una_falla_del_embedding_deja_los_dos_en_none(self):
        resultado = _recuperar(_memoria_similar(), embeber=_Embeber(error=TimeoutError("gemini lento")))

        assert (resultado.embedding, resultado.embedding_modelo) == (None, None)

    def test_la_huella_encuentra_el_formato_no_se_embebe_y_quedan_en_none(self):
        fake = _FakeSupabase(formatos_documento=[_formato(), _similar()])

        resultado = _recuperar(fake, embeber=_Embeber())

        assert resultado.formato_id == "fmt-1"
        assert (resultado.embedding, resultado.embedding_modelo) == (None, None)

    def test_sin_embeber_quedan_en_none(self):
        resultado = _recuperar(_memoria_similar())

        assert (resultado.embedding, resultado.embedding_modelo) == (None, None)
        vacia = memoria.MemoriaRecuperada()
        assert (vacia.embedding, vacia.embedding_modelo) == (None, None)

    def test_referencias_no_lleva_el_vector(self):
        referencias = _recuperar(_memoria_similar(), embeber=_Embeber()).referencias()

        assert set(referencias) == {"formato_documento_id", "lecciones", "ejemplos", "formato_similar"}


# ---------------------------------------------------------------------------
# S2, S5: the requests the real postgrest builder sends (execute patched, no network)
# ---------------------------------------------------------------------------


class TestConElBuilderRealDePostgrest:
    def test_filtros_orden_y_upsert_de_las_peticiones(self, monkeypatch):
        from postgrest import SyncPostgrestClient
        from postgrest._sync import request_builder

        pedidos = []
        # formatos_documento GETs, in order: recuperar finds fmt-1; guardar_formato finds nothing, then reads
        # back the saved row.
        formatos = deque([[{"id": "fmt-1"}], [], [{"id": "fmt-nuevo"}]])

        def execute(self):
            pedidos.append(self.request)
            tabla = self.request.path.name
            if self.request.http_method == "GET" and tabla == "formatos_documento":
                return SimpleNamespace(data=formatos.popleft())
            return SimpleNamespace(data=[])

        monkeypatch.setattr(request_builder.SyncQueryRequestBuilder, "execute", execute)

        with SyncPostgrestClient("http://localhost:1/rest/v1") as client:
            _recuperar(client)
            formato_id = memoria.guardar_formato(
                client, drogueria_id=DROG, doc_type="comparativa", nombre="n", huella="huella-2",
                perfil=_perfil(),
            )

        assert formato_id == "fmt-nuevo"
        assert not formatos
        gets = [p for p in pedidos if p.http_method == "GET"]
        posts = [p for p in pedidos if p.http_method == "POST"]
        assert len(gets) == 7 and len(posts) == 1 and len(pedidos) == 8
        for pedido in gets:
            assert pedido.params.get_list("drogueria_id") == [f"eq.{DROG}"], pedido.path

        lecciones = [p for p in gets if p.path.name == "formato_lecciones"]
        assert len(lecciones) == 3
        for pedido in lecciones:
            assert pedido.params.get_list("estado") == ["eq.validada"]
            assert pedido.params.get_list("retirada_en") == ["is.null"]
            assert pedido.params.get_list("doc_type") == ["eq.comparativa"]
            assert pedido.params["order"] == (
                "usos_sin_correccion.desc,vigente_desde.desc.nullslast,created_at.desc,id.desc"
            )
            assert pedido.params["limit"] == "50"
        [ejemplos] = [p for p in gets if p.path.name == "formato_ejemplos"]
        assert ejemplos.params["order"] == "created_at.desc,id.desc"

        [upsert] = posts
        assert upsert.path.name == "formatos_documento"
        assert upsert.params["on_conflict"] == "drogueria_id,doc_type,huella"
        assert "resolution=ignore-duplicates" in upsert.headers["Prefer"]
        assert upsert.json["drogueria_id"] == DROG
        assert "proveedores" not in upsert.json["perfil"]
