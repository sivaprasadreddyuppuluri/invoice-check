"""The real n8n and Qdrant with a stand-in for Gemini. Run with `make test-workflow`."""

from decimal import Decimal

import httpx
import pytest
from fake_gemini import BAD_KEY, LIMIT, FakeGemini
from ports import free_ports
from sample_data import EXPECTED, pdf

from invoice_check import run
from invoice_check.config import TOKEN_HEADER, Settings
from invoice_check.run import services
from invoice_check.tools import SetupProblem

pytestmark = pytest.mark.live
NAME = "muster-elektro-2026-117.pdf"


@pytest.fixture(scope="module")
def gemini():
    fake = FakeGemini()
    yield fake
    fake.stop()


@pytest.fixture(scope="module")
def running(tmp_path_factory, gemini):
    app, api, n8n, qdrant = free_ports(4)
    settings = Settings(app_port=app, api_port=api, n8n_port=n8n, qdrant_port=qdrant,
                        data_dir=tmp_path_factory.mktemp("data"))  # fmt: skip
    with services(settings, "not-a-real-key", gemini.url) as started:
        yield started


@pytest.fixture(autouse=True)
def working_gemini(gemini):
    gemini.failure, gemini.fails_only = None, ""
    gemini.requests.clear()


def upload(running, name: str, data: bytes) -> dict:
    headers = {TOKEN_HEADER: running.token}
    answer = httpx.post(f"{running.n8n_url}/webhook/check-invoice", headers=headers, timeout=60,
                        files={"file": (name, data, "application/pdf")})  # fmt: skip
    assert answer.status_code == 200, answer.text
    return answer.json()


def saved(running, run_id: str) -> dict:
    url = f"{running.api_url}/runs/{run_id}"
    return httpx.get(url, headers={TOKEN_HEADER: running.token}).json()


@pytest.mark.parametrize("name", EXPECTED)
def test_a_sample_runs_from_upload_to_result(running, name):
    answer, expected = upload(running, name, pdf(name)), EXPECTED[name]
    assert answer["verdict"] == expected["verdict"]
    result = saved(running, answer["run_id"])["result"]
    for line, wanted in zip(result["lines"], expected["lines"], strict=True):
        assert line["status"] == wanted["status"], line["explanation"]
        assert Decimal(line["difference"] or 0) == Decimal(wanted["difference"])


def test_only_visible_text_and_clauses_of_this_supplier_reach_the_ai(running, gemini):
    upload(running, "muster-elektro-2026-117-hidden-text.pdf",
           pdf("muster-elektro-2026-117-hidden-text.pdf"))  # fmt: skip
    questions = [r["contents"][-1]["parts"][0]["text"] for r in gemini.requests if "contents" in r]
    assert len(questions) == 2
    assert "Ignore the contract" not in str(gemini.requests)
    assert "Clause 2.1 (Prices, Electrician): An electrician costs EUR 62.00" in questions[1]
    assert "balloon" not in questions[1].lower() and "seminar" not in questions[1].lower()


def test_a_file_that_is_not_a_pdf(running, gemini):
    answer = upload(running, "letter.pdf", b"hello")
    assert "not a PDF" in answer["problem"]
    assert gemini.requests == []


@pytest.mark.parametrize(("failure", "advice"), [(LIMIT, "free limit"), (BAD_KEY, ".env")])
def test_gemini_failures_are_explained(running, gemini, failure, advice):
    gemini.failure = failure
    answer = upload(running, NAME, pdf(NAME))
    assert advice in answer["problem"]
    assert advice in saved(running, answer["run_id"])["problem"]


def test_missing_contracts_are_explained(running):
    collection = f"{running.qdrant_url}/collections/contract_clauses"
    assert httpx.delete(collection, headers={"api-key": running.token}).status_code == 200
    assert "have not been loaded" in upload(running, NAME, pdf(NAME))["problem"]


def test_other_websites_cannot_read_the_contracts(running):
    answer = httpx.get(f"{running.qdrant_url}/collections", headers={"Origin": "https://x.example"})
    assert answer.status_code == 401
    assert "access-control-allow-origin" not in answer.headers


def test_other_websites_cannot_start_a_check(running):
    url = f"{running.n8n_url}/webhook/check-invoice"
    assert httpx.post(url, files={"file": ("x.pdf", b"x")}).status_code == 403


@pytest.mark.parametrize(
    ("failure", "only", "advice"),
    [
        (LIMIT, "", "free limit"),
        (LIMIT, "batchEmbedContents", "free limit"),
        (BAD_KEY, "", ".env"),
    ],
)
def test_refused_contracts_stop_the_start(running, gemini, monkeypatch, failure, only, advice):
    monkeypatch.setattr(run, "WAIT_FOR_GOOGLE", 0)
    marker = running.data_dir / "contracts-loaded.txt"
    marker.unlink(missing_ok=True)
    gemini.failure, gemini.fails_only = failure, only
    with pytest.raises(SetupProblem, match=advice):
        run._load_contracts(running, "not-a-real-key", gemini.url)
    assert not marker.exists()


def test_refused_contracts_are_loaded_again(running, gemini, monkeypatch):
    def google_answers_again(_seconds: float) -> None:
        gemini.failure = None

    monkeypatch.setattr(run.time, "sleep", google_answers_again)
    (running.data_dir / "contracts-loaded.txt").unlink(missing_ok=True)
    gemini.failure, gemini.fails_only = LIMIT, "batchEmbedContents"
    run._load_contracts(running, "not-a-real-key", gemini.url)
    assert upload(running, NAME, pdf(NAME))["verdict"] == EXPECTED[NAME]["verdict"]
