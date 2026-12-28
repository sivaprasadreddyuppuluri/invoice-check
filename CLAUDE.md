# invoice-check

Checks supplier invoices against their contracts and shows the clause behind every finding. What the product is for, who uses it and what counts as done is in `docs/brief.md`; read it before changing behaviour.

## Architecture

- **Streamlit** (`src/invoice_check/app.py`): the screen.
- **n8n** (`workflows/`): runs the steps of a check in order and talks to Gemini and Qdrant.
- **FastAPI** (`src/invoice_check/api.py`): the steps that must not depend on an AI model: reading the PDF, checking what the AI returned, all calculations, saving.
- **Qdrant**: contract clauses as vectors, searched per invoice line.
- **SQLite**: history and decisions.
- `src/invoice_check/tools.py` downloads n8n and Qdrant into `.tools/`.

## Decisions

- **No Docker.** n8n runs through npm and Qdrant as its official single program, so people without Docker can run everything.
- **The AI model never calculates and never decides.** It reads; Python checks and calculates; a person decides.
- **Sample data has to be free to reuse.** Outside sources and their licences are listed in `samples/SOURCES.md`.

## Gotchas

- n8n's npm package needs Node.js 24 or newer (its documentation page still says 20.19 to 24).
- n8n is about 4 GB. CI skips it; the automated tests use stand-ins.
