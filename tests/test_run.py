"""Stopping has to stop every part, or the next start finds its ports taken."""

import os
import signal
import subprocess
import sys

import pytest

from invoice_check.config import Settings
from invoice_check.run import workflow_text

PROGRAM = """
import subprocess, sys, time
from contextlib import contextmanager
from invoice_check import run

@contextmanager
def services(settings, key):
    part = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        print(part.pid, flush=True)
        time.sleep(60)
        yield settings
    finally:
        run._stop({"part": part})

run.services = services
run.gemini_key = lambda: "not-a-real-key"
raise SystemExit(run.main())
"""


@pytest.mark.parametrize("name", ["SIGINT", "SIGTERM", "SIGHUP"])
def test_every_way_of_stopping_also_stops_the_parts(name):
    if not hasattr(signal, name):
        pytest.skip(f"{name} does not exist on this system")
    with subprocess.Popen(
        [sys.executable, "-c", PROGRAM], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    ) as program:
        assert program.stdout
        part = int(program.stdout.readline())
        program.send_signal(getattr(signal, name))
        output, errors = program.communicate(timeout=20)
    try:
        os.kill(part, 0)
    except ProcessLookupError:
        pass
    else:
        os.kill(part, signal.SIGKILL)
        pytest.fail("A part was still running.")
    assert program.returncode == 0, errors
    assert "Stopped." in output


def test_other_models_can_be_chosen_in_the_settings(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "gemini-next")
    monkeypatch.setenv("GEMINI_EMBEDDING_MODEL", "models/embedding-next")
    check, load = (
        workflow_text(Settings(), f"{n}.json") for n in ("check-invoice", "load-contracts")
    )
    assert '"models/gemini-next"' in check and '"models/embedding-next"' in check
    assert '"models/embedding-next"' in load and "gemini-embedding-001" not in check + load
