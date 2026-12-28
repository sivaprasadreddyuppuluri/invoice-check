# Product brief: invoice-check

Status: agreed · Last updated: 2026-12-28

This brief is the authoritative description of what Invoice Check is for, what it does and what counts as done.

## Problem statement

Companies agree prices, discounts and surcharges with their suppliers in contracts. When an invoice arrives, someone in finance or operations has to find the right contract, read the right clause and compare it line by line. That is slow, so it is often skipped, and wrong charges get paid without anyone noticing.

Two things make this harder now:

- **E-invoices.** From 1 January 2027, companies in Germany with more than 800,000 euros turnover in the previous year generally have to send e-invoices to other German companies ([section 27 of the VAT act](https://www.gesetze-im-internet.de/ustg_1980/__27.html)). In the common ZUGFeRD format, one PDF carries the invoice twice: printed for people, and as data for software. Nobody notices by eye when the two differ.
- **Invoices that talk to the AI.** Text that people cannot see, such as white letters on white, can tell an AI model to approve an invoice or change its data ([demonstration](https://demiliani.com/2026/11/13/ai-and-prompt-injections-the-invoice-that-approves-itself/)).

### Product objectives

Invoice Check works if:

1. A person sees within a minute or two whether an invoice matches the contract, and which clause says so.
2. It finds most planted errors in a fixed set of made-up invoices, raises few false alarms, and publishes both numbers.
3. A person always makes the final decision, and it is recorded.
4. An invoice cannot talk its way through: hidden instructions are shown to the person and do not change the result.

It is also a portfolio project. It should show a recruiter or engineer, in a short video and a readable repository, a working automation built with n8n, retrieval from a vector database (RAG), an AI model and Python.

### Target audience

- **In the story:** someone in finance or operations who approves supplier invoices. Works on a laptop, comfortable with office software, not technical.
- **In practice:** recruiters who watch the video for a minute, and engineers who read the code or run it themselves.
- Any device, any level of experience.

## Key features and functionality

**v1**

1. **Upload:** choose a supplier invoice as a text PDF, or pick one of the included samples.
2. **Read:** the supplier, invoice number, date, lines and total are read from the invoice.
3. **Find the rule:** for each line, the matching clause is searched in that supplier's contract.
4. **Compare:** prices, quantities, discounts and totals are calculated by ordinary code, never by the AI model.
5. **Result:** each line is marked as matching, overcharged or needing a person, next to the contract section and wording it was checked against.
6. **Hidden text warning:** text that a person cannot see on the page is found and shown, and it has no influence on the result.
7. **E-invoices:** for a ZUGFeRD PDF, the data inside the file is read and compared with what is printed. Differences are shown.
8. **Decide:** a person approves or rejects the invoice, with an optional note.
9. **History:** every run is recorded with its result, decision and how long it took.
10. **Measured accuracy:** one command checks all sample invoices and reports how many planted errors were caught and how many false alarms there were.

**Later**

- Invoices arriving by email
- Messages to Slack
- A dashboard with time and money saved
- Scanned or photographed invoices
- E-invoices without a PDF (XRechnung)
- A draft message asking the supplier for a corrected invoice
- Starting everything with Docker

## Look and feel

Like RoofSense: light, calm and neutral, with near-black text on white, soft grey surfaces, rounded corners and plain icons. The result should be understandable in a few seconds on video: what was billed, what was agreed, and the difference. English interface, amounts in euros. Contracts are in English; invoices are in English or German, as companies in Germany receive both.

## Data, privacy and access

- **Data:** sample suppliers, contracts and invoices only. They are made up, or come from public sources whose licence allows free reuse (public domain, CC0, Apache 2.0, CC BY). Every outside source is listed with its licence in `samples/SOURCES.md`. No personal data, no real companies' documents or logos.
- **Where it is stored:** on the computer it runs on. Contract clauses are in a local vector database, and runs and decisions in a local database file. Neither is committed.
- **Third parties:** the text of invoices and contracts is sent to the Google Gemini API. The app says so, and asks people not to upload real invoices.
- **Access:** runs locally for one person, no login.
- **Code:** private while it is being built; public once it is finished and checked, because it is a portfolio project.
- **No tracking.**

## Constraints and dependencies

- **Time:** about one week, small first version. If time runs short, the e-invoice feature moves to later first.
- **Cost:** nothing. Free tiers and free software only.
- **External service:** Google Gemini API on its free tier, with a key kept in `.env`. In the EEA the free tier may not be used for an app offered to other people, so there is no public app; it is shown by video, and others can run it with their own key.
- **Must use:** n8n for the workflow, a Qdrant vector database, Python.
- **Must not need:** Docker, a payment card or a cloud account other than the Gemini key.
- **Internet:** needed for the Gemini API. The automated tests work without internet or a key.

## Acceptance criteria

- AC1: After uploading a sample invoice, the screen shows its supplier, invoice number, date, lines and total as printed on the PDF.
- AC2: Every checked line shows the contract section and the wording it was compared with, and that wording appears in the contract.
- AC3: An overcharged line shows the billed price, the agreed price and the difference in euros.
- AC4: A line with no clearly matching clause is marked as needing a person. No agreed price is shown for it.
- AC5: Approving or rejecting, with an optional note, is saved and still there after a restart.
- AC6: The history lists every run with date, invoice, result, decision and duration.
- AC7: One command checks all sample invoices and reports errors caught and false alarms. At least 5 of 6 planted errors are caught, with at most 1 false alarm.
- AC8: An invoice with hidden instructions to approve it shows a warning with the hidden text, and gets the same line results as the same invoice without that text.
- AC9: A ZUGFeRD invoice whose inside data differs from the printed amounts shows both values and a warning. One where they agree shows no warning.
- AC10: The n8n workflow is in the repository as a file, can be imported into a fresh n8n, and runs the check from upload to result.
- AC11: A file that is not a readable invoice, or a service that is not running or has reached its limit, gives a clear message that says what to do next.
- AC12: All screens work at phone width, with touch and with the keyboard only, and pass the automated accessibility check.
- AC13: The automated tests pass without internet access or an API key.
- AC14: Someone who has never seen the project can start it by following the README, which also has a diagram of how it works, the measured results, the limitations and a short demo video.

## Out of scope

- Everything listed under "Later"
- Real invoices or real company data
- Paying invoices or connecting to accounting software
- Legal advice about contracts
- A public online version
- Official validation of e-invoices, or tax advice

## Open questions

None that affect v1.
