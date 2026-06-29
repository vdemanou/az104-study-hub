from __future__ import annotations

import os
import tempfile
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_ROOT = Path(tempfile.mkdtemp(prefix="az104-tests-"))
os.environ.update(
    {
        "SESSION_SECRET": "test-session-secret-that-is-longer-than-thirty-two-characters",
        "ADMIN_USERNAME": "elthinker",
        "ADMIN_PASSWORD": "A-very-strong-test-password-123!",
        "DATABASE_PATH": str(TEST_ROOT / "test.db"),
        "SEED_DIRECTORY": str(Path(__file__).resolve().parents[1] / "data"),
        "ENVIRONMENT": "test",
        "SECURE_COOKIES": "false",
        "TRUSTED_HOSTS": "testserver,localhost,127.0.0.1",
    }
)

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()
from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client
