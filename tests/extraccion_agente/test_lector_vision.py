"""Vision reader of loose quotations (odd comparativas-presupuestos-sueltos T2, S3, S4).

No test calls Gemini: the model client is a fake that answers from a list, and the page rendering
is replaced by fake bytes (one test renders a real 2-page PDF with PyMuPDF)."""

import json
from types import SimpleNamespace

import pytest
from google.genai import types

import services.extraccion.comparativas_agente.lector_vision as lv
import services.extraccion.gemini_errors as gemini_errors
from services.extraccion.comparativas_agente.modelos import PerfilEstructura
from services.extraccion.comparativas_agente.postproceso import aplicar_postproceso

PERFIL = PerfilEstructura(
    layout="bloque_por_proveedor", patron_renglon=r"^\d+$", columnas={}, ubicacion_marca="", ubicacion_proveedor="",
    proveedores=[], no_cotiza=["NO COTIZA"], encabezados_repetidos=False, tablas_partidas_entre_paginas=False,
    numeracion_reinicia_por_seccion=True, confianza=0.8, clase_documento="presupuestos_sueltos",
)


def _fila(renglon, precio, texto, marca="", alternativa=False, no_cotiza=False):
    return {"renglon": renglon, "precio_unitario": precio, "marca": marca, "texto": texto,
            "alternativa": alternativa, "no_cotiza": no_cotiza}


# Trimmed from the LA 48 spike answer (%TEMP%/gpHBepMw/la48/respuesta.json, Log L2).
LA48 = {"presupuestos": [
    {"proveedor": "Labelec ingeniería", "paginas": [1], "ofertas": [
        _fila("Item 1", 8040.0, "Item 1: OSMOLITE HN RTH 1000 ML", "ABBOTT"),
        _fila("2", 8189.0, "Item 2: JEVITY RTH RTH NORMOCAL C/FIBRA 1000 ML", "ABBOTT")]},
    {"proveedor": "DROGUERIA DEL LITORAL S.A.", "paginas": [4], "ofertas": [
        _fila("3", 17715.852, "NUTRO PREMIUM PREFIBRA 1.5 - 1000 ML (8) *** ALTERNATIVA ***", alternativa=True),
        _fila("1", 12402.621, "NUTRO PREMIUM 1.2 CAL - 1000 ML"),
        _fila("4", 0.0, "NO COTIZA", no_cotiza=True)]},
    {"proveedor": "Droguería Nueva Era", "paginas": [7], "ofertas": [
        _fila("12", 16963.88, "NESTLE NIDINA 1 X 800 G (formula inicio)", "NESTLE"),
        _fila("13", 19833.0, "VTO 06/27 --- NESTLE NAN SIN LACTOSA NF X 400 G", "NESTLE"),
        _fila("2", 0.0, "Formula isocalorica liquida por litro")]},
    {"proveedor": "FRESENIUS KABI", "paginas": [5, 6], "ofertas": [
        _fila("1", 6831.66, "FRESUBIN ORIGINAL 1000 ML EB ... VTO. PROMEDIO: 13 MESES", "FRESENIUS KABI S.A."),
        _fila("5", 5747.5, "FRESUBIN ENERGY 500ml EasyBag ... CAJA X 15 UNIDADES", "FRESENIUS KABI")]},
]}


def _respuesta(datos, finish_reason=types.FinishReason.STOP):
    texto = datos if isinstance(datos, str) else json.dumps(datos)
    return SimpleNamespace(text=texto, candidates=[SimpleNamespace(finish_reason=finish_reason)])


class _Cliente:
    def __init__(self, *respuestas):
        self.llamadas, self._respuestas, self.models = [], list(respuestas), self

    def generate_content(self, **kwargs):
        self.llamadas.append(kwargs)
        respuesta = self._respuestas[0] if len(self._respuestas) == 1 else self._respuestas.pop(0)
        if callable(respuesta):   # by the first page image of the call
            respuesta = respuesta(kwargs["contents"][0].inline_data.data)
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta


@pytest.fixture
def modelo(monkeypatch):
    """Install a fake client answering the given responses and n fake pages."""
    def instalar(*respuestas, paginas=3):
        cliente = _Cliente(*respuestas)
        monkeypatch.setattr(lv, "get_next_client", lambda: cliente)
        monkeypatch.setattr(lv, "paginas_png", lambda ruta: [f"png{i}".encode() for i in range(1, paginas + 1)])
        monkeypatch.setattr(gemini_errors.time, "sleep", lambda segundos: None)
        return cliente
    return instalar


def _leer(instrucciones=None):
    return lv.leer_presupuestos("Ofertas de LA 48.pdf", PERFIL, instrucciones)


def test_one_call_with_every_page_image_and_the_prompt(modelo):
    cliente = modelo(_respuesta(LA48), paginas=3)

    lectura = _leer("Use the unit price")

    assert len(cliente.llamadas) == 1
    contenido = cliente.llamadas[0]["contents"]
    assert [p.inline_data.data for p in contenido[:3]] == [b"png1", b"png2", b"png3"]
    assert {p.inline_data.mime_type for p in contenido[:3]} == {"image/png"}
    assert contenido[3].startswith(lv.PROMPT) and contenido[3].endswith("Use the unit price")
    assert cliente.llamadas[0]["model"] == lv.MODELO_PRINCIPAL
    assert lectura.problemas == []
    assert lectura.traza.model_dump() == {"paginas": 3, "tramos": [(1, 3)]}


def test_provider_renglon_price_brand_and_text_map_to_the_agents_offers(modelo):
    modelo(_respuesta(LA48))

    ofertas = _leer().ofertas

    labelec = [o for o in ofertas if o.proveedor == "Labelec ingeniería"]
    assert [(o.renglon, o.precio, o.marca, o.nota, o.alt) for o in labelec] == [
        ("1", "8040.0", "ABBOTT", "Item 1: OSMOLITE HN RTH 1000 ML", False),
        ("2", "8189.0", "ABBOTT", "Item 2: JEVITY RTH RTH NORMOCAL C/FIBRA 1000 ML", False)]
    assert [o.hoja for o in ofertas] == [None] * len(ofertas)
    litoral = [(o.renglon, o.precio, o.alt) for o in ofertas if o.proveedor.startswith("DROGUERIA DEL LITORAL")]
    # The no-offer rows (NO COTIZA, price 0) are dropped as the block extractor drops them (CO-1).
    assert litoral == [("3", "17715.852", True), ("1", "12402.621", False)]


def test_renglon_has_no_section_prefix_even_when_the_profile_says_numbering_restarts(modelo):
    modelo(_respuesta(LA48))

    renglones = {o.renglon for o in _leer().ofertas}

    assert renglones == {"1", "2", "3", "5", "12", "13"}


@pytest.mark.parametrize("texto, nota", [
    ("FRESUBIN HP ENERGY VTO.PROMEDIO:10 MESES", "FRESUBIN HP ENERGY PROMEDIO:10 MESES"),
    ("THICK & EASY Vto. promedio: 48 meses", "THICK & EASY promedio: 48 meses"),
    ("VTO 06/27 --- NESTLE NAN", "VTO 06/27 --- NESTLE NAN"),
    ("NAN 1 VTO: 03/27 PROMEDIO DE LOTES", "NAN 1 VTO: 03/27 PROMEDIO DE LOTES"),
])
def test_only_the_expiry_word_of_an_average_shelf_life_leaves_the_note(modelo, texto, nota):
    modelo(_respuesta({"presupuestos": [{"proveedor": "FRESENIUS KABI", "paginas": [1],
                                         "ofertas": [_fila("1", 10.0, texto, "")]}]}))

    assert [o.nota for o in _leer().ofertas] == [nota]


@pytest.mark.parametrize("texto, incluida", [
    ("VCTO PROMEDIO 12 MESES", True),
    ("VENCIMIENTO PROMEDIO: 12 meses", True),
    ("V.T.O. PROMEDIO 13", True),
    ("VTO 06/27 VTO. PROMEDIO: 13 MESES", False),
    ("SIN CANJE VTO PROMEDIO 13 MESES", False),
    ("VTO PROMEDIO 06/27", False),
    ("VTO: 13 MESES PROMEDIO", False),
])
def test_the_average_shelf_life_exception_is_narrow(modelo, texto, incluida):
    modelo(_respuesta({"presupuestos": [{"proveedor": "FRESENIUS KABI", "paginas": [1],
                                         "ofertas": [_fila("1", 10.0, texto, "")]}]}))

    [oferta] = aplicar_postproceso(_leer().ofertas, PERFIL, columna_de_marca=False)

    assert oferta.incluida is incluida


def test_outside_the_vision_path_co5_still_excludes_an_average_shelf_life():
    from services.extraccion.comparativas_agente.modelos import OfertaExtraida

    [oferta] = aplicar_postproceso(
        [OfertaExtraida(renglon="1", proveedor="F", precio="10,00", marca="", nota="VTO. PROMEDIO: 13 MESES")],
        PERFIL, columna_de_marca=False)

    assert (oferta.incluida, oferta.motivo_exclusion) == (False, "vencimiento")


@pytest.mark.parametrize("texto", [None, "", "[1]"])
def test_an_empty_or_non_object_answer_is_an_unextracted_problem(modelo, texto):
    modelo(_respuesta(texto))

    assert [p.tipo for p in _leer().problemas] == ["bloque_sin_extraer"]


def test_the_post_process_excludes_alternatives_and_expiry_as_for_any_offer(modelo):
    modelo(_respuesta(LA48))

    procesadas = aplicar_postproceso(_leer().ofertas, PERFIL, columna_de_marca=False)

    por_texto = {o.nota: (o.incluida, o.motivo_exclusion, o.precio_normalizado) for o in procesadas}
    assert por_texto["NUTRO PREMIUM PREFIBRA 1.5 - 1000 ML (8) *** ALTERNATIVA ***"] == (False, "alt", "17715.85")
    assert por_texto["VTO 06/27 --- NESTLE NAN SIN LACTOSA NF X 400 G"] == (False, "vencimiento", "19833.00")
    # User (Log L8): an average shelf life is not an expiry in a loose quotation, so the offer stays.
    assert por_texto["FRESUBIN ORIGINAL 1000 ML EB ... PROMEDIO: 13 MESES"] == (True, None, "6831.66")
    assert por_texto["FRESUBIN ENERGY 500ml EasyBag ... CAJA X 15 UNIDADES"] == (True, None, "5747.50")
    assert "NO COTIZA" not in por_texto and "Formula isocalorica liquida por litro" not in por_texto


def test_a_long_document_is_read_in_consecutive_page_chunks(modelo, monkeypatch):
    monkeypatch.setattr(lv, "MAX_PAGINAS_POR_LLAMADA", 2)
    primera = {"presupuestos": [LA48["presupuestos"][0]]}
    segunda = {"presupuestos": [LA48["presupuestos"][3]]}
    cliente = modelo(_respuesta(primera), _respuesta(segunda), paginas=3)

    lectura = _leer()

    assert [[p.inline_data.data for p in ll["contents"][:-1]] for ll in cliente.llamadas] == [
        [b"png1", b"png2"], [b"png3"]]
    assert lectura.traza.tramos == [(1, 2), (3, 3)]
    assert [r.bloque for r in lectura.resultados] == [0, 1]
    assert [o.proveedor for o in lectura.ofertas] == ["Labelec ingeniería"] * 2 + ["FRESENIUS KABI"] * 2


@pytest.mark.parametrize("presupuesto, tramos", [
    (8, [(1, 2), (3, 3)]),        # S8 (c): two 4-byte pages fill the budget
    (3, [(1, 1), (2, 2), (3, 3)]),  # a page over the budget goes alone
])
def test_a_chunk_stays_within_the_image_byte_budget(modelo, monkeypatch, presupuesto, tramos):
    monkeypatch.setattr(lv, "MAX_BYTES_POR_LLAMADA", presupuesto)
    cliente = modelo(_respuesta({"presupuestos": []}), paginas=3)

    lectura = _leer()

    assert lectura.traza.tramos == tramos
    assert [len(ll["contents"]) - 1 for ll in cliente.llamadas] == [h - d + 1 for d, h in tramos]


def test_a_document_that_cannot_be_rendered_is_an_unextracted_problem_never_a_crash(modelo, monkeypatch):
    cliente = modelo(_respuesta(LA48))

    def roto(ruta):
        raise RuntimeError("cannot authenticate document")
    monkeypatch.setattr(lv, "paginas_png", roto)

    lectura = _leer()

    assert [(p.tipo, p.severidad) for p in lectura.problemas] == [("bloque_sin_extraer", "error")]
    assert "cannot authenticate document" in lectura.problemas[0].detalle
    assert lectura.ofertas == [] and cliente.llamadas == []


@pytest.mark.parametrize("respuesta, motivo", [
    (_respuesta(LA48, finish_reason=types.FinishReason.MAX_TOKENS), "truncada"),
    (_respuesta('{"presupuestos": [{"proveedor": "X", "ofer'), "JSON"),
    (_respuesta({"otra": []}), "presupuestos"),
    (RuntimeError("500 internal"), "500"),
])
def test_a_failed_or_truncated_answer_is_an_unextracted_problem_never_a_crash(modelo, monkeypatch, respuesta, motivo):
    monkeypatch.setattr(lv, "MAX_PAGINAS_POR_LLAMADA", 2)
    bien = _respuesta({"presupuestos": [LA48["presupuestos"][0]]})
    modelo(lambda primera: respuesta if primera == b"png1" else bien, paginas=3)

    lectura = _leer()

    [problema] = lectura.problemas
    assert (problema.tipo, problema.severidad, problema.bloque) == ("bloque_sin_extraer", "error", 0)
    assert problema.detalle.startswith("No se pudo extraer (páginas 1 a 2): ") and motivo in problema.detalle
    assert [o.proveedor for o in lectura.ofertas] == ["Labelec ingeniería"] * 2


def test_render_gives_one_png_per_pdf_page_and_one_for_an_image(tmp_path):
    fitz = pytest.importorskip("fitz")
    pdf = fitz.open()
    for _ in range(2):
        pdf.new_page(width=200, height=300)
    pdf.save(tmp_path / "doc.pdf")
    pdf.close()
    imagen = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 30), False)
    imagen.save(tmp_path / "scan.png")

    paginas = lv.paginas_png(tmp_path / "doc.pdf")
    [unica] = lv.paginas_png(tmp_path / "scan.png")

    assert len(paginas) == 2 and all(p.startswith(b"\x89PNG") for p in paginas + [unica])
    assert fitz.Pixmap(unica).width == 40


def _imagen(fitz, ancho, alto):
    pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, ancho, alto), False)
    pixmap.clear_with(255)
    return pixmap


def test_render_zoom_comes_from_the_widest_page_image_never_from_a_small_logo(tmp_path):
    fitz = pytest.importorskip("fitz")
    pdf = fitz.open()
    solo_logo = pdf.new_page(width=200, height=300)
    solo_logo.insert_image(fitz.Rect(10, 10, 30, 20), pixmap=_imagen(fitz, 20, 10))
    escaneada = pdf.new_page(width=200, height=300)
    escaneada.insert_image(fitz.Rect(10, 10, 30, 20), pixmap=_imagen(fitz, 20, 10))   # logo first
    escaneada.insert_image(fitz.Rect(0, 0, 200, 300), pixmap=_imagen(fitz, 600, 900))
    pdf.save(tmp_path / "doc.pdf")
    pdf.close()

    logo, scan = lv.paginas_png(tmp_path / "doc.pdf")

    assert fitz.Pixmap(logo).width == 400   # S8 (a): the no-image default 2.0, not 20 px
    assert fitz.Pixmap(scan).width == 600   # the scan's native width


def test_the_prompt_asks_for_the_full_company_name_and_the_logo_only_as_a_last_resort(modelo):
    # S9 (Log L12): Pharma Center was read from its logo ("PHARMA CENTER") instead of the razon social.
    cliente = modelo(_respuesta(LA48), paginas=1)
    _leer()
    enviado = " ".join(cliente.llamadas[0]["contents"][1].split())

    assert ('proveedor: the full company name of the issuer as written in the quotation (its razón social, '
            'for example "DROGUERIA PHARMA CENTER SRL"') in enviado
    assert "Use the name in the logo only when the quotation writes no other name." in enviado
    assert "never the hospital or the buyer" in enviado
    assert "Never use a slogan." in enviado
    assert "If the letterhead only has a logo, read the name in the logo." not in enviado
    assert lv.PROMPT_VISION_VERSION == "PROMPT_VISION_V2"


# --- Task 3.4 (odd comparativas-3-4-capas-memoria T1, S6): lessons in vision, never examples ------

from services.extraccion.comparativas_agente import prompt_builder as pb  # noqa: E402
from services.extraccion.comparativas_agente.memoria import LeccionRecuperada, MemoriaRecuperada  # noqa: E402

LECCIONES = [LeccionRecuperada(id="t1", version=1, nivel="tipo", instruccion="Type rule.", contenido_hash="h1"),
             LeccionRecuperada(id="c1", version=4, nivel="cliente", instruccion="Client rule.", contenido_hash="h2")]


def test_the_lessons_follow_the_client_instructions_as_layer_4(modelo):
    cliente = modelo(_respuesta(LA48), paginas=2)

    lv.leer_presupuestos("Ofertas de LA 48.pdf", PERFIL, "Use the unit price", lecciones=LECCIONES)

    enviado = cliente.llamadas[0]["contents"][2]
    capa_4 = pb.memoria_en_prompt(MemoriaRecuperada(lecciones=LECCIONES)).capa_4
    assert enviado == f"{lv.PROMPT}\n{lv._TITULO_INSTRUCCIONES}\nUse the unit price\n{capa_4}"
    assert enviado.index("- [client] Client rule.") < enviado.index("- [structure type] Type rule.")
    assert pb.TITULO_CAPA_5 not in enviado


def test_the_lessons_go_without_client_instructions_too(modelo):
    cliente = modelo(_respuesta(LA48), paginas=1)

    lv.leer_presupuestos("Ofertas de LA 48.pdf", PERFIL, lecciones=LECCIONES)

    capa_4 = pb.memoria_en_prompt(MemoriaRecuperada(lecciones=LECCIONES)).capa_4
    assert cliente.llamadas[0]["contents"][1] == f"{lv.PROMPT}\n{capa_4}"


@pytest.mark.parametrize("argumentos", [{}, {"lecciones": ()}, {"lecciones": []}])
def test_without_lessons_the_vision_prompt_is_unchanged(modelo, argumentos):
    cliente = modelo(_respuesta(LA48), paginas=1)

    lv.leer_presupuestos("Ofertas de LA 48.pdf", PERFIL, "Use the unit price", **argumentos)

    assert cliente.llamadas[0]["contents"][1] == f"{lv.PROMPT}\n{lv._TITULO_INSTRUCCIONES}\nUse the unit price"
