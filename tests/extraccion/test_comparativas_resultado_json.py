"""The comparativa robot writes the full result (every offer with a valid price and the
warnings) to a JSON next to the CSV (task 0.8 of comparativas-agente-formatos, DEC-3).
Since 0.9 the CSV holds the same offers, sorted by renglon and price."""
import csv
import json
import logging
from unittest.mock import patch

import pytest

from services.extraccion import robot_comparativas as rc

_DATOS = {
    "proveedores": ["Farmex", "Droguería Sur", "Prov C", "Prov D", "Prov E"],
    "renglones": [
        {
            "renglon": "1",
            "proveedores_precios": {
                "Farmex": {"precio": "$1.234,56", "marca": "BAYER"},
                "Droguería Sur": {"precio": "", "marca": "GENFAR"},
                "Prov C": {"precio": "12,5", "marca": ""},
                "Prov D": {"precio": "10", "marca": "ELEA"},
                "Prov E": {"precio": "30", "marca": "KLONAL"},
            },
        },
        {"renglon": "", "proveedores_precios": {"Droguería Sur": {"precio": "20", "marca": "GENFAR"}}},
    ],
    "advertencias": ["No se pudo extraer el bloque 2 de 3."],
}

_JSON_ESPERADO = {
    "version": 1,
    "tipo_documento": "comparativa",
    "archivo": "CLI_comparativa.pdf",
    "cliente": "CLI",
    "proveedores": ["Farmex", "Droguería Sur", "Prov C", "Prov D", "Prov E"],
    "advertencias": ["No se pudo extraer el bloque 2 de 3."],
    "ofertas": [
        {"renglon": "1", "proveedor": "Farmex", "marca": "BAYER", "precio": "1234.56"},
        {"renglon": "1", "proveedor": "Prov C", "marca": "sin marca", "precio": "12.50"},
        {"renglon": "1", "proveedor": "Prov D", "marca": "ELEA", "precio": "10.00"},
        {"renglon": "1", "proveedor": "Prov E", "marca": "KLONAL", "precio": "30.00"},
        {"renglon": "2", "proveedor": "Droguería Sur", "marca": "GENFAR", "precio": "20.00"},
    ],
}


@pytest.fixture
def pipeline(tmp_path):
    """Real CSV and JSON writing into tmp_path; parser, Gemini and the final move mocked."""
    archivo = tmp_path / "CLI_comparativa.pdf"
    archivo.write_bytes(b"fake pdf")
    salida = tmp_path / "salida"
    with patch("services.extraccion.parsers.parse_document", return_value="## Markdown"), \
         patch.object(rc, "COMPARATIVAS_OUTPUT_BASE", salida), \
         patch.object(rc, "_guardar_docling_output"), \
         patch.object(rc, "_extraer_comparativa", return_value=_DATOS), \
         patch.object(rc, "_mover_a_procesados"):
        yield {"archivo": archivo, "salida_cliente": salida / "CLI"}


def _leer_csv(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def test_the_json_holds_every_offer_with_a_valid_price_and_the_warnings(pipeline):
    resultado = rc.procesar_comparativa(pipeline["archivo"], "CLI_comparativa.pdf")

    texto = resultado.resultado_path.read_text(encoding="utf-8")
    assert json.loads(texto) == _JSON_ESPERADO
    assert "Droguería Sur" in texto  # UTF-8, not \u escapes


def test_the_json_lives_next_to_the_csv_with_the_same_name(pipeline):
    resultado = rc.procesar_comparativa(pipeline["archivo"], "CLI_comparativa.pdf")

    assert resultado.csv_path == pipeline["salida_cliente"] / "CLI_comparativa.csv"
    assert resultado.resultado_path == pipeline["salida_cliente"] / "CLI_comparativa.json"


def test_the_csv_keeps_every_offer_by_renglon_and_price(pipeline):
    resultado = rc.procesar_comparativa(pipeline["archivo"], "CLI_comparativa.pdf")

    assert [(f["renglon"], f["proveedor"], f["precio"]) for f in _leer_csv(resultado.csv_path)] == [
        ("1", "Prov D", "10.00"),
        ("1", "Prov C", "12.50"),
        ("1", "Prov E", "30.00"),
        ("1", "Farmex", "1234.56"),
        ("2", "Droguería Sur", "20.00"),
    ]
    assert resultado.advertencias == ["No se pudo extraer el bloque 2 de 3."]


def test_a_json_write_error_does_not_fail_the_extraction(pipeline, caplog):
    # A folder where the JSON should go makes the write fail with a real OSError.
    pipeline["salida_cliente"].mkdir(parents=True)
    (pipeline["salida_cliente"] / "CLI_comparativa.json").mkdir()

    with caplog.at_level(logging.ERROR, logger=rc.logger.name):
        resultado = rc.procesar_comparativa(pipeline["archivo"], "CLI_comparativa.pdf")

    assert resultado.resultado_path is None
    assert resultado.csv_path == pipeline["salida_cliente"] / "CLI_comparativa.csv"
    assert len(_leer_csv(resultado.csv_path)) == 5
    assert resultado.advertencias == ["No se pudo extraer el bloque 2 de 3."]
    assert any("CLI_comparativa.json" in r.getMessage() for r in caplog.records)
