"""Facade of the comparativas agent in robot_comparativas (openspec comparativas-agente-formatos,
task 1.11, design 2): procesar_comparativa keeps its signature; with COMPARATIVAS_AGENTE=on it
delegates to comparativas_agente.ejecutar and writes the same outputs (CSV, full-result JSON next
to it, resultado_path, advertencias). With the flag off (default, or an unknown value) the
previous flow runs byte for byte: the first tests pin its output.

Parser, Gemini and the final move are mocked: no test calls the real service.
"""
import json
import os
from unittest.mock import patch

import pytest

from services.extraccion import robot_comparativas as rc

# --- Flag off: the previous flow, pinned ------------------------------------------------------

_DATOS = {
    "proveedores": ["Farmex", "Droguería Sur", "Prov;C", "Prov D"],
    "renglones": [
        {"renglon": "2", "proveedores_precios": {
            "Farmex": {"precio": "$1.234,56", "marca": "BAYER"},
            "Droguería Sur": {"precio": "", "marca": "GENFAR"},
            "Prov;C": {"precio": "12,5", "marca": ""},
            "Prov D": {"precio": "10", "marca": "EL;EA"},
        }},
        {"renglon": "", "proveedores_precios": {"Droguería Sur": {"precio": "20", "marca": "GENFAR"}}},
        {"renglon": "2", "proveedores_precios": {"Farmex": {"precio": "1", "marca": "OTRA"}}},
    ],
    "advertencias": ["No se pudo extraer el bloque 2 de 3."],
}

_CSV_ANTERIOR = (
    "renglon;proveedor;marca;precio;cliente\r\n"
    "2;Prov D;ELEA;10.00;CLI\r\n"
    "2;ProvC;sin marca;12.50;CLI\r\n"
    "2;Farmex;BAYER;1234.56;CLI\r\n"
    "2;Droguería Sur;GENFAR;20.00;CLI\r\n"
).encode("utf-8")

_JSON_ANTERIOR = """{
  "version": 1,
  "tipo_documento": "comparativa",
  "archivo": "CLI_comparativa.pdf",
  "cliente": "CLI",
  "proveedores": [
    "Farmex",
    "Droguería Sur",
    "Prov;C",
    "Prov D"
  ],
  "advertencias": [
    "No se pudo extraer el bloque 2 de 3."
  ],
  "ofertas": [
    {
      "renglon": "2",
      "proveedor": "Farmex",
      "marca": "BAYER",
      "precio": "1234.56"
    },
    {
      "renglon": "2",
      "proveedor": "ProvC",
      "marca": "sin marca",
      "precio": "12.50"
    },
    {
      "renglon": "2",
      "proveedor": "Prov D",
      "marca": "ELEA",
      "precio": "10.00"
    },
    {
      "renglon": "2",
      "proveedor": "Droguería Sur",
      "marca": "GENFAR",
      "precio": "20.00"
    }
  ]
}""".replace("\n", os.linesep).encode("utf-8")  # written in text mode: the platform's newline


@pytest.fixture
def anterior(tmp_path):
    """The previous flow with real CSV and JSON writing into tmp_path."""
    archivo = tmp_path / "CLI_comparativa.pdf"
    archivo.write_bytes(b"fake pdf")
    salida = tmp_path / "salida"
    with patch("services.extraccion.parsers.parse_document", return_value="## Markdown") as parse, \
         patch.object(rc, "COMPARATIVAS_OUTPUT_BASE", salida), \
         patch.object(rc, "_guardar_docling_output") as docling, \
         patch.object(rc, "_extraer_comparativa", return_value=_DATOS) as extraer, \
         patch.object(rc, "_mover_a_procesados") as mover:
        yield {
            "archivo": archivo, "salida_cliente": salida / "CLI", "parse": parse,
            "docling": docling, "extraer": extraer, "mover": mover,
        }


def _off_values():
    return [None, "off", "OFF", "", "banana"]


def _set_flag(monkeypatch, valor):
    if valor is None:
        monkeypatch.delenv("COMPARATIVAS_AGENTE", raising=False)
    else:
        monkeypatch.setenv("COMPARATIVAS_AGENTE", valor)


@pytest.mark.parametrize("valor", _off_values())
def test_flag_off_writes_the_previous_csv_and_json_byte_for_byte(anterior, monkeypatch, valor):
    _set_flag(monkeypatch, valor)

    resultado = rc.procesar_comparativa(
        anterior["archivo"], "CLI_comparativa.pdf", instrucciones_extra="Usar precio unitario",
    )

    assert resultado == rc.ResultadoComparativa(
        csv_path=anterior["salida_cliente"] / "CLI_comparativa.csv",
        advertencias=["No se pudo extraer el bloque 2 de 3."],
        resultado_path=anterior["salida_cliente"] / "CLI_comparativa.json",
    )
    assert resultado.csv_path.read_bytes() == _CSV_ANTERIOR
    assert resultado.resultado_path.read_bytes() == _JSON_ANTERIOR


@pytest.mark.parametrize("valor", _off_values())
def test_flag_off_keeps_the_previous_calls(anterior, monkeypatch, valor):
    _set_flag(monkeypatch, valor)

    rc.procesar_comparativa(anterior["archivo"], "CLI_comparativa.pdf", instrucciones_extra="Usar precio unitario")

    anterior["parse"].assert_called_once_with(anterior["archivo"])
    anterior["docling"].assert_called_once_with("## Markdown", "CLI_comparativa", "CLI")
    prompt = anterior["extraer"].call_args.kwargs["prompt"]
    assert prompt.startswith(rc._PROMPT_UNIFIED)
    assert prompt.endswith("INSTRUCCIONES ESPECIFICAS DE ESTE CLIENTE:\nUsar precio unitario\n")
    anterior["mover"].assert_called_once_with(anterior["archivo"], "CLI_comparativa", ".pdf", "CLI")


def test_flag_off_still_fails_without_a_valid_price(anterior, monkeypatch):
    monkeypatch.delenv("COMPARATIVAS_AGENTE", raising=False)
    anterior["extraer"].return_value = {"proveedores": ["A"], "renglones": [
        {"renglon": "1", "proveedores_precios": {"A": {"precio": "no cotiza", "marca": "X"}}}]}

    with pytest.raises(json.JSONDecodeError, match="No offer with a valid price"):
        rc.procesar_comparativa(anterior["archivo"], "CLI_comparativa.pdf")
    anterior["mover"].assert_not_called()


@pytest.mark.parametrize("valor", _off_values())
def test_flag_off_never_calls_the_agent(anterior, monkeypatch, valor):
    _set_flag(monkeypatch, valor)

    with patch("services.extraccion.comparativas_agente.ejecutar") as ejecutar:
        rc.procesar_comparativa(anterior["archivo"], "CLI_comparativa.pdf")

    ejecutar.assert_not_called()


# --- Flag on: delegates to the agent ----------------------------------------------------------


def _procesada(renglon, proveedor, precio, normalizado, marca="ELEA", marca_normalizada="ELEA", motivo=None, **extra):
    from services.extraccion.comparativas_agente.modelos import OfertaProcesada  # noqa: PLC0415

    return OfertaProcesada(
        renglon=renglon, proveedor=proveedor, precio=precio, marca=marca, precio_normalizado=normalizado,
        marca_normalizada=marca_normalizada, incluida=motivo is None, motivo_exclusion=motivo, **extra,
    )


def _resultado_agente(advertencias=()):
    from services.extraccion.comparativas_agente.modelos import Problema, Traza  # noqa: PLC0415
    from services.extraccion.comparativas_agente.orquestador import ResultadoAgente  # noqa: PLC0415

    problemas = [Problema(tipo="bloque_sin_extraer", severidad="error", bloque=1, detalle=a) for a in advertencias]
    return ResultadoAgente(
        ofertas=[
            _procesada("2", "Farmex", "$1.234,56", "1234.56", marca="BAYER S.A.", marca_normalizada="BAYER"),
            _procesada("2", "Prov;C", "12,5", "12.50", marca="", marca_normalizada="sin marca"),
            _procesada("2", "Prov D", "57*", "57.00", motivo="vencimiento"),
            _procesada("2", "Prov D", "10", "10.00", marca="EL;EA", marca_normalizada="EL;EA"),
            _procesada("1-1", "Droguería Sur", "20", "20.00", marca="GENFAR", marca_normalizada="GENFAR",
                       nota="Vto 4/27", alt=True, adjudicada=True, hoja="Hoja1"),
            _procesada("1-1", "Farmex", "9", "9.00", motivo="alt", alt=True),
        ],
        advertencias=list(advertencias),
        proveedores=["Farmex", "Droguería Sur", "Prov;C", "Prov D"],
        traza=Traza(prompt_base="PROMPT_BASE_V1", criterios="CRITERIOS_OFERTA_V1", capas=[1, 2, 3], problemas=problemas,
                    columna_de_marca=True),
        huella="abc123",
        marcas_tipeo="MARCAS_TIPEO_V1",
    )


_CSV_AGENTE = (
    "renglon;proveedor;marca;precio;cliente\r\n"
    "2;Prov D;ELEA;10.00;CLI\r\n"
    "2;ProvC;sin marca;12.50;CLI\r\n"
    "2;Farmex;BAYER;1234.56;CLI\r\n"
    "1-1;Droguería Sur;GENFAR;20.00;CLI\r\n"
).encode("utf-8")


def _oferta_json(renglon, proveedor, marca, precio, extraida, motivo=None, hoja=None):
    return {
        "renglon": renglon, "proveedor": proveedor, "marca": marca, "precio": precio,
        "incluida": motivo is None, "motivo_exclusion": motivo, "hoja": hoja,
        "extraida": {"nota": "", "alt": False, "desestimada": False, "adjudicada": False, **extraida},
    }


_JSON_AGENTE = {
    "version": 2,
    "tipo_documento": "comparativa",
    "archivo": "CLI_comparativa.pdf",
    "cliente": "CLI",
    "proveedores": ["Farmex", "Droguería Sur", "Prov;C", "Prov D"],
    "advertencias": ["No se pudo extraer (página 2): respuesta truncada"],
    "ofertas": [
        _oferta_json("2", "Farmex", "BAYER", "1234.56", {"precio": "$1.234,56", "marca": "BAYER S.A."}),
        _oferta_json("2", "ProvC", "sin marca", "12.50", {"precio": "12,5", "marca": ""}),
        _oferta_json("2", "Prov D", "ELEA", "10.00", {"precio": "10", "marca": "EL;EA"}),
        _oferta_json("1-1", "Droguería Sur", "GENFAR", "20.00",
                     {"precio": "20", "marca": "GENFAR", "nota": "Vto 4/27", "alt": True, "adjudicada": True},
                     hoja="Hoja1"),
    ],
    "excluidas": [
        _oferta_json("2", "Prov D", "ELEA", "57.00", {"precio": "57*", "marca": "ELEA"}, motivo="vencimiento"),
        _oferta_json("1-1", "Farmex", "ELEA", "9.00", {"precio": "9", "marca": "ELEA", "alt": True}, motivo="alt"),
    ],
    "traza": {
        "prompt_base": "PROMPT_BASE_V1",
        "criterios": "CRITERIOS_OFERTA_V1",
        "marcas_tipeo": "MARCAS_TIPEO_V1",
        "huella": "abc123",
        "formato_documento_id": None,
        "capas": [1, 2, 3],
        "lecciones": [],
        "ejemplos": [],  # comparativas 3.4: ids of the examples in the prompt
        "problemas": [{"tipo": "bloque_sin_extraer", "severidad": "error", "bloque": 1, "renglon": None,
                       "detalle": "No se pudo extraer (página 2): respuesta truncada"}],
        "rondas": {},
        "reprocesos": [],  # task 2.3: per block and round, errors, problems and decision
        "columna_de_marca": True,
        "precios_perdidos": {},  # task 1.33a: pages whose prices the parser lost
        "adjudicaciones": [],  # task 1.31: rows of the sheet's adjudication block
        "precios_5": [],  # task 2.0e: 5% column prices (compre santafesino)
        "clase_documento": None,  # presupuestos sueltos T1: the fake trace has no profile class
        "marca_en": None,  # comparativas 3.0: the fake trace has no profile axes
        "hojas": None,
        "vision": None,  # presupuestos sueltos T2: the block path, no vision reading
        "formato_similar": None,  # comparativas 3.7: the fake trace found no similar format
        "embedding": None,  # comparativas 3.7 T3b: the fake trace embedded no profile
        "embedding_modelo": None,
    },
}


@pytest.fixture
def agente(anterior, monkeypatch):
    monkeypatch.setenv("COMPARATIVAS_AGENTE", "on")
    with patch("services.extraccion.comparativas_agente.ejecutar") as ejecutar:
        ejecutar.return_value = _resultado_agente(["No se pudo extraer (página 2): respuesta truncada"])
        yield {**anterior, "ejecutar": ejecutar}


@pytest.mark.parametrize("valor", ["on", " ON "])
def test_flag_on_delegates_with_the_client_instructions(agente, monkeypatch, valor):
    monkeypatch.setenv("COMPARATIVAS_AGENTE", valor)

    rc.procesar_comparativa(agente["archivo"], "CLI_comparativa.pdf", instrucciones_extra="Usar precio unitario")

    agente["ejecutar"].assert_called_once_with(agente["archivo"], instrucciones_cliente="Usar precio unitario")
    agente["parse"].assert_not_called()
    agente["extraer"].assert_not_called()
    agente["mover"].assert_called_once_with(agente["archivo"], "CLI_comparativa", ".pdf", "CLI")


def test_flag_on_writes_the_included_offers_to_the_csv_by_renglon_and_price(agente):
    resultado = rc.procesar_comparativa(agente["archivo"], "CLI_comparativa.pdf")

    assert resultado == rc.ResultadoComparativa(
        csv_path=agente["salida_cliente"] / "CLI_comparativa.csv",
        advertencias=["No se pudo extraer (página 2): respuesta truncada"],
        resultado_path=agente["salida_cliente"] / "CLI_comparativa.json",
        traza=_JSON_AGENTE["traza"],
    )
    assert resultado.csv_path.read_bytes() == _CSV_AGENTE


def test_flag_on_writes_every_offer_and_the_trace_to_the_json(agente):
    resultado = rc.procesar_comparativa(agente["archivo"], "CLI_comparativa.pdf")

    texto = resultado.resultado_path.read_text(encoding="utf-8")
    assert json.loads(texto) == _JSON_AGENTE
    assert "Droguería Sur" in texto  # UTF-8, not \u escapes


def test_flag_on_keeps_unique_names_next_to_an_earlier_csv(agente):
    agente["salida_cliente"].mkdir(parents=True)
    (agente["salida_cliente"] / "CLI_comparativa.csv").write_text("anterior", encoding="utf-8")

    resultado = rc.procesar_comparativa(agente["archivo"], "CLI_comparativa.pdf")

    assert resultado.csv_path != agente["salida_cliente"] / "CLI_comparativa.csv"
    assert resultado.resultado_path == resultado.csv_path.with_suffix(".json")


def test_flag_on_a_json_write_error_does_not_fail_the_extraction(agente):
    agente["salida_cliente"].mkdir(parents=True)
    (agente["salida_cliente"] / "CLI_comparativa.json").mkdir()

    resultado = rc.procesar_comparativa(agente["archivo"], "CLI_comparativa.pdf")

    assert resultado.resultado_path is None
    assert resultado.csv_path.read_bytes() == _CSV_AGENTE


def test_flag_on_an_agent_failure_writes_and_moves_nothing(agente):
    agente["ejecutar"].side_effect = json.JSONDecodeError("No offer with a valid price in the document", "", 0)

    with pytest.raises(json.JSONDecodeError):
        rc.procesar_comparativa(agente["archivo"], "CLI_comparativa.pdf")

    assert not agente["salida_cliente"].exists()
    agente["mover"].assert_not_called()


# --- Task 2.5: the trace travels with the result to the session close -------------------------


def test_flag_on_the_result_carries_the_same_trace_as_the_json(agente):
    resultado = rc.procesar_comparativa(agente["archivo"], "CLI_comparativa.pdf")

    assert resultado.traza == _JSON_AGENTE["traza"]
    assert resultado.traza == json.loads(resultado.resultado_path.read_text(encoding="utf-8"))["traza"]


def test_flag_on_the_trace_survives_a_json_write_error(agente):
    agente["salida_cliente"].mkdir(parents=True)
    (agente["salida_cliente"] / "CLI_comparativa.json").mkdir()

    resultado = rc.procesar_comparativa(agente["archivo"], "CLI_comparativa.pdf")

    assert resultado.resultado_path is None
    assert resultado.traza == _JSON_AGENTE["traza"]


def test_flag_on_the_trace_serializes_for_jsonb_with_string_keys(agente):
    original = _resultado_agente()
    original.traza.rondas = {2: 1}
    original.traza.precios_perdidos = {14: 3}
    agente["ejecutar"].return_value = original

    resultado = rc.procesar_comparativa(agente["archivo"], "CLI_comparativa.pdf")

    assert resultado.traza["rondas"] == {"2": 1}
    assert resultado.traza["precios_perdidos"] == {"14": 3}
    assert json.loads(json.dumps(resultado.traza)) == resultado.traza
    assert resultado.traza == json.loads(resultado.resultado_path.read_text(encoding="utf-8"))["traza"]


@pytest.mark.parametrize("valor", _off_values())
def test_flag_off_the_result_has_no_trace(anterior, monkeypatch, valor):
    _set_flag(monkeypatch, valor)

    resultado = rc.procesar_comparativa(anterior["archivo"], "CLI_comparativa.pdf")

    assert resultado.traza is None


def test_filas_csv_edge_cases_unchanged():
    """Values observed from both the pre-1.11 code and the refactored writers (1.11 verifier)."""
    datos = {"proveedores": ["x"], "renglones": [
        {"renglon": "10", "proveedores_precios": {
            "P;1": {"precio": "5", "marca": ";"}, "": {"precio": "5", "marca": ""},
            "P3": {"precio": "4,99", "marca": " ; "}}},
        {"renglon": "", "proveedores_precios": {"Q": {"precio": "1", "marca": "M"}}},
        {"renglon": "2", "proveedores_precios": {
            "A": {"precio": "3", "marca": "a"}, "B": {"precio": "3", "marca": "b"}}},
        {"renglon": "1-A", "proveedores_precios": {"Z": {"precio": "9", "marca": "z"}}}]}
    assert [(f["renglon"], f["proveedor"], f["marca"], f["precio"]) for f in rc._filas_csv(datos, "C;LI")] == [
        ("10", "P3", "sin marca", "4.99"), ("10", "P1", "sin marca", "5.00"),
        ("10", "sin proveedor", "sin marca", "5.00"),
        (2, "Q", "M", "1.00"), ("2", "A", "a", "3.00"), ("2", "B", "b", "3.00"), ("1-A", "Z", "z", "9.00")]
