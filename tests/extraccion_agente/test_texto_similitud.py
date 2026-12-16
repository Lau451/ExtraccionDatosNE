"""Similarity text of a document (odd comparativas-3-7b-texto-similitud T1, S1, S4).

texto_de_similitud: the opening of the first fragment (issuer and system text, before the first table data row)
plus the huella's header titles, normalized like the huella, digits out, the profile's provider names out, bounded.
The fragments copy the openings quoted in odd/mediciones/huella-comparativas-3-6.md section 3 (F1, F6, F10).
No model is called.
"""

import services.extraccion.comparativas_agente.analizador as an
from services.extraccion.comparativas_agente.modelos import PerfilEstructura
from services.extraccion.parsers import Fragmento


def _paginas(*textos: str) -> list[Fragmento]:
    return [Fragmento(paginas=(i, i), hoja=None, texto=t) for i, t in enumerate(textos, start=1)]


def _perfil(proveedores=(), layout="proveedores_en_filas") -> PerfilEstructura:
    return PerfilEstructura(
        layout=layout, patron_renglon=r"^\d+$", columnas={}, ubicacion_marca="", ubicacion_proveedor="",
        proveedores=list(proveedores), no_cotiza=[], encabezados_repetidos=False,
        tablas_partidas_entre_paginas=False, numeracion_reinicia_por_seccion=False, confianza=0.9,
    )


# F1: "Comparativa de Precios correspondiente al Expediente ... Tipo de Compra ... Nro. Gestión ... Apertura",
# then 'Proveedor | Item | Cant | Descripción | PU | Importe', one row per offer.
F1 = """Comparativa de Precios correspondiente al Expediente {expediente}
Tipo de Compra: Licitación Privada   Nro. Gestión: {gestion}   Apertura: {fecha}

| Proveedor | Item | Cant | Descripción | PU | Importe |
|---|---|---|---|---|---|
| {prov1} | 1 | 100 | {producto} 400 mg | 12,50 | 1250,00 |
| {prov2} | 2 | 50 | Paracetamol 500 mg | 8,00 | 400,00 |
"""

# F10: "COTIZACION Nº ../458-.. / FECHA / HORA DE APERTURA / OFERENTE Nº n", providers in the header row.
F10 = """COTIZACION Nº {numero}/458-011
FECHA: {fecha}   HORA DE APERTURA: 10:00

| Renglón | Cantidad | Descripción | OFERENTE Nº 1 {prov1} | OFERENTE Nº 2 {prov2} |
|---|---|---|---|---|
| 1 | 100 | Ibuprofeno 400 mg | 12,50 | 13,00 |
| 2 | 30 | Amoxicilina 500 mg | 22,00 | 21,40 |
"""

# F6: a PDF read as plain text, the header in one line, then data lines.
F6 = """MINISTERIO DE SALUD DE E.R. PARANA
HOSPITAL CENTRAL "SAN MARTIN"
LICITACION PRIVADA Nº {numero}/2026  Apertura {fecha}
Renglón Descripción Item Cantidad Nº Prov. Nº Alternat. Proveedor Descripción P.U. Total
1 {producto} 400 MG 1 100 12 1 {prov1} {producto} 12,50 1250,00
2 PARACETAMOL 500 MG 1 50 15 1 {prov2} PARACETAMOL 8,00 400,00
"""


def _f1(expediente="1234/2026", gestion="567", fecha="12/05/2026", prov1="DROGUERIA DEL SUD S.A.",
        prov2="MACROPHARMA S.A.", producto="Ibuprofeno"):
    return _paginas(F1.format(expediente=expediente, gestion=gestion, fecha=fecha, prov1=prov1, prov2=prov2,
                              producto=producto))


def _f10(numero="93", fecha="10/03/2026", prov1="DROGUERIA DEL SUD S.A.", prov2="MACROPHARMA S.A."):
    return _paginas(F10.format(numero=numero, fecha=fecha, prov1=prov1, prov2=prov2))


def _f6(numero="461", fecha="02/04/2026", prov1="BIOMED SA", prov2="MERALD SRL", producto="IBUPROFENO"):
    return _paginas(F6.format(numero=numero, fecha=fecha, prov1=prov1, prov2=prov2, producto=producto))


def test_conserva_el_texto_del_emisor_y_del_sistema():
    texto = an.texto_de_similitud(_perfil(), _f1())

    assert texto.startswith("comparativa de precios correspondiente al expediente")
    assert "tipo de compra" in texto
    assert "licitacion privada" in texto      # lowercase, accents out like the huella
    assert "gestion" in texto and "apertura" in texto
    assert "proveedor item cant descripcion pu importe" in texto   # the header row, pipes out


def test_sin_digitos_ni_marcas_de_tabla():
    texto = an.texto_de_similitud(_perfil(), _f1())

    assert not any(c.isdigit() for c in texto)
    assert "|" not in texto and "---" not in texto
    assert texto == " ".join(texto.split())   # whitespace collapsed


def test_quita_los_nombres_de_los_proveedores_del_perfil():
    proveedores = ["DROGUERIA DEL SUD S.A.", "MACROPHARMA S.A."]

    texto = an.texto_de_similitud(_perfil(proveedores, "proveedores_en_columnas"), _f10())
    sin_quitar = an.texto_de_similitud(_perfil(), _f10())

    palabras = texto.split()
    assert "sud" not in palabras and "macropharma" not in palabras and "drogueria" not in palabras
    assert "oferente" in palabras and "cotizacion" in palabras
    # Without the profile's providers the names stay: the profile is what tells them apart.
    assert "macropharma" in sin_quitar.split()


def test_no_incluye_las_filas_de_datos():
    tabla = an.texto_de_similitud(_perfil(), _f10())
    texto_plano = an.texto_de_similitud(_perfil(), _f6())

    assert "ibuprofeno" not in tabla and "amoxicilina" not in tabla
    assert "ibuprofeno" not in texto_plano and "paracetamol" not in texto_plano
    assert "hospital central san martin" in texto_plano
    assert "renglon descripcion item cantidad" in texto_plano


def test_largo_acotado():
    largo = _paginas(" ".join(f"Organismo emisor {i} del sistema de compras" for i in range(800)))

    texto = an.texto_de_similitud(_perfil(), largo)

    assert 0 < len(texto) <= an.MAX_TEXTO_SIMILITUD
    assert an.MAX_TEXTO_SIMILITUD == 1_200
    assert not texto.endswith(" ")
    assert set(texto.split()) <= {"organismo", "emisor", "del", "sistema", "de", "compras"}   # cut at a word


def test_documento_vacio_es_none():
    assert an.texto_de_similitud(_perfil(), []) is None
    assert an.texto_de_similitud(_perfil(), _paginas("")) is None
    assert an.texto_de_similitud(_perfil(), _paginas("123 456\n| 1 | 2 |\n|---|---|\n| 3 | 4 |")) is None


def test_mismo_documento_mismo_texto():
    perfil = _perfil(["DROGUERIA DEL SUD S.A."])

    assert an.texto_de_similitud(perfil, _f1()) == an.texto_de_similitud(perfil, _f1())
    assert an.texto_de_similitud(perfil, _f1()) == an.texto_de_similitud(_perfil(["DROGUERIA DEL SUD S.A."]), _f1())


def test_dos_documentos_de_una_plantilla_dan_el_mismo_texto():
    f1_a = an.texto_de_similitud(_perfil(["DROGUERIA DEL SUD S.A.", "MACROPHARMA S.A."]), _f1())
    f1_b = an.texto_de_similitud(
        _perfil(["Drog. del Litoral SA", "BIOMED SA"]),
        _f1(expediente="88/2025", gestion="9012", fecha="01/12/2025", prov1="Drog. del Litoral SA",
            prov2="BIOMED SA", producto="Amoxicilina"))
    f10_a = an.texto_de_similitud(_perfil(["DROGUERIA DEL SUD S.A.", "MACROPHARMA S.A."]), _f10())
    f10_b = an.texto_de_similitud(_perfil(["FARMACIA CENTRAL SRL", "BIOMED SA"]),
                                  _f10(numero="168", fecha="22/07/2026", prov1="FARMACIA CENTRAL SRL",
                                       prov2="BIOMED SA"))
    f6_a = an.texto_de_similitud(_perfil(["BIOMED SA", "MERALD SRL"]), _f6())
    f6_b = an.texto_de_similitud(_perfil(["ROFINA SAIC", "PHARMOS SA"]),
                                 _f6(numero="1058", fecha="15/09/2026", prov1="ROFINA SAIC", prov2="PHARMOS SA",
                                     producto="AMOXICILINA"))

    assert f1_a == f1_b
    assert f10_a == f10_b
    assert f6_a == f6_b
    assert len({f1_a, f10_a, f6_a}) == 3   # three templates, three texts
