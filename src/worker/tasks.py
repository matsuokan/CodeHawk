"""
CodeHawk Worker — Celery Tasks
"""
from __future__ import annotations

import logging

from celery import Task

from src.worker.celery_app import celery_app

logger = logging.getLogger(__name__)


class ReviewTask(Task):
    """ベースタスク: 失敗時の共通ロギング"""

    def on_failure(self, exc: Exception, task_id: str, args: tuple, kwargs: dict, einfo) -> None:
        logger.error(
            "Task FAILED | task_id=%s | exc=%s | args=%s | kwargs=%s",
            task_id,
            exc,
            args,
            kwargs,
        )


@celery_app.task(
    base=ReviewTask,
    bind=True,
    name="src.worker.tasks.review_pull_request",
    max_retries=3,
    default_retry_delay=60,
)
def review_pull_request(
    self,
    repo_full_name: str,
    pr_number: int,
    dry_run: bool = False,
) -> dict:
    """
    PRレビューメインタスク。

    Args:
        repo_full_name: "owner/repo" 形式のリポジトリ名
        pr_number: PRナンバー

    Returns:
        レビュー結果サマリー辞書

    Raises:
        Retry: リトライ可能なエラーの場合（最大3回）
    """
    import asyncio

    from src.worker._review_pipeline import run_review_pipeline

    logger.info(
        "Review task started | repo=%s | pr=#%d | attempt=%d",
        repo_full_name,
        pr_number,
        self.request.retries + 1,
    )

    try:
        result = asyncio.run(
            run_review_pipeline(
                repo_full_name=repo_full_name,
                pr_number=pr_number,
                dry_run=dry_run,
            )
        )
        logger.info(
            "Review task completed | repo=%s | pr=#%d | comments=%d | model=%s",
            repo_full_name,
            pr_number,
            result.get("comment_count", 0),
            result.get("model", "unknown"),
        )
        return result

    except Exception as exc:
        logger.exception(
            "Review task failed | repo=%s | pr=#%d | attempt=%d",
            repo_full_name,
            pr_number,
            self.request.retries + 1,
        )
        raise self.retry(exc=exc)


@celery_app.task(
    base=ReviewTask,
    bind=True,
    name="src.worker.tasks.chat_command",
    max_retries=2,
    default_retry_delay=30,
)
def chat_command(
    self,
    repo_full_name: str,
    pr_number: int,
    command: str,
    args: str = "",
    comment_id: int = 0,
) -> dict:
    """
    @codehawk チャットコマンドタスク (Phase 3)。

    Args:
        repo_full_name: "owner/repo" 形式のリポジトリ名
        pr_number: PRナンバー
        command: コマンド名 (review, explain, help)
        args: コマンド引数
        comment_id: 返信元のコメントID

    Returns:
        チャット応答結果辞書
    """
    import asyncio

    from src.worker.chat_pipeline import run_chat_pipeline

    logger.info(
        "Chat command task started | repo=%s | pr=#%d | command=%s | attempt=%d",
        repo_full_name,
        pr_number,
        command,
        self.request.retries + 1,
    )

    try:
        result = asyncio.run(
            run_chat_pipeline(
                repo_full_name=repo_full_name,
                pr_number=pr_number,
                command=command,
                args=args,
                comment_id=comment_id,
            )
        )
        logger.info(
            "Chat command task completed | repo=%s | pr=#%d | command=%s | status=%s",
            repo_full_name,
            pr_number,
            command,
            result.get("status", "unknown"),
        )
        return result

    except Exception as exc:
        logger.exception(
            "Chat command task failed | repo=%s | pr=#%d | command=%s",
            repo_full_name,
            pr_number,
            command,
        )
        raise self.retry(exc=exc)

