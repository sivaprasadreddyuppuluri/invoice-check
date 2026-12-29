"""The parts of a result as HTML. Everything from an invoice is escaped: it is untrusted."""

from base64 import b64encode
from datetime import datetime
from decimal import Decimal
from html import escape

from invoice_check.api import RunSummary
from invoice_check.money import euros, plain
from invoice_check.result import InvoiceResult
from invoice_check.rules import LineResult
from invoice_check.storage import Run

STATUS = {"ok": "Matches", "overcharged": "Overcharged", "person": "Needs a person"}
DECISIONS = {"approved": "Approved", "rejected": "Rejected"}

STYLE = """<style>
/* One 4px grid. Weights 400 and 500, 600 only for the name and the page titles. */
[data-testid="stHeader"], [data-testid="stHeaderActionElements"],
[data-testid="InputInstructions"], [data-testid="stSkillsNudge"] { display: none; }
[data-testid="stMainBlockContainer"] { padding: 1rem 2rem 4rem; max-width: 80rem; }
.stApp h1 { font-size: 2.25rem; line-height: 1.15; font-weight: 600; letter-spacing: -.015em;
  padding: 0; margin: 0; text-wrap: balance; }
.stApp h2 { font-size: 1.25rem; line-height: 1.75rem; font-weight: 600; letter-spacing: 0;
  padding: 0; margin: 0; }
.muted, [data-testid="stCaptionContainer"] { color: #5b6472; opacity: 1; }
.num { font-variant-numeric: tabular-nums; }
.badge { font-weight: 500; }
.ok { color: #166534; } .overcharged { color: #b91c1c; } .person { color: #854d0e; }

.menu { display: flex; flex-wrap: wrap; align-items: center; gap: .25rem; padding-bottom: 1rem;
  border-bottom: 1px solid #e5e7eb; margin-bottom: 1.5rem; }
.menu .name { font-size: 1.0625rem; font-weight: 600; margin-right: auto; padding: .375rem 0; }
.menu a { color: #1f2937; text-decoration: none; padding: .375rem .75rem; border-radius: .5rem;
  transition: background-color 150ms; }
.menu a:hover { background: #f4f5f7; }
.menu a[aria-current] { background: #f4f5f7; font-weight: 500; box-shadow: inset 0 0 0 1px #e5e7eb; }
.menu .skip:not(:focus) { position: absolute; width: 1px; height: 1px; padding: 0; overflow: hidden;
  clip-path: inset(50%); }

[data-testid="stHeading"] h1 { padding-bottom: .5rem; }
[data-testid="stHeading"] h2 { padding: .5rem 0; }
.verdict p { margin: .5rem 0 0; color: #1f2937; font-size: 1.125rem; line-height: 1.75rem; }
.verdict.overcharged h1 { font-size: 3rem; line-height: 1.05; letter-spacing: -.025em; }
/* Streamlit indents lists; these are layout, not text. */
.stHtml :is(dl, dd, ul.lines, ul.lines > li) { margin-left: 0; padding-left: 0; }
.facts { display: flex; flex-wrap: wrap; gap: .75rem 2rem; margin: 0; padding: 1rem 0;
  border-block: 1px solid #e5e7eb; }
.stHtml dt { color: #5b6472; font-size: .875rem; font-weight: 400; }
.stHtml dd { margin: 0; font-weight: 500; }
.lines { list-style: none; margin: 0; padding: 0; }
.lines > li { padding: 1.25rem 0; margin: 0; }
.lines > li + li { border-top: 1px solid #e5e7eb; }
.lines > li:first-child { padding-top: 0; }
.line-head { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 0 1rem; }
.stApp .line-head h3 { font-size: 1rem; line-height: 1.5rem; font-weight: 600; padding: 0; margin: 0;
  letter-spacing: 0; }
.sums { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: .5rem 1rem;
  margin: .75rem 0; }
.sums dd small { display: block; font-weight: 400; color: #5b6472; font-size: .875rem; }
.clause { margin: .75rem 0 0; padding: .75rem 1rem; background: #f4f5f7; border-radius: .5rem; }
.decided { margin: 0; padding: .75rem 1rem; background: #f4f5f7; border-radius: .5rem; font-weight: 500; }
.clause b { display: block; font-size: .875rem; font-weight: 500; color: #5b6472; }
.clause q { quotes: none; }
.notice { border: 1px solid #e3b7b3; border-radius: .75rem; padding: 1.25rem; }
.notice p { margin: .5rem 0 0; } .notice ul { margin: .5rem 0 0; }
.notice blockquote { margin: .75rem 0 0; padding: .75rem 1rem; background: #fdf0ef; border: 0;
  border-radius: .5rem; color: #1f2937; }
table.plain { width: 100%; border-collapse: collapse; }
table.plain :is(th, td) { text-align: left; padding: .625rem 1rem .625rem 0; border: 0;
  border-bottom: 1px solid #e5e7eb; vertical-align: top; }
table.plain th { color: #5b6472; font-weight: 400; font-size: .875rem; }
table.plain :is(th, td).sum { text-align: right; padding-right: 2rem; }
table.plain a { color: #111827; font-weight: 500; text-decoration: underline;
  text-underline-offset: .2em; text-decoration-thickness: 1px; }
.small-screen { display: none; }
.stApp :is(a, button, [tabindex="0"]):focus-visible { outline: 3px solid #1d4ed8 !important;
  outline-offset: 2px; }
.stHtml figure { margin: 0; }
.stHtml figcaption { color: #5b6472; font-size: .875rem; margin-top: .5rem; }
.stHtml figure img { display: block; width: 100%; border: 1px solid #e5e7eb; border-radius: .5rem; }
/* Streamlit fades the page while it works, which makes text too pale to read. */
[data-stale="true"], [data-stale="true"] * { opacity: 1 !important; }

@media (max-width: 40rem) {
  [data-testid="stMainBlockContainer"] { padding: .75rem 1rem 3rem; }
  .menu { padding-bottom: .75rem; }
  .menu .name { flex-basis: 100%; padding: 0; }
  .menu a { padding: .375rem .5rem; } .menu .name + .skip + a { margin-left: -.5rem; }
  .stApp h1 { font-size: 1.75rem; } .verdict.overcharged h1 { font-size: 2.25rem; }
  .sums { gap: .5rem; }
  .history :is(th, td).wide-screen { display: none; }
  .history td .small-screen { display: block; color: #5b6472; font-size: .875rem; }
  .history :is(th, td):last-of-type { padding-right: 0; }
}
</style>"""


PAGES = {"/": "Check an invoice", "/history": "History"}


def menu(current: str) -> str:
    """Ordinary links that stay visible on a phone, where Streamlit would hide its own menu."""
    links = "".join(
        f'<a href="{path}" target="_self"{' aria-current="page"' if path == current else ""}>'
        f"{title}</a>"
        for path, title in PAGES.items()
    )
    return (
        '<nav class="menu" aria-label="Main"><span class="name">Invoice Check</span>'
        f'<a class="skip" href="#content" target="_self">Skip to content</a>{links}</nav>'
    )


def badge(status: str, text: str | None = None) -> str:
    return f'<span class="badge {status}">{escape(text or STATUS[status])}</span>'


def headline(result: InvoiceResult) -> str:
    if result.verdict == "overcharged":
        return f"{euros(result.overcharge)} too much"
    if result.verdict == "person":
        return "Needs a closer look"
    return "Matches the contract"


def verdict(result: InvoiceResult) -> str:
    lines = len(result.lines)
    wrong = sum(line.status == "overcharged" for line in result.lines)
    if result.verdict == "overcharged":
        text = f"{wrong} of {_count(lines, 'line')} costs more than the contract allows."
        if wrong > 1:
            text = text.replace("costs", "cost")
    elif result.verdict == "person":
        text = "Please look at the points below before you decide."
    else:
        text = f"{_count(lines, 'line')} checked. Every price is as agreed."
    return (
        f'<div class="verdict {result.verdict}" role="status">'
        f'<h1 id="content" class="{result.verdict}">{headline(result)}</h1><p>{text}</p></div>'
    )


def facts(run: Run) -> str:
    reading = run.reading
    if reading is None:
        return ""
    missing = "Not readable"
    total = euros(reading.gross_total) if reading.gross_total is not None else missing
    pairs = [
        ("Supplier", reading.supplier or missing),
        ("Invoice number", reading.invoice_number or missing),
        ("Invoice date", day(reading.invoice_date) if reading.invoice_date else missing),
        ("Total with VAT", total),
    ]
    items = "".join(f"<div><dt>{k}</dt><dd class='num'>{escape(v)}</dd></div>" for k, v in pairs)
    return f'<dl class="facts">{items}</dl>'


def warnings(result: InvoiceResult) -> list[str]:
    """What a person should know before looking at the prices, the most serious first."""
    found = []
    if result.hidden:
        passages = "".join(
            f"<blockquote>{escape(p.text)}</blockquote>"
            f'<p class="muted">Page {p.page}, {escape(p.reason)}.</p>'
            for p in result.hidden
        )
        found.append(
            '<section class="notice"><h2>This invoice contains text that people cannot see</h2>'
            f"{passages}<p>It was not sent to the AI and did not change the result. The picture of "
            "the invoice shows it in red. Text like this can be an attempt to trick software, so "
            "ask the supplier about it.</p></section>"
        )
    if result.differences:
        rows = "".join(
            f'<tr><th scope="row">{escape(d.field)}</th><td class="num">{escape(d.printed)}</td>'
            f'<td class="num">{escape(d.inside)}</td></tr>'
            for d in result.differences
        )
        found.append(
            '<section class="notice"><h2>The data inside this e-invoice is different</h2>'
            "<p>Accounting software books the data inside the file, not what is printed.</p>"
            '<table class="plain"><thead><tr><th scope="col">Value</th><th scope="col">Printed</th>'
            f'<th scope="col">Inside the file</th></tr></thead><tbody>{rows}</tbody></table>'
            "</section>"
        )
    if result.e_invoice == "unreadable":
        found.append(
            '<section class="notice"><h2>The data inside this e-invoice cannot be read</h2>'
            "<p>Only the printed page was checked. Ask the supplier for a new file before you book "
            "this invoice with software.</p></section>"
        )
    if result.reading.problems:
        items = "".join(f"<li>{escape(problem)}</li>" for problem in result.reading.problems)
        found.append(
            f'<section class="notice"><h2>Please check this yourself</h2><ul>{items}</ul></section>'
        )
    return found


def page_picture(picture: bytes, run: Run, number: int) -> str:
    marks, legend = [], ""
    if run.result:
        circled = sum(
            line.status == "overcharged"
            and bool(line.line.place)
            and line.line.place.page == number
            for line in run.result.lines
        )
        if circled:
            marks.append(f"{'line' if circled == 1 else 'lines'} above the agreed price circled")
            legend += ". Circled: above the agreed price"
        if any(passage.page == number for passage in run.result.hidden):
            marks.append("hidden text framed")
            legend += ". Framed: hidden text"
    description = ", ".join([f"Page {number} of the invoice", *marks])
    source = f"data:image/png;base64,{b64encode(picture).decode()}"
    return (
        f'<figure><img src="{source}" alt="{description}">'
        f"<figcaption>{escape(run.file_name)}, page {number}{legend}</figcaption></figure>"
    )


def lines(result: InvoiceResult) -> str:
    return f'<ul class="lines">{"".join(_line(line) for line in result.lines)}</ul>'


def _line(result: LineResult) -> str:
    line = result.line
    counted = line.unit in ("", "piece", "flat")
    billed = _amount(line.total)
    if line.quantity is not None and line.unit_price is not None:
        quantity = plain(line.quantity) if counted else _count(line.quantity, line.unit)
        billed += f"<small>{escape(quantity)} × {euros(line.unit_price)}</small>"
    agreed = _amount(result.expected_total)
    if result.agreed_price:
        per = "each" if counted else f"per {line.unit}"
        agreed += f"<small>{euros(result.agreed_price)} {escape(per)}</small>"
    clauses = "".join(
        f'<div class="clause"><b>Contract, section {escape(c.id)}: {escape(c.title)}</b>'
        f"<q>{escape(c.wording)}</q></div>"
        for c in result.clauses
    )
    difference = _amount(result.difference)
    return (
        f'<li><div class="line-head"><h3>{escape(line.description)}</h3>{badge(result.status)}</div>'
        f'<dl class="sums num"><div><dt>Billed</dt><dd>{billed}</dd></div>'
        f"<div><dt>Agreed</dt><dd>{agreed}</dd></div>"
        f'<div><dt>Difference</dt><dd class="{result.status if result.difference else ""}">'
        f"{difference}</dd></div></dl>"
        f"<div>{escape(result.explanation)}</div>{clauses}</li>"
    )


def history(runs: list[RunSummary]) -> str:
    rows = "".join(_history_row(run) for run in runs)
    return (
        '<table class="plain num history"><thead><tr><th scope="col">Invoice</th>'
        '<th scope="col" class="wide-screen">Checked</th>'
        '<th scope="col" class="wide-screen sum">Total</th><th scope="col">Result</th>'
        '<th scope="col">Decision</th><th scope="col" class="wide-screen">Duration</th></tr></thead>'
        f"<tbody>{rows}</tbody></table>"
    )


def _history_row(run: RunSummary) -> str:
    name = f"{run.supplier} {run.invoice_number}".strip() or run.file_name
    if run.verdict:
        text = f"{euros(run.overcharge)} too much" if run.overcharge else None
        result = badge(run.verdict, text)
    else:
        result = "Stopped" if run.problem else "Not finished"
    total = euros(run.gross_total) if run.gross_total is not None else "–"
    decision = DECISIONS[run.decision] if run.decision else "Open" if run.verdict else "–"
    started = moment(run.started_at)
    took = duration(run.seconds)
    return (
        f'<tr><td><a href="/?run={escape(run.id)}" target="_self">{escape(name)}</a>'
        f'<span class="small-screen">{started}, {took}</span></td><td class="wide-screen">{started}</td>'
        f'<td class="wide-screen sum">{total}</td><td>{result}</td><td>{decision}</td>'
        f'<td class="wide-screen">{took}</td></tr>'
    )


def decided(run: Run) -> str:
    if not run.decision or not run.decided_at:
        return ""
    done = DECISIONS[run.decision].lower()
    return (
        f'<p class="decided" role="status">You {done} this invoice on {moment(run.decided_at)}.</p>'
    )


def day(value) -> str:
    return f"{value.day} {value:%B %Y}"


def moment(value: datetime) -> str:
    local = value.astimezone()
    return f"{local.day} {local:%b %Y, %H:%M}"


def duration(seconds: float | None) -> str:
    if seconds is None:
        return "–"
    return _count(max(1, round(seconds)), "second")


def _amount(value: Decimal | None) -> str:
    return "–" if value is None else euros(value)


def _count(number: Decimal | int, word: str) -> str:
    return f"{plain(Decimal(number))} {word}{'' if number == 1 else 's'}"
