"""Compares one invoice line with the contract clause the AI model pointed at.

The model only points: clause, wording, price. Here the wording is looked up in the contract
and the price in the wording. If anything is not there, a person has to look. All amounts are
calculated here, with exact decimal numbers.
"""

import re
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from invoice_check.contracts import Clause, Contract
from invoice_check.money import CENT, cents, euros, plain
from invoice_check.printed import (
    find_number,
    find_percent,
    parse_number,
    printed_numbers,
    unit_name,
    units_in,
)
from invoice_check.reading import AiAnswer, Answer, InvoiceLine

SHORTEST_QUOTE = 4  # words
# An invoice often leaves out the unit when it counts pieces.
COUNTED = {"", "piece", "flat"}
KIND_WORDS = {
    "discount": ("discount", "reduction", "reduced", "rebate"),
    "surcharge": ("surcharge", "supplement", "increase"),
}
# What a clause has to say before a charge is refused completely.
REFUSALS = {
    "included": r"\b(included|includes|free of charge|no extra)\b",
    "not_allowed": r"\b(not|no|never)\b.*\b(accept|allow|permit|charge|bill|pay|paid)",
}
FROM_QUANTITY = re.compile(r"\b(?:from|at least|more than|over|above)\s+(\d[\d.,]*)", re.IGNORECASE)


class AiAdjustment(AiAnswer):
    """A discount or surcharge in percent."""

    kind: Answer = ""
    percent: Answer = ""
    from_quantity: Answer = ""
    clause_id: Answer = ""
    quote: Answer = ""


class AiMatch(AiAnswer):
    line: int
    clause_id: Answer = ""
    quote: Answer = ""
    rule: Answer = ""
    price: Answer = ""
    unit: Answer = ""
    adjustment: AiAdjustment | None = None


class ClauseWording(BaseModel):
    id: str
    title: str
    wording: str


class LineResult(BaseModel):
    line: InvoiceLine
    status: Literal["ok", "overcharged", "person"]
    explanation: str
    agreed_price: Decimal | None = None
    expected_total: Decimal | None = None
    difference: Decimal | None = None
    clauses: list[ClauseWording] = []


class _Unconfirmed(Exception):
    """The answer of the AI model does not hold up. The message is for a person."""


def compare(line: InvoiceLine, match: AiMatch | None, contract: Contract | None) -> LineResult:
    """Whether this line costs what was agreed. When in doubt, a person decides."""
    if line.problem:
        return _person(line, line.problem)
    if contract is None:
        return _person(line, "There is no contract to compare this line with.")
    if line.total is None or line.total <= 0:
        return _person(
            line, "This line has no positive amount, for example because it is a credit."
        )
    if match is None or match.rule == "no_rule":
        return _person(line, "The contract has no clear rule for this line.")
    try:
        return _compare(line, line.total, match, contract)
    except _Unconfirmed as problem:
        return _person(line, str(problem))


def _compare(line: InvoiceLine, total: Decimal, match: AiMatch, contract: Contract) -> LineResult:
    clause, quote = _find_wording(match.clause_id, match.quote, contract)
    clauses = [_wording(clause, quote)]

    if match.rule in REFUSALS:
        if not re.search(REFUSALS[match.rule], clauses[0].wording, re.IGNORECASE) or "EUR" in quote:
            raise _Unconfirmed("The contract does not clearly say that this cannot be charged.")
        reason = (
            "The contract says this is included in the price, so it cannot be charged extra."
            if match.rule == "included"
            else "The contract does not allow this charge."
        )
        return LineResult(
            line=line,
            status="overcharged",
            explanation=reason,
            agreed_price=Decimal(0),
            expected_total=Decimal(0),
            difference=cents(total),
            clauses=clauses,
        )
    if match.rule not in ("fixed_price", "maximum_price"):
        raise _Unconfirmed("The contract has no clear rule for this line.")

    price = find_number(match.price, printed_numbers(quote, "."))
    if price is None:
        raise _Unconfirmed("The agreed price could not be confirmed in the contract.")
    unit = _agreed_unit(match.unit, quote)
    same_unit = line.unit == unit or {line.unit, unit} <= COUNTED
    if not same_unit and not (unit == "flat" and f"per {line.unit}" in quote.lower()):
        raise _Unconfirmed(
            f"The invoice charges {_per(line.unit) or 'without a unit'}, "
            f"the contract {_per(unit) or 'without a unit'}."
        )
    if (line.quantity is None and unit not in COUNTED) or line.quantity == 0:
        raise _Unconfirmed("The invoice does not say how much was delivered.")
    quantity = line.quantity if line.quantity is not None else Decimal(1)
    if unit == "flat" and quantity > 1:
        raise _Unconfirmed(
            f"The contract has one flat price, but the invoice charges it {plain(quantity)} times."
        )

    percent, extra = _confirm_adjustment(match.adjustment, quantity, contract)
    if extra is None and _discount_applies(clause, quantity):
        raise _Unconfirmed("The contract has a discount here that may apply. Please check it.")
    if extra and extra.id != clause.id:
        clauses.append(extra)
    elif extra:
        clauses[0].wording = _join(clauses[0].wording, extra.wording)

    agreed = price.value * (100 + percent) / 100
    unit_price = line.unit_price if line.unit_price is not None else total / quantity
    if match.rule == "maximum_price":
        expected = cents(min(unit_price, agreed) * quantity)
    else:
        expected = cents(agreed * quantity)
    difference = cents(total) - expected
    return LineResult(
        line=line,
        status="overcharged" if difference >= CENT else "ok",
        explanation=_explain(line, total, unit_price, quantity, agreed, unit, percent, match.rule),
        agreed_price=agreed.normalize() + 0,
        expected_total=expected,
        difference=max(difference, Decimal(0)),
        clauses=clauses,
    )


def _explain(
    line: InvoiceLine,
    total: Decimal,
    unit_price: Decimal,
    quantity: Decimal,
    agreed: Decimal,
    unit: str,
    percent: Decimal,
    rule: str,
) -> str:
    per = f" {_per(unit)}" if unit not in COUNTED else ""
    parts = []
    if percent:
        kind = "discount" if percent < 0 else "surcharge"
        parts.append(
            f"With the agreed {plain(abs(percent))}% {kind}, the price is {euros(agreed)}{per}."
        )
    if unit_price - agreed >= CENT / 100:
        word = "allows at most" if rule == "maximum_price" else "says"
        contract = "" if percent else f", the contract {word} {euros(agreed)}"
        parts.append(f"The invoice charges {euros(unit_price)}{per}{contract}.")
    elif rule == "maximum_price":
        parts.append(f"Within the agreed maximum of {euros(agreed)}{per}.")
    elif cents(unit_price * quantity) < cents(agreed * quantity):
        parts.append(f"The invoice charges less than the agreed {euros(agreed)}{per}.")
    elif not percent:
        parts.append(f"Same price as in the contract, {euros(agreed)}{per}.")
    if line.unit_price is not None and abs(cents(unit_price * quantity) - total) >= CENT:
        parts.append(
            f"The calculation is wrong: {plain(quantity)} × {euros(unit_price)} is "
            f"{euros(cents(unit_price * quantity))}, not {euros(total)}."
        )
    return " ".join(parts)


def _confirm_adjustment(
    adjustment: AiAdjustment | None, quantity: Decimal, contract: Contract
) -> tuple[Decimal, ClauseWording | None]:
    """The discount (negative) or surcharge in percent that applies to this quantity."""
    if adjustment is None or adjustment.kind in ("", "none") or not adjustment.percent.strip():
        return Decimal(0), None
    clause, quote = _find_wording(adjustment.clause_id, adjustment.quote, contract)
    percent = find_percent(adjustment.percent, quote)
    words = KIND_WORDS.get(adjustment.kind, ())
    if percent is None or not any(word in quote.lower() for word in words):
        raise _Unconfirmed("The discount or surcharge could not be confirmed in the contract.")
    if adjustment.from_quantity.strip():
        least = find_number(adjustment.from_quantity, printed_numbers(quote, "."))
        if least is None:
            raise _Unconfirmed("The quantity for the discount or surcharge could not be confirmed.")
        if quantity < least.value:
            return Decimal(0), None
    elif not _enough(quantity, _wording(clause, quote).wording):
        raise _Unconfirmed("It is not clear from which quantity the discount or surcharge applies.")
    return -percent if adjustment.kind == "discount" else percent, _wording(clause, quote)


def _discount_applies(clause: Clause, quantity: Decimal) -> bool:
    """Whether the clause itself has a discount in percent for this quantity."""
    return any(
        "%" in sentence
        and any(word in sentence.lower() for word in KIND_WORDS["discount"])
        and _enough(quantity, sentence)
        for sentence in _sentences(clause)
    )


def _enough(quantity: Decimal, sentence: str) -> bool:
    """Whether the quantity reaches the one in the sentence, if there is one."""
    stated = FROM_QUANTITY.search(sentence)
    least = parse_number(stated.group(1).rstrip(".,"), ".") if stated else None
    return least is None or quantity >= least


def _sentences(clause: Clause) -> list[str]:
    return re.split(r"(?<=[.!?])\s+(?=[A-Z])", clause.text)


def _find_wording(clause_id: str, quote: str, contract: Contract) -> tuple[Clause, str]:
    """The clause and the quoted words as they stand in the contract."""
    clause = contract.clause(clause_id.strip())
    words = re.findall(r"\w+", quote)
    if clause and len(words) >= SHORTEST_QUOTE:
        found = re.search(
            r"\b" + r"\W+".join(map(re.escape, words)) + r"\b", clause.text, re.IGNORECASE
        )
        if found:
            return clause, clause.text[found.start() : found.end() + 2]
    raise _Unconfirmed("The matching clause could not be confirmed in the contract.")


def _wording(clause: Clause, quote: str) -> ClauseWording:
    """Shows the whole sentences around the quoted words."""
    start = clause.text.find(quote)
    end = start + len(quote.rstrip(" ."))
    shown, position = [], 0
    for sentence in _sentences(clause):
        begin = clause.text.find(sentence, position)
        position = begin + len(sentence)
        if begin < end and position > start:
            shown.append(sentence)
    return ClauseWording(id=clause.id, title=clause.title, wording=" ".join(shown))


def _join(one: str, other: str) -> str:
    return one if other in one else f"{one} {other}"


def _agreed_unit(answer: str, quote: str) -> str:
    unit = unit_name(answer)
    if unit in units_in(quote) or (
        unit and re.search(rf"\b{re.escape(unit)}\b", quote, re.IGNORECASE)
    ):
        # "a flat fee of EUR 120.00 per order" is a flat price, whichever name the AI picked
        return "flat" if units_in(quote) == {"flat"} else unit
    if not unit and not units_in(quote):
        return ""
    raise _Unconfirmed("The unit of the agreed price could not be confirmed in the contract.")


def _per(unit: str) -> str:
    return {"": "", "flat": "a flat price"}.get(unit, f"per {unit}")


def _person(line: InvoiceLine, explanation: str) -> LineResult:
    return LineResult(line=line, status="person", explanation=explanation)
