"""Tests for scripts/reconocimiento_formatos_comparativas.py (odd comparativas-3-8-reconocimiento T1, S2-S4).

Never calls Gemini nor a database: the parser, the analysis, the profile description, the embedding and the model
cache context are fakes, except in the wiring tests, where a fake client stands in for genai.Client."""

import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import reconocimiento_formatos_comparativas as rf

RAIZ = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


def _analisis(huella, descripcion):
    """An analysis result: the huella and a profile the fake describir reads back."""
    return SimpleNamespace(huella=huella, perfil=SimpleNamespace(descripcion=descripcion))


class Fake:
    """respuestas: document name -> one answer per analysis call (pass 1 then pass 2): an _analisis or an exception.
    vectores: description -> vector (or exception). The parser returns the work copy's text, the document name."""

    def __init__(self, respuestas, vectores, *, parseo_falla=(), aciertos_cache=0, textos=None):
        self.respuestas = {k: list(v) for k, v in respuestas.items()}
        self.textos = {k: list(v) for k, v in (textos or {}).items()}   # document -> one text per pass
        self.textos_pedidos: list[tuple[object, list]] = []
        self.descripciones_pedidas = 0
        self.vectores = vectores
        self.parseo_falla = set(parseo_falla)
        self.parseos: list[Path] = []
        self.analisis: list[tuple[str, object]] = []
        self.entornos: list[object] = []
        self.cache_activa = None
        self.embebidos: list[str] = []

    def parsear(self, ruta: Path):
        self.parseos.append(ruta)
        nombre = ruta.read_text(encoding="utf-8")
        if nombre in self.parseo_falla:
            raise ValueError(f"no se pudo leer {nombre}")
        return [nombre]

    def analizar(self, fragmentos):
        nombre = fragmentos[0]
        self.analisis.append((nombre, self.cache_activa))
        respuesta = self.respuestas[nombre].pop(0)
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta

    def describir(self, perfil):
        self.descripciones_pedidas += 1
        return perfil.descripcion

    def texto_documento(self, perfil, fragmentos):
        self.textos_pedidos.append((perfil, fragmentos))
        return self.textos[fragmentos[0]].pop(0)

    def embeber(self, descripcion, registro):
        self.embebidos.append(descripcion)
        registro.anotar("embedding", "fake-embedding", respuesta=SimpleNamespace(
            usage_metadata=None, metadata=None, embeddings=[SimpleNamespace(values=[0.0], statistics=None)]))
        valor = self.vectores[descripcion]
        if isinstance(valor, Exception):
            raise valor
        return list(valor)

    @contextmanager
    def entorno(self, cache_dir, registro):
        self.entornos.append(cache_dir)
        self.cache_activa = cache_dir
        contador = SimpleNamespace(hits=0, misses=0)
        contador.contadores = lambda: (contador.hits, contador.misses)
        try:
            yield contador if cache_dir is not None else None
        finally:
            self.cache_activa = None

    def herramientas(self):
        return rf.Herramientas(parsear=self.parsear, analizar=self.analizar, describir=self.describir,
                               embeber=self.embeber, entorno=self.entorno, texto_documento=self.texto_documento)


def _conjuntos(tmp_path, referencia, control=()):
    """Reference and control folders whose files hold their own name (read back by Fake.parsear via the copy)."""
    dirs = {}
    for nombre_dir, nombres in (("ref", referencia), ("ctrl", control)):
        carpeta = tmp_path / nombre_dir
        carpeta.mkdir()
        for nombre in nombres:
            (carpeta / nombre).write_text(nombre, encoding="utf-8")
        dirs[nombre_dir] = carpeta
    return dirs["ref"], dirs["ctrl"]


def _etiquetas(**familias):
    """documento -> (conjunto, familia)."""
    return rf.Etiquetas(documentos={k: {"conjunto": c, "familia": f} for k, (c, f) in familias.items()},
                        equivalentes=[])


def _medir(tmp_path, fake, referencia, control=(), etiquetas=None, umbrales=(0.85,), **kwargs):
    ref, ctrl = _conjuntos(tmp_path, referencia, control)
    etiquetas = etiquetas or rf.Etiquetas(documentos={}, equivalentes=[])
    return rf.medir(ref, ctrl, etiquetas, umbrales=list(umbrales), herramientas=fake.herramientas(), **kwargs)


def _doc(reporte, nombre):
    (doc,) = [d for d in reporte["documentos"] if d["documento"] == nombre]
    return doc


# ---------------------------------------------------------------------------
# Store (pass 1)
# ---------------------------------------------------------------------------


def test_solo_se_guarda_un_documento_con_huella(tmp_path):
    fake = Fake({"a.pdf": [_analisis("h1", "da"), _analisis("h1", "da")],
                 "b.pdf": [_analisis(None, "db"), _analisis(None, "db")]},
                {"da": [1.0, 0.0], "db": [0.0, 1.0]})

    reporte = _medir(tmp_path, fake, ["a.pdf", "b.pdf"])

    assert [g["documento"] for g in reporte["guardados"]] == ["a.pdf"]
    assert _doc(reporte, "a.pdf")["pasada1"]["guardado"] is True
    assert _doc(reporte, "b.pdf")["pasada1"]["guardado"] is False
    # Pass 1 embeds only what it saves; pass 2 embeds every document.
    assert fake.embebidos == ["da", "da", "db"]
    assert reporte["totales"]["guardados"] == 1


def test_los_originales_no_se_tocan_y_se_parsea_una_copia_una_vez(tmp_path):
    fake = Fake({"a.pdf": [_analisis("h1", "da"), _analisis("h1", "da")],
                 "c.pdf": [_analisis("h2", "dc")]}, {"da": [1.0, 0.0], "dc": [0.0, 1.0]})
    ref, ctrl = _conjuntos(tmp_path, ["a.pdf"], ["c.pdf"])
    antes = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (ref / "a.pdf", ctrl / "c.pdf")}

    rf.medir(ref, ctrl, rf.Etiquetas({}, []), umbrales=[0.85], herramientas=fake.herramientas())

    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in antes} == antes
    assert sorted(p.read_bytes() for p in ref.iterdir()) == [b"a.pdf"]
    assert len(fake.parseos) == 2   # each document parsed once, from a copy
    assert all(p.parent not in (ref, ctrl) for p in fake.parseos)


# ---------------------------------------------------------------------------
# Lookup (pass 2): exact huella first, then similarity top-1
# ---------------------------------------------------------------------------


def test_huella_exacta_primero_y_sin_similitud(tmp_path):
    fake = Fake({"a.pdf": [_analisis("h1", "da")], "b.pdf": [_analisis("h2", "db")],
                 "a.pdf#2": [], "x.pdf": [_analisis("h1", "dx")]},
                {"da": [1.0, 0.0], "db": [0.0, 1.0], "dx": [0.0, 1.0]})
    fake.respuestas["a.pdf"].append(_analisis("h1", "da"))
    fake.respuestas["b.pdf"].append(_analisis("h2", "db"))
    etiquetas = _etiquetas(**{"a.pdf": ("referencia", "F1"), "b.pdf": ("referencia", "F2"),
                              "x.pdf": ("control", "F1")})

    reporte = _medir(tmp_path, fake, ["a.pdf", "b.pdf"], ["x.pdf"], etiquetas)

    x = _doc(reporte, "x.pdf")
    # x's vector equals b's, but its huella is a's: the huella wins and no similarity lookup is made.
    assert x["huella_hit"] == {"documento": "a.pdf", "familia": "F1", "clase": "correcto", "equivalente": False}
    assert x["similitud"] is None
    assert x["similitud_sin_propio"] is None


def test_similitud_solo_sin_huella_hit_y_top1(tmp_path):
    fake = Fake({"a.pdf": [_analisis("h1", "da"), _analisis("h1", "da")],
                 "b.pdf": [_analisis("h2", "db"), _analisis("h2", "db")],
                 "x.pdf": [_analisis(None, "dx")]},
                {"da": [1.0, 0.0], "db": [0.0, 1.0], "dx": [1.0, 2.0]})
    etiquetas = _etiquetas(**{"a.pdf": ("referencia", "F1"), "b.pdf": ("referencia", "F2"),
                              "x.pdf": ("control", "F1")})

    reporte = _medir(tmp_path, fake, ["a.pdf", "b.pdf"], ["x.pdf"], etiquetas)

    x = _doc(reporte, "x.pdf")
    assert x["huella_hit"] is None
    assert x["similitud"]["documento"] == "b.pdf"
    assert x["similitud"]["familia"] == "F2"
    assert x["similitud"]["clase"] == "incorrecto"
    assert x["similitud"]["similitud"] == pytest.approx(2 / 5 ** 0.5)


def test_empate_de_similitud_gana_el_nombre_menor():
    formatos = [rf.Formato("b.pdf", "h2", "F2", "db", [1.0, 0.0]),
                rf.Formato("a.pdf", "h1", "F1", "da", [2.0, 0.0])]

    formato, similitud, _ = rf.mas_similar([3.0, 0.0], formatos)

    assert formato.documento == "a.pdf"
    assert similitud == pytest.approx(1.0)


def test_el_umbral_es_inclusivo():
    # [1, 0] vs [3, 4]: cosine 3/5 exactly.
    formatos = [rf.Formato("a.pdf", "h1", "F1", "da", [3.0, 4.0])]
    resultado = rf.mas_similar([1.0, 0.0], formatos)

    assert resultado[1] == 0.6
    assert rf.reconocido(resultado, 0.6) is True
    assert rf.reconocido(resultado, 0.61) is False


def test_huella_repetida_en_la_pasada_1_la_gana_el_primero_guardado():
    guardados = [rf.Formato("a.pdf", "h1", "F1", "da", [1.0]), rf.Formato("b.pdf", "h1", "F1", "db", [1.0]),
                 rf.Formato("c.pdf", "h2", None, "dc", [1.0])]

    assert [f.documento for f in rf.formatos_visibles(guardados)] == ["a.pdf", "c.pdf"]
    # Without a's own entry (a looked up as a new document), b's entry is the format of h1.
    assert [f.documento for f in rf.formatos_visibles(guardados, excluir="a.pdf")] == ["b.pdf", "c.pdf"]
    assert rf.por_huella("h1", rf.formatos_visibles(guardados)).documento == "a.pdf"
    assert rf.por_huella("h3", rf.formatos_visibles(guardados)) is None


def test_reconocimiento_propio_y_de_otro_documento(tmp_path):
    # a and b share a family and a huella; c's huella changes between passes, so it falls to similarity.
    fake = Fake({"a.pdf": [_analisis("h1", "da"), _analisis("h1", "da")],
                 "b.pdf": [_analisis("h1", "db"), _analisis("h1", "db")],
                 "c.pdf": [_analisis("h3", "dc1"), _analisis("h4", "dc2")]},
                {"da": [1.0, 0.0, 0.0], "db": [0.9, 0.1, 0.0], "dc1": [0.0, 0.0, 1.0], "dc2": [0.0, 0.1, 1.0]})
    etiquetas = _etiquetas(**{"a.pdf": ("referencia", "F1"), "b.pdf": ("referencia", "F1"),
                              "c.pdf": ("referencia", None)})

    reporte = _medir(tmp_path, fake, ["a.pdf", "b.pdf", "c.pdf"], etiquetas=etiquetas, umbrales=[0.5, 0.999])

    a, b, c = (_doc(reporte, n) for n in ("a.pdf", "b.pdf", "c.pdf"))
    assert a["huella_hit"]["clase"] == "propio"
    assert a["huella_hit_sin_propio"] == {"documento": "b.pdf", "familia": "F1", "clase": "correcto",
                                          "equivalente": False}
    assert b["huella_hit"] == {"documento": "a.pdf", "familia": "F1", "clase": "correcto", "equivalente": False}
    assert c["huella_cambio"] is True
    assert c["descripcion_cambio"] is True
    assert c["huella_hit"] is None
    assert c["similitud"]["documento"] == "c.pdf"
    assert c["similitud"]["clase"] == "propio"
    assert c["similitud_sin_propio"]["documento"] == "a.pdf"
    assert c["similitud_sin_propio"]["clase"] == "incorrecto"
    assert c["similitud_propia"] == pytest.approx(1 / 1.01 ** 0.5)
    assert reporte["totales"]["huella_cambio"] == 1
    assert reporte["totales"]["descripcion_cambio"] == 1
    # a finds itself; b finds a (one format per huella, the first saved); c has no huella hit.
    assert reporte["totales"]["huella_hits"] == {"correcto": 1, "incorrecto": 0, "propio": 1}
    assert reporte["totales"]["huella_hits_sin_propio"] == {"correcto": 2, "incorrecto": 0}
    propios = {fila["umbral"]: fila["propio"] for fila in reporte["barrido"]}
    assert propios == {0.5: 1, 0.999: 0}


def test_hit_entre_familias_equivalentes_se_marca(tmp_path):
    fake = Fake({"a.pdf": [_analisis("h1", "da"), _analisis("h1", "da")], "x.pdf": [_analisis("h1", "dx")]},
                {"da": [1.0], "dx": [1.0]})
    etiquetas = rf.Etiquetas({"a.pdf": {"conjunto": "referencia", "familia": "F10"},
                              "x.pdf": {"conjunto": "control", "familia": "F5"}}, [["F5", "F10"]])

    reporte = _medir(tmp_path, fake, ["a.pdf"], ["x.pdf"], etiquetas)

    assert _doc(reporte, "x.pdf")["huella_hit"] == {"documento": "a.pdf", "familia": "F10", "clase": "incorrecto",
                                                    "equivalente": True}
    assert reporte["totales"]["huella_hits"]["incorrecto"] == 1
    assert reporte["totales"]["huella_hits_incorrectos_equivalentes"] == 1


# ---------------------------------------------------------------------------
# Threshold sweep and similarity statistics
# ---------------------------------------------------------------------------


def test_barrido_cuenta_correctos_falsos_positivos_y_perdidos(tmp_path):
    # Stored: s1 (F1) [1, 0], s2 (F2) [0, 1]. Control: X (F1) cos 0.9 with s1; Y (F2) cos 0.8 with s1 and 0.6 with
    # s2; Z (no family) cos 0.7 with s1.
    fake = Fake({"s1.pdf": [_analisis("h1", "d1"), _analisis("h1", "d1")],
                 "s2.pdf": [_analisis("h2", "d2"), _analisis("h2", "d2")],
                 "X.pdf": [_analisis("hx", "dX")], "Y.pdf": [_analisis(None, "dY")], "Z.pdf": [_analisis("hz", "dZ")]},
                {"d1": [1.0, 0.0], "d2": [0.0, 1.0], "dX": [0.9, 0.19 ** 0.5], "dY": [0.8, 0.6],
                 "dZ": [0.7, 0.51 ** 0.5]})
    etiquetas = _etiquetas(**{"s1.pdf": ("referencia", "F1"), "s2.pdf": ("referencia", "F2"),
                              "X.pdf": ("control", "F1"), "Y.pdf": ("control", "F2"), "Z.pdf": ("control", None)})

    reporte = _medir(tmp_path, fake, ["s1.pdf", "s2.pdf"], ["X.pdf", "Y.pdf", "Z.pdf"], etiquetas,
                     umbrales=[0.5, 0.75, 0.85, 0.95])

    filas = {f["umbral"]: f for f in reporte["barrido"]}
    claves = ("poblacion", "correcto", "incorrecto", "perdido", "sin_par")
    # s1 and s2 also count, looked up without their own entry: no other format of their family -> sin_par.
    assert {u: tuple(filas[u][k] for k in claves) for u in filas} == {
        0.5: (5, 1, 2, 0, 2),
        0.75: (5, 1, 1, 0, 3),   # Y (0.8) still wrong; Z (0.7) rejected, no family -> sin_par
        0.85: (5, 1, 0, 1, 3),   # Y below: its family has a format -> perdido
        0.95: (5, 0, 0, 2, 3),
    }
    assert [f["umbral"] for f in reporte["barrido"]] == [0.5, 0.75, 0.85, 0.95]


def test_estadisticas_de_similitud_por_familia_sin_el_par_propio(tmp_path):
    fake = Fake({"a.pdf": [_analisis("h1", "da"), _analisis("h1", "da")],
                 "b.pdf": [_analisis("h2", "db"), _analisis("h2", "db")],
                 "c.pdf": [_analisis("h3", "dc"), _analisis("h3", "dc")]},
                {"da": [1.0, 0.0], "db": [0.6, 0.8], "dc": [0.0, 1.0]})
    etiquetas = _etiquetas(**{"a.pdf": ("referencia", "F1"), "b.pdf": ("referencia", "F1"),
                              "c.pdf": ("referencia", "F2")})

    reporte = _medir(tmp_path, fake, ["a.pdf", "b.pdf", "c.pdf"], etiquetas=etiquetas)

    s = reporte["similitudes"]
    assert s["misma_familia"]["n"] == 2   # a->b and b->a
    assert s["misma_familia"]["min"] == pytest.approx(0.6)
    assert s["misma_familia"]["max"] == pytest.approx(0.6)
    assert s["distinta_familia"]["n"] == 4
    assert s["distinta_familia"]["min"] == pytest.approx(0.0)
    assert s["distinta_familia"]["mediana"] == pytest.approx(0.4)
    assert s["distinta_familia"]["max"] == pytest.approx(0.8)
    assert s["propio"]["n"] == 3
    assert s["propio"]["min"] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# Errors, labels, cache and cost
# ---------------------------------------------------------------------------


def test_un_error_por_documento_no_corta_la_corrida(tmp_path):
    fake = Fake({"a.pdf": [_analisis("h1", "da"), _analisis("h1", "da")],
                 "b.pdf": [RuntimeError("503 UNAVAILABLE"), _analisis("h2", "db")],
                 "e.pdf": [_analisis("h5", "de"), _analisis("h5", "de")],
                 "x.pdf": [RuntimeError("cuota")], "y.pdf": [_analisis(None, "dy")]},
                {"da": [1.0, 0.0], "db": [0.0, 1.0], "de": ValueError("embedding de 3 dimensiones"),
                 "dy": [1.0, 0.0]}, parseo_falla={"p.pdf"})

    reporte = _medir(tmp_path, fake, ["a.pdf", "b.pdf", "e.pdf", "p.pdf"], ["x.pdf", "y.pdf"])

    assert _doc(reporte, "p.pdf")["error_parseo"] == "ValueError: no se pudo leer p.pdf"
    assert _doc(reporte, "b.pdf")["pasada1"]["error_analisis"] == "RuntimeError: 503 UNAVAILABLE"
    assert _doc(reporte, "b.pdf")["pasada2"]["huella"] == "h2"
    assert _doc(reporte, "e.pdf")["pasada1"]["error_embedding"] == "ValueError: embedding de 3 dimensiones"
    assert _doc(reporte, "e.pdf")["pasada1"]["guardado"] is True   # saved without embedding, as validation does
    assert _doc(reporte, "x.pdf")["pasada2"]["error_analisis"] == "RuntimeError: cuota"
    assert _doc(reporte, "y.pdf")["similitud"]["documento"] == "a.pdf"
    assert reporte["totales"]["documentos"] == 6
    assert reporte["totales"]["con_error"] == 4


def test_un_embedding_fallido_en_la_pasada_2_deja_el_documento_fuera_del_barrido(tmp_path):
    fake = Fake({"a.pdf": [_analisis("h1", "da"), _analisis("h1", "da")], "x.pdf": [_analisis(None, "dx")]},
                {"da": [1.0], "dx": RuntimeError("429")})

    reporte = _medir(tmp_path, fake, ["a.pdf"], ["x.pdf"])

    x = _doc(reporte, "x.pdf")
    assert x["pasada2"]["error_embedding"] == "RuntimeError: 429"
    assert x["similitud"] is None
    assert reporte["barrido"][0]["poblacion"] == 1   # only a, looked up without its own entry
    assert reporte["totales"]["con_error"] == 1


def test_la_pasada_2_no_usa_el_cache_por_defecto(tmp_path):
    fake = Fake({"a.pdf": [_analisis("h1", "da"), _analisis("h1", "da")], "x.pdf": [_analisis(None, "dx")]},
                {"da": [1.0], "dx": [1.0]})
    ref, ctrl = _conjuntos(tmp_path, ["a.pdf"], ["x.pdf"])

    reporte = rf.medir(ref, ctrl, rf.Etiquetas({}, []), umbrales=[0.85], herramientas=fake.herramientas())

    assert fake.analisis == [("a.pdf", ref / "cache_modelo"), ("a.pdf", None), ("x.pdf", None)]
    assert reporte["segunda_con_cache"] is False
    assert reporte["costo"]["pasada2"]["cache"] is None
    assert reporte["costo"]["pasada1"]["cache"]["dirs"] == [str(ref / "cache_modelo")]


def test_segunda_con_cache_usa_el_cache_de_cada_conjunto(tmp_path):
    fake = Fake({"a.pdf": [_analisis("h1", "da"), _analisis("h1", "da")], "x.pdf": [_analisis(None, "dx")]},
                {"da": [1.0], "dx": [1.0]})
    ref, ctrl = _conjuntos(tmp_path, ["a.pdf"], ["x.pdf"])

    reporte = rf.medir(ref, ctrl, rf.Etiquetas({}, []), umbrales=[0.85], herramientas=fake.herramientas(),
                       segunda_con_cache=True)

    assert fake.analisis == [("a.pdf", ref / "cache_modelo"), ("a.pdf", ref / "cache_modelo"),
                             ("x.pdf", ctrl / "cache_modelo")]
    assert reporte["costo"]["pasada2"]["cache"]["dirs"] == [str(ref / "cache_modelo"), str(ctrl / "cache_modelo")]


def test_etiquetas_de_familia_y_avisos(tmp_path):
    fake = Fake({"a.pdf": [_analisis("h1", "da"), _analisis("h1", "da")], "x.pdf": [_analisis(None, "dx")]},
                {"da": [1.0], "dx": [1.0]})
    etiquetas = _etiquetas(**{"a.pdf": ("control", "F3"), "falta.pdf": ("referencia", "F1")})

    reporte = _medir(tmp_path, fake, ["a.pdf"], ["x.pdf"], etiquetas)

    assert _doc(reporte, "a.pdf")["familia"] == "F3"
    assert _doc(reporte, "x.pdf")["familia"] is None
    assert reporte["avisos_etiquetas"] == {"sin_etiqueta": ["x.pdf"], "sin_documento": ["falta.pdf"],
                                           "conjunto_distinto": ["a.pdf"]}


def test_registro_suma_tokens_por_pasada_tipo_y_modelo():
    registro = rf.Registro()
    uso = SimpleNamespace(prompt_token_count=100, candidates_token_count=20, thoughts_token_count=5,
                          total_token_count=125)
    registro.contexto = {"pasada": 1, "documento": "a.pdf"}
    registro.anotar("analisis", "gemini-x", respuesta=SimpleNamespace(usage_metadata=uso))
    registro.anotar("analisis", "gemini-x", respuesta=SimpleNamespace(usage_metadata=uso))
    registro.anotar("analisis", "gemini-y", error=RuntimeError("503"))
    registro.contexto = {"pasada": 2, "documento": "a.pdf"}
    registro.anotar("embedding", "gemini-embedding-2", respuesta=SimpleNamespace(
        metadata=SimpleNamespace(billable_character_count=40),
        embeddings=[SimpleNamespace(values=[0.1], statistics=SimpleNamespace(token_count=9))]))

    resumen = registro.resumen()

    assert resumen["pasada1"]["analisis"]["gemini-x"] == {
        "llamadas": 2, "errores": 0, "sin_uso": 0, "prompt_token_count": 200, "candidates_token_count": 40,
        "thoughts_token_count": 10, "total_token_count": 250, "billable_character_count": 0, "token_count": 0,
        "caracteres": 0}
    assert resumen["pasada1"]["analisis"]["gemini-y"]["errores"] == 1
    assert resumen["pasada1"]["analisis"]["gemini-y"]["sin_uso"] == 1
    assert resumen["pasada2"]["embedding"]["gemini-embedding-2"]["billable_character_count"] == 40
    assert resumen["pasada2"]["embedding"]["gemini-embedding-2"]["token_count"] == 9
    assert resumen["total"]["analisis"]["gemini-x"]["llamadas"] == 2
    assert registro.llamadas[0] == {"pasada": 1, "documento": "a.pdf", "tipo": "analisis", "modelo": "gemini-x",
                                    "error": None, "prompt_token_count": 100, "candidates_token_count": 20,
                                    "thoughts_token_count": 5, "total_token_count": 125}


# ---------------------------------------------------------------------------
# Real wiring: the cache and the recorder around the analysis client (fake genai client)
# ---------------------------------------------------------------------------


class _ClienteFalso:
    def __init__(self):
        self.llamadas: list[dict] = []
        self.models = self

    def generate_content(self, **kwargs):
        self.llamadas.append(kwargs)
        return SimpleNamespace(
            text='{"ok": true}', candidates=[SimpleNamespace(finish_reason="FinishReason.STOP")],
            usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=2,
                                           thoughts_token_count=1, total_token_count=13))

    def embed_content(self, **kwargs):
        self.llamadas.append(kwargs)
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.5] * 3, statistics=None)], metadata=None)


def test_entorno_real_con_cache_registra_solo_las_llamadas_al_modelo(monkeypatch, tmp_path):
    from services.extraccion.comparativas_agente import analizador

    interno = _ClienteFalso()
    produccion = lambda: interno  # noqa: E731
    monkeypatch.setattr(analizador, "get_next_client", produccion)
    registro = rf.Registro()

    with rf.entorno_modelo(tmp_path / "cache", registro) as cache:
        assert analizador._llamar_gemini("analisis") == '{"ok": true}'
        assert analizador._llamar_gemini("analisis") == '{"ok": true}'
        assert cache.contadores() == (1, 1)
    with rf.entorno_modelo(None, registro) as sin_cache:
        assert sin_cache is None
        analizador._llamar_gemini("analisis")

    assert len(interno.llamadas) == 2   # one miss with the cache, one without it
    assert [(ll["tipo"], ll["modelo"], ll["prompt_token_count"]) for ll in registro.llamadas] == [
        ("analisis", analizador.MODELO_PRINCIPAL, 10), ("analisis", analizador.MODELO_PRINCIPAL, 10)]
    assert analizador.get_next_client is produccion


def test_cliente_registrado_anota_embeddings():
    interno = _ClienteFalso()
    registro = rf.Registro()
    cliente = rf.ClienteRegistrado(interno, registro)

    cliente.models.embed_content(model="gemini-embedding-2", contents="t")

    assert registro.llamadas[0]["tipo"] == "embedding"
    assert registro.llamadas[0]["modelo"] == "gemini-embedding-2"
    assert registro.llamadas[0]["caracteres"] == 1
    assert registro.resumen()["total"]["embedding"]["gemini-embedding-2"]["sin_uso"] == 1


# ---------------------------------------------------------------------------
# Labels file and command line
# ---------------------------------------------------------------------------


def test_archivo_de_familias_del_repositorio():
    etiquetas = rf.cargar_etiquetas(RAIZ / "odd" / "mediciones" / "familias-comparativas.json")

    docs = etiquetas.documentos
    assert len(docs) == 39
    assert sum(1 for d in docs.values() if d["conjunto"] == "referencia") == 26
    por_familia: dict = {}
    for nombre, d in docs.items():
        if d["familia"] is not None:
            por_familia.setdefault(d["familia"], []).append(nombre)
    assert {f: len(n) for f, n in por_familia.items()} == {
        "F1": 3, "F2": 2, "F3": 2, "F4": 2, "F5": 2, "F6": 2, "F7": 2, "F8": 2, "F9": 3, "F10": 2}
    assert sorted(por_familia["F7"]) == ["F-LPR-034-26 Adjudicacion.pdf", "F-LPR-037-26 Adjudicacion.pdf"]
    assert etiquetas.equivalentes == [["F5", "F10"]]


@pytest.mark.parametrize("contenido", ['{"documentos": []}', "no json",
                                       '{"documentos": {"a.pdf": {"conjunto": "otro", "familia": null}}}',
                                       '{"documentos": {"a.pdf": {"conjunto": "control", "familia": 3}}}'])
def test_etiquetas_mal_formadas(tmp_path, contenido):
    ruta = tmp_path / "f.json"
    ruta.write_text(contenido, encoding="utf-8")

    with pytest.raises(rf.EtiquetasError):
        rf.cargar_etiquetas(ruta)


def test_umbrales_por_defecto():
    assert rf.UMBRALES[0] == 0.5
    assert rf.UMBRALES[-1] == 0.99
    assert len(rf.UMBRALES) == 50
    assert 0.85 in rf.UMBRALES


def test_main_escribe_el_reporte_y_el_resumen(tmp_path, monkeypatch, capsys):
    fake = Fake({"a.pdf": [_analisis("h1", "da"), _analisis("h1", "da")], "x.pdf": [_analisis("h1", "dx")]},
                {"da": [1.0], "dx": [1.0]})
    ref, ctrl = _conjuntos(tmp_path, ["a.pdf"], ["x.pdf"])
    etiquetas = tmp_path / "f.json"
    etiquetas.write_text(json.dumps({"documentos": {"a.pdf": {"conjunto": "referencia", "familia": "F1"},
                                                    "x.pdf": {"conjunto": "control", "familia": "F1"}}}),
                         encoding="utf-8")
    monkeypatch.setattr(rf, "HERRAMIENTAS", fake.herramientas())
    salida = tmp_path / "out" / "r.json"

    codigo = rf.main(["--referencia", str(ref), "--control", str(ctrl), "--etiquetas", str(etiquetas),
                      "--salida", str(salida), "--umbrales", "0.8,0.9"])

    assert codigo == 0
    reporte = json.loads(salida.read_text(encoding="utf-8"))
    assert reporte["umbrales"] == [0.8, 0.9]
    assert _doc(reporte, "x.pdf")["huella_hit"]["clase"] == "correcto"
    out = capsys.readouterr().out
    assert "Huella" in out
    assert str(salida) in out


# ---------------------------------------------------------------------------
# --texto: describir_perfil (default) or the document's own text (odd comparativas-3-7b-texto-similitud T1)
# ---------------------------------------------------------------------------


def test_por_defecto_se_embebe_la_descripcion_del_perfil(tmp_path):
    fake = Fake({"a.pdf": [_analisis("h1", "da"), _analisis("h1", "da")], "x.pdf": [_analisis(None, "dx")]},
                {"da": [1.0], "dx": [1.0]}, textos={"a.pdf": ["ta", "ta"], "x.pdf": ["tx"]})

    reporte = _medir(tmp_path, fake, ["a.pdf"], ["x.pdf"])

    assert reporte["texto"] == "perfil"
    assert fake.embebidos == ["da", "da", "dx"]
    assert fake.textos_pedidos == []
    assert _doc(reporte, "a.pdf")["pasada1"]["descripcion"] == "da"


def test_texto_documento_embebe_el_texto_del_documento(tmp_path):
    fake = Fake({"a.pdf": [_analisis("h1", "da"), _analisis("h1", "da")], "x.pdf": [_analisis(None, "dx")]},
                {"ta": [1.0, 0.0], "tx": [0.6, 0.8]}, textos={"a.pdf": ["ta", "ta"], "x.pdf": ["tx"]})
    etiquetas = _etiquetas(**{"a.pdf": ("referencia", "F1"), "x.pdf": ("control", "F1")})

    reporte = _medir(tmp_path, fake, ["a.pdf"], ["x.pdf"], etiquetas, texto="documento")

    assert reporte["texto"] == "documento"
    assert fake.embebidos == ["ta", "ta", "tx"]
    assert fake.descripciones_pedidas == 0
    # The text is built from the analysis's profile and the document's fragments.
    assert [(p.descripcion, f) for p, f in fake.textos_pedidos] == [("da", ["a.pdf"]), ("da", ["a.pdf"]),
                                                                    ("dx", ["x.pdf"])]
    a, x = _doc(reporte, "a.pdf"), _doc(reporte, "x.pdf")
    assert a["pasada1"]["descripcion"] == "ta" and a["pasada1"]["guardado"] is True
    assert x["pasada2"]["descripcion"] == "tx"
    assert x["similitud"]["similitud"] == pytest.approx(0.6)
    assert x["similitud"]["clase"] == "correcto"
    assert reporte["totales"]["sin_texto"] == {"pasada1": 0, "pasada2": 0}


def test_un_documento_sin_texto_no_se_guarda_ni_se_embebe(tmp_path):
    fake = Fake({"a.pdf": [_analisis("h1", "da"), _analisis("h1", "da")],
                 "b.pdf": [_analisis("h2", "db"), _analisis("h2", "db")], "x.pdf": [_analisis(None, "dx")]},
                {"ta": [1.0]}, textos={"a.pdf": ["ta", "ta"], "b.pdf": [None, None], "x.pdf": [None]})

    reporte = _medir(tmp_path, fake, ["a.pdf", "b.pdf"], ["x.pdf"], texto="documento")

    b, x = _doc(reporte, "b.pdf"), _doc(reporte, "x.pdf")
    assert [g["documento"] for g in reporte["guardados"]] == ["a.pdf"]
    assert fake.embebidos == ["ta", "ta"]
    assert b["pasada1"] | {"cache_hits": None, "cache_misses": None} == {
        "huella": "h2", "descripcion": None, "guardado": False, "sin_texto": True, "error_analisis": None,
        "error_embedding": None, "cache_hits": None, "cache_misses": None}
    assert x["pasada2"]["sin_texto"] is True
    assert x["similitud"] is None and x["similitud_sin_propio"] is None
    assert _doc(reporte, "a.pdf")["pasada1"]["sin_texto"] is False
    assert reporte["totales"]["sin_texto"] == {"pasada1": 1, "pasada2": 2}
    assert reporte["totales"]["con_error"] == 0


def test_herramienta_real_del_texto_es_texto_de_similitud():
    from services.extraccion.comparativas_agente import analizador
    from services.extraccion.comparativas_agente.modelos import PerfilEstructura
    from services.extraccion.parsers import Fragmento

    perfil = PerfilEstructura(
        layout="proveedores_en_filas", patron_renglon=r"^\d+$", columnas={}, ubicacion_marca="",
        ubicacion_proveedor="", proveedores=["MACROPHARMA S.A."], no_cotiza=[], encabezados_repetidos=False,
        tablas_partidas_entre_paginas=False, numeracion_reinicia_por_seccion=False, confianza=0.9)
    fragmentos = [Fragmento(paginas=(1, 1), hoja=None, texto="Hospital Central 2026 MACROPHARMA S.A.")]

    texto = rf.HERRAMIENTAS.texto_documento(perfil, fragmentos)

    assert texto == analizador.texto_de_similitud(perfil, fragmentos) == "hospital central"


def test_main_texto_documento_imprime_el_texto_recortado(tmp_path, monkeypatch, capsys):
    largo = "comparativa de precios " * 20
    fake = Fake({"a.pdf": [_analisis("h1", "da"), _analisis("h1", "da")], "x.pdf": [_analisis(None, "dx")]},
                {largo.strip(): [1.0]}, textos={"a.pdf": [largo.strip()] * 2, "x.pdf": [None]})
    ref, ctrl = _conjuntos(tmp_path, ["a.pdf"], ["x.pdf"])
    etiquetas = tmp_path / "f.json"
    etiquetas.write_text(json.dumps({"documentos": {}}), encoding="utf-8")
    monkeypatch.setattr(rf, "HERRAMIENTAS", fake.herramientas())
    salida = tmp_path / "out" / "r.json"

    codigo = rf.main(["--referencia", str(ref), "--control", str(ctrl), "--etiquetas", str(etiquetas),
                      "--salida", str(salida), "--umbrales", "0.8", "--texto", "documento"])

    assert codigo == 0
    reporte = json.loads(salida.read_text(encoding="utf-8"))
    assert reporte["texto"] == "documento"
    assert _doc(reporte, "a.pdf")["pasada2"]["descripcion"] == largo.strip()   # whole in the report
    out = capsys.readouterr().out
    assert "Texto embebido: documento (texto_de_similitud); sin texto: pasada 1 0, pasada 2 1" in out
    assert f"  a.pdf: {largo.strip()[:100]}..." in out
    assert largo.strip() not in out
    assert "  x.pdf: (sin texto)" in out


def test_main_texto_perfil_no_imprime_textos(tmp_path, monkeypatch, capsys):
    fake = Fake({"a.pdf": [_analisis("h1", "da"), _analisis("h1", "da")]}, {"da": [1.0]})
    ref, ctrl = _conjuntos(tmp_path, ["a.pdf"])
    etiquetas = tmp_path / "f.json"
    etiquetas.write_text(json.dumps({"documentos": {}}), encoding="utf-8")
    monkeypatch.setattr(rf, "HERRAMIENTAS", fake.herramientas())

    assert rf.main(["--referencia", str(ref), "--control", str(ctrl), "--etiquetas", str(etiquetas),
                    "--salida", str(tmp_path / "r.json"), "--umbrales", "0.8"]) == 0

    out = capsys.readouterr().out
    assert "Texto embebido" not in out
    assert json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))["texto"] == "perfil"


def test_main_texto_invalido(tmp_path):
    with pytest.raises(SystemExit) as exc:
        rf.main(["--referencia", str(tmp_path), "--control", str(tmp_path), "--texto", "otro"])
    assert exc.value.code == 2


@pytest.mark.parametrize("umbrales", ["0.8,x", "1.5", ""])
def test_main_umbrales_invalidos(tmp_path, umbrales):
    with pytest.raises(SystemExit) as exc:
        rf.main(["--referencia", str(tmp_path), "--control", str(tmp_path), "--umbrales", umbrales])
    assert exc.value.code == 2


def test_main_sin_carpeta_de_referencia(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(rf.ENV_VAR, raising=False)

    with pytest.raises(SystemExit) as exc:
        rf.main(["--control", str(tmp_path)])

    assert exc.value.code == 2
    assert rf.ENV_VAR in capsys.readouterr().err
