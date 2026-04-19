"""
CodeHawk SaaS — Rate Limiter
Phase 4: レートリミット (per repo / per org / per plan)

過剰なリクエストを防ぎ、GitHub API クォータとコスト管理を行う。
バックエンド: インメモリ (開発用) / Redis (本番用) に切り替え可能な設計。
"""
from __future__ import annotations

import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, Optional

logger = logging.getLogger(__name__)

# プラン別デフォルトレート制限
PLAN_LIMITS: Dict[str, Dict[str, int]] = {
    "free": {
        "reviews_per_day": 10,
        "reviews_per_hour": 3,
        "reviews_per_pr": 5,
    },
    "pro": {
        "reviews_per_day": 100,
        "reviews_per_hour": 20,
        "reviews_per_pr": 20,
    },
    "enterprise": {
        "reviews_per_day": 1000,
        "reviews_per_hour": 200,
        "reviews_per_pr": 100,
    },
}


@dataclass
class RateLimitExceeded(Exception):
    """レートリミット超過例外"""

    resource: str           # "repo" | "org" | "global"
    limit_type: str         # "reviews_per_hour" | "reviews_per_day" etc.
    current: int
    limit: int
    retry_after_seconds: float

    def __str__(self) -> str:
        return (
            f"Rate limit exceeded for {self.resource}: "
            f"{self.limit_type} ({self.current}/{self.limit}). "
            f"Retry after {self.retry_after_seconds:.0f}s"
        )


@dataclass
class _WindowCounter:
    """スライディングウィンドウカウンター"""
    count: int = 0
    window_start: float = field(default_factory=time.time)

    def reset_if_needed(self, window_seconds: float) -> None:
        """ウィンドウが期限切れならリセットする"""
        if time.time() - self.window_start >= window_seconds:
            self.count = 0
            self.window_start = time.time()

    def increment(self) -> int:
        self.count += 1
        return self.count

    def time_until_reset(self, window_seconds: float) -> float:
        """次のリセットまでの秒数を返す"""
        elapsed = time.time() - self.window_start
        return max(0.0, window_seconds - elapsed)


class RateLimiter:
    """
    スライディングウィンドウ方式のレートリミッター。

    リポジトリ単位・組織単位でレートを管理する。
    本番環境では Redis に置き換えることを想定した設計。

    使用例:
        limiter = RateLimiter()
        try:
            limiter.check_and_increment(
                repo_full_name="owner/repo",
                plan="free",
            )
        except RateLimitExceeded as e:
            # 429 Too Many Requests を返す
            response.status_code = 429
    """

    HOUR_SECONDS = 3600
    DAY_SECONDS = 86400

    def __init__(self) -> None:
        # repo -> hourly カウンター
        self._repo_hourly: Dict[str, _WindowCounter] = defaultdict(_WindowCounter)
        # repo -> daily カウンター
        self._repo_daily: Dict[str, _WindowCounter] = defaultdict(_WindowCounter)
        # org -> daily カウンター
        self._org_daily: Dict[str, _WindowCounter] = defaultdict(_WindowCounter)

    def check_and_increment(
        self,
        repo_full_name: str,
        plan: str = "free",
    ) -> Dict[str, int]:
        """
        レートリミットを確認してカウンターをインクリメントする。

        Args:
            repo_full_name: "owner/repo" 形式
            plan: テナントのプラン ("free" | "pro" | "enterprise")

        Returns:
            Dict: 現在のカウント情報 {"hourly": N, "daily": N}

        Raises:
            RateLimitExceeded: レートリミット超過時
        """
        org = repo_full_name.split("/")[0] if "/" in repo_full_name else repo_full_name
        limits = PLAN_LIMITS.get(plan, PLAN_LIMITS["free"])

        # ウィンドウリセット確認
        repo_hourly = self._repo_hourly[repo_full_name]
        repo_daily = self._repo_daily[repo_full_name]
        org_daily = self._org_daily[org]

        repo_hourly.reset_if_needed(self.HOUR_SECONDS)
        repo_daily.reset_if_needed(self.DAY_SECONDS)
        org_daily.reset_if_needed(self.DAY_SECONDS)

        # 時間制限チェック
        if repo_hourly.count >= limits["reviews_per_hour"]:
            retry_after = repo_hourly.time_until_reset(self.HOUR_SECONDS)
            logger.warning(
                "Rate limit exceeded (hourly) | repo=%s | count=%d | limit=%d",
                repo_full_name,
                repo_hourly.count,
                limits["reviews_per_hour"],
            )
            raise RateLimitExceeded(
                resource=repo_full_name,
                limit_type="reviews_per_hour",
                current=repo_hourly.count,
                limit=limits["reviews_per_hour"],
                retry_after_seconds=retry_after,
            )

        # 日次制限チェック
        if repo_daily.count >= limits["reviews_per_day"]:
            retry_after = repo_daily.time_until_reset(self.DAY_SECONDS)
            logger.warning(
                "Rate limit exceeded (daily) | repo=%s | count=%d | limit=%d",
                repo_full_name,
                repo_daily.count,
                limits["reviews_per_day"],
            )
            raise RateLimitExceeded(
                resource=repo_full_name,
                limit_type="reviews_per_day",
                current=repo_daily.count,
                limit=limits["reviews_per_day"],
                retry_after_seconds=retry_after,
            )

        # カウンターインクリメント
        hourly = repo_hourly.increment()
        daily = repo_daily.increment()
        org_daily.increment()

        logger.debug(
            "Rate limit check passed | repo=%s | plan=%s | hourly=%d/%d | daily=%d/%d",
            repo_full_name,
            plan,
            hourly,
            limits["reviews_per_hour"],
            daily,
            limits["reviews_per_day"],
        )

        return {"hourly": hourly, "daily": daily}

    def get_status(self, repo_full_name: str, plan: str = "free") -> Dict[str, int]:
        """
        現在のレートリミット状況を返す。

        Returns:
            Dict: {"hourly_used": N, "hourly_limit": N, "daily_used": N, "daily_limit": N}
        """
        limits = PLAN_LIMITS.get(plan, PLAN_LIMITS["free"])

        repo_hourly = self._repo_hourly[repo_full_name]
        repo_daily = self._repo_daily[repo_full_name]

        repo_hourly.reset_if_needed(self.HOUR_SECONDS)
        repo_daily.reset_if_needed(self.DAY_SECONDS)

        return {
            "hourly_used": repo_hourly.count,
            "hourly_limit": limits["reviews_per_hour"],
            "daily_used": repo_daily.count,
            "daily_limit": limits["reviews_per_day"],
        }

    def reset(self, repo_full_name: Optional[str] = None) -> None:
        """
        カウンターをリセットする（テスト・管理用）。

        Args:
            repo_full_name: 指定した場合そのリポジトリのみリセット
        """
        if repo_full_name is not None:
            self._repo_hourly.pop(repo_full_name, None)
            self._repo_daily.pop(repo_full_name, None)
        else:
            self._repo_hourly.clear()
            self._repo_daily.clear()
            self._org_daily.clear()
        logger.debug("Rate limiter reset | repo=%s", repo_full_name)
