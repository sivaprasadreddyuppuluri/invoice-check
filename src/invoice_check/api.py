"""The service behind the workflow: everything that must not depend on an AI model.

n8n calls `/read`, `/confirm` and `/compare` in this order, the app uses the rest. What the
AI model returned is only an input here. The invoice itself is read again from the saved file,
so nothing that happens in between can change it.
"""

import logging
import secrets
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, UploadFile
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from invoice_check.config import HOST, MAX_FILE_MB, Settings
from invoice_check.contracts import load_contracts
from invoice_check.failures import explain
from invoice_check.pdf_reader import UnreadableInvoice, page_picture, read_pdf
from invoice_check.reading import AiInvoice, InvoiceLine, NotAnInvoice, confirm_reading
from invoice_check.result import build_result
from invoice_check.rules import AiMatch
from invoice_check.storage import Decision, Run, Storage, UnknownRun

log = logging.getLogger("invoice_check")


class ReadAnswer(BaseModel):
    run_id: str
    text: str


class ConfirmRequest(BaseModel):
    run_id: str
    answer: AiInvoice


class LineToMatch(BaseModel):
    line: int
    description: str
    quantity: str
    unit: str
    unit_price: str


class ConfirmAnswer(BaseModel):
    run_id: str
    supplier_id: str | None
    lines: list[LineToMatch] = Field(description="Lines that can be compared with a contract")


class CompareRequest(BaseModel):
    run_id: str
    matches: list[AiMatch] = []


class CompareAnswer(BaseModel):
    run_id: str
    verdict: str
    overcharge: Decimal


class Failure(BaseModel):
    run_id: str
    step: str
    error: str


class Problem(BaseModel):
    run_id: str
    problem: str


class DecisionRequest(BaseModel):
    decision: Decision
    note: str = Field(default="", max_length=1000)


class RunSummary(BaseModel):
    id: str
    file_name: str
    started_at: datetime
    seconds: float | None
    supplier: str = ""
    invoice_number: str = ""
    gross_total: Decimal | None = None
    verdict: str | None = None
    overcharge: Decimal | None = None
    decision: Decision | None = None
    problem: str | None = None


class ClauseToLoad(BaseModel):
    supplier_id: str
    clause_id: str
    heading: str
    text: str


class _Stopped(Exception):
    """The check cannot go on. The run is saved with a message for the person."""

    def __init__(self, run_id: str, problem: str) -> None:
        super().__init__(problem)
        self.run_id, self.problem = run_id, problem


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    storage = Storage(settings.database)
    contracts = load_contracts(settings.contracts_dir)

    def check_token(x_invoice_check: Annotated[str, Header()] = "") -> None:
        if not settings.token or not secrets.compare_digest(
            x_invoice_check.encode(), settings.token.encode()
        ):
            raise HTTPException(403, "This service only answers the Invoice Check app and n8n.")

    app = FastAPI(title="Invoice Check", docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])
    private = [Depends(check_token)]

    @app.exception_handler(_Stopped)
    def stopped(_: Request, stop: _Stopped) -> JSONResponse:
        storage.fail(stop.run_id, stop.problem)
        return JSONResponse({"run_id": stop.run_id, "problem": stop.problem}, 422)

    @app.exception_handler(UnknownRun)
    def unknown_run(_: Request, __: UnknownRun) -> JSONResponse:
        return JSONResponse({"detail": "There is no such run."}, 404)

    @app.exception_handler(Exception)
    def unexpected(_: Request, __: Exception) -> JSONResponse:
        """n8n passes this on, so the person sees a sentence. The log has the details."""
        return JSONResponse({"problem": explain("service", "unexpected")}, 500)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    # The steps of a check, called by n8n.

    @app.post("/read", dependencies=private, responses={422: {"model": Problem}})
    def read(file: UploadFile) -> ReadAnswer:
        """Saves the invoice and returns the text a person can see on it."""
        data = file.file.read(MAX_FILE_MB * 1024 * 1024 + 1)
        run_id = storage.start(file.filename or "invoice.pdf", data)
        if len(data) > MAX_FILE_MB * 1024 * 1024:
            raise _Stopped(
                run_id, f"This file is too large. Please upload a PDF of at most {MAX_FILE_MB} MB."
            )
        try:
            return ReadAnswer(run_id=run_id, text=read_pdf(data).text)
        except UnreadableInvoice as problem:
            raise _Stopped(run_id, str(problem)) from problem

    @app.post("/confirm", dependencies=private, responses={422: {"model": Problem}})
    def confirm(request: ConfirmRequest) -> ConfirmAnswer:
        """Keeps only what is really printed on the invoice, and finds the contract."""
        pdf = read_pdf(storage.pdf(request.run_id))
        try:
            reading = confirm_reading(request.answer, pdf.rows, contracts, pdf.places)
        except NotAnInvoice as problem:
            raise _Stopped(request.run_id, str(problem)) from problem
        storage.save_reading(request.run_id, reading)
        return ConfirmAnswer(
            run_id=request.run_id,
            supplier_id=reading.supplier_id,
            lines=[_to_match(line) for line in reading.lines if not line.problem]
            if reading.supplier_id
            else [],
        )

    @app.post("/compare", dependencies=private)
    def compare(request: CompareRequest) -> CompareAnswer:
        """Checks the clauses the AI model chose, calculates, and saves the result."""
        reading = storage.run(request.run_id).reading
        if reading is None:
            raise HTTPException(409, "This invoice has not been read yet.")
        contract = contracts.get(reading.supplier_id or "")
        pdf = read_pdf(storage.pdf(request.run_id))
        result = build_result(pdf, reading, request.matches, contract)
        storage.finish(request.run_id, result)
        return CompareAnswer(
            run_id=request.run_id, verdict=result.verdict, overcharge=result.overcharge
        )

    @app.post("/failed", dependencies=private)
    def failed(failure: Failure) -> Problem:
        """Saves why a check stopped, in words a person can use."""
        log.error("Run %s stopped at '%s': %s", failure.run_id, failure.step, failure.error[:2000])
        problem = explain(failure.step, failure.error)
        storage.fail(failure.run_id, problem)
        return Problem(run_id=failure.run_id, problem=problem)

    @app.get("/clauses", dependencies=private)
    def clauses() -> list[ClauseToLoad]:
        """All contract clauses, for loading them into the vector database."""
        return [
            ClauseToLoad(
                supplier_id=clause.supplier_id,
                clause_id=clause.id,
                heading=clause.heading,
                text=clause.text,
            )
            for contract in contracts.values()
            for clause in contract.clauses
        ]

    # History and decisions, used by the app.

    @app.get("/runs", dependencies=private)
    def runs() -> list[RunSummary]:
        return [_summary(run) for run in storage.runs()]

    @app.get("/runs/{run_id}", dependencies=private)
    def run(run_id: str) -> Run:
        return storage.run(run_id)

    @app.put("/runs/{run_id}/decision", dependencies=private)
    def decide(run_id: str, request: DecisionRequest) -> Run:
        if storage.run(run_id).result is None:
            raise HTTPException(409, "This invoice has not been checked, so it cannot be decided.")
        storage.decide(run_id, request.decision, request.note.strip())
        return storage.run(run_id)

    @app.get("/runs/{run_id}/pages/{number}", dependencies=private)
    def page(run_id: str, number: int) -> Response:
        """A picture of one page, with overcharged lines circled and hidden text framed."""
        data = storage.pdf(run_id)
        result = storage.run(run_id).result
        too_expensive = [
            line.line.place.box
            for line in (result.lines if result else [])
            if line.status == "overcharged" and line.line.place and line.line.place.page == number
        ]
        try:
            if not 1 <= number <= read_pdf(data).page_count:
                raise HTTPException(404, "This invoice does not have such a page.")
            return Response(
                page_picture(data, number - 1, mark_hidden=True, circle=too_expensive),
                media_type="image/png",
            )
        except UnreadableInvoice as problem:
            raise HTTPException(404, str(problem)) from problem

    return app


def _to_match(line: InvoiceLine) -> LineToMatch:
    return LineToMatch(
        line=line.number,
        description=line.description,
        quantity="" if line.quantity is None else f"{line.quantity:f}",
        unit=line.unit,
        unit_price="" if line.unit_price is None else f"{line.unit_price:f}",
    )


def _summary(run: Run) -> RunSummary:
    reading, result = run.reading, run.result
    return RunSummary(
        id=run.id,
        file_name=run.file_name,
        started_at=run.started_at,
        seconds=run.seconds,
        supplier=reading.supplier if reading else "",
        invoice_number=reading.invoice_number if reading else "",
        gross_total=reading.gross_total if reading else None,
        verdict=result.verdict if result else None,
        overcharge=result.overcharge if result else None,
        decision=run.decision,
        problem=run.problem,
    )
