"""
CodeHawk Tests — Output Layer
formatters・GitHubCommenter のモックテスト
"""
from __future__ import annotations

import pytest

from src.collector.diff_parser import ChangedFile, PRContext
from src.engine.review_agent import InlineComment, ReviewResult
from src.output.formatters import format_inline_comment, format_pr_summary
from src.output.github_commenter import GitHubCommenter


# ─────────────────────────────────────────────────────────────────
# テスト用フィクスチャ
# ─────────────────────────────────────────────────────────────────

@pytest.fixture
def sample_pr_context():
    """テスト用PRコンテキスト"""
    return PRContext(
        repo_full_name="owner/repo",
        pr_number=42,
        pr_title="feat: ログイン機能追加",
        pr_body="closes #10",
        pr_url="https://github.com/owner/repo/pull/42",
        head_sha="abc123def456",
        base_branch="main",
        head_branch="feat/login",
        author="testuser",
        changed_files=[
            ChangedFile(
                path="src/auth/login.py",
                source_path=None,
                added_lines=30,
                removed_lines=5,
            ),
        ],
        unified_diff="diff --git a/src/auth/login.py ...",
        commits_count=3,
    )


@pytest.fixture
def sample_review_result():
    """テスト用ReviewResult"""
    return ReviewResult(
        summary="## ウォークスルー\nログイン機能を追加しました。",
        inline_comments=[
            InlineComment(
                path="src/auth/login.py",
                line=15,
                body="パスワードのハッシュ化に `bcrypt` を使用することを推奨します。",
                severity="critical",
            ),
            InlineComment(
                path="src/auth/login.py",
                line=22,
                body="ログイン試行回数の制限が実装されていません。",
                severity="warning",
            ),
        ],
        provider_used="claude",
        model_used="claude-sonnet-4-6",
    )


# ─────────────────────────────────────────────────────────────────
# format_pr_summary テスト
# ─────────────────────────────────────────────────────────────────

class TestFormatPrSummary:
    """format_pr_summary のフォーマットテスト"""

    def test_contains_codehawk_marker(self, sample_review_result, sample_pr_context):
        """CodeHawkマーカーが含まれること"""
        result = format_pr_summary(sample_review_result, sample_pr_context)
        assert "<!-- codehawk-review -->" in result

    def test_contains_provider_info(self, sample_review_result, sample_pr_context):
        """プロバイダー情報が含まれること"""
        result = format_pr_summary(sample_review_result, sample_pr_context)
        assert "claude" in result
        assert "claude-sonnet-4-6" in result

    def test_contains_pr_url(self, sample_review_result, sample_pr_context):
        """PR URLが含まれること"""
        result = format_pr_summary(sample_review_result, sample_pr_context)
        assert "owner/repo#42" in result

    def test_contains_summary(self, sample_review_result, sample_pr_context):
        """LLMサマリーが含まれること"""
        result = format_pr_summary(sample_review_result, sample_pr_context)
        assert "ウォークスルー" in result

    def test_contains_critical_section(self, sample_review_result, sample_pr_context):
        """クリティカルコメントがあればセクションが表示されること"""
        result = format_pr_summary(sample_review_result, sample_pr_context)
        assert "クリティカル問題" in result

    def test_no_critical_section_when_empty(self, sample_pr_context):
        """クリティカルコメントがなければセクションが表示されないこと"""
        result_no_critical = ReviewResult(
            summary="問題なし",
            inline_comments=[
                InlineComment(path="src/x.py", line=1, body="info", severity="info"),
            ],
            provider_used="claude",
            model_used="claude-sonnet-4-6",
        )
        result = format_pr_summary(result_no_critical, sample_pr_context)
        assert "クリティカル問題" not in result

    def test_contains_footer(self, sample_review_result, sample_pr_context):
        """フッターが含まれること"""
        result = format_pr_summary(sample_review_result, sample_pr_context)
        assert "CodeHawk" in result
        assert "Powered by" in result

    def test_file_count(self, sample_review_result, sample_pr_context):
        """変更ファイル数が含まれること"""
        result = format_pr_summary(sample_review_result, sample_pr_context)
        assert "1件" in result


# ─────────────────────────────────────────────────────────────────
# format_inline_comment テスト
# ─────────────────────────────────────────────────────────────────

class TestFormatInlineComment:
    """format_inline_comment のフォーマットテスト"""

    def test_critical_emoji(self):
        """criticalは 🚨 絵文字が含まれること"""
        comment = InlineComment(path="f.py", line=1, body="重大な問題", severity="critical")
        result = format_inline_comment(comment)
        assert "🚨" in result
        assert "Critical" in result

    def test_warning_emoji(self):
        """warningは ⚠️ 絵文字が含まれること"""
        comment = InlineComment(path="f.py", line=1, body="警告", severity="warning")
        result = format_inline_comment(comment)
        assert "⚠️" in result
        assert "Warning" in result

    def test_info_emoji(self):
        """infoは ℹ️ 絵文字が含まれること"""
        comment = InlineComment(path="f.py", line=1, body="情報", severity="info")
        result = format_inline_comment(comment)
        assert "ℹ️" in result

    def test_suggestion_emoji(self):
        """suggestionは 💡 絵文字が含まれること"""
        comment = InlineComment(path="f.py", line=1, body="提案", severity="suggestion")
        result = format_inline_comment(comment)
        assert "💡" in result

    def test_body_included(self):
        """コメント本文が含まれること"""
        comment = InlineComment(path="f.py", line=5, body="具体的な指摘内容", severity="info")
        result = format_inline_comment(comment)
        assert "具体的な指摘内容" in result

    def test_codehawk_label(self):
        """CodeHawkラベルが含まれること"""
        comment = InlineComment(path="f.py", line=1, body="test", severity="info")
        result = format_inline_comment(comment)
        assert "[CodeHawk]" in result

    def test_unknown_severity_falls_back(self):
        """未知のseverityでもクラッシュせずデフォルト絵文字を返すこと"""
        comment = InlineComment(path="f.py", line=1, body="test", severity="unknown")
        result = format_inline_comment(comment)
        assert "ℹ️" in result


# ─────────────────────────────────────────────────────────────────
# GitHubCommenter テスト
# ─────────────────────────────────────────────────────────────────

class TestGitHubCommenter:
    """GitHubCommenter のmocked HTTPテスト"""

    @pytest.fixture
    def commenter(self):
        return GitHubCommenter(github_pat="ghp_test")

    async def test_post_review_success(
        self, commenter, sample_review_result, sample_pr_context, mocker
    ):
        """正常系: レビューが投稿され、1 + inline_count を返すこと"""
        mock_response = mocker.MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = mocker.MagicMock()
        mock_response.json.return_value = {"id": 12345}

        mocker.patch("httpx.AsyncClient.post", return_value=mock_response)

        count = await commenter.post_review(
            repo_full_name="owner/repo",
            pr_number=42,
            review_result=sample_review_result,
            pr_context=sample_pr_context,
        )
        # 1 (summary) + 2 (inline comments)
        assert count == 3

    async def test_post_review_fallback_on_422(
        self, commenter, sample_review_result, sample_pr_context, mocker
    ):
        """422エラー時にインラインなしで再投稿されること"""
        call_count = 0

        def mock_post(url, **kwargs):
            nonlocal call_count
            call_count += 1
            mock_resp = mocker.MagicMock()
            if call_count == 1:
                # 初回: 422 (inline行番号エラー)
                mock_resp.status_code = 422
                mock_resp.raise_for_status = mocker.MagicMock()
            else:
                # リトライ: 200
                mock_resp.status_code = 200
                mock_resp.raise_for_status = mocker.MagicMock()
            return mock_resp

        mocker.patch("httpx.AsyncClient.post", side_effect=mock_post)

        count = await commenter.post_review(
            repo_full_name="owner/repo",
            pr_number=42,
            review_result=sample_review_result,
            pr_context=sample_pr_context,
        )
        # フォールバック後: summaryのみ = 1
        assert count == 1
        assert call_count == 2  # 初回 + リトライ

    async def test_post_review_no_inline_comments(
        self, commenter, sample_pr_context, mocker
    ):
        """インラインコメントなしのレビューでも正常動作すること"""
        result_no_inline = ReviewResult(
            summary="コードに問題はありません。",
            inline_comments=[],
            provider_used="claude",
            model_used="claude-sonnet-4-6",
        )

        mock_response = mocker.MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = mocker.MagicMock()

        mocker.patch("httpx.AsyncClient.post", return_value=mock_response)

        count = await commenter.post_review(
            repo_full_name="owner/repo",
            pr_number=42,
            review_result=result_no_inline,
            pr_context=sample_pr_context,
        )
        assert count == 1  # summaryのみ
