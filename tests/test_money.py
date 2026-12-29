from decimal import Decimal

from invoice_check.money import cents, euros, plain


def test_amounts_are_written_for_people():
    assert euros(Decimal(1340)) == "€1,340.00"
    assert euros(Decimal("0.0250")) == "€0.025"
    assert euros(Decimal(-36)) == "−€36.00"
    assert plain(Decimal("400.0000")) == "400"
    assert plain(Decimal("2.50")) == "2.5"
    assert plain(Decimal(100)) == "100"


def test_half_a_cent_goes_up():
    assert cents(Decimal("2.345")) == Decimal("2.35")
    assert cents(Decimal("2.344")) == Decimal("2.34")
