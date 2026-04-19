"""
CodeHawk Gateway — API Response Schemas (Pydantic v2)
Phase 6: ダッシュボード向けレスポンスモデル定義

フロントエンドの TypeScript 型定義 (dashboard/src/api/types.ts) と 1対1で対応する。
このファイルの変更は types.ts の更新も必要。
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


# ─────────────────────────────────────────────────────────────────
# 共通型
# ─────────────────────────────────────────────────────────────────

PlanTier = Literal["free", "pro", "team", "enterprise"]
RiskLevel = Literal["low", "medium", "high", "critical"]
ReviewStatus = Literal["pending", "in_progress", "completed", "failed"]
CommentSeverity = Literal["error", "warning", "suggestion", "info"]
CommentSource = Literal["ai", "linter", "sast"]


# ─────────────────────────────────────────────────────────────────
# 認証
# ─────────────────────────────────────────────────────────────────

class MeResponse(BaseModel):
    """GET /api/v1/me — 認証済みユーザー情報"""
    github_login: str
    plan: PlanTier
    expires_at: int           # Unix timestamp


# ─────────────────────────────────────────────────────────────────
# 統計 (Stats)
# ─────────────────────────────────────────────────────────────────

class IssueCategoryCount(BaseModel):
    category: str
    count: int


class RiskBreakdown(BaseModel):
    low: int = 0
    medium: int = 0
    high: int = 0
    critical: int = 0


class StatsResponse(BaseModel):
    """GET /api/v1/stats — レビュー統計"""
    total_prs_reviewed: int = 0
    total_comments: int = 0
    total_security_findings: int = 0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    risk_breakdown: RiskBreakdown = Field(default_factory=RiskBreakdown)
    top_issue_categories: List[IssueCategoryCount] = Field(default_factory=list)
    this_month_prs: int = 0
    plan: PlanTier = "free"
    plan_limit_prs: int = 100
    plan_usage_pct: float = 0.0


# ─────────────────────────────────────────────────────────────────
# レビュー一覧・詳細
# ─────────────────────────────────────────────────────────────────

class ReviewComment(BaseModel):
    """インラインレビューコメント"""
    id: int
    file_path: Optional[str] = None
    line_number: Optional[int] = None
    severity: CommentSeverity = "info"
    category: str = "general"
    title: str = ""
    body: str
    suggestion: Optional[str] = None
    source: CommentSource = "ai"


class ReviewSummaryItem(BaseModel):
    """GET /api/v1/reviews — 一覧アイテム"""
    id: int
    pr_number: int
    pr_title: Optional[str] = None
    repo: str                          # "owner/repo"
    risk_level: RiskLevel = "low"
    status: ReviewStatus = "completed"
    total_comments: int = 0
    total_security_findings: int = 0
    provider_used: Optional[str] = None
    duration_ms: Optional[int] = None
    started_at: str                    # ISO8601


class ReviewDetailResponse(ReviewSummaryItem):
    """GET /api/v1/reviews/{id} — 詳細"""
    pr_author: Optional[str] = None
    summary_text: Optional[str] = None
    comments: List[ReviewComment] = Field(default_factory=list)
    passes_completed: List[str] = Field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0


class PaginatedReviews(BaseModel):
    """GET /api/v1/reviews — ページネーション付き一覧"""
    items: List[ReviewSummaryItem]
    total: int
    page: int
    per_page: int


# ─────────────────────────────────────────────────────────────────
# リポジトリ
# ─────────────────────────────────────────────────────────────────

class RepositoryItem(BaseModel):
    """リポジトリ情報"""
    id: int
    owner: str
    name: str
    full_name: str                     # "owner/name"
    primary_language: Optional[str] = None
    enabled: bool = True
    review_count: int = 0
    last_reviewed_at: Optional[str] = None


class RepositoryListResponse(BaseModel):
    items: List[RepositoryItem]
    total: int


class AddRepositoryRequest(BaseModel):
    """POST /api/v1/repositories — リポジトリ追加"""
    owner: str
    name: str
    primary_language: Optional[str] = None


# ─────────────────────────────────────────────────────────────────
# 使用量 (Usage)
# ─────────────────────────────────────────────────────────────────

class TokenUsage(BaseModel):
    input: int = 0
    output: int = 0


class UsageResponse(BaseModel):
    """GET /api/v1/usage — 今月の使用量"""
    year_month: str                    # "2026-04"
    prs_reviewed: int = 0
    limit: int = 100                   # -1 = 無制限
    remaining: int = 100
    reset_at: str                      # ISO8601 — 月初リセット日
    token_usage: TokenUsage = Field(default_factory=TokenUsage)
    plan: PlanTier = "free"


# ─────────────────────────────────────────────────────────────────
# 設定 (Settings)
# ─────────────────────────────────────────────────────────────────

class WebhookSecretResponse(BaseModel):
    """GET /api/v1/settings/webhook-secret"""
    masked_secret: str        # "abcd••••••••••••"
    webhook_url: str          # "https://host/webhook/github"


class ConfigYamlResponse(BaseModel):
    """GET /api/v1/settings/config-yaml"""
    yaml_content: str         # .CodeHawk.yaml テンプレート文字列


# ─────────────────────────────────────────────────────────────────
# 学習ルール (Learnings)
# ─────────────────────────────────────────────────────────────────

class LearningItem(BaseModel):
    """学習ルール1件"""
    id: int
    rule_text: str
    language: str = "all"      # "python" | "javascript" | "all" etc.
    context: str = ""
    usage_count: int = 0
    created_at: str            # ISO8601


class AddLearningRequest(BaseModel):
    """POST /api/v1/learnings"""
    rule_text: str
    language: str = "all"
    context: str = ""


class LearningListResponse(BaseModel):
    """GET /api/v1/learnings"""
    items: List[LearningItem]
    total: int
