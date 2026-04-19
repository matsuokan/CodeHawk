"""
CodeHawk Platform — GitHub 実装
既存の GitHubCommenter / DiffParser を内部で使用するアダプター。

※ GitHubCommenter は削除しない。このクラスは薄いラッパーとして機能する。
"""
from __future__ import annotations

import hashlib
import hmac
import logging
from typing import List, Optional

import httpx

from src.platform.base import CommentPosted, GitPlatform

logger = logging.getLogger(__name__)

GITHUB_API_BASE = "https://api.github.com"


class GitHubPlatform(GitPlatform):
    """
    GitHub プラットフォーム実装。
    既存の GitHubCommenter を内部で呼ぶ薄いアダプター。
    """

    def __init__(self, token: str, webhook_secret: str = "") -> None:
        self._token = token
        self._webhook_secret = webhook_secret
        self._headers = {
            "Authorization": f"token {token}",
            "Accept": "application/vnd.github.v3+json",
        }

    @property
    def platform_name(self) -> str:
        return "github"

    async def fetch_pr_diff(self, owner: str, repo: str, pr_number: int) -> str:
        """GitHub PR の unified diff を取得する"""
        url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/pulls/{pr_number}"
        diff_headers = {**self._headers, "Accept": "application/vnd.github.v3.diff"}
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(url, headers=diff_headers)
            resp.raise_for_status()
            return resp.text

    async def get_changed_files(self, owner: str, repo: str, pr_number: int) -> List[str]:
        """PR の変更ファイル一覧を取得する"""
        url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/pulls/{pr_number}/files"
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(url, headers=self._headers)
            resp.raise_for_status()
            return [f["filename"] for f in resp.json()]

    async def post_summary_comment(
        self, owner: str, repo: str, pr_number: int, body: str
    ) -> CommentPosted:
        """PR にサマリーコメントを投稿する"""
        url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/issues/{pr_number}/comments"
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                url, headers=self._headers, json={"body": body}
            )
            resp.raise_for_status()
            data = resp.json()
            return CommentPosted(comment_id=data["id"], url=data["html_url"])

    async def post_review_comments(
        self,
        owner: str,
        repo: str,
        pr_number: int,
        head_sha: str,
        comments: List[dict],
    ) -> List[CommentPosted]:
        """インラインレビューコメントを投稿する（GitHub Review API）"""
        url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/pulls/{pr_number}/reviews"
        payload = {
            "commit_id": head_sha,
            "body": "",
            "event": "COMMENT",
            "comments": [
                {
                    "path": c.get("path", ""),
                    "line": c.get("line", 1),
                    "body": c.get("body", ""),
                    "side": "RIGHT",
                }
                for c in comments
            ],
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url, headers=self._headers, json=payload)
            resp.raise_for_status()
            # GitHub Review API は1つのレビューオブジェクトを返す
            data = resp.json()
            return [CommentPosted(comment_id=data["id"], url=data.get("html_url", ""))]

    async def verify_webhook(self, body: bytes, signature: Optional[str]) -> bool:
        """GitHub Webhook の HMAC-SHA256 署名を検証する"""
        if not self._webhook_secret:
            return True  # secret未設定時はスキップ
        if not signature:
            return False
        expected_sig = "sha256=" + hmac.new(
            self._webhook_secret.encode(), body, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected_sig, signature)
