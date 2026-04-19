"""
CodeHawk SaaS — Tenant Manager
Phase 4: マルチテナント設定管理

各テナント（リポジトリオーナー/組織）の設定と認証情報を管理する。
- テナントごとの GitHub App Installation ID 管理
- テナントごとの設定オーバーライド
- テナントのアクティブ/非アクティブ管理
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)


@dataclass
class TenantConfig:
    """
    テナント（リポジトリオーナー/組織）の設定。

    テナントは GitHub の Organization または個人ユーザーに対応する。
    """

    tenant_id: str                  # テナント識別子 (例: "mdl-systems")
    installation_id: int            # GitHub App Installation ID
    plan: str = "free"              # プラン ("free" | "pro" | "enterprise")
    is_active: bool = True          # テナントのアクティブ状態
    allowed_repos: List[str] = field(default_factory=list)  # 許可リポジトリ (空=全て許可)
    max_reviews_per_day: int = 50   # 1日あたりの最大レビュー数
    custom_settings: Dict = field(default_factory=dict)     # カスタム設定


class TenantManager:
    """
    マルチテナント設定管理クラス。

    Phase 4 では SQLite/Redis をバックエンドとして使用する。
    現在はインメモリ実装（本番環境では永続化ストアに置き換える）。

    使用例:
        manager = TenantManager()
        manager.register_tenant(TenantConfig(
            tenant_id="my-org",
            installation_id=12345,
            plan="pro",
        ))
        tenant = manager.get_tenant("my-org")
    """

    def __init__(self) -> None:
        # インメモリテナントストア（本番時はDB/Redisに移行）
        self._tenants: Dict[str, TenantConfig] = {}

    def register_tenant(self, tenant: TenantConfig) -> None:
        """
        テナントを登録/更新する。

        Args:
            tenant: 登録するテナント設定
        """
        self._tenants[tenant.tenant_id] = tenant
        logger.info(
            "Tenant registered | tenant_id=%s | plan=%s | installation_id=%d",
            tenant.tenant_id,
            tenant.plan,
            tenant.installation_id,
        )

    def get_tenant(self, tenant_id: str) -> Optional[TenantConfig]:
        """
        テナント設定を取得する。

        Args:
            tenant_id: テナント識別子

        Returns:
            TenantConfig | None: テナント設定（未登録の場合None）
        """
        return self._tenants.get(tenant_id)

    def get_tenant_for_repo(self, repo_full_name: str) -> Optional[TenantConfig]:
        """
        リポジトリ名からテナント設定を取得する。

        "owner/repo" 形式から owner 部分でテナントを検索する。

        Args:
            repo_full_name: "owner/repo" 形式

        Returns:
            TenantConfig | None: テナント設定
        """
        owner = repo_full_name.split("/")[0] if "/" in repo_full_name else repo_full_name
        tenant = self._tenants.get(owner)

        if tenant is None:
            logger.debug("No tenant found for repo: %s", repo_full_name)
            return None

        # 許可リポジトリチェック
        if tenant.allowed_repos and repo_full_name not in tenant.allowed_repos:
            logger.warning(
                "Repo not in allowed list | repo=%s | tenant=%s | allowed=%s",
                repo_full_name,
                tenant.tenant_id,
                tenant.allowed_repos,
            )
            return None

        return tenant

    def is_repo_allowed(self, repo_full_name: str) -> bool:
        """
        リポジトリがアクティブなテナントに属しているか確認する。

        Args:
            repo_full_name: "owner/repo" 形式

        Returns:
            bool: 許可されている場合True
        """
        tenant = self.get_tenant_for_repo(repo_full_name)
        if tenant is None:
            return False
        return tenant.is_active

    def deactivate_tenant(self, tenant_id: str) -> bool:
        """
        テナントを非アクティブにする。

        Args:
            tenant_id: テナント識別子

        Returns:
            bool: 成功した場合True
        """
        tenant = self._tenants.get(tenant_id)
        if tenant is None:
            logger.warning("Cannot deactivate: tenant not found | tenant_id=%s", tenant_id)
            return False

        tenant.is_active = False
        logger.info("Tenant deactivated | tenant_id=%s", tenant_id)
        return True

    def list_tenants(self, active_only: bool = False) -> List[TenantConfig]:
        """
        登録済みテナント一覧を返す。

        Args:
            active_only: Trueの場合アクティブなテナントのみ

        Returns:
            List[TenantConfig]: テナント設定のリスト
        """
        tenants = list(self._tenants.values())
        if active_only:
            tenants = [t for t in tenants if t.is_active]
        return tenants
