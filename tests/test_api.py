"""The service: failures, saved runs, decisions, and who may call it."""

import pytest
from fastapi.testclient import TestClient
from pdf_maker import Text, make_pdf
from sample_data import EXPECTED, check, pdf

from invoice_check.api import create_app
from invoice_check.config import TOKEN_HEADER
from invoice_check.pdf_reader import page_picture

NAME = "muster-elektro-2026-117.pdf"
CORRECT = next(name for name, wanted in EXPECTED.items() if wanted["verdict"] == "ok")


def read(client, data: bytes, name="x.pdf"):
    return client.post("/read", files={"file": (name, data)})


@pytest.mark.parametrize(
    ("data", "advice"), [(b"hello", "not a PDF"), (b"x" * (10 * 1024 * 1024 + 1), "10 MB")]
)
def test_a_file_that_cannot_be_read_is_explained_and_recorded(client, data, advice):
    answer = read(client, data)
    assert answer.status_code == 422
    assert advice in answer.json()["problem"]
    run = client.get(f"/runs/{answer.json()['run_id']}").json()
    assert advice in run["problem"] and run["finished_at"]


def test_a_letter_is_not_an_invoice(client):
    run_id = read(client, make_pdf(Text("Dear customer, thank you for your visit."))).json()[
        "run_id"
    ]
    answer = client.post(
        "/confirm", json={"run_id": run_id, "answer": {"supplier": "", "lines": []}}
    )
    assert answer.status_code == 422
    assert "does not look like an invoice" in answer.json()["problem"]


def test_an_unknown_supplier_still_gets_a_result(client):
    invoice = make_pdf(
        Text("Andere Firma GmbH", y=780), Text("Invoice 77 of 2026-12-03", y=760),
        Text("Repair", x=50), Text("1", x=250), Text("50.00", x=350), Text("50.00", x=450),
        Text("Total 50.00", y=600),
    )  # fmt: skip
    run_id = read(client, invoice).json()["run_id"]
    line = {"description": "Repair", "quantity": "1", "unit_price": "50.00", "total": "50.00"}
    answer = {"supplier": "Andere Firma GmbH", "invoice_number": "77",
              "invoice_date": "2026-12-03", "lines": [line], "gross_total": "50.00"}  # fmt: skip
    confirmed = client.post("/confirm", json={"run_id": run_id, "answer": answer}).json()
    assert (confirmed["supplier_id"], confirmed["lines"]) == (None, [])
    assert client.post("/compare", json={"run_id": run_id}).json()["verdict"] == "person"


def test_a_failed_step_is_explained_and_recorded(client):
    run_id = read(client, pdf(NAME)).json()["run_id"]
    body = {"run_id": run_id, "step": "read", "error": "[429 Too Many Requests] quota"}
    assert "free limit" in client.post("/failed", json=body).json()["problem"]
    assert "free limit" in client.get(f"/runs/{run_id}").json()["problem"]


def test_a_decision_survives_a_restart(client, settings):
    run = check(client, NAME)
    decision = {"decision": "rejected", "note": "  Hourly rate is wrong. "}
    client.put(f"/runs/{run['id']}/decision", json=decision)
    again = TestClient(create_app(settings), base_url="http://127.0.0.1", headers=client.headers)
    saved = again.get(f"/runs/{run['id']}").json()
    assert (saved["decision"], saved["note"]) == ("rejected", "Hourly rate is wrong.")
    assert saved["decided_at"]


def test_only_a_checked_invoice_can_be_decided(client):
    run_id = read(client, b"hello").json()["run_id"]
    assert client.put(f"/runs/{run_id}/decision", json={"decision": "approved"}).status_code == 409
    run_id = check(client, NAME)["id"]
    assert client.put(f"/runs/{run_id}/decision", json={"decision": "maybe"}).status_code == 422


def test_the_history_lists_the_latest_run_first(client):
    check(client, NAME)
    check(client, "muster-seminare-2026-0412.pdf")
    read(client, b"hello", "letter.pdf")
    latest, clean, overcharged = client.get("/runs").json()
    assert latest["file_name"] == "letter.pdf" and latest["problem"]
    assert (clean["supplier"], clean["verdict"]) == ("Muster Seminare GmbH", "ok")
    assert (overcharged["invoice_number"], overcharged["overcharge"]) == ("2026-117", "60.00")
    assert overcharged["gross_total"] == EXPECTED[NAME]["reading"]["gross_total"]
    assert 0 <= overcharged["seconds"] < 30


def test_page_pictures(client):
    run_id = check(client, NAME)["id"]
    picture = client.get(f"/runs/{run_id}/pages/1")
    assert picture.headers["content-type"] == "image/png"
    assert client.get(f"/runs/{run_id}/pages/2").status_code == 404
    assert picture.content != page_picture(pdf(NAME), 0), "the overcharged line is circled"
    correct = check(client, CORRECT)["id"]
    assert client.get(f"/runs/{correct}/pages/1").content == page_picture(pdf(CORRECT), 0)


def test_an_unexpected_error_becomes_a_sentence(settings, monkeypatch):
    monkeypatch.setattr("invoice_check.api.read_pdf", lambda _: 1 / 0)
    client = TestClient(create_app(settings), base_url="http://127.0.0.1",
                        headers={TOKEN_HEADER: settings.token},
                        raise_server_exceptions=False)  # fmt: skip
    answer = read(client, pdf(NAME))
    assert answer.status_code == 500 and "Try again" in answer.json()["problem"]


def test_clauses_for_the_vector_database(client):
    clauses = client.get("/clauses").json()
    assert len(clauses) == 76
    assert {"supplier_id", "clause_id", "heading", "text"} == set(clauses[0])


@pytest.mark.parametrize("path", ["/runs", "/clauses", "/runs/x", "/runs/x/pages/1"])
def test_other_programs_and_websites_are_kept_out(client, path):
    assert client.get(path, headers={TOKEN_HEADER: "wrong"}).status_code == 403
    assert client.get(path, headers={"Host": "evil.example"}).status_code == 400


def test_nothing_works_without_a_token(settings):
    from dataclasses import replace

    app = create_app(replace(settings, token=""))
    client = TestClient(app, base_url="http://127.0.0.1", headers={TOKEN_HEADER: ""})
    assert client.get("/runs").status_code == 403
    assert client.get("/health").status_code == 200


def test_an_unknown_run_is_not_found(client):
    assert client.get("/runs/none").status_code == 404
    assert client.post("/compare", json={"run_id": "none"}).status_code == 404
