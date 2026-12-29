"""Supplier contracts, split into numbered clauses.

A contract is a Markdown file. `### 4.1 Hourly rate` starts a clause, the lines on top name
the supplier. The file name is the supplier's id.
"""

import re
from dataclasses import dataclass
from pathlib import Path

HEADER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
SECTION = re.compile(r"^## \d+\.? (.+)$")
CLAUSE = re.compile(r"^### (\d+(?:\.\d+)+) (.+)$")
FACTS = ("supplier", "customer", "title", "valid_from")


class ContractProblem(Exception):
    """A contract file is not in the expected form."""


@dataclass(frozen=True)
class Clause:
    supplier_id: str
    id: str
    section: str
    title: str
    text: str

    @property
    def heading(self) -> str:
        """Stored together with the text in the vector database, because it helps the search."""
        return f"{self.section}, {self.title}"


@dataclass(frozen=True)
class Contract:
    supplier_id: str
    supplier: str
    customer: str
    title: str
    valid_from: str
    clauses: list[Clause]

    def clause(self, clause_id: str) -> Clause | None:
        return next((clause for clause in self.clauses if clause.id == clause_id), None)


def read_contract(supplier_id: str, text: str) -> Contract:
    header = HEADER.match(text)
    facts = dict(re.findall(r"^(\w+): *(.+)$", header.group(1), re.MULTILINE)) if header else {}
    for name in FACTS:
        if name not in facts:
            raise ContractProblem(f"The contract '{supplier_id}' does not say '{name}: …' on top.")

    clauses: list[Clause] = []
    section, current, lines = "", None, []

    def finish() -> None:
        if current:
            body = " ".join(" ".join(lines).split())
            clauses.append(Clause(supplier_id, current[0], section, current[1], body))

    for line in text[header.end() if header else 0 :].splitlines():
        new_clause, new_section = CLAUSE.match(line), SECTION.match(line)
        if new_clause or new_section or line.startswith("# "):
            finish()
            current, lines = (new_clause.groups() if new_clause else None), []
            section = new_section.group(1) if new_section else section
        else:
            lines.append(line)
    finish()

    if not clauses:
        raise ContractProblem(f"The contract '{supplier_id}' has no clauses like '### 4.1 Title'.")
    ids = [clause.id for clause in clauses]
    twice = next((clause_id for clause_id in ids if ids.count(clause_id) > 1), None)
    if twice:
        raise ContractProblem(f"The contract '{supplier_id}' has clause {twice} more than once.")
    return Contract(
        supplier_id=supplier_id,
        supplier=facts["supplier"],
        customer=facts["customer"],
        title=facts["title"],
        valid_from=facts["valid_from"],
        clauses=clauses,
    )


def load_contracts(folder: Path) -> dict[str, Contract]:
    """All contracts in a folder, by supplier id."""
    return {
        file.stem: read_contract(file.stem, file.read_text(encoding="utf-8"))
        for file in sorted(folder.glob("*.md"))
    }


def find_contract(supplier: str, contracts: dict[str, Contract]) -> Contract | None:
    """The contract of exactly this supplier. A similar name can be a different company."""
    wanted = _same_way(supplier)
    return next((c for c in contracts.values() if _same_way(c.supplier) == wanted), None)


def _same_way(name: str) -> str:
    return " ".join(re.findall(r"\w+", name.casefold()))
