"""Error validators cobertura, duplicados and esquema (openspec comparativas-agente-formatos, task 2.1,
design 3.6): pure per-block rules that return pass, fail or skip with their severity and problems.

Blocks and results are built directly: no files, no Gemini.
"""

import pytest

from services.extraccion.comparativas_agente.modelos import (
    Bloque,
    OfertaExtraida,
    PerfilEstructura,
    Problema,
    ResultadoBloque,
)
from services.extraccion.comparativas_agente.validadores import (
    ResultadoRegla,
    validar_bloque,
    validar_cobertura,
    validar_duplicados,
    validar_esquema,
)


def _perfil(**cambios) -> PerfilEstructura:
    datos = {
        "layout": "proveedores_en_columnas",
        "patron_renglon": r"^\d+$",
        "columnas": {"renglon": "ITEM", "precio_unitario": "P. UNIT", "marca": "MARCA"},
        "ubicacion_marca": "columna propia",
        "ubicacion_proveedor": "encabezado de columna",
        "proveedores": ["ALFA", "BETA", "GAMA"],
        "no_cotiza": ["N/C"],
        "encabezados_repetidos": False,
        "tablas_partidas_entre_paginas": False,
        "numeracion_reinicia_por_seccion": False,
        "confianza": 0.9,
    }
    return PerfilEstructura(**{**datos, **cambios})


def _bloque(renglones, indice=3, **cambios) -> Bloque:
    datos = {"indice": indice, "texto": "tabla", "contexto": "encabezado", "renglones": renglones}
    return Bloque(**{**datos, **cambios})


def _o(renglon="1", proveedor="ALFA", precio="10.00", marca="ELEA", **cambios) -> OfertaExtraida:
    return OfertaExtraida(renglon=renglon, proveedor=proveedor, precio=precio, marca=marca, **cambios)


def _res(renglones=None, ofertas=None, indice=3, **cambios) -> ResultadoBloque:
    if ofertas is None:
        ofertas = [_o(r) for r in (renglones or []) if r]
    return ResultadoBloque(bloque=indice, ofertas=ofertas, renglones=renglones, **cambios)


def _numeros(desde, hasta, sin=()) -> list[str]:
    return [str(n) for n in range(desde, hasta + 1) if n not in sin]


def _campos(problemas: list[Problema]) -> list[tuple]:
    return [(p.tipo, p.severidad, p.bloque, p.renglon) for p in problemas]


def _sin_extraer(indice=3) -> Problema:
    return Problema(tipo="bloque_sin_extraer", severidad="error", bloque=indice, detalle="truncado")


# ---------------------------------------------------------------------------
# Rule result
# ---------------------------------------------------------------------------


def test_every_rule_result_carries_its_rule_state_severity_problems_and_skip_reason():
    bloque, resultado = _bloque(["1", "2"]), _res(["1", "2"])

    resultados = validar_bloque(bloque, resultado, _perfil())

    assert [(r.regla, r.estado, r.severidad, r.problemas, r.motivo_skip) for r in resultados] == [
        ("cobertura", "pass", "error", [], None),
        ("duplicados", "pass", "error", [], None),
        ("esquema", "pass", "error", [], None),
    ]
    assert all(isinstance(r, ResultadoRegla) for r in resultados)


def test_rule_state_is_pass_fail_or_skip_only():
    with pytest.raises(ValueError):
        ResultadoRegla(regla="cobertura", estado="ok", severidad="error")


def test_validar_bloque_passes_exentos_to_cobertura():
    resultados = validar_bloque(_bloque(["1", "2"]), _res(["1"]), _perfil(), exentos={"2"})

    assert resultados[0].estado == "pass"


# ---------------------------------------------------------------------------
# Cobertura
# ---------------------------------------------------------------------------


def test_cobertura_s3_a_result_without_renglon_17_is_one_error_naming_it_and_its_block():
    """spec.md: un documento con renglones 1 a 40 y un resultado sin el 17."""
    regla = validar_cobertura(_bloque(_numeros(1, 40)), _res(_numeros(1, 40, sin={17})))

    assert (regla.regla, regla.estado, regla.severidad, regla.motivo_skip) == ("cobertura", "fail", "error", None)
    assert _campos(regla.problemas) == [("cobertura", "error", 3, "17")]
    (problema,) = regla.problemas
    assert "renglón 17" in problema.detalle and "bloque 3" in problema.detalle


def test_cobertura_passes_when_every_parsed_renglon_is_in_the_result():
    regla = validar_cobertura(_bloque(_numeros(1, 40)), _res(_numeros(1, 40)))

    assert (regla.estado, regla.problemas, regla.motivo_skip) == ("pass", [], None)


def test_cobertura_counts_a_renglon_without_offers_the_model_returned():
    resultado = _res(["1", "2"], ofertas=[_o("1")])

    assert validar_cobertura(_bloque(["1", "2"]), resultado).estado == "pass"


def test_cobertura_matches_labeled_and_zero_padded_keys_on_the_item_number():
    regla = validar_cobertura(_bloque(["R1", "Renglón 2", "03"]), _res(["1", "2", "3"]))

    assert (regla.estado, regla.problemas) == ("pass", [])


def test_cobertura_missing_labeled_key_names_the_item_number():
    regla = validar_cobertura(_bloque(["R1", "R2"]), _res(["1"]))

    assert _campos(regla.problemas) == [("cobertura", "error", 3, "2")]
    assert "renglón 2" in regla.problemas[0].detalle


def test_cobertura_unawarded_renglones_in_exentos_are_not_missing():
    """spec.md: los renglones sin adjudicar no cuentan como faltantes."""
    regla = validar_cobertura(_bloque(_numeros(1, 40)), _res(_numeros(1, 40, sin={17})), exentos={"17"})

    assert (regla.estado, regla.problemas) == ("pass", [])


def test_cobertura_exentos_match_on_the_item_number_too():
    regla = validar_cobertura(_bloque(["R1", "R2"]), _res(["1"]), exentos={"R2"})

    assert regla.estado == "pass"


def test_cobertura_inverse_a_result_renglon_not_in_the_parsed_block_is_an_error():
    regla = validar_cobertura(_bloque(["1", "2", "3"]), _res(["1", "2", "3", "41"]))

    assert (regla.estado, regla.severidad) == ("fail", "error")
    assert _campos(regla.problemas) == [("cobertura", "error", 3, "41")]
    assert "renglón 41" in regla.problemas[0].detalle and "bloque 3" in regla.problemas[0].detalle


def test_cobertura_inverse_names_each_invented_renglon_once():
    regla = validar_cobertura(_bloque(["1"]), _res(["1", "7", "7"]))

    assert _campos(regla.problemas) == [("cobertura", "error", 3, "7")]


def test_cobertura_a_numbering_gap_missing_from_the_result_is_an_error():
    """Changed by task 2.8 (S2): one problem per gap, not one per missing number."""
    regla = validar_cobertura(_bloque(["4", "5", "8"]), _res(["4", "5", "8"]))

    assert regla.estado == "fail"
    assert _campos(regla.problemas) == [("cobertura", "error", 3, "6")]
    (problema,) = regla.problemas
    assert "salto" in problema.detalle.lower() and "bloque 3" in problema.detalle
    assert "faltan los renglones 6 a 7 (2) entre 5 y 8" in problema.detalle


def test_cobertura_s2_a_gap_is_one_problem_naming_its_first_renglon_range_and_count():
    """Task 2.8 S2: "faltan los renglones 5 a 9 (5) entre 4 y 10"."""
    regla = validar_cobertura(_bloque(["1", "2", "3", "4", "10"]), _res(["1", "2", "3", "4", "10"]))

    assert (regla.estado, regla.severidad) == ("fail", "error")
    assert _campos(regla.problemas) == [("cobertura", "error", 3, "5")]
    assert "faltan los renglones 5 a 9 (5) entre 4 y 10" in regla.problemas[0].detalle
    assert "bloque 3" in regla.problemas[0].detalle


def test_cobertura_s2_a_gap_of_one_renglon_names_it():
    regla = validar_cobertura(_bloque(["147", "148", "150"]), _res(["147", "148", "150"]))

    assert _campos(regla.problemas) == [("cobertura", "error", 3, "149")]
    assert "falta el renglón 149 entre 148 y 150" in regla.problemas[0].detalle


def test_cobertura_s2_a_gap_counts_only_the_renglones_neither_exempt_nor_in_the_result():
    regla = validar_cobertura(_bloque(["4", "10"]), _res(["4", "6", "10"]), exentos={"5", "9"})

    # "6" is the inverse error (a result renglon outside the parse); the gap lacks 7 and 8
    assert _campos(regla.problemas) == [("cobertura", "error", 3, "6"), ("cobertura", "error", 3, "7")]
    assert "faltan los renglones 7 a 8 (2) entre 4 y 10" in regla.problemas[1].detalle


def test_cobertura_s2_a_huge_gap_is_one_problem():
    """Descartables (66, 8070015): 8,068,373 problems before task 2.8. Two keys only: no outlier (S3)."""
    regla = validar_cobertura(_bloque(["66", "8070015"]), _res(["66", "8070015"]))

    assert _campos(regla.problemas) == [("cobertura", "error", 3, "67")]
    assert "faltan los renglones 67 a 8070014 (8069948) entre 66 y 8070015" in regla.problemas[0].detalle


@pytest.mark.parametrize("atipica, antes, despues", [
    ("8070015", 66, 67),     # Descartables
    ("1873", 148, 149),      # Descartables
    ("49229", 24, 25),       # IPre
    ("1108", 4, 5),          # c10150
])
def test_cobertura_s3_a_parsed_key_over_ten_times_the_median_is_left_out(atipica, antes, despues):
    parseados = _numeros(1, antes) + [atipica] + _numeros(despues, despues + 10)
    devueltos = [n for n in parseados if n != atipica]

    regla = validar_cobertura(_bloque(parseados), _res(devueltos))

    assert (regla.estado, regla.problemas, regla.motivo_skip) == ("pass", [], None)


def test_cobertura_s3_a_result_renglon_equal_to_a_left_out_key_is_no_inverse_error():
    """IPre: "falta 2026" and the gap (24, 49229) before task 2.8."""
    parseados = _numeros(1, 24) + ["49229", "2026"]

    regla = validar_cobertura(_bloque(parseados), _res(_numeros(1, 24) + ["2026"]))

    assert (regla.estado, regla.problemas) == ("pass", [])


def test_cobertura_s3_a_key_at_ten_times_the_median_is_still_checked():
    # median 2.5: 30 (12x) is left out, 25 (exactly 10x) is kept
    assert validar_cobertura(_bloque(["1", "2", "3", "30"]), _res(["1", "2", "3"])).problemas == []
    regla = validar_cobertura(_bloque(["1", "2", "3", "25"]), _res(["1", "2", "3"]))
    assert _campos(regla.problemas) == [("cobertura", "error", 3, "25"), ("cobertura", "error", 3, "4")]
    assert "faltan los renglones 4 a 24 (21) entre 3 y 25" in regla.problemas[1].detalle


def test_cobertura_a_gap_renglon_in_exentos_is_not_reported():
    regla = validar_cobertura(_bloque(["4", "6"]), _res(["4", "6"]), exentos={"5"})

    assert regla.estado == "pass"


def test_cobertura_a_gap_renglon_the_result_has_is_no_gap_error():
    """The gap check reports only what the result lacks too; the result renglon outside the
    parse is still the inverse error (one problem, not two)."""
    regla = validar_cobertura(_bloque(["4", "6"]), _res(["4", "5", "6"]))

    assert _campos(regla.problemas) == [("cobertura", "error", 3, "5")]
    assert "salto" not in regla.problemas[0].detalle.lower()


def test_cobertura_no_gap_across_a_non_integer_key_or_a_descending_pair():
    regla = validar_cobertura(_bloque(["3", "3.1", "5", "1"]), _res(["3", "3.1", "5", "1"]))

    assert (regla.estado, regla.problemas) == ("pass", [])


@pytest.mark.parametrize("renglones", [None, []])
def test_cobertura_skips_a_block_without_parsed_renglones(renglones):
    regla = validar_cobertura(_bloque(renglones), _res(["1"]))

    assert (regla.estado, regla.severidad, regla.problemas) == ("skip", "error", [])
    assert regla.motivo_skip


def test_cobertura_skips_when_a_parsed_key_has_no_item_number():
    regla = validar_cobertura(_bloque(["1", "Paracetamol 500 mg"]), _res(["1"]))

    assert (regla.estado, regla.problemas) == ("skip", [])
    assert "Paracetamol 500 mg" in regla.motivo_skip


def test_cobertura_skips_a_block_with_an_unextracted_part():
    regla = validar_cobertura(_bloque(["1", "2"]), _res(["1"], problemas=[_sin_extraer()]))

    assert (regla.estado, regla.problemas) == ("skip", [])
    assert "bloque_sin_extraer" in regla.motivo_skip


def test_cobertura_skips_when_the_model_returned_a_renglon_without_number():
    regla = validar_cobertura(_bloque(["1", "2"]), _res(["1", ""]))

    assert (regla.estado, regla.problemas) == ("skip", [])
    assert regla.motivo_skip


def test_cobertura_without_result_renglones_reads_the_offers():
    """Stored JSON before task 2.1: ResultadoBloque.renglones is None."""
    resultado = ResultadoBloque(bloque=3, ofertas=[_o("1"), _o("01", proveedor="BETA")])

    regla = validar_cobertura(_bloque(["1", "2"]), resultado)

    assert _campos(regla.problemas) == [("cobertura", "error", 3, "2")]


# ---------------------------------------------------------------------------
# Duplicados
# ---------------------------------------------------------------------------


def test_duplicados_same_renglon_and_provider_with_a_different_price_is_an_error():
    resultado = _res(ofertas=[_o("5", "ALFA", "10.00"), _o("05", "alfa", "12,00"), _o("5", "BETA", "9.00")])

    regla = validar_duplicados(resultado, _perfil())

    assert (regla.regla, regla.estado, regla.severidad, regla.motivo_skip) == ("duplicados", "fail", "error", None)
    assert _campos(regla.problemas) == [("duplicado", "error", 3, "5")]
    detalle = regla.problemas[0].detalle
    assert "renglón 5" in detalle and "ALFA" in detalle and "bloque 3" in detalle


def test_duplicados_a_different_marca_is_an_error_too():
    resultado = _res(ofertas=[_o("2", "ALFA", marca="ELEA"), _o("2", "ALFA", marca="KLONAL")])

    assert _campos(validar_duplicados(resultado, _perfil()).problemas) == [("duplicado", "error", 3, "2")]


def test_duplicados_one_problem_per_renglon_and_provider_group():
    resultado = _res(ofertas=[
        _o("1", "ALFA", "1"), _o("1", "ALFA", "2"), _o("1", "ALFA", "3"),
        _o("2", "BETA", "1"), _o("2", "BETA", "2"),
    ])

    assert _campos(validar_duplicados(resultado, _perfil()).problemas) == [
        ("duplicado", "error", 3, "1"), ("duplicado", "error", 3, "2")]


def test_duplicados_provider_matches_ignoring_case_accents_and_spaces():
    resultado = _res(ofertas=[_o("1", "Droguería  Alfa", "1"), _o("1", "DROGUERIA ALFA ", "2")])

    assert validar_duplicados(resultado, _perfil()).estado == "fail"


def test_duplicados_identical_repeats_pass():
    resultado = _res(ofertas=[_o("1", "ALFA", "10.00"), _o("1", "ALFA", "10,00"), _o("1", "BETA", "10.00")])

    regla = validar_duplicados(resultado, _perfil())

    assert (regla.estado, regla.problemas, regla.motivo_skip) == ("pass", [], None)


def test_duplicados_alternative_offers_are_not_compared():
    resultado = _res(ofertas=[_o("1", "ALFA", "10.00"), _o("1", "ALFA", "8.00", marca="OTRA", alt=True)])

    assert validar_duplicados(resultado, _perfil()).estado == "pass"


def test_duplicados_skips_when_numbering_restarts_by_section():
    resultado = _res(ofertas=[_o("1", "ALFA", "1"), _o("1", "ALFA", "2")])

    regla = validar_duplicados(resultado, _perfil(numeracion_reinicia_por_seccion=True))

    assert (regla.estado, regla.severidad, regla.problemas) == ("skip", "error", [])
    assert regla.motivo_skip


# ---------------------------------------------------------------------------
# Esquema
# ---------------------------------------------------------------------------


def test_esquema_an_unreadable_price_is_an_error_naming_its_renglon():
    resultado = _res(["1", "2"], precios_ilegibles=[_o("2", "BETA", "abc")])

    regla = validar_esquema(_bloque(["1", "2"]), resultado)

    assert (regla.regla, regla.estado, regla.severidad, regla.motivo_skip) == ("esquema", "fail", "error", None)
    assert _campos(regla.problemas) == [("esquema", "error", 3, "2")]
    detalle = regla.problemas[0].detalle
    assert "precio no numérico" in detalle.lower() and "renglón 2" in detalle and "abc" in detalle
    assert "BETA" in detalle and "bloque 3" in detalle


def test_esquema_unreadable_price_without_result_renglones_still_fails():
    resultado = ResultadoBloque(bloque=3, precios_ilegibles=[_o("4", "ALFA", "s/n")])

    assert _campos(validar_esquema(_bloque(None), resultado).problemas) == [("esquema", "error", 3, "4")]


def test_esquema_a_renglon_without_number_in_a_numbered_block_is_an_error():
    regla = validar_esquema(_bloque(["1", "2", "3"]), _res(["1", "", "3"]))

    assert regla.estado == "fail"
    assert _campos(regla.problemas) == [("esquema", "error", 3, None)]
    detalle = regla.problemas[0].detalle
    assert "renglón vacío" in detalle.lower() and "posición 2" in detalle and "bloque 3" in detalle


@pytest.mark.parametrize("renglones", [None, [], ["Paracetamol 500 mg", "Ibuprofeno"]])
def test_esquema_a_renglon_without_number_in_a_block_without_numbered_renglones_passes(renglones):
    """Positional numbering as today (extractor._numerar_por_posicion)."""
    regla = validar_esquema(_bloque(renglones), _res(["", ""]))

    assert (regla.estado, regla.problemas) == ("pass", [])


def test_esquema_skips_without_result_renglones_nor_unreadable_prices():
    regla = validar_esquema(_bloque(["1"]), ResultadoBloque(bloque=3, ofertas=[_o("1")]))

    assert (regla.estado, regla.severidad, regla.problemas) == ("skip", "error", [])
    assert regla.motivo_skip


def test_esquema_passes_a_clean_result():
    regla = validar_esquema(_bloque(["1", "2"]), _res(["1", "2"]))

    assert (regla.estado, regla.problemas, regla.motivo_skip) == ("pass", [], None)


# ---------------------------------------------------------------------------
# Round 2 (task 2.8 S9, S10): document context
# ---------------------------------------------------------------------------

from services.extraccion.comparativas_agente.modelos import OfertaProcesada  # noqa: E402
from services.extraccion.comparativas_agente.validadores import (  # noqa: E402
    ContextoDocumento,
    contexto_documento,
)


def _proc(renglon, proveedor, precio, marca="", motivo=None, **cambios) -> OfertaProcesada:
    return OfertaProcesada(
        renglon=renglon, proveedor=proveedor, precio=precio, marca=marca, precio_normalizado=precio,
        marca_normalizada=marca or "SIN MARCA", incluida=motivo is None, motivo_exclusion=motivo, **cambios,
    )


def test_s9_a_renglon_another_block_returned_is_not_missing_with_the_document_context():
    """JUNIO, Descartables: block 0 flagged renglones other blocks returned."""
    bloques = [_bloque(_numeros(1, 10), indice=0), _bloque(_numeros(6, 10), indice=1)]
    resultados = [_res(_numeros(1, 5), indice=0), _res(_numeros(6, 10), indice=1)]
    documento = contexto_documento(bloques, resultados)

    sin_contexto = validar_cobertura(bloques[0], resultados[0])
    con_contexto = validar_cobertura(bloques[0], resultados[0], documento=documento)

    assert _campos(sin_contexto.problemas) == [("cobertura", "error", 0, n) for n in _numeros(6, 10)]
    assert (con_contexto.estado, con_contexto.problemas) == ("pass", [])


def test_s9_a_renglon_returned_in_another_sheet_is_still_missing():
    bloques = [_bloque(["1", "2"], indice=0, hoja="A"), _bloque(["2"], indice=1, hoja="B")]
    resultados = [_res(["1"], indice=0), _res(["2"], indice=1)]

    regla = validar_cobertura(bloques[0], resultados[0], documento=contexto_documento(bloques, resultados))

    assert _campos(regla.problemas) == [("cobertura", "error", 0, "2")]


def test_s9_a_gap_renglon_another_block_returned_is_no_gap():
    bloques = [_bloque(["4", "8"], indice=0), _bloque(["9"], indice=1)]
    resultados = [_res(["4", "8"], indice=0), _res(["5", "6", "7", "9"], indice=1)]

    regla = validar_cobertura(bloques[0], resultados[0], documento=contexto_documento(bloques, resultados))

    assert (regla.estado, regla.problemas) == ("pass", [])


def _med_066():
    """066-2026 MED: renglones 1-52, codes 99001 and 206001-206021 parsed inside block 1."""
    codigos = ["99001"] + [str(n) for n in range(206001, 206022)]
    bloques = [_bloque(_numeros(1, 50), indice=0), _bloque(["51", "52"] + codigos, indice=1)]
    resultados = [_res(_numeros(1, 50), indice=0), _res(["51", "52"], indice=1)]
    return bloques, resultados


def test_s9_the_outlier_median_is_the_documents_with_the_document_context():
    bloques, resultados = _med_066()

    sin_contexto = validar_cobertura(bloques[1], resultados[1])
    con_contexto = validar_cobertura(bloques[1], resultados[1], documento=contexto_documento(bloques, resultados))

    # round 1: the block's own median (206001-ish) keeps every code as a renglon
    assert _campos(sin_contexto.problemas)[:2] == [("cobertura", "error", 1, "99001"), ("cobertura", "error", 1, "206001")]
    assert len(sin_contexto.problemas) == 22 + 2   # 22 missing codes, gaps 53-99000 and 99002-206000
    assert (con_contexto.estado, con_contexto.problemas) == ("pass", [])


def test_s9_every_key_left_out_with_the_documents_median_skips_and_lists_them():
    bloques = [_bloque(_numeros(1, 30), indice=0), _bloque(["99001", "206001"], indice=1)]
    resultados = [_res(_numeros(1, 30), indice=0), _res([], indice=1)]

    regla = validar_cobertura(bloques[1], resultados[1], documento=contexto_documento(bloques, resultados))

    assert (regla.estado, regla.problemas) == ("skip", [])
    assert "99001" in regla.motivo_skip and "206001" in regla.motivo_skip


@pytest.mark.parametrize("con_contexto", [False, True])
def test_s9_the_parsed_key_0_is_always_left_out(con_contexto):
    bloque, resultado = _bloque(["0", "1", "2", "3"]), _res(["1", "2", "3"])
    documento = contexto_documento([bloque], [resultado]) if con_contexto else None

    regla = validar_cobertura(bloque, resultado, documento=documento)

    assert (regla.estado, regla.problemas) == ("pass", [])
    # not a gap end either: "00" before 5 leaves no gap 1-4
    assert validar_cobertura(_bloque(["00", "5", "6"]), _res(["5", "6"]), documento=documento).problemas == []


def test_s9_an_empty_document_context_behaves_as_round_1():
    regla = validar_cobertura(_bloque(["1", "2"]), _res(["1"]), documento=ContextoDocumento())

    assert _campos(regla.problemas) == [("cobertura", "error", 3, "2")]


def _comparativa_3():
    """Comparativa (3) r26 New Drog: 273.33 and 503.48; Comparativa (3).excluidas.csv "503.48;alt"."""
    resultado = _res(ofertas=[_o("026", "New Drog", "273,33", ""), _o("026", "New Drog", "503,48", ""),
                              _o("26", "BETA", "300,00", "")])
    return resultado


def test_s10_a_duplicate_the_post_process_excludes_as_alt_is_still_compared():
    """S10 reverted (user L9): an alt the expected file counts as an offer is a real error (624.26 r15)."""
    procesadas = (_proc("26", "NEW DROG", "273,33"), _proc("26", "NEW DROG", "503,48", motivo="alt"),
                  _proc("26", "BETA", "300,00"))

    sin_contexto = validar_duplicados(_comparativa_3(), _perfil())
    con_contexto = validar_duplicados(_comparativa_3(), _perfil(), documento=ContextoDocumento(procesadas=procesadas))

    assert _campos(sin_contexto.problemas) == [("duplicado", "error", 3, "26")]
    assert _campos(con_contexto.problemas) == [("duplicado", "error", 3, "26")]


@pytest.mark.parametrize("motivo", [None, "duplicada", "vencimiento", "desestimada"])
def test_s10_a_duplicate_whose_extra_offer_is_not_an_alt_still_fires(motivo):
    procesadas = (_proc("26", "NEW DROG", "273,33"), _proc("26", "NEW DROG", "503,48", motivo=motivo),
                  _proc("26", "BETA", "300,00"))

    regla = validar_duplicados(_comparativa_3(), _perfil(), documento=ContextoDocumento(procesadas=procesadas))

    assert _campos(regla.problemas) == [("duplicado", "error", 3, "26")]


def test_s10_an_offer_without_its_processed_one_is_compared_as_in_round_1():
    """624.26 r15: the match needs sheet, renglon, provider key, raw price and brand."""
    procesadas = (_proc("26", "NEW DROG", "503,48", motivo="alt", hoja="H2"),
                  _proc("26", "NEW DROG", "503,48", marca="OTRA", motivo="alt"))

    regla = validar_duplicados(_comparativa_3(), _perfil(), documento=ContextoDocumento(procesadas=procesadas))

    assert _campos(regla.problemas) == [("duplicado", "error", 3, "26")]


def test_s9_s10_validar_bloque_passes_the_document_context():
    bloques = [_bloque(["1", "2"], indice=3), _bloque(["2"], indice=4)]
    resultados = [_res(["1"], ofertas=[_o("1", "ALFA", "1"), _o("1", "ALFA", "2")]), _res(["2"], indice=4)]
    procesadas = (_proc("1", "ALFA", "1", "ELEA"), _proc("1", "ALFA", "2", "ELEA", motivo="alt"))
    documento = contexto_documento(bloques, resultados, procesadas)

    reglas = validar_bloque(bloques[0], resultados[0], _perfil(), documento=documento)

    assert [(r.regla, r.estado) for r in reglas] == [("cobertura", "pass"), ("duplicados", "fail"), ("esquema", "pass")]
    assert [r.estado for r in validar_bloque(bloques[0], resultados[0], _perfil())][:2] == ["fail", "fail"]


def test_contexto_documento_collects_returned_and_parsed_renglones_offers_and_providers():
    bloques = [_bloque(["R1", "02"], indice=0, hoja="A"), _bloque(None, indice=1, hoja="B")]
    resultados = [_res(["1"], indice=0), ResultadoBloque(bloque=1, ofertas=[_o("07")])]
    procesadas = [_proc("1", "ALFA", "1")]

    documento = contexto_documento(bloques, resultados, procesadas, _perfil())

    assert documento.devueltos == frozenset({("A", "1"), ("B", "7")})
    assert documento.parseados == ("1", "2")
    assert documento.procesadas == tuple(procesadas)
    assert documento.proveedores == ("ALFA", "BETA", "GAMA")
