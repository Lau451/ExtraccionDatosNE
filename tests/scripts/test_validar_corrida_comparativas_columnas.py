"""validar_corrida_comparativas with the columna_corrida rule and the simulated correction (task 2.2d T2,
S6: odd/tasks/comparativas-2-2d-columnas-corridas.md). Same fake agent as the 2.2c tests: no parser, no
Gemini, no reference files.

Since task 2.2d T5 the orchestrator corrects the shifted offers before the script captures its final
state; the tests of the rule and the simulation turn that correction off (_sin_correccion) to measure
the reading as the model gave it, and one test checks what the script sees with it on."""

import json

from scripts import validar_corrida_comparativas as vc
from services.extraccion.comparativas_agente import orquestador
from services.extraccion.comparativas_agente.correccion_columnas import CorreccionColumnas
from services.extraccion.comparativas_agente.modelos import Bloque, ResultadoBloque
from tests.scripts.test_validar_corrida_comparativas import (
    ENV,
    _AgenteFalso,
    _corrida,
    _doc_medicion,
    _o,
    _original,
    _p,
    _perfil,
    _validar,
)

PROVEEDORES = ["COMARSA", "CENTENARIO", "NUTRI CARE", "NUTRI CARE 5%", "REGIONAL MED", "COMPAÑIA MEDICA", "LIDER",
               "NUEVA ERA", "COMPAÑIA FARMACEUTICA", "BOSCH", "DROG DEL LITORAL"]
CONTEXTO = (
    "| | | | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 |\n"
    "| | 1ª entrega | MEDICAMENTOS | COMARSA | CENTENARIO | NUTRI CARE | NUTRI CARE 5% | REGIONAL MED "
    "| COMPAÑIA MEDICA | LIDER | NUEVA ERA | COMPAÑIA FARMACEUTICA | BOSCH | DROG DEL LITORAL |\n\n"
    "Proveedores: " + "; ".join(PROVEEDORES)
)
FILA_66 = "| 66 | 600 | Isosorbide | 350.79 | 319.8 | | | 295.5 | 334.3 | | 257.82 | | 279.87 | 286.13 |\n"
# The model's reading of r66: two right, five shifted, LIDER at a price no cell has (flagged, nothing to move).
LEIDAS = [("COMARSA", "350.79"), ("CENTENARIO", "319.8"), ("NUTRI CARE 5%", "295.5"), ("REGIONAL MED", "334.3"),
          ("LIDER", "257.82"), ("COMPAÑIA FARMACEUTICA", "279.87"), ("BOSCH", "286.13"), ("LIDER", "999")]
ESPERADO = ("renglon;proveedor;precio;marca\n66;COMARSA;350,79;R\n66;CENTENARIO;319,80;R\n66;REGIONAL MED;295,50;R\n"
            "66;COMPAÑIA MEDICA;334,30;R\n66;NUEVA ERA;257,82;R\n66;BOSCH;279,87;R\n")   # DROG DEL LITORAL missing


def _escenario_corrido() -> dict:
    bloques = [Bloque(indice=0, hoja="Hoja 1", texto=FILA_66, contexto=CONTEXTO, renglones=["66"])]
    resultados = [ResultadoBloque(bloque=0, renglones=["66"], ofertas=[
        _o("66", proveedor, precio, "R", hoja="Hoja 1") for proveedor, precio in LEIDAS])]
    ofertas = [_p("66", proveedor, precio, "R", hoja="Hoja 1") for proveedor, precio in LEIDAS]
    return {"perfil": _perfil(proveedores=PROVEEDORES), "bloques": bloques, "resultados": resultados,
            "ofertas": ofertas}


def _sin_correccion(monkeypatch):
    """The orchestrator without the shifted-column correction (task 2.2d T5): the reading as the model gave it."""
    monkeypatch.setattr(orquestador, "corregir_columnas", lambda bloque, resultado, perfil=None: CorreccionColumnas(resultado))


def _preparar(monkeypatch, tmp_path, esperado=True, corregir=False):
    if not corregir:
        _sin_correccion(monkeypatch)
    corrida = {"renglon": "66", "proveedor": "LIDER", "precio": "257.82", "proveedor_esperado": "NUEVA ERA",
               "origen": "inventada"}
    ref, run_dir = _corrida(tmp_path, [_doc_medicion("a", columna_corrida=[corrida])],
                            resumen=[{"archivo": "a.xlsx", "estado": "ok", "ofertas": len(LEIDAS)}])
    _original(ref, "a.xlsx")
    if esperado:
        (ref / "esperado").mkdir()
        (ref / "esperado" / "a.csv").write_text(ESPERADO, encoding="utf-8")
    return ref, run_dir, _AgenteFalso(monkeypatch, {"a.xlsx": _escenario_corrido()})


def test_la_regla_columna_corrida_corre_por_bloque_y_se_cruza_con_la_medicion(monkeypatch, tmp_path):
    ref, run_dir, agente = _preparar(monkeypatch, tmp_path)

    reporte = _validar(run_dir, ref, agente)

    [doc] = reporte["documentos"]
    assert doc["reglas"]["columna_corrida"] == {"pass": 0, "fail": 1, "skip": 0}
    corridas = [p for p in doc["problemas"] if p["regla"] == "columna_corrida"]
    assert [(p["tipo"], p["severidad"], p["renglon"], p["clasificacion"]) for p in corridas] == [
        ("columna_corrida", "error", "66", "con_diferencia")] * 6
    assert corridas[0]["diferencias"][0]["diferencia"] == "columna_corrida"
    assert reporte["totales"]["columna_corrida"] == {"problemas": 6, "con_diferencia": 6, "falso_positivo": 0,
                                                     "sin_renglon": 0, "informativa": False}


def test_correccion_simulada_mueve_la_oferta_a_la_unica_columna_con_su_precio(monkeypatch, tmp_path):
    ref, run_dir, agente = _preparar(monkeypatch, tmp_path)

    reporte = _validar(run_dir, ref, agente)

    [doc] = reporte["documentos"]
    correccion = doc["correccion"]
    assert {k: v for k, v in correccion.items() if k != "ofertas"} == {
        "esperado": "a.csv", "marcadas": 6, "corregibles": 5, "correctas_antes": 0, "correctas_despues": 4,
        "incorrectas_despues": 1,
    }
    assert correccion["ofertas"] == [
        {"bloque": 0, "renglon": "66", "proveedor": "NUTRI CARE 5%", "precio": "295.5", "destino": "REGIONAL MED",
         "correcta_antes": False, "correcta_despues": True},
        {"bloque": 0, "renglon": "66", "proveedor": "REGIONAL MED", "precio": "334.3", "destino": "COMPAÑIA MEDICA",
         "correcta_antes": False, "correcta_despues": True},
        {"bloque": 0, "renglon": "66", "proveedor": "LIDER", "precio": "257.82", "destino": "NUEVA ERA",
         "correcta_antes": False, "correcta_despues": True},
        {"bloque": 0, "renglon": "66", "proveedor": "COMPAÑIA FARMACEUTICA", "precio": "279.87", "destino": "BOSCH",
         "correcta_antes": False, "correcta_despues": True},
        {"bloque": 0, "renglon": "66", "proveedor": "BOSCH", "precio": "286.13", "destino": "DROG DEL LITORAL",
         "correcta_antes": False, "correcta_despues": False},
        {"bloque": 0, "renglon": "66", "proveedor": "LIDER", "precio": "999", "destino": None,
         "correcta_antes": False, "correcta_despues": None},
    ]
    assert reporte["correccion"] == {"marcadas": 6, "corregibles": 5, "correctas_antes": 0, "correctas_despues": 4,
                                     "incorrectas_despues": 1}


def test_correccion_sin_archivo_esperado_cuenta_marcadas_y_corregibles(monkeypatch, tmp_path):
    ref, run_dir, agente = _preparar(monkeypatch, tmp_path, esperado=False)

    reporte = _validar(run_dir, ref, agente)

    correccion = reporte["documentos"][0]["correccion"]
    assert {k: v for k, v in correccion.items() if k != "ofertas"} == {
        "esperado": None, "marcadas": 6, "corregibles": 5, "correctas_antes": None, "correctas_despues": None,
        "incorrectas_despues": None,
    }
    assert reporte["correccion"] == {"marcadas": 6, "corregibles": 5, "correctas_antes": 0, "correctas_despues": 0,
                                     "incorrectas_despues": 0}


def test_correccion_hacia_un_proveedor_con_columna_5_vale_cualquiera_de_sus_celdas(monkeypatch, tmp_path):
    """34-26 shape: the post-process gives a provider with a 5% column its 5% price (CO-12), so the
    expected file holds that one, not the base price the shifted offer carries."""
    ref, run_dir = _corrida(tmp_path, [_doc_medicion("b")])
    _original(ref, "b.xlsx")
    (ref / "esperado").mkdir()
    (ref / "esperado" / "b.csv").write_text("renglon;proveedor;precio\n9;MEDICAL FARMA;9803,85\n", encoding="utf-8")
    texto = ("| R | INSUMOS | ASOC MUTUAL | MEDICAL FARMA | 5% (NO ADHIERE LEY COMPRE SANTAFESINO) |\n"
             "| 9 | GASA | | 9337 | 9803.85 |\n")
    escenario = {
        "perfil": _perfil(proveedores=["ASOC MUTUAL", "MEDICAL FARMA"]),
        "bloques": [Bloque(indice=0, texto=texto, contexto="", renglones=["9"])],
        "resultados": [ResultadoBloque(bloque=0, renglones=["9"], ofertas=[_o("9", "ASOC MUTUAL", "9337", "")])],
        "ofertas": [_p("9", "ASOC MUTUAL", "9337.00")],
    }
    agente = _AgenteFalso(monkeypatch, {"b.xlsx": escenario})
    _sin_correccion(monkeypatch)

    [doc] = _validar(run_dir, ref, agente)["documentos"]

    [oferta] = doc["correccion"]["ofertas"]
    assert (oferta["destino"], oferta["correcta_antes"], oferta["correcta_despues"]) == ("MEDICAL FARMA", False, True)


def test_main_imprime_la_correccion_simulada_despues_de_la_tabla(monkeypatch, tmp_path, capsys):
    ref, run_dir, agente = _preparar(monkeypatch, tmp_path)
    monkeypatch.setenv(ENV, str(ref))
    monkeypatch.setattr(vc, "_procesar_agente", agente.procesar)

    assert vc.main([str(run_dir)]) == 0

    salida = capsys.readouterr().out
    lineas = [linea.split() for linea in salida.splitlines()]
    assert "columna_corrida 6 6 0 100.0%".split() in lineas
    assert ("corrección simulada (columna_corrida): 6 marcadas, 5 corregibles, 4 correctas después, "
            "1 incorrectas después, 0 correctas antes") in salida
    assert "  a: 6 marcadas, 5 corregibles, 4 correctas después, 1 incorrectas después, 0 correctas antes" in salida
    assert salida.index("documentos: 1 ok") < salida.index("corrección simulada")
    reporte = json.loads((run_dir / "validacion.json").read_text(encoding="utf-8"))
    assert reporte["correccion"]["corregibles"] == 5


def test_con_la_correccion_del_agente_la_regla_ve_las_ofertas_ya_movidas(monkeypatch, tmp_path):
    """Task 2.2d T5: the captured final state holds the corrected reading, so only LIDER 999 (no cell
    holds that price) is still flagged, with nothing to move."""
    ref, run_dir, agente = _preparar(monkeypatch, tmp_path, corregir=True)

    reporte = _validar(run_dir, ref, agente)

    [doc] = reporte["documentos"]
    assert doc["estado"] == "ok"
    corridas = [p for p in doc["problemas"] if p["regla"] == "columna_corrida"]
    assert [(p["severidad"], p["renglon"], p["clasificacion"]) for p in corridas] == [("error", "66", "con_diferencia")]
    assert "El precio 999 del proveedor LIDER" in corridas[0]["detalle"]
    correccion = doc["correccion"]
    assert {k: v for k, v in correccion.items() if k != "ofertas"} == {
        "esperado": "a.csv", "marcadas": 1, "corregibles": 0, "correctas_antes": 0, "correctas_despues": 0,
        "incorrectas_despues": 0,
    }
