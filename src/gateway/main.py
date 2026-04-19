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
        "Phase 5: 並列化・キャッシュ・トークン最適化済み。"
    ),
    version="5.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["POST", "GET"],
    allow_headers=["*"],
)

app.include_router(webhook_router)
app.include_router(api_router)


# ─────────────────────────────────────────────────────────────────
# ヘルスチェック
# ─────────────────────────────────────────────────────────────────
@app.get("/health", tags=["health"], summary="ヘルスチェック")
async def health_check() -> dict:
    """サービスの死活確認エンドポイント（Docker healthcheck / Cloudflare Tunnel確認用）"""
    return {"status": "ok", "service": "codehawk-gateway", "version": "5.0.0"}


# ─────────────────────────────────────────────────────────────────
# ライフサイクルイベント
# ─────────────────────────────────────────────────────────────────
@app.on_event("startup")
async def on_startup() -> None:
    logger.info("🦅 CodeHawk Gateway started (version=5.0.0)")


@app.on_event("shutdown")
async def on_shutdown() -> None:
    logger.info("🦅 CodeHawk Gateway shutting down")
