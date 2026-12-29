"""The findings about one invoice put together."""

from decimal import Decimal

from test_rules import CONTRACT, HOURLY, billed

from invoice_check.pdf_reader import InvoicePdf
from invoice_check.reading import Reading
from invoice_check.result import build_result
from invoice_check.rules import AiMatch


def result(*lines):
    lines = [line.model_copy(update={"number": i}) for i, line in enumerate(lines, 1)]
    reading = Reading(supplier="Muster Elektro GmbH", supplier_id="elektro", invoice_number="1",
                      invoice_date=None, net_total=None, vat=None, gross_total=None,
                      lines=lines, problems=[])  # fmt: skip
    matches = [AiMatch.model_validate({**HOURLY, "line": line.number}) for line in lines]
    return build_result(InvoicePdf(1, [], [], [], {}), reading, matches, CONTRACT)


def test_overcharges_are_added_up():
    found = result(billed(4, "hour", 72, 288), billed(1, "hour", 65, 65), billed(1, "hour", 62, 62))
    assert (found.verdict, found.overcharge) == ("overcharged", 43)


def test_a_discount_on_a_line_of_its_own_is_not_an_accusation():
    found = result(billed(4, "hour", 72, 288), billed(None, "", None, -40))
    assert (found.verdict, found.overcharge) == ("person", 0)
    assert "credit of €40.00" in found.lines[0].explanation
    assert found.lines[0].difference == Decimal(40)
