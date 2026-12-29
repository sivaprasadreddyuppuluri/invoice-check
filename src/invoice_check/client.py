"""How the app talks to n8n and the service."""

import httpx

from invoice_check.api import RunSummary
from invoice_check.config import TOKEN_HEADER, Settings
from invoice_check.storage import Run

RESTART = "Stop Invoice Check with Ctrl+C in the terminal and start it again with 'make dev'."
LONGEST_CHECK = 180  # seconds


class ServiceProblem(Exception):
    """Something did not work. The message says what to do next."""


class Client:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._http = httpx.Client(headers={TOKEN_HEADER: settings.token}, timeout=30)

    def check(self, file_name: str, pdf: bytes) -> Run:
        """Starts the workflow in n8n and waits for the result."""
        try:
            answer = self._http.post(
                f"{self.settings.n8n_url}/webhook/check-invoice",
                files={"file": (file_name, pdf, "application/pdf")},
                timeout=LONGEST_CHECK,
            )
        except httpx.TimeoutException as error:
            raise ServiceProblem("The check takes too long. Please try again.") from error
        except httpx.HTTPError as error:
            raise ServiceProblem(f"The workflow (n8n) is not running. {RESTART}") from error
        try:
            found = answer.json()
            run_id, problem = found.get("run_id"), found.get("problem")
        except (ValueError, AttributeError) as error:
            raise ServiceProblem(f"The workflow (n8n) stopped unexpectedly. {RESTART}") from error
        if not run_id:
            raise ServiceProblem(problem or f"The workflow (n8n) stopped unexpectedly. {RESTART}")
        return self.run(run_id)

    def run(self, run_id: str) -> Run:
        return Run.model_validate(self._call("GET", f"/runs/{run_id}").json())

    def runs(self) -> list[RunSummary]:
        return [RunSummary.model_validate(run) for run in self._call("GET", "/runs").json()]

    def decide(self, run_id: str, decision: str, note: str) -> Run:
        body = {"decision": decision, "note": note}
        return Run.model_validate(self._call("PUT", f"/runs/{run_id}/decision", json=body).json())

    def page(self, run_id: str, number: int) -> bytes | None:
        """A picture of the page, or None after the last page."""
        answer = self._call("GET", f"/runs/{run_id}/pages/{number}", missing_is_fine=True)
        return answer.content if answer.status_code == 200 else None

    def _call(
        self, method: str, path: str, *, missing_is_fine: bool = False, json: dict | None = None
    ) -> httpx.Response:
        try:
            answer = self._http.request(method, f"{self.settings.api_url}{path}", json=json)
        except httpx.HTTPError as error:
            raise ServiceProblem(f"The service is not running. {RESTART}") from error
        if answer.status_code == 404 and missing_is_fine:
            return answer
        if answer.status_code == 404:
            raise ServiceProblem("This check does not exist. Please choose one from the history.")
        if answer.status_code != 200:
            raise ServiceProblem(f"The service did not accept the request. {RESTART}")
        return answer
