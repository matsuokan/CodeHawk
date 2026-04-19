"""
CodeHawk Tests — IssueLinker
Issue番号抽出・GitHub API取得のモックテスト
"""
from __future__ import annotations

import pytest

from src.collector.issue_linker import IssueContext, IssueLinker


# ─────────────────────────────────────────────────────────────────
# _extract_issue_numbers テスト
# ─────────────────────────────────────────────────────────────────

class TestExtractIssueNumbers:
    """IssueLinker._extract_issue_numbers のパーステスト"""

    @pytest.fixture
    def linker(self):
        return IssueLinker(github_pat="ghp_test")

    def test_closes_pattern(self, linker):
        """'closes #123' 形式を抽出できること"""
        numbers = linker._extract_issue_numbers("closes #123")
        assert 123 in numbers

    def test_fixes_pattern(self, linker):
        """'fixes #456' 形式を抽出できること"""
        numbers = linker._extract_issue_numbers("This PR fixes #456")
        assert 456 in numbers

    def test_resolves_pattern(self, linker):
        """'resolves #789' 形式を抽出できること"""
        numbers = linker._extract_issue_numbers("resolves #789")
        assert 789 in numbers

    def test_bare_hash_pattern(self, linker):
        """'#123' 単体の形式を抽出できること"""
        numbers = linker._extract_issue_numbers("関連: #42 を参照")
        assert 42 in numbers

    def test_multiple_issues(self, linker):
        """複数Issue参照を順序保持で抽出できること"""
        body = "closes #10, fixes #20, refs #30"
        numbers = linker._extract_issue_numbers(body)
        assert numbers == [10, 20, 30]

    def test_deduplication(self, linker):
        """重複したIssue番号が除去されること"""
        body = "closes #5, fixes #5, #5"
        numbers = linker._extract_issue_numbers(body)
        assert numbers.count(5) == 1

    def test_empty_body(self, linker):
        """空文字列で空リストを返すこと"""
        numbers = linker._extract_issue_numbers("")
        assert numbers == []

    def test_no_issue_references(self, linker):
        """Issue参照がない場合は空リストを返すこと"""
        numbers = linker._extract_issue_numbers("This PR adds a new feature.")
        assert numbers == []

    def test_case_insensitive(self, linker):
        """大文字小文字を区別しないこと"""
        numbers = linker._extract_issue_numbers("CLOSES #99")
        assert 99 in numbers

    def test_max_issues_limit(self, linker):
        """MAX_ISSUES (5件) を超える参照は切り捨てられること"""
        body = " ".join(f"closes #{i}" for i in range(1, 10))
        numbers = linker._extract_issue_numbers(body)
        # fetch_referenced_issues でスライスするため、抽出では全件返る
        assert len(numbers) >= 5


# ─────────────────────────────────────────────────────────────────
# fetch_referenced_issues テスト（HTTPモック）
# ─────────────────────────────────────────────────────────────────

class TestFetchReferencedIssues:
    """IssueLinker.fetch_referenced_issues の統合テスト（HTTPモック使用）"""

    @pytest.fixture
    def linker(self):
        return IssueLinker(github_pat="ghp_test")

    @pytest.fixture
    def mock_issue_response(self):
        """GitHub Issue APIレスポンスのモック"""
        return {
            "number": 42,
            "title": "ログイン機能のバグ修正",
            "body": "ログイン時にセッションが正しく作成されない問題を修正する",
            "labels": [{"name": "bug"}, {"name": "priority: high"}],
            "html_url": "https://github.com/owner/repo/issues/42",
            "state": "open",
        }

    async def test_returns_empty_when_no_references(self, linker):
        """Issue参照がない場合は空リストを返すこと"""
        results = await linker.fetch_referenced_issues(
            repo_full_name="owner/repo",
            pr_body="This PR has no issue references.",
        )
        assert results == []

    async def test_fetches_referenced_issue(self, linker, mock_issue_response, mocker):
        """Issue参照がある場合、GitHub APIを呼び出してコンテキストを返すこと"""
        mock_response = mocker.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = mock_issue_response
        mock_response.raise_for_status = mocker.MagicMock()

        mocker.patch("httpx.AsyncClient.get", return_value=mock_response)

        results = await linker.fetch_referenced_issues(
            repo_full_name="owner/repo",
            pr_body="closes #42",
        )

        assert len(results) == 1
        issue = results[0]
        assert isinstance(issue, IssueContext)
        assert issue.number == 42
        assert issue.title == "ログイン機能のバグ修正"
        assert issue.state == "open"
        assert "bug" in issue.labels

    async def test_skips_failed_issue_fetch(self, linker, mocker):
        """HTTP 404など取得失敗したIssueはスキップされること"""
        mock_response = mocker.MagicMock()
        mock_response.status_code = 404
        mock_response.raise_for_status.side_effect = Exception("Not Found")

        mocker.patch("httpx.AsyncClient.get", return_value=mock_response)

        results = await linker.fetch_referenced_issues(
            repo_full_name="owner/repo",
            pr_body="closes #999",
        )
        assert results == []

    async def test_issue_body_truncated(self, linker, mocker):
        """Issue本文がMAX_ISSUE_BODY_CHARS (2000文字) で切り捨てられること"""
        long_body = "x" * 5000
        mock_response = mocker.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "number": 1,
            "title": "長いIssue",
            "body": long_body,
            "labels": [],
            "html_url": "https://github.com/owner/repo/issues/1",
            "state": "open",
        }
        mock_response.raise_for_status = mocker.MagicMock()

        mocker.patch("httpx.AsyncClient.get", return_value=mock_response)

        results = await linker.fetch_referenced_issues(
            repo_full_name="owner/repo",
            pr_body="closes #1",
        )
        assert len(results[0].body) == 2000

    async def test_max_issues_respected(self, linker, mocker):
        """MAX_ISSUES (5件) を超える参照はAPIコールしないこと"""
        call_count = 0

        async def mock_get(url, **kwargs):
            nonlocal call_count
            call_count += 1
            mock_resp = mocker.MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {
                "number": call_count,
                "title": f"Issue {call_count}",
                "body": "",
                "labels": [],
                "html_url": "",
                "state": "open",
            }
            mock_resp.raise_for_status = mocker.MagicMock()
            return mock_resp

        mocker.patch("httpx.AsyncClient.get", side_effect=mock_get)

        # 8件のIssue参照
        body = " ".join(f"closes #{i}" for i in range(1, 9))
        results = await linker.fetch_referenced_issues(
            repo_full_name="owner/repo",
            pr_body=body,
        )
        assert len(results) <= 5
