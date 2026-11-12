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


def _all_data(n_proveedores: int = 5) -> dict:
    return {
        "proveedores": [f"P{i}" for i in range(n_proveedores)],
        "renglones": [
            {
                "renglon": "1",
                "proveedores_precios": {
                    f"P{i}": {"precio": f"{100 - i},50", "marca": f"M{i}"}
                    for i in range(n_proveedores)
                },
            }
        ],
    }


def _fake_procesar(datos_por_archivo: dict):
    """Fake extractor: returns preset data, or raises when the value is an exception."""
    llamadas = []

    def procesar(copia: Path, nombre_original: str, trabajo: Path):
        llamadas.append((copia, nombre_original, trabajo))
        datos = datos_por_archivo[nombre_original]
        if isinstance(datos, Exception):
            raise datos
        md = trabajo / "markdown" / "Salida" / "docling_output" / "cli" / "x.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# parsed", encoding="utf-8")
        top3 = trabajo / "salida" / f"{Path(nombre_original).stem}.csv"
        top3.parent.mkdir(parents=True, exist_ok=True)
        top3.write_text("renglon;proveedor;marca;precio;cliente\n1;P4;M4;96.50;x\n", encoding="utf-8")
        copia.unlink()  # the real pipeline moves the file away
        return datos, top3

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
# Full result (no top-3 cut)
# ---------------------------------------------------------------------------

def test_filas_completas_conserva_mas_de_tres_proveedores():
    filas = lb.filas_completas(_all_data(5))

    assert [f["proveedor"] for f in filas] == ["P0", "P1", "P2", "P3", "P4"]
    assert filas[0] == {"renglon": "1", "proveedor": "P0", "marca": "M0", "precio": "100.50"}


def test_filas_completas_descarta_precio_invalido_y_marca_vacia_queda_sin_marca():
    data = {"renglones": [{"renglon": "2", "proveedores_precios": {
        "A": {"precio": "no cotiza", "marca": "X"},
        "B": {"precio": "$ 1.234,56", "marca": ""},
    }}]}

    assert lb.filas_completas(data) == [
        {"renglon": "2", "proveedor": "B", "marca": "sin marca", "precio": "1234.56"},
    ]


def test_filas_completas_renglon_repetido_conserva_el_primer_valor():
    data = {"renglones": [
        {"renglon": "3", "proveedores_precios": {"A": {"precio": "10", "marca": "X"}}},
        {"renglon": "3", "proveedores_precios": {
            "A": {"precio": "99", "marca": "Y"}, "B": {"precio": "20", "marca": "Z"}}},
    ]}

    assert lb.filas_completas(data) == [
        {"renglon": "3", "proveedor": "A", "marca": "X", "precio": "10.00"},
        {"renglon": "3", "proveedor": "B", "marca": "Z", "precio": "20.00"},
    ]


# ---------------------------------------------------------------------------
# Baseline run
# ---------------------------------------------------------------------------

def test_corrida_no_toca_originales_y_escribe_salidas(tmp_path):
    (tmp_path / "Comp A.PDF").write_bytes(b"pdf-a")
    procesar = _fake_procesar({"Comp A.PDF": _all_data(5)})

    run_dir = lb.correr(tmp_path, procesar=procesar, ahora=AHORA)

    assert run_dir == tmp_path / "linea_base" / "20261112-103000"
    assert (tmp_path / "Comp A.PDF").read_bytes() == b"pdf-a"
    copia, nombre, trabajo = procesar.llamadas[0]
    assert nombre == "Comp A.PDF"
    assert copia.parent != tmp_path and copia.suffix == ".pdf"
    assert tmp_path not in trabajo.parents  # intermediate files stay out of the long OneDrive path
    assert (run_dir / "markdown" / "Comp A.md").read_text(encoding="utf-8") == "# parsed"
    assert len(_leer_csv(run_dir / "Comp A.completo.csv")) == 5
    assert len(_leer_csv(run_dir / "Comp A.top3.csv")) == 1
    assert _leer_csv(tmp_path / "esperado" / "Comp A.csv") == _leer_csv(run_dir / "Comp A.completo.csv")


def test_corrida_no_pisa_un_esperado_existente(tmp_path):
    (tmp_path / "b.xlsx").write_bytes(b"x")
    esperado = tmp_path / "esperado" / "b.csv"
    esperado.parent.mkdir()
    esperado.write_text("corregido a mano\n", encoding="utf-8")

    lb.correr(tmp_path, procesar=_fake_procesar({"b.xlsx": _all_data(2)}), ahora=AHORA)

    assert esperado.read_text(encoding="utf-8") == "corregido a mano\n"


def test_nombre_largo_se_acorta_para_el_pipeline_y_queda_en_el_resumen(tmp_path):
    largo = "L" * 100 + ".xlsx"
    (tmp_path / largo).write_bytes(b"x")
    corto = "L" * lb.MAX_STEM + ".xlsx"
    procesar = _fake_procesar({corto: _all_data(2)})

    run_dir = lb.correr(tmp_path, procesar=procesar, ahora=AHORA)

    assert procesar.llamadas[0][1] == corto
    resumen = json.loads((run_dir / "resumen.json").read_text(encoding="utf-8"))
    assert resumen["archivos"][0]["archivo"] == largo
    assert resumen["archivos"][0]["nombre_en_pipeline"] == corto
    assert (tmp_path / "esperado" / ("L" * 100 + ".csv")).exists()


def test_nombre_corto_no_se_modifica_ni_se_anota(tmp_path):
    (tmp_path / "c.pdf").write_bytes(b"x")
    procesar = _fake_procesar({"c.pdf": _all_data(1)})

    run_dir = lb.correr(tmp_path, procesar=procesar, ahora=AHORA)

    assert procesar.llamadas[0][1] == "c.pdf"
    resumen = json.loads((run_dir / "resumen.json").read_text(encoding="utf-8"))
    assert "nombre_en_pipeline" not in resumen["archivos"][0]


def test_corrida_con_nombres_procesa_solo_esos_archivos(tmp_path):
    (tmp_path / "a.pdf").write_bytes(b"x")
    (tmp_path / "b.xlsx").write_bytes(b"x")
    procesar = _fake_procesar({"b.xlsx": _all_data(2)})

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
        "anda.html": _all_data(3),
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
    assert por_archivo["anda.html"]["ofertas_top3"] == 1
