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
