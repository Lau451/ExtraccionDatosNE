"""Tests for scripts/validar_corrida_comparativas.py (task 2.2c).

Spec: odd/tasks/comparativas-2-2c-validar-corrida.md. The replay runs the real orchestrator
(comparativas_agente.orquestador.ejecutar) over fake steps: no parser, no Gemini, no reference files.
"""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import linea_base_comparativas as lb
from scripts import validar_corrida_comparativas as vc
from services.extraccion import parsers
from services.extraccion.comparativas_agente import analizador, extractor, orquestador
from services.extraccion.comparativas_agente.extractor import ResultadoExtraccion
from services.extraccion.comparativas_agente.modelos import (
    Bloque,
    OfertaExtraida,
    OfertaProcesada,
    PerfilEstructura,
    Problema,
    ResultadoBloque,
)
from services.extraccion.comparativas_agente.postproceso import SIN_MARCA
from services.extraccion.comparativas_agente.validadores import ContextoDocumento, ResultadoRegla

ENV = "COMPARATIVAS_REFERENCIA_DIR"
PASOS = ("analizar_estructura", "cortar_en_bloques", "extraer_bloques", "aplicar_postproceso")
REGLAS = ["cobertura", "duplicados", "esquema", "anclaje", "proveedor_fuera_de_lista", "escala_precio",
          "desplazamiento", "columna_corrida"]


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------


def _perfil(**cambios) -> PerfilEstructura:
    datos = {
        "layout": "proveedores_en_columnas",
        "patron_renglon": r"^\d+$",
        "columnas": {"renglon": "ITEM", "precio_unitario": "P. UNIT", "marca": "MARCA"},
        "ubicacion_marca": "columna propia",
        "ubicacion_proveedor": "encabezado de columna",
        "proveedores": ["ALFA", "BETA"],
        "no_cotiza": ["N/C"],
        "encabezados_repetidos": False,
        "tablas_partidas_entre_paginas": False,
        "numeracion_reinicia_por_seccion": False,
        "confianza": 0.9,
    }
    return PerfilEstructura(**{**datos, **cambios})


def _o(renglon, proveedor, precio, marca, hoja=None) -> OfertaExtraida:
    return OfertaExtraida(renglon=renglon, proveedor=proveedor, precio=precio, marca=marca, hoja=hoja)


def _p(renglon, proveedor, precio, marca=SIN_MARCA, incluida=True, hoja=None) -> OfertaProcesada:
    return OfertaProcesada(
        renglon=renglon, proveedor=proveedor, precio=precio, marca=marca, precio_normalizado=precio,
        marca_normalizada=marca or SIN_MARCA, incluida=incluida,
        motivo_exclusion=None if incluida else "alt", hoja=hoja,
    )


def _escenario() -> dict:
    """One block: parsed renglones 1-3, the model read 1, 3 and an invented 4 plus one unreadable
    price without renglon. Real validators find: cobertura 2 (missing) and 4 (not parsed), esquema
    without renglon."""
    bloque = Bloque(
        indice=0, renglones=["1", "2", "3"], contexto="ALFA BETA",
        texto="| 1 | ALFA | 10,00 | Marca Uno |\n| 2 | ALFA | 20,00 | Marca Dos |\n"
              "| 3 | ALFA | 30,00 | Marca Tres |\n| 4 | BETA | 40,00 | Marca Cuatro |",
    )
    resultado = ResultadoBloque(
        bloque=0, renglones=["1", "3", "4"],
        ofertas=[_o("1", "ALFA", "10,00", "Marca Uno"), _o("3", "ALFA", "30,00", "Marca Tres"),
                 _o("4", "BETA", "40,00", "Marca Cuatro")],
        precios_ilegibles=[_o("", "BETA", "consultar", "")],
    )
    ofertas = [_p("1", "ALFA", "10.00", "Marca Uno"), _p("3", "ALFA", "30.00", "Marca Tres"),
               _p("4", "BETA", "40.00", "Marca Cuatro"), _p("3", "BETA", "31.00", incluida=False)]
    return {"perfil": _perfil(), "bloques": [bloque], "resultados": [resultado], "ofertas": ofertas}


class _AgenteFalso:
    """Fake steps of the orchestrator, by document name, installed on its module-level names. The
    fake extraction asks the model (through extractor.get_next_client, as the agent does) for each
    text of "modelo" and, like the real extractor, swallows a failed call. The orchestrator's
    validators and reprocess (task 2.3) are the real ones: a reprocess round r asks the model for
    the texts of "modelo_reproceso"[r] and answers "reproceso"[r] (default: the first reading of
    the requested blocks again); "postproceso" maps the raw offers (default: "ofertas")."""

    def __init__(self, monkeypatch, escenarios: dict):
        self.escenarios = escenarios
        self.actual = None
        self.nombres = []
        self.instrucciones = []
        self.errores_del_modelo = []
        monkeypatch.setattr(parsers, "parse_document_fragmentos", lambda ruta: [])
        monkeypatch.setattr(orquestador, "analizar_estructura", self._analizar)
        monkeypatch.setattr(orquestador, "cortar_en_bloques", lambda fragmentos, perfil: list(self._e()["bloques"]))
        monkeypatch.setattr(orquestador, "extraer_bloques", self._extraer)
        monkeypatch.setattr(orquestador, "aplicar_postproceso", self._postproceso)
        self.pasos = {nombre: getattr(orquestador, nombre) for nombre in PASOS}
        self.rondas = []

    def _postproceso(self, ofertas, perfil, **kw):
        postproceso = self._e().get("postproceso")
        return postproceso(ofertas) if postproceso else list(self._e()["ofertas"])

    def _e(self) -> dict:
        escenario = self.escenarios[self.actual]
        if isinstance(escenario, Exception):
            raise escenario
        return escenario

    def _analizar(self, fragmentos):
        senales = SimpleNamespace(columna_de_marca=None, adjudicaciones=[], precios_5=[])
        return SimpleNamespace(perfil=self._e()["perfil"], senales=senales, huella="h")

    def _extraer(self, bloques, perfil, instrucciones=None, problemas=None, ronda=0, posiciones=None, memoria=None):
        self.rondas.append((ronda, [b.indice for b in bloques]))
        if ronda:
            for texto in self._e().get("modelo_reproceso", {}).get(ronda, []):
                try:
                    extractor.get_next_client().models.generate_content(
                        model=extractor.MODELO_PRINCIPAL, contents=texto, config=extractor._JSON_CONFIG)
                except Exception as exc:  # noqa: BLE001
                    self.errores_del_modelo.append(exc)
            pedidos = {b.indice for b in bloques}
            resultados = self._e().get("reproceso", {}).get(ronda) or [
                r.model_copy(update={"ronda": ronda}) for r in self._e()["resultados"] if r.bloque in pedidos]
            return ResultadoExtraccion(
                resultados=resultados, ofertas=[o for r in resultados for o in r.ofertas],
                problemas=[], capas=(), version_prompt="PROMPT_BASE_V0",
            )
        for texto in self._e().get("modelo", []):
            try:
                extractor.get_next_client().models.generate_content(
                    model=extractor.MODELO_PRINCIPAL, contents=texto, config=extractor._JSON_CONFIG)
            except Exception as exc:  # noqa: BLE001 - the real extractor keeps going too
                self.errores_del_modelo.append(exc)
        resultados = self._e()["resultados"]
        return ResultadoExtraccion(
            resultados=resultados, ofertas=[o for r in resultados for o in r.ofertas],
            problemas=[], capas=(), version_prompt="PROMPT_BASE_V0",
        )

    def procesar(self, copia: Path, nombre: str, trabajo: Path):
        self.nombres.append((copia.name, nombre, trabajo))
        self.actual = nombre
        orquestador.ejecutar(copia)
        return trabajo / "r.json", trabajo / "r.csv"


def _diff(renglon, **otros) -> dict:
    return {"renglon": renglon, "proveedor": "ALFA", "marca": "", "precio": "1.00", **otros}


def _doc_medicion(documento: str, **listas) -> dict:
    vacias = {lista: [] for lista in ("faltantes", "inventadas", "precio_distinto", "marca_distinta",
                                       "columna_corrida")}
    return {"documento": documento, "archivo_salida": f"{documento}.completo.csv",
            "archivo_esperado": f"{documento}.csv", "estado": "ok", **vacias, **listas}


def _corrida(tmp_path: Path, documentos: list[dict], resumen: list[dict] | None = None,
             sin_salida=()) -> tuple[Path, Path]:
    """(reference dir, run dir) with a medicion.json and resumen.json."""
    ref = tmp_path / "ref"
    run_dir = ref / "linea_base" / "20261203-152010"
    run_dir.mkdir(parents=True)
    (run_dir / "medicion.json").write_text(json.dumps({
        "version_medicion": 3, "salida_dir": str(run_dir), "referencia_dir": str(ref),
        "variante": "completo", "total": {}, "por_tamano": {}, "documentos": documentos,
        "sin_salida": list(sin_salida), "sin_esperado": [],
    }), encoding="utf-8")
    (run_dir / "resumen.json").write_text(json.dumps({"archivos": resumen or [], "cache": None}), encoding="utf-8")
    return ref, run_dir


def _original(ref: Path, nombre: str) -> None:
    (ref / nombre).write_bytes(b"original")


def _validar(run_dir, ref, agente, **kw) -> dict:
    return vc.validar(run_dir, ref, kw.pop("cache_dir", ref / "cache_modelo"), procesar=agente.procesar, **kw)


def _por_regla(problemas) -> list[tuple]:
    return [(p["regla"], p["renglon"], p["clasificacion"]) for p in problemas]


# ---------------------------------------------------------------------------
# Capture of the orchestrator's steps (S4)
# ---------------------------------------------------------------------------


def test_capturar_guarda_perfil_bloques_resultados_y_ofertas_y_restaura(monkeypatch):
    agente = _AgenteFalso(monkeypatch, {"a.pdf": _escenario()})
    agente.actual = "a.pdf"
    produccion = orquestador.validar_y_reprocesar

    with vc.capturar() as captura:
        assert orquestador.validar_y_reprocesar is not produccion
        assert all(getattr(orquestador, n) is agente.pasos[n] for n in PASOS)
        orquestador.ejecutar(Path("a.pdf"))

    assert orquestador.validar_y_reprocesar is produccion

    escenario = _escenario()
    assert captura.perfil == escenario["perfil"]
    assert captura.bloques == escenario["bloques"]
    assert captura.resultados == escenario["resultados"]
    assert captura.ofertas == escenario["ofertas"]   # included and excluded
    assert all(getattr(orquestador, n) is agente.pasos[n] for n in PASOS)


def test_capturar_restaura_los_pasos_tambien_con_error(monkeypatch):
    agente = _AgenteFalso(monkeypatch, {"a.pdf": _escenario()})
    produccion = orquestador.validar_y_reprocesar

    with pytest.raises(RuntimeError, match="roto"):
        with vc.capturar():
            raise RuntimeError("roto")

    assert all(getattr(orquestador, n) is agente.pasos[n] for n in PASOS)
    assert orquestador.validar_y_reprocesar is produccion


# ---------------------------------------------------------------------------
# Reprocess (task 2.3, odd/tasks/comparativas-2-3-reproceso.md, parent L4): the final state is validated
# ---------------------------------------------------------------------------


def _procesar(ofertas) -> list[OfertaProcesada]:
    return [_p(o.renglon, o.proveedor, o.precio, o.marca) for o in ofertas]


BLOQUE_1_2 = Bloque(indice=0, renglones=["1", "2"], contexto="ALFA BETA",
                    texto="| 1 | ALFA | 10,00 | Marca Uno |\n| 2 | ALFA | 20,00 | Marca Dos |")
PRIMERA = ResultadoBloque(bloque=0, renglones=["1"], ofertas=[_o("1", "ALFA", "10,00", "Marca Uno")])


def _escenario_reproceso(segunda: ResultadoBloque, **otros) -> dict:
    """The first reading misses renglon 2 (a cobertura error): block 0 is re-extracted."""
    return {"perfil": _perfil(), "bloques": [BLOQUE_1_2], "resultados": [PRIMERA], "ofertas": [],
            "postproceso": _procesar, "reproceso": {1: [segunda]}, **otros}


def test_la_repeticion_valida_la_lectura_que_reemplazo_el_reproceso(monkeypatch, tmp_path):
    ref, run_dir = _corrida(tmp_path, [_doc_medicion("a")], resumen=[{"archivo": "a.pdf", "estado": "ok", "ofertas": 2}])
    _original(ref, "a.pdf")
    segunda = ResultadoBloque(bloque=0, ronda=1, renglones=["1", "2"], ofertas=[
        _o("1", "ALFA", "10,00", "Marca Uno"), _o("2", "ALFA", "20,00", "Marca Dos")])
    agente = _AgenteFalso(monkeypatch, {"a.pdf": _escenario_reproceso(segunda)})
    agente.actual = "a.pdf"

    with vc.capturar() as captura:
        orquestador.ejecutar(Path("a.pdf"))
    [doc] = _validar(run_dir, ref, agente)["documentos"]

    assert agente.rondas[:2] == [(0, [0]), (1, [0])]
    assert captura.resultados == [segunda]
    assert [o.renglon for o in captura.ofertas] == ["1", "2"]
    assert (doc["estado"], doc["ofertas_repeticion"], doc["desfasada"], doc["problemas"]) == ("ok", 2, False, [])


def test_la_repeticion_no_captura_una_lectura_descartada_por_el_reproceso(monkeypatch, tmp_path):
    """Round 1 finds renglon 2 at a price not in the text (a new anclaje warning): the first reading
    stays, and neither the rejected results nor their post-processed offers are validated."""
    ref, run_dir = _corrida(tmp_path, [_doc_medicion("a")], resumen=[{"archivo": "a.pdf", "estado": "ok", "ofertas": 1}])
    _original(ref, "a.pdf")
    descartada = ResultadoBloque(bloque=0, ronda=1, renglones=["1", "2"], ofertas=[
        _o("1", "ALFA", "10,00", "Marca Uno"), _o("2", "ALFA", "99,00", "Marca Dos")])
    agente = _AgenteFalso(monkeypatch, {"a.pdf": _escenario_reproceso(descartada)})
    agente.actual = "a.pdf"

    with vc.capturar() as captura:
        orquestador.ejecutar(Path("a.pdf"))
    [doc] = _validar(run_dir, ref, agente)["documentos"]

    assert (0, [0]) in agente.rondas and (1, [0]) in agente.rondas
    assert captura.resultados == [PRIMERA]
    assert [(o.renglon, o.precio) for o in captura.ofertas] == [("1", "10,00")]
    assert (doc["estado"], doc["ofertas_repeticion"], doc["desfasada"]) == ("ok", 1, False)
    assert _por_regla(doc["problemas"]) == [("cobertura", "2", "falso_positivo")]


def test_capturar_sin_pasos_instalados_restaura_los_de_produccion():
    originales = {n: getattr(orquestador, n) for n in PASOS}

    with vc.capturar():
        pass

    assert {n: getattr(orquestador, n) for n in PASOS} == originales


# ---------------------------------------------------------------------------
# Replay, validators and crossing (S2, S5, S6, S7)
# ---------------------------------------------------------------------------


def test_validar_cruza_los_problemas_con_las_diferencias_de_la_medicion(monkeypatch, tmp_path):
    ref, run_dir = _corrida(
        tmp_path,
        [_doc_medicion("Comp A", faltantes=[_diff("2")], precio_distinto=[
            {"renglon": "03", "proveedor": "ALFA", "precio_esperado": "30.00", "precio_salida": "31.00",
             "marca_esperada": "", "marca_salida": ""}])],
        resumen=[{"archivo": "Comp A.pdf", "estado": "ok", "ofertas": 3}],
    )
    _original(ref, "Comp A.pdf")
    agente = _AgenteFalso(monkeypatch, {"Comp A.pdf": _escenario()})

    reporte = _validar(run_dir, ref, agente)

    assert reporte["corrida"] == str(run_dir)
    assert reporte["cache_dir"] == str(ref / "cache_modelo")
    [doc] = reporte["documentos"]
    assert doc["documento"] == "Comp A"
    assert doc["archivo"] == "Comp A.pdf"
    assert doc["estado"] == "ok"
    assert doc["mensaje"] is None
    assert doc["desfasada"] is False
    assert (doc["ofertas_corrida"], doc["ofertas_repeticion"]) == (3, 3)
    assert doc["reglas"] == {
        "cobertura": {"pass": 0, "fail": 1, "skip": 0},
        "duplicados": {"pass": 1, "fail": 0, "skip": 0},
        "esquema": {"pass": 0, "fail": 1, "skip": 0},
        "anclaje": {"pass": 1, "fail": 0, "skip": 0},
        "proveedor_fuera_de_lista": {"pass": 1, "fail": 0, "skip": 0},
        "escala_precio": {"pass": 0, "fail": 0, "skip": 1},
        "desplazamiento": {"pass": 1, "fail": 0, "skip": 0},
        "columna_corrida": {"pass": 0, "fail": 0, "skip": 1},   # task 2.2d: no provider header in the text
    }
    assert _por_regla(doc["problemas"]) == [
        ("cobertura", "2", "con_diferencia"),
        ("cobertura", "4", "falso_positivo"),
        ("esquema", None, "sin_renglon"),
    ]
    faltante = doc["problemas"][0]
    assert set(faltante) == {"regla", "severidad", "tipo", "bloque", "renglon", "detalle", "clasificacion",
                             "diferencias"}
    assert (faltante["severidad"], faltante["tipo"], faltante["bloque"]) == ("error", "cobertura", 0)
    assert faltante["detalle"] == "Falta el renglón 2 del bloque 0 en el resultado"
    assert faltante["diferencias"] == [{"diferencia": "faltantes", **_diff("2")}]
    assert doc["problemas"][1]["diferencias"] == []
    assert doc["problemas"][2]["diferencias"] == []
    assert doc["no_detectados"] == [{"renglon": "3", "diferencias": [
        {"diferencia": "precio_distinto", "renglon": "03", "proveedor": "ALFA", "precio_esperado": "30.00",
         "precio_salida": "31.00", "marca_esperada": "", "marca_salida": ""}]}]
    assert list(reporte["totales"]) == REGLAS
    assert reporte["totales"]["cobertura"] == {"problemas": 2, "con_diferencia": 1, "falso_positivo": 1,
                                               "sin_renglon": 0, "informativa": False}
    assert reporte["totales"]["esquema"] == {"problemas": 1, "con_diferencia": 0, "falso_positivo": 0,
                                             "sin_renglon": 1, "informativa": False}
    assert reporte["totales"]["anclaje"] == {"problemas": 0, "con_diferencia": 0, "falso_positivo": 0,
                                             "sin_renglon": 0, "informativa": False}


def test_la_repeticion_usa_el_nombre_y_la_copia_de_la_corrida(monkeypatch, tmp_path):
    largo = "L" * 100
    ref, run_dir = _corrida(tmp_path, [_doc_medicion(largo)])
    _original(ref, f"{largo}.XLSX")
    agente = _AgenteFalso(monkeypatch, {lb.nombre_en_pipeline(Path(f"{largo}.XLSX")): _escenario()})

    _validar(run_dir, ref, agente)

    [(copia, nombre, trabajo)] = agente.nombres
    assert nombre == "L" * lb.MAX_STEM + ".XLSX"
    assert copia == "original.xlsx"
    assert ref not in trabajo.parents
    assert (ref / f"{largo}.XLSX").read_bytes() == b"original"


def test_los_validadores_reciben_lo_que_pide_la_spec(monkeypatch, tmp_path):
    """S5: validar_bloque and validar_advertencias_bloque per block with its result (no exentos) and,
    since task 2.8 round 2, the document context (returned and parsed renglones, post-processed
    offers, profile providers); validar_advertencias_ofertas on every post-processed offer with
    (hoja, renglon) -> block index."""
    ref, run_dir = _corrida(tmp_path, [_doc_medicion("a")])
    _original(ref, "a.xlsx")
    perfil = _perfil(layout="proveedores_en_filas")
    bloques = [Bloque(indice=0, texto="x", contexto="", hoja="H1"), Bloque(indice=1, texto="y", contexto="", hoja="H1")]
    resultados = [
        ResultadoBloque(bloque=1, ofertas=[_o("02", "BETA", "2", "m", hoja="H1")]),
        ResultadoBloque(bloque=0, ofertas=[_o("1", "ALFA", "1", "m", hoja="H1"), _o("2", "ALFA", "1", "m", hoja="H1")]),
    ]
    ofertas = [_p("1", "ALFA", "1.00", hoja="H1"), _p("2", "BETA", "2.00", incluida=False, hoja="H1")]
    agente = _AgenteFalso(monkeypatch, {"a.xlsx": {"perfil": perfil, "bloques": bloques, "resultados": resultados,
                                                     "ofertas": ofertas}})
    llamadas = []

    def registrar(nombre, regla):
        def validador(*args, **kwargs):
            llamadas.append((nombre, args, kwargs))
            return [ResultadoRegla(regla=regla, estado="pass", severidad="error")]
        return validador

    monkeypatch.setattr(vc, "validar_bloque", registrar("bloque", "cobertura"))
    monkeypatch.setattr(vc, "validar_advertencias_bloque", registrar("advertencias_bloque", "anclaje"))
    monkeypatch.setattr(vc, "validar_advertencias_ofertas", registrar("advertencias_ofertas", "escala_precio"))
    monkeypatch.setattr(vc, "validar_columnas_corridas", lambda *args, **kwargs: (
        llamadas.append(("columnas_corridas", args, kwargs))
        or ResultadoRegla(regla="columna_corrida", estado="skip", severidad="error", motivo_skip="x")))

    _validar(run_dir, ref, agente)

    documento = ContextoDocumento(devueltos=frozenset({("H1", "1"), ("H1", "2")}), parseados=(),
                                  procesadas=tuple(ofertas), proveedores=("ALFA", "BETA"))
    assert llamadas == [
        ("bloque", (bloques[1], resultados[0], perfil), {"documento": documento}),
        ("advertencias_bloque", (bloques[1], resultados[0], perfil), {"documento": documento}),
        ("columnas_corridas", (bloques[1], resultados[0], perfil), {}),   # task 2.2d
        ("bloque", (bloques[0], resultados[1], perfil), {"documento": documento}),
        ("advertencias_bloque", (bloques[0], resultados[1], perfil), {"documento": documento}),
        ("columnas_corridas", (bloques[0], resultados[1], perfil), {}),
        ("advertencias_ofertas", (ofertas, perfil, {("H1", "2"): 1, ("H1", "1"): 0}), {}),
    ]


def test_s9_s10_s11_la_repeticion_valida_con_el_contexto_del_documento(monkeypatch, tmp_path):
    """Task 2.8 round 2: block 0 lacks renglon 3 that block 1 returned (no cobertura error) and
    BETA's offer excluded for vencimiento is not anchored. S10 was reverted (user L9): duplicados
    still compares an alt of the post-process, so the second ALFA price of renglon 1 is one error."""
    ref, run_dir = _corrida(tmp_path, [_doc_medicion("a")])
    _original(ref, "a.pdf")
    bloques = [Bloque(indice=0, renglones=["1", "2", "3"], texto="| 1 | ALFA | 10,00 |\n| 2 | ALFA | 20,00 |",
                      contexto="ALFA BETA"),
               Bloque(indice=1, renglones=["3"], texto="| 3 | ALFA | 30,00 |", contexto="ALFA BETA")]
    resultados = [
        ResultadoBloque(bloque=0, renglones=["1", "2"], ofertas=[
            _o("1", "ALFA", "10,00", ""), _o("1", "ALFA", "20,00", ""), _o("2", "ALFA", "20,00", ""),
            _o("2", "BETA", "99,00", "")]),
        ResultadoBloque(bloque=1, renglones=["3"], ofertas=[_o("3", "ALFA", "30,00", "")]),
    ]
    ofertas = [_p("1", "ALFA", "10,00", ""), _p("1", "ALFA", "20,00", "", incluida=False), _p("2", "ALFA", "20,00", ""),
               _p("3", "ALFA", "30,00", ""),
               OfertaProcesada(renglon="2", proveedor="BETA", precio="99,00", marca="", precio_normalizado="99.00",
                               marca_normalizada=SIN_MARCA, incluida=False, motivo_exclusion="vencimiento")]
    agente = _AgenteFalso(monkeypatch, {"a.pdf": {"perfil": _perfil(), "bloques": bloques, "resultados": resultados,
                                                     "ofertas": ofertas}})

    [doc] = _validar(run_dir, ref, agente)["documentos"]

    assert doc["estado"] == "ok"
    assert [(p["regla"], p["tipo"], p["bloque"], p["renglon"]) for p in doc["problemas"]] == [
        ("duplicados", "duplicado", 0, "1")]


def _validadores_fijos(monkeypatch, por_bloque: list[Problema], por_ofertas: list[Problema]) -> None:
    monkeypatch.setattr(vc, "validar_bloque", lambda b, r, p, **kw: [
        ResultadoRegla(regla="cobertura", estado="fail" if por_bloque else "pass", severidad="error",
                       problemas=por_bloque),
        ResultadoRegla(regla="duplicados", estado="skip", severidad="error", motivo_skip="x"),
    ])
    monkeypatch.setattr(vc, "validar_advertencias_bloque", lambda b, r, p, **kw: [])
    monkeypatch.setattr(vc, "validar_advertencias_ofertas", lambda o, p, m: [
        ResultadoRegla(regla="desplazamiento", estado="fail" if por_ofertas else "pass", severidad="advertencia",
                       problemas=por_ofertas),
    ])


def _problema(tipo, renglon, severidad="error") -> Problema:
    return Problema(tipo=tipo, severidad=severidad, bloque=0, renglon=renglon, detalle=f"{tipo} {renglon}")


def test_cruce_por_renglon_normalizado_sin_mirar_la_hoja(monkeypatch, tmp_path, capsys):
    diferencias = {
        "inventadas": [_diff("R1")],
        "marca_distinta": [{"renglon": "2.0", "proveedor": "A", "precio": "1.00", "marca_esperada": "X",
                            "marca_salida": "Y"}],
        "columna_corrida": [{"renglon": "7", "proveedor": "B", "precio": "1.00", "proveedor_esperado": "A",
                             "origen": "inventada"}],
    }
    ref, run_dir = _corrida(tmp_path, [_doc_medicion("a", **diferencias)])
    _original(ref, "a.pdf")
    agente = _AgenteFalso(monkeypatch, {"a.pdf": _escenario()})
    _validadores_fijos(
        monkeypatch,
        [_problema("cobertura", "r1"), _problema("cobertura", "02"), _problema("cobertura", "5")],
        [_problema("desplazamiento", None, "advertencia"), _problema("desplazamiento", "2", "advertencia")],
    )

    reporte = _validar(run_dir, ref, agente)

    [doc] = reporte["documentos"]
    assert _por_regla(doc["problemas"]) == [
        ("cobertura", "r1", "con_diferencia"),
        ("cobertura", "02", "con_diferencia"),
        ("cobertura", "5", "falso_positivo"),
        ("desplazamiento", None, "sin_renglon"),
        ("desplazamiento", "2", "con_diferencia"),
    ]
    assert doc["problemas"][0]["diferencias"] == [{"diferencia": "inventadas", **_diff("R1")}]
    assert doc["problemas"][1]["diferencias"] == [{"diferencia": "marca_distinta", **diferencias["marca_distinta"][0]}]
    assert doc["no_detectados"] == [{"renglon": "7", "diferencias": [
        {"diferencia": "columna_corrida", **diferencias["columna_corrida"][0]}]}]
    assert doc["reglas"]["cobertura"] == {"pass": 0, "fail": 1, "skip": 0}
    assert doc["reglas"]["duplicados"] == {"pass": 0, "fail": 0, "skip": 1}
    assert reporte["totales"]["cobertura"] == {"problemas": 3, "con_diferencia": 2, "falso_positivo": 1,
                                               "sin_renglon": 0, "informativa": False}
    assert reporte["totales"]["desplazamiento"] == {"problemas": 2, "con_diferencia": 1, "falso_positivo": 0,
                                                    "sin_renglon": 1, "informativa": False}


def test_desfasada_cuando_la_repeticion_no_da_las_ofertas_de_la_corrida(monkeypatch, tmp_path):
    ref, run_dir = _corrida(
        tmp_path, [_doc_medicion("a"), _doc_medicion("b")],
        resumen=[{"archivo": "a.pdf", "estado": "ok", "ofertas": 5}, {"archivo": "b.pdf", "estado": "ok", "ofertas": 3}],
    )
    _original(ref, "a.pdf")
    _original(ref, "b.pdf")
    agente = _AgenteFalso(monkeypatch, {"a.pdf": _escenario(), "b.pdf": _escenario()})

    reporte = _validar(run_dir, ref, agente)

    por_doc = {d["documento"]: d for d in reporte["documentos"]}
    assert (por_doc["a"]["estado"], por_doc["a"]["desfasada"]) == ("ok", True)
    assert (por_doc["a"]["ofertas_corrida"], por_doc["a"]["ofertas_repeticion"]) == (5, 3)
    assert por_doc["a"]["problemas"]   # reported, not fatal
    assert (por_doc["b"]["estado"], por_doc["b"]["desfasada"]) == ("ok", False)


def test_sin_resumen_las_ofertas_de_la_corrida_salen_de_la_medicion(monkeypatch, tmp_path):
    doc = _doc_medicion("a", ofertas_correctas=2, ofertas_precio_distinto=1, ofertas_inventadas=1)
    ref, run_dir = _corrida(tmp_path, [doc])
    _original(ref, "a.pdf")
    agente = _AgenteFalso(monkeypatch, {"a.pdf": _escenario()})

    [resultado] = _validar(run_dir, ref, agente)["documentos"]

    assert (resultado["ofertas_corrida"], resultado["desfasada"]) == (4, True)


def test_hojas_ignoradas_no_se_validan_ni_cuentan(monkeypatch, tmp_path):
    ref, run_dir = _corrida(tmp_path, [_doc_medicion("libro")],
                            resumen=[{"archivo": "libro.xlsx", "estado": "ok", "ofertas": 1}])
    _original(ref, "libro.xlsx")
    (ref / lb.HOJAS_IGNORADAS).write_text(json.dumps({"libro.xlsx": ["Hoja1"]}), encoding="utf-8")
    bloques = [Bloque(indice=0, texto="x", contexto="", hoja="Hoja1"), Bloque(indice=1, texto="y", contexto="", hoja="Hoja2")]
    resultados = [ResultadoBloque(bloque=0, ofertas=[_o("1", "ALFA", "1", "m", hoja="Hoja1")]),
                  ResultadoBloque(bloque=1, ofertas=[_o("1", "ALFA", "1", "m", hoja="Hoja2")])]
    ofertas = [_p("1", "ALFA", "1.00", hoja="Hoja1"), _p("1", "ALFA", "1.00", hoja="Hoja2")]
    agente = _AgenteFalso(monkeypatch, {"libro.xlsx": {"perfil": _perfil(), "bloques": bloques,
                                                         "resultados": resultados, "ofertas": ofertas}})
    vistos = []
    monkeypatch.setattr(vc, "validar_bloque", lambda b, r, p, documento: vistos.append(
        ("bloque", b.hoja, sorted(documento.devueltos), [o.hoja for o in documento.procesadas])) or [])
    monkeypatch.setattr(vc, "validar_advertencias_bloque", lambda b, r, p, **kw: [])
    monkeypatch.setattr(vc, "validar_advertencias_ofertas",
                        lambda o, p, m: vistos.append(("ofertas", [x.hoja for x in o], m)) or [])

    [doc] = _validar(run_dir, ref, agente)["documentos"]

    assert vistos == [("bloque", "Hoja2", [("Hoja2", "1")], ["Hoja2"]), ("ofertas", ["Hoja2"], {("Hoja2", "1"): 1})]
    assert (doc["ofertas_corrida"], doc["ofertas_repeticion"], doc["desfasada"]) == (1, 1, False)


# ---------------------------------------------------------------------------
# Cache only (S2, S3)
# ---------------------------------------------------------------------------


def _guardar_respuesta(cache_dir: Path, texto: str) -> None:
    class _Cliente:
        models = None

        def generate_content(self, **kwargs):
            return SimpleNamespace(text='{"renglones": []}', candidates=[SimpleNamespace(finish_reason="STOP")])

    cliente = _Cliente()
    cliente.models = cliente
    lb.ClienteConCache(cliente, lb.CacheModelo(cache_dir)).models.generate_content(
        model=extractor.MODELO_PRINCIPAL, contents=texto, config=extractor._JSON_CONFIG)


def test_un_fallo_de_cache_deja_el_documento_sin_cache_sin_llamar_al_modelo(monkeypatch, tmp_path):
    ref, run_dir = _corrida(tmp_path, [_doc_medicion("a"), _doc_medicion("b")])
    _original(ref, "a.pdf")
    _original(ref, "b.pdf")
    cache_dir = tmp_path / "cache"
    _guardar_respuesta(cache_dir, "bloque guardado")
    produccion = lambda: pytest.fail("en solo caché no se llama al modelo")  # noqa: E731
    monkeypatch.setattr(extractor, "get_next_client", produccion)
    monkeypatch.setattr(analizador, "get_next_client", produccion)
    agente = _AgenteFalso(monkeypatch, {
        "a.pdf": {**_escenario(), "modelo": ["bloque guardado"]},
        "b.pdf": {**_escenario(), "modelo": ["bloque guardado", "bloque nuevo"]},
    })
    antes = sorted(p.name for p in cache_dir.rglob("*") if p.is_file())

    reporte = _validar(run_dir, ref, agente, cache_dir=cache_dir)

    por_doc = {d["documento"]: d for d in reporte["documentos"]}
    assert (por_doc["a"]["estado"], por_doc["a"]["cache_hits"], por_doc["a"]["cache_misses"]) == ("ok", 1, 0)
    b = por_doc["b"]
    assert (b["estado"], b["cache_hits"], b["cache_misses"]) == ("sin_cache", 1, 1)
    assert b["mensaje"] == "1 respuesta(s) del modelo sin caché"
    assert (b["problemas"], b["no_detectados"], b["reglas"], b["desfasada"]) == ([], [], {}, None)
    assert [type(e) for e in agente.errores_del_modelo] == [lb.SinCacheError]
    assert sorted(p.name for p in cache_dir.rglob("*") if p.is_file()) == antes
    # Only ok documents count in the totals.
    assert reporte["totales"]["cobertura"]["problemas"] == 2
    assert extractor.get_next_client is produccion and analizador.get_next_client is produccion


def test_un_reproceso_sin_cache_deja_el_documento_sin_cache(monkeypatch, tmp_path):
    ref, run_dir = _corrida(tmp_path, [_doc_medicion("a")])
    _original(ref, "a.pdf")
    cache_dir = tmp_path / "cache"
    _guardar_respuesta(cache_dir, "bloque guardado")
    segunda = ResultadoBloque(bloque=0, ronda=1, renglones=["1", "2"], ofertas=[
        _o("1", "ALFA", "10,00", "Marca Uno"), _o("2", "ALFA", "20,00", "Marca Dos")])
    agente = _AgenteFalso(monkeypatch, {"a.pdf": _escenario_reproceso(
        segunda, modelo=["bloque guardado"], modelo_reproceso={1: ["reproceso del bloque 0"]})})

    [doc] = _validar(run_dir, ref, agente, cache_dir=cache_dir)["documentos"]

    assert (doc["estado"], doc["cache_hits"], doc["cache_misses"]) == ("sin_cache", 1, 1)
    assert [type(e) for e in agente.errores_del_modelo] == [lb.SinCacheError]
    assert (doc["problemas"], doc["reglas"]) == ([], {})


def test_un_fallo_de_cache_que_corta_el_documento_tambien_es_sin_cache(monkeypatch, tmp_path):
    ref, run_dir = _corrida(tmp_path, [_doc_medicion("a")])
    _original(ref, "a.pdf")
    agente = _AgenteFalso(monkeypatch, {"a.pdf": _escenario()})

    def procesar(copia, nombre, trabajo):
        extractor.get_next_client().models.generate_content(model="m", contents="x", config=None)

    [doc] = vc.validar(run_dir, ref, tmp_path / "vacio", procesar=procesar)["documentos"]

    assert (doc["estado"], doc["cache_misses"]) == ("sin_cache", 1)
    assert not agente.nombres


# ---------------------------------------------------------------------------
# Other document states (S8)
# ---------------------------------------------------------------------------


def test_estados_sin_original_error_y_documentos_no_medidos(monkeypatch, tmp_path):
    ref, run_dir = _corrida(
        tmp_path,
        [_doc_medicion("falta"), _doc_medicion("roto"),
         {"documento": "ilegible", "archivo_salida": "ilegible.completo.csv", "archivo_esperado": "ilegible.csv",
          "estado": "error", "error": "faltan columnas precio"}],
        sin_salida=["caido"],
    )
    _original(ref, "roto.ods")
    _original(ref, "falta.txt")   # not a supported original
    agente = _AgenteFalso(monkeypatch, {"roto.ods": ValueError("parser roto")})

    reporte = _validar(run_dir, ref, agente)

    por_doc = {d["documento"]: d for d in reporte["documentos"]}
    assert (por_doc["falta"]["estado"], por_doc["falta"]["archivo"]) == ("sin_original", None)
    assert por_doc["falta"]["mensaje"] == f"No hay original de falta en {ref}"
    assert (por_doc["roto"]["estado"], por_doc["roto"]["mensaje"]) == ("error", "ValueError: parser roto")
    assert (por_doc["ilegible"]["estado"], por_doc["ilegible"]["mensaje"]) == (
        "error", "la medición no lo midió: faltan columnas precio")
    assert (por_doc["caido"]["estado"], por_doc["caido"]["mensaje"]) == (
        "error", "la corrida no tiene salida para este documento")
    assert all(d["problemas"] == [] and d["desfasada"] is None for d in por_doc.values())
    assert [n for _, n, _ in agente.nombres] == ["roto.ods"]


def test_solo_los_documentos_pedidos(monkeypatch, tmp_path):
    ref, run_dir = _corrida(tmp_path, [_doc_medicion("a"), _doc_medicion("b")])
    _original(ref, "a.pdf")
    _original(ref, "b.pdf")
    agente = _AgenteFalso(monkeypatch, {"a.pdf": _escenario(), "b.pdf": _escenario()})

    reporte = _validar(run_dir, ref, agente, documentos=["b"])

    assert [d["documento"] for d in reporte["documentos"]] == ["b"]
    assert [n for _, n, _ in agente.nombres] == ["b.pdf"]


def test_procesar_agente_fuerza_el_agente_y_restaura_el_entorno(monkeypatch, tmp_path):
    monkeypatch.setenv("COMPARATIVAS_AGENTE", "off")
    vistos = []
    monkeypatch.setattr(lb, "_procesar_real", lambda copia, nombre, trabajo: (
        vistos.append(os.environ["COMPARATIVAS_AGENTE"]) or (tmp_path / "r.json", tmp_path / "r.csv")))

    assert vc._procesar_agente(tmp_path / "c.pdf", "c.pdf", tmp_path) == (tmp_path / "r.json", tmp_path / "r.csv")

    assert vistos == ["on"]
    assert os.environ["COMPARATIVAS_AGENTE"] == "off"


def test_procesar_agente_restaura_el_entorno_con_error(monkeypatch, tmp_path):
    monkeypatch.delenv("COMPARATIVAS_AGENTE", raising=False)
    monkeypatch.setattr(lb, "_procesar_real", lambda *a: (_ for _ in ()).throw(ValueError("x")))

    with pytest.raises(ValueError):
        vc._procesar_agente(tmp_path / "c.pdf", "c.pdf", tmp_path)

    assert "COMPARATIVAS_AGENTE" not in os.environ


# ---------------------------------------------------------------------------
# CLI (S8, S9)
# ---------------------------------------------------------------------------


def test_main_escribe_validacion_json_e_imprime_la_tabla(monkeypatch, tmp_path, capsys):
    ref, run_dir = _corrida(tmp_path, [_doc_medicion("Comp Ñ", faltantes=[_diff("2")])],
                            resumen=[{"archivo": "Comp Ñ.pdf", "estado": "ok", "ofertas": 3}])
    _original(ref, "Comp Ñ.pdf")
    agente = _AgenteFalso(monkeypatch, {"Comp Ñ.pdf": _escenario()})
    monkeypatch.setenv(ENV, str(ref))
    monkeypatch.setattr(vc, "_procesar_agente", agente.procesar)

    assert vc.main([str(run_dir)]) == 0

    texto = (run_dir / "validacion.json").read_text(encoding="utf-8")
    assert '"Comp Ñ"' in texto and "\n  " in texto   # ensure_ascii=False, indent=2
    reporte = json.loads(texto)
    assert reporte["cache_dir"] == str(ref / "cache_modelo")
    assert reporte["documentos"][0]["estado"] == "ok"
    salida = capsys.readouterr().out
    lineas = salida.splitlines()
    assert "regla problemas con_diferencia falso_positivo precision informativa".split() in [l.split() for l in lineas]
    assert "cobertura 2 1 1 50.0%".split() in [l.split() for l in lineas]
    assert "esquema 1 0 0 -".split() in [l.split() for l in lineas]
    assert "anclaje 0 0 0 -".split() in [l.split() for l in lineas]
    assert "escala_precio 0 0 0 - sí".split() in [l.split() for l in lineas]   # task 2.8 S12
    assert "documentos: 1 ok, 0 sin_cache, 0 sin_original, 0 error" in salida
    assert str(run_dir / "validacion.json") in salida


def test_main_salida_cache_dir_y_documento(monkeypatch, tmp_path, capsys):
    ref, run_dir = _corrida(tmp_path, [_doc_medicion("a"), _doc_medicion("b")])
    _original(ref, "a.pdf")
    _original(ref, "b.pdf")
    agente = _AgenteFalso(monkeypatch, {"a.pdf": {**_escenario(), "modelo": ["nuevo"]}, "b.pdf": _escenario()})
    monkeypatch.setenv(ENV, str(ref))
    monkeypatch.setattr(vc, "_procesar_agente", agente.procesar)
    destino = tmp_path / "otra" / "v.json"

    codigo = vc.main([str(run_dir), "--cache-dir", str(tmp_path / "c"), "--salida", str(destino),
                      "--documento", "a"])

    assert codigo == 0   # also with documents left without cache
    reporte = json.loads(destino.read_text(encoding="utf-8"))
    assert reporte["cache_dir"] == str(tmp_path / "c")
    assert [(d["documento"], d["estado"]) for d in reporte["documentos"]] == [("a", "sin_cache")]
    assert not (run_dir / "validacion.json").exists()
    assert "documentos: 0 ok, 1 sin_cache, 0 sin_original, 0 error" in capsys.readouterr().out


@pytest.mark.parametrize("caso", ["sin_carpeta", "sin_medicion"])
def test_main_sin_corrida_o_sin_medicion_corta_con_mensaje(monkeypatch, tmp_path, capsys, caso):
    monkeypatch.setenv(ENV, str(tmp_path))
    run_dir = tmp_path / "corrida"
    if caso == "sin_medicion":
        run_dir.mkdir()

    with pytest.raises(SystemExit) as exc:
        vc.main([str(run_dir)])

    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert str(run_dir) in err
    assert ("no existe" in err) if caso == "sin_carpeta" else ("medicion.json" in err)
    assert not (run_dir / "validacion.json").exists()


def test_main_documento_que_no_esta_en_la_medicion_corta(monkeypatch, tmp_path, capsys):
    ref, run_dir = _corrida(tmp_path, [_doc_medicion("a")])
    monkeypatch.setenv(ENV, str(ref))
    monkeypatch.setattr(vc, "_procesar_agente", lambda *a: pytest.fail("no debe procesar"))

    with pytest.raises(SystemExit) as exc:
        vc.main([str(run_dir), "--documento", "zeta"])

    assert exc.value.code == 2
    assert "zeta" in capsys.readouterr().err
    assert not (run_dir / "validacion.json").exists()


def test_main_sin_variable_de_entorno_corta(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv(ENV, raising=False)
    _, run_dir = _corrida(tmp_path, [])

    with pytest.raises(SystemExit) as exc:
        vc.main([str(run_dir)])

    assert exc.value.code == 2
    assert ENV in capsys.readouterr().err


def test_main_help_usa_la_primera_linea_del_docstring(capsys):
    with pytest.raises(SystemExit) as exc:
        vc.main(["--help"])

    assert exc.value.code == 0
    salida = capsys.readouterr().out
    assert vc.__doc__.splitlines()[0] in " ".join(salida.split())
    assert "--cache-dir" in salida and "--salida" in salida and "--documento" in salida
