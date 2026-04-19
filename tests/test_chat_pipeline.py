"""
CodeHawk Tests — Chat Pipeline (Phase 3)
@codehawk コマンドのパースとパイプラインテスト
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.gateway.webhook import CODEHAWK_COMMAND_PATTERN, _handle_issue_comment


# ─────────────────────────────────────────────────────────────────
# @codehawk コマンドパターンテスト
# ─────────────────────────────────────────────────────────────────

class TestCodehawkCommandPattern:
    """CODEHAWK_COMMAND_PATTERN の正規表現テスト"""

    def test_matches_review_command(self):
        """@codehawk review をパースできること"""
        match = CODEHAWK_COMMAND_PATTERN.search("@codehawk review")
        assert match is not None
        assert match.group(1) == "review"
        assert match.group(2) is None

    def test_matches_explain_with_args(self):
        """@codehawk explain src/main.py をパースできること"""
        match = CODEHAWK_COMMAND_PATTERN.search("@codehawk explain src/main.py:42")
        assert match is not None
        assert match.group(1) == "explain"
        assert "src/main.py:42" in match.group(2)

    def test_matches_help_command(self):
        """@codehawk help をパースできること"""
        match = CODEHAWK_COMMAND_PATTERN.search("@codehawk help")
        assert match is not None
        assert match.group(1) == "help"

    def test_case_insensitive(self):
        """大文字小文字を区別しないこと"""
        match = CODEHAWK_COMMAND_PATTERN.search("@CodeHawk Review")
        assert match is not None
        assert match.group(1).lower() == "review"

    def test_embedded_in_text(self):
        """テキスト中の @codehawk コマンドを検出できること"""
        text = "こんにちは！ @codehawk review をお願いします。"
        match = CODEHAWK_COMMAND_PATTERN.search(text)
        assert match is not None

    def test_no_match_without_at(self):
        """@ なしはマッチしないこと"""
        match = CODEHAWK_COMMAND_PATTERN.search("codehawk review")
        assert match is None

    def test_no_match_wrong_bot(self):
        """@github @bot など他のメンションはマッチしないこと"""
        match = CODEHAWK_COMMAND_PATTERN.search("@github review")
        assert match is None


# ─────────────────────────────────────────────────────────────────
# _handle_issue_comment テスト
# ─────────────────────────────────────────────────────────────────

class TestHandleIssueComment:
    """_handle_issue_comment のハンドラーテスト"""

    def _make_payload(self, comment_body: str, is_pr: bool = True) -> dict:
        """テスト用 issue_comment ペイロードを生成する"""
        issue = {"number": 42}
        if is_pr:
            issue["pull_request"] = {"url": "https://api.github.com/pulls/42"}
        return {
            "action": "created",
            "comment": {
                "id": 999,
                "body": comment_body,
            },
            "issue": issue,
        }

    def test_ignores_non_created_action(self, mocker):
        """action が 'created' 以外は無視されること"""
        payload = self._make_payload("@codehawk review")
        payload["action"] = "edited"

        result = _handle_issue_comment(payload, "owner/repo")
        assert result["status"] == "ignored"

    def test_ignores_non_pr_comment(self, mocker):
        """PRコメント以外は無視されること"""
        payload = self._make_payload("@codehawk review", is_pr=False)

        result = _handle_issue_comment(payload, "owner/repo")
        assert result["status"] == "ignored"
        assert "not a PR comment" in result["reason"]

    def test_ignores_without_codehawk_command(self, mocker):
        """@codehawk コマンドがないコメントは無視されること"""
        payload = self._make_payload("普通のコメントです。LGTMです！")

        result = _handle_issue_comment(payload, "owner/repo")
        assert result["status"] == "ignored"
        assert "no @codehawk command" in result["reason"]

    def test_queues_chat_task_for_review_command(self, mocker):
        """@codehawk review コマンドでCeleryタスクがエンキューされること"""
        mock_task = MagicMock()
        mock_task.id = "test-chat-task-uuid"
        mocker.patch("src.gateway.webhook.chat_command.delay", return_value=mock_task)

        payload = self._make_payload("@codehawk review お願いします")
        result = _handle_issue_comment(payload, "owner/repo")

        assert result["status"] == "queued"
        assert result["command"] == "review"
        assert result["pr_number"] == 42
        assert result["task_id"] == "test-chat-task-uuid"

    def test_queues_chat_task_for_explain_command(self, mocker):
        """@codehawk explain コマンドでCeleryタスクがエンキューされること"""
        mock_task = MagicMock()
        mock_task.id = "test-explain-task"
        mocker.patch("src.gateway.webhook.chat_command.delay", return_value=mock_task)

        payload = self._make_payload("@codehawk explain src/auth.py:15")
        result = _handle_issue_comment(payload, "owner/repo")

        assert result["status"] == "queued"
        assert result["command"] == "explain"


# ─────────────────────────────────────────────────────────────────
# run_chat_pipeline テスト
# ─────────────────────────────────────────────────────────────────

class TestRunChatPipeline:
    """run_chat_pipeline のユニットテスト"""

    async def test_help_command_returns_ok(self, mocker):
        """help コマンドがOKを返すこと"""
        mocker.patch(
            "src.worker.chat_pipeline.get_settings",
            return_value=MagicMock(
                github_pat="ghp_test",
                anthropic_api_key="sk-ant-test",
                claude_model="claude-sonnet-4-6",
                ollama_base_url="http://mdl-ollama:11434",
            ),
        )
        mocker.patch(
            "src.worker.chat_pipeline._post_comment",
            new=AsyncMock(),
        )

        from src.worker.chat_pipeline import run_chat_pipeline
        result = await run_chat_pipeline(
            repo_full_name="owner/repo",
            pr_number=42,
            command="help",
        )
        assert result["status"] == "ok"
        assert result["command"] == "help"

    async def test_unknown_command_posts_error_comment(self, mocker):
        """未知のコマンドでエラーコメントが投稿されること"""
        mocker.patch(
            "src.worker.chat_pipeline.get_settings",
            return_value=MagicMock(
                github_pat="ghp_test",
                anthropic_api_key="sk-ant-test",
                claude_model="claude-sonnet-4-6",
                ollama_base_url="http://mdl-ollama:11434",
            ),
        )
        post_mock = mocker.patch(
            "src.worker.chat_pipeline._post_comment",
            new=AsyncMock(),
        )

        from src.worker.chat_pipeline import run_chat_pipeline
        result = await run_chat_pipeline(
            repo_full_name="owner/repo",
            pr_number=42,
            command="unknown_xyz",
        )
        assert result["status"] == "unknown_command"
        post_mock.assert_awaited_once()

    async def test_explain_without_args_posts_error(self, mocker):
        """explain コマンドに引数がない場合、エラーコメントが投稿されること"""
        mocker.patch(
            "src.worker.chat_pipeline.get_settings",
            return_value=MagicMock(
                github_pat="ghp_test",
                anthropic_api_key="sk-ant-test",
                claude_model="claude-sonnet-4-6",
                ollama_base_url="http://mdl-ollama:11434",
            ),
        )
        post_mock = mocker.patch(
            "src.worker.chat_pipeline._post_comment",
            new=AsyncMock(),
        )

        from src.worker.chat_pipeline import run_chat_pipeline
        result = await run_chat_pipeline(
            repo_full_name="owner/repo",
            pr_number=42,
            command="explain",
            args="",  # 引数なし
        )
        assert result["status"] == "error"
        post_mock.assert_awaited_once()
