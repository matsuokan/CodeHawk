"""
CodeHawk Engine — Review Agent
Phase 5 マルチパスレビュー実行エンジン（並列最適化版）

Pass 1 (Summary) と Pass 3 (Analyzer) を asyncio.gather() で並列実行し、
Pass 2 (Line Review) はPass 1のサマリーを使用するため直列実行する。

FROZEN: ReviewResult / InlineComment データクラスの変更は AGENTS.md の承認が必要。
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from typing import List, Optional

from src.collector.diff_parser import PRContext
from src.collector.issue_linker import IssueContext
from src.engine.prompt_builder import PromptBuilder
from src.engine.providers.base import BaseLLMProvider, LLMResponse
from src.gateway.config import CodeHawkYaml
from src.perf.metrics import MetricsCollector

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
    Phase 5 マルチパスレビューエンジン（並列最適化版）。

    実行フロー:
      Phase A (並列): Pass1 (Summary) + Pass3 (Analyzer) を同時実行
      Phase B (直列): Pass2 (Line Review) — Pass1のサマリーを使用するため直列

    Pass 1 (Summary): PR全体のサマリー・ウォークスルー生成
    Pass 2 (Line Review): インラインコメント生成（JSON形式）
    Pass 3 (Analyzer): Linter/SAST/Secrets検出結果のAI解釈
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
        metrics: Optional[MetricsCollector] = None,
    ) -> ReviewResult:
        """
        マルチパスレビューを実行する（Phase 5: 並列最適化版）。

        Args:
            pr_context: PR diff・メタ情報
            referenced_issues: 関連Issueのコンテキスト
            analyzer_results: Linter/SAST/シークレット検出結果（Phase 2以降）
            metrics: パフォーマンス計測コレクター（省略可）

        Returns:
            ReviewResult: サマリーとインラインコメント
        """
        result = ReviewResult(
            summary="",
            provider_used=self._provider.provider_name,
            model_used=self._provider.model_name,
        )

        # ── Phase A: Pass1 と Analyzer(Pass3用) を並列実行 ─────────────
        logger.info(
            "Phase A (parallel): Pass1 + Pass3 starting | pr=%s#%d | provider=%s/%s",
            pr_context.repo_full_name,
            pr_context.pr_number,
            self._provider.provider_name,
            self._provider.model_name,
        )

        # Pass3用 findings の準備（analyzer_resultsがある場合）
        all_findings = []
        if analyzer_results:
            all_findings = [
                finding
                for ar in analyzer_results
                for finding in getattr(ar, "findings", [])
            ]

        # Pass1とPass3を並列タスクとして準備
        pass1_coro = self._run_pass1(pr_context, referenced_issues, metrics)

        if all_findings:
            pass3_coro = self._run_pass3(pr_context, all_findings, analyzer_results, metrics)
            logger.info(
                "Phase A: Pass1 + Pass3 running concurrently | findings=%d", len(all_findings)
            )
            pass1_response, pass3_comments = await asyncio.gather(pass1_coro, pass3_coro)
        else:
            logger.info("Phase A: Pass3 skipped (no analyzer findings), running Pass1 alone")
            pass1_response = await pass1_coro
            pass3_comments = []

        result.summary = pass1_response.content
        logger.info(
            "Phase A complete | summary_len=%d | pass3_comments=%d",
            len(result.summary),
            len(pass3_comments),
        )

        # ── Phase B: Pass2 (Line Review) — Pass1サマリーを前提とする直列実行 ─
        reviewable_files = [
            f for f in pr_context.changed_files
            if not self._prompt_builder.should_skip_file(f.path)
        ]

        logger.info(
            "Phase B (Pass2): Line Review starting | reviewable_files=%d/%d",
            len(reviewable_files),
            len(pr_context.changed_files),
        )

        if reviewable_files and pr_context.unified_diff.strip():
            path_instruction: Optional[str] = None
            for f in reviewable_files:
                pi = self._prompt_builder.get_path_instruction(f.path)
                if pi:
                    path_instruction = pi
                    break

            _step = metrics.measure("pass2") if metrics else _noop_ctx()
            with _step:
                system_prompt, user_prompt = self._prompt_builder.build_line_review_prompt(
                    pr_context=pr_context,
                    referenced_issues=referenced_issues,
                    path_instruction=path_instruction,
                )
                line_response = await self._provider.complete(user_prompt, system=system_prompt)

            if metrics:
                metrics.record_tokens(line_response.input_tokens, line_response.output_tokens)

            result.inline_comments = self._parse_inline_comments(line_response.content)
            logger.info(
                "Phase B complete | inline_comments=%d | in_tokens=%d | out_tokens=%d",
                len(result.inline_comments),
                line_response.input_tokens,
                line_response.output_tokens,
            )
        else:
            logger.info("Phase B skipped | no reviewable files or empty diff")

        # ── Pass3コメントのマージ ────────────────────────────────────
        if pass3_comments:
            remaining_slots = MAX_INLINE_COMMENTS - len(result.inline_comments)
            if remaining_slots > 0:
                added = pass3_comments[:remaining_slots]
                result.inline_comments.extend(added)
                logger.info(
                    "Pass3 comments merged | added=%d | total_inline=%d",
                    len(added),
                    len(result.inline_comments),
                )
            else:
                logger.info("Pass3 comments skipped (inline cap reached)")

        return result

    # ─────────────────────────────────────────────────────────────────
    # 内部メソッド: 各パスの実行
    # ─────────────────────────────────────────────────────────────────

    async def _run_pass1(
        self,
        pr_context: PRContext,
        referenced_issues: List[IssueContext],
        metrics: Optional[MetricsCollector],
    ) -> LLMResponse:
        """Pass 1: PR全体のサマリー生成"""
        _step = metrics.measure("pass1") if metrics else _noop_ctx()
        with _step:
            system_prompt, user_prompt = self._prompt_builder.build_summary_prompt(
                pr_context=pr_context,
                referenced_issues=referenced_issues,
            )
            response = await self._provider.complete(user_prompt, system=system_prompt)

        if metrics:
            metrics.record_tokens(response.input_tokens, response.output_tokens)

        logger.info(
            "Pass1 complete | summary_len=%d | in_tokens=%d | out_tokens=%d",
            len(response.content),
            response.input_tokens,
            response.output_tokens,
        )
        return response

    async def _run_pass3(
        self,
        pr_context: PRContext,
        all_findings: list,
        analyzer_results: list,
        metrics: Optional[MetricsCollector],
    ) -> List[InlineComment]:
        """Pass 3: Analyzer結果のAI解釈（Pass1と並列実行可能）"""
        _step = metrics.measure("pass3") if metrics else _noop_ctx()
        with _step:
            system_prompt, user_prompt = self._prompt_builder.build_analyzer_review_prompt(
                pr_context=pr_context,
                tool_findings=all_findings,
            )
            response = await self._provider.complete(user_prompt, system=system_prompt)

        if metrics:
            metrics.record_tokens(response.input_tokens, response.output_tokens)

        comments = self._parse_inline_comments(response.content)
        logger.info(
            "Pass3 complete | findings=%d → comments=%d | tools=%s | in_tokens=%d",
            len(all_findings),
            len(comments),
            [getattr(r, "tool", "?") for r in analyzer_results],
            response.input_tokens,
        )
        return comments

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
            code_match = re.search(r"```\s*([\s\S]*?)\s*```", llm_output, re.MULTILINE)
            if code_match:
                json_str = code_match.group(1).strip()
            else:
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

        if len(comments) > MAX_INLINE_COMMENTS:
            logger.info(
                "Inline comments capped from %d to %d",
                len(comments),
                MAX_INLINE_COMMENTS,
            )
            comments = comments[:MAX_INLINE_COMMENTS]

        return comments


# ─────────────────────────────────────────────────────────────────
# ユーティリティ
# ─────────────────────────────────────────────────────────────────

from contextlib import contextmanager


@contextmanager
def _noop_ctx():
    """MetricsCollectorが渡されない場合のno-opコンテキストマネージャー"""
    yield
