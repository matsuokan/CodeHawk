"""
CodeHawk Gateway — FastAPI Application エントリポイント
"""
from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.gateway.api_router import router as api_router
from src.gateway.webhook import router as webhook_router

# ─────────────────────────────────────────────────────────────────
# ロギング設定
# ─────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────
# FastAPI アプリケーション
# ─────────────────────────────────────────────────────────────────
app = FastAPI(
    title="CodeHawk Gateway",
    description=(
        "AI Code Review & Security Check System — GitHub Webhook Gateway.\n\n"
        "GitHub PRのWebhookを受信し、AIレビューパイプラインへ転送します。\n"
        "Phase 6: Webダッシュボード・GitHub OAuth認証対応。"
    ),
    version="6.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    allow_credentials=True,
)

app.include_router(webhook_router)
app.include_router(api_router)


# ─────────────────────────────────────────────────────────────────
# ヘルスチェック
# ─────────────────────────────────────────────────────────────────
@app.get("/health", tags=["health"], summary="ヘルスチェック")
async def health_check() -> dict:
    """サービスの死活確認エンドポイント（Docker healthcheck / Cloudflare Tunnel確認用）"""
    return {"status": "ok", "service": "codehawk-gateway", "version": "6.0.0"}


# ──────────────────────────────────────────────────────────
class _OAuthRouter:
    """
    GitHub OAuthエンドポイント
      GET /auth/github          → GitHub認可画面へリダイレクト
      GET /auth/github/callback → JWT発行→ダッシュボードへリダイレクト
    """
    pass

from fastapi import Request
from fastapi.responses import RedirectResponse
from src.gateway.auth import (
    build_oauth_url,
    exchange_code_for_token,
    get_github_user,
    issue_jwt,
)
from src.gateway.config import get_settings


@app.get("/auth/github", tags=["auth"], summary="GitHub OAuth認証開始")
async def auth_github() -> RedirectResponse:
    """GitHub OAuth認可画面へリダイレクトする"""
    settings = get_settings()
    if not settings.github_oauth_client_id:
        return RedirectResponse(
            url=f"{settings.dashboard_url}/login?error=oauth_not_configured"
        )
    url = build_oauth_url(client_id=settings.github_oauth_client_id)
    return RedirectResponse(url=url)


@app.get("/auth/github/callback", tags=["auth"], summary="GitHub OAuthコールバック")
async def auth_github_callback(code: str = "", error: str = "") -> RedirectResponse:
    """
    GitHubからのcallbackを処理し、JWTを発行してダッシュボードへリダイレクトする。
    """
    settings = get_settings()

    if error or not code:
        reason = error or "no_code"
        logger.warning("GitHub OAuth callback error: %s", reason)
        return RedirectResponse(
            url=f"{settings.dashboard_url}/login?error={reason}"
        )

    try:
        access_token = await exchange_code_for_token(
            code=code,
            client_id=settings.github_oauth_client_id,
            client_secret=settings.github_oauth_client_secret,
        )
        github_user = await get_github_user(access_token)
        github_login = github_user["login"]
        jwt_token = issue_jwt(
            github_login=github_login,
            jwt_secret=settings.jwt_secret,
        )
        logger.info("✅ GitHub OAuth success | user=%s", github_login)
        return RedirectResponse(
            url=f"{settings.dashboard_url}/auth/callback?token={jwt_token}"
        )
    except Exception as exc:
        logger.error("GitHub OAuth callback failed: %s", exc)
        return RedirectResponse(
            url=f"{settings.dashboard_url}/login?error=auth_failed"
        )


# ─────────────────────────────────────────────────────────────────
# Phase 7 準備: GitLab Webhook スタブ
# ─────────────────────────────────────────────────────────────────

@app.post("/webhook/gitlab", tags=["webhook"], summary="GitLab Webhook (Phase 7 stub)")
async def gitlab_webhook(request: Request) -> dict:
    """
    GitLab Webhook receiver — Phase 7 で本実装。
    現時点では受信してログだけ残す。
    """
    body = await request.body()
    logger.info(
        "GitLab webhook received (not yet implemented) | body_size=%d",
        len(body),
    )
    return {"status": "received", "note": "GitLab support coming in Phase 7"}


# ─────────────────────────────────────────────────────────────────
# ライフサイクルイベント
# ─────────────────────────────────────────────────────────────────
@app.on_event("startup")
async def on_startup() -> None:
    logger.info("🦅 CodeHawk Gateway started (version=6.0.0)")


@app.on_event("shutdown")
async def on_shutdown() -> None:
    logger.info("🦅 CodeHawk Gateway shutting down")
