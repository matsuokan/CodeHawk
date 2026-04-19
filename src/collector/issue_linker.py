"""
CodeHawk Collector — Issue Linker
PR説明文から参照IssueのコンテキストをGitHub APIで取得する
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import List, Optional

import httpx

logger = logging.getLogger(__name__)

GITHUB_API_BASE = "https://api.github.com"

# GitHub標準のIssue参照パターン（closes/fixes/resolves/refs + #番号）
ISSUE_REF_PATTERN = re.compile(
    r"(?:closes?|fixes?|resolves?|refs?|references?)\s*:?\s*#(\d+)"
    r"|(?<!\w)#(\d+)",
    re.IGNORECASE,
)

# 最大取得Issue数（プロンプトサイズの節約）
MAX_ISSUES = 5

# Issue本文の最大文字数（プロンプトサイズの節約）
MAX_ISSUE_BODY_CHARS = 2000


@dataclass
class IssueContext:
    """関連Issueのコンテキストデータクラス"""

    number: int
    title: str
    body: str
    labels: List[str]
    url: str
    state: str     # "open" | "closed"


class IssueLinker:
    """PR説明文からIssue参照を抽出し、GitHub APIでコンテキストを取得する"""

    def __init__(self, github_pat: str) -> None:
        self._headers = {
            "Authorization": f"token {github_pat}",
            "Accept": "application/vnd.github.v3+json",
        }

    async def fetch_referenced_issues(
        self,
        repo_full_name: str,
        pr_body: str,
    ) -> List[IssueContext]:
        """
        PR説明文から参照IssueのコンテキストをGitHub APIで取得する。

        Args:
            repo_full_name: "owner/repo" 形式
            pr_body: PR説明文（Markdown）

        Returns:
            取得できたIssueコンテキストのリスト（最大MAX_ISSUES件）
        """
        issue_numbers = self._extract_issue_numbers(pr_body)
        if not issue_numbers:
            return []

        # 件数上限
        issue_numbers = issue_numbers[:MAX_ISSUES]
        logger.info(
            "Fetching referenced issues | count=%d | numbers=%s",
            len(issue_numbers),
            issue_numbers,
        )

        issues: List[IssueContext] = []
        async with httpx.AsyncClient(timeout=10.0) as client:
            for num in issue_numbers:
                issue = await self._fetch_issue(client, repo_full_name, num)
                if issue:
                    issues.append(issue)

        return issues

    def _extract_issue_numbers(self, pr_body: str) -> List[int]:
        """
        PR説明文からIssue番号を抽出する。
        重複排除・出現順序を保持する。
        """
        seen: set[int] = set()
        result: List[int] = []

        for match in ISSUE_REF_PATTERN.finditer(pr_body):
            # グループ1: "closes #123" 形式、グループ2: "#123" 形式
            raw = match.group(1) or match.group(2)
            if raw:
                num = int(raw)
                if num not in seen:
                    seen.add(num)
                    result.append(num)

        return result

    async def _fetch_issue(
        self,
        client: httpx.AsyncClient,
        repo_full_name: str,
        issue_number: int,
    ) -> Optional[IssueContext]:
        """単一IssueをGitHub APIで取得する"""
        url = f"{GITHUB_API_BASE}/repos/{repo_full_name}/issues/{issue_number}"
        try:
            resp = await client.get(url, headers=self._headers)
            resp.raise_for_status()
            data = resp.json()

            body = (data.get("body") or "")[:MAX_ISSUE_BODY_CHARS]
            labels = [lbl["name"] for lbl in data.get("labels", [])]

            return IssueContext(
                number=data["number"],
                title=data.get("title", ""),
                body=body,
                labels=labels,
                url=data.get("html_url", ""),
                state=data.get("state", "unknown"),
            )
        except httpx.HTTPStatusError as exc:
            logger.warning(
                "Failed to fetch issue #%d: status=%d | repo=%s",
                issue_number,
                exc.response.status_code,
                repo_full_name,
            )
            return None
        except Exception as exc:
            logger.warning("Unexpected error fetching issue #%d: %s", issue_number, exc)
            return None
