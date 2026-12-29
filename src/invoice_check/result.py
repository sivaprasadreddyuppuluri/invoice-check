"""Puts the findings about one invoice together into one result."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from invoice_check.contracts import Contract
from invoice_check.einvoice import (
    PrintedInvoice,
    PrintedLine,
    UnreadableData,
    differences,
    invoice_data,
    printed_ibans,
    read_data,
)
from invoice_check.money import euros
from invoice_check.pdf_reader import InvoicePdf
from invoice_check.reading import Reading
from invoice_check.rules import AiMatch, LineResult, compare


class HiddenPassage(BaseModel):
    page: int
    text: str
    reason: str


class ValueDifference(BaseModel):
    field: str
    printed: str
    inside: str


class InvoiceResult(BaseModel):
    verdict: Literal["ok", "overcharged", "person"]
    overcharge: Decimal
    reading: Reading
    lines: list[LineResult]
    hidden: list[HiddenPassage]
    e_invoice: Literal["none", "same", "different", "unreadable"]
    differences: list[ValueDifference]


def build_result(
    pdf: InvoicePdf, reading: Reading, matches: list[AiMatch], contract: Contract | None
) -> InvoiceResult:
    by_line = {match.line: match for match in reversed(matches)}
    lines = [compare(line, by_line.get(line.number), contract) for line in reading.lines]
    credit = -sum(
        (line.total for line in reading.lines if line.total and line.total < 0), Decimal(0)
    )
    if credit:
        lines = [_with_credit(line, credit) for line in lines]
    hidden = [HiddenPassage(page=h.page, text=h.text, reason=h.reason) for h in pdf.hidden]
    e_invoice, found = _compare_data(pdf, reading)

    if any(line.status == "overcharged" for line in lines):
        verdict = "overcharged"
    elif (
        any(line.status == "person" for line in lines)
        or reading.problems
        or hidden
        or e_invoice in ("different", "unreadable")
    ):
        verdict = "person"
    else:
        verdict = "ok"
    return InvoiceResult(
        verdict=verdict,
        overcharge=sum(
            (line.difference or Decimal(0) for line in lines if line.status == "overcharged"),
            Decimal(0),
        ),
        reading=reading,
        lines=lines,
        hidden=hidden,
        e_invoice=e_invoice,
        differences=found,
    )


def _with_credit(line: LineResult, credit: Decimal) -> LineResult:
    """A supplier may grant the agreed discount as a line of its own. Only a person can tell."""
    if line.status != "overcharged":
        return line
    note = f"The invoice also has a credit of {euros(credit)}, which may belong to this line."
    return line.model_copy(update={"status": "person", "explanation": f"{line.explanation} {note}"})


def _compare_data(
    pdf: InvoicePdf, reading: Reading
) -> tuple[Literal["none", "same", "different", "unreadable"], list[ValueDifference]]:
    xml = invoice_data(pdf.attachments)
    if xml is None:
        return "none", []
    try:
        data = read_data(xml)
    except UnreadableData:
        return "unreadable", []
    printed = PrintedInvoice(
        number=reading.invoice_number,
        issued=reading.invoice_date,
        net=reading.net_total,
        gross=reading.gross_total,
        ibans=printed_ibans(pdf.text, data.ibans),
        lines=[PrintedLine(line.quantity, line.unit_price, line.total) for line in reading.lines],
    )
    found = [
        ValueDifference(field=d.field, printed=d.printed, inside=d.inside)
        for d in differences(data, printed)
    ]
    return ("different" if found else "same"), found
