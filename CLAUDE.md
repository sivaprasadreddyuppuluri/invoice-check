# invoice-check

Checks supplier invoices against their contracts and shows the clause behind every finding. What the product is for, who uses it and what counts as done is in `docs/brief.md`; read it before changing behaviour.

## Architecture

`make dev` runs `src/invoice_check/run.py`, which starts Qdrant, the service, n8n and the app, imports the workflows and the keys into n8n, and stops everything again.

- **Streamlit** (`app.py`, HTML pieces in `view.py`, calls to the service in `client.py`): the screens.
- **n8n** (`workflows/`): runs the steps of a check in order and talks to Gemini and Qdrant.
- **FastAPI** (`api.py`): the steps that must not depend on an AI model.
  - `pdf_reader.py`: visible rows, hidden text, page pictures
  - `reading.py`: confirms what the AI read against those rows
  - `rules.py`: confirms the clause the AI chose, calculates one line
  - `einvoice.py`: compares the data inside a ZUGFeRD file with the page
  - `result.py`: puts the findings together
- **Qdrant**: contract clauses as vectors, searched per invoice line and supplier.
- **SQLite** (`storage.py`): history, decisions and the uploaded files, in `data/`.
- `tools.py` downloads n8n and Qdrant into `.tools/`. `evaluate.py` measures the accuracy.

## Decisions

- **No Docker.** n8n runs through npm and Qdrant as its official single program, so people without Docker can run everything.
- **The AI model never calculates and never decides.** It reads; Python checks and calculates; a person decides. A value counts only if it is printed on the page, a clause only if the quote is in the contract. When something cannot be confirmed, the line needs a person. Never replace that with a guess.
- **Gemini 3.5 Flash-Lite.** It answers in about a second. The larger free models (3.8 Flash, Helium, Hydrogen) think first, which took a minute or more per question in December 2026, and n8n's Gemini node cannot turn that down. The measured results did not need a larger model. Another one can be set in `.env`; run `make check-samples` afterwards.
- **Hidden text is found by drawing the page with and without text**, not by a list of tricks. A letter that shows only where another text touches it is checked alone.
- **Everything local is locked.** The service and Qdrant need a token that is new at every start, and listen on this computer only. Without that, any website open in the browser could read the contracts.
- **Sample data has to be free to reuse.** Outside sources and their licences are listed in `samples/SOURCES.md`. `samples/make_samples.py` creates the invoices and `expected.json`.
- **Everything from an invoice is untrusted**, also the file name. It is escaped in `view.py`.

## Gotchas

- n8n's npm package needs Node.js 24 or newer (its documentation page still says 20.19 to 24). From n8n 3 there is no npm package any more.
- n8n is about 4 GB. CI skips it; `make test` uses stand-ins, `make test-workflow` the real one.
- `run.py` imports the workflow files at every start, so changes made in the n8n editor are lost. Export the workflow into `workflows/` to keep them.
- In n8n, `}}` inside an expression ends it. Write `} }`.
- n8n says it is ready before its webhooks are. `run.py` waits for them.
- n8n also uses the port after its own, Qdrant too. Keep the ports apart.
- The Qdrant node returns nothing when the collection is missing. The step "Collect the clauses" turns that into an error.
- When Google refuses the contract clauses, for example because of the free limit per minute, n8n still reports success and saves nothing. `run.py` counts what is really in Qdrant and asks Google for the reason.
- n8n replaces most original errors with short sentences. `failures.py` knows both.
- Loading the contracts counts as 76 requests, and Gemini's free embeddings allow 100 a minute and 1,000 a day (December 2026). So never load them without need, and copy `data/qdrant` and `data/contracts-loaded.txt` for a second copy.
- Gemini's free limits start again at midnight Pacific time, about 9:00 in Germany.
