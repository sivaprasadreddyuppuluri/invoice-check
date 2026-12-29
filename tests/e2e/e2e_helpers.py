"""The running app for the browser tests, with a stand-in for n8n and the AI model.

The app and the service are real. Loaded as a pytest plugin, so all browser tests share them.
"""

import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

import httpx
import pytest
import uvicorn
from fastapi import FastAPI, Request, UploadFile
from fastapi.testclient import TestClient
from playwright.sync_api import Browser, Page, sync_playwright
from sample_data import EXPECTED

from invoice_check.api import create_app
from invoice_check.config import TOKEN_HEADER, Settings
from invoice_check.tools import PROJECT_DIR

TOKEN = "browser-test"
# Streamlit has finished: nothing marked stale, no "Running" indicator, no fading.
IDLE = """() =>
    !document.querySelector('[data-stale="true"]') &&
    !document.querySelector('[data-testid="stStatusWidget"]') &&
    !document.querySelector('[data-testid="stSpinner"]') &&
    document.getAnimations().every(a => a.playState !== "running" ||
        a.effect?.getComputedTiming().iterations === Infinity)"""


@dataclass
class Workflow:
    """Runs the steps in the order n8n does, with the right answers instead of an AI model."""

    api: TestClient
    problem: tuple[str, str] | None = None  # step and error to fail with
    before: Callable[[], None] = field(default=lambda: None)

    def check(self, name: str, data: bytes) -> dict:
        self.before()
        started = self.api.post("/read", files={"file": (name, data)}).json()
        if "problem" in started:
            return started
        run_id = started["run_id"]
        if self.problem:
            step, error = self.problem
            failure = {"run_id": run_id, "step": step, "error": error}
            return self.api.post("/failed", json=failure).json()
        expected = next(
            (e for file, e in EXPECTED.items() if file == name),
            next(e for e in EXPECTED.values() if e["reading"]["invoice_number"] in started["text"]),
        )
        answer = {"run_id": run_id, "answer": expected["reading"]}
        self.api.post("/confirm", json=answer)
        matches = {"run_id": run_id, "matches": expected["matches"]}
        return self.api.post("/compare", json=matches).json()


@dataclass
class App:
    url: str
    workflow: Workflow


def _serve(app: FastAPI, port: int) -> uvicorn.Server:
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    return server


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> Iterator[App]:
    """A fresh app with an empty history for each file of browser tests."""
    from ports import free_ports

    app_port, api_port, n8n_port = free_ports(3)
    data = tmp_path_factory.mktemp("app")
    settings = Settings(app_port=app_port, api_port=api_port, n8n_port=n8n_port, token=TOKEN,
                        data_dir=data)  # fmt: skip
    service = create_app(settings)
    workflow = Workflow(
        TestClient(service, base_url="http://127.0.0.1", headers={TOKEN_HEADER: TOKEN})
    )
    n8n = FastAPI()

    @n8n.post("/webhook/check-invoice")
    def check(file: UploadFile, request: Request) -> dict:
        assert request.headers[TOKEN_HEADER] == TOKEN
        return workflow.check(file.filename or "", file.file.read())

    servers = [_serve(service, api_port), _serve(n8n, n8n_port)]
    env = {**os.environ, "INVOICE_CHECK_TOKEN": TOKEN, "INVOICE_CHECK_DATA_DIR": str(data),
           "INVOICE_CHECK_API_PORT": str(api_port), "INVOICE_CHECK_N8N_PORT": str(n8n_port)}  # fmt: skip
    url = f"http://localhost:{app_port}"
    with (data / "streamlit.log").open("w") as log:
        streamlit = subprocess.Popen(
            [sys.executable, "-m", "streamlit", "run", "src/invoice_check/app.py",
             "--server.headless", "true", "--server.port", str(app_port)],
            cwd=PROJECT_DIR, env=env, stdout=log, stderr=subprocess.STDOUT,
        )  # fmt: skip
        try:
            until = time.monotonic() + 30
            while time.monotonic() < until:
                try:
                    if httpx.get(f"{url}/_stcore/health", timeout=1).status_code == 200:
                        break
                except httpx.HTTPError:
                    time.sleep(0.1)
            else:
                pytest.fail((data / "streamlit.log").read_text())
            yield App(url, workflow)
        finally:
            streamlit.terminate()
            streamlit.wait(timeout=10)
            for server in servers:
                server.should_exit = True


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture(params=[pytest.param({"width": 1280, "height": 900}, id="desktop")])
def page(request, browser: Browser, app: App) -> Iterator[Page]:
    """A new browser window that can only reach the app."""
    app.workflow.problem, app.workflow.before = None, lambda: None
    window = browser.new_context(viewport=request.param)
    tab = window.new_page()
    tab.set_default_timeout(15_000)

    def only_the_app(route) -> None:
        inside = route.request.url.startswith((app.url, "data:", "blob:"))
        route.continue_() if inside else route.abort()

    tab.route("**/*", only_the_app)
    yield tab
    window.close()


def settle(page: Page) -> None:
    page.wait_for_load_state()
    page.wait_for_function(IDLE)
    page.wait_for_timeout(150)
    page.wait_for_function(IDLE)


def open_page(page: Page, app: App, path: str = "/") -> None:
    page.goto(app.url + path)
    page.get_by_role("heading", level=1).wait_for()
    settle(page)


def choose_sample(page: Page, what: str) -> None:
    page.get_by_role("combobox", name="Sample invoice").click()
    page.get_by_role("option", name=re.compile(re.escape(what))).first.click()
    settle(page)


def check_sample(page: Page, app: App, what: str) -> None:
    open_page(page, app)
    choose_sample(page, what)
    page.get_by_role("button", name="Check this sample").click()
    page.get_by_role("heading", name="Your decision").wait_for()
    settle(page)
