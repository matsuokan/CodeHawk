"""
CodeHawk Tests — Phase 6b: Settings & Learnings API
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from src.gateway.auth import PLAN_LIMITS, issue_jwt
from src.knowledge.store import ReviewStore


TEST_JWT_SECRET = "test-jwt-secret-phase6b-32chars!"
TEST_USER = "testuser6b"


@pytest.fixture(scope="function")
def temp_db():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)
    store = ReviewStore(db_path=db_path)
    yield store
    db_path.unlink(missing_ok=True)


@pytest.fixture
def user_token():
    return issue_jwt(github_login=TEST_USER, jwt_secret=TEST_JWT_SECRET)


@pytest.fixture
def client(user_token, temp_db, mocker):
    mock_settings = MagicMock()
    mock_settings.jwt_secret = TEST_JWT_SECRET
    mock_settings.github_oauth_client_id = "dummy-client-id"
    mock_settings.github_oauth_client_secret = "dummy-client-secret"
    mock_settings.dashboard_url = "http://localhost:5173"
    mock_settings.github_pat = "ghp_test"
    mock_settings.anthropic_api_key = "sk-ant-test"
    mock_settings.claude_model = "claude-sonnet-4-6"
    mock_settings.redis_url = "redis://localhost:6379/0"
    mock_settings.ollama_base_url = "http://localhost:11434"
    mock_settings.discord_webhook_url = None
    mock_settings.github_webhook_secret = "whsec_test1234abcdefgh"
    mocker.patch("src.gateway.config.get_settings", return_value=mock_settings)

    from src.gateway import api_router as _ar
    from src.gateway.main import app
    app.dependency_overrides[_ar._get_store] = lambda: temp_db

    c = TestClient(app)
    yield c, user_token, temp_db
    app.dependency_overrides.clear()


# ─────────────────────────────────────────────────────────────────
# Settings API
# ─────────────────────────────────────────────────────────────────

class TestSettingsWebhookSecret:
    def test_webhook_secret_masked(self, client):
        """前4文字以外がマスクされること"""
        c, token, _ = client
        resp = c.get("/api/v1/settings/webhook-secret",
                      headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["masked_secret"].startswith("whse")
        assert "•" in data["masked_secret"]
        assert len(data["masked_secret"]) == len("whsec_test1234abcdefgh")

    def test_webhook_url_contains_github(self, client):
        """webhook_url に /webhook/github が含まれること"""
        c, token, _ = client
        resp = c.get("/api/v1/settings/webhook-secret",
                      headers={"Authorization": f"Bearer {token}"})
        assert "/webhook/github" in resp.json()["webhook_url"]

    def test_requires_auth(self, client):
        c, _, _ = client
        assert c.get("/api/v1/settings/webhook-secret").status_code == 401


class TestSettingsConfigYaml:
    def test_config_yaml_returns_template(self, client):
        """YAML テンプレートが返ること"""
        c, token, _ = client
        resp = c.get("/api/v1/settings/config-yaml",
                      headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        yaml_content = resp.json()["yaml_content"]
        assert "language: ja" in yaml_content
        assert "provider: claude" in yaml_content
        assert "security:" in yaml_content

    def test_requires_auth(self, client):
        c, _, _ = client
        assert c.get("/api/v1/settings/config-yaml").status_code == 401


# ─────────────────────────────────────────────────────────────────
# Learnings API
# ─────────────────────────────────────────────────────────────────

class TestLearningsAPI:
    def test_list_learnings_empty(self, client):
        """初期状態で空の一覧が返ること"""
        c, token, _ = client
        resp = c.get("/api/v1/learnings",
                      headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        assert resp.json()["total"] == 0

    def test_add_learning(self, client):
        """ルールを追加できること"""
        c, token, _ = client
        resp = c.post("/api/v1/learnings",
                       json={"rule_text": "SQLはパラメータ化クエリを使用", "language": "python"},
                       headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 201
        data = resp.json()
        assert data["rule_text"] == "SQLはパラメータ化クエリを使用"
        assert data["language"] == "python"
        assert data["id"] > 0

    def test_list_learnings_after_add(self, client):
        """追加後に一覧で取得できること"""
        c, token, _ = client
        c.post("/api/v1/learnings",
               json={"rule_text": "rule1", "language": "python"},
               headers={"Authorization": f"Bearer {token}"})
        c.post("/api/v1/learnings",
               json={"rule_text": "rule2", "language": "javascript"},
               headers={"Authorization": f"Bearer {token}"})

        resp = c.get("/api/v1/learnings",
                      headers={"Authorization": f"Bearer {token}"})
        assert resp.json()["total"] == 2

    def test_list_learnings_filter_language(self, client):
        """言語フィルターが動作すること"""
        c, token, _ = client
        c.post("/api/v1/learnings",
               json={"rule_text": "python rule", "language": "python"},
               headers={"Authorization": f"Bearer {token}"})
        c.post("/api/v1/learnings",
               json={"rule_text": "js rule", "language": "javascript"},
               headers={"Authorization": f"Bearer {token}"})

        resp = c.get("/api/v1/learnings?language=python",
                      headers={"Authorization": f"Bearer {token}"})
        data = resp.json()
        assert data["total"] == 1
        assert data["items"][0]["language"] == "python"

    def test_delete_learning(self, client):
        """ルールを削除できること"""
        c, token, _ = client
        add_resp = c.post("/api/v1/learnings",
                          json={"rule_text": "temp rule"},
                          headers={"Authorization": f"Bearer {token}"})
        learning_id = add_resp.json()["id"]

        del_resp = c.delete(f"/api/v1/learnings/{learning_id}",
                            headers={"Authorization": f"Bearer {token}"})
        assert del_resp.status_code == 200
        assert del_resp.json()["deleted"] is True

        # 削除後に一覧で取得されないこと
        list_resp = c.get("/api/v1/learnings",
                          headers={"Authorization": f"Bearer {token}"})
        assert list_resp.json()["total"] == 0

    def test_delete_nonexistent_returns_404(self, client):
        """存在しないルールの削除で404が返ること"""
        c, token, _ = client
        resp = c.delete("/api/v1/learnings/99999",
                        headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 404

    def test_learnings_tenant_isolation(self, client):
        """他テナントのルールは見えないこと"""
        c, token, store = client
        # 別テナントとして直接DBに追加
        store.add_learning(tenant_id="other_user", rule_text="other's rule")
        # テストユーザーの一覧は空
        resp = c.get("/api/v1/learnings",
                      headers={"Authorization": f"Bearer {token}"})
        assert resp.json()["total"] == 0

    def test_learnings_requires_auth(self, client):
        c, _, _ = client
        assert c.get("/api/v1/learnings").status_code == 401
        assert c.post("/api/v1/learnings", json={"rule_text": "test"}).status_code == 401
        assert c.delete("/api/v1/learnings/1").status_code == 401
