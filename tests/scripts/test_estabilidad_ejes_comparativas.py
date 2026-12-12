"""Tests for scripts/estabilidad_ejes_comparativas.py (comparativas 3.0, T2, S6). Never calls Gemini:
the parser and the analysis call are replaced by fakes."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import estabilidad_ejes_comparativas as ee


def _perfil(layout="filas", clase="comparativa", marca_en="columna_propia", hojas="una", sin=()):
    """A profile-like object; the axes in `sin` are absent (a PerfilEstructura before T1)."""
    datos = {"layout": layout, "clase_documento": clase, "marca_en": marca_en, "hojas": hojas}
    for eje in sin:
        datos.pop(eje)
    return SimpleNamespace(**datos)


class Fake:
    """Parser and analysis fakes: respuestas maps a document's stem to one answer per run (a profile or an
    exception to raise). The parser returns the copy's path so the analysis knows the document."""

    def __init__(self, respuestas: dict[str, list]):
        self.respuestas = {k: list(v) for k, v in respuestas.items()}
        self.parseos: list[Path] = []
        self.llamadas: list[str] = []

    def parsear(self, ruta: Path):
        self.parseos.append(ruta)
        return [ruta.read_bytes().decode()]   # the stem written by the copy below

    def analizar(self, fragmentos):
        stem = fragmentos[0]
        self.llamadas.append(stem)
        respuesta = self.respuestas[stem].pop(0)
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta


@pytest.fixture
def fake(monkeypatch, tmp_path):
    def instalar(respuestas):
        f = Fake(respuestas)
        monkeypatch.setattr(ee, "_parsear", f.parsear)
        monkeypatch.setattr(ee, "_analizar", f.analizar)
        return f
    return instalar


def _escribir(tmp_path: Path, contenido: dict[str, str]) -> list[Path]:
    """Documents whose bytes are their own stem (read back by Fake.parsear through the work copy)."""
    rutas = []
    for nombre, stem in contenido.items():
        ruta = tmp_path / nombre
        ruta.write_text(stem, encoding="utf-8")
        rutas.append(ruta)
    return rutas


def _correr(tmp_path, args) -> tuple[int, dict]:
    salida = tmp_path / "out" / "reporte.json"
    codigo = ee.main([*map(str, args), "--salida", str(salida)])
    return codigo, json.loads(salida.read_text(encoding="utf-8"))


def test_documento_estable(tmp_path, fake, capsys):
    (doc,) = _escribir(tmp_path, {"A.xlsx": "A"})
    f = fake({"A": [_perfil(), _perfil(), _perfil()]})

    codigo, reporte = _correr(tmp_path, [doc])

    assert codigo == 0
    assert f.llamadas == ["A", "A", "A"]
    assert len(f.parseos) == 1   # parsed once, analysed N times
    (d,) = reporte["documentos"]
    assert d["archivo"] == "A.xlsx"
    assert d["estable"] is True
    assert d["ejes_cambiantes"] == []
    assert d["errores"] == [None, None, None]
    assert d["valores"] == {
        "layout": ["filas"] * 3, "clase_documento": ["comparativa"] * 3,
        "marca_en": ["columna_propia"] * 3, "hojas": ["una"] * 3,
    }
    assert reporte["totales"] == {"documentos": 1, "estables": 1, "inestables": 0, "con_errores": 0}
    out = capsys.readouterr().out
    assert "Estables (1): A.xlsx" in out


def test_eje_que_cambia_entre_corridas(tmp_path, fake, capsys):
    (doc,) = _escribir(tmp_path, {"B.pdf": "B"})
    fake({"B": [_perfil(), _perfil(marca_en="celda_del_precio"), _perfil(hojas="varias_validas")]})

    codigo, reporte = _correr(tmp_path, [doc])

    assert codigo == 0
    (d,) = reporte["documentos"]
    assert d["estable"] is False
    assert d["ejes_cambiantes"] == ["marca_en", "hojas"]
    assert d["valores"]["marca_en"] == ["columna_propia", "celda_del_precio", "columna_propia"]
    assert reporte["totales"] == {"documentos": 1, "estables": 0, "inestables": 1, "con_errores": 0}
    out = capsys.readouterr().out
    assert "Inestables (1):" in out
    assert "B.pdf" in out
    assert "marca_en: columna_propia | celda_del_precio | columna_propia" in out
    assert "hojas: una | una | varias_validas" in out
    assert "layout:" not in out   # only the axes that changed are printed


def test_corrida_fallida_se_registra_y_no_es_estable(tmp_path, fake, capsys):
    a, b = _escribir(tmp_path, {"A.xlsx": "A", "C.xlsx": "C"})
    fake({"A": [_perfil(), _perfil(), _perfil()],
          "C": [_perfil(), RuntimeError("cuota agotada"), _perfil()]})

    codigo, reporte = _correr(tmp_path, [a, b])

    assert codigo == 0
    c = next(d for d in reporte["documentos"] if d["archivo"] == "C.xlsx")
    assert c["estable"] is False
    assert c["errores"] == [None, "RuntimeError: cuota agotada", None]
    assert c["valores"]["layout"] == ["filas", None, "filas"]
    assert c["ejes_cambiantes"] == []   # the successful runs agree
    assert reporte["totales"] == {"documentos": 2, "estables": 1, "inestables": 0, "con_errores": 1}
    out = capsys.readouterr().out
    assert "Con errores (1):" in out
    assert "corrida 2: RuntimeError: cuota agotada" in out


def test_error_de_parseo_se_registra_en_cada_corrida(tmp_path, monkeypatch, fake):
    (doc,) = _escribir(tmp_path, {"D.xlsx": "D"})
    f = fake({})

    def parsear_falla(ruta):
        raise ValueError("archivo ilegible")
    monkeypatch.setattr(ee, "_parsear", parsear_falla)

    codigo, reporte = _correr(tmp_path, [doc])

    assert codigo == 0
    assert f.llamadas == []
    (d,) = reporte["documentos"]
    assert d["estable"] is False
    assert d["errores"] == ["ValueError: archivo ilegible"] * 3
    assert reporte["totales"]["con_errores"] == 1


def test_atributo_faltante_es_none(tmp_path, fake):
    (doc,) = _escribir(tmp_path, {"A.xlsx": "A"})
    fake({"A": [_perfil(sin=("marca_en", "hojas")) for _ in range(3)]})

    codigo, reporte = _correr(tmp_path, [doc])

    assert codigo == 0
    (d,) = reporte["documentos"]
    assert d["valores"]["marca_en"] == [None, None, None]
    assert d["valores"]["hojas"] == [None, None, None]
    assert d["estable"] is True


def test_corridas_respetado(tmp_path, fake):
    (doc,) = _escribir(tmp_path, {"A.xlsx": "A"})
    f = fake({"A": [_perfil()] * 5})

    codigo, reporte = _correr(tmp_path, [doc, "--corridas", "5"])

    assert codigo == 0
    assert f.llamadas == ["A"] * 5
    assert reporte["corridas"] == 5
    assert len(reporte["documentos"][0]["errores"]) == 5
    assert all(len(v) == 5 for v in reporte["documentos"][0]["valores"].values())


def test_forma_del_json_y_carpetas(tmp_path, fake):
    carpeta = tmp_path / "ref"
    carpeta.mkdir()
    _escribir(carpeta, {"B.pdf": "B", "A.xlsx": "A", "notas.txt": "x"})
    (carpeta / "sub").mkdir()
    _escribir(carpeta / "sub", {"Z.xlsx": "Z"})   # only the top level of a folder
    fake({"A": [_perfil()] * 3, "B": [_perfil(layout="columnas"), _perfil(), _perfil()]})

    codigo, reporte = _correr(tmp_path, [carpeta])

    assert codigo == 0
    assert set(reporte) == {"corridas", "ejes", "documentos", "totales"}
    assert reporte["ejes"] == ["layout", "clase_documento", "marca_en", "hojas"]
    assert [d["archivo"] for d in reporte["documentos"]] == ["A.xlsx", "B.pdf"]
    for d in reporte["documentos"]:
        assert set(d) == {"archivo", "ruta", "valores", "estable", "ejes_cambiantes", "errores"}
    assert reporte["totales"] == {"documentos": 2, "estables": 1, "inestables": 1, "con_errores": 0}


def test_el_original_no_se_toca(tmp_path, fake):
    (doc,) = _escribir(tmp_path, {"A.xlsx": "A"})
    f = fake({"A": [_perfil()] * 3})

    _correr(tmp_path, [doc])

    assert f.parseos[0] != doc   # parsed from a short-named work copy
    assert doc.read_text(encoding="utf-8") == "A"


def test_carpeta_de_referencia_por_defecto(tmp_path, monkeypatch, fake):
    _escribir(tmp_path, {"A.xlsx": "A"})
    monkeypatch.setenv(ee.ENV_VAR, str(tmp_path))
    fake({"A": [_perfil()] * 3})
    salida = tmp_path / "r.json"

    assert ee.main(["--salida", str(salida)]) == 0
    assert json.loads(salida.read_text(encoding="utf-8"))["totales"]["documentos"] == 1


@pytest.mark.parametrize("args", [
    ["--corridas", "0"],
    ["--corridas", "x"],
    ["--opcion-que-no-existe"],
])
def test_argumentos_invalidos(tmp_path, fake, args):
    (doc,) = _escribir(tmp_path, {"A.xlsx": "A"})
    f = fake({"A": [_perfil()] * 3})

    with pytest.raises(SystemExit) as exc:
        ee.main([str(doc), *args, "--salida", str(tmp_path / "r.json")])

    assert exc.value.code != 0
    assert f.llamadas == []
    assert not (tmp_path / "r.json").exists()


def test_ruta_inexistente(tmp_path, fake, capsys):
    f = fake({})
    with pytest.raises(SystemExit) as exc:
        ee.main([str(tmp_path / "no_existe.xlsx"), "--salida", str(tmp_path / "r.json")])
    assert exc.value.code == 2
    assert f.llamadas == []
    assert "no_existe.xlsx" in capsys.readouterr().err


def test_sin_documentos(tmp_path, fake, capsys):
    vacia = tmp_path / "vacia"
    vacia.mkdir()
    fake({})
    with pytest.raises(SystemExit) as exc:
        ee.main([str(vacia), "--salida", str(tmp_path / "r.json")])
    assert exc.value.code == 2
    assert "No hay documentos" in capsys.readouterr().err
    assert not (tmp_path / "r.json").exists()


def test_sin_argumentos_ni_variable(tmp_path, monkeypatch, fake, capsys):
    monkeypatch.delenv(ee.ENV_VAR, raising=False)
    fake({})
    with pytest.raises(SystemExit) as exc:
        ee.main(["--salida", str(tmp_path / "r.json")])
    assert exc.value.code == 2
    assert ee.ENV_VAR in capsys.readouterr().err


def test_una_falla_al_borrar_la_copia_no_corta_la_medicion(fake, tmp_path, monkeypatch, capsys):
    # Review R3-001: on Windows a handle left open on the work copy makes the cleanup raise. The leftover
    # folder is named on stderr (second review R2-001/R3-002) and stays inside tmp_path (R3-003).
    fake({"a": [_perfil()] * 3})
    [doc] = _escribir(tmp_path, {"a.pdf": "a"})
    temporal = tmp_path / "temporal"
    temporal.mkdir()
    monkeypatch.setattr(ee.tempfile, "tempdir", str(temporal))
    borradas: list[str] = []

    def rmtree_que_falla(ruta, *_args, **_kwargs):
        borradas.append(str(ruta))
        raise PermissionError("archivo en uso")

    monkeypatch.setattr(ee.shutil, "rmtree", rmtree_que_falla)
    resultado = ee.medir([doc], corridas=3)
    assert resultado["totales"]["estables"] == 1
    assert resultado["documentos"][0]["errores"] == [None, None, None]
    [copia] = list(temporal.iterdir())
    assert borradas == [str(copia)]
    assert f"no se pudo borrar la copia de trabajo {copia}" in capsys.readouterr().err


def test_un_parser_que_no_devuelve_fragmentos_es_un_error_en_cada_corrida(fake, tmp_path, monkeypatch):
    # Review R3-002: a parser returning None (instead of raising) is recorded, never an UnboundLocalError.
    f = fake({"a": [_perfil()] * 2})
    monkeypatch.setattr(ee, "_parsear", lambda _ruta: None)
    [doc] = _escribir(tmp_path, {"a.pdf": "a"})
    resultado = ee.medir([doc], corridas=2)
    documento = resultado["documentos"][0]
    assert documento["errores"] == ["el parser no devolvió fragmentos"] * 2
    assert documento["estable"] is False
    assert resultado["totales"]["con_errores"] == 1
    assert f.llamadas == []
