"""
CodeHawk Platform — GitLab Stub
Phase 7 で本実装予定。全メソッドが NotImplementedError を raise する。
"""
from __future__ import annotations

import logging
from typing import List, Optional

from src.platform.base import CommentPosted, GitPlatform

logger = logging.getLogger(__name__)


class GitLabPlatform(GitPlatform):
    """
    GitLab MergeRequest 対応 — Phase 7 で実装。
    現時点では全メソッドが NotImplementedError を raise する。
    """

    def __init__(self, token: str = "", webhook_secret: str = "", base_url: str = "https://gitlab.com") -> None:
        self._token = token
        self._webhook_secret = webhook_secret
        self._base_url = base_url

    @property
    def platform_name(self) -> str:
        return "gitlab"

    async def fetch_pr_diff(self, owner: str, repo: str, pr_number: int) -> str:
        raise NotImplementedError("GitLab support coming in Phase 7")

    async def get_changed_files(self, owner: str, repo: str, pr_number: int) -> List[str]:
        raise NotImplementedError("GitLab support coming in Phase 7")

    async def post_summary_comment(
        self, owner: str, repo: str, pr_number: int, body: str
    ) -> CommentPosted:
        raise NotImplementedError("GitLab support coming in Phase 7")

    async def post_review_comments(
        self,
        owner: str,
        repo: str,
        pr_number: int,
        head_sha: str,
        comments: List[dict],
    ) -> List[CommentPosted]:
        raise NotImplementedError("GitLab support coming in Phase 7")

    async def verify_webhook(self, body: bytes, signature: Optional[str]) -> bool:
        raise NotImplementedError("GitLab support coming in Phase 7")
