"""
CodeHawk Platform — 抽象基底クラス
全Gitプラットフォーム (GitHub / GitLab / Bitbucket) が実装するインターフェース。

※ FROZEN候補: このインターフェースは Phase 7 以降で全プロバイダーが依存する。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, List, Optional


@dataclass
class PRInfo:
    """PR（MergeRequest）の基本情報"""
    number: int
    title: str
    body: str
    author: str
    head_sha: str
    base_branch: str
    pr_url: str
    diff_url: str


@dataclass
class CommentPosted:
    """投稿済みコメントの結果"""
    comment_id: int
    url: str


class GitPlatform(ABC):
    """
    Git プラットフォーム抽象基底クラス。
    GitHub / GitLab / Bitbucket が実装する。

    Provider Pattern に従い、全てのプラットフォーム操作は
    このインターフェースを介して行う。
    """

    @property
    @abstractmethod
    def platform_name(self) -> str:
        """プラットフォーム識別子 ("github" | "gitlab" | "bitbucket")"""

    @abstractmethod
    async def fetch_pr_diff(self, owner: str, repo: str, pr_number: int) -> str:
        """PR の unified diff を取得する。"""

    @abstractmethod
    async def get_changed_files(self, owner: str, repo: str, pr_number: int) -> List[str]:
        """変更ファイル一覧を取得する。"""

    @abstractmethod
    async def post_summary_comment(
        self, owner: str, repo: str, pr_number: int, body: str
    ) -> CommentPosted:
        """PR へサマリーコメントを投稿する。"""

    @abstractmethod
    async def post_review_comments(
        self,
        owner: str,
        repo: str,
        pr_number: int,
        head_sha: str,
        comments: List[dict],
    ) -> List[CommentPosted]:
        """インラインレビューコメントを投稿する。"""

    @abstractmethod
    async def verify_webhook(self, body: bytes, signature: Optional[str]) -> bool:
        """Webhook 署名を検証する。"""
