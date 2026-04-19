"""
CodeHawk Tests — Phase 5: Cache (ReviewCache / DiffCache)
"""
from __future__ import annotations

import time

import pytest

from src.perf.cache import (
    DiffCache,
    ReviewCache,
    _MemoryBackend,
    get_diff_cache,
    get_review_cache,
    reset_caches,
)


# ─────────────────────────────────────────────────────────────────
# _MemoryBackend テスト
# ─────────────────────────────────────────────────────────────────

class TestMemoryBackend:
    def test_set_and_get(self):
        backend = _MemoryBackend()
        backend.set("key1", {"value": "test"}, ttl=60)
        result = backend.get("key1")
        assert result == {"value": "test"}

    def test_get_missing_returns_none(self):
        backend = _MemoryBackend()
        assert backend.get("nonexistent") is None

    def test_expired_entry_returns_none(self):
        backend = _MemoryBackend()
        backend.set("key1", "value", ttl=0)  # TTL=0: 即時期限切れ
        time.sleep(0.01)  # 確実に期限切れにする
        assert backend.get("key1") is None

    def test_delete(self):
        backend = _MemoryBackend()
        backend.set("key1", "value", ttl=60)
        backend.delete("key1")
        assert backend.get("key1") is None

    def test_clear(self):
        backend = _MemoryBackend()
        backend.set("k1", "v1", ttl=60)
        backend.set("k2", "v2", ttl=60)
        backend.clear()
        assert backend.get("k1") is None
        assert backend.get("k2") is None

    def test_size_excludes_expired(self):
        backend = _MemoryBackend()
        backend.set("fresh", "v", ttl=60)
        backend.set("expired", "v", ttl=0)
        time.sleep(0.01)
        assert backend.size() == 1


# ─────────────────────────────────────────────────────────────────
# ReviewCache テスト
# ─────────────────────────────────────────────────────────────────

class TestReviewCache:
    @pytest.fixture(autouse=True)
    def fresh_cache(self):
        """各テスト前にキャッシュをリセット"""
        reset_caches()
        yield
        reset_caches()

    def test_cache_miss_returns_none(self):
        cache = ReviewCache()
        result = cache.get("owner/repo", 1, "abc123")
        assert result is None

    def test_cache_set_and_get(self):
        cache = ReviewCache()
        data = {"summary": "テスト", "inline_count": 5}
        cache.set("owner/repo", 42, "sha123", data)
        result = cache.get("owner/repo", 42, "sha123")
        assert result == data

    def test_different_sha_cache_miss(self):
        cache = ReviewCache()
        cache.set("owner/repo", 42, "sha_old", {"summary": "old"})
        result = cache.get("owner/repo", 42, "sha_new")
        assert result is None

    def test_different_pr_cache_miss(self):
        cache = ReviewCache()
        cache.set("owner/repo", 42, "sha123", {"summary": "PR42"})
        result = cache.get("owner/repo", 99, "sha123")
        assert result is None

    def test_empty_sha_returns_none(self):
        """head_sha が空の場合はキャッシュ不可"""
        cache = ReviewCache()
        cache.set("owner/repo", 42, "", {"summary": "test"})  # 保存されない
        result = cache.get("owner/repo", 42, "")
        assert result is None

    def test_invalidate_removes_entry(self):
        cache = ReviewCache()
        cache.set("owner/repo", 42, "sha123", {"summary": "test"})
        cache.invalidate("owner/repo", 42, "sha123")
        result = cache.get("owner/repo", 42, "sha123")
        assert result is None

    def test_clear_removes_all(self):
        cache = ReviewCache()
        cache.set("owner/repo", 1, "sha1", {"data": 1})
        cache.set("owner/repo", 2, "sha2", {"data": 2})
        cache.clear()
        assert cache.get("owner/repo", 1, "sha1") is None
        assert cache.get("owner/repo", 2, "sha2") is None

    def test_singleton_get_review_cache(self):
        """get_review_cache() が同一インスタンスを返すこと"""
        c1 = get_review_cache()
        c2 = get_review_cache()
        assert c1 is c2


# ─────────────────────────────────────────────────────────────────
# DiffCache テスト
# ─────────────────────────────────────────────────────────────────

class TestDiffCache:
    @pytest.fixture(autouse=True)
    def fresh_cache(self):
        reset_caches()
        yield
        reset_caches()

    def test_cache_miss_returns_none(self):
        cache = DiffCache()
        assert cache.get("owner/repo", 1, "sha1") is None

    def test_set_and_get_diff(self):
        cache = DiffCache()
        diff = "diff --git a/src/main.py b/src/main.py\n+print('hello')"
        cache.set("owner/repo", 42, "sha123", diff)
        result = cache.get("owner/repo", 42, "sha123")
        assert result == diff

    def test_empty_diff_not_cached(self):
        """空のdiffはキャッシュしない"""
        cache = DiffCache()
        cache.set("owner/repo", 42, "sha123", "")
        assert cache.get("owner/repo", 42, "sha123") is None

    def test_clear(self):
        cache = DiffCache()
        cache.set("owner/repo", 1, "sha1", "diff1")
        cache.clear()
        assert cache.get("owner/repo", 1, "sha1") is None

    def test_singleton_get_diff_cache(self):
        c1 = get_diff_cache()
        c2 = get_diff_cache()
        assert c1 is c2
