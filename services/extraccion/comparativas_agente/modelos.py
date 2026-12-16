"""Data models shared by the agent's steps (design.md sections 3.1 to 3.8)."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

# Design 3.8: a block with problems is reprocessed at most twice; ronda 0 is the first pass.
MAX_RONDAS_REPROCESO = 2

Layout = Literal["proveedores_en_columnas", "proveedores_en_filas", "bloque_por_proveedor", "mixto"]

# Closed axis of design 3.2 (DEC-9) plus presupuestos_sueltos (odd comparativas-presupuestos-sueltos S2):
# loose quotations, one per provider, instead of a comparative table. A presupuestos_sueltos PDF or image is
# read from its page images (lector_vision, T2); every other class takes the block path.
ClaseDocumento = Literal["comparativa", "acta_adjudicacion", "listado_pedido", "presupuestos_sueltos", "otro"]

# Closed axes of design 3.2 (DEC-9, task 3.0): where the brand is written and how many sheets carry a
# comparativa. Trace only, no step branches on them; ubicacion_marca stays a free description. hojas has
# no otro: a PDF or an image, with no sheets, is una.
MarcaEn = Literal["columna_propia", "celda_del_precio", "fila_aparte", "no_informada", "otro"]
Hojas = Literal["una", "varias_una_valida", "varias_validas"]

# One type per validator of design 3.6, plus the extractor's unextracted block (3.5) and the shifted
# column validator of task 2.2d (columna_corrida, not wired into the orchestrator), plus the agent's
# desestimada correction of task 2.2e (desestimada_sin_nota, a warning).
TipoProblema = Literal[
    "bloque_sin_extraer",
    "cobertura",
    "duplicado",
    "esquema",
    "anclaje",
    "proveedor_fuera_de_lista",
    "escala_precio",
    "desplazamiento",
    "columna_corrida",
    "desestimada_sin_nota",
]

# Why the post-process left a valid offer out (spec "criterios de oferta válida", design 3.7).
MotivoExclusion = Literal["alt", "desestimada", "vencimiento", "duplicada"]


class PerfilEstructura(BaseModel):
    """How one document is laid out, from the structure analyzer (design 3.2)."""

    layout: Layout
    patron_renglon: str               # regex or description: "^\d+$", "^R\d+", "Renglón N"
    columnas: dict[str, str]          # role -> how to recognize it
    ubicacion_marca: str
    ubicacion_proveedor: str
    proveedores: list[str]            # global list, names as written
    no_cotiza: list[str]              # texts meaning "does not quote"
    encabezados_repetidos: bool
    tablas_partidas_entre_paginas: bool
    numeracion_reinicia_por_seccion: bool
    ambiguedades: list[str] = Field(default_factory=list)
    confianza: float = Field(ge=0, le=1)
    # A profile made before the axis existed loads as comparativa: every such document went through the
    # comparativa path (otro would mark it as not fitting the catalogue, design 3.9).
    clase_documento: ClaseDocumento = "comparativa"
    # A profile made before these axes existed (task 3.0) loads as otro (not classified) and una.
    marca_en: MarcaEn = "otro"
    hojas: Hojas = "una"


class Bloque(BaseModel):
    """A piece of the parsed document with its origin (design 3.1)."""

    indice: int = Field(ge=0)
    paginas: Optional[tuple[int, int]] = None   # PDF, first and last page
    hoja: Optional[str] = None                  # Excel / ODS
    renglon_desde: Optional[str] = None
    renglon_hasta: Optional[str] = None
    texto: str                                  # markdown of the block
    contexto: str                               # headers and provider list, repeated in every block
    # This block's provider list when it is not the profile's: an Excel sheet blanks the names that
    # appear only in another sheet (task 1.32); a sheet left without names has as many blanks as
    # its own provider columns (task 1.33d). None: the profile's list.
    proveedores: Optional[list[str]] = None
    # The parsed renglon keys of the block, in order and as written ("R1", "3.1"), for the
    # validators (task 2.1). None: a block without renglones, or stored before task 2.1.
    renglones: Optional[list[str]] = None
    # Header rows (Markdown lines) of the document's PDF tables the parser rebuilt by row bands
    # (Fragmento.encabezados_por_bandas, task 2.2f T4): the column map reads the leading price of their
    # cells. Never part of the text the model gets (cache keys unchanged); empty for other documents.
    encabezados_por_bandas: list[str] = Field(default_factory=list)
    # A sheet whose 2+ providers are all unnamed (positional "Proveedor N", task 1.33d): per provider, left
    # to right, its price column and its total column when it has one, counted over the whole sheet
    # (bloques.columnas_de_proveedor_por_posicion); the column map of the 2.2d check reads them (task 2.2f
    # T13). Never part of the text the model gets (cache keys unchanged); empty for other blocks.
    columnas_por_posicion: list[tuple[int, ...]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _paginas_en_orden(self) -> Bloque:
        if self.paginas is not None and self.paginas[0] > self.paginas[1]:
            raise ValueError(f"paginas {self.paginas}: la primera no puede ser mayor que la última")
        return self


class Problema(BaseModel):
    """Something a validator or the extractor found (design 3.6)."""

    tipo: TipoProblema
    severidad: Literal["error", "advertencia"]
    bloque: Optional[int] = None
    renglon: Optional[str] = None
    detalle: str


class OfertaExtraida(BaseModel):
    """One raw offer as the model read it (design 3.4); the post-process decides on it."""

    renglon: str
    proveedor: str
    precio: str
    marca: str                        # raw cell text
    nota: str = ""                    # the provider's own remark for this renglon
    alt: bool = False
    desestimada: bool = False
    adjudicada: bool = False          # the awarded offer in a (pre)adjudication sheet or report (CO-2)
    # Sheet of the block it was read from (Bloque.hoja, task 1.32); None for PDF/HTML and for
    # results stored before task 1.32.
    hoja: Optional[str] = None


class OfertaProcesada(OfertaExtraida):
    """One offer after the post-process (design 3.7): the raw offer, so the post-process can be
    re-applied on the JSON, plus its normalized values and whether it is a valid offer."""

    precio_normalizado: str           # 2 decimals, half-up
    marca_normalizada: str = Field(min_length=1)
    incluida: bool
    motivo_exclusion: Optional[MotivoExclusion] = None

    @model_validator(mode="after")
    def _motivo_solo_si_excluida(self) -> OfertaProcesada:
        if self.incluida == (self.motivo_exclusion is not None):
            raise ValueError("motivo_exclusion va solo, y siempre, en una oferta excluida")
        return self


class ResultadoBloque(BaseModel):
    """What one extraction round produced for one block."""

    bloque: int = Field(ge=0)
    ronda: int = Field(default=0, ge=0, le=MAX_RONDAS_REPROCESO)
    ofertas: list[OfertaExtraida] = Field(default_factory=list)
    problemas: list[Problema] = Field(default_factory=list)
    # Validator inputs (task 2.1). renglones: the item numbers the model returned, in order, also
    # renglones without offers, "" for one without number, before the positional numbering; None
    # when no part was extracted, and in results stored before task 2.1.
    renglones: Optional[list[str]] = None
    # Offers dropped because their price is neither a price nor a "no cotiza"/empty/0 text; they
    # never reach ofertas.
    precios_ilegibles: list[OfertaExtraida] = Field(default_factory=list)


class Adjudicacion(BaseModel):
    """One row of an adjudication block (task 1.31): beside a comparativa with providers in columns,
    one row per renglon with the awarded provider, its brand and its unit price, read by the parser
    signals (analizador.bloque_de_adjudicacion). The post-process gives the brand only to the
    awarded offer of the renglon."""

    hoja: Optional[str] = None
    renglon: str                      # normalized as the extractor's ("01" -> "1")
    proveedor: str                    # as written in the block (may differ from its column header)
    marca: str                        # raw cell text
    precio: str                       # unit price, 2 decimals


class Precio5(BaseModel):
    """One cell of a provider's 5% column (compre santafesino, task 2.0e): in a spreadsheet, a header
    cell with "5%" right after a provider column ("<PROVEEDOR> 5%" or a generic "5% ..." title), read by
    the parser signals (analizador.precios_de_columnas_5). The post-process (CO-12) gives the provider
    one offer at this price (user decision 2026-12-03)."""

    hoja: Optional[str] = None
    renglon: str                      # normalized as the extractor's ("01" -> "1")
    proveedor: str                    # header of the provider column before the 5% column
    precio: str                       # the cell as shown, 2 decimals half-up (never base x 1.05)
    alt: bool = False                 # the cell is on an ALT row of the renglon


class ProblemaRonda(BaseModel):
    """A problem as the per-round trace keeps it: no detail, no offers (task 2.3 S6)."""

    tipo: TipoProblema
    severidad: Literal["error", "advertencia"]
    renglon: Optional[str] = None


class RondaBloque(BaseModel):
    """One reading of a reprocessed block (design 3.8, task 2.3): ronda 0 is the first pass, 1 and 2
    the re-extractions. errores counts the severity "error" problems of that reading; decision says
    whether the re-extraction replaced the kept reading (None for ronda 0)."""

    bloque: int = Field(ge=0)
    ronda: int = Field(ge=0, le=MAX_RONDAS_REPROCESO)
    errores: int = Field(ge=0)
    problemas: list[ProblemaRonda] = Field(default_factory=list)
    decision: Optional[Literal["reemplaza", "conserva"]] = None


class LecturaVision(BaseModel):
    """The vision reading of a presupuestos_sueltos document (odd comparativas-presupuestos-sueltos T2):
    pages sent and, per model call, its first and last page (1-based); more than one tramo means the document
    exceeded lector_vision.MAX_PAGINAS_POR_LLAMADA and was read in consecutive page chunks."""

    paginas: int = Field(ge=0)
    tramos: list[tuple[int, int]] = Field(default_factory=list)


class LeccionUsada(BaseModel):
    """A format memory lesson that went into the prompt (layer 4, task 3.4): its id, version and level."""

    id: str
    version: int
    # similitud: a lesson of the most similar format, retrieved when the huella found none (task 3.7).
    nivel: Literal["cliente", "formato", "similitud", "tipo"]


class FormatoSimilar(BaseModel, frozen=True):
    """The active format most similar to the document (task 3.7, odd comparativas-3-7-similitud S6): its id and
    cosine similarity (1 - distance), at or above memoria.UMBRAL_SIMILITUD. It is not the document's format."""

    id: str
    similitud: float


class Traza(BaseModel):
    """What one extraction used and found, stored in processing_sessions.traza (design 4)."""

    prompt_base: str                  # PROMPT_BASE_V<n>
    criterios: str                    # CRITERIOS_OFERTA_V<n>
    formato_documento_id: Optional[str] = None
    # The similar format whose memory was used when the huella found none (task 3.7); formato_documento_id stays
    # the huella's. None otherwise and in results stored before.
    formato_similar: Optional[FormatoSimilar] = None
    # The profile embedding the memory lookup computed and its model (task 3.7 T3b, S7): both set only when the
    # embedding succeeded (also when no similar format passed the threshold); validation copies them onto the
    # format it inserts. None otherwise and in results stored before.
    embedding: Optional[list[float]] = None
    embedding_modelo: Optional[str] = None
    capas: list[int] = Field(default_factory=list)       # prompt layers used (design 3.4)
    # The lessons (layer 4) and the example ids (layer 5) actually put in the prompt (task 3.4); a retrieved
    # one left out by its layer's cap is not listed. The vision path takes lessons only.
    lecciones: list[LeccionUsada] = Field(default_factory=list)
    ejemplos: list[str] = Field(default_factory=list)
    problemas: list[Problema] = Field(default_factory=list)
    rondas: dict[int, int] = Field(default_factory=dict)  # block index -> reprocessing rounds
    # Every reading of each reprocessed block, by block then round (task 2.3): only blocks in rondas.
    reprocesos: list[RondaBloque] = Field(default_factory=list)
    # Brand decision of the post-process: the parser saw a Marca/Laboratorio/Observaciones header
    # cell (SenalesParser.columna_de_marca, tasks 1.21 and 1.29). Stored so re-applying the
    # post-process on the result decides the same; None in results stored before task 1.29.
    columna_de_marca: Optional[bool] = None
    # Parser control (task 1.33a): first page -> `$` prices of its raw text missing from the fragment
    # the model got. Only pages that lost some; trace only, no warning and no reprocessing.
    precios_perdidos: dict[int, int] = Field(default_factory=dict)
    # Adjudication block of the document (task 1.31), stored so re-applying the post-process gives
    # the brand to the same awarded offers; empty when there is none and in results stored before.
    adjudicaciones: list[Adjudicacion] = Field(default_factory=list)
    # Cells of the providers' 5% columns (task 2.0e), stored so re-applying the post-process gives those
    # providers the same 5% price (CO-12); empty when there is none and in results stored before.
    precios_5: list[Precio5] = Field(default_factory=list)
    # The profile's clase_documento (design 3.2 axes in the trace, task 2.5); None in results stored before.
    clase_documento: Optional[ClaseDocumento] = None
    # The profile's marca_en and hojas (design 3.2 axes, task 3.0); None in results stored before.
    marca_en: Optional[MarcaEn] = None
    hojas: Optional[Hojas] = None
    # The vision reading (presupuestos sueltos T2); None for the block path and in results stored before.
    vision: Optional[LecturaVision] = None

    @model_validator(mode="after")
    def _capas_validas(self) -> Traza:
        fuera = [capa for capa in self.capas if not 1 <= capa <= 6]
        if fuera:
            raise ValueError(f"capas fuera de 1 a 6: {fuera}")
        return self
