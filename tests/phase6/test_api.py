"""
CodeHawk Tests — Phase 6: バックエンドAPI
認証・統計・レビュー・リポジトリ・使用量 APIのテスト
"""
from __future__ import annotations

import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from src.gateway.auth import PLAN_LIMITS, issue_jwt, verify_jwt
from src.knowledge.store import ReviewStore


# ─────────────────────────────────────────────────────────────────
# テスト共通フィクスチャ
# ─────────────────────────────────────────────────────────────────

TEST_JWT_SECRET = "test-jwt-secret-for-phase6"
TEST_USER = "testuser"


@pytest.fixture(scope="function")
def temp_db():
    """テスト用一時SQLiteDB（関数スコープ）"""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)
    store = ReviewStore(db_path=db_path)
    yield store
    db_path.unlink(missing_ok=True)


@pytest.fixture
def user_token():
    """テスト用JWT"""
    return issue_jwt(github_login=TEST_USER, jwt_secret=TEST_JWT_SECRET)


@pytest.fixture
def client(user_token, temp_db, mocker):
    """TestClientにJWT認証とDBモックを設定"""
    from src.gateway.main import app

    # 設定モック: jwt_secretを固定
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
    mock_settings.github_webhook_secret = "test-secret"
    # auth.py は get_current_user 内で src.gateway.config.get_settings を呼ぶ
    mocker.patch("src.gateway.config.get_settings", return_value=mock_settings)
    # FastAPI DI: dependency_overrides で _get_store を temp_db を返す関数に置き換え
    from src.gateway import api_router as _ar
    from src.gateway.main import app
    app.dependency_overrides[_ar._get_store] = lambda: temp_db

    c = TestClient(app)
    yield c, user_token, temp_db
    # クリーンアップ
    app.dependency_overrides.clear()


# ─────────────────────────────────────────────────────────────────
# JWT ユニットテスト
# ─────────────────────────────────────────────────────────────────

class TestJWT:
    def test_issue_and_verify(self):
        """発行したJWTを検証できること"""
        token = issue_jwt(github_login="alice", jwt_secret=TEST_JWT_SECRET)
        payload = verify_jwt(token, TEST_JWT_SECRET)
        assert payload.github_login == "alice"
        assert payload.plan == "free"
        assert payload.exp > int(time.time())

    def test_expired_token_raises_401(self):
        """期限切れJWTが401を返すこと"""
        import jwt as pyjwt
        expired_payload = {
            "github_login": "alice",
            "plan": "free",
            "exp": int(time.time()) - 1,
            "iat": int(time.time()) - 3600,
        }
        expired_token = pyjwt.encode(expired_payload, TEST_JWT_SECRET, algorithm="HS256")
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc_info:
            verify_jwt(expired_token, TEST_JWT_SECRET)
        assert exc_info.value.status_code == 401

    def test_wrong_secret_raises_401(self):
        """異なるシークレットのJWTが401を返すこと"""
        token = issue_jwt(github_login="alice", jwt_secret=TEST_JWT_SECRET)
        from fastapi import HTTPException
        with pytest.raises(HTTPException):
            verify_jwt(token, "wrong-secret")

    def test_plan_limits_coverage(self):
        """全プランのPR上限が定義されていること"""
        for plan in ("free", "pro", "team", "enterprise"):
            assert plan in PLAN_LIMITS


# ─────────────────────────────────────────────────────────────────
# /api/v1/me テスト
# ─────────────────────────────────────────────────────────────────

class TestMeAPI:
    def test_me_returns_user_info(self, client):
        """GET /api/v1/me が認証ユーザー情報を返すこと"""
        c, token, _ = client
        resp = c.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["github_login"] == TEST_USER
        assert "plan" in data
        assert "expires_at" in data

    def test_me_requires_auth(self, client):
        """認証なしで401が返ること"""
        c, _, _ = client
        resp = c.get("/api/v1/me")
        assert resp.status_code == 401

    def test_me_invalid_token_raises_401(self, client):
        """無効なトークンで401が返ること"""
        c, _, _ = client
        resp = c.get("/api/v1/me", headers={"Authorization": "Bearer invalid.token.here"})
        assert resp.status_code == 401


# ─────────────────────────────────────────────────────────────────
# /api/v1/stats テスト
# ─────────────────────────────────────────────────────────────────

class TestStatsAPI:
    def test_stats_returns_schema(self, client):
        """GET /api/v1/stats が正しいスキーマを返すこと"""
        c, token, _ = client
        resp = c.get("/api/v1/stats", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        data = resp.json()
        assert "total_prs_reviewed" in data
        assert "total_comments" in data
        assert "risk_breakdown" in data
        assert "plan" in data
        assert "plan_limit_prs" in data

    def test_stats_empty_db_returns_zeros(self, client):
        """DBが空のとき全件数が0であること"""
        c, token, _ = client
        resp = c.get("/api/v1/stats", headers={"Authorization": f"Bearer {token}"})
        data = resp.json()
        assert data["total_prs_reviewed"] == 0
        assert data["this_month_prs"] == 0

    def test_stats_counts_tenant_reviews_only(self, client):
        """他テナントのレビューはカウントされないこと"""
        c, token, store = client
        # テストユーザー以外のテナントのレビューを挿入
        store.save_review(
            repo_full_name="other/repo",
            pr_number=1,
            provider="claude",
            model="claude-sonnet-4-6",
            summary="other tenant",
            inline_comments=[],
            tenant_id="other_user",
        )
        resp = c.get("/api/v1/stats", headers={"Authorization": f"Bearer {token}"})
        assert resp.json()["total_prs_reviewed"] == 0  # 自分のテナントは0件

    def test_stats_requires_auth(self, client):
        c, _, _ = client
        resp = c.get("/api/v1/stats")
        assert resp.status_code == 401


# ─────────────────────────────────────────────────────────────────
# /api/v1/reviews テスト
# ─────────────────────────────────────────────────────────────────

class TestReviewsAPI:
    @pytest.fixture(autouse=True)
    def insert_reviews(self, client):
        """テストデータとしてレビューを3件挿入"""
        _, _, store = client
        for i in range(3):
            # i=0: 0件のcritical, i=1,2: criticalを含む
            comments = []
            if i > 0:
                comments.append({
                    "path": "main.py", "line": 1,
                    "severity": "critical", "body": f"critical issue {i}"
                })
            store.save_review(
                repo_full_name=f"owner/repo{i}",
                pr_number=i + 1,
                provider="claude",
                model="claude-sonnet-4-6",
                summary=f"summary {i}",
                inline_comments=comments,
                tenant_id=TEST_USER,
            )

    def test_reviews_returns_paginated_list(self, client):
        """GET /api/v1/reviews がページネーション付き一覧を返すこと"""
        c, token, _ = client
        resp = c.get("/api/v1/reviews", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        data = resp.json()
        assert "items" in data
        assert "total" in data
        assert data["total"] == 3

    def test_reviews_pagination(self, client):
        """per_page=2 で2件ずつ返ること"""
        c, token, _ = client
        resp = c.get(
            "/api/v1/reviews?page=1&per_page=2",
            headers={"Authorization": f"Bearer {token}"},
        )
        data = resp.json()
        assert len(data["items"]) == 2
        assert data["total"] == 3

    def test_review_detail_returns_comments(self, client):
        """GET /api/v1/reviews/{id} がコメント付き詳細を返すこと"""
        c, token, store = client
        review_id = store.save_review(
            repo_full_name="owner/detail",
            pr_number=99,
            provider="claude",
            model="claude-sonnet-4-6",
            summary="detail test",
            inline_comments=[
                {"path": "a.py", "line": 5, "severity": "error", "body": "critical issue"}
            ],
            tenant_id=TEST_USER,
        )
        resp = c.get(
            f"/api/v1/reviews/{review_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["id"] == review_id
        assert len(data["comments"]) == 1
        assert data["comments"][0]["body"] == "critical issue"

    def test_review_detail_404_for_other_tenant(self, client):
        """他テナントのレビューにアクセスすると404が返ること"""
        c, token, store = client
        review_id = store.save_review(
            repo_full_name="owner/other",
            pr_number=1,
            provider="claude",
            model="claude-sonnet-4-6",
            summary="other",
            inline_comments=[],
            tenant_id="another_user",
        )
        resp = c.get(
            f"/api/v1/reviews/{review_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 404

    def test_reviews_requires_auth(self, client):
        c, _, _ = client
        assert c.get("/api/v1/reviews").status_code == 401


# ─────────────────────────────────────────────────────────────────
# /api/v1/repositories テスト
# ─────────────────────────────────────────────────────────────────

class TestRepositoriesAPI:
    def test_list_repositories_empty(self, client):
        """初期状態でリポジトリが0件であること"""
        c, token, _ = client
        resp = c.get("/api/v1/repositories", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        assert resp.json()["total"] == 0

    def test_add_repository(self, client):
        """リポジトリを追加できること"""
        c, token, _ = client
        resp = c.post(
            "/api/v1/repositories",
            json={"owner": "matsuokan", "name": "CodeHawk"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["full_name"] == "matsuokan/CodeHawk"
        assert data["enabled"] is True

    def test_toggle_repository(self, client):
        """リポジトリの有効/無効を切り替えられること"""
        c, token, _ = client
        # 追加
        add_resp = c.post(
            "/api/v1/repositories",
            json={"owner": "org", "name": "repo"},
            headers={"Authorization": f"Bearer {token}"},
        )
        repo_id = add_resp.json()["id"]
        # 無効化
        toggle_resp = c.put(
            f"/api/v1/repositories/{repo_id}/toggle",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert toggle_resp.status_code == 200
        assert toggle_resp.json()["enabled"] is False
        # 再有効化
        toggle_resp2 = c.put(
            f"/api/v1/repositories/{repo_id}/toggle",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert toggle_resp2.json()["enabled"] is True

    def test_toggle_404_for_nonexistent(self, client):
        """存在しないリポジトリのトグルで404が返ること"""
        c, token, _ = client
        resp = c.put(
            "/api/v1/repositories/99999/toggle",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 404


# ─────────────────────────────────────────────────────────────────
# /api/v1/usage テスト
# ─────────────────────────────────────────────────────────────────

class TestUsageAPI:
    def test_usage_returns_correct_schema(self, client):
        """GET /api/v1/usage が正しいスキーマを返すこと"""
        c, token, _ = client
        resp = c.get("/api/v1/usage", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        data = resp.json()
        assert "year_month" in data
        assert "prs_reviewed" in data
        assert "limit" in data
        assert "remaining" in data
        assert "reset_at" in data
        assert "token_usage" in data

    def test_usage_empty_db(self, client):
        """DBが空のとき使用量が0であること"""
        c, token, _ = client
        resp = c.get("/api/v1/usage", headers={"Authorization": f"Bearer {token}"})
        data = resp.json()
        assert data["prs_reviewed"] == 0
        assert data["token_usage"]["input"] == 0

    def test_usage_respects_plan_limit(self, client):
        """プランのPR上限がlimitフィールドに反映されること"""
        c, token, _ = client
        resp = c.get("/api/v1/usage", headers={"Authorization": f"Bearer {token}"})
        data = resp.json()
        # free plan: 100
        assert data["limit"] == PLAN_LIMITS["free"]

    def test_usage_requires_auth(self, client):
        c, _, _ = client
        assert c.get("/api/v1/usage").status_code == 401
