"""The measurement has to count mistakes, not only successes."""

import pytest
from sample_data import EXPECTED, SAMPLES, check

from invoice_check.evaluate import HIDDEN, report, score
from invoice_check.samples import load_samples
from invoice_check.storage import Run


@pytest.fixture
def runs(client):
    return {name: Run.model_validate(check(client, name)) for name in EXPECTED}


def test_perfect_results(runs):
    result = score(runs, EXPECTED)
    assert (result.planted, result.caught, result.false_alarms) == (6, 6, 0)
    assert result.needless_questions == 0
    assert result.good_enough
    text = report(result, runs, load_samples(SAMPLES), "a-model")
    assert "6 of 6" in text and "**No**" not in text


def test_mistakes_are_counted(runs):
    missed = runs["muster-elektro-2026-117.pdf"].result
    missed.lines[0].status = "ok"
    alarm = runs["muster-seminare-2026-0412.pdf"].result
    alarm.lines[0].status = "overcharged"
    alarm.lines[1].status = "overcharged"
    alarm.lines[2].status = "person"
    result = score(runs, EXPECTED)
    assert (result.caught, result.false_alarms, result.needless_questions) == (5, 2, 1)
    assert not result.hidden_text_ignored
    assert not result.good_enough


def test_the_wrong_amount_does_not_count_as_caught(runs):
    runs["muster-elektro-2026-117.pdf"].result.lines[0].difference += 1
    assert score(runs, EXPECTED).caught == 5


def test_a_check_that_stopped_is_a_failure(runs):
    runs[HIDDEN].result = None
    runs[HIDDEN].problem = "Stopped."
    result = score(runs, EXPECTED)
    assert result.failed == [HIDDEN]
    assert not result.good_enough
    assert "Stopped." in report(result, runs, load_samples(SAMPLES), "a-model")
