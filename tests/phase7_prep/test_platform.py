"""
CodeHawk Tests — Phase 7 準備: プラットフォーム抽象化レイヤー
"""
from __future__ import annotations

import pytest
from unittest.mock import MagicMock

from src.platform.base import GitPlatform, PRInfo, CommentPosted
from src.platform.github import GitHubPlatform
from src.platform.gitlab import GitLabPlatform
from src.platform.registry import get_platform, register_platform


# ─────────────────────────────────────────────────────────────────
# GitPlatform ABC テスト
# ─────────────────────────────────────────────────────────────────

class TestGitPlatformAbstraction:
    def test_github_platform_implements_interface(self):
        """GitHubPlatform が GitPlatform を実装していること"""
        platform = GitHubPlatform(token="dummy", webhook_secret="secret")
        assert isinstance(platform, GitPlatform)
        assert platform.platform_name == "github"

    def test_gitlab_platform_implements_interface(self):
        """GitLabPlatform が GitPlatform を実装していること"""
        platform = GitLabPlatform(token="dummy")
        assert isinstance(platform, GitPlatform)
        assert platform.platform_name == "gitlab"

    @pytest.mark.asyncio
    async def test_gitlab_stub_raises_not_implemented(self):
        """GitLabPlatform の全メソッドが NotImplementedError を raise すること"""
        platform = GitLabPlatform()
        with pytest.raises(NotImplementedError, match="Phase 7"):
            await platform.fetch_pr_diff("owner", "repo", 1)
        with pytest.raises(NotImplementedError, match="Phase 7"):
            await platform.get_changed_files("owner", "repo", 1)
        with pytest.raises(NotImplementedError, match="Phase 7"):
            await platform.post_summary_comment("owner", "repo", 1, "body")
        with pytest.raises(NotImplementedError, match="Phase 7"):
            await platform.post_review_comments("owner", "repo", 1, "sha", [])
        with pytest.raises(NotImplementedError, match="Phase 7"):
            await platform.verify_webhook(b"body", "sig")

    @pytest.mark.asyncio
    async def test_github_verify_webhook_valid_signature(self):
        """GitHubPlatform で正しい署名が検証できること"""
        import hashlib, hmac
        secret = "test-secret"
        body = b'{"action": "opened"}'
        sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        platform = GitHubPlatform(token="dummy", webhook_secret=secret)
        assert await platform.verify_webhook(body, sig) is True

    @pytest.mark.asyncio
    async def test_github_verify_webhook_invalid_signature(self):
        """GitHubPlatform で不正な署名が拒否されること"""
        platform = GitHubPlatform(token="dummy", webhook_secret="real-secret")
        assert await platform.verify_webhook(b"body", "sha256=wrong") is False

    @pytest.mark.asyncio
    async def test_github_verify_webhook_no_secret_skips(self):
        """webhook_secret 未設定時は検証をスキップすること"""
        platform = GitHubPlatform(token="dummy", webhook_secret="")
        assert await platform.verify_webhook(b"body", None) is True

    def test_prinfo_dataclass(self):
        """PRInfo データクラスが正しくインスタンス化できること"""
        info = PRInfo(
            number=42, title="test", body="desc",
            author="user", head_sha="abc123",
            base_branch="main", pr_url="https://...", diff_url="https://..."
        )
        assert info.number == 42
        assert info.author == "user"

    def test_comment_posted_dataclass(self):
        """CommentPosted データクラスが正しくインスタンス化できること"""
        cp = CommentPosted(comment_id=1, url="https://...")
        assert cp.comment_id == 1


# ─────────────────────────────────────────────────────────────────
# Registry テスト
# ─────────────────────────────────────────────────────────────────

class TestPlatformRegistry:
    def test_get_platform_github_returns_instance(self):
        """get_platform("github") が GitHubPlatform を返すこと"""
        p = get_platform("github", token="t", webhook_secret="s")
        assert isinstance(p, GitHubPlatform)
        assert p.platform_name == "github"

    def test_get_platform_gitlab_returns_instance(self):
        """get_platform("gitlab") が GitLabPlatform を返すこと"""
        p = get_platform("gitlab", token="t")
        assert isinstance(p, GitLabPlatform)
        assert p.platform_name == "gitlab"

    def test_get_platform_unknown_raises(self):
        """未知のプラットフォーム名で ValueError が raise されること"""
        with pytest.raises(ValueError, match="Unknown platform"):
            get_platform("bitbucket", token="t")

    def test_register_custom_platform(self):
        """カスタムプラットフォームを登録できること"""
        class MockPlatform(GitPlatform):
            @property
            def platform_name(self): return "mock"
            async def fetch_pr_diff(self, *a, **kw): ...
            async def get_changed_files(self, *a, **kw): ...
            async def post_summary_comment(self, *a, **kw): ...
            async def post_review_comments(self, *a, **kw): ...
            async def verify_webhook(self, *a, **kw): ...

        register_platform("mock", MockPlatform)
        p = get_platform("mock")
        assert p.platform_name == "mock"


# ─────────────────────────────────────────────────────────────────
# Webhook Router テスト
# ─────────────────────────────────────────────────────────────────

class TestWebhookRouter:
    def test_gitlab_webhook_returns_received(self):
        """POST /webhook/gitlab がステータス received を返すこと"""
        from fastapi.testclient import TestClient
        from src.gateway.main import app
        client = TestClient(app)
        resp = client.post(
            "/webhook/gitlab",
            content=b'{"object_kind": "merge_request"}',
            headers={"Content-Type": "application/json"},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "received"
        assert "Phase 7" in resp.json()["note"]

    def test_gitlab_webhook_accepts_empty_body(self):
        """空ボディでも受け付けること"""
        from fastapi.testclient import TestClient
        from src.gateway.main import app
        client = TestClient(app)
        resp = client.post("/webhook/gitlab", content=b"")
        assert resp.status_code == 200
