"""
CodeHawk Engine — Review Agent
Phase 2 マルチパスレビュー実行エンジン（Pass 1: Summary, Pass 2: Line Review, Pass 3: Analyzer）

FROZEN: ReviewResult / InlineComment データクラスの変更は AGENTS.md の承認が必要。
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import List, Optional

from src.collector.diff_parser import PRContext
from src.collector.issue_linker import IssueContext
from src.engine.prompt_builder import PromptBuilder
from src.engine.providers.base import BaseLLMProvider
from src.gateway.config import CodeHawkYaml

logger = logging.getLogger(__name__)

# インラインコメントの最大件数（GitHub APIの負荷軽減）
MAX_INLINE_COMMENTS = 20


@dataclass
class InlineComment:
    """
    インラインレビューコメントを表すデータクラス。
    FROZEN: Output層が依存するため変更禁止。
    """

    path: str
    line: int          # 変更後ファイルの行番号（GitHub Review API の "line" パラメータ）
    body: str
    severity: str = "info"    # "critical" | "warning" | "info" | "suggestion"


@dataclass
class ReviewResult:
    """
    レビュー全体の結果を保持するデータクラス。
    FROZEN: Output層が依存するため変更禁止。
    """

    summary: str
    inline_comments: List[InlineComment] = field(default_factory=list)
    provider_used: str = ""
    model_used: str = ""


class ReviewAgent:
    """
    Phase 1 マルチパスレビューエンジン。

    Pass 1 (Summary): PR全体のサマリー・ウォークスルー生成
    Pass 2 (Line Review): インラインコメント生成（JSON形式）
    """

    def __init__(self, provider: BaseLLMProvider, repo_config: CodeHawkYaml) -> None:
        self._provider = provider
        self._config = repo_config
        self._prompt_builder = PromptBuilder(repo_config=repo_config)

    async def run(
        self,
        pr_context: PRContext,
        referenced_issues: List[IssueContext],
        analyzer_results: Optional[List] = None,
    ) -> ReviewResult:
        """
        マルチパスレビューを実行する。

        Args:
            pr_context: PR diff・メタ情報
            referenced_issues: 関連Issueのコンテキスト
            analyzer_results: Linter/SAST/シークレット検出結果（Phase 2以降）

        Returns:
            ReviewResult: サマリーとインラインコメント
        """
        result = ReviewResult(
            summary="",
            provider_used=self._provider.provider_name,
            model_used=self._provider.model_name,
        )

        # ── Pass 1: Summary ───────────────────────────────────────
        logger.info(
            "Pass 1 (Summary) starting | pr=%s#%d | provider=%s/%s",
            pr_context.repo_full_name,
            pr_context.pr_number,
            self._provider.provider_name,
            self._provider.model_name,
        )
        system_prompt, user_prompt = self._prompt_builder.build_summary_prompt(
            pr_context=pr_context,
            referenced_issues=referenced_issues,
        )
        summary_response = await self._provider.complete(user_prompt, system=system_prompt)
        result.summary = summary_response.content
        logger.info(
            "Pass 1 complete | summary_len=%d | in_tokens=%d | out_tokens=%d",
            len(result.summary),
            summary_response.input_tokens,
            summary_response.output_tokens,
        )

        # ── Pass 2: Line Review ───────────────────────────────────
        # path_filters を適用してレビュー対象ファイルを絞り込む
        reviewable_files = [
            f for f in pr_context.changed_files
            if not self._prompt_builder.should_skip_file(f.path)
        ]

        logger.info(
            "Pass 2 (Line Review) starting | reviewable_files=%d/%d",
            len(reviewable_files),
            len(pr_context.changed_files),
        )

        # レビュー対象ファイルが存在し、diffがある場合のみ実行
        if reviewable_files and pr_context.unified_diff.strip():
            # 最初に一致した path_instruction を適用（Phase 2+でファイル別に拡張）
            path_instruction: Optional[str] = None
            for f in reviewable_files:
                pi = self._prompt_builder.get_path_instruction(f.path)
                if pi:
                    path_instruction = pi
                    break

            system_prompt, user_prompt = self._prompt_builder.build_line_review_prompt(
                pr_context=pr_context,
                referenced_issues=referenced_issues,
                path_instruction=path_instruction,
            )
            line_response = await self._provider.complete(user_prompt, system=system_prompt)
            result.inline_comments = self._parse_inline_comments(line_response.content)

            logger.info(
                "Pass 2 complete | inline_comments=%d | in_tokens=%d | out_tokens=%d",
                len(result.inline_comments),
                line_response.input_tokens,
                line_response.output_tokens,
            )
        else:
            logger.info("Pass 2 skipped | no reviewable files or empty diff")

        # ── Pass 3: Analyzer Integration ────────────────────────────────
        # Linter/SAST/シークレット検出結果がある場合のみ実行
        if analyzer_results:
            # 全ツールの findings をフラット化
            all_findings = [
                finding
                for result in analyzer_results
                for finding in getattr(result, "findings", [])
            ]

            if all_findings:
                logger.info(
                    "Pass 3 (Analyzer) starting | findings=%d | tools=%s",
                    len(all_findings),
                    [getattr(r, 'tool', '?') for r in analyzer_results],
                )
                system_prompt, user_prompt = self._prompt_builder.build_analyzer_review_prompt(
                    pr_context=pr_context,
                    tool_findings=all_findings,
                )
                analyzer_response = await self._provider.complete(
                    user_prompt, system=system_prompt
                )
                pass3_comments = self._parse_inline_comments(analyzer_response.content)

                # Pass 3 のコメントを追加（MAX_INLINE_COMMENTS の限界内で）
                remaining_slots = MAX_INLINE_COMMENTS - len(result.inline_comments)
                if remaining_slots > 0 and pass3_comments:
                    added = pass3_comments[:remaining_slots]
                    result.inline_comments.extend(added)
                    logger.info(
                        "Pass 3 complete | analyzer_comments=%d | total_inline=%d",
                        len(added),
                        len(result.inline_comments),
                    )
                else:
                    logger.info(
                        "Pass 3 complete but inline cap reached | skipped=%d",
                        len(pass3_comments),
                    )
            else:
                logger.info("Pass 3 skipped | no analyzer findings")
        else:
            logger.info("Pass 3 skipped | no analyzer results provided")

        return result

    def _parse_inline_comments(self, llm_output: str) -> List[InlineComment]:
        """
        LLMのレスポンスからインラインコメントのJSONを抽出・パースする。

        LLMには以下の形式で返すよう指示している:
        ```json
        [{"path": "...", "line": 42, "severity": "warning", "body": "..."}]
        ```
        """
        # ```json ... ``` ブロックを探す
        json_match = re.search(r"```json\s*([\s\S]*?)\s*```", llm_output, re.MULTILINE)
        if json_match:
            json_str = json_match.group(1).strip()
        else:
            # フォールバック: ``` ブロックを探す
            code_match = re.search(r"```\s*([\s\S]*?)\s*```", llm_output, re.MULTILINE)
            if code_match:
                json_str = code_match.group(1).strip()
            else:
                # フォールバック2: レスポンス全体をパース試行
                json_str = llm_output.strip()

        try:
            data = json.loads(json_str)
        except json.JSONDecodeError as exc:
            logger.warning(
                "Failed to parse inline comments as JSON: %s | output_preview=%s",
                exc,
                llm_output[:200],
            )
            return []

        # リストでない場合の対処（{"comments": [...]} 形式など）
        if isinstance(data, dict):
            data = data.get("comments", [])
        if not isinstance(data, list):
            logger.warning("Unexpected JSON structure for inline comments: %s", type(data))
            return []

        comments: List[InlineComment] = []
        for item in data:
            try:
                comment = InlineComment(
                    path=str(item["path"]),
                    line=int(item["line"]),
                    body=str(item["body"]),
                    severity=str(item.get("severity", "info")),
                )
                comments.append(comment)
            except (KeyError, ValueError, TypeError) as exc:
                logger.warning("Skipping malformed inline comment: %s | item=%s", exc, item)

        # 最大件数制限（GitHub APIの負荷軽減）
        if len(comments) > MAX_INLINE_COMMENTS:
            logger.info(
                "Inline comments capped from %d to %d",
                len(comments),
                MAX_INLINE_COMMENTS,
            )
            comments = comments[:MAX_INLINE_COMMENTS]

        return comments
