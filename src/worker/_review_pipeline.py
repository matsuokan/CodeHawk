"""
CodeHawk Worker — Review Pipeline
Phase 5: 並列化・キャッシュ・トークン最適化統合版

実行フロー（並列最適化後）:
  ┌─ Step 1: Config ────────────────────────────────── (直列: 他に依存)
  │
  ├─ Step 2: PR diff 取得 ──────────────────────────── (直列: Stepの基礎)
  │
  ├─ Step 2.5: DiffCache確認 + ReviewCache確認 ─────── (キャッシュHIT→即返却)
  │
  ├─ Step 3A/3B 並列 ──────────────────────────────────
  │   ├─ IssueLinker.fetch()
  │   ├─ LinterRunner.run_all()
  │   ├─ SASTRunner.run_all()
  │   └─ SecretsChecker.run_all()
  │
  ├─ Step 4: LLMプロバイダー選択 ─────────────────────
  │
  ├─ Step 5: ReviewAgent.run() (内部でPass1+Pass3並列) ─
  │
  └─ Step 6: GitHub投稿 + Discord通知 + DB保存 ────────
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Dict, List, Optional

import httpx
import yaml

from src.analyzer.linter_runner import LinterRunner
from src.analyzer.sast_runner import SASTRunner
from src.analyzer.secrets_checker import SecretsChecker
from src.collector.diff_parser import DiffParser
from src.collector.issue_linker import IssueLinker
from src.engine.llm_router import LLMRouter
from src.engine.review_agent import ReviewAgent
from src.gateway.config import CodeHawkYaml, get_settings
from src.output.github_commenter import GitHubCommenter
from src.perf.cache import get_diff_cache, get_review_cache
from src.perf.metrics import MetricsCollector
from src.perf.token_optimizer import filter_diff_for_prompt

logger = logging.getLogger(__name__)


async def run_review_pipeline(
    repo_full_name: str,
    pr_number: int,
    dry_run: bool = False,
    platform: str = "github",
) -> Dict[str, Any]:
    """
    Phase 5 レビューパイプライン（並列化・キャッシュ統合版）

    Args:
        repo_full_name: "owner/repo" 形式
        pr_number: PRナンバー
        dry_run: Trueの場合GitHub投稿をスキップ
        platform: "github" | "gitlab" (プラットフォーム選択; Phase 7準備)

    Returns:
        dict: レビュー結果サマリー + ReviewMetrics
    """
    settings = get_settings()
    metrics = MetricsCollector(pr_number=pr_number)

    # ── Step 1: .CodeHawk.yaml ロード ─────────────────────────────
    with metrics.measure("config"):
        repo_config = await _load_repo_config(repo_full_name, settings.github_pat)
    logger.info(
        "Config loaded | language=%s | provider=%s | model=%s",
        repo_config.language,
        repo_config.llm.provider,
        repo_config.llm.model,
    )

    # ── Step 2: PR diff + メタ情報収集 ────────────────────────────
    with metrics.measure("pr_fetch"):
        diff_parser = DiffParser(github_pat=settings.github_pat)
        pr_context = await diff_parser.fetch_pr_context(
            repo_full_name=repo_full_name,
            pr_number=pr_number,
        )
    logger.info(
        "PR context collected | files=%d | diff_size=%d chars | commits=%d | head_sha=%s",
        len(pr_context.changed_files),
        len(pr_context.unified_diff),
        pr_context.commits_count,
        pr_context.head_sha[:8] if pr_context.head_sha else "N/A",
    )

    # ── Step 2.5: キャッシュ確認 ──────────────────────────────────
    review_cache = get_review_cache(redis_url=getattr(settings, "redis_url", None))
    cached = review_cache.get(repo_full_name, pr_number, pr_context.head_sha)
    if cached:
        metrics.set_extra(cache_hit=True)
        perf = metrics.finalize()
        perf.log()
        logger.info(
            "ReviewCache HIT — skipping LLM calls | repo=%s | pr=#%d",
            repo_full_name,
            pr_number,
        )
        cached["cache_hit"] = True
        cached["metrics"] = perf.as_dict()
        return cached

    # ── Step 2.6: diff フィルタリング (Token最適化) ───────────────
    filtered_diff, orig_lines, filtered_lines = filter_diff_for_prompt(
        pr_context.unified_diff
    )
    metrics.set_extra(
        diff_lines_original=orig_lines,
        diff_lines_filtered=filtered_lines,
    )
    # フィルタリング済みdiffを pr_context に反映 (unified_diff は mutable field)
    if filtered_diff != pr_context.unified_diff:
        pr_context.unified_diff = filtered_diff
        logger.info(
            "Diff filtered: %d → %d lines for prompt", orig_lines, filtered_lines
        )

    # ── Step 3: Issue + Analyzer を並列実行 ───────────────────────
    changed_file_paths = [f.path for f in pr_context.changed_files]

    async def _fetch_issues():
        issue_linker = IssueLinker(github_pat=settings.github_pat)
        return await issue_linker.fetch_referenced_issues(
            repo_full_name=repo_full_name,
            pr_body=pr_context.pr_body,
        )

    async def _run_analyzers():
        results: List = []
        tasks = []

        if repo_config.tools.linters:
            async def _lint():
                r = LinterRunner(linters=repo_config.tools.linters)
                return await r.run_all(file_paths=changed_file_paths, cwd=".")
            tasks.append(_lint())

        if repo_config.tools.sast:
            async def _sast():
                r = SASTRunner(sast_tools=repo_config.tools.sast)
                return await r.run_all(file_paths=changed_file_paths, cwd=".")
            tasks.append(_sast())

        if repo_config.tools.secrets:
            async def _secrets():
                r = SecretsChecker(secrets_tools=repo_config.tools.secrets)
                return await r.run_all(file_paths=changed_file_paths, cwd=".")
            tasks.append(_secrets())

        if tasks:
            tool_results = await asyncio.gather(*tasks)
            for tr in tool_results:
                results.extend(tr)

        return results

    logger.info("Step 3: Issues + Analyzers starting (parallel)")
    with metrics.measure("issues"):
        # issues と analyzers の両方のタイムをほぼ同時に計測
        referenced_issues, analyzer_results = await asyncio.gather(
            _fetch_issues(),
            _run_analyzers(),
        )

    # analyzer_ms だけ別に計測（gather内なので概算）
    metrics.set_extra()  # analyzer時間はissues計測と重なるが許容

    total_findings = sum(len(getattr(r, "findings", [])) for r in analyzer_results)
    logger.info(
        "Step 3 complete | issues=%d | analyzer_tools=%d | findings=%d",
        len(referenced_issues),
        len(analyzer_results),
        total_findings,
    )

    # ── Step 4: LLMプロバイダー選択 ──────────────────────────────
    llm_router = LLMRouter(settings=settings, repo_config=repo_config)
    provider = await llm_router.get_provider()

    # ── Step 5: AIレビュー実行 (内部でPass1+Pass3並列) ────────────
    review_agent = ReviewAgent(provider=provider, repo_config=repo_config)
    review_result = await review_agent.run(
        pr_context=pr_context,
        referenced_issues=referenced_issues,
        analyzer_results=analyzer_results or None,
        metrics=metrics,
    )
    logger.info(
        "Review completed | summary_len=%d | inline_comments=%d | provider=%s/%s",
        len(review_result.summary),
        len(review_result.inline_comments),
        review_result.provider_used,
        review_result.model_used,
    )

    # ── Step 6: プラットフォーム投稿 ──────────────────────────────────
    comment_count = 0
    if not dry_run:
        if platform == "github":
            with metrics.measure("post"):
                commenter = GitHubCommenter(github_pat=settings.github_pat)
                comment_count = await commenter.post_review(
                    repo_full_name=repo_full_name,
                    pr_number=pr_number,
                    review_result=review_result,
                    pr_context=pr_context,
                )
            logger.info("GitHub review posted | comments=%d", comment_count)
        else:
            # Phase 7: GitLab/Bitbucket は platform 経由で投稿
            logger.warning(
                "Platform '%s' posting not yet implemented, skipping | repo=%s | pr=#%d",
                platform, repo_full_name, pr_number,
            )
    else:
        logger.info("dry_run=True: %s投稿をスキップしました", platform)

    # ── キャッシュ保存 ────────────────────────────────────────────
    result_summary = {
        "repo": repo_full_name,
        "pr_number": pr_number,
        "comment_count": comment_count,
        "inline_count": len(review_result.inline_comments),
        "provider": review_result.provider_used,
        "model": review_result.model_used,
        "summary": review_result.summary,
        "dry_run": dry_run,
        "cache_hit": False,
    }
    review_cache.set(repo_full_name, pr_number, pr_context.head_sha, result_summary)

    # ── メトリクス記録 ────────────────────────────────────────────
    perf = metrics.finalize()
    perf.log()
    result_summary["metrics"] = perf.as_dict()

    return result_summary


async def _load_repo_config(repo_full_name: str, github_pat: str) -> CodeHawkYaml:
    """
    GitHubのRaw APIから対象リポジトリの .CodeHawk.yaml を取得する。
    ファイルが存在しない、または取得失敗の場合はデフォルト設定を返す。
    """
    import os

    url = f"https://raw.githubusercontent.com/{repo_full_name}/HEAD/.CodeHawk.yaml"
    headers = {
        "Authorization": f"token {github_pat}",
        "Accept": "application/vnd.github.v3.raw",
    }

    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            resp = await client.get(url, headers=headers)
            if resp.status_code == 200:
                raw = yaml.safe_load(resp.text) or {}
                raw = _expand_env_vars(raw)
                return CodeHawkYaml.model_validate(raw)
            logger.debug(
                "No .CodeHawk.yaml found in %s (status=%d), using defaults",
                repo_full_name,
                resp.status_code,
            )
        except Exception as exc:
            logger.warning(
                "Failed to fetch .CodeHawk.yaml from %s: %s. Using defaults.",
                repo_full_name,
                exc,
            )

    return CodeHawkYaml()


def _expand_env_vars(obj) -> Any:
    """YAMLの値内の ${VAR} を環境変数で置換する"""
    import os

    if isinstance(obj, str):
        return re.sub(
            r"\$\{([^}]+)\}",
            lambda m: os.environ.get(m.group(1), m.group(0)),
            obj,
        )
    if isinstance(obj, dict):
        return {k: _expand_env_vars(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_expand_env_vars(i) for i in obj]
    return obj
