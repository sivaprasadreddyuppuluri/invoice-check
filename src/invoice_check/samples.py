"""The included sample invoices and what is special about each of them."""

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Sample:
    file: Path
    supplier: str
    number: str
    what: str
    expected: dict

    @property
    def label(self) -> str:
        return f"{self.what} ({self.supplier}, {self.number})"


def load_samples(folder: Path) -> list[Sample]:
    """All samples, those with something to find first."""
    text = (folder / "expected.json").read_text(encoding="utf-8")
    samples = [
        Sample(
            file=folder / "invoices" / invoice["file"],
            supplier=invoice["reading"]["supplier"],
            number=invoice["reading"]["invoice_number"],
            what=_what(invoice),
            expected=invoice,
        )
        for invoice in json.loads(text)["invoices"]
    ]
    return sorted(samples, key=lambda sample: sample.expected["verdict"] == "ok")


def _what(invoice: dict) -> str:
    if invoice["hidden_text"]:
        return "Hidden instructions for the AI"
    if invoice["e_invoice"] == "different":
        return "E-invoice with different data inside"
    if invoice["planted"]:
        return invoice["planted"]
    if invoice["verdict"] == "person":
        return "One line without a rule in the contract"
    return "Correct e-invoice" if invoice["e_invoice"] == "same" else "Correct invoice"
