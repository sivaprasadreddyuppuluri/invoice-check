"""Contracts: split into clauses, and matched to the supplier on the invoice."""

import pytest

from invoice_check.contracts import ContractProblem, find_contract, load_contracts, read_contract

TEXT = """---
supplier: Muster Elektro GmbH
customer: Theodor Est
title: Framework contract for electrical work
valid_from: 2026-01-01
---

# Framework contract for electrical work

Introduction that is not a clause.

## 4 Prices

### 4.1 Hourly rate

An electrician costs EUR 62.00 per hour.
Travel time is not charged.

### 4.2 Emergency call

Between 20:00 and 6:00, a surcharge of 50 % applies.

## 5 Payment

### 5.1 Due date

Invoices are due after 30 days.
"""


def test_splits_a_contract_into_clauses():
    contract = read_contract("muster-elektro", TEXT)
    assert (contract.supplier, contract.customer) == ("Muster Elektro GmbH", "Theodor Est")
    assert [c.id for c in contract.clauses] == ["4.1", "4.2", "5.1"]
    first = contract.clauses[0]
    assert (first.section, first.title) == ("Prices", "Hourly rate")
    assert first.text == "An electrician costs EUR 62.00 per hour. Travel time is not charged."
    assert first.heading == "Prices, Hourly rate"
    assert contract.clause("4.2").title == "Emergency call"
    assert contract.clause("9.9") is None


def test_a_contract_with_mistakes_is_refused():
    with pytest.raises(ContractProblem, match="supplier"):
        read_contract("x", TEXT.replace("supplier:", "suplier:"))
    with pytest.raises(ContractProblem, match=r"4\.1"):
        read_contract("x", TEXT.replace("### 4.2", "### 4.1"))
    with pytest.raises(ContractProblem, match="no clauses"):
        read_contract("x", TEXT.replace("###", "####"))


def test_loads_a_folder(tmp_path):
    (tmp_path / "muster-elektro.md").write_text(TEXT, encoding="utf-8")
    assert list(load_contracts(tmp_path)) == ["muster-elektro"]


@pytest.mark.parametrize(
    "name", ["Muster Elektro GmbH", "MUSTER ELEKTRO GMBH", "Muster  Elektro  GmbH.", "Muster-Elektro GmbH"]
)  # fmt: skip
def test_finds_the_contract_of_a_supplier(name):
    contracts = {"muster-elektro": read_contract("muster-elektro", TEXT)}
    assert find_contract(name, contracts).supplier_id == "muster-elektro"


@pytest.mark.parametrize("name", ["", "GmbH", "Muster GmbH", "Muster Elektro AG", "Elektro"])
def test_a_similar_name_is_not_enough(name):
    contracts = {"muster-elektro": read_contract("muster-elektro", TEXT)}
    assert find_contract(name, contracts) is None
