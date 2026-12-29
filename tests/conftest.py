import pytest

from invoice_check.config import TOKEN_HEADER, Settings

TOKEN = "test-token"


@pytest.fixture
def settings(tmp_path):
    return Settings(token=TOKEN, data_dir=tmp_path)


@pytest.fixture
def client(settings):
    from fastapi.testclient import TestClient

    from invoice_check.api import create_app

    return TestClient(
        create_app(settings), base_url="http://127.0.0.1", headers={TOKEN_HEADER: TOKEN}
    )
