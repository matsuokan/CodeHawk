"""
CodeHawk Tests — Rate Limiter (Phase 4)
RateLimiter のスライディングウィンドウ・プラン別制限テスト
"""
from __future__ import annotations

import time

import pytest

from src.saas.rate_limiter import (
    PLAN_LIMITS,
    RateLimitExceeded,
    RateLimiter,
)


# ─────────────────────────────────────────────────────────────────
# RateLimiter テスト
# ─────────────────────────────────────────────────────────────────

class TestRateLimiter:
    """RateLimiter の動作テスト"""

    @pytest.fixture
    def limiter(self):
        return RateLimiter()

    def test_first_request_passes(self, limiter):
        """最初のリクエストは通過すること"""
        result = limiter.check_and_increment("owner/repo", plan="free")
        assert result["hourly"] == 1
        assert result["daily"] == 1

    def test_within_limit_passes(self, limiter):
        """制限内のリクエストは全て通過すること"""
        free_hourly = PLAN_LIMITS["free"]["reviews_per_hour"]
        for i in range(free_hourly):
            result = limiter.check_and_increment("owner/repo", plan="free")
        assert result["hourly"] == free_hourly

    def test_exceeds_hourly_limit(self, limiter):
        """時間制限を超えた場合、RateLimitExceeded が発生すること"""
        free_hourly = PLAN_LIMITS["free"]["reviews_per_hour"]

        # 制限ぴったりまで通す
        for _ in range(free_hourly):
            limiter.check_and_increment("owner/repo", plan="free")

        # 1つ超えると例外
        with pytest.raises(RateLimitExceeded) as exc_info:
            limiter.check_and_increment("owner/repo", plan="free")

        exc = exc_info.value
        assert exc.limit_type == "reviews_per_hour"
        assert exc.current == free_hourly
        assert exc.retry_after_seconds >= 0

    def test_different_repos_separate_counters(self, limiter):
        """異なるリポジトリは別々のカウンターを持つこと"""
        limiter.check_and_increment("owner/repo1", plan="free")
        limiter.check_and_increment("owner/repo1", plan="free")

        # repo2 は独立したカウンター
        result = limiter.check_and_increment("owner/repo2", plan="free")
        assert result["hourly"] == 1  # repo2 は1回目

    def test_pro_plan_higher_limit(self, limiter):
        """proプランは freeプランより高い制限を持つこと"""
        free_limit = PLAN_LIMITS["free"]["reviews_per_hour"]
        pro_limit = PLAN_LIMITS["pro"]["reviews_per_hour"]
        assert pro_limit > free_limit

    def test_pro_plan_allows_more_requests(self, limiter):
        """proプランは freeプランより多くのリクエストを通過させること"""
        free_hourly = PLAN_LIMITS["free"]["reviews_per_hour"]

        # free の上限+1 まで pro で通す
        for i in range(free_hourly + 1):
            result = limiter.check_and_increment("owner/repo", plan="pro")
        assert result["hourly"] == free_hourly + 1

    def test_reset_clears_counter(self, limiter):
        """reset() でカウンターがクリアされること"""
        for _ in range(3):
            limiter.check_and_increment("owner/repo", plan="free")

        limiter.reset("owner/repo")

        result = limiter.check_and_increment("owner/repo", plan="free")
        assert result["hourly"] == 1

    def test_reset_all_clears_everything(self, limiter):
        """reset() (引数なし) で全カウンターがクリアされること"""
        limiter.check_and_increment("owner/repo1", plan="free")
        limiter.check_and_increment("owner/repo2", plan="free")

        limiter.reset()

        result1 = limiter.check_and_increment("owner/repo1", plan="free")
        result2 = limiter.check_and_increment("owner/repo2", plan="free")
        assert result1["hourly"] == 1
        assert result2["hourly"] == 1

    def test_get_status_returns_current_counts(self, limiter):
        """get_status() が現在のカウンターを返すこと"""
        limiter.check_and_increment("owner/repo", plan="free")
        limiter.check_and_increment("owner/repo", plan="free")

        status = limiter.get_status("owner/repo", plan="free")
        assert status["hourly_used"] == 2
        assert status["hourly_limit"] == PLAN_LIMITS["free"]["reviews_per_hour"]
        assert status["daily_used"] == 2

    def test_rate_limit_exceeded_str(self, limiter):
        """RateLimitExceeded の文字列表現が含まれていること"""
        exc = RateLimitExceeded(
            resource="owner/repo",
            limit_type="reviews_per_hour",
            current=3,
            limit=3,
            retry_after_seconds=1800,
        )
        assert "owner/repo" in str(exc)
        assert "reviews_per_hour" in str(exc)

    def test_enterprise_plan_highest_limit(self, limiter):
        """enterpriseプランは最も高い制限を持つこと"""
        assert (
            PLAN_LIMITS["enterprise"]["reviews_per_day"]
            > PLAN_LIMITS["pro"]["reviews_per_day"]
            > PLAN_LIMITS["free"]["reviews_per_day"]
        )


# ─────────────────────────────────────────────────────────────────
# TenantManager テスト
# ─────────────────────────────────────────────────────────────────

class TestTenantManager:
    """TenantManager のテスト"""

    @pytest.fixture
    def manager(self):
        from src.saas.tenant_manager import TenantConfig, TenantManager
        m = TenantManager()
        m.register_tenant(TenantConfig(
            tenant_id="mdl-systems",
            installation_id=12345,
            plan="pro",
        ))
        return m

    def test_get_tenant_returns_config(self, manager):
        """登録済みテナントを取得できること"""
        from src.saas.tenant_manager import TenantConfig
        tenant = manager.get_tenant("mdl-systems")
        assert tenant is not None
        assert tenant.plan == "pro"
        assert tenant.installation_id == 12345

    def test_get_tenant_unknown_returns_none(self, manager):
        """未登録テナントでNoneを返すこと"""
        assert manager.get_tenant("unknown-org") is None

    def test_get_tenant_for_repo(self, manager):
        """'owner/repo' 形式でテナントを取得できること"""
        tenant = manager.get_tenant_for_repo("mdl-systems/CodeHawk")
        assert tenant is not None

    def test_is_repo_allowed_active_tenant(self, manager):
        """アクティブなテナントのリポジトリは許可されること"""
        assert manager.is_repo_allowed("mdl-systems/any-repo") is True

    def test_is_repo_allowed_unknown_org(self, manager):
        """未登録の組織のリポジトリは拒否されること"""
        assert manager.is_repo_allowed("unknown-org/repo") is False

    def test_deactivate_tenant(self, manager):
        """テナントを非アクティブにできること"""
        manager.deactivate_tenant("mdl-systems")
        assert manager.is_repo_allowed("mdl-systems/any-repo") is False

    def test_list_tenants(self, manager):
        """テナント一覧を取得できること"""
        tenants = manager.list_tenants()
        assert len(tenants) == 1

    def test_list_active_tenants_only(self, manager):
        """active_only=True でアクティブなテナントのみ取得されること"""
        from src.saas.tenant_manager import TenantConfig
        manager.register_tenant(TenantConfig(
            tenant_id="inactive-org",
            installation_id=99999,
            plan="free",
            is_active=False,
        ))

        active = manager.list_tenants(active_only=True)
        assert all(t.is_active for t in active)
        assert len(active) == 1

    def test_allowed_repos_filter(self, manager):
        """allowed_repos が設定されている場合、指定リポジトリのみ許可されること"""
        from src.saas.tenant_manager import TenantConfig
        manager.register_tenant(TenantConfig(
            tenant_id="restricted-org",
            installation_id=11111,
            plan="free",
            allowed_repos=["restricted-org/allowed-repo"],
        ))

        assert manager.is_repo_allowed("restricted-org/allowed-repo") is True
        assert manager.is_repo_allowed("restricted-org/other-repo") is False
