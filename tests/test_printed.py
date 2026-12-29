"""Numbers, dates and units as invoices print them, in German and in English."""

from datetime import date
from decimal import Decimal

import pytest

from invoice_check.printed import (
    decimal_mark,
    find_date,
    find_number,
    find_percent,
    parse_date,
    parse_number,
    printed_numbers,
    unit_name,
    units_in,
)


@pytest.mark.parametrize(
    ("printed", "value"),
    [
        ("1.234,56", "1234.56"),
        ("1,234.56", "1234.56"),
        ("1'234.50", "1234.50"),
        ("1\u202f234,50", "1234.50"),
        ("0,79", "0.79"),
        ("0.025", "0.025"),
        ("160.0000", "160"),
        ("1.234.567,89", "1234567.89"),
        ("62", "62"),
        ("-100.00", "-100"),
        ("−100,00", "-100"),
        ("100,00-", "-100"),
        ("EUR 62.00", "62"),
        ("62,00 €", "62"),
    ],
)
def test_reads_german_and_english_numbers(printed, value):
    assert parse_number(printed) == Decimal(value)


@pytest.mark.parametrize("printed", ["", "n/a", "21.11.2020", "1.23.4", "12,34,56", "8" * 40])
def test_does_not_guess_when_it_is_not_a_number(printed):
    assert parse_number(printed) is None


def test_the_rest_of_the_document_decides_what_1_340_means():
    assert parse_number("1.340", decimal_mark=",") == Decimal(1340)
    assert parse_number("1.340", decimal_mark=".") == Decimal("1.340")
    assert decimal_mark("5 Tage 1.340,00 6.700,00 am 21.11.2020") == ","
    assert decimal_mark("5 days 1,340.00 6,700.00") == "."
    assert decimal_mark("no numbers here") is None


def test_numbers_are_found_whole_never_as_part_of_a_longer_one():
    numbers = printed_numbers("4 h at 162.00 is 648.00")
    assert find_number("162.00", numbers).value == Decimal(162)
    assert find_number("62.00", numbers) is None
    assert find_number("48.00", numbers) is None


def test_a_number_the_ai_rewrote_is_matched_by_value_and_returned_as_printed():
    numbers = printed_numbers("Summe 6.700,00 EUR")
    found = find_number("6700.00", numbers)
    assert (found.printed, found.value) == ("6.700,00", Decimal(6700))


def test_an_amount_is_not_confused_with_a_line_number():
    numbers = printed_numbers("1   Design   160.00")
    assert find_number("1.00", numbers) is None
    assert find_number("1", numbers).printed == "1"
    assert find_number("160", numbers).printed == "160.00"


def test_an_invented_number_is_not_found():
    assert find_number("571.05", printed_numbers("Total 571.04")) is None
    assert find_number("", printed_numbers("Total 571.04")) is None


@pytest.mark.parametrize(
    "printed",
    ["3.12.2026", "03.12.2026", "2026-12-03", "3 December 2026", "3. Dezember 2026",
     "December 3, 2026", "03/12/2026", "3 Dec 2026"],
)  # fmt: skip
def test_reads_dates(printed):
    assert parse_date(printed) == date(2026, 12, 3)


def test_a_date_has_to_be_in_the_text():
    text = "Rechnungsdatum: 03.12.2026, Leistung im November 2026"
    assert find_date("2026-12-03", text) == ("03.12.2026", date(2026, 12, 3))
    assert find_date("2026-12-04", text) is None
    assert find_date("", text) is None
    assert parse_date("31.02.2026") is None


@pytest.mark.parametrize(
    ("printed", "name"),
    [("h", "hour"), ("Std.", "hour"), ("Stunden", "hour"), ("HUR", "hour"), ("days", "day"),
     ("Tage", "day"), ("Stk", "piece"), ("pcs", "piece"), ("each", "piece"), ("H87", "piece"),
     ("l", "litre"), ("Liter", "litre"), ("t", "tonne"), ("TNE", "tonne"), ("pauschal", "flat"),
     ("km", "kilometre"), ("Teilnehmer", "person"), ("Pallet", "pallet")],
)  # fmt: skip
def test_units_in_both_languages_mean_the_same(printed, name):
    assert unit_name(printed) == name


def test_units_and_percentages_are_found_in_a_clause():
    clause = "An electrician costs EUR 62.00 per hour. From 100 pieces, a discount of 5 % applies."
    assert units_in(clause) >= {"hour", "piece"}
    assert "day" not in units_in(clause)
    assert find_percent("5", clause) == Decimal(5)
    assert find_percent("5%", clause) == Decimal(5)
    assert find_percent("62", clause) is None
    assert find_percent("2.5", "a surcharge of 2,5 percent") == Decimal("2.5")
