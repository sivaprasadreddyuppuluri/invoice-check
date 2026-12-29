"""Reads the data inside a ZUGFeRD or Factur-X PDF and compares it with the printed page.

People check what is printed, accounting software books what is inside. If the two differ,
the wrong amount or bank account can be paid although everyone looked at the invoice.
"""

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from xml.etree.ElementTree import Element, ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from invoice_check.money import euros, plain
from invoice_check.printed import unit_name

FILE_NAMES = {"factur-x.xml", "zugferd-invoice.xml", "xrechnung.xml"}
ROOTS = {"CrossIndustryInvoice", "CrossIndustryDocument"}  # version 2 and version 1
IBAN_LENGTHS = {
    "AT": 20, "BE": 16, "CH": 21, "CZ": 24, "DE": 22, "DK": 18, "ES": 24, "FI": 18, "FR": 27,
    "GB": 22, "IE": 22, "IT": 27, "LI": 21, "LT": 20, "LU": 20, "NL": 18, "PL": 28, "PT": 25,
    "SE": 24,
}  # fmt: skip


class UnreadableData(Exception):
    """The file says it is an e-invoice, but its data cannot be read safely."""


@dataclass(frozen=True)
class DataLine:
    name: str
    quantity: Decimal | None
    unit: str
    price: Decimal | None
    amount: Decimal | None


@dataclass(frozen=True)
class InvoiceData:
    number: str
    issued: date | None
    net: Decimal | None
    gross: Decimal | None
    currency: str
    ibans: list[str]  # where the money goes
    lines: list[DataLine] | None  # None in the short profiles, which have totals only


@dataclass(frozen=True)
class PrintedLine:
    quantity: Decimal | None
    price: Decimal | None
    amount: Decimal | None


@dataclass(frozen=True)
class PrintedInvoice:
    number: str
    issued: date | None
    net: Decimal | None
    gross: Decimal | None
    ibans: list[str]
    lines: list[PrintedLine]


@dataclass(frozen=True)
class Difference:
    field: str
    printed: str
    inside: str


def invoice_data(attachments: dict[str, bytes]) -> bytes | None:
    """The attached invoice data, or None if this is an ordinary PDF."""
    return next((data for name, data in attachments.items() if name.lower() in FILE_NAMES), None)


def read_data(xml: bytes) -> InvoiceData:
    """Reads the data without following references or expanding entities: the file is untrusted."""
    try:
        root = fromstring(xml, forbid_dtd=True)
    except (ParseError, DefusedXmlException, ValueError, LookupError) as error:
        raise UnreadableData("The data inside this e-invoice is damaged or unsafe.") from error
    if _name(root) not in ROOTS:
        raise UnreadableData("The data inside this e-invoice is in a format that is not supported.")
    document = _first(root, "ExchangedDocument", "HeaderExchangedDocument")
    lines = []
    for item in _all(root, "IncludedSupplyChainTradeLineItem"):
        quantity = _first(item, "BilledQuantity")
        agreed = _first(item, "NetPriceProductTradePrice")
        price, per = _number(agreed, "ChargeAmount"), _number(agreed, "BasisQuantity")
        lines.append(
            DataLine(
                name=_text(_first(item, "SpecifiedTradeProduct"), "Name"),
                quantity=_number(item, "BilledQuantity"),
                unit=unit_name(quantity.get("unitCode", "") if quantity is not None else ""),
                price=price / per if price is not None and per else price,
                amount=_number(item, "LineTotalAmount"),
            )
        )
    profile = _text(_first(root, "GuidelineSpecifiedDocumentContextParameter"), "ID").lower()
    totals_only = not lines and re.search(r"minimum|basicwl", profile)
    return InvoiceData(
        number=_text(document, "ID"),
        issued=_date(_text(document, "DateTimeString")),
        net=_number(root, "TaxBasisTotalAmount"),
        gross=_number(root, "GrandTotalAmount"),
        currency=_text(root, "InvoiceCurrencyCode").upper(),
        ibans=[
            re.sub(r"\s", "", _text(account, "IBANID")).upper()
            for account in _all(root, "PayeePartyCreditorFinancialAccount")
            if _text(account, "IBANID")
        ],
        lines=None if totals_only else lines,
    )


def differences(data: InvoiceData, printed: PrintedInvoice) -> list[Difference]:
    """Every value that is on the page, but missing or different in the data."""
    found: list[Difference] = []

    def compare(field: str, on_page: Any, inside: Any, show: Callable[[Any], str] = str) -> None:
        if on_page in (None, "") or on_page == inside:
            return
        found.append(
            Difference(field, show(on_page), "Missing" if inside in (None, "") else show(inside))
        )

    compare("Invoice number", printed.number.strip(), data.number)
    compare("Invoice date", printed.issued, data.issued)
    compare("Net total", printed.net, data.net, euros)
    compare("Total with VAT", printed.gross, data.gross, euros)
    if data.currency not in ("", "EUR"):
        found.append(Difference("Currency", "EUR", data.currency))
    for iban in dict.fromkeys(data.ibans):
        if iban not in printed.ibans:
            shown = ", ".join(_grouped(one) for one in printed.ibans) or "Not found"
            found.append(Difference("Bank account", shown, _grouped(iban)))
    if data.lines is None:
        return found
    if len(data.lines) != len(printed.lines):
        found.append(Difference("Number of lines", str(len(printed.lines)), str(len(data.lines))))
        return found
    for number, (on_page, inside) in enumerate(
        zip(printed.lines, data.lines, strict=True), start=1
    ):
        compare(f"Line {number}, quantity", on_page.quantity, inside.quantity, plain)
        compare(f"Line {number}, unit price", on_page.price, inside.price, euros)
        compare(f"Line {number}, amount", on_page.amount, inside.amount, euros)
    return found


def printed_ibans(text: str, inside: Iterable[str] = ()) -> list[str]:
    """Bank accounts printed on the page. The check digits rule out look-alikes.

    An account from the data only has to be there letter by letter.
    """
    page = re.sub(r"\s", "", text).upper()
    found: dict[str, None] = {iban: None for iban in inside if iban in page}
    for match in re.finditer(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}", text):
        candidate = match.group().replace(" ", "")
        candidate = candidate[: IBAN_LENGTHS.get(candidate[:2], 0)]
        if candidate and _valid_iban(candidate):
            found[candidate] = None
    return list(found)


def _valid_iban(iban: str) -> bool:
    if len(iban) != IBAN_LENGTHS.get(iban[:2]):
        return False
    digits = "".join(str(int(character, 36)) for character in iban[4:] + iban[:4])
    return int(digits) % 97 == 1


def _grouped(iban: str) -> str:
    return " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))


def _name(element: Element) -> str:
    return element.tag.rpartition("}")[2]


def _all(element: Element | None, *names: str) -> Iterator[Element]:
    if element is not None:
        yield from (child for child in element.iter() if _name(child) in names)


def _first(element: Element | None, *names: str) -> Element | None:
    return next(_all(element, *names), None)


def _text(element: Element | None, name: str) -> str:
    found = _first(element, name)
    return (found.text or "").strip() if found is not None else ""


def _number(element: Element | None, name: str) -> Decimal | None:
    text = _text(element, name)
    return Decimal(text) if re.fullmatch(r"[-+]?\d{1,12}(\.\d{1,8})?", text) else None


def _date(text: str) -> date | None:
    try:
        return datetime.strptime(text, "%Y%m%d").date()
    except ValueError:
        return None
