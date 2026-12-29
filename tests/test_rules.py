"""The comparison: five kinds of rule, discounts, surcharges, and what the AI may not do."""

from decimal import Decimal

import pytest

from invoice_check.contracts import read_contract
from invoice_check.reading import InvoiceLine
from invoice_check.rules import AiMatch, compare

CONTRACT = read_contract(
    "elektro",
    """---
supplier: Muster Elektro GmbH
customer: Theodor Est
title: T
valid_from: 2026-01-01
---
## 4 Prices
### 4.1 Hourly rate
An electrician costs EUR 62.00 per hour. An assistant costs EUR 44.00 per hour.
### 4.2 Work at night
For work between 20:00 and 6:00, a surcharge of 50 % applies to the hourly rate.
### 4.3 Cable
Cable costs EUR 1.20 per metre. From 100 metres of one order, a discount of 10 % applies.
### 4.4 Travel
Travel to the customer is included in the hourly rate.
### 4.5 Fuel
Surcharges for fuel or energy are not accepted.
### 4.6 Lift
A lift can be rented for the actual cost, but at most EUR 180.00 per day.
### 4.7 Safety test
The safety test costs a flat fee of EUR 120.00 per order.
""",
)
HOURLY = {
    "clause_id": "4.1",
    "quote": "An electrician costs EUR 62.00 per hour",
    "rule": "fixed_price",
    "price": "62.00",
    "unit": "hour",
}
NIGHT = {"kind": "surcharge", "percent": "50", "clause_id": "4.2",
         "quote": "a surcharge of 50 % applies to the hourly rate"}  # fmt: skip
CABLE = {
    "clause_id": "4.3",
    "quote": "Cable costs EUR 1.20 per metre.",
    "rule": "fixed_price",
    "price": "1.20",
    "unit": "metre",
    "adjustment": {"kind": "discount", "percent": "10 %", "from_quantity": "100",
                   "clause_id": "4.3",
                   "quote": "From 100 metres of one order, a discount of 10 % applies."},
}  # fmt: skip


def billed(quantity, unit, price, total, **more):
    return InvoiceLine(
        number=1,
        description="Work",
        quantity=None if quantity is None else Decimal(str(quantity)),
        unit=unit,
        unit_price=None if price is None else Decimal(str(price)),
        total=None if total is None else Decimal(str(total)),
        **more,
    )


def check(line, match):
    return compare(line, AiMatch.model_validate({"line": 1, **match}), CONTRACT)


def test_the_agreed_price_matches():
    result = check(billed(4, "hour", 62, 248), HOURLY)
    assert (result.status, result.agreed_price, result.expected_total) == ("ok", 62, 248)
    assert result.difference == 0
    assert result.clauses[0].id == "4.1"
    assert result.clauses[0].title == "Hourly rate"
    assert result.clauses[0].wording == "An electrician costs EUR 62.00 per hour."


def test_too_high_a_price_shows_billed_agreed_and_difference():
    result = check(billed(4, "hour", 72, 288), HOURLY)
    assert (result.status, result.agreed_price, result.difference) == ("overcharged", 62, 40)
    assert "€72.00 per hour" in result.explanation and "€62.00" in result.explanation


def test_wrong_arithmetic_is_found():
    result = check(billed(4, "hour", 62, 284), HOURLY)
    assert (result.status, result.expected_total, result.difference) == ("overcharged", 248, 36)
    assert "4 × €62.00 is €248.00" in result.explanation


def test_less_than_agreed_is_fine():
    result = check(billed(4, "hour", 60, 240), HOURLY)
    assert (result.status, result.difference) == ("ok", 0)
    assert "less" in result.explanation


@pytest.mark.parametrize(
    ("quantity", "price", "total", "status", "difference"),
    [
        (100, "1.20", "120.00", "overcharged", "12.00"),
        (100, "1.08", "108.00", "ok", "0"),
        (99, "1.20", "118.80", "ok", "0"),
    ],
)
def test_a_discount_applies_from_its_quantity(quantity, price, total, status, difference):
    result = check(billed(quantity, "metre", price, total), CABLE)
    assert (result.status, result.difference) == (status, Decimal(difference))
    assert len(result.clauses) == 1


def test_an_agreed_surcharge_is_allowed():
    match = {**HOURLY, "adjustment": NIGHT}
    assert check(billed(2, "hour", 93, 186), match).status == "ok"
    more = check(billed(2, "hour", 100, 200), match)
    assert (more.status, more.agreed_price, more.difference) == ("overcharged", 93, 14)
    assert [clause.id for clause in more.clauses] == ["4.1", "4.2"]


@pytest.mark.parametrize(
    ("clause_id", "quote", "rule"),
    [
        ("4.4", "Travel to the customer is included in the hourly rate", "included"),
        ("4.5", "Surcharges for fuel or energy are not accepted", "not_allowed"),
    ],
)
def test_charges_that_should_not_be_there(clause_id, quote, rule):
    match = {"clause_id": clause_id, "quote": quote, "rule": rule}
    result = check(billed(1, "flat", 45, 45), match)
    assert (result.status, result.agreed_price, result.difference) == ("overcharged", 0, 45)


@pytest.mark.parametrize(
    ("price", "status", "difference"), [(150, "ok", 0), (180, "ok", 0), (210, "overcharged", 60)]
)
def test_a_maximum_price_is_a_ceiling(price, status, difference):
    match = {"clause_id": "4.6", "quote": "at most EUR 180.00 per day", "rule": "maximum_price",
             "price": "180.00", "unit": "day"}  # fmt: skip
    result = check(billed(2, "day", price, 2 * price), match)
    assert (result.status, result.difference) == (status, difference)


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"rule": "no_rule"}, id="no rule"),
        pytest.param({"rule": "something else"}, id="unknown rule"),
        pytest.param({"clause_id": "9.9"}, id="clause does not exist"),
        pytest.param({"clause_id": "4.3"}, id="quote from another clause"),
        pytest.param({"quote": "An electrician costs EUR 72.00 per hour"}, id="changed quote"),
        pytest.param({"quote": "per hour"}, id="quote too short"),
        pytest.param({"price": "72.00"}, id="price not in the quote"),
        pytest.param({"price": "44.00"}, id="price from the next sentence"),
        pytest.param({"unit": "day"}, id="unit not in the quote"),
        pytest.param({"adjustment": {**NIGHT, "percent": "80"}}, id="invented percentage"),
        pytest.param({"adjustment": {**NIGHT, "kind": "discount"}}, id="surcharge as discount"),
        pytest.param({"adjustment": {**NIGHT, "from_quantity": "7"}}, id="invented threshold"),
    ],
)
def test_what_cannot_be_confirmed_goes_to_a_person_without_an_agreed_price(changes):
    result = check(billed(4, "hour", 62, 248), {**HOURLY, **changes})
    assert result.status == "person"
    assert result.agreed_price is None and result.difference is None
    assert result.explanation


@pytest.mark.parametrize("rule", ["included", "not_allowed"])
@pytest.mark.parametrize(
    ("clause_id", "quote"),
    [
        ("4.1", "An electrician costs EUR 62.00 per hour"),
        ("4.2", "a surcharge of 50 % applies to the hourly rate"),
    ],
)
def test_a_charge_is_only_refused_if_the_contract_says_so(rule, clause_id, quote):
    match = {"clause_id": clause_id, "quote": quote, "rule": rule}
    assert check(billed(4, "hour", 62, 248), match).status == "person"


@pytest.mark.parametrize("adjustment", [None, {"kind": "none"}, {"kind": "discount"}])
def test_a_discount_the_ai_left_out_is_noticed(adjustment):
    match = {**CABLE, "adjustment": adjustment}
    forgotten = check(billed(100, "metre", "1.20", "120.00"), match)
    assert forgotten.status == "person" and "discount" in forgotten.explanation
    assert check(billed(99, "metre", "1.20", "118.80"), match).status == "ok"


def test_a_quantity_the_ai_left_out_does_not_make_the_discount_apply():
    match = {**CABLE, "adjustment": {**CABLE["adjustment"], "from_quantity": ""}}
    assert check(billed(99, "metre", "1.20", "118.80"), match).status == "person"
    assert check(billed(100, "metre", "1.20", "120.00"), match).difference == 12


def test_a_flat_price_is_not_multiplied():
    match = {"clause_id": "4.7", "quote": "The safety test costs a flat fee of EUR 120.00",
             "rule": "fixed_price", "price": "120.00", "unit": "flat"}  # fmt: skip
    assert check(billed(1, "flat", 120, 120), match).status == "ok"
    more = check(billed(3, "piece", 120, 360), match)
    assert more.status == "person" and "3 times" in more.explanation


@pytest.mark.parametrize("ai_says", ["flat", "order", "per order"])
@pytest.mark.parametrize("invoice_says", ["flat", "piece", "order", ""])
def test_a_flat_fee_per_order_has_two_names(ai_says, invoice_says):
    match = {"clause_id": "4.7", "quote": "The safety test costs a flat fee of EUR 120.00 per order.",
             "rule": "fixed_price", "price": "120.00", "unit": ai_says}  # fmt: skip
    assert check(billed(1, invoice_says, 120, 120), match).status == "ok"
    assert check(billed(1, invoice_says, 130, 130), match).difference == 10
    assert check(billed(1, "hour", 120, 120), match).status == "person"


def test_different_units_are_not_compared():
    result = check(billed(1, "day", 496, 496), HOURLY)
    assert result.status == "person"
    assert "per day" in result.explanation and "per hour" in result.explanation


def test_a_missing_quantity_counts_only_for_flat_prices():
    assert check(billed(None, "hour", 62, 62), HOURLY).status == "person"
    assert check(billed(0, "hour", None, 62), HOURLY).status == "person"
    match = {"clause_id": "4.5", "quote": "Surcharges for fuel or energy are not accepted",
             "rule": "not_allowed"}  # fmt: skip
    assert check(billed(None, "", None, 45), match).status == "overcharged"


def test_a_line_that_could_not_be_read_or_matched_needs_a_person():
    unread = billed(4, "hour", 62, 248, problem="Not found.")
    assert check(unread, HOURLY).explanation == "Not found."
    assert compare(billed(4, "hour", 62, 248), None, CONTRACT).status == "person"
    assert compare(billed(4, "hour", 62, 248), AiMatch(line=1), None).status == "person"
    assert check(billed(-1, "hour", 62, -62), HOURLY).status == "person"
