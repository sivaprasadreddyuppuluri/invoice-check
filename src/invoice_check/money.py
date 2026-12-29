"""Rounding amounts and writing them for people."""

from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def cents(amount: Decimal) -> Decimal:
    """Rounds to whole cents the commercial way: half a cent goes up."""
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def plain(number: Decimal) -> str:
    """5.00 becomes 5, 2.50 becomes 2.5."""
    text = f"{number:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def euros(amount: Decimal) -> str:
    """€1,340.00. Prices below a cent keep their extra digits: €0.025."""
    digits = max(2, len(plain(amount).partition(".")[2]))
    sign = "−" if amount < 0 else ""
    return f"{sign}€{abs(amount):,.{digits}f}"
