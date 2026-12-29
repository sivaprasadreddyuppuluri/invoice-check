"""Every screen and state against WCAG 2.2 AA with axe, at laptop and phone width (AC12)."""

import threading

import pytest
from axe_playwright_python.sync_playwright import Axe
from e2e_helpers import check_sample, open_page
from test_journeys import both_sizes

WCAG_AA = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]


def assert_accessible(page, state: str) -> None:
    found = Axe().run(page, options={"runOnly": {"type": "tag", "values": WCAG_AA}}).response
    problems = [
        (rule["id"], node["target"], node["failureSummary"][:300])
        for rule in found["violations"]
        for node in rule["nodes"]
    ]
    assert problems == [], state


@both_sizes
def test_choosing_an_invoice(page, app):
    open_page(page, app, "/history")
    assert_accessible(page, "history, empty")
    open_page(page, app)
    assert_accessible(page, "choose an invoice")
    page.get_by_role("combobox", name="Sample invoice").click()
    page.get_by_role("option").first.wait_for()
    assert_accessible(page, "list of samples open")


@both_sizes
def test_while_checking_and_after_a_failure(page, app):
    app.workflow.problem = ("ai", "429")
    finish = threading.Event()
    app.workflow.before = lambda: finish.wait(20) and None
    open_page(page, app)
    page.get_by_role("button", name="Check this sample").click()
    page.get_by_text("Reading the invoice and searching").wait_for()
    assert_accessible(page, "checking")
    finish.set()
    page.get_by_role("alert").wait_for()
    assert_accessible(page, "check failed")


@both_sizes
@pytest.mark.parametrize(
    "what", ["Hourly rate too high", "Hidden instructions", "different data", "One line without"]
)
def test_results(page, app, what):
    check_sample(page, app, what)
    assert_accessible(page, what)


@both_sizes
def test_decision_and_history(page, app):
    check_sample(page, app, "Correct invoice")
    page.get_by_role("button", name="Approve").click()
    page.get_by_text("You approved this invoice on").wait_for()
    assert_accessible(page, "decided")
    open_page(page, app, "/history")
    assert_accessible(page, "history")
    open_page(page, app, "/?run=unknown")
    assert_accessible(page, "unknown run")
