"""Task 3.9b T3 (odd/tasks/comparativas-3-9b-aviso-formatos.md, S2, S3): grouping the rows of
v_formatos_sin_clasificar into patterns. Pure functions, no database.

Two sessions are one pattern when they share the huella or a non-null clave_ejes, and the grouping is transitive
("une los avisos"); a pattern counts from MINIMO_SESIONES sessions."""

from datetime import UTC, datetime

from services.presupuestacion.notificaciones.formatos_sin_clasificar import (
    MINIMO_SESIONES,
    VENTANA,
    Patron,
    agrupar_patrones,
    clave_canonica,
)

CLAVE = {"layout": "proveedores_en_columnas", "marca_en": "columna_propia", "hojas": "una"}


def _fila(sesion: str, *, huella=None, clave=None, dia: int = 1) -> dict:
    return {
        "session_id": sesion,
        "created_at": f"2026-12-{dia:02d}T10:00:00+00:00",
        "huella": huella,
        "clave_ejes": clave,
    }


def test_la_regla_inicial_es_3_documentos_en_90_dias():
    # S2: "3 documentos del mismo patrón con algún eje en `otro` en 90 días".
    assert MINIMO_SESIONES == 3
    assert VENTANA.days == 90


def test_la_clave_canonica_no_depende_del_orden_de_los_ejes():
    invertida = dict(reversed(list(CLAVE.items())))

    assert clave_canonica(CLAVE) == clave_canonica(invertida)
    assert clave_canonica(CLAVE) == '{"hojas":"una","layout":"proveedores_en_columnas","marca_en":"columna_propia"}'
    assert clave_canonica(None) is None
    assert clave_canonica({}) is None


def test_tres_sesiones_con_la_misma_huella_son_un_patron():
    filas = [_fila("s3", huella="h1", dia=3), _fila("s1", huella="h1", dia=1), _fila("s2", huella="h1", dia=2)]

    assert agrupar_patrones(filas) == [
        Patron(
            sesiones=("s1", "s2", "s3"),
            huellas=("h1",),
            claves_ejes=(),
            primera_sesion_at=datetime(2026, 12, 1, 10, tzinfo=UTC),
            ultima_sesion_at=datetime(2026, 12, 3, 10, tzinfo=UTC),
        )
    ]


def test_dos_sesiones_no_alcanzan():
    assert agrupar_patrones([_fila("s1", huella="h1"), _fila("s2", huella="h1")]) == []


def test_la_misma_clave_de_ejes_agrupa_huellas_distintas():
    filas = [_fila(f"s{i}", huella=f"h{i}", clave=CLAVE) for i in range(3)]

    [patron] = agrupar_patrones(filas)

    assert patron.sesiones == ("s0", "s1", "s2")
    assert patron.huellas == ("h0", "h1", "h2")
    assert patron.claves_ejes == (clave_canonica(CLAVE),)


def test_huella_y_clave_se_unen_transitivamente():
    # S3: "agrupa por una y por otra y une los avisos": s1-s2 share h1, s2-s3 share the clave.
    otra_clave = {"layout": "mixto"}
    filas = [
        _fila("s1", huella="h1", clave=otra_clave),
        _fila("s2", huella="h1", clave=CLAVE),
        _fila("s3", huella="h2", clave=CLAVE),
    ]

    [patron] = agrupar_patrones(filas)

    assert patron.sesiones == ("s1", "s2", "s3")
    assert patron.huellas == ("h1", "h2")
    assert patron.claves_ejes == tuple(sorted([clave_canonica(otra_clave), clave_canonica(CLAVE)]))


def test_sin_huella_ni_clave_una_sesion_no_se_une_a_nadie():
    # 0056: a NULL clave_ejes groups by huella only; with no huella either, the session stands alone.
    filas = [_fila("s1"), _fila("s2"), _fila("s3"), _fila("s4", huella="h1", clave=None)]

    assert agrupar_patrones(filas) == []


def test_patrones_separados_y_ordenados_por_su_primera_sesion():
    filas = [_fila(f"b{i}", huella="hb", dia=5 + i) for i in range(3)]
    filas += [_fila(f"a{i}", huella="ha", dia=1 + i) for i in range(4)]
    filas += [_fila("suelta", huella="hc")]

    patrones = agrupar_patrones(filas)

    assert [p.huellas for p in patrones] == [("ha",), ("hb",)]
    assert [len(p.sesiones) for p in patrones] == [4, 3]


def test_una_sesion_repetida_cuenta_una_vez():
    filas = [_fila("s1", huella="h1"), _fila("s1", huella="h1"), _fila("s2", huella="h1")]

    assert agrupar_patrones(filas) == []
    assert agrupar_patrones(filas, minimo=2)[0].sesiones == ("s1", "s2")
