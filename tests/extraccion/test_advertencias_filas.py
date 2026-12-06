"""Task 2.6 (comparativas-agente-formatos): GET /extracciones/{id}/filas returns the agent's
problems per renglón, read from `traza.problemas` of the result JSON at `resultado_path`.
Spec: odd/tasks/comparativas-2-6-advertencias-filas.md."""

import csv as csv_module
import json

import pytest

from services.presupuestacion.extraccion.models import FilasExtraccionOut, ProblemaFila
from services.presupuestacion.extraccion.service import leer_filas_extraccion

_COLUMNAS = ["renglon", "proveedor", "marca", "precio"]


def _escribir_csv(tmp_path, filas):
    csv_path = tmp_path / "extraccion.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as archivo:
        writer = csv_module.DictWriter(archivo, fieldnames=list(filas[0]), delimiter=";")
        writer.writeheader()
        writer.writerows(filas)
    return str(csv_path)


def _oferta(renglon, proveedor, precio):
    return {"renglon": renglon, "proveedor": proveedor, "marca": "ELEA", "precio": precio}


_FILAS = [
    _oferta("1", "Proveedor A", "10.00"),
    _oferta("1", "Proveedor B", "11.00"),
    _oferta("1", "Proveedor C", "12.00"),
    _oferta("1", "Proveedor D", "13.00"),
    _oferta("2", "Proveedor A", "5.00"),
]


def _problema(tipo, severidad, renglon, detalle, bloque=0):
    return {"tipo": tipo, "severidad": severidad, "bloque": bloque, "renglon": renglon, "detalle": detalle}


def _escribir_json(tmp_path, contenido, nombre="resultado.json"):
    ruta = tmp_path / nombre
    ruta.write_text(contenido if isinstance(contenido, str) else json.dumps(contenido), encoding="utf-8")
    return str(ruta)


def _resultado(problemas, advertencias=()):
    return {
        "version": 2,
        "tipo_documento": "comparativa",
        "advertencias": list(advertencias),
        "ofertas": [],
        "traza": {"prompt_base": "PROMPT_BASE_V1", "problemas": problemas},
    }


def _leer(tmp_path, resultado_path, document_type="comparativa", filas=_FILAS):
    return leer_filas_extraccion(
        {
            "id": "extraction-26",
            "document_type": document_type,
            "csv_disk_path": _escribir_csv(tmp_path, filas),
            "resultado_path": resultado_path,
            "row_count": len(filas),
            "status": "partial",
        }
    )


def test_agrupa_errores_y_advertencias_por_renglon_con_su_severidad_en_orden(tmp_path):
    # S2: errors and warnings alike, each with its severity; S4: JSON order kept.
    problemas = [
        _problema("duplicado", "error", "1", "Renglón 1: Proveedor A aparece dos veces", bloque=0),
        _problema("anclaje", "advertencia", "2", "Renglón 2, Proveedor A: precio fuera de la fila", bloque=1),
        _problema("escala_precio", "advertencia", "1", "Renglón 1: precio 100 veces la mediana", bloque=None),
    ]
    ruta = _escribir_json(tmp_path, _resultado(problemas))

    resultado = _leer(tmp_path, ruta)

    assert resultado.advertencias_por_renglon == {
        "1": [
            ProblemaFila(tipo="duplicado", severidad="error", bloque=0,
                         detalle="Renglón 1: Proveedor A aparece dos veces"),
            ProblemaFila(tipo="escala_precio", severidad="advertencia", bloque=None,
                         detalle="Renglón 1: precio 100 veces la mediana"),
        ],
        "2": [
            ProblemaFila(tipo="anclaje", severidad="advertencia", bloque=1,
                         detalle="Renglón 2, Proveedor A: precio fuera de la fila"),
        ],
    }
    assert resultado.advertencias_generales == []


def test_la_clave_es_el_renglon_normalizado_como_el_extractor(tmp_path):
    # S4: "01", "1.0", " 1 " -> "1"; anything else as written.
    problemas = [
        _problema("anclaje", "advertencia", "01", "a"),
        _problema("anclaje", "advertencia", " 1.0 ", "b"),
        _problema("anclaje", "advertencia", "12-A", "c"),
        _problema("anclaje", "advertencia", "3.1", "d"),
    ]
    ruta = _escribir_json(tmp_path, _resultado(problemas))

    resultado = _leer(tmp_path, ruta)

    assert {k: [p.detalle for p in v] for k, v in resultado.advertencias_por_renglon.items()} == {
        "1": ["a", "b"], "12-A": ["c"], "3.1": ["d"],
    }


def test_renglones_sin_fila_visible_se_devuelven_igual(tmp_path):
    # S3: a cobertura gap (renglón 7, no row) keeps its renglón key.
    problemas = [_problema("cobertura", "error", "7", "Faltan los renglones 7 a 9")]
    ruta = _escribir_json(tmp_path, _resultado(problemas))

    resultado = _leer(tmp_path, ruta)

    assert list(resultado.advertencias_por_renglon) == ["7"]
    assert "7" not in {fila["renglon"] for fila in resultado.filas}


def test_problemas_sin_renglon_van_a_las_generales(tmp_path):
    # S4: no renglón -> advertencias_generales; the flat `advertencias` strings are not used.
    problemas = [
        _problema("esquema", "error", None, "Bloque 2: renglón vacío", bloque=2),
        _problema("anclaje", "advertencia", "1", "x"),
    ]
    ruta = _escribir_json(tmp_path, _resultado(problemas, advertencias=["Bloque 2: renglón vacío"]))

    resultado = _leer(tmp_path, ruta)

    assert resultado.advertencias_generales == [
        ProblemaFila(tipo="esquema", severidad="error", bloque=2, detalle="Bloque 2: renglón vacío"),
    ]
    assert list(resultado.advertencias_por_renglon) == ["1"]


def test_filas_y_demas_campos_no_cambian(tmp_path):
    # S6: the top-3 cut and every other field stay as without warnings.
    ruta = _escribir_json(tmp_path, _resultado([_problema("anclaje", "advertencia", "1", "x")]))

    con = _leer(tmp_path, ruta)
    sin = _leer(tmp_path, None)

    assert con.model_dump(exclude={"advertencias_por_renglon", "advertencias_generales"}) == sin.model_dump(
        exclude={"advertencias_por_renglon", "advertencias_generales"}
    )
    assert [f["proveedor"] for f in con.filas if f["renglon"] == "1"] == ["Proveedor A", "Proveedor B", "Proveedor C"]
    assert con.columnas == _COLUMNAS


def test_un_problema_malformado_se_saltea(tmp_path):
    # S5: one bad entry never drops the others nor fails the endpoint.
    problemas = [
        {"tipo": "anclaje", "renglon": "1"},  # no severidad, no detalle
        "no es un objeto",
        _problema("anclaje", "advertencia", "2", "ok"),
    ]
    ruta = _escribir_json(tmp_path, _resultado(problemas))

    resultado = _leer(tmp_path, ruta)

    assert {k: [p.detalle for p in v] for k, v in resultado.advertencias_por_renglon.items()} == {"2": ["ok"]}
    assert resultado.advertencias_generales == []


@pytest.mark.parametrize(
    "contenido",
    [
        pytest.param(None, id="resultado_path-null"),
        pytest.param({"version": 1, "advertencias": ["texto"], "ofertas": []}, id="json-sin-traza"),
        pytest.param({"version": 2, "traza": {"prompt_base": "X"}}, id="traza-sin-problemas"),
        pytest.param({"version": 2, "traza": {"problemas": "no es lista"}}, id="problemas-no-lista"),
        pytest.param(["no", "es", "objeto"], id="json-no-objeto"),
    ],
)
def test_sin_traza_utilizable_los_campos_quedan_vacios(tmp_path, contenido):
    # S5: never fails, both fields empty.
    ruta = None if contenido is None else _escribir_json(tmp_path, contenido)

    resultado = _leer(tmp_path, ruta)

    assert resultado.advertencias_por_renglon == {}
    assert resultado.advertencias_generales == []
    assert len(resultado.filas) == 4


def test_archivo_inexistente_no_falla_y_loguea(tmp_path, caplog):
    with caplog.at_level("WARNING"):
        resultado = _leer(tmp_path, str(tmp_path / "no-existe.json"))

    assert resultado.advertencias_por_renglon == {}
    assert resultado.advertencias_generales == []
    assert "no-existe.json" in caplog.text


def test_json_invalido_no_falla_y_loguea(tmp_path, caplog):
    ruta = _escribir_json(tmp_path, "{esto no es json", nombre="roto.json")

    with caplog.at_level("WARNING"):
        resultado = _leer(tmp_path, ruta)

    assert resultado.advertencias_por_renglon == {}
    assert resultado.advertencias_generales == []
    assert "roto.json" in caplog.text


def test_licitacion_no_lee_el_json_y_devuelve_los_campos_vacios(tmp_path):
    # S5/S6: only comparativas carry the agent's problems.
    ruta = _escribir_json(tmp_path, _resultado([_problema("anclaje", "advertencia", "1", "x")]))
    filas = [{"item": "1", "cantidad": "10", "descripcion": "Ibuprofeno 600mg", "origen": "pliego"}]

    resultado = _leer(tmp_path, ruta, document_type="licitacion", filas=filas)

    assert resultado.advertencias_por_renglon == {}
    assert resultado.advertencias_generales == []
    assert resultado.filas == filas


def test_el_modelo_tiene_los_campos_vacios_por_defecto():
    # S6: every response (orden_compra included) gains the two fields, empty unless filled.
    salida = FilasExtraccionOut(
        extraction_id="x", document_type="orden_compra", row_count=0, filas_leidas=0,
        editable=True, columnas=[], filas=[], validado=False,
    )

    assert salida.advertencias_por_renglon == {}
    assert salida.advertencias_generales == []
