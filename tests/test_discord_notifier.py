"""
CodeHawk Tests — Discord Notifier (Phase 3)
DiscordNotifier のモックテスト
"""
from __future__ import annotations

import pytest

from src.engine.review_agent import InlineComment, ReviewResult
from src.output.discord_notifier import DiscordNotifier


# ─────────────────────────────────────────────────────────────────
# テスト用フィクスチャ
# ─────────────────────────────────────────────────────────────────

@pytest.fixture
def notifier():
    return DiscordNotifier(webhook_url="https://discord.com/api/webhooks/test/token")


@pytest.fixture
def review_with_critical():
    """Critical コメントを含むレビュー結果"""
    return ReviewResult(
        summary="セキュリティ問題が検出されました。",
        inline_comments=[
            InlineComment(
                path="src/auth.py",
                line=15,
                body="パスワードがハードコードされています。環境変数を使用してください。",
                severity="critical",
            ),
            InlineComment(
                path="src/api.py",
                line=42,
                body="SQLインジェクションの可能性があります。",
                severity="critical",
            ),
            InlineComment(
                path="src/utils.py",
                line=7,
                body="型ヒントを追加することを推奨します。",
                severity="suggestion",
            ),
        ],
        provider_used="claude",
        model_used="claude-sonnet-4-6",
    )


@pytest.fixture
def review_without_critical():
    """Critical コメントのないレビュー結果"""
    return ReviewResult(
        summary="コードに問題はありません。",
        inline_comments=[
            InlineComment(
                path="src/main.py",
                line=5,
                body="変数名をより具体的にすることを提案します。",
                severity="suggestion",
            ),
        ],
        provider_used="claude",
        model_used="claude-sonnet-4-6",
    )


# ─────────────────────────────────────────────────────────────────
# DiscordNotifier テスト
# ─────────────────────────────────────────────────────────────────

class TestDiscordNotifier:
    """DiscordNotifier の動作テスト"""

    async def test_notify_sends_when_critical(
        self, notifier, review_with_critical, mocker
    ):
        """Critical コメントがある場合、Webhook が送信されること"""
        mock_response = mocker.MagicMock()
        mock_response.status_code = 204  # Discord は 204 No Content を返す
        mock_response.raise_for_status = mocker.MagicMock()

        mocker.patch("httpx.AsyncClient.post", return_value=mock_response)

        result = await notifier.notify(
            repo_full_name="owner/repo",
            pr_number=42,
            pr_url="https://github.com/owner/repo/pull/42",
            review_result=review_with_critical,
            on_critical_only=True,
        )
        assert result is True

    async def test_notify_skips_when_no_critical_and_on_critical_only(
        self, notifier, review_without_critical, mocker
    ):
        """Critical なしで on_critical_only=True の場合、通知をスキップすること"""
        post_mock = mocker.patch("httpx.AsyncClient.post")

        result = await notifier.notify(
            repo_full_name="owner/repo",
            pr_number=1,
            pr_url="https://github.com/owner/repo/pull/1",
            review_result=review_without_critical,
            on_critical_only=True,
        )
        assert result is False
        post_mock.assert_not_called()

    async def test_notify_sends_when_on_critical_false(
        self, notifier, review_without_critical, mocker
    ):
        """on_critical_only=False の場合、Critical なしでも送信されること"""
        mock_response = mocker.MagicMock()
        mock_response.raise_for_status = mocker.MagicMock()
        mocker.patch("httpx.AsyncClient.post", return_value=mock_response)

        result = await notifier.notify(
            repo_full_name="owner/repo",
            pr_number=1,
            pr_url="https://github.com/owner/repo/pull/1",
            review_result=review_without_critical,
            on_critical_only=False,
        )
        assert result is True

    async def test_notify_returns_false_on_http_error(
        self, notifier, review_with_critical, mocker
    ):
        """HTTP エラー時に False を返すこと（例外を上げない）"""
        import httpx
        mock_response = mocker.MagicMock()
        mock_response.status_code = 400
        mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
            "Bad Request", request=mocker.MagicMock(), response=mock_response
        )
        mocker.patch("httpx.AsyncClient.post", return_value=mock_response)

        result = await notifier.notify(
            repo_full_name="owner/repo",
            pr_number=42,
            pr_url="https://github.com/owner/repo/pull/42",
            review_result=review_with_critical,
            on_critical_only=True,
        )
        assert result is False

    def test_build_payload_with_critical(self, notifier, review_with_critical):
        """Critical コメントがある場合、赤いEmbedが生成されること"""
        critical_comments = [
            c for c in review_with_critical.inline_comments
            if c.severity == "critical"
        ]
        payload = notifier._build_payload(
            repo_full_name="owner/repo",
            pr_number=42,
            pr_url="https://github.com/owner/repo/pull/42",
            review_result=review_with_critical,
            critical_comments=critical_comments,
        )

        assert "embeds" in payload
        embed = payload["embeds"][0]
        assert embed["color"] == 0xFF0000  # 赤
        assert "Critical" in embed["title"] or "🚨" in embed["title"]

    def test_build_payload_without_critical(self, notifier, review_without_critical):
        """Critical なしの場合、緑のEmbedが生成されること"""
        payload = notifier._build_payload(
            repo_full_name="owner/repo",
            pr_number=1,
            pr_url="https://github.com/owner/repo/pull/1",
            review_result=review_without_critical,
            critical_comments=[],
        )

        embed = payload["embeds"][0]
        assert embed["color"] == 0x00AA00  # 緑

    def test_payload_has_statistics_field(self, notifier, review_with_critical):
        """統計フィールドが含まれること"""
        critical_comments = [
            c for c in review_with_critical.inline_comments
            if c.severity == "critical"
        ]
        payload = notifier._build_payload(
            repo_full_name="owner/repo",
            pr_number=42,
            pr_url="https://github.com/owner/repo/pull/42",
            review_result=review_with_critical,
            critical_comments=critical_comments,
        )
        fields = payload["embeds"][0]["fields"]
        stats_field = next((f for f in fields if "統計" in f["name"]), None)
        assert stats_field is not None
        assert "claude" in stats_field["value"]
