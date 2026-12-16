# Format recognition measurement (comparativas task 3.8)

Date: 2026-12-16. Script: `scripts/reconocimiento_formatos_comparativas.py` (commit 2124fa9). Report:
`Escritorio\Ejemplos-comparativas\reconocimiento\t2-20261216.json`. Labels: `odd/mediciones/familias-comparativas.json`
(39 documents: 26 reference, 13 control; families F1-F10 from `huella-comparativas-3-6.md`). Run: 15 min, exit 0.

## Method

- Pass 1: the 26 reference documents analyzed with the current code (model cache: 0 hits / 26 misses) and, with a
  huella, saved in memory with the embedding of `describir_perfil` (gemini-embedding-2, 768).
- Pass 2: the 39 reference + control documents analyzed again without the cache, embedded, and looked up like
  `memoria.recuperar` + migration 0054: exact huella first, then cosine top-1. Every lookup is repeated without the
  document's own entry; the threshold sweep uses those.

## Results

| | Value |
|---|---|
| Huella changed between passes | 0 |
| Profile description (`describir_perfil`) changed between passes | 25 |
| No huella | pass 1: 2, pass 2: 3 |
| Huella hits of another document (without its own entry) | 8 correct, 2 wrong (both F5/F10, flagged as possibly one template) |
| Huella self-recognition | 21 |

Similarity of pass-2 embeddings against stored ones:

| Pairs | n | min | median | max |
|---|---|---|---|---|
| Same family | 15 | 0.959 | 0.991 | 0.996 |
| Different family | 897 | 0.886 | 0.969 | 0.990 |
| Equivalent families (F5/F10) | 4 | 0.977 | 0.984 | 0.990 |
| Same document (self) | 24 | 0.983 | 0.992 | 1.000 |

Threshold sweep over the 29 lookups with no huella hit (correct / wrong / missed / correctly empty):

| Threshold | Correct | Wrong | Missed | Empty |
|---|---|---|---|---|
| 0.50-0.94 | 2 | 27 | 0 | 0 |
| 0.85 (3.7 default) | 2 | 27 | 0 | 0 |
| 0.95 | 2 | 26 | 0 | 1 |
| 0.97 | 2 | 25 | 0 | 2 |
| 0.98 | 2 | 13 | 1 | 13 |
| 0.99 | 1 | 0 | 3 | 25 |

## Reading

- The huella is stable between runs and its hits are right (the two "wrong" ones are F5/F10).
- The similarity of `describir_perfil` does not separate templates: every comparativa is described with the same
  fields, and the model's free text changes between runs (25/39). Different families reach 0.990 while the same
  family starts at 0.959. At 0.85, 27 of 29 lookups return another template's format; only at 0.99 there is no
  false positive, with a margin of thousandths.
- Skipping the analysis on a known huella (3.3) is not decided here: the huella is stable, but the analysis
  still produces the profile the extraction uses.

## Decision (user, 2026-12-16)

"Apagar la similitud y rehacer el texto (Rec.)": similarity is off (`memoria.SIMILITUD_ACTIVA = False`; no
embedding call, no lookup; the code and migration 0054 stay). New task 3.7b: embed text of the document itself
(opening of the first fragment + header row, where issuer and system differ) and re-measure with this script.

## Cost

| Pass | Analysis (gemini-3.8-flash) | Embeddings (gemini-embedding-2) |
|---|---|---|
| 1 | 26 calls, 238,094 in / 15,445 out | 24 calls, 17,749 characters |
| 2 | 39 calls (1 error, retried by gemini-3-flash-preview: 15,049 in / 333 out), 311,834 in / 20,969 out | 39 calls, 28,412 characters |

At the current price (US$0.75 in / US$3.75 out per 1M; embeddings US$0.20 per 1M tokens): about US$0.42 input +
US$0.14 output + under US$0.01 embeddings ≈ **US$0.57**. Thinking tokens were reported as 0.
