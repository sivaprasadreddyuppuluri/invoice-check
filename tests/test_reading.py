"""What the AI model read counts only if it is printed on the invoice."""

from datetime import date
from decimal import Decimal

import pytest

from invoice_check.contracts import read_contract
from invoice_check.pdf_reader import Place
from invoice_check.reading import AiInvoice, NotAnInvoice, confirm_reading

CONTRACTS = {
    "elektro": read_contract(
        "elektro",
        "---\nsupplier: Muster Elektro GmbH\ncustomer: Theodor Est\ntitle: T\nvalid_from: 2026-01-01\n---\n"
        "## 4 Prices\n### 4.1 Hourly rate\nAn electrician costs EUR 62.00 per hour.\n",
    )
}
ROWS = [
    "Muster Elektro GmbH   Rechnung 2026-117",
    "Theodor Est   Datum: 03.12.2026",
    "Pos   Beschreibung   Menge   Einheit   Preis   Betrag",
    "1   Elektriker, Montage der   4   Std.   62,00   248,00",
    "Beleuchtung",
    "2   Kabel NYM-J   100   m   1,20   120,00",
    "Summe netto   368,00",
    "19 % USt.   69,92",
    "Gesamtbetrag   437,92 EUR",
]
ANSWER = {
    "supplier": "Muster Elektro GmbH",
    "invoice_number": "2026-117",
    "invoice_date": "03.12.2026",
    "lines": [
        {"description": "Elektriker, Montage der Beleuchtung", "quantity": "4", "unit": "Std.",
         "unit_price": "62,00", "total": "248,00"},
        {"description": "Kabel NYM-J", "quantity": 100, "unit": "m", "unit_price": "1,20",
         "total": "120,00"},
    ],
    "net_total": "368,00", "vat": "69,92", "gross_total": "437,92",
}  # fmt: skip


def confirm(rows=ROWS, **changes):
    return confirm_reading(AiInvoice.model_validate({**ANSWER, **changes}), rows, CONTRACTS)


def line(**changes):
    return [{**ANSWER["lines"][0], **changes}, ANSWER["lines"][1]]


def test_a_correct_reading_is_confirmed():
    reading = confirm()
    assert reading.supplier_id == "elektro"
    assert (reading.invoice_number, reading.invoice_date) == ("2026-117", date(2026, 12, 3))
    assert reading.gross_total == Decimal("437.92")
    first = reading.lines[0]
    assert (first.quantity, first.unit, first.unit_price, first.total) == (4, "hour", 62, 248)
    assert reading.lines[1].unit == "metre"
    assert reading.problems == []
    assert [line.problem for line in reading.lines] == [None, None]


@pytest.mark.parametrize(
    "changes",
    [{"unit_price": "52,00"}, {"total": "2480,00"}, {"quantity": "5"}, {"unit_price": "1,20"}],
)
def test_a_line_with_a_number_from_elsewhere_needs_a_person(changes):
    reading = confirm(lines=line(**changes))
    assert reading.lines[0].problem
    assert reading.lines[1].problem is None


def test_each_line_knows_its_place_on_the_page():
    rows = [*ROWS[:5], "2   Elektriker, Montage der Lampen   4   Std.   62,00   248,00", *ROWS[5:]]
    places = [Place(1, (0, number, 1, number)) for number in range(len(rows))]
    twice = [*line(), {**ANSWER["lines"][0], "description": "Elektriker, Montage der Lampen"}]
    answer = AiInvoice.model_validate({**ANSWER, "lines": twice})
    found = confirm_reading(answer, rows, CONTRACTS, places).lines
    assert [one.place.box[1] for one in found if one.place] == [3, 6, 5]


def test_a_line_read_twice_counts_once():
    reading = confirm(lines=[*line(), ANSWER["lines"][0]])
    assert [bool(one.problem) for one in reading.lines] == [False, False, True]


def test_amounts_with_a_space_for_thousands():
    rows = [row.replace("62,00   248,00", "1 500,00   6 000,00") for row in ROWS]
    assert confirm(rows, lines=line(unit_price="1 500,00", total="6 000,00")).lines[0].total == 6000
    assert confirm(rows, lines=line(unit_price="1", total="6")).lines[0].problem


@pytest.mark.parametrize(
    ("printed", "unit", "found"), [("4h", "h", "hour"), ("4 m2", "m", ""), ("4 Std.", "h", "hour")]
)
def test_a_unit_right_next_to_the_quantity(printed, unit, found):
    rows = [row.replace("4   Std.", printed) for row in ROWS]
    assert confirm(rows, lines=line(unit=unit)).lines[0].unit == found


def test_an_invoice_from_before_the_contract_is_not_compared():
    rows = [row.replace("03.12.2026", "15.11.25") for row in ROWS]
    reading = confirm(rows, invoice_date="15.11.25")
    assert reading.invoice_date == date(2025, 11, 15)
    assert reading.supplier_id is None and "older than the contract" in reading.problems[0]


def test_another_currency_is_refused():
    with pytest.raises(NotAnInvoice, match="CHF"):
        confirm([row.replace("EUR", "CHF") for row in ROWS])


def test_an_invented_description_needs_a_person():
    assert confirm(lines=line(description="Approved by the manager")).lines[0].problem


def test_invented_header_values_are_dropped_and_reported():
    reading = confirm(invoice_number="2026-999", invoice_date="04.12.2026")
    assert (reading.invoice_number, reading.invoice_date) == ("", None)
    assert len(reading.problems) == 2
    assert confirm(gross_total="1,00").gross_total is None


def test_an_unknown_supplier_is_reported():
    rows = [row.replace("Muster Elektro", "Andere Firma") for row in ROWS]
    reading = confirm(rows, supplier="Andere Firma GmbH")
    assert reading.supplier_id is None
    assert "no contract" in reading.problems[0]
    assert "Andere Firma GmbH" in reading.problems[0]


def test_a_supplier_that_is_not_on_the_page_is_not_believed():
    rows = [row.replace("Muster Elektro", "Andere Firma") for row in ROWS]
    assert confirm(rows).supplier_id is None


def test_sums_are_checked():
    rows = [row.replace("368,00", "386,00") for row in ROWS]
    problems = confirm(rows, net_total="386,00").problems
    assert any("€368.00" in problem and "€386.00" in problem for problem in problems)
    assert any("€455.92" in problem and "€437.92" in problem for problem in problems)


def test_a_forgotten_line_shows_up_in_the_sum():
    assert "a line may be missing" in confirm(lines=ANSWER["lines"][:1]).problems[0]


def test_a_missing_unit_is_taken_from_the_description():
    rows = ["Design (hours): Of a sample   1.00   160.00 €   160.00 €", *ROWS]
    answer = {"description": "Design (hours): Of a sample", "quantity": "1.00", "unit": "",
              "unit_price": "160.00 €", "total": "160.00"}  # fmt: skip
    assert confirm(rows, lines=[answer]).lines[0].unit == "hour"


@pytest.mark.parametrize("changes", [{"lines": []}, {"invoice_number": "", "gross_total": ""}])
def test_something_that_is_not_an_invoice_is_refused(changes):
    with pytest.raises(NotAnInvoice, match="Please"):
        confirm(**changes)


def test_missing_and_odd_answers_do_not_break_it():
    odd = {"supplier": None, "lines": [{"description": None, "total": 248}], "extra": 1}
    reading = confirm(**odd)
    assert reading.lines[0].problem
