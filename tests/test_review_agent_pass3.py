"""
CodeHawk Tests — ReviewAgent Pass 3 (Analyzer Integration)
3パスレビューの統合テスト
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.analyzer.base import ToolFinding, ToolResult
from src.collector.diff_parser import ChangedFile, PRContext
from src.collector.issue_linker import IssueContext
from src.engine.providers.base import LLMResponse
from src.engine.review_agent import InlineComment, ReviewAgent, ReviewResult
from src.gateway.config import CodeHawkYaml


# ─────────────────────────────────────────────────────────────────
# テスト用フィクスチャ
# ─────────────────────────────────────────────────────────────────

@pytest.fixture
def mock_provider():
    provider = MagicMock()
    provider.provider_name = "claude"
    provider.model_name = "claude-sonnet-4-6"
    return provider


@pytest.fixture
def review_agent(mock_provider):
    config = CodeHawkYaml()
    return ReviewAgent(provider=mock_provider, repo_config=config)


@pytest.fixture
def sample_pr_context():
    return PRContext(
        repo_full_name="owner/repo",
        pr_number=1,
        pr_title="feat: セキュリティ修正",
        pr_body="",
        pr_url="https://github.com/owner/repo/pull/1",
        head_sha="abc123",
        base_branch="main",
        head_branch="feat/fix",
        author="testuser",
        changed_files=[
            ChangedFile(
                path="src/auth.py",
                source_path=None,
                added_lines=10,
                removed_lines=0,
            )
        ],
        unified_diff="diff --git a/src/auth.py ...\n+password = 'hardcoded'",
        commits_count=1,
    )


@pytest.fixture
def analyzer_results():
    """テスト用Analyzer結果（banditがパスワードを検出）"""
    return [
        ToolResult(
            tool="bandit",
            findings=[
                ToolFinding(
                    path="src/auth.py",
                    line=5,
                    rule_id="B105",
                    message="Possible hardcoded password: 'hardcoded'",
                    severity="error",
                    tool="bandit",
                )
            ],
            exit_code=1,
        )
    ]


# ─────────────────────────────────────────────────────────────────
# 3パスレビュー統合テスト
# ─────────────────────────────────────────────────────────────────

class TestReviewAgentPass3:
    """ReviewAgent の3パスレビューテスト"""

    async def test_pass3_runs_when_analyzer_results_provided(
        self, review_agent, mock_provider, sample_pr_context, analyzer_results
    ):
        """analyzer_results がある場合、Pass 3が実行されること"""
        # Pass 1 (Summary) のモック
        summary_response = LLMResponse(
            content="サマリー結果", provider="claude", model="claude-sonnet-4-6",
            input_tokens=100, output_tokens=50,
        )
        # Pass 2 (Line Review) のモック
        line_review_response = LLMResponse(
            content="```json\n[]\n```", provider="claude", model="claude-sonnet-4-6",
            input_tokens=200, output_tokens=10,
        )
        # Pass 3 (Analyzer) のモック
        analyzer_review_response = LLMResponse(
            content='```json\n[{"path": "src/auth.py", "line": 5, "severity": "critical", "body": "ハードコードされたパスワードです"}]\n```',
            provider="claude", model="claude-sonnet-4-6",
            input_tokens=300, output_tokens=80,
        )

        mock_provider.complete = AsyncMock(side_effect=[
            summary_response,
            line_review_response,
            analyzer_review_response,
        ])

        result = await review_agent.run(
            pr_context=sample_pr_context,
            referenced_issues=[],
            analyzer_results=analyzer_results,
        )

        assert isinstance(result, ReviewResult)
        assert result.summary == "サマリー結果"
        # Pass 3のコメントが結果に追加されること
        assert any(c.severity == "critical" for c in result.inline_comments)
        # LLMが3回呼ばれること (Pass 1 + Pass 2 + Pass 3)
        assert mock_provider.complete.call_count == 3

    async def test_pass3_skipped_when_no_analyzer_results(
        self, review_agent, mock_provider, sample_pr_context
    ):
        """analyzer_results がない場合、Pass 3がスキップされること"""
        summary_response = LLMResponse(
            content="サマリー", provider="claude", model="claude-sonnet-4-6",
            input_tokens=100, output_tokens=50,
        )
        line_review_response = LLMResponse(
            content="```json\n[]\n```", provider="claude", model="claude-sonnet-4-6",
            input_tokens=200, output_tokens=10,
        )
        mock_provider.complete = AsyncMock(side_effect=[
            summary_response,
            line_review_response,
        ])

        result = await review_agent.run(
            pr_context=sample_pr_context,
            referenced_issues=[],
            analyzer_results=None,  # Analyzerなし
        )

        # Pass 3 はスキップされLLMは2回のみ呼ばれること
        assert mock_provider.complete.call_count == 2

    async def test_pass3_skipped_when_no_findings(
        self, review_agent, mock_provider, sample_pr_context
    ):
        """analyzer_results があっても findings が空の場合、Pass 3がスキップされること"""
        empty_results = [ToolResult(tool="ruff", findings=[], exit_code=0)]

        summary_response = LLMResponse(
            content="サマリー", provider="claude", model="claude-sonnet-4-6",
            input_tokens=100, output_tokens=50,
        )
        line_review_response = LLMResponse(
            content="```json\n[]\n```", provider="claude", model="claude-sonnet-4-6",
            input_tokens=200, output_tokens=10,
        )
        mock_provider.complete = AsyncMock(side_effect=[
            summary_response,
            line_review_response,
        ])

        result = await review_agent.run(
            pr_context=sample_pr_context,
            referenced_issues=[],
            analyzer_results=empty_results,
        )

        # findings が空のため Pass 3 はスキップ → LLMは2回のみ
        assert mock_provider.complete.call_count == 2

    async def test_inline_comment_cap_respected_in_pass3(
        self, review_agent, mock_provider, sample_pr_context, analyzer_results
    ):
        """Pass 3のコメント追加でも MAX_INLINE_COMMENTS を超えないこと"""
        # Pass 2ですでに20件のコメントがある場合
        existing_comments = [
            InlineComment(path="src/auth.py", line=i, body=f"comment {i}", severity="warning")
            for i in range(1, 21)  # 20件
        ]

        summary_response = LLMResponse(
            content="サマリー", provider="claude", model="claude-sonnet-4-6",
            input_tokens=100, output_tokens=50,
        )
        # Pass 2で20件返す
        pass2_json = [
            {"path": "src/auth.py", "line": i, "severity": "warning", "body": f"comment {i}"}
            for i in range(1, 21)
        ]
        import json
        line_review_response = LLMResponse(
            content=f"```json\n{json.dumps(pass2_json)}\n```",
            provider="claude", model="claude-sonnet-4-6",
            input_tokens=200, output_tokens=100,
        )
        # Pass 3でさらに5件返す
        pass3_json = [
            {"path": "src/auth.py", "line": 25 + i, "severity": "critical", "body": f"critical {i}"}
            for i in range(5)
        ]
        analyzer_response = LLMResponse(
            content=f"```json\n{json.dumps(pass3_json)}\n```",
            provider="claude", model="claude-sonnet-4-6",
            input_tokens=300, output_tokens=50,
        )
        mock_provider.complete = AsyncMock(side_effect=[
            summary_response,
            line_review_response,
            analyzer_response,
        ])

        result = await review_agent.run(
            pr_context=sample_pr_context,
            referenced_issues=[],
            analyzer_results=analyzer_results,
        )

        # MAX_INLINE_COMMENTS (20件) を超えないこと
        assert len(result.inline_comments) <= 20
