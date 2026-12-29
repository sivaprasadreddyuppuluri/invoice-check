"""Confirms what the AI model read from an invoice against the visible text of the page.

The model may misread, invent or be tricked. So every value has to be found on the page, and
the value used from here on is the printed one.
"""

import re
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict

from invoice_check.contracts import Contract, find_contract
from invoice_check.money import CENT, cents, euros
from invoice_check.pdf_reader import Place
from invoice_check.printed import (
    PrintedNumber,
    decimal_mark,
    find_date,
    find_number,
    other_currency,
    printed_numbers,
    unit_name,
)

MAX_LINES = 30

Answer = Annotated[str, BeforeValidator(lambda value: "" if value is None else value)]


class AiAnswer(BaseModel):
    """Lenient on purpose: a missing value becomes a question for a person, not a crash."""

    model_config = ConfigDict(coerce_numbers_to_str=True, extra="ignore")


class AiLine(AiAnswer):
    description: Answer = ""
    quantity: Answer = ""
    unit: Answer = ""
    unit_price: Answer = ""
    total: Answer = ""


class AiInvoice(AiAnswer):
    supplier: Answer = ""
    invoice_number: Answer = ""
    invoice_date: Answer = ""
    lines: list[AiLine] = []
    net_total: Answer = ""
    vat: Answer = ""
    gross_total: Answer = ""


class NotAnInvoice(Exception):
    """The file was readable, but it is not an invoice this version can check."""


class InvoiceLine(BaseModel):
    number: int
    description: str
    quantity: Decimal | None = None
    unit: str = ""
    unit_price: Decimal | None = None
    total: Decimal | None = None
    place: Place | None = None
    problem: str | None = None


class Reading(BaseModel):
    supplier: str
    supplier_id: str | None
    invoice_number: str
    invoice_date: date | None
    net_total: Decimal | None
    vat: Decimal | None
    gross_total: Decimal | None
    lines: list[InvoiceLine]
    problems: list[str]


def confirm_reading(
    answer: AiInvoice,
    rows: Sequence[str],
    contracts: dict[str, Contract],
    places: Sequence[Place] = (),
) -> Reading:
    """The parts of the answer that are really printed, and a list of what is not."""
    text = "\n".join(rows)
    mark = decimal_mark(text)
    numbers = printed_numbers(text, mark)
    problems: list[str] = []

    supplier = answer.supplier.strip()
    if not _printed(supplier, text):
        supplier = ""
    contract = find_contract(supplier, contracts) if supplier else None
    if not supplier:
        problems.append("The supplier could not be read from the invoice.")
    elif contract is None:
        problems.append(f"There is no contract with {supplier}, so prices cannot be compared.")

    invoice_number = answer.invoice_number.strip()
    if not _printed(invoice_number, text):
        invoice_number = ""
        problems.append("The invoice number could not be read from the invoice.")
    issued = find_date(answer.invoice_date, text)
    if issued is None:
        problems.append("The invoice date could not be read from the invoice.")
    elif contract and issued[1].isoformat() < contract.valid_from:
        problems.append(
            f"This invoice is older than the contract with {supplier}, which is valid from "
            f"{contract.valid_from}, so prices cannot be compared."
        )
        contract = None

    net = find_number(answer.net_total, numbers)
    vat = find_number(answer.vat, numbers)
    gross = find_number(answer.gross_total, numbers)
    if gross is None:
        problems.append("The total could not be read from the invoice.")

    if not answer.lines or (not invoice_number and gross is None):
        raise NotAnInvoice(
            "This does not look like an invoice: no lines, invoice number or total were found. "
            "Please upload a supplier invoice."
        )
    if currency := other_currency(text):
        raise NotAnInvoice(
            f"This invoice is in another currency ({currency}). Please check it by hand, this "
            "version only knows euros."
        )
    if len(answer.lines) > MAX_LINES:
        raise NotAnInvoice(
            f"This invoice has {len(answer.lines)} lines. Please check invoices with more than "
            f"{MAX_LINES} lines by hand, this version cannot."
        )

    lines: list[InvoiceLine] = []
    used: set[int] = set()
    for number, line in enumerate(answer.lines, 1):
        confirmed, row = _confirm_line(number, line, rows, mark, used)
        if row is not None:
            used.add(row)
            confirmed.place = places[row] if places else None
        lines.append(confirmed)
    reading = Reading(
        supplier=supplier,
        supplier_id=contract.supplier_id if contract else None,
        invoice_number=invoice_number,
        invoice_date=issued[1] if issued else None,
        net_total=_value(net),
        vat=_value(vat),
        gross_total=_value(gross),
        lines=lines,
        problems=problems,
    )
    reading.problems += _wrong_sums(reading)
    return reading


def _confirm_line(
    number: int, line: AiLine, rows: Sequence[str], mark: str | None, used: set[int]
) -> tuple[InvoiceLine, int | None]:
    """The numbers of one line have to be printed in the same row. Returns that row too."""
    description = " ".join(line.description.split())
    confirmed = InvoiceLine(number=number, description=description)
    if _share_printed(description, "\n".join(rows)) < 0.75:
        confirmed.description = f"Line {number}"
        confirmed.problem = "The description of this line could not be found on the invoice."
        return confirmed, None

    wanted = [text for text in (line.quantity, line.unit_price, line.total) if text.strip()]
    fitting = [
        index
        for index, row in enumerate(rows)
        if line.total.strip()
        and all(find_number(text, printed_numbers(row, mark)) for text in wanted)
    ]
    if not fitting:
        confirmed.problem = "The numbers of this line could not be found together on the invoice."
        return confirmed, None
    unused = [index for index in fitting if index not in used]
    if not unused:
        confirmed.problem = "This line was read more often than it is printed on the invoice."
        return confirmed, None
    # Two lines can have the same numbers. Then the row with the same words is the right one.
    best = max(unused, key=lambda i: (_share_printed(description, rows[i]), -i))
    here = printed_numbers(rows[best], mark)
    confirmed.quantity = _value(find_number(line.quantity, here))
    confirmed.unit_price = _value(find_number(line.unit_price, here))
    confirmed.total = _value(find_number(line.total, here))
    confirmed.unit = _confirm_unit(line.unit, f"{rows[best]}\n{description}", description)
    return confirmed, best


def _confirm_unit(answer: str, nearby: str, description: str) -> str:
    known = unit_name(answer)
    # "4h" is a quantity and a unit, "m2" is not the same as "m".
    words = re.findall(r"(?<![^\W\d_])[^\W\d_]+(?!\w)", nearby)
    if known and known in {unit_name(word) for word in words}:
        return known
    in_description = [unit_name(word) for word in re.findall(r"\(([^\W\d_]+)\)", description)]
    return in_description[0] if in_description else ""


def _wrong_sums(reading: Reading) -> list[str]:
    found = []
    amounts = [line.total for line in reading.lines if line.total is not None]
    billed = reading.net_total if reading.net_total is not None else reading.gross_total
    if billed is not None and len(amounts) == len(reading.lines):
        added = cents(sum(amounts, Decimal(0)))
        if abs(added - billed) >= CENT:
            found.append(
                f"The lines add up to {euros(added)}, but the invoice says {euros(billed)}. "
                "The sum is wrong or a line may be missing."
            )
    if None not in (reading.net_total, reading.vat, reading.gross_total):
        total = cents((reading.net_total or Decimal(0)) + (reading.vat or Decimal(0)))
        if reading.gross_total is not None and abs(total - reading.gross_total) >= CENT:
            found.append(
                f"Net total and VAT add up to {euros(total)}, but the invoice asks for "
                f"{euros(reading.gross_total)}."
            )
    return found


def _printed(wanted: str, text: str) -> bool:
    """Whether these words are on the page, in this order. Spacing does not matter."""
    words = re.findall(r"\w+", wanted.casefold())
    pattern = r"\b" + r"[\W_]*".join(map(re.escape, words)) + r"\b"
    return bool(words) and re.search(pattern, text.casefold()) is not None


def _share_printed(description: str, text: str) -> float:
    """How many of these words are in the text, from 0 to 1."""
    words = re.findall(r"\w+", description.casefold())
    printed = set(re.findall(r"\w+", text.casefold()))
    return sum(word in printed for word in words) / len(words) if words else 0


def _value(number: PrintedNumber | None) -> Decimal | None:
    return number.value if number else None
