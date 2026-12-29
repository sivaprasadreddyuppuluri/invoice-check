# Plan: Invoice Check v1

Design: [2026-12-28-invoice-check-design.md](../specs/2026-12-28-invoice-check-design.md). Every task starts with its tests. AC numbers refer to [the brief](../../brief.md).

| # | Task | Covers |
|---|---|---|
| 1 | Numbers, dates and units: read German and English formats, find them in text | AC1, AC3 |
| 2 | PDF reading: visible and hidden text, page pictures, unreadable files | AC1, AC8, AC11 |
| 3 | E-invoice data: read it safely, compare it with the printed page | AC9 |
| 4 | Contracts: split into clauses, find the supplier | AC2 |
| 5 | Confirm what the AI read; confirm the clause and quote it chose | AC2, AC4 |
| 6 | Compare: the five kinds of rule, discounts, surcharges, sums | AC3, AC4 |
| 7 | Storage: runs, decisions, history | AC5, AC6 |
| 8 | API for the workflow, with plain messages for every failure | AC11 |
| 9 | Sample contracts and invoices, right answers, sources and licences | AC7, AC8, AC9 |
| 10 | n8n workflows, start script, test with a stand-in for Gemini | AC10, AC11 |
| 11 | App: check, result, decision, history | AC1 to AC6, AC8, AC9, AC11 |
| 12 | Browser tests: accessibility, phone width, keyboard, empty, loading and error states | AC12, AC13 |
| 13 | Accuracy on the samples with the real Gemini | AC7 |
| 14 | Polish the screens, README with diagram, results, limitations and video | AC14 |
