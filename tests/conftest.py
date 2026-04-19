"""
CodeHawk Tests — shared fixtures and configuration
"""
from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

FIXTURES_DIR = Path(__file__).parent / "fixtures"

# テスト用の固定シークレット
TEST_WEBHOOK_SECRET = "test-webhook-secret-12345"
TEST_GITHUB_PAT = "ghp_test_personal_access_token"
TEST_ANTHROPIC_KEY = "sk-ant-test-key"


def make_signature(payload: bytes, secret: str) -> str:
    """テスト用HMAC-SHA256署名を生成する"""
    return "sha256=" + hmac.new(
        key=secret.encode("utf-8"),
        msg=payload,
        digestmod=hashlib.sha256,
    ).hexdigest()


@pytest.fixture
def pr_opened_payload() -> dict:
    """PR opened Webhookペイロード"""
    with (FIXTURES_DIR / "pr_opened.json").open() as f:
        return json.load(f)


@pytest.fixture
def pr_opened_bytes(pr_opened_payload) -> bytes:
    """バイト列に変換したペイロード"""
    return json.dumps(pr_opened_payload, separators=(",", ":")).encode()


@pytest.fixture
def valid_signature(pr_opened_bytes) -> str:
    """有効なHMAC-SHA256署名"""
    return make_signature(pr_opened_bytes, TEST_WEBHOOK_SECRET)


@pytest.fixture
def test_settings(monkeypatch):
    """テスト用Settings（環境変数をモック）"""
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", TEST_WEBHOOK_SECRET)
    monkeypatch.setenv("GITHUB_PAT", TEST_GITHUB_PAT)
    monkeypatch.setenv("ANTHROPIC_API_KEY", TEST_ANTHROPIC_KEY)
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    # シングルトンキャッシュをリセット
    import src.gateway.config as config_module
    config_module._settings = None

    from src.gateway.config import get_settings
    return get_settings()


@pytest.fixture
def mock_celery_task(mocker):
    """Celeryタスクのモック（タスクエンキューをモック）"""
    mock_task = MagicMock()
    mock_task.id = "test-task-uuid-1234"
    mocker.patch("src.gateway.webhook.review_pull_request.delay", return_value=mock_task)
    return mock_task


@pytest.fixture
def gateway_client(test_settings, mock_celery_task):
    """FastAPI TestClient（設定とCeleryをモック済み）"""
    from src.gateway.main import app
    return TestClient(app)
