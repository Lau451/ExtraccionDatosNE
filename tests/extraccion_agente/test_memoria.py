"""Task 3.2 (odd/tasks/comparativas-3-2-memoria.md): memoria.py saves a format and retrieves the memory of a
document by client, by huella and by structure type, with quotas, only validated and current lessons, and always
inside one droguería (the extraction service uses service_role, so the filter is in every query)."""

from __future__ import annotations

import itertools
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
        self.orden: list[tuple[str, bool]] = []
        self.tope: int | None = None
        self.fila_nueva: dict | None = None
        self.ignorar_duplicados = False

    def select(self, *_a, **_k):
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

    def order(self, columna, *, desc=False, **_k):
        self.orden.append((columna, desc))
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

    def execute(self):
        self.fake.consultas.append(self)
        filas = self.fake.tablas.setdefault(self.tabla, [])
        if self.fila_nueva is not None:
            clave = tuple(self.fila_nueva[c] for c in self.conflicto)
            if any(tuple(f.get(c) for c in self.conflicto) == clave for f in filas):
                assert self.ignorar_duplicados
                return SimpleNamespace(data=[])
            fila = {"id": f"{self.tabla}-{next(self.fake.ids)}", "activo": True, **self.fila_nueva}
            filas.append(fila)
            return SimpleNamespace(data=[fila])
        resultado = [f for f in filas if self._cumple(f)]
        for columna, desc in reversed(self.orden):
            resultado.sort(
                key=lambda f: (f.get(columna) is None, "" if f.get(columna) is None else f.get(columna)),
                reverse=desc,
            )
        if self.tope is not None:
            resultado = resultado[: self.tope]
        return SimpleNamespace(data=[dict(f) for f in resultado])


class _FakeSupabase:
    def __init__(self, **tablas):
        self.tablas = {k: [dict(f) for f in v] for k, v in tablas.items()}
        self.consultas: list[_Consulta] = []
        self.ids = itertools.count(1)

    def table(self, nombre):
        return _Consulta(self, nombre)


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


def _recuperar(fake, *, cliente_id="cli-1", huella="huella-1", perfil=None, drogueria_id=DROG):
    return memoria.recuperar(
        fake, drogueria_id=drogueria_id, doc_type="comparativa", huella=huella,
        perfil=perfil or _perfil(), cliente_id=cliente_id,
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
