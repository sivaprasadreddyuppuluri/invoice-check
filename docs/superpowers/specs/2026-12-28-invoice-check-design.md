# Design: Invoice Check v1

Date: 2026-12-28. What it must do is in [the brief](../../brief.md); this file says how.

## The idea in one paragraph

The AI model only reads. It copies fields from the invoice and points at clauses in the contract. Everything it returns is looked up again in the original documents by ordinary code, which also does all the calculations. What cannot be confirmed goes to a person. So neither a mistake by the model nor an instruction hidden in an invoice can turn into an approved charge.

## Parts

| Part | Job |
|---|---|
| Streamlit app | Choose an invoice, show the result, record the decision, history |
| n8n workflow "Check invoice" | Runs the steps in order, calls Gemini and Qdrant, handles failures |
| n8n workflow "Load contracts" | Puts the contract clauses into Qdrant |
| FastAPI service | Reads PDFs, confirms what the AI returned, compares, calculates, saves |
| Qdrant | Contract clauses as vectors, filtered by supplier |
| Gemini | Reads invoice fields; picks the clause for each line; embeddings |
| SQLite | Runs and decisions |

Everything listens on this computer only.

## A check, step by step

1. **Invoice arrives** (webhook). The PDF comes from the app; an email trigger can be added in front later.
2. **Read the PDF** (`POST /read`). Splits the text into what a person can see and what they cannot, and reads the data inside a ZUGFeRD file.
3. **Read the invoice fields** (Gemini). Gets the visible text only. Numbers are copied as printed.
4. **Confirm the reading** (`POST /confirm`). Every number, the invoice number and the date must be found in the visible text. Finds the supplier's contract.
5. **Find contract clauses** (Qdrant). One search per invoice line, only in this supplier's contract.
6. **Match lines to clauses** (Gemini). Returns clause, quote, kind of rule, agreed price, and a discount or surcharge if one applies.
7. **Compare and save** (`POST /compare`). The quote must appear word for word in the clause, and the price in the quote. Then the expected amount is calculated and compared.
8. **Send the result.** Any failure on the way becomes a plain message that says what to do next.

## Rules the comparison knows

| Kind | Example | Expected amount |
|---|---|---|
| `fixed_price` | "EUR 62.00 per hour" | price × quantity |
| `maximum_price` | "at most EUR 300.00 per day" | the lower of billed and maximum × quantity |
| `included` | "Delivery is included" | 0 |
| `not_allowed` | "Fuel surcharges are not accepted" | 0 |
| `no_rule` | nothing fits | none: a person decides |

A percentage discount or surcharge can apply on top, from a certain quantity if the clause says so.

A line is **overcharged** when it costs at least one cent more than expected, **matching** otherwise, and **needs a person** when there is no rule, the units differ, or something the AI returned could not be confirmed. The sums of the lines and the totals are checked as well.

## Finding hidden text

The page is drawn as a picture, the way a person sees it. Each piece of text is then looked up in that picture. It counts as hidden when it leaves no visible trace there: same colour as what is behind it, covered, transparent, outside the page, or too small to read (below 3 points). Hidden text is shown to the person and never sent to the AI.

## Comparing an e-invoice with its printed page

Invoice number, date, net and gross total, bank account and line amounts are read from the data inside the file and compared with the printed values. Differences are listed with both values. The XML parser refuses entities and external references, because the file is untrusted.

## Sample data

- Three suppliers of one made-up customer. One supplier and its e-invoice come unchanged from the Mustang project; the lines of a second one come from KoSIT's test invoices; the third is ours.
- Contracts: prices and conditions are ours, the general terms are adapted from Common Paper's Professional Services Agreement. That gives each contract enough text for the search to matter.
- 13 invoices: 6 with a planted error, 4 correct ones, 1 with a line the contract does not cover, 1 with hidden instructions, 1 e-invoice whose data differs from its page.
- `samples/expected.json` holds the right answer for every line. Sources and licences are in `samples/SOURCES.md`.

## Tests

- **Without internet, key, n8n or Qdrant** (`make test`): all Python parts, the steps in order with a stand-in for Gemini, the workflow files (valid, no secrets, every address exists in the API), and the screens in a browser including accessibility.
- **With the real n8n and Qdrant, stand-in for Gemini** (`make test-workflow`, local only because n8n is 4 GB): the workflows from upload to result.
- **With the real Gemini** (`make check-samples`): the published accuracy.

## Security

- Uploaded files are untrusted: size limit, PDF only, text only, no scripts run.
- The app, API, n8n and Qdrant listen on `127.0.0.1`. The API refuses other host names, and both the API and the webhook need a header that other websites cannot send, so a web page cannot start checks in the background.
- The Gemini key is read from `.env` and handed to n8n, which stores it encrypted. It is never logged or shown.

## Left out on purpose

An AI agent that chooses its own steps. The steps are always the same, so a fixed workflow is easier to test, explain and trust.
