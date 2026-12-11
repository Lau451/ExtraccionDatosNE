"""Tests for scripts/medir_comparativas.py (extractor output vs expected results)."""

import json
from pathlib import Path

import pytest

from scripts import medir_comparativas as mc

CABECERA = "renglon;proveedor;marca;precio"


def _escribir(path: Path, lineas: list[str], encoding: str = "utf-8") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(("\r\n".join(lineas) + "\r\n").encode(encoding))
    return path


@pytest.fixture
def ref(monkeypatch, tmp_path):
    ref_dir = tmp_path / "ref"
    (ref_dir / "esperado").mkdir(parents=True)
    monkeypatch.setenv("COMPARATIVAS_REFERENCIA_DIR", str(ref_dir))
    return ref_dir


@pytest.fixture
def salida(tmp_path):
    salida_dir = tmp_path / "salida"
    salida_dir.mkdir()
    return salida_dir


def _esperado(ref_dir: Path, stem: str, filas: list[str]) -> None:
    _escribir(ref_dir / "esperado" / f"{stem}.csv", [CABECERA, *filas])


def _medir(capsys, salida_dir: Path, *extra: str) -> tuple[str, list[str]]:
    codigo = mc.main([str(salida_dir), *extra])
    out = capsys.readouterr().out
    assert codigo == 0
    total = [linea for linea in out.splitlines() if linea.startswith("TOTAL")]
    assert len(total) == 1, out
    return out, total[0].split()


def _reporte(salida_dir: Path) -> dict:
    return json.loads((salida_dir / "medicion.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Reference folder resolution
# ---------------------------------------------------------------------------

def test_sin_variable_de_entorno_corta_con_mensaje(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("COMPARATIVAS_REFERENCIA_DIR", raising=False)

    with pytest.raises(SystemExit) as exc:
        mc.main([str(tmp_path)])

    assert exc.value.code == 2
    assert "COMPARATIVAS_REFERENCIA_DIR" in capsys.readouterr().err
    assert not (tmp_path / "medicion.json").exists()


def test_carpeta_inexistente_corta_con_mensaje(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("COMPARATIVAS_REFERENCIA_DIR", str(tmp_path / "no-existe"))

    with pytest.raises(SystemExit) as exc:
        mc.main([str(tmp_path)])

    assert exc.value.code == 2
    assert "no existe" in capsys.readouterr().err
    assert not (tmp_path / "medicion.json").exists()


def test_salida_inexistente_corta_con_mensaje(ref, tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        mc.main([str(tmp_path / "no-hay-salida")])

    assert exc.value.code == 2
    assert "no-hay-salida" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

def test_coincidencia_exacta_da_cien_por_ciento(ref, salida, capsys):
    filas = ["1;Alfa SA;Roemmers;10.50", "1;Beta SRL;sin marca;11.00", "2;Alfa SA;Bago;20.00"]
    _esperado(ref, "doc", filas)
    _escribir(salida / "doc.csv", [CABECERA, *filas])

    out, total = _medir(capsys, salida)

    assert total == ["TOTAL", "2/2", "3/3", "100.0%", "3/3", "100.0%", "0", "0", "0", "0", "0"]
    assert "doc" in out


def test_oferta_faltante(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;X;10.00", "1;Beta;Y;12.00", "2;Alfa;X;5.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Alfa;X;10.00", "2;Alfa;X;5.00"])

    _, total = _medir(capsys, salida)

    assert total == ["TOTAL", "2/2", "2/3", "66.7%", "2/2", "100.0%", "1", "0", "0", "0", "0"]
    doc = _reporte(salida)["documentos"][0]
    assert doc["faltantes"] == [{"renglon": "1", "proveedor": "Beta", "marca": "Y", "precio": "12.00"}]


def test_oferta_inventada(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;X;10.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Alfa;X;10.00", "1;Gamma;Z;9.00", "7;Alfa;X;1.00"])

    _, total = _medir(capsys, salida)

    assert total == ["TOTAL", "1/1", "1/1", "100.0%", "1/1", "100.0%", "0", "2", "0", "0", "0"]
    doc = _reporte(salida)["documentos"][0]
    assert doc["inventadas"] == [
        {"renglon": "1", "proveedor": "Gamma", "marca": "Z", "precio": "9.00"},
        {"renglon": "7", "proveedor": "Alfa", "marca": "X", "precio": "1.00"},
    ]


def test_precio_distinto(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;X;10.00", "2;Alfa;X;5.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Alfa;X;10.01", "2;Alfa;X;5.004"])

    _, total = _medir(capsys, salida)

    assert total == ["TOTAL", "2/2", "1/2", "50.0%", "1/1", "100.0%", "0", "0", "1", "0", "1"]
    doc = _reporte(salida)["documentos"][0]
    assert doc["precio_distinto"] == [{
        "renglon": "1", "proveedor": "Alfa", "precio_esperado": "10.00", "precio_salida": "10.01",
        "marca_esperada": "X", "marca_salida": "X",
    }]


def test_marca_distinta_cuenta_oferta_correcta_y_marca_incorrecta(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;Roemmers;10.00", "2;Alfa;LUAR;5.00", "3;Alfa;sin marca;1.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Alfa;Bago;10.00", "2;Alfa;luar;5.00", "3;Alfa;;1.00"])

    _, total = _medir(capsys, salida)

    assert total == ["TOTAL", "3/3", "3/3", "100.0%", "2/3", "66.7%", "0", "0", "0", "0", "0"]
    doc = _reporte(salida)["documentos"][0]
    assert doc["marca_distinta"] == [{
        "renglon": "1", "proveedor": "Alfa", "precio": "10.00",
        "marca_esperada": "Roemmers", "marca_salida": "Bago",
    }]


def test_renglon_recuperado_con_cualquier_oferta(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;X;10.00", "2;Alfa;X;5.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Otro;X;99.00"])

    _, total = _medir(capsys, salida)

    assert total == ["TOTAL", "1/2", "0/2", "0.0%", "0/0", "-", "2", "1", "0", "0", "0"]


# ---------------------------------------------------------------------------
# Critical errors: shifted columns and wrong prices (task 2.0a)
# ---------------------------------------------------------------------------

def test_columna_corrida_en_renglon_completo_es_precio_distinto_y_critico(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;X;10.00", "1;Beta;Y;12.00", "2;Alfa;X;5.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Alfa;X;12.00", "1;Beta;Y;10.00", "2;Alfa;X;5.00"])

    out, total = _medir(capsys, salida)

    # the two swapped prices stay price mismatches; both are also shifted columns, counted once
    assert total == ["TOTAL", "2/2", "1/3", "33.3%", "1/1", "100.0%", "0", "0", "2", "2", "2"]
    assert "corrida" in out and "critic" in out
    doc = _reporte(salida)["documentos"][0]
    assert doc["ofertas_columna_corrida"] == 2
    assert doc["errores_criticos"] == 2
    assert doc["columna_corrida"] == [
        {"renglon": "1", "proveedor": "Alfa", "precio": "12.00", "proveedor_esperado": "Beta",
         "origen": "precio_distinto"},
        {"renglon": "1", "proveedor": "Beta", "precio": "10.00", "proveedor_esperado": "Alfa",
         "origen": "precio_distinto"},
    ]


def test_columna_corrida_inventada_cuenta_como_critica(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;X;10.00", "1;Beta;Y;12.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Beta;Y;12.00", "1;Gamma;Z;10.00"])

    _, total = _medir(capsys, salida)

    # Alfa's price under Gamma: still one missing and one invented offer, plus a critical shift
    assert total == ["TOTAL", "1/1", "1/2", "50.0%", "1/1", "100.0%", "1", "1", "0", "1", "1"]
    doc = _reporte(salida)["documentos"][0]
    assert doc["columna_corrida"] == [
        {"renglon": "1", "proveedor": "Gamma", "precio": "10.00", "proveedor_esperado": "Alfa",
         "origen": "inventada"},
    ]


def test_precio_de_otro_renglon_o_de_oferta_acertada_no_es_columna_corrida(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;X;10.00", "2;Alfa;X;5.00", "2;Beta;X;7.00"])
    _escribir(salida / "doc.csv", [
        CABECERA, "1;Alfa;X;10.00", "1;Beta;X;10.00", "2;Alfa;X;5.00", "2;Gamma;X;10.00",
    ])

    _, total = _medir(capsys, salida)

    # 1;Beta copies a price already found under Alfa; 2;Gamma copies a price of renglon 1
    assert total == ["TOTAL", "2/2", "2/3", "66.7%", "2/2", "100.0%", "1", "2", "0", "0", "0"]
    assert _reporte(salida)["documentos"][0]["columna_corrida"] == []


def test_un_precio_esperado_explica_una_sola_columna_corrida(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;X;10.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Beta;X;10.00", "1;Gamma;X;10.00"])

    _, total = _medir(capsys, salida)

    assert total[-5:] == ["1", "2", "0", "1", "1"]
    corridas = _reporte(salida)["documentos"][0]["columna_corrida"]
    assert [c["proveedor"] for c in corridas] == ["Beta"]


# ---------------------------------------------------------------------------
# Normalization and tolerant reading
# ---------------------------------------------------------------------------

def test_renglon_con_ceros_o_decimal_coincide(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;X;10.00", "2;Alfa;X;5.00", "a1;Alfa;X;3.00"])
    _escribir(salida / "doc.csv", [CABECERA, "01;Alfa;X;10.00", "2.0;Alfa;X;5.00", " A1 ;Alfa;X;3.00"])

    _, total = _medir(capsys, salida)

    assert total[2] == "3/3"


def test_proveedor_sin_acentos_mayusculas_ni_forma_societaria(ref, salida, capsys):
    _esperado(ref, "doc", ["1;DROGUERÍA SUR S.A.;X;10.00", "2;Pharma  Norte SRL;X;5.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;drogueria sur;X;10.00", "2;PHARMA NORTE S.R.L.;X;5.00"])

    _, total = _medir(capsys, salida)

    assert total[2] == "2/2"


def test_marca_contenida_como_palabras_completas_es_correcta(ref, salida, capsys):
    """Task 1.33e: the output copies the brand cell; it is right when it contains the expected brand
    (normalized) as whole words."""
    _esperado(ref, "doc", ["1;Alfa;JELCO;10.00", "2;Alfa;Química Luar;5.00", "3;Alfa;ELEA;1.00",
                           "4;Alfa;BIOL;2.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Alfa;CATETER INTRAV TEFLON N 24 JELCO;10.00",
                                   "2;Alfa;AMOX 500 QUIMICA  LUAR;5.00", "3;Alfa;ELEANOR;1.00",
                                   "4;Alfa;ATROPINA 1 MG AMP. BIOL C:3938;2.00"])

    _, total = _medir(capsys, salida)

    assert total[4] == "3/4"
    doc = _reporte(salida)["documentos"][0]
    assert doc["marca_distinta"] == [{
        "renglon": "3", "proveedor": "Alfa", "precio": "1.00",
        "marca_esperada": "ELEA", "marca_salida": "ELEANOR",
    }]


def test_sin_marca_solo_coincide_con_sin_marca_o_vacio(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;sin marca;10.00", "2;Alfa;sin marca;5.00", "3;Alfa;JELCO;1.00",
                           "4;Alfa;sin marca;2.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Alfa;CATETER SIN MARCA X;10.00", "2;Alfa;;5.00",
                                   "3;Alfa;sin marca;1.00", "4;Alfa;Sin Marca;2.00"])

    _, total = _medir(capsys, salida)

    assert total[4] == "2/4"
    distintas = _reporte(salida)["documentos"][0]["marca_distinta"]
    assert [(d["renglon"], d["marca_salida"]) for d in distintas] == [
        ("1", "CATETER SIN MARCA X"), ("3", "sin marca")]


def test_emparejado_prefiere_la_salida_que_contiene_la_marca(ref, salida, capsys):
    """Same renglon + proveedor + price twice: the pairing matches the cell containing each brand."""
    _esperado(ref, "doc", ["1;Alfa;ELEA;10.00", "1;Alfa;BAGO;10.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Alfa;IBUPROFENO BAGO;10.00", "1;Alfa;IBUPROFENO ELEA;10.00"])

    _, total = _medir(capsys, salida)

    assert total[4] == "2/2"


def test_marca_sin_acentos(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;Química Montpellier;10.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Alfa;QUIMICA  MONTPELLIER;10.00"])

    _, total = _medir(capsys, salida)

    assert total[4] == "1/1"


def test_coma_decimal_miles_y_delimitador_coma_con_columnas_extra(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;X;1234.56", "2;Alfa;X;10.50", "3;Alfa;X;7.00"])
    _escribir(salida / "doc.csv", [
        "Renglon,Proveedor,Marca,Precio,Cliente",
        '1,Alfa,X,"$ 1.234,56",cli',
        '2,Alfa,X,"10,5",cli',
        '3,Alfa,X,"7",cli',
    ])

    _, total = _medir(capsys, salida)

    assert total[2] == "3/3"


def test_archivo_cp1252(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Droguería Ñandú;Bagó;10.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Droguería Ñandú;Bagó;10,00"], encoding="cp1252")

    _, total = _medir(capsys, salida)

    assert total == ["TOTAL", "1/1", "1/1", "100.0%", "1/1", "100.0%", "0", "0", "0", "0", "0"]


def test_claves_duplicadas_se_emparejan_uno_a_uno(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;X;10.00", "1;Alfa;Y;12.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Alfa;X;10.00", "1;Alfa;X;10.00", "1;Alfa;X;10.00"])

    _, total = _medir(capsys, salida)

    # one correct; the second output row pairs with the 12.00 offer; the third is extra
    assert total == ["TOTAL", "1/1", "1/2", "50.0%", "1/1", "100.0%", "0", "1", "1", "0", "1"]


# ---------------------------------------------------------------------------
# File matching and report
# ---------------------------------------------------------------------------

def test_archivos_sin_pareja_se_informan(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;X;10.00"])
    _esperado(ref, "fallo", ["1;Alfa;X;10.00", "2;Beta;Y;5.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Alfa;X;10.00"])
    _escribir(salida / "extra.csv", [CABECERA, "1;Alfa;X;10.00"])

    out, total = _medir(capsys, salida)

    # a document without output counts as fully missing; an output without expected does not count
    assert total[1:4] == ["1/3", "1/3", "33.3%"]
    assert total[-5:] == ["2", "0", "0", "0", "0"]
    assert "sin salida: fallo" in out
    assert "sin esperado: extra.csv" in out
    reporte = _reporte(salida)
    assert reporte["sin_salida"] == ["fallo"]
    assert reporte["sin_esperado"] == ["extra.csv"]


def test_salida_de_linea_base_usa_completo_por_defecto_y_top3_a_pedido(ref, salida, capsys):
    _esperado(ref, "Comp A", ["1;Alfa;X;10.00", "1;Beta;X;11.00"])
    _escribir(salida / "Comp A.completo.csv", [CABECERA, "1;Alfa;X;10.00", "1;Beta;X;11.00"])
    _escribir(salida / "Comp A.top3.csv", [CABECERA + ";cliente", "1;Alfa;X;10.00;Comp A"])
    (salida / "resumen.json").write_text("{}", encoding="utf-8")

    out, total = _medir(capsys, salida)
    assert total[2] == "2/2"
    assert "sin esperado" not in out

    _, total = _medir(capsys, salida, "--variante", "top3")
    assert total[2] == "1/2"


def test_nombre_acortado_coincide_por_prefijo(ref, salida, capsys):
    largo = "Comparativa N 168 Faltas Ocasa MEDICAMENTOS y NUTROTERAPICOS Septiembre"
    _esperado(ref, largo, ["1;Alfa;X;10.00"])
    _escribir(salida / f"{largo[:60].rstrip()}.csv", [CABECERA, "1;Alfa;X;10.00"])

    out, total = _medir(capsys, salida)

    assert total[2] == "1/1"
    assert "sin salida" not in out
    assert _reporte(salida)["documentos"][0]["documento"] == largo


def test_reporte_json_por_documento_y_ruta_elegida(ref, salida, tmp_path, capsys):
    _esperado(ref, "doc", ["1;Alfa;X;10.00", "1;Beta;X;11.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Alfa;X;10.00", "2;Gamma;X;1.00"])
    destino = tmp_path / "otro" / "reporte.json"

    _medir(capsys, salida, "--reporte", str(destino))

    assert not (salida / "medicion.json").exists()
    reporte = json.loads(destino.read_text(encoding="utf-8"))
    doc = reporte["documentos"][0]
    assert doc["documento"] == "doc"
    assert doc["archivo_salida"] == "doc.csv"
    for campo, valor in {
        "renglones_esperados": 1, "renglones_recuperados": 1, "ofertas_esperadas": 2,
        "ofertas_correctas": 1, "marcas_correctas": 1, "ofertas_faltantes": 1,
        "ofertas_inventadas": 1, "ofertas_precio_distinto": 0, "ofertas_columna_corrida": 0,
        "errores_criticos": 0,
    }.items():
        assert doc[campo] == valor, campo
    assert doc["pct_ofertas"] == 50.0
    assert doc["pct_marcas"] == 100.0
    assert [f["proveedor"] for f in doc["faltantes"]] == ["Beta"]
    assert [f["proveedor"] for f in doc["inventadas"]] == ["Gamma"]
    assert reporte["total"]["ofertas_correctas"] == 1


# ---------------------------------------------------------------------------
# Unreadable output, size slices and version (task 2.0a)
# ---------------------------------------------------------------------------

def test_salida_ilegible_cuenta_todas_sus_ofertas_como_faltantes(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;X;10.00"])
    _esperado(ref, "roto", ["1;Alfa;X;10.00", "2;Beta;Y;5.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Alfa;X;10.00"])
    _escribir(salida / "roto.csv", ["renglon;precio", "1;10.00"])

    out, total = _medir(capsys, salida)

    assert total[1:4] == ["1/3", "1/3", "33.3%"]
    assert total[-5:] == ["2", "0", "0", "0", "0"]
    assert "roto" in out and "error: faltan columnas proveedor" in out
    roto = [d for d in _reporte(salida)["documentos"] if d["documento"] == "roto"][0]
    assert roto["estado"] == "error"
    assert roto["ofertas_esperadas"] == 2


def test_esperado_ilegible_queda_fuera_del_total(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;X;10.00"])
    _escribir(ref / "esperado" / "malo.csv", ["renglon;precio", "1;10.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Alfa;X;10.00"])
    _escribir(salida / "malo.csv", [CABECERA, "1;Alfa;X;10.00"])

    out, total = _medir(capsys, salida)

    assert total[2] == "1/1"
    assert "error: faltan columnas proveedor" in out


def test_totales_por_tamano_de_documento(ref, salida, capsys):
    _esperado(ref, "chico", ["1;Alfa;X;10.00"])
    _esperado(ref, "mediano", [f"{i};Alfa;X;1.00" for i in range(1, 202)])
    _esperado(ref, "sin salida", [f"{i};Alfa;X;1.00" for i in range(1, 1002)])
    _escribir(salida / "chico.csv", [CABECERA, "1;Alfa;X;10.00"])
    _escribir(salida / "mediano.csv", [CABECERA, "1;Alfa;X;1.00"])

    out, _ = _medir(capsys, salida)

    por_tamano = _reporte(salida)["por_tamano"]
    assert por_tamano["corto"]["documentos"] == 1
    assert por_tamano["corto"]["ofertas_correctas"] == 1
    assert por_tamano["medio"]["documentos"] == 1
    assert por_tamano["medio"]["ofertas_esperadas"] == 201
    assert por_tamano["medio"]["pct_ofertas"] == 0.5
    assert por_tamano["largo"]["documentos"] == 1
    assert por_tamano["largo"]["ofertas_faltantes"] == 1001
    lineas = out.splitlines()
    assert any(l.startswith("corto (<=200)") for l in lineas)
    assert any(l.startswith("medio (<=1000)") for l in lineas)
    assert any(l.startswith("largo (>1000)") for l in lineas)


def test_reporte_lleva_version_de_medicion(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Alfa;X;10.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Alfa;X;10.00"])

    out, _ = _medir(capsys, salida)

    assert _reporte(salida)["version_medicion"] == mc.VERSION_MEDICION == 3
    assert "version de medicion: 3" in out


def test_las_excluidas_de_la_linea_de_base_no_se_miden(ref, salida, capsys):
    """<stem>.excluidas.csv (linea_base_comparativas, task 1.30) is evidence, not an output."""
    _esperado(ref, "doc", ["1;Alfa;X;10.00"])
    _escribir(salida / "doc.completo.csv", [CABECERA, "1;Alfa;X;10.00"])
    _escribir(salida / "doc.excluidas.csv", ["renglon;proveedor;marca;precio;motivo", "2;Beta;X;5.00;desestimada"])

    out, total = _medir(capsys, salida)

    assert total[4] == "1/1"
    assert "sin esperado" not in out
    assert _reporte(salida)["sin_esperado"] == []


# ---------------------------------------------------------------------------
# Expected offers with no provider name (control set 1.28, "Comparativa med")
# ---------------------------------------------------------------------------

def test_esperado_sin_proveedor_coincide_con_sin_proveedor_numerado_por_precio(ref, salida, capsys):
    _esperado(ref, "doc", ["1;sin proveedor;X;10.00", "1;Sin proveedor;Y;20.00", "2;sin proveedor;X;5.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Sin proveedor 1;Y;20.00", "1;Sin proveedor 2;X;10.00",
                                   "2;Sin proveedor 3;X;5.00", "2;Sin proveedor 1;X;7.00"])

    _, total = _medir(capsys, salida)

    assert total == ["TOTAL", "2/2", "3/3", "100.0%", "3/3", "100.0%", "0", "1", "0", "0", "0"]
    doc = _reporte(salida)["documentos"][0]
    assert doc["inventadas"] == [{"renglon": "2", "proveedor": "Sin proveedor 1", "marca": "X",
                                  "precio": "7.00"}]


def test_esperado_con_proveedor_numerado_sigue_distinguiendo_columnas(ref, salida, capsys):
    _esperado(ref, "doc", ["1;Sin proveedor 1;X;10.00", "1;Sin proveedor 2;X;20.00"])
    _escribir(salida / "doc.csv", [CABECERA, "1;Sin proveedor 1;X;20.00", "1;Sin proveedor 2;X;10.00"])

    _, total = _medir(capsys, salida)

    assert total == ["TOTAL", "1/1", "0/2", "0.0%", "0/0", "-", "0", "0", "2", "2", "2"]


# ---------------------------------------------------------------------------
# Provider aliases per document (presupuestos sueltos S12)
# ---------------------------------------------------------------------------

def _alias(ref_dir: Path, datos) -> None:
    texto = datos if isinstance(datos, str) else json.dumps(datos, ensure_ascii=False)
    (ref_dir / "alias_proveedores.json").write_text(texto, encoding="utf-8")


def _ciafarma(ref_dir: Path, salida_dir: Path) -> None:
    _esperado(ref_dir, "LA 48", ["1;Droguería Ciafarma;X;10.00", "2;Droguería Ciafarma;X;5.00",
                                 "2;Labelec;X;6.00"])
    _escribir(salida_dir / "LA 48.csv", [CABECERA, "1;Compañía Farmacéutica SRL;X;10.00",
                                         "2;COMPANIA FARMACEUTICA S.R.L.;X;5.00", "2;Labelec;X;6.00"])
    _esperado(ref_dir, "otro", ["1;Droguería Ciafarma;X;10.00"])
    _escribir(salida_dir / "otro.csv", [CABECERA, "1;Compañía Farmacéutica SRL;X;10.00"])


def test_alias_de_proveedor_solo_vale_en_su_documento(ref, salida, capsys):
    _ciafarma(ref, salida)
    _alias(ref, {"LA 48": {"Compañía Farmacéutica SRL": "Droguería Ciafarma"}})

    out, total = _medir(capsys, salida)

    docs = {d["documento"]: d for d in _reporte(salida)["documentos"]}
    la48, otro = docs["LA 48"], docs["otro"]
    # the alias matches the output name normalized (case, accents, legal form) and only in LA 48
    assert (la48["ofertas_correctas"], la48["ofertas_inventadas"], la48["ofertas_faltantes"]) == (3, 0, 0)
    assert la48["alias_proveedores"] == {"Compañía Farmacéutica SRL": "Droguería Ciafarma"}
    assert (otro["ofertas_correctas"], otro["ofertas_inventadas"], otro["ofertas_faltantes"]) == (0, 1, 1)
    assert "alias_proveedores" not in otro
    assert total[2] == "3/4"
    assert _reporte(salida)["version_medicion"] == 3


def test_sin_archivo_de_alias_el_reporte_no_cambia(ref, salida, tmp_path, capsys):
    """Without alias_proveedores.json, and with one that names another document, every result of
    the measured documents is byte-identical."""
    _ciafarma(ref, salida)
    out_sin, _ = _medir(capsys, salida)
    sin = (salida / "medicion.json").read_bytes()
    reporte = json.loads(sin)
    assert all("alias_proveedores" not in d for d in reporte["documentos"])
    assert reporte["total"]["ofertas_correctas"] == 1

    _alias(ref, {"no existe": {"Compañía Farmacéutica SRL": "Droguería Ciafarma"}})
    out_otro, _ = _medir(capsys, salida)

    assert (salida / "medicion.json").read_bytes() == sin
    assert out_otro == out_sin


@pytest.mark.parametrize("contenido", [
    "{no es json",
    '["LA 48"]',
    '{"LA 48": ["Compañía Farmacéutica SRL"]}',
    '{"LA 48": {"Compañía Farmacéutica SRL": 3}}',
])
def test_alias_mal_formado_corta_con_mensaje(ref, salida, capsys, contenido):
    _ciafarma(ref, salida)
    _alias(ref, contenido)

    with pytest.raises(SystemExit) as exc:
        mc.main([str(salida)])

    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "alias_proveedores.json" in err
    assert not (salida / "medicion.json").exists()
