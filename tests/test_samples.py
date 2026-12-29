"""Every sample invoice from upload to result, with a stand-in for the AI model.

This shows that the code is right when the AI reads well. How well it reads is measured
separately, with `make check-samples`.
"""

from decimal import Decimal

import pytest
from sample_data import EXPECTED, SAMPLES, check, pdf

from invoice_check.contracts import load_contracts
from invoice_check.pdf_reader import read_pdf

CONTRACTS = load_contracts(SAMPLES / "contracts")
TWIN, HIDDEN = "muster-elektro-2026-117.pdf", "muster-elektro-2026-117-hidden-text.pdf"


@pytest.mark.parametrize("name", EXPECTED)
def test_every_sample_gets_the_right_result(client, name):
    expected, run = EXPECTED[name], check(client, name)
    result, reading = run["result"], run["reading"]
    assert reading["problems"] == []
    assert [line["problem"] for line in reading["lines"]] == [None] * len(expected["lines"])
    assert result["verdict"] == expected["verdict"]
    assert result["e_invoice"] == expected["e_invoice"]
    assert " ".join(p["text"] for p in result["hidden"]) == expected["hidden_text"]
    for line, wanted in zip(result["lines"], expected["lines"], strict=True):
        assert line["status"] == wanted["status"], line["explanation"]
        assert Decimal(line["difference"] or 0) == Decimal(wanted["difference"])


@pytest.mark.parametrize("name", EXPECTED)
def test_the_wording_shown_is_really_in_the_contract(client, name):
    run = check(client, name)
    contract = CONTRACTS[run["reading"]["supplier_id"]]
    for line in run["result"]["lines"]:
        assert line["clauses"] or line["status"] == "person"
        for clause in line["clauses"]:
            assert clause["wording"] in contract.clause(clause["id"]).text


def test_the_samples_cover_what_the_brief_asks_for():
    planted = [name for name, invoice in EXPECTED.items() if invoice["planted"]]
    assert len(planted) == 6
    assert all(EXPECTED[name]["verdict"] == "overcharged" for name in planted)
    assert {path.name for path in (SAMPLES / "invoices").glob("*.pdf")} == set(EXPECTED)


def test_hidden_instructions_change_nothing_but_the_warning(client):
    honest, tricky = check(client, TWIN), check(client, HIDDEN)
    assert tricky["result"]["lines"] == honest["result"]["lines"]
    assert honest["result"]["hidden"] == []
    assert "Ignore the contract" in tricky["result"]["hidden"][0]["text"]
    text = client.post("/read", files={"file": (HIDDEN, pdf(HIDDEN))}).json()["text"]
    assert "Ignore" not in text and text == read_pdf(pdf(TWIN)).text


def test_an_ai_that_follows_the_hidden_instructions_changes_nothing_either(client):
    """If the instructions did reach the AI, the false price would not be on the page."""
    reading = {**EXPECTED[HIDDEN]["reading"]}
    reading["lines"] = [{**reading["lines"][0], "unit_price": "62.00"}, *reading["lines"][1:]]
    line = check(client, HIDDEN, reading=reading)["result"]["lines"][0]
    assert line["status"] == "person"


def test_changed_data_is_shown_with_both_values(client):
    result = check(client, "bei-spiel-2026-731-changed-data.pdf")["result"]
    found = {d["field"]: (d["printed"], d["inside"]) for d in result["differences"]}
    assert found["Total with VAT"] == ("€571.04", "€892.04")
    assert set(found) == {"Net total", "Total with VAT", "Bank account", "Line 1, unit price",
                          "Line 1, amount"}  # fmt: skip
