"""
CodeHawk Collector — Diff Parser
GitHub API経由でPR diffを取得し、unidiffでパースする
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import List, Optional

import httpx
import unidiff

logger = logging.getLogger(__name__)

# LLMのコンテキストウィンドウを考慮したdiffサイズ上限（約80KトークンのClaudeに余裕を持つ）
MAX_DIFF_CHARS = 80_000

GITHUB_API_BASE = "https://api.github.com"


@dataclass
class HunkLine:
    """diffの1行を表すデータクラス"""

    line_number: int       # 変更後ファイルの行番号（removed行はsource行番号）
    content: str           # 行の内容（改行含む）
    change_type: str       # "added" | "removed" | "context"


@dataclass
class ChangedFile:
    """PRで変更された1ファイルを表すデータクラス"""

    path: str
    source_path: Optional[str]          # リネーム元のパス
    hunks: List[List[HunkLine]] = field(default_factory=list)
    added_lines: int = 0
    removed_lines: int = 0
    is_new_file: bool = False
    is_deleted_file: bool = False
    is_renamed: bool = False


@dataclass
class PRContext:
    """
    PRのコンテキスト全体を保持するデータクラス。
    FROZEN: このデータクラスの変更はAGENTS.mdの承認が必要。
    """

    repo_full_name: str
    pr_number: int
    pr_title: str
    pr_body: str
    pr_url: str
    base_branch: str
    head_branch: str
    author: str
    changed_files: List[ChangedFile]
    unified_diff: str          # 生のdiff文字列（プロンプト注入用）
    commits_count: int = 0
    head_sha: str = ""         # GitHub Review APIで必要


class DiffParser:
    """GitHub API経由でPR情報とdiffを取得し、PRContextを構築する"""

    def __init__(self, github_pat: str) -> None:
        self._json_headers = {
            "Authorization": f"token {github_pat}",
            "Accept": "application/vnd.github.v3+json",
        }
        self._diff_headers = {
            "Authorization": f"token {github_pat}",
            "Accept": "application/vnd.github.v3.diff",
        }

    async def fetch_pr_context(self, repo_full_name: str, pr_number: int) -> PRContext:
        """
        PRのメタ情報とdiffを並列取得してPRContextを構築する。

        Args:
            repo_full_name: "owner/repo" 形式
            pr_number: PRナンバー

        Returns:
            PRContext: パース済みのPRコンテキスト
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            pr_meta, raw_diff = await self._fetch_parallel(client, repo_full_name, pr_number)

        # diffサイズ制限
        if len(raw_diff) > MAX_DIFF_CHARS:
            logger.warning(
                "Diff too large (%d chars), truncating to %d | repo=%s | pr=#%d",
                len(raw_diff),
                MAX_DIFF_CHARS,
                repo_full_name,
                pr_number,
            )
            raw_diff = raw_diff[:MAX_DIFF_CHARS] + "\n\n... (diff truncated due to size limit)"

        changed_files = self._parse_diff(raw_diff)

        return PRContext(
            repo_full_name=repo_full_name,
            pr_number=pr_number,
            pr_title=pr_meta.get("title", ""),
            pr_body=pr_meta.get("body") or "",
            pr_url=pr_meta.get("html_url", ""),
            base_branch=pr_meta["base"]["ref"],
            head_branch=pr_meta["head"]["ref"],
            author=pr_meta["user"]["login"],
            changed_files=changed_files,
            unified_diff=raw_diff,
            commits_count=pr_meta.get("commits", 0),
            head_sha=pr_meta["head"]["sha"],
        )

    async def _fetch_parallel(
        self, client: httpx.AsyncClient, repo_full_name: str, pr_number: int
    ) -> tuple[dict, str]:
        """PRメタ情報とdiffを並列取得する"""
        import asyncio

        base_url = f"{GITHUB_API_BASE}/repos/{repo_full_name}/pulls/{pr_number}"

        meta_task = asyncio.create_task(
            client.get(base_url, headers=self._json_headers)
        )
        diff_task = asyncio.create_task(
            client.get(base_url, headers=self._diff_headers)
        )

        meta_resp, diff_resp = await asyncio.gather(meta_task, diff_task)
        meta_resp.raise_for_status()
        diff_resp.raise_for_status()

        return meta_resp.json(), diff_resp.text

    def _parse_diff(self, raw_diff: str) -> List[ChangedFile]:
        """unidiffでdiffをパースしてChangedFileリストに変換する"""
        changed_files: List[ChangedFile] = []

        if not raw_diff.strip():
            return changed_files

        try:
            patch_set = unidiff.PatchSet(raw_diff)
        except Exception as exc:
            logger.warning("Failed to parse diff with unidiff: %s. Returning empty file list.", exc)
            return changed_files

        for patched_file in patch_set:
            hunks: List[List[HunkLine]] = []
            added_count = 0
            removed_count = 0

            for hunk in patched_file:
                hunk_lines: List[HunkLine] = []
                for line in hunk:
                    if line.is_added:
                        hunk_lines.append(HunkLine(
                            line_number=line.target_line_no or 0,
                            content=line.value,
                            change_type="added",
                        ))
                        added_count += 1
                    elif line.is_removed:
                        hunk_lines.append(HunkLine(
                            line_number=line.source_line_no or 0,
                            content=line.value,
                            change_type="removed",
                        ))
                        removed_count += 1
                    else:
                        hunk_lines.append(HunkLine(
                            line_number=line.target_line_no or 0,
                            content=line.value,
                            change_type="context",
                        ))
                hunks.append(hunk_lines)

            changed_files.append(ChangedFile(
                path=patched_file.path,
                source_path=patched_file.source_file if patched_file.is_rename else None,
                hunks=hunks,
                added_lines=added_count,
                removed_lines=removed_count,
                is_new_file=patched_file.is_added_file,
                is_deleted_file=patched_file.is_removed_file,
                is_renamed=patched_file.is_rename,
            ))

        return changed_files
