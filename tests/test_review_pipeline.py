"""
CodeHawk Tests — Review Pipeline
run_review_pipeline の統合テスト（全ステップをモック）
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.collector.diff_parser import ChangedFile, PRContext
from src.collector.issue_linker import IssueContext
from src.engine.review_agent import InlineComment, ReviewResult
from src.worker._review_pipeline import run_review_pipeline


# ─────────────────────────────────────────────────────────────────
# テスト用フィクスチャ
# ─────────────────────────────────────────────────────────────────

@pytest.fixture
def mock_pr_context():
    """テスト用PRコンテキスト"""
    return PRContext(
        repo_full_name="owner/repo",
        pr_number=7,
        pr_title="feat: 新機能追加",
        pr_body="closes #1",
        pr_url="https://github.com/owner/repo/pull/7",
        head_sha="deadbeef",
        base_branch="main",
        head_branch="feat/new-feature",
        author="testuser",
        changed_files=[
            ChangedFile(
                path="src/new_feature.py",
                source_path=None,
                added_lines=20,
                removed_lines=0,
            )
        ],
        unified_diff="diff --git a/src/new_feature.py b/src/new_feature.py\n...",
        commits_count=1,
    )


@pytest.fixture
def mock_review_result():
    """テスト用ReviewResult"""
    return ReviewResult(
        summary="新機能が追加されました。全体的に問題ありません。",
        inline_comments=[
            InlineComment(
                path="src/new_feature.py",
                line=5,
                body="型ヒントを追加することを推奨します。",
                severity="suggestion",
            )
        ],
        provider_used="claude",
        model_used="claude-sonnet-4-6",
    )


@pytest.fixture
def mock_issue_context():
    """テスト用IssueContext"""
    return IssueContext(
        number=1,
        title="新機能のリクエスト",
        body="新しい機能を追加してください。",
        labels=["enhancement"],
        url="https://github.com/owner/repo/issues/1",
        state="open",
    )


# ─────────────────────────────────────────────────────────────────
# run_review_pipeline テスト
# ─────────────────────────────────────────────────────────────────

class TestReviewPipeline:
    """run_review_pipeline の統合テスト"""

    async def test_pipeline_returns_expected_keys(
        self,
        mock_pr_context,
        mock_review_result,
        mock_issue_context,
        mocker,
    ):
        """パイプラインが期待するキーを持つ辞書を返すこと"""
        # 全ステップをモック
        mocker.patch(
            "src.worker._review_pipeline.get_settings",
            return_value=MagicMock(
                github_pat="ghp_test",
                anthropic_api_key="sk-ant-test",
                claude_model="claude-sonnet-4-6",
                ollama_base_url="http://mdl-ollama:11434",
            ),
        )
        mocker.patch(
            "src.worker._review_pipeline._load_repo_config",
            new=AsyncMock(return_value=MagicMock(
                language="ja",
                llm=MagicMock(provider="claude", model="claude-sonnet-4-6"),
            )),
        )
        mocker.patch(
            "src.worker._review_pipeline.DiffParser",
            return_value=MagicMock(
                fetch_pr_context=AsyncMock(return_value=mock_pr_context)
            ),
        )
        mocker.patch(
            "src.worker._review_pipeline.IssueLinker",
            return_value=MagicMock(
                fetch_referenced_issues=AsyncMock(return_value=[mock_issue_context])
            ),
        )
        mock_provider = MagicMock(provider_name="claude", model_name="claude-sonnet-4-6")
        mocker.patch(
            "src.worker._review_pipeline.LLMRouter",
            return_value=MagicMock(
                get_provider=AsyncMock(return_value=mock_provider)
            ),
        )
        mocker.patch(
            "src.worker._review_pipeline.ReviewAgent",
            return_value=MagicMock(
                run=AsyncMock(return_value=mock_review_result)
            ),
        )
        mocker.patch(
            "src.worker._review_pipeline.GitHubCommenter",
            return_value=MagicMock(
                post_review=AsyncMock(return_value=2)
            ),
        )
        # キャッシュをモック（シングルトン汚染防止）
        mock_cache = MagicMock()
        mock_cache.get.return_value = None  # 常にキャッシュMISS
        mocker.patch("src.worker._review_pipeline.get_review_cache", return_value=mock_cache)

        result = await run_review_pipeline(
            repo_full_name="owner/repo",
            pr_number=7,
        )

        assert result["repo"] == "owner/repo"
        assert result["pr_number"] == 7
        assert result["comment_count"] == 2
        assert result["inline_count"] == 1
        assert result["provider"] == "claude"
        assert result["model"] == "claude-sonnet-4-6"

    async def test_pipeline_calls_all_steps(
        self,
        mock_pr_context,
        mock_review_result,
        mocker,
    ):
        """6つのステップが全て呼ばれること"""
        mocker.patch(
            "src.worker._review_pipeline.get_settings",
            return_value=MagicMock(
                github_pat="ghp_test",
                anthropic_api_key="sk-ant-test",
                claude_model="claude-sonnet-4-6",
                ollama_base_url="http://mdl-ollama:11434",
            ),
        )
        load_config_mock = AsyncMock(return_value=MagicMock(
            language="ja",
            llm=MagicMock(provider="claude", model="claude-sonnet-4-6"),
        ))
        mocker.patch("src.worker._review_pipeline._load_repo_config", new=load_config_mock)

        diff_parser_mock = MagicMock(fetch_pr_context=AsyncMock(return_value=mock_pr_context))
        mocker.patch("src.worker._review_pipeline.DiffParser", return_value=diff_parser_mock)

        issue_linker_mock = MagicMock(fetch_referenced_issues=AsyncMock(return_value=[]))
        mocker.patch("src.worker._review_pipeline.IssueLinker", return_value=issue_linker_mock)

        mock_provider = MagicMock(provider_name="claude", model_name="claude-sonnet-4-6")
        llm_router_mock = MagicMock(get_provider=AsyncMock(return_value=mock_provider))
        mocker.patch("src.worker._review_pipeline.LLMRouter", return_value=llm_router_mock)

        review_agent_mock = MagicMock(run=AsyncMock(return_value=mock_review_result))
        mocker.patch("src.worker._review_pipeline.ReviewAgent", return_value=review_agent_mock)

        commenter_mock = MagicMock(post_review=AsyncMock(return_value=1))
        mocker.patch("src.worker._review_pipeline.GitHubCommenter", return_value=commenter_mock)

        # キャッシュをモック（シングルトン汚染防止）
        mock_cache = MagicMock()
        mock_cache.get.return_value = None  # 常にキャッシュMISS
        mocker.patch("src.worker._review_pipeline.get_review_cache", return_value=mock_cache)

        await run_review_pipeline(repo_full_name="owner/repo", pr_number=7)

        # 各ステップが呼ばれたことを確認
        load_config_mock.assert_awaited_once_with("owner/repo", "ghp_test")
        diff_parser_mock.fetch_pr_context.assert_awaited_once()
        issue_linker_mock.fetch_referenced_issues.assert_awaited_once()
        llm_router_mock.get_provider.assert_awaited_once()
        review_agent_mock.run.assert_awaited_once()
        commenter_mock.post_review.assert_awaited_once()


# ─────────────────────────────────────────────────────────────────
# _expand_env_vars テスト
# ─────────────────────────────────────────────────────────────────

class TestExpandEnvVars:
    """_expand_env_vars の環境変数展開テスト"""

    def test_expands_string(self, monkeypatch):
        """文字列内の ${VAR} が展開されること"""
        monkeypatch.setenv("MY_KEY", "my_value")
        from src.worker._review_pipeline import _expand_env_vars
        result = _expand_env_vars("prefix_${MY_KEY}_suffix")
        assert result == "prefix_my_value_suffix"

    def test_expands_dict(self, monkeypatch):
        """辞書内の値が展開されること"""
        monkeypatch.setenv("API_KEY", "sk-test")
        from src.worker._review_pipeline import _expand_env_vars
        result = _expand_env_vars({"key": "${API_KEY}"})
        assert result == {"key": "sk-test"}

    def test_expands_list(self, monkeypatch):
        """リスト内の要素が展開されること"""
        monkeypatch.setenv("ITEM", "value")
        from src.worker._review_pipeline import _expand_env_vars
        result = _expand_env_vars(["${ITEM}", "literal"])
        assert result == ["value", "literal"]

    def test_missing_env_var_keeps_placeholder(self, monkeypatch):
        """未定義の環境変数はプレースホルダーをそのまま保持すること"""
        monkeypatch.delenv("MISSING_VAR", raising=False)
        from src.worker._review_pipeline import _expand_env_vars
        result = _expand_env_vars("${MISSING_VAR}")
        assert result == "${MISSING_VAR}"

    def test_non_string_passthrough(self):
        """非文字列値はそのまま返ること"""
        from src.worker._review_pipeline import _expand_env_vars
        assert _expand_env_vars(42) == 42
        assert _expand_env_vars(True) is True
        assert _expand_env_vars(None) is None
