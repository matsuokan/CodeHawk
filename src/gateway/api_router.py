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
        "version": "6.0.0",
        "worker_count": worker_count,
        "queue_status": queue_status,
    }


# ─────────────────────────────────────────────────────────────────
# Phase 6: ダッシュボード API エンドポイント
# ─────────────────────────────────────────────────────────────────

from fastapi import Depends
from src.gateway.auth import TokenPayload, get_current_user
from src.gateway.schemas import (
    AddLearningRequest,
    AddRepositoryRequest,
    ConfigYamlResponse,
    LearningItem,
    LearningListResponse,
    MeResponse,
    PaginatedReviews,
    RepositoryItem,
    RepositoryListResponse,
    ReviewDetailResponse,
    ReviewSummaryItem,
    RiskBreakdown,
    StatsResponse,
    TokenUsage,
    UsageResponse,
    WebhookSecretResponse,
)
from src.knowledge.store import ReviewStore


def _get_store() -> ReviewStore:
    """ReviewStore インスタンスを返す (DI対応)"""
    import os
    from pathlib import Path
    db_path = Path(os.environ.get("CODEHAWK_DB_PATH", "./codehawk.db"))
    return ReviewStore(db_path=db_path)


def _risk_level(review: dict) -> str:
    """レビューDBレコードからリスクレベルを判定する"""
    critical = review.get("critical_count", 0) or 0
    inline = review.get("inline_count", 0) or 0
    if critical > 0:
        return "high"
    if inline > 5:
        return "medium"
    return "low"


# ─────────────────────────────────────────────────────────────────
# /me — 認証ユーザー情報
# ─────────────────────────────────────────────────────────────────

@router.get(
    "/me",
    response_model=MeResponse,
    summary="認証ユーザー情報",
    tags=["auth"],
)
async def get_me(user: TokenPayload = Depends(get_current_user)) -> MeResponse:
    """JWTから認証ユーザー情報を返す"""
    return MeResponse(
        github_login=user.github_login,
        plan=user.plan,  # type: ignore[arg-type]
        expires_at=user.exp,
    )


# ─────────────────────────────────────────────────────────────────
# /stats — レビュー統計
# ─────────────────────────────────────────────────────────────────

@router.get(
    "/stats",
    response_model=StatsResponse,
    summary="レビュー統計",
)
async def get_stats(
    user: TokenPayload = Depends(get_current_user),
    store: ReviewStore = Depends(_get_store),
) -> StatsResponse:
    """テナントのレビュー統計（KPIカード用）"""
    from src.gateway.auth import PLAN_LIMITS

    raw = store.get_stats(tenant_id=user.github_login)
    plan = user.plan
    limit_prs = PLAN_LIMITS.get(plan, 100)
    this_month = raw["this_month_prs"]
    usage_pct = round((this_month / limit_prs * 100) if limit_prs > 0 else 0.0, 2)

    return StatsResponse(
        total_prs_reviewed=raw["total_prs_reviewed"],
        total_comments=raw["total_comments"],
        total_security_findings=raw["total_security_findings"],
        total_input_tokens=raw["total_input_tokens"],
        total_output_tokens=raw["total_output_tokens"],
        risk_breakdown=RiskBreakdown(),  # 今後 metadata から集計
        this_month_prs=this_month,
        plan=plan,  # type: ignore[arg-type]
        plan_limit_prs=limit_prs,
        plan_usage_pct=usage_pct,
    )


# ─────────────────────────────────────────────────────────────────
# /reviews — レビュー一覧・詳細
# ─────────────────────────────────────────────────────────────────

@router.get(
    "/reviews",
    response_model=PaginatedReviews,
    summary="レビュー履歴一覧",
)
async def list_reviews(
    page: int = 1,
    per_page: int = 20,
    risk: Optional[str] = None,
    repo: Optional[str] = None,
    user: TokenPayload = Depends(get_current_user),
    store: ReviewStore = Depends(_get_store),
) -> PaginatedReviews:
    """ページネーション・フィルター付きのレビュー一覧"""
    if per_page > 100:
        per_page = 100

    rows, total = store.get_reviews_paginated(
        tenant_id=user.github_login,
        page=page,
        per_page=per_page,
        risk_filter=risk,
        repo_filter=repo,
    )

    items = [
        ReviewSummaryItem(
            id=r["id"],
            pr_number=r["pr_number"],
            pr_title=None,
            repo=r["repo_full_name"],
            risk_level=_risk_level(r),  # type: ignore[arg-type]
            status="completed",
            total_comments=r.get("inline_count", 0) or 0,
            total_security_findings=r.get("critical_count", 0) or 0,
            provider_used=r.get("provider"),
            duration_ms=r.get("duration_ms"),
            started_at=r["created_at"],
        )
        for r in rows
    ]

    return PaginatedReviews(
        items=items,
        total=total,
        page=page,
        per_page=per_page,
    )


@router.get(
    "/reviews/{review_id}",
    response_model=ReviewDetailResponse,
    summary="レビュー詳細",
)
async def get_review_detail(
    review_id: int,
    user: TokenPayload = Depends(get_current_user),
    store: ReviewStore = Depends(_get_store),
) -> ReviewDetailResponse:
    """単一レビューの詳細（インラインコメント含む）"""
    review = store.get_review(review_id)
    if not review or review.get("tenant_id", "") != user.github_login:
        raise HTTPException(status_code=404, detail="Review not found")

    raw_comments = store.get_comments_for_review(review_id)
    from src.gateway.schemas import ReviewComment
    comments = [
        ReviewComment(
            id=c["id"],
            file_path=c.get("path"),
            line_number=c.get("line"),
            severity=c.get("severity", "info"),  # type: ignore[arg-type]
            category=c.get("rule_id", "general") or "general",
            title="",
            body=c.get("body", ""),
            source="ai" if c.get("tool", "llm") == "llm" else "linter",  # type: ignore[arg-type]
        )
        for c in raw_comments
    ]

    import json
    meta = json.loads(review.get("metadata", "{}") or "{}")

    return ReviewDetailResponse(
        id=review["id"],
        pr_number=review["pr_number"],
        repo=review["repo_full_name"],
        risk_level=_risk_level(review),  # type: ignore[arg-type]
        status="completed",
        total_comments=review.get("inline_count", 0) or 0,
        total_security_findings=review.get("critical_count", 0) or 0,
        provider_used=review.get("provider"),
        duration_ms=review.get("duration_ms"),
        started_at=review["created_at"],
        summary_text=review.get("summary"),
        comments=comments,
        input_tokens=review.get("input_tokens", 0) or 0,
        output_tokens=review.get("output_tokens", 0) or 0,
        passes_completed=meta.get("passes_completed", []),
    )


# ─────────────────────────────────────────────────────────────────
# /repositories — リポジトリ管理
# ─────────────────────────────────────────────────────────────────

@router.get(
    "/repositories",
    response_model=RepositoryListResponse,
    summary="リポジトリ一覧",
)
async def list_repositories(
    user: TokenPayload = Depends(get_current_user),
    store: ReviewStore = Depends(_get_store),
) -> RepositoryListResponse:
    """テナントのリポジトリ一覧"""
    rows = store.list_repositories(tenant_id=user.github_login)
    items = [
        RepositoryItem(
            id=r["id"],
            owner=r["owner"],
            name=r["name"],
            full_name=r["full_name"],
            primary_language=r.get("primary_language"),
            enabled=bool(r.get("enabled", 1)),
            review_count=r.get("review_count", 0) or 0,
            last_reviewed_at=r.get("last_reviewed_at"),
        )
        for r in rows
    ]
    return RepositoryListResponse(items=items, total=len(items))


@router.post(
    "/repositories",
    response_model=RepositoryItem,
    summary="リポジトリ追加",
    status_code=201,
)
async def add_repository(
    req: AddRepositoryRequest,
    user: TokenPayload = Depends(get_current_user),
    store: ReviewStore = Depends(_get_store),
) -> RepositoryItem:
    """リポジトリを追加する"""
    repo_id = store.add_repository(
        tenant_id=user.github_login,
        owner=req.owner,
        name=req.name,
        primary_language=req.primary_language,
    )
    rows = store.list_repositories(tenant_id=user.github_login)
    row = next((r for r in rows if r["id"] == repo_id), None)
    if not row:
        raise HTTPException(status_code=500, detail="Repository creation failed")
    return RepositoryItem(
        id=row["id"],
        owner=row["owner"],
        name=row["name"],
        full_name=row["full_name"],
        primary_language=row.get("primary_language"),
        enabled=bool(row.get("enabled", 1)),
        review_count=0,
    )


@router.put(
    "/repositories/{repo_id}/toggle",
    response_model=RepositoryItem,
    summary="リポジトリ有効/無効切替",
)
async def toggle_repository(
    repo_id: int,
    user: TokenPayload = Depends(get_current_user),
    store: ReviewStore = Depends(_get_store),
) -> RepositoryItem:
    """リポジトリの有効/無効を切り替える"""
    updated = store.toggle_repository(repo_id=repo_id, tenant_id=user.github_login)
    if not updated:
        raise HTTPException(status_code=404, detail="Repository not found")
    return RepositoryItem(
        id=updated["id"],
        owner=updated["owner"],
        name=updated["name"],
        full_name=updated["full_name"],
        primary_language=updated.get("primary_language"),
        enabled=bool(updated.get("enabled", 1)),
        review_count=0,
    )


# ─────────────────────────────────────────────────────────────────
# /usage — 今月の使用量
# ─────────────────────────────────────────────────────────────────

@router.get(
    "/usage",
    response_model=UsageResponse,
    summary="今月の使用量",
)
async def get_usage(
    user: TokenPayload = Depends(get_current_user),
    store: ReviewStore = Depends(_get_store),
) -> UsageResponse:
    """今月のPRレビュー使用量と上限を返す"""
    from datetime import datetime, timezone, timedelta
    from src.gateway.auth import PLAN_LIMITS

    raw = store.get_usage_this_month(tenant_id=user.github_login)
    plan = user.plan
    limit = PLAN_LIMITS.get(plan, 100)
    prs = raw["prs_reviewed"]
    remaining = (limit - prs) if limit >= 0 else -1

    # 月初の翌月1日を reset_at とする
    now = datetime.now(timezone.utc)
    if now.month == 12:
        reset = now.replace(year=now.year + 1, month=1, day=1,
                            hour=0, minute=0, second=0, microsecond=0)
    else:
        reset = now.replace(month=now.month + 1, day=1,
                            hour=0, minute=0, second=0, microsecond=0)

    return UsageResponse(
        year_month=raw["year_month"],
        prs_reviewed=prs,
        limit=limit,
        remaining=remaining,
        reset_at=reset.isoformat(),
        token_usage=TokenUsage(
            input=raw["input_tokens"],
            output=raw["output_tokens"],
        ),
        plan=plan,  # type: ignore[arg-type]
    )


# ─────────────────────────────────────────────────────────────────
# Phase 6b: Settings エンドポイント
# ─────────────────────────────────────────────────────────────────

@router.get(
    "/settings/webhook-secret",
    response_model=WebhookSecretResponse,
    summary="Webhook Secret取得（マスク済み）",
    tags=["settings"],
)
async def get_webhook_secret(
    user: TokenPayload = Depends(get_current_user),
) -> WebhookSecretResponse:
    """GitHub Webhook Secretを取得する。前4文字のみ表示、残りはマスク。"""
    from src.gateway.config import get_settings
    settings = get_settings()
    secret = settings.github_webhook_secret or ""
    if len(secret) > 4:
        masked = secret[:4] + "•" * (len(secret) - 4)
    else:
        masked = "•" * len(secret) if secret else "(not set)"

    # Webhook URL は API ベース URL + /webhook/github
    base_url = settings.dashboard_url.rstrip("/").replace(":5173", ":8080")
    webhook_url = f"{base_url}/webhook/github"

    return WebhookSecretResponse(
        masked_secret=masked,
        webhook_url=webhook_url,
    )


CODEHAWK_YAML_TEMPLATE = """\
# .CodeHawk.yaml — CodeHawk 設定ファイル
# リポジトリルートに配置してください

language: ja

llm:
  provider: claude
  model: claude-sonnet-4-6

review:
  max_files: 30
  ignore_patterns:
    - "*.lock"
    - "*.min.js"
    - "vendor/**"

security:
  enabled: true
  check_secrets: true

notification:
  discord: false
"""


@router.get(
    "/settings/config-yaml",
    response_model=ConfigYamlResponse,
    summary=".CodeHawk.yaml テンプレート",
    tags=["settings"],
)
async def get_config_yaml(
    user: TokenPayload = Depends(get_current_user),
) -> ConfigYamlResponse:
    """デフォルトの .CodeHawk.yaml テンプレートを返す"""
    return ConfigYamlResponse(yaml_content=CODEHAWK_YAML_TEMPLATE)


# ─────────────────────────────────────────────────────────────────
# Phase 6b: Learnings エンドポイント
# ─────────────────────────────────────────────────────────────────

@router.get(
    "/learnings",
    response_model=LearningListResponse,
    summary="学習ルール一覧",
    tags=["learnings"],
)
async def list_learnings(
    language: str = "",
    user: TokenPayload = Depends(get_current_user),
    store: ReviewStore = Depends(_get_store),
) -> LearningListResponse:
    """テナントの学習ルール一覧を取得する。languageパラメータでフィルタ可能。"""
    items = store.list_learnings(
        tenant_id=user.github_login,
        language=language or None,
    )
    learning_items = [
        LearningItem(
            id=item["id"],
            rule_text=item["rule_text"],
            language=item.get("language", "all"),
            context=item.get("context", ""),
            usage_count=item.get("usage_count", 0),
            created_at=item.get("created_at", ""),
        )
        for item in items
    ]
    return LearningListResponse(items=learning_items, total=len(learning_items))


@router.post(
    "/learnings",
    response_model=LearningItem,
    summary="学習ルール追加",
    status_code=status.HTTP_201_CREATED,
    tags=["learnings"],
)
async def add_learning(
    body: AddLearningRequest,
    user: TokenPayload = Depends(get_current_user),
    store: ReviewStore = Depends(_get_store),
) -> LearningItem:
    """新しい学習ルールを追加する。"""
    learning_id = store.add_learning(
        tenant_id=user.github_login,
        rule_text=body.rule_text,
        language=body.language,
        context=body.context,
    )
    # 追加したレコードを取得して返す
    items = store.list_learnings(tenant_id=user.github_login)
    for item in items:
        if item["id"] == learning_id:
            return LearningItem(
                id=item["id"],
                rule_text=item["rule_text"],
                language=item.get("language", "all"),
                context=item.get("context", ""),
                usage_count=item.get("usage_count", 0),
                created_at=item.get("created_at", ""),
            )
    # フォールバック（通常ここには到達しない）
    from datetime import datetime, timezone
    return LearningItem(
        id=learning_id,
        rule_text=body.rule_text,
        language=body.language,
        context=body.context,
        usage_count=0,
        created_at=datetime.now(timezone.utc).isoformat(),
    )


@router.delete(
    "/learnings/{learning_id}",
    summary="学習ルール削除",
    tags=["learnings"],
)
async def delete_learning(
    learning_id: int,
    user: TokenPayload = Depends(get_current_user),
    store: ReviewStore = Depends(_get_store),
) -> dict:
    """学習ルールを削除する。"""
    deleted = store.delete_learning(
        learning_id=learning_id,
        tenant_id=user.github_login,
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Learning not found")
    return {"deleted": True, "id": learning_id}
