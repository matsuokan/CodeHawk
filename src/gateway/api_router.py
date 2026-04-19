"""
CodeHawk Gateway — API Router
Phase 5: /api/v1/ RESTエンドポイント

エンドポイント:
  POST /api/v1/review         レビュータスクをエンキュー
  GET  /api/v1/review/{id}    タスク結果をポーリング
  GET  /api/v1/status         サービス・キュー状態確認
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from celery.result import AsyncResult
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

router = APIRouter(prefix="/api/v1", tags=["api-v1"])
logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────
# リクエスト/レスポンス スキーマ
# ─────────────────────────────────────────────────────────────────

class ReviewRequest(BaseModel):
    """POST /api/v1/review のリクエストボディ"""
    repo_full_name: str   # "owner/repo" 形式
    pr_number: int
    dry_run: bool = False


class ReviewEnqueuedResponse(BaseModel):
    """POST /api/v1/review のレスポンス"""
    task_id: str
    status: str = "queued"
    repo_full_name: str
    pr_number: int
    dry_run: bool


class TaskStatusResponse(BaseModel):
    """GET /api/v1/review/{task_id} のレスポンス"""
    task_id: str
    status: str            # "queued" | "running" | "completed" | "failed"
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


# ─────────────────────────────────────────────────────────────────
# エンドポイント
# ─────────────────────────────────────────────────────────────────

@router.post(
    "/review",
    response_model=ReviewEnqueuedResponse,
    summary="PRレビューをキューに追加",
    status_code=status.HTTP_202_ACCEPTED,
)
async def trigger_review(req: ReviewRequest) -> ReviewEnqueuedResponse:
    """
    GitHub PRのコードレビューをCeleryキューへエンキューする。

    Webhookを経由せず、直接レビューをトリガーしたい場合に使用する。
    dry_run=true にするとGitHub投稿をスキップし、結果のみ返す。

    **使用例**:
    ```
    curl -X POST http://localhost:8000/api/v1/review \\
         -H "Content-Type: application/json" \\
         -d '{"repo_full_name": "owner/repo", "pr_number": 42}'
    ```
    """
    from src.worker.tasks import review_pull_request

    if not req.repo_full_name or "/" not in req.repo_full_name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="repo_full_name は 'owner/repo' 形式で指定してください",
        )

    if req.pr_number <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="pr_number は1以上の整数で指定してください",
        )

    logger.info(
        "API review triggered | repo=%s | pr=#%d | dry_run=%s",
        req.repo_full_name,
        req.pr_number,
        req.dry_run,
    )

    task = review_pull_request.delay(
        repo_full_name=req.repo_full_name,
        pr_number=req.pr_number,
        dry_run=req.dry_run,
    )

    return ReviewEnqueuedResponse(
        task_id=task.id,
        status="queued",
        repo_full_name=req.repo_full_name,
        pr_number=req.pr_number,
        dry_run=req.dry_run,
    )


@router.get(
    "/review/{task_id}",
    response_model=TaskStatusResponse,
    summary="レビュータスクの結果をポーリング",
)
async def get_review_status(task_id: str) -> TaskStatusResponse:
    """
    Celeryタスクの実行状態と結果を返す。

    status フィールドの値:
    - `queued`    : キューに入っているが未実行
    - `running`   : 実行中
    - `completed` : 正常完了（result フィールドに結果）
    - `failed`    : 失敗（error フィールドにエラーメッセージ）

    **ポーリング例**:
    ```
    # 完了まで1秒ごとにポーリング
    while true; do
        result=$(curl -s http://localhost:8000/api/v1/review/{task_id})
        status=$(echo $result | jq -r '.status')
        [ "$status" = "completed" ] && echo $result && break
        sleep 1
    done
    ```
    """
    from src.worker.celery_app import celery_app

    async_result = AsyncResult(task_id, app=celery_app)

    celery_state = async_result.state  # PENDING / STARTED / SUCCESS / FAILURE

    state_map = {
        "PENDING": "queued",
        "STARTED": "running",
        "SUCCESS": "completed",
        "FAILURE": "failed",
        "RETRY":   "running",
        "REVOKED": "failed",
    }
    mapped_status = state_map.get(celery_state, "queued")

    result = None
    error = None

    if celery_state == "SUCCESS":
        result = async_result.result
    elif celery_state == "FAILURE":
        exc = async_result.result
        error = str(exc) if exc else "Unknown error"

    return TaskStatusResponse(
        task_id=task_id,
        status=mapped_status,
        result=result,
        error=error,
    )


@router.get(
    "/status",
    summary="サービス・キュー状態確認",
)
async def get_service_status() -> Dict[str, Any]:
    """
    CodeHawk サービスとCeleryキューの状態を返す。

    モニタリング・ヘルスチェック用エンドポイント。
    """
    try:
        from src.worker.celery_app import celery_app
        inspect = celery_app.control.inspect(timeout=2.0)
        stats = inspect.stats() or {}
        worker_count = len(stats)
        queue_status = "healthy" if worker_count > 0 else "degraded"
    except Exception as exc:
        logger.warning("Failed to inspect Celery workers: %s", exc)
        worker_count = 0
        queue_status = "unknown"

    return {
        "service": "codehawk-gateway",
        "version": "5.0.0",
        "worker_count": worker_count,
        "queue_status": queue_status,
    }
