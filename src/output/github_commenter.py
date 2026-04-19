"""
CodeHawk Output — GitHub Commenter
GitHub Review API を使用してPRにサマリー + インラインコメントを投稿する
"""
from __future__ import annotations

import logging
from typing import List

import httpx

from src.collector.diff_parser import PRContext
from src.engine.review_agent import ReviewResult
from src.output.formatters import format_inline_comment, format_pr_summary

logger = logging.getLogger(__name__)

GITHUB_API_BASE = "https://api.github.com"


class GitHubCommenter:
    """
    GitHub Review API を使用してPRにレビューコメントを投稿する。

    投稿方式:
    - POST /repos/{owner}/{repo}/pulls/{pr}/reviews
    - event: "COMMENT"（承認/却下はしない）
    - サマリー + インラインコメントを1リクエストでまとめて投稿

    フォールバック:
    - インラインコメントで行番号エラーが発生した場合、
      インラインなしでサマリーのみ再投稿する
    """

    def __init__(self, github_pat: str) -> None:
        self._headers = {
            "Authorization": f"token {github_pat}",
            "Accept": "application/vnd.github.v3+json",
            "Content-Type": "application/json",
        }

    async def post_review(
        self,
        repo_full_name: str,
        pr_number: int,
        review_result: ReviewResult,
        pr_context: PRContext,
    ) -> int:
        """
        PRにサマリーコメントとインラインコメントを投稿する。

        Args:
            repo_full_name: "owner/repo" 形式
            pr_number: PRナンバー
            review_result: AIレビュー結果
            pr_context: PRコンテキスト（サマリーフォーマット用）

        Returns:
            投稿した総コメント数（1サマリー + インライン数）
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            head_sha = pr_context.head_sha or await self._fetch_head_sha(
                client, repo_full_name, pr_number
            )

            return await self._post_review_with_fallback(
                client=client,
                repo_full_name=repo_full_name,
                pr_number=pr_number,
                head_sha=head_sha,
                review_result=review_result,
                pr_context=pr_context,
            )

    async def _fetch_head_sha(
        self,
        client: httpx.AsyncClient,
        repo_full_name: str,
        pr_number: int,
    ) -> str:
        """PR HEADのコミットSHAを取得する（pr_contextに含まれない場合のフォールバック）"""
        url = f"{GITHUB_API_BASE}/repos/{repo_full_name}/pulls/{pr_number}"
        resp = await client.get(url, headers=self._headers)
        resp.raise_for_status()
        return resp.json()["head"]["sha"]

    async def _post_review_with_fallback(
        self,
        client: httpx.AsyncClient,
        repo_full_name: str,
        pr_number: int,
        head_sha: str,
        review_result: ReviewResult,
        pr_context: PRContext,
    ) -> int:
        """
        サマリー + インラインコメントをまとめて投稿する。
        インラインコメントでエラーが発生した場合、サマリーのみで再試行する。
        """
        url = f"{GITHUB_API_BASE}/repos/{repo_full_name}/pulls/{pr_number}/reviews"
        summary_body = format_pr_summary(review_result, pr_context)

        # GitHub Review API 用コメントリスト
        inline_payloads = [
            {
                "path": ic.path,
                "line": ic.line,
                "body": format_inline_comment(ic),
                "side": "RIGHT",    # 変更後のコード（RIGHT side）
            }
            for ic in review_result.inline_comments
        ]

        payload = {
            "commit_id": head_sha,
            "body": summary_body,
            "event": "COMMENT",
            "comments": inline_payloads,
        }

        resp = await client.post(url, headers=self._headers, json=payload)

        # 422: 行番号エラーなど（インラインコメントが不正な場合）
        if resp.status_code == 422 and inline_payloads:
            logger.warning(
                "Review POST failed with inline comments (status=422). "
                "Retrying without inline comments | repo=%s | pr=#%d",
                repo_full_name,
                pr_number,
            )
            payload["comments"] = []
            resp = await client.post(url, headers=self._headers, json=payload)
            resp.raise_for_status()
            logger.info(
                "Review posted (summary only, fallback) | repo=%s | pr=#%d",
                repo_full_name,
                pr_number,
            )
            return 1

        resp.raise_for_status()

        logger.info(
            "Review posted successfully | repo=%s | pr=#%d | inline_comments=%d",
            repo_full_name,
            pr_number,
            len(inline_payloads),
        )

        return 1 + len(inline_payloads)
