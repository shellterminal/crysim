from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.coinbase import MockCoinbaseClient


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        APP_API_KEY="test-key",
        APP_SECRET_KEY="secret",
        DATABASE_URL=f"sqlite:///{tmp_path / 'test.db'}",
        REDIS_URL="redis://localhost:6379/9",
        RUN_JOBS_INLINE=True,
        APP_ENV="test",
        PROMETHEUS_ENABLED=False,
    )


@pytest.fixture
def client(settings: Settings) -> TestClient:
    app = create_app(settings=settings, coinbase_client=MockCoinbaseClient())
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def headers() -> dict[str, str]:
    return {"X-Agent-API-Key": "test-key"}
