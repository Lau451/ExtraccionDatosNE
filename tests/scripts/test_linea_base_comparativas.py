"""Tests for scripts/linea_base_comparativas.py (baseline over the reference set)."""

import csv
import json
from datetime import datetime
from pathlib import Path

import pytest

from scripts import linea_base_comparativas as lb

AHORA = datetime(2026, 11, 12, 10, 30, 0)


def _leer_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def _ofertas(n_proveedores: int = 5) -> list[dict]:
    """Offers of renglon 1 in reading order, the most expensive first."""
    return [
        {"renglon": "1", "proveedor": f"P{i}", "marca": f"M{i}", "precio": f"{100 - i}.50"}
        for i in range(n_proveedores)
    ]


def _fake_procesar(ofertas_por_archivo: dict):
    """Fake extractor: writes the full-result JSON and the pipeline CSV (every offer,
    cheapest first) into the work dir, or raises when the value is an exception."""
    llamadas = []

    def procesar(copia: Path, nombre_original: str, trabajo: Path):
        llamadas.append((copia, nombre_original, trabajo))
        ofertas = ofertas_por_archivo[nombre_original]
        if isinstance(ofertas, Exception):
            raise ofertas
        md = trabajo / "markdown" / "Salida" / "docling_output" / "cli" / "x.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# parsed", encoding="utf-8")
        salida = trabajo / "salida" / f"{Path(nombre_original).stem}.csv"
        salida.parent.mkdir(parents=True, exist_ok=True)
        with open(salida, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["renglon", "proveedor", "marca", "precio", "cliente"],
                                    delimiter=";")
            writer.writeheader()
            writer.writerows({**{c: o[c] for c in lb.CAMPOS}, "cliente": "x"}
                             for o in sorted(ofertas, key=lambda o: float(o["precio"])))
        resultado = salida.with_suffix(".json")
        resultado.write_text(json.dumps({"version": 1, "ofertas": ofertas}), encoding="utf-8")
        copia.unlink()  # the real pipeline moves the file away
        return resultado, salida

    procesar.llamadas = llamadas
    return procesar


# ---------------------------------------------------------------------------
# Reference folder resolution
# ---------------------------------------------------------------------------

def test_sin_variable_de_entorno_corta_con_mensaje(monkeypatch, capsys):
    monkeypatch.delenv("COMPARATIVAS_REFERENCIA_DIR", raising=False)

    with pytest.raises(SystemExit) as exc:
        lb.main([])

    assert exc.value.code == 2
    assert "COMPARATIVAS_REFERENCIA_DIR" in capsys.readouterr().err


def test_carpeta_inexistente_corta_con_mensaje(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("COMPARATIVAS_REFERENCIA_DIR", str(tmp_path / "no-existe"))

    with pytest.raises(SystemExit) as exc:
        lb.main([])

    assert exc.value.code == 2
    assert "no existe" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Full result and top 3
# ---------------------------------------------------------------------------

def test_filas_de_resultado_lee_todas_las_ofertas_del_json(tmp_path):
    resultado = tmp_path / "r.json"
    resultado.write_text(json.dumps({"version": 1, "ofertas": [
        {"renglon": "2", "proveedor": "Droguería Sur", "marca": "sin marca", "precio": "1234.56"},
        {"renglon": "1", "proveedor": "A", "marca": "X", "precio": "10.00"},
    ]}, ensure_ascii=False), encoding="utf-8")

    assert lb.filas_de_resultado(resultado) == [
        {"renglon": "2", "proveedor": "Droguería Sur", "marca": "sin marca", "precio": "1234.56"},
        {"renglon": "1", "proveedor": "A", "marca": "X", "precio": "10.00"},
    ]


def test_top3_por_renglon_deja_las_tres_mas_baratas_en_el_orden_de_los_renglones():
    filas = [
        {"renglon": "12", "proveedor": "A", "precio": "40.00", "cliente": "x"},
        {"renglon": "3.1", "proveedor": "A", "precio": "9.00", "cliente": "x"},
        {"renglon": "12", "proveedor": "B", "precio": "10.00", "cliente": "x"},
        {"renglon": "12", "proveedor": "C", "precio": "30.00", "cliente": "x"},
        {"renglon": "12", "proveedor": "D", "precio": "10.00", "cliente": "x"},
        {"renglon": "12", "proveedor": "E", "precio": "20.00", "cliente": "x"},
    ]

    assert [(f["renglon"], f["proveedor"]) for f in lb.top3_por_renglon(filas)] == [
        ("12", "B"), ("12", "D"), ("12", "E"), ("3.1", "A"),
    ]


# ---------------------------------------------------------------------------
# Baseline run
# ---------------------------------------------------------------------------

def test_corrida_no_toca_originales_y_escribe_salidas(tmp_path):
    (tmp_path / "Comp A.PDF").write_bytes(b"pdf-a")
    procesar = _fake_procesar({"Comp A.PDF": _ofertas(5)})

    run_dir = lb.correr(tmp_path, procesar=procesar, ahora=AHORA)

    assert run_dir == tmp_path / "linea_base" / "20261112-103000"
    assert (tmp_path / "Comp A.PDF").read_bytes() == b"pdf-a"
    copia, nombre, trabajo = procesar.llamadas[0]
    assert nombre == "Comp A.PDF"
    assert copia.parent != tmp_path and copia.suffix == ".pdf"
    assert tmp_path not in trabajo.parents  # intermediate files stay out of the long OneDrive path
    assert (run_dir / "markdown" / "Comp A.md").read_text(encoding="utf-8") == "# parsed"
    assert (run_dir / "Comp A.completo.csv").read_bytes() == (
        b"renglon;proveedor;marca;precio\r\n"
        b"1;P0;M0;100.50\r\n1;P1;M1;99.50\r\n1;P2;M2;98.50\r\n1;P3;M3;97.50\r\n1;P4;M4;96.50\r\n"
    )
    assert (run_dir / "Comp A.top3.csv").read_bytes() == (
        b"renglon;proveedor;marca;precio;cliente\r\n"
        b"1;P4;M4;96.50;x\r\n1;P3;M3;97.50;x\r\n1;P2;M2;98.50;x\r\n"
    )
    assert _leer_csv(tmp_path / "esperado" / "Comp A.csv") == _leer_csv(run_dir / "Comp A.completo.csv")
    # The full-result JSON stays in the temporary work dir.
    assert [p.name for p in tmp_path.rglob("*.json")] == ["resumen.json"]


def test_procesar_real_devuelve_el_json_y_el_csv_del_pipeline(monkeypatch, tmp_path):
    from services.extraccion import config
    from services.extraccion import robot_comparativas as rc

    monkeypatch.setenv("OUTPUT_BASE_DIR", "sin-cambios")
    monkeypatch.setattr(rc, "COMPARATIVAS_OUTPUT_BASE", rc.COMPARATIVAS_OUTPUT_BASE)
    monkeypatch.setattr(config, "COMPARATIVAS_OUTPUT_BASE", config.COMPARATIVAS_OUTPUT_BASE)
    monkeypatch.setattr(rc, "DATA_DIR", rc.DATA_DIR)
    llamadas = []

    def procesar_comparativa(copia, nombre_original):
        llamadas.append((copia, nombre_original, rc.COMPARATIVAS_OUTPUT_BASE))
        return rc.ResultadoComparativa(csv_path=tmp_path / "c.csv", resultado_path=tmp_path / "c.json")

    monkeypatch.setattr(rc, "procesar_comparativa", procesar_comparativa)

    assert lb._procesar_real(tmp_path / "copia.pdf", "a.pdf", tmp_path) == (
        tmp_path / "c.json", tmp_path / "c.csv")
    assert llamadas == [(tmp_path / "copia.pdf", "a.pdf", tmp_path / "salida" / "comparativas")]


def test_sin_json_de_resultado_el_archivo_queda_con_error(monkeypatch, tmp_path):
    from services.extraccion import config
    from services.extraccion import robot_comparativas as rc

    monkeypatch.setenv("OUTPUT_BASE_DIR", "sin-cambios")
    monkeypatch.setattr(rc, "COMPARATIVAS_OUTPUT_BASE", rc.COMPARATIVAS_OUTPUT_BASE)
    monkeypatch.setattr(config, "COMPARATIVAS_OUTPUT_BASE", config.COMPARATIVAS_OUTPUT_BASE)
    monkeypatch.setattr(rc, "DATA_DIR", rc.DATA_DIR)
    monkeypatch.setattr(rc, "procesar_comparativa", lambda copia, nombre: rc.ResultadoComparativa(
        csv_path=tmp_path / "c.csv", resultado_path=None))
    (tmp_path / "d.pdf").write_bytes(b"x")

    run_dir = lb.correr(tmp_path, ahora=AHORA)

    resumen = json.loads((run_dir / "resumen.json").read_text(encoding="utf-8"))
    assert resumen["archivos"][0]["estado"] == "error"
    assert resumen["archivos"][0]["error"] == (
        "RuntimeError: El extractor no pudo escribir el JSON de resultado completo."
    )


def test_corrida_no_pisa_un_esperado_existente(tmp_path):
    (tmp_path / "b.xlsx").write_bytes(b"x")
    esperado = tmp_path / "esperado" / "b.csv"
    esperado.parent.mkdir()
    esperado.write_text("corregido a mano\n", encoding="utf-8")

    lb.correr(tmp_path, procesar=_fake_procesar({"b.xlsx": _ofertas(2)}), ahora=AHORA)

    assert esperado.read_text(encoding="utf-8") == "corregido a mano\n"


def test_nombre_largo_se_acorta_para_el_pipeline_y_queda_en_el_resumen(tmp_path):
    largo = "L" * 100 + ".xlsx"
    (tmp_path / largo).write_bytes(b"x")
    corto = "L" * lb.MAX_STEM + ".xlsx"
    procesar = _fake_procesar({corto: _ofertas(2)})

    run_dir = lb.correr(tmp_path, procesar=procesar, ahora=AHORA)

    assert procesar.llamadas[0][1] == corto
    resumen = json.loads((run_dir / "resumen.json").read_text(encoding="utf-8"))
    assert resumen["archivos"][0]["archivo"] == largo
    assert resumen["archivos"][0]["nombre_en_pipeline"] == corto
    assert (tmp_path / "esperado" / ("L" * 100 + ".csv")).exists()


def test_nombre_corto_no_se_modifica_ni_se_anota(tmp_path):
    (tmp_path / "c.pdf").write_bytes(b"x")
    procesar = _fake_procesar({"c.pdf": _ofertas(1)})

    run_dir = lb.correr(tmp_path, procesar=procesar, ahora=AHORA)

    assert procesar.llamadas[0][1] == "c.pdf"
    resumen = json.loads((run_dir / "resumen.json").read_text(encoding="utf-8"))
    assert "nombre_en_pipeline" not in resumen["archivos"][0]


def test_corrida_con_nombres_procesa_solo_esos_archivos(tmp_path):
    (tmp_path / "a.pdf").write_bytes(b"x")
    (tmp_path / "b.xlsx").write_bytes(b"x")
    procesar = _fake_procesar({"b.xlsx": _ofertas(2)})

    run_dir = lb.correr(tmp_path, procesar=procesar, ahora=AHORA, solo=["b.xlsx"])

    assert [nombre for _, nombre, _ in procesar.llamadas] == ["b.xlsx"]
    resumen = json.loads((run_dir / "resumen.json").read_text(encoding="utf-8"))
    assert [r["archivo"] for r in resumen["archivos"]] == ["b.xlsx"]


def test_nombre_pedido_que_no_existe_corta_con_mensaje(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("COMPARATIVAS_REFERENCIA_DIR", str(tmp_path))

    with pytest.raises(SystemExit) as exc:
        lb.main(["no-esta.pdf"])

    assert exc.value.code == 2
    assert "no-esta.pdf" in capsys.readouterr().err
    assert not (tmp_path / "linea_base").exists()


def test_corrida_registra_errores_y_sigue_con_los_demas(tmp_path):
    (tmp_path / "falla.pdf").write_bytes(b"x")
    (tmp_path / "anda.html").write_bytes(b"x")
    (tmp_path / "notas.txt").write_bytes(b"x")
    procesar = _fake_procesar({
        "falla.pdf": ValueError("Gemini cortó la respuesta"),
        "anda.html": _ofertas(3),
    })

    run_dir = lb.correr(tmp_path, procesar=procesar, ahora=AHORA)

    resumen = json.loads((run_dir / "resumen.json").read_text(encoding="utf-8"))
    por_archivo = {r["archivo"]: r for r in resumen["archivos"]}
    assert set(por_archivo) == {"anda.html", "falla.pdf"}
    assert por_archivo["falla.pdf"]["estado"] == "error"
    assert por_archivo["falla.pdf"]["error"] == "ValueError: Gemini cortó la respuesta"
    assert not (tmp_path / "esperado" / "falla.csv").exists()
    assert por_archivo["anda.html"]["estado"] == "ok"
    assert por_archivo["anda.html"]["renglones"] == 1
    assert por_archivo["anda.html"]["ofertas"] == 3
    assert por_archivo["anda.html"]["ofertas_top3"] == 3


# ---------------------------------------------------------------------------
# Ignored sheets (hojas_ignoradas.json, task 1.32)
# ---------------------------------------------------------------------------

def _ofertas_por_hoja() -> list[dict]:
    """Renglon 1 of a two-sheet workbook: three offers of Hoja2, two cheaper ones of Hoja1."""
    return [
        {"renglon": "1", "proveedor": "Proveedor 1", "marca": "sin marca", "precio": "30.00", "hoja": "Hoja2"},
        {"renglon": "1", "proveedor": "Proveedor 2", "marca": "sin marca", "precio": "20.00", "hoja": "Hoja2"},
        {"renglon": "1", "proveedor": "Proveedor 3", "marca": "sin marca", "precio": "10.00", "hoja": "Hoja2"},
        {"renglon": "1", "proveedor": "BOSCH", "marca": "sin marca", "precio": "5.00", "hoja": "Hoja1"},
        {"renglon": "1", "proveedor": "MEC", "marca": "sin marca", "precio": "6.00", "hoja": "Hoja1"},
    ]


def _hojas_ignoradas(ref_dir: Path, contenido) -> None:
    texto = contenido if isinstance(contenido, str) else json.dumps(contenido)
    (ref_dir / lb.HOJAS_IGNORADAS).write_text(texto, encoding="utf-8")


def test_hojas_ignoradas_dejan_fuera_sus_ofertas_y_el_resumen_las_cuenta(tmp_path):
    (tmp_path / "libro.xlsx").write_bytes(b"x")
    (tmp_path / "otro.pdf").write_bytes(b"x")
    _hojas_ignoradas(tmp_path, {"libro.xlsx": ["Hoja1"]})
    procesar = _fake_procesar({"libro.xlsx": _ofertas_por_hoja(), "otro.pdf": _ofertas(4)})

    run_dir = lb.correr(tmp_path, procesar=procesar, ahora=AHORA)

    assert (run_dir / "libro.completo.csv").read_bytes() == (
        b"renglon;proveedor;marca;precio\r\n"
        b"1;Proveedor 1;sin marca;30.00\r\n1;Proveedor 2;sin marca;20.00\r\n1;Proveedor 3;sin marca;10.00\r\n"
    )
    assert (run_dir / "libro.top3.csv").read_bytes() == (
        b"renglon;proveedor;marca;precio;cliente\r\n"
        b"1;Proveedor 3;sin marca;10.00;x\r\n1;Proveedor 2;sin marca;20.00;x\r\n1;Proveedor 1;sin marca;30.00;x\r\n"
    )
    assert _leer_csv(tmp_path / "esperado" / "libro.csv") == _leer_csv(run_dir / "libro.completo.csv")
    resumen = {r["archivo"]: r for r in json.loads((run_dir / "resumen.json").read_text(encoding="utf-8"))["archivos"]}
    assert resumen["libro.xlsx"]["ofertas"] == 3
    assert resumen["libro.xlsx"]["ofertas_top3"] == 3
    assert resumen["libro.xlsx"]["hojas_ignoradas"] == ["Hoja1"]
    assert resumen["libro.xlsx"]["ofertas_ignoradas"] == 2
    # A file not listed keeps today's output and summary.
    assert resumen["otro.pdf"]["ofertas"] == 4
    assert "hojas_ignoradas" not in resumen["otro.pdf"] and "ofertas_ignoradas" not in resumen["otro.pdf"]


def test_sin_hojas_ignoradas_las_ofertas_con_hoja_quedan_todas(tmp_path):
    (tmp_path / "libro.xlsx").write_bytes(b"x")

    run_dir = lb.correr(tmp_path, procesar=_fake_procesar({"libro.xlsx": _ofertas_por_hoja()}), ahora=AHORA)

    assert len(_leer_csv(run_dir / "libro.completo.csv")) == 5
    resumen = json.loads((run_dir / "resumen.json").read_text(encoding="utf-8"))["archivos"][0]
    assert "ofertas_ignoradas" not in resumen


def test_un_resultado_sin_hoja_no_pierde_ofertas_aunque_el_archivo_tenga_hojas_ignoradas(tmp_path):
    """Full results written before task 1.32 have no "hoja": nothing can be traced, nothing is left out."""
    (tmp_path / "libro.xlsx").write_bytes(b"x")
    _hojas_ignoradas(tmp_path, {"libro.xlsx": ["Hoja1"]})

    run_dir = lb.correr(tmp_path, procesar=_fake_procesar({"libro.xlsx": _ofertas(3)}), ahora=AHORA)

    assert len(_leer_csv(run_dir / "libro.completo.csv")) == 3
    assert json.loads((run_dir / "resumen.json").read_text(encoding="utf-8"))["archivos"][0]["ofertas_ignoradas"] == 0


@pytest.mark.parametrize("contenido", [
    "{no es json",
    ["Hoja1"],
    {"libro.xlsx": "Hoja1"},
    {"libro.xlsx": ["Hoja1", 2]},
])
def test_hojas_ignoradas_mal_formado_corta_con_mensaje_antes_de_procesar(monkeypatch, tmp_path, capsys, contenido):
    (tmp_path / "libro.xlsx").write_bytes(b"x")
    _hojas_ignoradas(tmp_path, contenido)
    monkeypatch.setenv("COMPARATIVAS_REFERENCIA_DIR", str(tmp_path))
    monkeypatch.setattr(lb, "_procesar_real", lambda *a: pytest.fail("no debe procesar"))

    with pytest.raises(SystemExit) as exc:
        lb.main([])

    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert lb.HOJAS_IGNORADAS in err and str(tmp_path) in err
    assert not (tmp_path / "linea_base").exists()


# ---------------------------------------------------------------------------
# Excluded offers (task 1.30, FARMACIA diagnosis: keep the evidence of why an offer left)
# ---------------------------------------------------------------------------

def _con_excluidas(procesar, excluidas_por_archivo: dict):
    """Wrap a fake extractor so its full-result JSON also carries "excluidas"."""
    def envuelto(copia: Path, nombre_original: str, trabajo: Path):
        resultado, salida = procesar(copia, nombre_original, trabajo)
        if nombre_original in excluidas_por_archivo:
            datos = json.loads(resultado.read_text(encoding="utf-8"))
            datos["excluidas"] = excluidas_por_archivo[nombre_original]
            resultado.write_text(json.dumps(datos), encoding="utf-8")
        return resultado, salida

    envuelto.llamadas = procesar.llamadas
    return envuelto


def test_las_excluidas_se_guardan_con_su_motivo_y_el_resumen_las_cuenta(tmp_path):
    (tmp_path / "Comp A.PDF").write_bytes(b"pdf-a")
    excluidas = [
        {"renglon": "5", "proveedor": "COMARSA", "marca": "sin marca", "precio": "333.12",
         "motivo_exclusion": "desestimada", "extraida": {"desestimada": True}},
        {"renglon": "7", "proveedor": "VI FARMA", "marca": "ELEA", "precio": "10.00", "motivo_exclusion": "alt"},
    ]
    procesar = _con_excluidas(_fake_procesar({"Comp A.PDF": _ofertas(2)}), {"Comp A.PDF": excluidas})

    run_dir = lb.correr(tmp_path, procesar=procesar, ahora=AHORA)

    assert (run_dir / "Comp A.excluidas.csv").read_bytes() == (
        b"renglon;proveedor;marca;precio;motivo\r\n"
        b"5;COMARSA;sin marca;333.12;desestimada\r\n7;VI FARMA;ELEA;10.00;alt\r\n"
    )
    # The kept offers and the expected draft do not change.
    assert len(_leer_csv(run_dir / "Comp A.completo.csv")) == 2
    assert len(_leer_csv(tmp_path / "esperado" / "Comp A.csv")) == 2
    resumen = json.loads((run_dir / "resumen.json").read_text(encoding="utf-8"))["archivos"][0]
    assert resumen["ofertas"] == 2
    assert resumen["excluidas"] == 2


def test_un_resultado_sin_excluidas_deja_el_archivo_solo_con_encabezado(tmp_path):
    (tmp_path / "Comp A.PDF").write_bytes(b"pdf-a")

    run_dir = lb.correr(tmp_path, procesar=_fake_procesar({"Comp A.PDF": _ofertas(2)}), ahora=AHORA)

    assert (run_dir / "Comp A.excluidas.csv").read_bytes() == b"renglon;proveedor;marca;precio;motivo\r\n"
    resumen = json.loads((run_dir / "resumen.json").read_text(encoding="utf-8"))["archivos"][0]
    assert resumen["excluidas"] == 0


def test_las_excluidas_de_una_hoja_ignorada_quedan_fuera(tmp_path):
    (tmp_path / "libro.xlsx").write_bytes(b"x")
    _hojas_ignoradas(tmp_path, {"libro.xlsx": ["Hoja1"]})
    excluidas = [
        {"renglon": "1", "proveedor": "BOSCH", "marca": "sin marca", "precio": "4.00",
         "motivo_exclusion": "desestimada", "hoja": "Hoja1"},
        {"renglon": "1", "proveedor": "Proveedor 4", "marca": "sin marca", "precio": "9.00",
         "motivo_exclusion": "alt", "hoja": "Hoja2"},
    ]
    procesar = _con_excluidas(_fake_procesar({"libro.xlsx": _ofertas_por_hoja()}), {"libro.xlsx": excluidas})

    run_dir = lb.correr(tmp_path, procesar=procesar, ahora=AHORA)

    assert (run_dir / "libro.excluidas.csv").read_bytes() == (
        b"renglon;proveedor;marca;precio;motivo\r\n1;Proveedor 4;sin marca;9.00;alt\r\n"
    )


# ---------------------------------------------------------------------------
# Model answer cache (task 2.9): measurement runs only, never production
# ---------------------------------------------------------------------------

from types import SimpleNamespace  # noqa: E402

from google.genai import types  # noqa: E402

from services.extraccion import config as config_extraccion  # noqa: E402
from services.extraccion.comparativas_agente import analizador, extractor  # noqa: E402

RESPUESTA_OK = '{"renglones": []}'


def _respuesta(texto: str = RESPUESTA_OK, finish_reason=types.FinishReason.STOP, candidatos: bool = True):
    return SimpleNamespace(
        text=texto, candidates=[SimpleNamespace(finish_reason=finish_reason)] if candidatos else [],
    )


class _ClienteFalso:
    """Stands in for genai.Client: records every generate_content call and answers from a list
    (an exception in the list is raised); with the list exhausted it repeats RESPUESTA_OK."""

    def __init__(self, respuestas=None):
        self.llamadas: list[dict] = []
        self._respuestas = list(respuestas or [])
        self.models = self

    def generate_content(self, **kwargs):
        self.llamadas.append(kwargs)
        respuesta = self._respuestas.pop(0) if self._respuestas else _respuesta()
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta


def _pedir(cliente, contents="prompt base\nbloque 1\ncontexto", model="gemini-x", config=None):
    return cliente.models.generate_content(
        model=model, contents=contents, config=config if config is not None else extractor._JSON_CONFIG,
    )


def _archivos_de_cache(cache_dir: Path) -> list[Path]:
    return sorted(p for p in cache_dir.rglob("*") if p.is_file()) if cache_dir.exists() else []


def test_la_segunda_pregunta_igual_sale_del_cache_sin_llamar_al_modelo(tmp_path):
    interno = _ClienteFalso()
    cache = lb.CacheModelo(tmp_path / "cache")
    cliente = lb.ClienteConCache(interno, cache)

    primera = _pedir(cliente)
    segunda = _pedir(cliente)

    assert len(interno.llamadas) == 1
    assert segunda.text == primera.text == RESPUESTA_OK
    assert "STOP" in str(segunda.candidates[0].finish_reason)
    assert (cache.hits, cache.misses) == (1, 1)
    # Persisted: a new cache over the same folder (the next run) also hits.
    otro_interno = _ClienteFalso()
    otra = lb.CacheModelo(tmp_path / "cache")
    assert _pedir(lb.ClienteConCache(otro_interno, otra)).text == RESPUESTA_OK
    assert otro_interno.llamadas == []
    assert (otra.hits, otra.misses) == (1, 0)


def test_en_un_fallo_el_modelo_recibe_exactamente_la_misma_llamada(tmp_path):
    interno = _ClienteFalso()
    cliente = lb.ClienteConCache(interno, lb.CacheModelo(tmp_path / "cache"))

    _pedir(cliente, contents="hola", model="m1", config=analizador._JSON_CONFIG)

    assert interno.llamadas == [{"model": "m1", "contents": "hola", "config": analizador._JSON_CONFIG}]


@pytest.mark.parametrize("cambio", [
    {"model": "gemini-y"},
    {"config": extractor._JSON_CONFIG_ABIERTO},
    {"config": analizador._JSON_CONFIG},
    {"contents": "prompt base v2\nbloque 1\ncontexto"},   # base prompt text / version
    {"contents": "prompt base\nbloque 2\ncontexto"},      # block text
    {"contents": "prompt base\nbloque 1\notro contexto"},  # block context
])
def test_cualquier_cambio_de_modelo_config_o_pedido_es_un_fallo(tmp_path, cambio):
    interno = _ClienteFalso()
    cache = lb.CacheModelo(tmp_path / "cache")
    cliente = lb.ClienteConCache(interno, cache)
    _pedir(cliente)

    _pedir(cliente, **cambio)

    assert len(interno.llamadas) == 2
    assert (cache.hits, cache.misses) == (0, 2)


def test_un_cambio_de_config_en_un_campo_tambien_es_un_fallo(tmp_path):
    interno = _ClienteFalso()
    cliente = lb.ClienteConCache(interno, lb.CacheModelo(tmp_path / "cache"))
    base = extractor._JSON_CONFIG
    _pedir(cliente, config=base)

    _pedir(cliente, config=base.model_copy(update={"max_output_tokens": 1024}))

    assert len(interno.llamadas) == 2


def test_una_excepcion_del_modelo_no_se_guarda(tmp_path):
    interno = _ClienteFalso([RuntimeError("503 UNAVAILABLE")])
    cache = lb.CacheModelo(tmp_path / "cache")
    cliente = lb.ClienteConCache(interno, cache)

    with pytest.raises(RuntimeError, match="503"):
        _pedir(cliente)

    assert _archivos_de_cache(tmp_path / "cache") == []
    assert _pedir(cliente).text == RESPUESTA_OK
    assert len(interno.llamadas) == 2
    assert (cache.hits, cache.misses) == (0, 2)


@pytest.mark.parametrize("respuesta", [
    _respuesta(finish_reason=types.FinishReason.MAX_TOKENS),
    _respuesta(finish_reason=types.FinishReason.SAFETY),
    _respuesta(candidatos=False),
    _respuesta(texto=""),
    _respuesta(texto="{no es json"),
])
def test_una_respuesta_inutilizable_se_devuelve_pero_no_se_guarda(tmp_path, respuesta):
    interno = _ClienteFalso([respuesta])
    cliente = lb.ClienteConCache(interno, lb.CacheModelo(tmp_path / "cache"))

    assert _pedir(cliente) is respuesta

    assert _archivos_de_cache(tmp_path / "cache") == []
    _pedir(cliente)
    assert len(interno.llamadas) == 2


def test_la_escritura_no_deja_temporales(tmp_path):
    cliente = lb.ClienteConCache(_ClienteFalso(), lb.CacheModelo(tmp_path / "cache"))

    _pedir(cliente)
    _pedir(cliente, contents="otro")

    archivos = _archivos_de_cache(tmp_path / "cache")
    assert len(archivos) == 2
    assert all(p.suffix == ".json" for p in archivos)
    assert all(json.loads(p.read_text(encoding="utf-8"))["text"] == RESPUESTA_OK for p in archivos)


def test_sin_cache_instalado_el_agente_usa_el_cliente_de_produccion():
    """services/ is untouched: without the script's wrapper, both calls use config.get_next_client."""
    assert analizador.get_next_client is config_extraccion.get_next_client
    assert extractor.get_next_client is config_extraccion.get_next_client


def test_sin_cache_las_llamadas_del_agente_van_al_modelo_como_siempre(monkeypatch):
    interno = _ClienteFalso()
    monkeypatch.setattr(extractor, "get_next_client", lambda: interno)
    monkeypatch.setattr(analizador, "get_next_client", lambda: interno)

    assert extractor._llamar_gemini("bloque") == RESPUESTA_OK
    assert extractor._llamar_gemini("bloque") == RESPUESTA_OK
    assert analizador._llamar_gemini("analisis") == RESPUESTA_OK

    assert interno.llamadas == [
        {"model": extractor.MODELO_PRINCIPAL, "contents": "bloque", "config": extractor._JSON_CONFIG},
        {"model": extractor.MODELO_PRINCIPAL, "contents": "bloque", "config": extractor._JSON_CONFIG},
        {"model": analizador.MODELO_PRINCIPAL, "contents": "analisis", "config": analizador._JSON_CONFIG},
    ]


def test_instalar_cache_cubre_el_analisis_y_los_bloques_y_se_desinstala(monkeypatch, tmp_path):
    interno = _ClienteFalso()
    produccion = lambda: interno  # noqa: E731
    monkeypatch.setattr(extractor, "get_next_client", produccion)
    monkeypatch.setattr(analizador, "get_next_client", produccion)
    cache = lb.CacheModelo(tmp_path / "cache")

    with lb.instalar_cache(cache):
        for _ in range(2):
            assert analizador._llamar_gemini("analisis") == RESPUESTA_OK
            assert extractor._llamar_gemini("bloque 1") == RESPUESTA_OK
            assert extractor._llamar_gemini("bloque 1", abierto=True) == RESPUESTA_OK

    assert [ll["contents"] for ll in interno.llamadas] == ["analisis", "bloque 1", "bloque 1"]
    assert (cache.hits, cache.misses) == (3, 3)
    assert extractor.get_next_client is produccion
    assert analizador.get_next_client is produccion


def _procesar_con_modelo(bloques_por_archivo: dict):
    """Fake extractor that asks the model as the agent does (one analysis call, one call per
    block, through the real _llamar_gemini) and then writes a result like _fake_procesar."""
    escribir = _fake_procesar({nombre: _ofertas(2) for nombre in bloques_por_archivo})

    def procesar(copia: Path, nombre_original: str, trabajo: Path):
        analizador._llamar_gemini(f"analisis {nombre_original}")
        for bloque in bloques_por_archivo[nombre_original]:
            extractor._llamar_gemini(f"{nombre_original} {bloque}")
        return escribir(copia, nombre_original, trabajo)

    return procesar


def _con_modelo_falso(monkeypatch) -> _ClienteFalso:
    interno = _ClienteFalso()
    monkeypatch.setattr(extractor, "get_next_client", lambda: interno)
    monkeypatch.setattr(analizador, "get_next_client", lambda: interno)
    return interno


def test_el_resumen_cuenta_hits_y_misses_por_documento_y_en_total(monkeypatch, tmp_path):
    interno = _con_modelo_falso(monkeypatch)
    (tmp_path / "a.pdf").write_bytes(b"x")
    (tmp_path / "b.xlsx").write_bytes(b"x")
    procesar = _procesar_con_modelo({"a.pdf": ["b1", "b2"], "b.xlsx": ["b1"]})
    cache_dir = tmp_path / "cache_modelo"

    primera = lb.correr(tmp_path, procesar=procesar, ahora=AHORA, cache=lb.CacheModelo(cache_dir))
    segunda = lb.correr(tmp_path, procesar=procesar, ahora=datetime(2026, 11, 12, 11, 0, 0),
                        cache=lb.CacheModelo(cache_dir))

    assert len(interno.llamadas) == 5
    r1 = json.loads((primera / "resumen.json").read_text(encoding="utf-8"))
    r2 = json.loads((segunda / "resumen.json").read_text(encoding="utf-8"))
    assert r1["cache"] == {"dir": str(cache_dir), "hits": 0, "misses": 5}
    assert {r["archivo"]: (r["cache_hits"], r["cache_misses"]) for r in r1["archivos"]} == {
        "a.pdf": (0, 3), "b.xlsx": (0, 2)}
    assert r2["cache"] == {"dir": str(cache_dir), "hits": 5, "misses": 0}
    assert {r["archivo"]: (r["cache_hits"], r["cache_misses"]) for r in r2["archivos"]} == {
        "a.pdf": (3, 0), "b.xlsx": (2, 0)}
    # The cache is uninstalled after the run.
    assert extractor.get_next_client() is interno


def test_un_archivo_con_error_tambien_cuenta_sus_llamadas(monkeypatch, tmp_path):
    _con_modelo_falso(monkeypatch)
    (tmp_path / "a.pdf").write_bytes(b"x")

    def procesar(copia, nombre_original, trabajo):
        extractor._llamar_gemini("bloque")
        raise ValueError("post-proceso roto")

    run_dir = lb.correr(tmp_path, procesar=procesar, ahora=AHORA, cache=lb.CacheModelo(tmp_path / "c"))

    resumen = json.loads((run_dir / "resumen.json").read_text(encoding="utf-8"))
    assert resumen["archivos"][0]["estado"] == "error"
    assert (resumen["archivos"][0]["cache_hits"], resumen["archivos"][0]["cache_misses"]) == (0, 1)


def test_correr_sin_cache_no_instala_nada_y_el_resumen_lo_dice(monkeypatch, tmp_path):
    interno = _con_modelo_falso(monkeypatch)
    (tmp_path / "a.pdf").write_bytes(b"x")

    run_dir = lb.correr(tmp_path, procesar=_procesar_con_modelo({"a.pdf": ["b1"]}), ahora=AHORA)

    assert len(interno.llamadas) == 2
    resumen = json.loads((run_dir / "resumen.json").read_text(encoding="utf-8"))
    assert resumen["cache"] is None
    assert "cache_hits" not in resumen["archivos"][0]


def _main_con_modelo_falso(monkeypatch, ref_dir: Path, bloques: dict) -> _ClienteFalso:
    interno = _con_modelo_falso(monkeypatch)
    monkeypatch.setenv("COMPARATIVAS_REFERENCIA_DIR", str(ref_dir))
    monkeypatch.setattr(lb, "_procesar_real", _procesar_con_modelo(bloques))
    for nombre in bloques:
        (ref_dir / nombre).write_bytes(b"x")
    return interno


def _guardar_analisis_previo(cache_dir: Path, nombre: str) -> None:
    """A previous run's answer for nombre's analysis call."""
    lb.ClienteConCache(_ClienteFalso(), lb.CacheModelo(cache_dir)).models.generate_content(
        model=analizador.MODELO_PRINCIPAL, contents=f"analisis {nombre}", config=analizador._JSON_CONFIG)


def test_main_usa_por_defecto_el_cache_de_la_carpeta_de_referencia(monkeypatch, tmp_path):
    _main_con_modelo_falso(monkeypatch, tmp_path, {"a.pdf": ["b1"]})

    assert lb.main([]) == 0

    assert len(_archivos_de_cache(tmp_path / "cache_modelo")) == 2
    resumen = json.loads(next((tmp_path / "linea_base").glob("*/resumen.json")).read_text(encoding="utf-8"))
    assert resumen["cache"] == {"dir": str(tmp_path / "cache_modelo"), "hits": 0, "misses": 2}


def test_main_cache_dir_cambia_la_carpeta_y_lee_lo_guardado(monkeypatch, tmp_path):
    ref = tmp_path / "ref"
    ref.mkdir()
    interno = _main_con_modelo_falso(monkeypatch, ref, {"a.pdf": ["b1"], "b.pdf": ["b1"]})
    otra = tmp_path / "otro_cache"
    _guardar_analisis_previo(otra, "a.pdf")

    assert lb.main(["--cache-dir", str(otra), "a.pdf"]) == 0

    assert [ll["contents"] for ll in interno.llamadas] == ["a.pdf b1"]
    assert not (ref / "cache_modelo").exists()
    assert len(_archivos_de_cache(otra)) == 2


def test_main_sin_cache_no_lee_ni_escribe(monkeypatch, tmp_path):
    interno = _main_con_modelo_falso(monkeypatch, tmp_path, {"a.pdf": ["b1"]})
    cache_dir = tmp_path / "cache_modelo"
    _guardar_analisis_previo(cache_dir, "a.pdf")
    antes = {p: p.read_bytes() for p in _archivos_de_cache(cache_dir)}

    assert lb.main(["--sin-cache"]) == 0

    assert [ll["contents"] for ll in interno.llamadas] == ["analisis a.pdf", "a.pdf b1"]
    assert {p: p.read_bytes() for p in _archivos_de_cache(cache_dir)} == antes
    resumen = json.loads(next((tmp_path / "linea_base").glob("*/resumen.json")).read_text(encoding="utf-8"))
    assert resumen["cache"] is None


def test_main_sin_cache_y_cache_dir_juntos_corta(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("COMPARATIVAS_REFERENCIA_DIR", str(tmp_path))

    with pytest.raises(SystemExit) as exc:
        lb.main(["--sin-cache", "--cache-dir", str(tmp_path / "c")])

    assert exc.value.code == 2
    assert "--sin-cache" in capsys.readouterr().err
    assert not (tmp_path / "linea_base").exists()


def test_main_help_documenta_las_opciones_de_cache(capsys):
    with pytest.raises(SystemExit) as exc:
        lb.main(["--help"])

    assert exc.value.code == 0
    salida = capsys.readouterr().out
    assert "--sin-cache" in salida and "--cache-dir" in salida and "cache_modelo" in salida


# ---------------------------------------------------------------------------
# Cache-only mode (task 2.2c): a miss raises, the wrapped client is never called
# ---------------------------------------------------------------------------


def test_solo_cache_un_acierto_responde_sin_llamar_al_cliente(tmp_path):
    cache_dir = tmp_path / "cache"
    _pedir(lb.ClienteConCache(_ClienteFalso(), lb.CacheModelo(cache_dir)))
    antes = {p: p.read_bytes() for p in _archivos_de_cache(cache_dir)}
    interno = _ClienteFalso()
    cache = lb.CacheModelo(cache_dir)

    respuesta = _pedir(lb.ClienteConCache(interno, cache, solo_cache=True))

    assert respuesta.text == RESPUESTA_OK
    assert "STOP" in str(respuesta.candidates[0].finish_reason)
    assert interno.llamadas == []
    assert (cache.hits, cache.misses) == (1, 0)
    assert {p: p.read_bytes() for p in _archivos_de_cache(cache_dir)} == antes


def test_solo_cache_un_fallo_levanta_sin_cache_y_no_llama_ni_escribe(tmp_path):
    interno = _ClienteFalso()
    cache = lb.CacheModelo(tmp_path / "cache")
    cliente = lb.ClienteConCache(interno, cache, solo_cache=True)

    with pytest.raises(lb.SinCacheError, match="cache_modelo|caché"):
        _pedir(cliente)
    # A call shape the cache does not key is not passed through either.
    with pytest.raises(lb.SinCacheError):
        cliente.models.generate_content(model="m", contents="x", config=None, otro=1)

    assert interno.llamadas == []
    assert (cache.hits, cache.misses) == (0, 1)
    assert _archivos_de_cache(tmp_path / "cache") == []


def test_un_fallo_de_solo_cache_no_se_reintenta_como_limite_de_cuota():
    """The agent's model calls retry errors; a cache miss must read as a generic error (short
    retries), never as quota or rate limit (40 s backoffs)."""
    from services.extraccion.gemini_errors import GeminiAPIError, _classify_gemini_error

    assert _classify_gemini_error(lb.SinCacheError("x" * 64))[0] is GeminiAPIError
    assert _classify_gemini_error(lb.SinCacheError(lb.SinCacheError.__doc__ or ""))[0] is GeminiAPIError


def test_instalar_cache_solo_cache_nunca_pide_el_cliente_de_produccion(monkeypatch, tmp_path):
    cache_dir = tmp_path / "cache"
    _pedir(lb.ClienteConCache(_ClienteFalso(), lb.CacheModelo(cache_dir)),
           model=extractor.MODELO_PRINCIPAL, contents="bloque guardado")
    produccion = lambda: pytest.fail("en solo caché no se pide un cliente de producción")  # noqa: E731
    monkeypatch.setattr(extractor, "get_next_client", produccion)
    monkeypatch.setattr(analizador, "get_next_client", produccion)
    cache = lb.CacheModelo(cache_dir)

    with lb.instalar_cache(cache, solo_cache=True):
        acierto = _pedir(extractor.get_next_client(), model=extractor.MODELO_PRINCIPAL, contents="bloque guardado")
        with pytest.raises(lb.SinCacheError):
            _pedir(analizador.get_next_client(), model=analizador.MODELO_PRINCIPAL, contents="analisis nuevo")

    assert acierto.text == RESPUESTA_OK
    assert (cache.hits, cache.misses) == (1, 1)
    assert extractor.get_next_client is produccion
    assert analizador.get_next_client is produccion


def test_instalar_cache_por_defecto_sigue_leyendo_y_escribiendo(monkeypatch, tmp_path):
    """The existing read+write mode is unchanged: a miss asks the wrapped client and keeps the answer."""
    interno = _con_modelo_falso(monkeypatch)
    cache = lb.CacheModelo(tmp_path / "cache")

    with lb.instalar_cache(cache):
        _pedir(extractor.get_next_client(), contents="nuevo")
        _pedir(extractor.get_next_client(), contents="nuevo")

    assert [ll["contents"] for ll in interno.llamadas] == ["nuevo"]
    assert (cache.hits, cache.misses) == (1, 1)
    assert len(_archivos_de_cache(tmp_path / "cache")) == 1


def test_nombre_en_pipeline_corta_solo_los_nombres_largos():
    assert lb.nombre_en_pipeline(Path("c.pdf")) == "c.pdf"
    assert lb.nombre_en_pipeline(Path("L" * 100 + ".xlsx")) == "L" * lb.MAX_STEM + ".xlsx"


# ---------------------------------------------------------------------------
# Vision calls (odd comparativas-presupuestos-sueltos T2, S6): page images keyed by their bytes
# ---------------------------------------------------------------------------


def _imagen(datos: bytes, mime_type: str = "image/png"):
    return types.Part.from_bytes(data=datos, mime_type=mime_type)


def test_la_clave_de_una_imagen_es_el_hash_de_sus_bytes_y_su_tipo():
    import hashlib

    clave = lambda *partes: lb.CacheModelo.clave("m", [*partes, "prompt"], None)  # noqa: E731

    assert clave(_imagen(b"pagina 1")) == clave(_imagen(b"pagina 1"))
    assert len({clave(_imagen(b"pagina 1")), clave(_imagen(b"pagina 2")), clave(_imagen(b"pagina 1", "image/jpeg")),
                clave(_imagen(b"pagina 1"), _imagen(b"pagina 2"))}) == 4
    esperado = {"inline_data": {"mime_type": "image/png", "sha256": hashlib.sha256(b"pagina 1").hexdigest()}}
    assert lb.CacheModelo.clave("m", [esperado, "prompt"], None) == clave(_imagen(b"pagina 1"))
    # A text-only request keeps the key it had before (the stored answers still hit).
    assert lb.CacheModelo.clave("m", "prompt", None) == hashlib.sha256(json.dumps(
        {"model": "m", "config": None, "contents": "prompt"}, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def test_instalar_cache_cubre_la_lectura_por_vision_y_solo_cache_levanta_en_un_fallo(monkeypatch, tmp_path):
    from services.extraccion.comparativas_agente import lector_vision

    interno = _ClienteFalso([_respuesta('{"presupuestos": []}')])
    produccion = lambda: interno  # noqa: E731
    monkeypatch.setattr(lector_vision, "get_next_client", produccion)
    contenido = [_imagen(b"pagina 1"), "prompt"]
    cache = lb.CacheModelo(tmp_path / "cache")

    with lb.instalar_cache(cache):
        for _ in range(2):
            assert lector_vision._llamar_gemini(contenido) == '{"presupuestos": []}'
    with lb.instalar_cache(cache, solo_cache=True):
        assert lector_vision._llamar_gemini([_imagen(b"pagina 1"), "prompt"]) == '{"presupuestos": []}'
        with pytest.raises(lb.SinCacheError):
            lector_vision.get_next_client().models.generate_content(
                model="m", contents=[_imagen(b"pagina 2"), "prompt"], config=None)

    assert len(interno.llamadas) == 1
    assert (cache.hits, cache.misses) == (2, 2)
    assert lector_vision.get_next_client is produccion
