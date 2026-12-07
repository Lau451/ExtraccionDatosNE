"""Shifted columns in PDF tables rebuilt by bands (odd/tasks/comparativas-2-2f-columnas-corridas-pdf.md, T4, S9).

A table the parser rebuilt by row bands (parsers._tabla_por_bandas, PEDIDO 1924) holds in each provider's
price cell the price followed by brand, lab and certificate ("1.040,7300 GENOZYM LAB: ..."). Only in those
tables the column map reads the cell's leading price; every other table keeps the whole-cell reading.
The parser names the rebuilt tables by their header row (Fragmento.encabezados_por_bandas) and the blocks
carry them (Bloque.encabezados_por_bandas) outside the text the model gets.

Blocks and results are built directly: no files, no Gemini.
"""

from services.extraccion.comparativas_agente.bloques import cortar_en_bloques
from services.extraccion.comparativas_agente.correccion_columnas import corregir_columnas
from services.extraccion.comparativas_agente.modelos import Bloque, ResultadoBloque
from services.extraccion.comparativas_agente.validadores import columnas_corridas
from services.extraccion.parsers import Fragmento
from tests.extraccion_agente.test_columnas_corridas import _o, _perfil

PROVEEDORES = ["DROGUERIA ALFA S.A.", "DROGUERIA BETA SRL"]
ENCABEZADO = "| Item | Cant. | Artículo | DROGUERIA ALFA S.A. |  | DROGUERIA BETA SRL |  |"
FILAS = (
    "| 1 | 60 | CLOMIFENO 50 mg | 60 | 1.040,7300 GENOZYM LAB: SIEGFRIED CERT: 32328 | 60 | 998,0000 LAB: ELEA |\n"
    "| 2 | 1680 | DESOGESTREL 75 mcg |  |  | 1680 | 398,7900 SOFIA LAB: BIOTENK |"
)
TEXTO = f"{ENCABEZADO}\n| --- | --- | --- | --- | --- | --- | --- |\n{FILAS}"


def _bloque(encabezados: list[str] | None = None) -> Bloque:
    extra = {} if encabezados is None else {"encabezados_por_bandas": encabezados}
    return Bloque(indice=0, paginas=(1, 1), texto=TEXTO, contexto="", proveedores=PROVEEDORES,
                  renglones=["1", "2"], **extra)


def _leido(*ofertas) -> ResultadoBloque:
    return ResultadoBloque(bloque=0, renglones=["1", "2"], ofertas=list(ofertas))


def _corridas(bloque: Bloque, leido: ResultadoBloque) -> list[tuple[str, str, str, str | None]]:
    return [(c.renglon, c.oferta.proveedor, c.oferta.precio, c.destino)
            for c in columnas_corridas(bloque, leido, _perfil(PROVEEDORES))]


def _ofertas(resultado: ResultadoBloque) -> list[tuple[str, str, str]]:
    return [(o.renglon, o.proveedor, o.precio) for o in resultado.ofertas]


def _corrido() -> ResultadoBloque:
    """r1 ALFA and BETA swapped, r2 BETA's price read under ALFA."""
    return _leido(_o("1", "DROGUERIA ALFA S.A.", "998.00"), _o("1", "DROGUERIA BETA SRL", "1040.73"),
                  _o("2", "DROGUERIA ALFA S.A.", "398.79"))


def test_tabla_reconstruida_lee_el_precio_inicial_de_cada_celda():
    bloque, leido = _bloque([ENCABEZADO]), _corrido()

    assert _corridas(bloque, leido) == [
        ("1", "DROGUERIA ALFA S.A.", "998.00", "DROGUERIA BETA SRL"),
        ("1", "DROGUERIA BETA SRL", "1040.73", "DROGUERIA ALFA S.A."),
        ("2", "DROGUERIA ALFA S.A.", "398.79", "DROGUERIA BETA SRL"),
    ]
    correccion = corregir_columnas(bloque, leido, _perfil(PROVEEDORES))
    assert _ofertas(correccion.resultado) == [
        ("1", "DROGUERIA BETA SRL", "998.00"), ("1", "DROGUERIA ALFA S.A.", "1040.73"),
        ("2", "DROGUERIA BETA SRL", "398.79"),
    ]
    assert [(p.tipo, p.severidad) for p in correccion.problemas] == [("columna_corrida", "advertencia")] * 3
    # each offer at its own cell's leading price is not flagged
    assert columnas_corridas(bloque, correccion.resultado, _perfil(PROVEEDORES)) == []


def test_fuera_de_las_tablas_reconstruidas_la_celda_se_lee_entera_como_antes():
    leido = _corrido()
    sin_destino = [
        ("1", "DROGUERIA ALFA S.A.", "998.00", None),
        ("1", "DROGUERIA BETA SRL", "1040.73", None),
        ("2", "DROGUERIA ALFA S.A.", "398.79", None),
    ]

    # no rebuilt table, or a rebuilt table with another header: "1.040,7300 GENOZYM ..." is no price
    for bloque in (_bloque(), _bloque(["| Item | Cant. | Artículo | OTRA |  |"])):
        assert _corridas(bloque, leido) == sin_destino
        correccion = corregir_columnas(bloque, leido, _perfil(PROVEEDORES))
        assert correccion.resultado.ofertas == leido.ofertas
        assert [p.severidad for p in correccion.problemas] == ["advertencia"] * 3


def test_la_oferta_propia_del_destino_en_su_precio_inicial_no_bloquea_el_movimiento():
    # BETA also read its own 998.00: ALFA's copy moves to BETA and one offer stays
    leido = _leido(_o("1", "DROGUERIA ALFA S.A.", "998.00"), _o("1", "DROGUERIA BETA SRL", "998.00"))

    correccion = corregir_columnas(_bloque([ENCABEZADO]), leido, _perfil(PROVEEDORES))

    assert _ofertas(correccion.resultado) == [("1", "DROGUERIA BETA SRL", "998.00")]
    assert correccion.problemas[0].detalle.endswith("que ya tenía ese precio: queda una sola oferta")


def test_los_bloques_llevan_los_encabezados_reconstruidos_fuera_del_texto():
    fragmentos = [
        Fragmento(paginas=(1, 1), hoja=None, texto=TEXTO, encabezados_por_bandas=(ENCABEZADO,)),
        Fragmento(paginas=(2, 2), hoja=None, texto=TEXTO.replace("| 1 |", "| 3 |").replace("| 2 |", "| 4 |"),
                  encabezados_por_bandas=(ENCABEZADO,)),
    ]
    sin_bandas = [Fragmento(paginas=f.paginas, hoja=None, texto=f.texto) for f in fragmentos]

    con = cortar_en_bloques(fragmentos, _perfil(PROVEEDORES), max_ofertas_por_bloque=4)
    sin = cortar_en_bloques(sin_bandas, _perfil(PROVEEDORES), max_ofertas_por_bloque=4)

    assert len(con) >= 2
    assert all(b.encabezados_por_bandas == [ENCABEZADO] for b in con)
    assert all(b.encabezados_por_bandas == [] for b in sin)
    # the text the model gets does not change
    assert [(b.texto, b.contexto) for b in con] == [(b.texto, b.contexto) for b in sin]
