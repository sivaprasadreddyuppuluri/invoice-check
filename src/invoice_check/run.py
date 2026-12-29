"""Starts everything Invoice Check needs with one command, and stops it again.

Four programs run on this computer only: Qdrant (search), the service (`api.py`), n8n (the
workflow) and the app. Their data and logs are in `data/`.
"""

import hashlib
import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import httpx
from dotenv import dotenv_values

from invoice_check.config import COLLECTION, GEMINI_URL, HOST, TOKEN_HEADER, Settings
from invoice_check.contracts import load_contracts
from invoice_check.failures import REFUSED, explain
from invoice_check.tools import PROJECT_DIR, SetupProblem, n8n_command, qdrant_command

WORKFLOWS = {"check-invoice.json": "invoiceCheck0001", "load-contracts.json": "loadContracts001"}
START_SECONDS = 90
WAIT_FOR_GOOGLE = 60  # seconds; the free limit counts per minute


def _setting(name: str) -> str:
    """A value from the environment or the file .env."""
    return (os.environ.get(name) or dotenv_values(PROJECT_DIR / ".env").get(name) or "").strip()


def workflow_text(settings: Settings, name: str) -> str:
    """A workflow file with the models from .env, if someone chose others there."""
    text = (settings.workflows_dir / name).read_text(encoding="utf-8")
    for variable, kind in (("GEMINI_MODEL", "lmChat"), ("GEMINI_EMBEDDING_MODEL", "embeddings")):
        if model := _setting(variable).removeprefix("models/"):
            flow = json.loads(text)
            for node in flow["nodes"]:
                if node["type"].rpartition(".")[2].startswith(kind):
                    node["parameters"]["modelName"] = f"models/{model}"
            text = json.dumps(flow)
    return text


def gemini_key() -> str:
    name = "GEMINI_API_KEY"
    key = _setting(name)
    if not key:
        raise SetupProblem(
            "The Gemini key is missing. Create a free key at https://aistudio.google.com/apikey, "
            f"open the file .env in this folder and put the key after {name}="
        )
    return key


@contextmanager
def services(settings: Settings, key: str, gemini_url: str = GEMINI_URL) -> Iterator[Settings]:
    """Runs Qdrant, the service and n8n, with the contracts loaded. Stops them at the end."""
    settings = replace(settings, token=secrets.token_urlsafe(24))
    _check_installed()
    _check_ports(settings)
    logs = settings.data_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    processes: dict[str, subprocess.Popen] = {}

    def start(name: str, command: list[str], folder: Path, env: dict[str, str], url: str) -> None:
        with (logs / f"{name}.log").open("w", encoding="utf-8") as log:
            processes[name] = subprocess.Popen(
                command, cwd=folder, env=_environment(env), stdout=log, stderr=subprocess.STDOUT
            )
        _wait(name, processes[name], url, logs)

    try:
        print("Starting the contract search …", flush=True)
        qdrant_dir = settings.data_dir / "qdrant"
        qdrant_dir.mkdir(exist_ok=True)
        start("qdrant", [str(qdrant_command())], qdrant_dir, _qdrant_env(settings),
              f"{settings.qdrant_url}/readyz")  # fmt: skip
        start("service", _service_command(settings), PROJECT_DIR, _service_env(settings),
              f"{settings.api_url}/health")  # fmt: skip
        print("Starting the workflow …", flush=True)
        _prepare_n8n(settings, key, gemini_url, logs)
        start("n8n", [str(n8n_command()), "start"], settings.data_dir, _n8n_env(settings),
              f"{settings.n8n_url}/healthz/readiness")  # fmt: skip
        try:
            _wait_for_workflows(settings)
            _load_contracts(settings, key, gemini_url)
        except httpx.HTTPError as error:
            raise SetupProblem(
                "Loading the contracts took too long or was interrupted. Check your internet "
                "connection and try again."
            ) from error
        yield settings
    finally:
        _stop(processes)


def _environment(more: dict[str, str]) -> dict[str, str]:
    """The Gemini key stays out of the other programs. n8n gets it as an encrypted credential."""
    return {**{k: v for k, v in os.environ.items() if k != "GEMINI_API_KEY"}, **more}


def _qdrant_env(settings: Settings) -> dict[str, str]:
    return {
        "QDRANT__SERVICE__HOST": HOST,
        "QDRANT__SERVICE__HTTP_PORT": str(settings.qdrant_port),
        "QDRANT__SERVICE__GRPC_PORT": str(settings.qdrant_port + 1),
        "QDRANT__TELEMETRY_DISABLED": "true",
        # Without these two, every website open in the browser could read the contracts.
        "QDRANT__SERVICE__API_KEY": settings.token,
        "QDRANT__SERVICE__ENABLE_CORS": "false",
    }


def _service_command(settings: Settings) -> list[str]:
    return [sys.executable, "-m", "uvicorn", "invoice_check.api:create_app", "--factory",
            "--host", HOST, "--port", str(settings.api_port)]  # fmt: skip


def _service_env(settings: Settings) -> dict[str, str]:
    return {
        "INVOICE_CHECK_TOKEN": settings.token,
        "INVOICE_CHECK_DATA_DIR": str(settings.data_dir),
        "INVOICE_CHECK_API_PORT": str(settings.api_port),
        "INVOICE_CHECK_N8N_PORT": str(settings.n8n_port),
        "INVOICE_CHECK_QDRANT_PORT": str(settings.qdrant_port),
        "INVOICE_CHECK_APP_PORT": str(settings.app_port),
    }


def _n8n_env(settings: Settings) -> dict[str, str]:
    return {
        "N8N_USER_FOLDER": str(settings.data_dir / "n8n"),
        "N8N_PORT": str(settings.n8n_port),
        "N8N_LISTEN_ADDRESS": HOST,
        "N8N_RUNNERS_BROKER_PORT": str(settings.n8n_port + 1),
        "N8N_DIAGNOSTICS_ENABLED": "false",
        "N8N_VERSION_NOTIFICATIONS_ENABLED": "false",
        "N8N_TEMPLATES_ENABLED": "false",
        "N8N_PERSONALIZATION_ENABLED": "false",
    }


def _prepare_n8n(settings: Settings, key: str, gemini_url: str, logs: Path) -> None:
    """Gives n8n the workflows and what they need to log in to the other programs."""
    credentials = [
        {"id": "invoicecheckhdr1", "name": "Invoice Check token", "type": "httpHeaderAuth",
         "data": {"name": TOKEN_HEADER, "value": settings.token}},
        {"id": "invoicecheckgem1", "name": "Gemini API", "type": "googlePalmApi",
         "data": {"host": gemini_url, "apiKey": key}},
        {"id": "invoicecheckqdr1", "name": "Qdrant on this computer", "type": "qdrantApi",
         "data": {"qdrantUrl": settings.qdrant_url, "apiKey": settings.token}},
    ]  # fmt: skip
    defaults = Settings(app_port=8501, api_port=8600, n8n_port=5678, qdrant_port=6333)
    # Only this user can read a temporary folder, and it is gone after the import.
    with tempfile.TemporaryDirectory() as folder, (logs / "n8n-import.log").open("w") as log:
        secret = Path(folder, "credentials.json")
        secret.write_text(json.dumps(credentials), encoding="utf-8")
        flows = Path(folder, "workflows")
        flows.mkdir()
        for name in WORKFLOWS:
            text = workflow_text(settings, name)
            text = text.replace(defaults.api_url, settings.api_url)
            text = text.replace(defaults.qdrant_url, settings.qdrant_url)
            (flows / name).write_text(text, encoding="utf-8")
        for command in (
            ["import:credentials", f"--input={secret}"],
            ["import:workflow", "--separate", f"--input={flows}"],
            *(["publish:workflow", f"--id={workflow}"] for workflow in WORKFLOWS.values()),
        ):
            done = subprocess.run(
                [str(n8n_command()), *command],
                env=_environment(_n8n_env(settings)),
                stdout=log,
                stderr=subprocess.STDOUT,
                check=False,
            )
            if done.returncode != 0:
                raise SetupProblem(f"The workflow could not be loaded into n8n. See {log.name}.")


def _wait_for_workflows(settings: Settings) -> None:
    """n8n reports that it is ready a moment before its workflows are."""
    until = time.monotonic() + START_SECONDS
    for path in ("check-invoice", "load-contracts"):
        # Without the token nothing starts: 403 means the workflow is there, 404 not yet.
        while httpx.post(f"{settings.n8n_url}/webhook/{path}", timeout=10).status_code == 404:
            if time.monotonic() > until:
                raise SetupProblem("The workflow did not start in n8n. Please try again.")
            time.sleep(0.2)


def _load_contracts(settings: Settings, key: str, gemini_url: str) -> None:
    """Loads the clauses into Qdrant, but only if they or the workflow for it have changed."""
    contracts = load_contracts(settings.contracts_dir)
    clauses = [clause for contract in contracts.values() for clause in contract.clauses]
    workflow = workflow_text(settings, "load-contracts.json")
    version = hashlib.sha256((repr(clauses) + workflow).encode()).hexdigest()
    marker = settings.data_dir / "contracts-loaded.txt"
    if (
        marker.exists()
        and marker.read_text() == version
        and _saved_clauses(settings) == len(clauses)
    ):
        return
    marker.unlink(missing_ok=True)
    print(f"Loading {len(contracts)} contracts with {len(clauses)} clauses …", flush=True)
    for last_try in (False, True):
        answer = httpx.post(
            f"{settings.n8n_url}/webhook/load-contracts",
            headers={TOKEN_HEADER: settings.token},
            timeout=180,
        )
        if answer.status_code != 200:
            problem = explain("search", answer.text)
        elif _saved_clauses(settings) == len(clauses):
            marker.write_text(version)
            return
        else:
            problem = _why_refused(workflow, key, gemini_url)
        if last_try or problem != REFUSED:
            raise SetupProblem(f"The contracts could not be loaded. {problem}")
        print(
            "Google did not answer for all clauses, often because of its free limit per minute. "
            f"Trying again in {WAIT_FOR_GOOGLE} seconds …",
            flush=True,
        )
        time.sleep(WAIT_FOR_GOOGLE)


def _saved_clauses(settings: Settings) -> int:
    """What is really there. n8n also reports success when Google refused and nothing was saved."""
    answer = httpx.post(
        f"{settings.qdrant_url}/collections/{COLLECTION}/points/count",
        headers={"api-key": settings.token},
        json={"exact": True},
        timeout=10,
    )
    return answer.json()["result"]["count"] if answer.status_code == 200 else 0


def _why_refused(workflow: str, key: str, gemini_url: str) -> str:
    """n8n does not pass Google's reason on, so this asks Google once more, directly."""
    nodes = json.loads(workflow)["nodes"]
    model = next(n for n in nodes if n["name"] == "Gemini embeddings")["parameters"]["modelName"]
    answer = httpx.post(
        f"{gemini_url}/v1beta/{model}:embedContent",
        headers={"x-goog-api-key": key},
        json={"content": {"parts": [{"text": "test"}]}},
        timeout=30,
    )
    if answer.status_code in (200, 429) or answer.status_code >= 500:
        return REFUSED
    return explain("search", answer.text)


def _check_installed() -> None:
    if not n8n_command().exists() or not qdrant_command().exists():
        raise SetupProblem("n8n or Qdrant is not installed yet. Run 'make setup' first.")


def _check_ports(settings: Settings) -> None:
    ports = {
        "INVOICE_CHECK_APP_PORT": settings.app_port,
        "INVOICE_CHECK_API_PORT": settings.api_port,
        "INVOICE_CHECK_N8N_PORT": settings.n8n_port,
        "INVOICE_CHECK_QDRANT_PORT": settings.qdrant_port,
    }
    for name, port in ports.items():
        with socket.socket() as probe:
            if probe.connect_ex((HOST, port)) == 0:
                raise SetupProblem(
                    f"Another program already uses port {port}. Maybe Invoice Check is already "
                    f"running. Stop that program, or choose another port with {name}."
                )


def _wait(name: str, process: subprocess.Popen, url: str, logs: Path) -> None:
    until = time.monotonic() + START_SECONDS
    while time.monotonic() < until:
        if process.poll() is not None:
            break
        try:
            if httpx.get(url, timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    raise SetupProblem(f"'{name}' did not start. The reason is in {logs / f'{name}.log'}.")


def _stop(processes: dict[str, subprocess.Popen]) -> None:
    for process in reversed(processes.values()):
        process.terminate()
    for process in processes.values():
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


def stop_cleanly_on_signals() -> None:
    """Closing the window or a stop signal ends the program like Ctrl+C, so all parts stop too."""
    names = [name for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name)]

    def stop(*_) -> None:
        for name in names:  # a second signal must not interrupt the stopping
            signal.signal(getattr(signal, name), signal.SIG_IGN)
        raise KeyboardInterrupt

    for name in names:
        signal.signal(getattr(signal, name), stop)


def main() -> int:
    stop_cleanly_on_signals()
    settings = Settings()
    try:
        with services(settings, gemini_key()) as running:
            app = Path(__file__).with_name("app.py")
            print(f"\nInvoice Check: http://localhost:{running.app_port}")
            print(f"Workflow in n8n: http://localhost:{running.n8n_port}")
            print("Stop with Ctrl+C.\n", flush=True)
            return subprocess.run(
                [sys.executable, "-m", "streamlit", "run", str(app),
                 "--server.port", str(running.app_port)],
                cwd=PROJECT_DIR, env=_environment(_service_env(running)), check=False,
            ).returncode  # fmt: skip
    except SetupProblem as problem:
        print(f"\nInvoice Check could not start: {problem}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
