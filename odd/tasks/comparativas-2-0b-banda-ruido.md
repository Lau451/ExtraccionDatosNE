# Comparativas: run-to-run noise band (task 2.0b)

First task of stage 2 of openspec `comparativas-agente-formatos`. Measures how much the agent's result varies between identical runs, so later changes are judged against a per-document noise band.

## Specs

- S1. tasks.md 2.0b (verbatim): "Correr 3 veces el agente sobre un subconjunto fijo del set de referencia (5 documentos, mezcla de tamaños y formatos) y reportar por documento mínimo, mediana y máximo de ofertas correctas, marcas e inventadas. Con eso se fija una banda de ruido por documento: la regla \"sin empeorar ningún documento\" aplica a caídas fuera de la banda."
- S2. Fixed subset (agent's choice, mix of sizes and formats, each with known variance): `Comparativa Pliego - LICITACION PRIVADA 461-2026.PDF` (short PDF), `LIC PRIV 12-26 COMP.pdf` (short PDF), `624.26.html` (medium HTML), `COMPARATIVA PEDIDO Nº 2099 (N).xlsx` (medium spreadsheet), `Comparativa Licitacion Acelerada 06-26 FARMACIA.xlsx` (long spreadsheet).
- S3. Same code, same model (gemini-3.8-flash), COMPARATIVAS_AGENTE=on, 3 sequential runs.
- S4. A script aggregates N measurement reports into min / median / max per document for correct offers, brands, invented and critical errors, so the band can be recomputed later.

## Tasks

- [ ] T1 (S2, S3) Three agent runs over the subset, each measured with medir_comparativas. Route: inline, background.
- [x] T2 (S4) Test + `scripts/banda_ruido_comparativas.py`. Route: inline, test-first. RED: module missing; GREEN: 6 tests, tests/scripts 62 passed.
- [ ] T3 (S1) Band report recorded in tasks.md 2.0b. Route: inline. Commit: docs(comparativas).

## Log

- L1 (user, 2026-12-03): "arranquemos" (after the proposal to start stage 2 with 2.0b).
