"""
CodeHawk SaaS — GitHub App Authentication
Phase 4: GitHub App JWT認証・Installation Token管理

GitHub App として動作するための認証レイヤー。
- App Private Key から JWT を生成
- Installation ID から Installation Access Token を取得・キャッシュ
- Personal Access Token (PAT) との互換レイヤー
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Dict, Optional

import httpx

logger = logging.getLogger(__name__)

GITHUB_API_BASE = "https://api.github.com"

# JWT の有効期限（GitHub は最大10分）
JWT_EXPIRY_SECONDS = 600

# Installation Token のキャッシュTTL（GitHub は最大1時間、安全のため55分）
TOKEN_CACHE_TTL_SECONDS = 55 * 60


@dataclass
class InstallationToken:
    """GitHub App Installation Access Token"""

    token: str
    expires_at: float  # UNIX timestamp
    installation_id: int

    def is_expired(self) -> bool:
        """トークンが期限切れかどうか確認する"""
        return time.time() >= self.expires_at - 60  # 1分前にexpired扱い


class GitHubAppAuth:
    """
    GitHub App JWT認証・Installation Token管理クラス。

    使用例:
        auth = GitHubAppAuth(app_id="123456", private_key_pem="-----BEGIN RSA PRIVATE KEY-----...")
        token = await auth.get_installation_token(installation_id=789)
        # token を使ってGitHub API呼び出し
        headers = {"Authorization": f"token {token}"}

    NOTE: cryptography ライブラリが必要。
    Phase 4 本番デプロイ時に pyproject.toml に追加すること。
    """

    def __init__(
        self,
        app_id: str,
        private_key_pem: str,
    ) -> None:
        """
        Args:
            app_id: GitHub App の App ID
            private_key_pem: GitHub App の Private Key (PEM形式)
        """
        self._app_id = app_id
        self._private_key_pem = private_key_pem
        self._token_cache: Dict[int, InstallationToken] = {}

    def _generate_jwt(self) -> str:
        """
        GitHub App JWT を生成する。

        GitHub App の Private Key で RS256署名した JWT を生成する。
        cryptography ライブラリが利用可能な場合のみ動作する。
        """
        try:
            import jwt as pyjwt
        except ImportError:
            raise ImportError(
                "PyJWT (jwt) ライブラリが必要です。"
                "pip install PyJWT cryptography を実行してください。"
            )

        now = int(time.time())
        payload = {
            "iat": now - 60,  # issued at (60秒前: クロックスキュー対策)
            "exp": now + JWT_EXPIRY_SECONDS,
            "iss": self._app_id,
        }

        token = pyjwt.encode(
            payload,
            self._private_key_pem,
            algorithm="RS256",
        )
        return token

    async def get_installation_token(self, installation_id: int) -> str:
        """
        Installation Access Token を取得する（キャッシュ付き）。

        Args:
            installation_id: GitHub App Installation ID

        Returns:
            str: Installation Access Token

        Raises:
            httpx.HTTPStatusError: GitHub API エラー
        """
        # キャッシュ確認
        cached = self._token_cache.get(installation_id)
        if cached and not cached.is_expired():
            logger.debug(
                "Using cached installation token | installation_id=%d",
                installation_id,
            )
            return cached.token

        # 新規トークン取得
        logger.info("Fetching new installation token | installation_id=%d", installation_id)
        jwt_token = self._generate_jwt()
        url = f"{GITHUB_API_BASE}/app/installations/{installation_id}/access_tokens"

        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                url,
                headers={
                    "Authorization": f"Bearer {jwt_token}",
                    "Accept": "application/vnd.github.v3+json",
                },
            )
            resp.raise_for_status()
            data = resp.json()

        token = data["token"]
        expires_at = time.time() + TOKEN_CACHE_TTL_SECONDS

        # キャッシュ保存
        self._token_cache[installation_id] = InstallationToken(
            token=token,
            expires_at=expires_at,
            installation_id=installation_id,
        )

        logger.info(
            "Installation token obtained and cached | installation_id=%d",
            installation_id,
        )
        return token

    def clear_cache(self, installation_id: Optional[int] = None) -> None:
        """
        トークンキャッシュをクリアする。

        Args:
            installation_id: 指定した場合、そのInstallationのみクリア
        """
        if installation_id is not None:
            self._token_cache.pop(installation_id, None)
        else:
            self._token_cache.clear()
        logger.debug("Token cache cleared | installation_id=%s", installation_id)
