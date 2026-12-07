# Comparativas 2.2f: shifted columns in PDFs and documents without a column map

Follow-up of task 2.2d (spreadsheets, done) in openspec `comparativas-agente-formatos`. Diagnose first what the model receives in the documents whose shifted columns 2.2d cannot map, then propose a fix. Code: `services/extraccion/comparativas_agente/`, parser output in `<run>/markdown/`.

## Specs

- S1. tasks.md 2.2f (verbatim): "2.2f Columnas corridas en PDF y documentos sin mapa columna -> proveedor (de 2.2d; usuario 2026-12-07: "Después, como tarea aparte"): PEDIDO 1924 (encabezado del PDF partido, 45-104/241), Faltas Ocasa 17, F-LPR-034 5, PEDIDO 2099 2. Diagnosticar primero el texto que recibe el modelo."
- S2. User 2026-12-07 (verbatim): "Anotarlas y pasar a la 2.2f (Recomendado)" — option text: "Arranco la 2.2f mirando el texto que recibe el modelo en PEDIDO 1924."

## Tasks

- [ ] T1 (S1-S2) Diagnose PEDIDO 1924 (and briefly Faltas Ocasa, F-LPR-034, PEDIDO 2099): block text the model gets, header shape, why offers shift; propose options. Route: explore (read-only). Commit: docs.

## Log

- L1 (user, 2026-12-07): S2.
- L2 (parent): known facts from 2.2d: PEDIDO 1924 renglón 5 expected BOSCH 210.09, CENTENARIO 259.00, COMARSA 333.72, DEL LITORAL 256.70; output BOSCH 210.09, "DROGUERIA CENTENARIO COMARSA S.A. S.A." 259.00, "DEL LITORAL S.A. S.A." 333.72, "DNM FARMA de REGIONAL SRL" 256.70 (prices in order, labels off by one and merged). 2.2d validator flags 69-99/170 there with 0 corregibles. Runs with PEDIDO 1924: `nuevas compas/linea_base/20261207-082617` (45/241), `-090627` (104), `-091435` (92); none saved its parser markdown.
