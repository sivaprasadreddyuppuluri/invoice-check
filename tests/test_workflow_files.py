"""The workflow files themselves: complete, without secrets, and in step with the service."""

import json
import re
from pathlib import Path

import pytest

from invoice_check.api import create_app
from invoice_check.config import COLLECTION, HOST, Settings
from invoice_check.run import WORKFLOWS

FOLDER = Path(__file__).resolve().parents[1] / "workflows"
FLOWS = {file.name: json.loads(file.read_text(encoding="utf-8")) for file in FOLDER.glob("*.json")}


def test_the_start_program_knows_every_workflow():
    assert {name: flow["id"] for name, flow in FLOWS.items()} == WORKFLOWS


@pytest.mark.parametrize("name", FLOWS)
def test_all_connections_lead_to_existing_steps(name):
    steps = {node["name"] for node in FLOWS[name]["nodes"]}
    assert len(steps) == len(FLOWS[name]["nodes"])
    for start, kinds in FLOWS[name]["connections"].items():
        targets = {link["node"] for kind in kinds.values() for links in kind for link in links}
        assert {start} | targets <= steps


@pytest.mark.parametrize("name", FLOWS)
def test_no_secrets_only_names_of_credentials(name):
    text = json.dumps(FLOWS[name])
    assert not re.search(r"AIza|AQ\.|apiKey|password|Bearer", text)
    for node in FLOWS[name]["nodes"]:
        for credential in node.get("credentials", {}).values():
            assert set(credential) == {"id", "name"}
        if node["type"].endswith("webhook"):
            assert node["parameters"]["authentication"] == "headerAuth"


def test_every_address_exists_on_this_computer(settings):
    known = {route.path for route in create_app(settings).routes}  # type: ignore[attr-defined]
    base = Settings()
    for flow in FLOWS.values():
        for url in re.findall(r"https?://[^\"\\]+", json.dumps(flow)):
            assert url.startswith(f"http://{HOST}:")
            if url.startswith(base.api_url):
                assert url.removeprefix(base.api_url) in known
            else:
                assert url == f"{base.qdrant_url}/collections/{COLLECTION}"


def test_every_step_that_can_fail_leads_to_an_explanation():
    flow = FLOWS["check-invoice.json"]
    for node in flow["nodes"]:
        if node.get("onError") == "continueErrorOutput":
            outputs = flow["connections"][node["name"]]["main"]
            assert [link["node"] for link in outputs[1]] == ["Explain the problem"]
