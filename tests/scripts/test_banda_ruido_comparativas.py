"""Tests for scripts/banda_ruido_comparativas.py (task 2.0b)."""

import json
from pathlib import Path

import pytest

from scripts import banda_ruido_comparativas as br


def _doc(nombre: str, correctas: int, marcas: int, inventadas: int, criticos: int,
         esperadas: int = 100, estado: str = "ok") -> dict:
    if estado != "ok":
        return {"documento": nombre, "estado": estado, "error": "no se pudo leer"}
    return {
        "documento": nombre, "estado": "ok", "ofertas_esperadas": esperadas,
        "ofertas_correctas": correctas, "marcas_correctas": marcas,
        "ofertas_inventadas": inventadas, "errores_criticos": criticos,
    }


def _reporte(path: Path, documentos: list[dict], version: int = 3) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version_medicion": version, "documentos": documentos}),
                    encoding="utf-8")
    return path


def _tres(tmp_path: Path) -> list[Path]:
    return [
        _reporte(tmp_path / "r1" / "medicion.json", [_doc("A", 90, 80, 5, 2), _doc("B", 10, 10, 0, 0, 20)]),
        _reporte(tmp_path / "r2" / "medicion.json", [_doc("A", 70, 60, 9, 7), _doc("B", 12, 11, 1, 0, 20)]),
        _reporte(tmp_path / "r3" / "medicion.json", [_doc("A", 85, 85, 1, 0), _doc("B", 11, 9, 0, 1, 20)]),
    ]


def test_minimo_mediana_y_maximo_por_documento(tmp_path, capsys):
    destino = tmp_path / "banda.json"

    codigo = br.main([*map(str, _tres(tmp_path)), "--salida", str(destino)])

    assert codigo == 0
    banda = json.loads(destino.read_text(encoding="utf-8"))
    assert banda["version_medicion"] == 3
    assert len(banda["reportes"]) == 3
    a = next(d for d in banda["documentos"] if d["documento"] == "A")
    assert a["ofertas_esperadas"] == 100
    assert a["corridas"] == 3
    assert a["fallidas"] == 0
    assert a["metricas"] == {
        "ofertas_correctas": {"min": 70, "mediana": 85, "max": 90},
        "marcas_correctas": {"min": 60, "mediana": 80, "max": 85},
        "ofertas_inventadas": {"min": 1, "mediana": 5, "max": 9},
        "errores_criticos": {"min": 0, "mediana": 2, "max": 7},
    }
    out = capsys.readouterr().out
    fila_a = next(linea for linea in out.splitlines() if linea.startswith("A "))
    assert fila_a.split() == ["A", "3", "70/85/90", "60/80/85", "1/5/9", "0/2/7"]
    assert f"Banda guardada en {destino}" in out


def test_carpeta_de_corrida_usa_su_medicion_json(tmp_path):
    reportes = _tres(tmp_path)
    destino = tmp_path / "banda.json"

    codigo = br.main([str(p.parent) for p in reportes] + ["--salida", str(destino)])

    assert codigo == 0
    assert json.loads(destino.read_text(encoding="utf-8"))["documentos"][0]["corridas"] == 3


def test_documento_con_error_en_una_corrida_cuenta_como_fallida(tmp_path):
    reportes = [
        _reporte(tmp_path / "r1.json", [_doc("A", 90, 80, 5, 2)]),
        _reporte(tmp_path / "r2.json", [_doc("A", 0, 0, 0, 0, estado="error")]),
        _reporte(tmp_path / "r3.json", [_doc("A", 80, 70, 3, 1)]),
    ]
    destino = tmp_path / "banda.json"

    assert br.main([*map(str, reportes), "--salida", str(destino)]) == 0

    a = json.loads(destino.read_text(encoding="utf-8"))["documentos"][0]
    assert (a["corridas"], a["fallidas"]) == (2, 1)
    assert a["metricas"]["ofertas_correctas"] == {"min": 80, "mediana": 85, "max": 90}


def test_versiones_de_medicion_distintas_cortan_sin_escribir(tmp_path, capsys):
    reportes = [_reporte(tmp_path / "r1.json", [_doc("A", 1, 1, 0, 0)], version=2),
                _reporte(tmp_path / "r2.json", [_doc("A", 1, 1, 0, 0)], version=3)]
    destino = tmp_path / "banda.json"

    with pytest.raises(SystemExit) as exc:
        br.main([*map(str, reportes), "--salida", str(destino)])

    assert exc.value.code == 2
    assert "version" in capsys.readouterr().err
    assert not destino.exists()


def test_menos_de_dos_reportes_corta(tmp_path, capsys):
    reporte = _reporte(tmp_path / "r1.json", [_doc("A", 1, 1, 0, 0)])

    with pytest.raises(SystemExit) as exc:
        br.main([str(reporte), "--salida", str(tmp_path / "banda.json")])

    assert exc.value.code == 2
    assert "al menos 2" in capsys.readouterr().err
    assert not (tmp_path / "banda.json").exists()


def test_reporte_inexistente_corta_con_mensaje(tmp_path, capsys):
    reporte = _reporte(tmp_path / "r1.json", [_doc("A", 1, 1, 0, 0)])

    with pytest.raises(SystemExit) as exc:
        br.main([str(reporte), str(tmp_path / "no-hay"), "--salida", str(tmp_path / "banda.json")])

    assert exc.value.code == 2
    assert "no-hay" in capsys.readouterr().err
