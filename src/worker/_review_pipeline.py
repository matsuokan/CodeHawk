"""
CodeHawk Worker — Review Pipeline
コンテキスト収集 → AIレビュー → GitHub投稿 の直列実行
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict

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

logger = logging.getLogger(__name__)


async def run_review_pipeline(
    repo_full_name: str,
    pr_number: int,
) -> Dict[str, Any]:
    """
    Phase 1 レビューパイプライン（エンドツーエンド）

    実行順序:
    1. リポジトリの .CodeHawk.yaml をロード
    2. PR diff・メタ情報を収集
    3. 関連Issueのコンテキストを取得
    4. LLMプロバイダーを選択
    5. AIレビュー実行（Pass 1: Summary, Pass 2: Line Review）
    6. GitHub PRにコメントを投稿
    """
    settings = get_settings()

    # ── Step 1: .CodeHawk.yaml ロード ─────────────────────────────
    repo_config = await _load_repo_config(repo_full_name, settings.github_pat)
    logger.info(
        "Config loaded | language=%s | provider=%s | model=%s",
        repo_config.language,
        repo_config.llm.provider,
        repo_config.llm.model,
    )

    # ── Step 2: PR diff + メタ情報収集 ────────────────────────────
    diff_parser = DiffParser(github_pat=settings.github_pat)
    pr_context = await diff_parser.fetch_pr_context(
        repo_full_name=repo_full_name,
        pr_number=pr_number,
    )
    logger.info(
        "PR context collected | files=%d | diff_size=%d chars | commits=%d",
        len(pr_context.changed_files),
        len(pr_context.unified_diff),
        pr_context.commits_count,
    )

    # ── Step 3: 関連Issueコンテキスト取得 ──────────────────────────
    issue_linker = IssueLinker(github_pat=settings.github_pat)
    referenced_issues = await issue_linker.fetch_referenced_issues(
        repo_full_name=repo_full_name,
        pr_body=pr_context.pr_body,
    )
    logger.info("Referenced issues fetched: %d", len(referenced_issues))

    # ── Step 3.5: Analyzer並列実行 (Phase 2) ──────────────────
    # .CodeHawk.yaml の tools 設定に基づくLinter/SAST/シークレット検出を並列実行
    changed_file_paths = [f.path for f in pr_context.changed_files]
    analyzer_results = []

    if repo_config.tools.linters:
        linter_runner = LinterRunner(linters=repo_config.tools.linters)
        linter_results = await linter_runner.run_all(
            file_paths=changed_file_paths, cwd="."
        )
        analyzer_results.extend(linter_results)
        total_findings = sum(len(r.findings) for r in linter_results)
        logger.info("Linter analysis complete | tools=%d | findings=%d",
                    len(linter_results), total_findings)

    if repo_config.tools.sast:
        sast_runner = SASTRunner(sast_tools=repo_config.tools.sast)
        sast_results = await sast_runner.run_all(
            file_paths=changed_file_paths, cwd="."
        )
        analyzer_results.extend(sast_results)
        total_findings = sum(len(r.findings) for r in sast_results)
        logger.info("SAST analysis complete | tools=%d | findings=%d",
                    len(sast_results), total_findings)

    if repo_config.tools.secrets:
        secrets_checker = SecretsChecker(secrets_tools=repo_config.tools.secrets)
        secrets_results = await secrets_checker.run_all(
            file_paths=changed_file_paths, cwd="."
        )
        analyzer_results.extend(secrets_results)
        total_findings = sum(len(r.findings) for r in secrets_results)
        logger.info("Secrets check complete | tools=%d | findings=%d",
                    len(secrets_results), total_findings)

    # ── Step 4: LLMプロバイダー選択 ──────────────────────────────
    llm_router = LLMRouter(settings=settings, repo_config=repo_config)
    provider = await llm_router.get_provider()

    # ── Step 5: AIレビュー実行 ────────────────────────────────────
    review_agent = ReviewAgent(provider=provider, repo_config=repo_config)
    review_result = await review_agent.run(
        pr_context=pr_context,
        referenced_issues=referenced_issues,
        analyzer_results=analyzer_results or None,
    )
    logger.info(
        "Review completed | summary_len=%d | inline_comments=%d | provider=%s/%s",
        len(review_result.summary),
        len(review_result.inline_comments),
        review_result.provider_used,
        review_result.model_used,
    )

    # ── Step 6: GitHub PRコメント投稿 ─────────────────────────────
    commenter = GitHubCommenter(github_pat=settings.github_pat)
    comment_count = await commenter.post_review(
        repo_full_name=repo_full_name,
        pr_number=pr_number,
        review_result=review_result,
        pr_context=pr_context,
    )

    return {
        "repo": repo_full_name,
        "pr_number": pr_number,
        "comment_count": comment_count,
        "inline_count": len(review_result.inline_comments),
        "provider": review_result.provider_used,
        "model": review_result.model_used,
    }


async def _load_repo_config(repo_full_name: str, github_pat: str) -> CodeHawkYaml:
    """
    GitHubのRaw APIから対象リポジトリの .CodeHawk.yaml を取得する。
    ファイルが存在しない、または取得失敗の場合はデフォルト設定を返す。

    NOTE: Phase 1ではリポジトリをクローンしないため、Raw APIを使用する。
          Phase 2以降(repo clone)では、ローカルファイルから直接読む実装に変更すること。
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
                # 環境変数展開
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
