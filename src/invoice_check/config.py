"""Where things are. Everything listens on this computer only."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from invoice_check.tools import PROJECT_DIR

HOST = "127.0.0.1"
# Every call between the parts carries this header, so no website can start one.
TOKEN_HEADER = "X-Invoice-Check"
COLLECTION = "contract_clauses"
GEMINI_URL = "https://generativelanguage.googleapis.com"
MAX_FILE_MB = 10


def _path(name: str, default: Path) -> Path:
    return Path(os.environ.get(name) or default)


def _port(name: str, default: int) -> int:
    return int(os.environ.get(name) or default)


@dataclass(frozen=True)
class Settings:
    app_port: int = field(default_factory=lambda: _port("INVOICE_CHECK_APP_PORT", 8501))
    api_port: int = field(default_factory=lambda: _port("INVOICE_CHECK_API_PORT", 8600))
    n8n_port: int = field(default_factory=lambda: _port("INVOICE_CHECK_N8N_PORT", 5678))
    qdrant_port: int = field(default_factory=lambda: _port("INVOICE_CHECK_QDRANT_PORT", 6333))
    token: str = field(default_factory=lambda: os.environ.get("INVOICE_CHECK_TOKEN", ""))
    data_dir: Path = field(
        default_factory=lambda: _path("INVOICE_CHECK_DATA_DIR", PROJECT_DIR / "data")
    )
    samples_dir: Path = PROJECT_DIR / "samples"
    workflows_dir: Path = PROJECT_DIR / "workflows"

    @property
    def api_url(self) -> str:
        return f"http://{HOST}:{self.api_port}"

    @property
    def n8n_url(self) -> str:
        return f"http://{HOST}:{self.n8n_port}"

    @property
    def qdrant_url(self) -> str:
        return f"http://{HOST}:{self.qdrant_port}"

    @property
    def contracts_dir(self) -> Path:
        return self.samples_dir / "contracts"

    @property
    def database(self) -> Path:
        return self.data_dir / "invoice-check.sqlite"
