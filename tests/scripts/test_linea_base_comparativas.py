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
