"""
CodeHawk Perf — Review/Diff Cache
Phase 5: PR review結果・diff文字列のキャッシュ

バックエンド:
  - インメモリ (デフォルト): 開発環境・テスト向け
  - Redis (REDIS_URL設定時): 本番環境向け

キー設計:
  ReviewCache: codehawk:review:{repo}/{pr_number}/{head_sha}
  DiffCache:   codehawk:diff:{repo}/{pr_number}/{head_sha}
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# デフォルトTTL
REVIEW_CACHE_TTL = 3600       # 1時間
DIFF_CACHE_TTL = 600          # 10分
CACHE_KEY_PREFIX = "codehawk"


@dataclass
class _CacheEntry:
    """インメモリキャッシュのエントリ"""
    value: Any
    expires_at: float

    def is_expired(self) -> bool:
        return time.monotonic() >= self.expires_at


class _MemoryBackend:
    """シンプルなインメモリキャッシュバックエンド（TTL付き）"""

    def __init__(self) -> None:
        self._store: Dict[str, _CacheEntry] = {}

    def get(self, key: str) -> Optional[Any]:
        entry = self._store.get(key)
        if entry is None:
            return None
        if entry.is_expired():
            del self._store[key]
            return None
        return entry.value

    def set(self, key: str, value: Any, ttl: int) -> None:
        self._store[key] = _CacheEntry(
            value=value,
            expires_at=time.monotonic() + ttl,
        )

    def delete(self, key: str) -> None:
        self._store.pop(key, None)

    def clear(self) -> None:
        self._store.clear()

    def size(self) -> int:
        # 期限切れエントリを除いたサイズ
        self._evict_expired()
        return len(self._store)

    def _evict_expired(self) -> None:
        expired = [k for k, v in self._store.items() if v.is_expired()]
        for k in expired:
            del self._store[k]


class _RedisBackend:
    """Redis キャッシュバックエンド（本番用）"""

    def __init__(self, redis_url: str) -> None:
        try:
            import redis as redis_lib
            self._client = redis_lib.from_url(redis_url, decode_responses=True)
            self._client.ping()
            logger.info("Redis cache backend connected | url=%s", redis_url)
        except Exception as exc:
            logger.warning(
                "Redis connection failed, falling back to memory cache: %s", exc
            )
            raise

    def get(self, key: str) -> Optional[Any]:
        try:
            raw = self._client.get(key)
            if raw is None:
                return None
            return json.loads(raw)
        except Exception as exc:
            logger.warning("Redis GET failed for key=%s: %s", key, exc)
            return None

    def set(self, key: str, value: Any, ttl: int) -> None:
        try:
            self._client.setex(key, ttl, json.dumps(value))
        except Exception as exc:
            logger.warning("Redis SET failed for key=%s: %s", key, exc)

    def delete(self, key: str) -> None:
        try:
            self._client.delete(key)
        except Exception as exc:
            logger.warning("Redis DELETE failed for key=%s: %s", key, exc)

    def clear(self) -> None:
        """テスト用: codehawk:* キーを全削除"""
        try:
            keys = self._client.keys(f"{CACHE_KEY_PREFIX}:*")
            if keys:
                self._client.delete(*keys)
        except Exception as exc:
            logger.warning("Redis CLEAR failed: %s", exc)


def _make_backend(redis_url: Optional[str] = None):
    """REDIS_URL が設定されている場合は Redis、そうでなければメモリを使う"""
    if redis_url:
        try:
            return _RedisBackend(redis_url)
        except Exception:
            logger.warning("Falling back to in-memory cache backend")
    return _MemoryBackend()


class ReviewCache:
    """
    PR review結果のキャッシュ。

    キー: codehawk:review:{repo_full_name}/{pr_number}/{head_sha}
    同一SHAなら結果を再利用 → LLMトークン消費ゼロ

    使用例:
        cache = ReviewCache()
        cached = await cache.get("owner/repo", 42, "abc123")
        if cached is None:
            result = await review_agent.run(...)
            await cache.set("owner/repo", 42, "abc123", result)
    """

    def __init__(self, redis_url: Optional[str] = None, ttl: int = REVIEW_CACHE_TTL) -> None:
        self._backend = _make_backend(redis_url)
        self._ttl = ttl

    def _key(self, repo_full_name: str, pr_number: int, head_sha: str) -> str:
        return f"{CACHE_KEY_PREFIX}:review:{repo_full_name}/{pr_number}/{head_sha}"

    def get(self, repo_full_name: str, pr_number: int, head_sha: str) -> Optional[Dict]:
        """
        キャッシュからレビュー結果を取得する。

        Returns:
            dict | None: キャッシュヒット時はレビュー結果dict、ミス時はNone
        """
        if not head_sha:
            return None  # head_sha が空の場合はキャッシュ不可

        key = self._key(repo_full_name, pr_number, head_sha)
        result = self._backend.get(key)

        if result is not None:
            logger.info(
                "ReviewCache HIT | repo=%s | pr=#%d | sha=%s",
                repo_full_name, pr_number, head_sha[:8],
            )
        else:
            logger.debug(
                "ReviewCache MISS | repo=%s | pr=#%d | sha=%s",
                repo_full_name, pr_number, head_sha[:8],
            )

        return result

    def set(
        self,
        repo_full_name: str,
        pr_number: int,
        head_sha: str,
        result_dict: Dict,
    ) -> None:
        """
        レビュー結果をキャッシュに保存する。

        Args:
            result_dict: JSONシリアライズ可能な辞書 (ReviewResult.as_dict() 等)
        """
        if not head_sha:
            return

        key = self._key(repo_full_name, pr_number, head_sha)
        self._backend.set(key, result_dict, self._ttl)
        logger.debug(
            "ReviewCache SET | repo=%s | pr=#%d | sha=%s | ttl=%ds",
            repo_full_name, pr_number, head_sha[:8], self._ttl,
        )

    def invalidate(self, repo_full_name: str, pr_number: int, head_sha: str) -> None:
        """指定キャッシュエントリを削除する"""
        key = self._key(repo_full_name, pr_number, head_sha)
        self._backend.delete(key)

    def clear(self) -> None:
        """全キャッシュをクリアする（テスト用）"""
        self._backend.clear()


class DiffCache:
    """
    GitHub PR diff文字列のキャッシュ。TTL: 10分。

    同一PRへの連続アクセス（Webhook重複・@codehawk review連打など）に対応する。

    使用例:
        cache = DiffCache()
        diff = cache.get("owner/repo", 42, "abc123")
        if diff is None:
            diff = await diff_parser.fetch_pr_diff(...)
            cache.set("owner/repo", 42, "abc123", diff)
    """

    def __init__(self, redis_url: Optional[str] = None, ttl: int = DIFF_CACHE_TTL) -> None:
        self._backend = _make_backend(redis_url)
        self._ttl = ttl

    def _key(self, repo_full_name: str, pr_number: int, head_sha: str) -> str:
        return f"{CACHE_KEY_PREFIX}:diff:{repo_full_name}/{pr_number}/{head_sha}"

    def get(self, repo_full_name: str, pr_number: int, head_sha: str) -> Optional[str]:
        """diff文字列を取得する"""
        if not head_sha:
            return None
        key = self._key(repo_full_name, pr_number, head_sha)
        result = self._backend.get(key)
        if result is not None:
            logger.debug(
                "DiffCache HIT | repo=%s | pr=#%d | sha=%s",
                repo_full_name, pr_number, head_sha[:8],
            )
        return result

    def set(self, repo_full_name: str, pr_number: int, head_sha: str, diff: str) -> None:
        """diff文字列をキャッシュする"""
        if not head_sha or not diff:
            return
        key = self._key(repo_full_name, pr_number, head_sha)
        self._backend.set(key, diff, self._ttl)
        logger.debug(
            "DiffCache SET | repo=%s | pr=#%d | sha=%s | diff_len=%d",
            repo_full_name, pr_number, head_sha[:8], len(diff),
        )

    def clear(self) -> None:
        """全キャッシュをクリアする（テスト用）"""
        self._backend.clear()


# モジュールレベルのシングルトン（アプリケーション全体で共有）
# パイプラインからは _get_review_cache() / _get_diff_cache() で取得する
_review_cache_instance: Optional[ReviewCache] = None
_diff_cache_instance: Optional[DiffCache] = None


def get_review_cache(redis_url: Optional[str] = None) -> ReviewCache:
    """ReviewCache のシングルトンを返す"""
    global _review_cache_instance
    if _review_cache_instance is None:
        _review_cache_instance = ReviewCache(redis_url=redis_url)
    return _review_cache_instance


def get_diff_cache(redis_url: Optional[str] = None) -> DiffCache:
    """DiffCache のシングルトンを返す"""
    global _diff_cache_instance
    if _diff_cache_instance is None:
        _diff_cache_instance = DiffCache(redis_url=redis_url)
    return _diff_cache_instance


def reset_caches() -> None:
    """テスト用: シングルトンをリセットする"""
    global _review_cache_instance, _diff_cache_instance
    if _review_cache_instance:
        _review_cache_instance.clear()
    if _diff_cache_instance:
        _diff_cache_instance.clear()
    _review_cache_instance = None
    _diff_cache_instance = None
