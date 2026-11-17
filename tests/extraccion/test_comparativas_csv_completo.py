"""The comparativa CSV holds every offer with a valid price, not only the 3 cheapest
(task 0.9 of comparativas-agente-formatos, DEC-3): renglones in document order, and
within a renglon the offers by ascending price. The top 3 moves to presupuestacion (0.10)."""
import csv
import json
from unittest.mock import patch

import pytest

from services.extraccion import robot_comparativas as rc


def _renglon(renglon, **ofertas) -> dict:
    return {
        "renglon": renglon,
        "proveedores_precios": {
            proveedor: {"precio": precio, "marca": marca} for proveedor, (precio, marca) in ofertas.items()
        },
    }


@pytest.fixture
def pipeline(tmp_path):
    """Real CSV and JSON writing into tmp_path; parser, Gemini and the final move mocked."""
    archivo = tmp_path / "CLI_comparativa.pdf"
    archivo.write_bytes(b"fake pdf")
    with patch("services.extraccion.parsers.parse_document", return_value="## Markdown"), \
         patch.object(rc, "COMPARATIVAS_OUTPUT_BASE", tmp_path / "salida"), \
         patch.object(rc, "_guardar_docling_output"), \
         patch.object(rc, "_extraer_comparativa") as extraer, \
         patch.object(rc, "_mover_a_procesados") as mover:
        yield {"archivo": archivo, "extraer": extraer, "mover": mover, "salida": tmp_path / "salida"}


def _procesar(pipeline, datos: dict) -> list[list[str]]:
    pipeline["extraer"].return_value = datos
    resultado = rc.procesar_comparativa(pipeline["archivo"], "CLI_comparativa.pdf")
    with open(resultado.csv_path, encoding="utf-8", newline="") as f:
        return list(csv.reader(f, delimiter=";"))


def test_the_csv_keeps_every_offer_with_a_valid_price_cheapest_first(pipeline):
    filas = _procesar(pipeline, {"proveedores": [], "renglones": [_renglon(
        "1",
        A=("$1.234,56", "BAYER"), B=("", "GENFAR"), C=("12,5", ""),
        D=("10", "ELEA"), E=("30", "KLONAL"), F=("no cotiza", "X"),
    )]})

    assert filas == [
        ["renglon", "proveedor", "marca", "precio", "cliente"],
        ["1", "D", "ELEA", "10.00", "CLI"],
        ["1", "C", "sin marca", "12.50", "CLI"],
        ["1", "E", "KLONAL", "30.00", "CLI"],
        ["1", "A", "BAYER", "1234.56", "CLI"],
    ]


def test_renglones_keep_document_order_not_lexical_order(pipeline):
    filas = _procesar(pipeline, {"proveedores": [], "renglones": [
        _renglon("12", A=("5", "X")),
        _renglon("3.1", A=("4", "X")),
        _renglon("12-A", A=("3", "X")),
        _renglon("2", A=("2", "X")),
    ]})

    assert [f[0] for f in filas[1:]] == ["12", "3.1", "12-A", "2"]


def test_equal_prices_keep_reading_order(pipeline):
    filas = _procesar(pipeline, {"proveedores": [], "renglones": [_renglon(
        "1", A=("20", "X"), B=("10", "X"), C=("10,00", "X"), D=("10.0", "X"),
    )]})

    assert [f[1] for f in filas[1:]] == ["B", "C", "D", "A"]


def test_a_repeated_renglon_stays_in_its_first_place_and_keeps_the_first_value(pipeline):
    filas = _procesar(pipeline, {"proveedores": [], "renglones": [
        _renglon("7", A=("10", "X")),
        _renglon("8", A=("1", "X")),
        _renglon("7", A=("99", "Y"), B=("5", "Z")),
    ]})

    assert [f[:4] for f in filas[1:]] == [
        ["7", "B", "Z", "5.00"],
        ["7", "A", "X", "10.00"],
        ["8", "A", "X", "1.00"],
    ]


def test_the_csv_and_the_json_hold_the_same_offers(pipeline):
    pipeline["extraer"].return_value = {"proveedores": [], "renglones": [
        _renglon("1", A=("30", "X"), B=("10", "Y"), C=("20", "Z"), D=("40", "W")),
        _renglon("", A=("5", "X")),
    ]}
    resultado = rc.procesar_comparativa(pipeline["archivo"], "CLI_comparativa.pdf")

    with open(resultado.csv_path, encoding="utf-8", newline="") as f:
        csv_ofertas = {tuple(f[k] for k in ("renglon", "proveedor", "marca", "precio"))
                       for f in csv.DictReader(f, delimiter=";")}
    json_ofertas = {tuple(o.values())
                    for o in json.loads(resultado.resultado_path.read_text(encoding="utf-8"))["ofertas"]}
    assert csv_ofertas == json_ofertas
    assert len(csv_ofertas) == 5


def test_no_offer_with_a_valid_price_fails_without_writing_or_moving(pipeline):
    pipeline["extraer"].return_value = {"proveedores": ["A"], "renglones": [_renglon("1", A=("-", "X"))]}

    with pytest.raises(json.JSONDecodeError) as exc:
        rc.procesar_comparativa(pipeline["archivo"], "CLI_comparativa.pdf")

    assert exc.value.msg == "No offer with a valid price in the document"
    assert not pipeline["salida"].exists()
    pipeline["mover"].assert_not_called()


def test_the_extractor_no_longer_has_a_top_3_filter():
    assert not hasattr(rc, "_filtrar_top_3_por_renglon")
