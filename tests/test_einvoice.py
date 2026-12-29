"""The data inside a ZUGFeRD PDF, and how it differs from the printed page."""

import re
from datetime import date
from decimal import Decimal

import pytest

from invoice_check.einvoice import (
    PrintedInvoice,
    PrintedLine,
    UnreadableData,
    differences,
    invoice_data,
    printed_ibans,
    read_data,
)

IBAN = "DE88200800000970375700"
XML = f"""<?xml version="1.0"?>
<r:CrossIndustryInvoice xmlns:r="urn:r" xmlns:a="urn:a" xmlns:u="urn:u">
 <r:ExchangedDocument><a:ID>RE-1</a:ID>
  <a:IssueDateTime><u:DateTimeString format="102">20261203</u:DateTimeString></a:IssueDateTime>
 </r:ExchangedDocument>
 <r:SupplyChainTradeTransaction>
  <a:IncludedSupplyChainTradeLineItem>
   <a:SpecifiedTradeProduct><a:ID>7</a:ID><a:Name>Balloons</a:Name></a:SpecifiedTradeProduct>
   <a:SpecifiedLineTradeAgreement>
    <a:GrossPriceProductTradePrice><a:ChargeAmount>0.9000</a:ChargeAmount></a:GrossPriceProductTradePrice>
    <a:NetPriceProductTradePrice><a:ChargeAmount>0.7900</a:ChargeAmount></a:NetPriceProductTradePrice>
   </a:SpecifiedLineTradeAgreement>
   <a:SpecifiedLineTradeDelivery><a:BilledQuantity unitCode="H87">400.0</a:BilledQuantity></a:SpecifiedLineTradeDelivery>
   <a:SpecifiedLineTradeSettlement><a:LineTotalAmount>316.00</a:LineTotalAmount></a:SpecifiedLineTradeSettlement>
  </a:IncludedSupplyChainTradeLineItem>
  <a:ApplicableHeaderTradeSettlement>
   <a:PayeePartyCreditorFinancialAccount><a:IBANID>{IBAN}</a:IBANID></a:PayeePartyCreditorFinancialAccount>
   <a:TaxBasisTotalAmount>316.00</a:TaxBasisTotalAmount><a:GrandTotalAmount>376.04</a:GrandTotalAmount>
  </a:ApplicableHeaderTradeSettlement>
 </r:SupplyChainTradeTransaction>
</r:CrossIndustryInvoice>"""

PRINTED = PrintedInvoice(
    number="RE-1",
    issued=date(2026, 12, 3),
    net=Decimal("316.00"),
    gross=Decimal("376.04"),
    ibans=[IBAN],
    lines=[PrintedLine(Decimal(400), Decimal("0.79"), Decimal("316.00"))],
)


def test_reads_the_data():
    data = read_data(XML.encode())
    assert (data.number, data.issued) == ("RE-1", date(2026, 12, 3))
    assert (data.net, data.gross, data.ibans) == (Decimal("316.00"), Decimal("376.04"), [IBAN])
    line = data.lines[0]
    assert (line.name, line.quantity, line.unit) == ("Balloons", Decimal(400), "piece")
    assert (line.price, line.amount) == (Decimal("0.79"), Decimal("316.00"))


def test_same_values_make_no_difference():
    assert differences(read_data(XML.encode()), PRINTED) == []


@pytest.mark.parametrize(
    ("inside", "changed", "field", "printed", "data"),
    [
        ("376.04", "1376.04", "Total with VAT", "€376.04", "€1,376.04"),
        (IBAN, "DE02120300000000202051", "Bank account", "DE88 2008 0000 0970 3757 00",
         "DE02 1203 0000 0000 2020 51"),
        ("RE-1", "RE-2", "Invoice number", "RE-1", "RE-2"),
        ("20261203", "20261204", "Invoice date", "2026-12-03", "2026-12-04"),
        ("0.7900", "0.9900", "Line 1, unit price", "€0.79", "€0.99"),
        ("400.0", "500.0", "Line 1, quantity", "400", "500"),
        ("376.04", "0.00", "Total with VAT", "€376.04", "€0.00"),
        ("RE-1", "", "Invoice number", "RE-1", "Missing"),
        ("<a:GrandTotalAmount>", "<a:InvoiceCurrencyCode>CHF</a:InvoiceCurrencyCode><a:GrandTotalAmount>",
         "Currency", "EUR", "CHF"),
    ],
)  # fmt: skip
def test_a_changed_value_is_reported_with_both_versions(inside, changed, field, printed, data):
    found = differences(read_data(XML.replace(inside, changed, 1).encode()), PRINTED)
    assert [(d.field, d.printed, d.inside) for d in found] == [(field, printed, data)]


def test_a_price_per_hundred_is_the_same_price():
    price = "<a:ChargeAmount>0.7900</a:ChargeAmount>"
    per_hundred = "<a:ChargeAmount>79.00</a:ChargeAmount><a:BasisQuantity>100</a:BasisQuantity>"
    assert differences(read_data(XML.replace(price, per_hundred).encode()), PRINTED) == []


def test_only_accounts_that_receive_the_money_count_and_all_of_them():
    account = "<a:{0}><a:IBANID>DE02120300000000202051</a:IBANID></a:{0}>"
    start = "<a:PayeePartyCreditorFinancialAccount>"
    customer = XML.replace(start, account.format("PayerPartyDebtorFinancialAccount") + start)
    assert differences(read_data(customer.encode()), PRINTED) == []
    second = XML.replace(start, account.format("PayeePartyCreditorFinancialAccount") + start)
    assert [d.field for d in differences(read_data(second.encode()), PRINTED)] == ["Bank account"]
    unprinted = PrintedInvoice(**{**vars(PRINTED), "ibans": []})
    assert differences(read_data(XML.encode()), unprinted)[0].printed == "Not found"


def test_the_short_profiles_have_no_lines_to_compare():
    without = re.sub(r"<a:IncludedSupply.*</a:IncludedSupply\w+>", "", XML, flags=re.DOTALL)
    assert differences(read_data(without.encode()), PRINTED)[0].field == "Number of lines"
    profile = ("<a:GuidelineSpecifiedDocumentContextParameter><a:ID>urn:factur-x.eu:1p0:minimum</a:ID>"
               "</a:GuidelineSpecifiedDocumentContextParameter><r:ExchangedDocument>")  # fmt: skip
    short = without.replace("<r:ExchangedDocument>", profile)
    assert differences(read_data(short.encode()), PRINTED) == []


def test_a_missing_line_is_reported():
    more = PRINTED.lines * 2
    found = differences(read_data(XML.encode()), PrintedInvoice(**{**vars(PRINTED), "lines": more}))
    assert [(d.field, d.printed, d.inside) for d in found] == [("Number of lines", "2", "1")]


@pytest.mark.parametrize("number", ["NaN", "1e999999999", "9" * 40, ""])
def test_absurd_numbers_count_as_missing(number):
    data = read_data(XML.replace("376.04", number).encode())
    assert data.gross is None
    assert [(d.field, d.inside) for d in differences(data, PRINTED)] == [
        ("Total with VAT", "Missing")
    ]


def test_finds_the_data_among_other_attachments():
    assert invoice_data({"notes.txt": b"x", "ZUGFeRD-invoice.xml": b"<x/>"}) == b"<x/>"
    assert invoice_data({"notes.txt": b"x"}) is None


@pytest.mark.parametrize(
    "xml",
    [
        b"not xml",
        b'<?xml version="1.0" encoding="foo"?><CrossIndustryInvoice/>',
        b"<Invoice/>",
        b'<!DOCTYPE x [<!ENTITY a "aaaa">]><CrossIndustryInvoice>&a;</CrossIndustryInvoice>',
        b'<!DOCTYPE x SYSTEM "file:///etc/passwd"><CrossIndustryInvoice/>',
    ],
)
def test_broken_or_dangerous_data_is_refused(xml):
    with pytest.raises(UnreadableData):
        read_data(xml)


def test_printed_bank_accounts_are_checked():
    text = "IBAN DE88 2008 0000 0970 3757 00 BIC COBADEFFXXX\nIBAN: DE88200800000970375701"
    assert printed_ibans(text) == [IBAN]
    invalid = "DE12 1234 4321 9876 00"
    assert printed_ibans(f"Konto {invalid}", [invalid.replace(" ", ""), IBAN]) == [
        invalid.replace(" ", "")
    ]
