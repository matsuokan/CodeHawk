"""
CodeHawk Gateway — 認証モジュール
Phase 6: GitHub OAuth + JWT発行・検証

フロー:
  1. GET /auth/github → GitHub OAuth認可URLへリダイレクト
  2. GET /auth/github/callback?code=... → JWT発行 → ダッシュボードへリダイレクト
  3. 全 /api/v1/* エンドポイント → get_current_user() Dependencyで検証
"""
from __future__ import annotations

import logging
import time
from typing import Optional

import httpx
from fastapi import Depends, Header, HTTPException, status
from pydantic import BaseModel

logger = logging.getLogger(__name__)

# JWTはPyJWTを使用（pyproject.tomlに追加済み）
try:
    import jwt as pyjwt
    _JWT_AVAILABLE = True
except ImportError:
    _JWT_AVAILABLE = False
    logger.warning("PyJWT not installed. JWT auth will not work. Run: pip install PyJWT")


# ─────────────────────────────────────────────────────────────────
# GitHub OAuth ヘルパー
# ─────────────────────────────────────────────────────────────────

GITHUB_OAUTH_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_USER_URL = "https://api.github.com/user"

# プランマッピング (将来DB管理に移行可能)
# デフォルトは "free" — 管理者が手動でプランを設定することを想定
_USER_PLAN_MAP: dict[str, str] = {}

# プラン別PRレビュー上限
PLAN_LIMITS: dict[str, int] = {
    "free": 100,
    "pro": 500,
    "team": 2000,
    "enterprise": -1,   # 無制限
}


def build_oauth_url(client_id: str, state: str = "") -> str:
    """GitHub OAuth認可URLを生成する"""
    params = f"client_id={client_id}&scope=read:user"
    if state:
        params += f"&state={state}"
    return f"{GITHUB_OAUTH_URL}?{params}"


async def exchange_code_for_token(
    code: str,
    client_id: str,
    client_secret: str,
) -> str:
    """
    GitHub OAuthコードをアクセストークンに交換する。

    Args:
        code: コールバックで受け取ったcode
        client_id: GitHub OAuth App Client ID
        client_secret: GitHub OAuth App Client Secret

    Returns:
        str: GitHub アクセストークン

    Raises:
        HTTPException: トークン取得失敗時
    """
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            GITHUB_TOKEN_URL,
            headers={"Accept": "application/json"},
            json={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
            },
        )

    if resp.status_code != 200:
        logger.error("GitHub token exchange failed: status=%d body=%s", resp.status_code, resp.text[:200])
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub OAuth token exchange failed",
        )

    data = resp.json()
    token = data.get("access_token")
    if not token:
        error = data.get("error_description", data.get("error", "unknown"))
        logger.error("GitHub token exchange returned no token: %s", error)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"GitHub OAuth error: {error}",
        )

    return token


async def get_github_user(access_token: str) -> dict:
    """
    GitHubアクセストークンでユーザー情報を取得する。

    Returns:
        dict: { login, id, name, avatar_url, ... }
    """
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            GITHUB_USER_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/vnd.github.v3+json",
            },
        )

    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Failed to fetch GitHub user info",
        )

    return resp.json()


# ─────────────────────────────────────────────────────────────────
# JWT 発行・検証
# ─────────────────────────────────────────────────────────────────

JWT_ALGORITHM = "HS256"
JWT_TTL_SECONDS = 60 * 60 * 24  # 24時間


class TokenPayload(BaseModel):
    """JWTペイロードの型定義"""
    github_login: str
    plan: str = "free"
    exp: int


def issue_jwt(github_login: str, jwt_secret: str) -> str:
    """
    ユーザー用JWTを発行する。

    Args:
        github_login: GitHubログイン名
        jwt_secret: 署名用シークレット

    Returns:
        str: 署名済みJWT文字列
    """
    if not _JWT_AVAILABLE:
        raise RuntimeError("PyJWT is not installed")

    plan = _USER_PLAN_MAP.get(github_login, "free")
    payload = {
        "github_login": github_login,
        "plan": plan,
        "exp": int(time.time()) + JWT_TTL_SECONDS,
        "iat": int(time.time()),
    }
    token = pyjwt.encode(payload, jwt_secret, algorithm=JWT_ALGORITHM)
    logger.info("JWT issued | user=%s | plan=%s | ttl=%ds", github_login, plan, JWT_TTL_SECONDS)
    return token


def verify_jwt(token: str, jwt_secret: str) -> TokenPayload:
    """
    JWTを検証してペイロードを返す。

    Raises:
        HTTPException 401: トークンが無効または期限切れ
    """
    if not _JWT_AVAILABLE:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JWT library not available",
        )

    try:
        decoded = pyjwt.decode(token, jwt_secret, algorithms=[JWT_ALGORITHM])
        return TokenPayload(**decoded)
    except pyjwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except pyjwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid token: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        )


# ─────────────────────────────────────────────────────────────────
# FastAPI Dependency
# ─────────────────────────────────────────────────────────────────

async def get_current_user(
    authorization: Optional[str] = Header(default=None),
) -> TokenPayload:
    """
    FastAPI Dependency: Authorizationヘッダーからユーザーを検証する。

    Usage:
        @router.get("/me")
        async def me(user: TokenPayload = Depends(get_current_user)):
            return {"login": user.github_login}
    """
    from src.gateway.config import get_settings
    settings = get_settings()

    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header must be 'Bearer <token>'",
        )

    token = authorization.removeprefix("Bearer ").strip()
    return verify_jwt(token, settings.jwt_secret)


def set_user_plan(github_login: str, plan: str) -> None:
    """ユーザーのプランを設定する（管理用、将来はDB管理に移行）"""
    _USER_PLAN_MAP[github_login] = plan
    logger.info("User plan updated | user=%s | plan=%s", github_login, plan)
