"""The sample invoices with their right answers."""

import json
from pathlib import Path

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
EXPECTED = {
    invoice["file"]: invoice
    for invoice in json.loads((SAMPLES / "expected.json").read_text(encoding="utf-8"))["invoices"]
}


def pdf(name: str) -> bytes:
    return (SAMPLES / "invoices" / name).read_bytes()


def check(client, name: str, **changes) -> dict:
    """Runs the steps in the order the workflow does, with a stand-in for the AI model."""
    expected = {**EXPECTED[name], **changes}
    started = client.post("/read", files={"file": (name, pdf(name), "application/pdf")}).json()
    run_id = started["run_id"]
    confirmed = client.post("/confirm", json={"run_id": run_id, "answer": expected["reading"]})
    assert confirmed.status_code == 200, confirmed.text
    matches = expected["matches"] if confirmed.json()["lines"] else []
    compared = client.post("/compare", json={"run_id": run_id, "matches": matches})
    assert compared.status_code == 200, compared.text
    return client.get(f"/runs/{run_id}").json()
