"""Keeps every run and decision in one local SQLite file."""

import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from invoice_check.reading import Reading
from invoice_check.result import InvoiceResult

Decision = Literal["approved", "rejected"]

TABLE = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    file_name TEXT NOT NULL,
    pdf BLOB NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    reading TEXT,
    result TEXT,
    problem TEXT,
    decision TEXT CHECK (decision IN ('approved', 'rejected')),
    note TEXT NOT NULL DEFAULT '',
    decided_at TEXT
)
"""


class Run(BaseModel):
    id: str
    file_name: str
    started_at: datetime
    finished_at: datetime | None = None
    reading: Reading | None = None
    result: InvoiceResult | None = None
    problem: str | None = None
    decision: Decision | None = None
    note: str = ""
    decided_at: datetime | None = None

    @property
    def seconds(self) -> float | None:
        if self.finished_at is None:
            return None
        return (self.finished_at - self.started_at).total_seconds()


class UnknownRun(Exception):
    """There is no run with this id."""


class Storage:
    def __init__(self, file: Path) -> None:
        self.file = file
        file.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as database:
            database.execute(TABLE)

    def start(self, file_name: str, pdf: bytes) -> str:
        run_id = uuid.uuid4().hex
        with self._connect() as database:
            database.execute(
                "INSERT INTO runs (id, file_name, pdf, started_at) VALUES (?, ?, ?, ?)",
                (run_id, file_name, pdf, _now()),
            )
        return run_id

    def save_reading(self, run_id: str, reading: Reading) -> None:
        self._update(run_id, reading=reading.model_dump_json())

    def finish(self, run_id: str, result: InvoiceResult) -> None:
        self._update(run_id, result=result.model_dump_json(), finished_at=_now(), problem=None)

    def fail(self, run_id: str, problem: str) -> None:
        self._update(run_id, problem=problem, finished_at=_now())

    def decide(self, run_id: str, decision: Decision, note: str) -> None:
        self._update(run_id, decision=decision, note=note, decided_at=_now())

    def run(self, run_id: str) -> Run:
        return self._one("*", run_id, lambda row: _run(row))

    def pdf(self, run_id: str) -> bytes:
        return self._one("pdf", run_id, lambda row: row["pdf"])

    def runs(self, limit: int = 200) -> list[Run]:
        """The latest runs first."""
        with self._connect() as database:
            rows = database.execute(
                "SELECT * FROM runs ORDER BY started_at DESC, rowid DESC LIMIT ?", (limit,)
            )
            return [_run(row) for row in rows]

    def _one(self, columns: str, run_id: str, read):
        with self._connect() as database:
            row = database.execute(f"SELECT {columns} FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise UnknownRun(run_id)
        return read(row)

    def _update(self, run_id: str, **values: str | None) -> None:
        columns = ", ".join(f"{name} = ?" for name in values)  # names from this file only
        with self._connect() as database:
            changed = database.execute(
                f"UPDATE runs SET {columns} WHERE id = ?", (*values.values(), run_id)
            )
            if changed.rowcount == 0:
                raise UnknownRun(run_id)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        database = sqlite3.connect(self.file, timeout=10)
        database.row_factory = sqlite3.Row
        try:
            with database:
                yield database
        finally:
            database.close()


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _run(row: sqlite3.Row) -> Run:
    values = {name: row[name] for name in row.keys() if name != "pdf"}  # noqa: SIM118
    for name, model in (("reading", Reading), ("result", InvoiceResult)):
        if values[name] is not None:
            values[name] = model.model_validate_json(values[name])
    return Run.model_validate(values)
