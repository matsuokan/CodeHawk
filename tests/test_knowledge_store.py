"""
CodeHawk Tests — Knowledge Store (Phase 3)
ReviewStore のDB永続化・フィードバックテスト
"""
from __future__ import annotations

from pathlib import Path

import pytest

from src.knowledge.store import ReviewStore


# ─────────────────────────────────────────────────────────────────
# テスト用フィクスチャ
# ─────────────────────────────────────────────────────────────────

@pytest.fixture
def store(tmp_path):
    """テスト用ReviewStore (インメモリ相当の一時DB)"""
    db_path = tmp_path / "test_codehawk.db"
    return ReviewStore(db_path=db_path)


@pytest.fixture
def sample_inline_comments():
    return [
        {
            "path": "src/auth.py",
            "line": 15,
            "severity": "critical",
            "body": "パスワードがハードコードされています",
            "rule_id": "B105",
            "tool": "bandit",
        },
        {
            "path": "src/auth.py",
            "line": 22,
            "severity": "warning",
            "body": "ログイン試行回数の制限がありません",
            "rule_id": "",
            "tool": "llm",
        },
    ]


# ─────────────────────────────────────────────────────────────────
# ReviewStore.save_review テスト
# ─────────────────────────────────────────────────────────────────

class TestSaveReview:
    """ReviewStore.save_review のテスト"""

    def test_save_review_returns_id(self, store, sample_inline_comments):
        """save_review が正のIDを返すこと"""
        review_id = store.save_review(
            repo_full_name="owner/repo",
            pr_number=42,
            provider="claude",
            model="claude-sonnet-4-6",
            summary="テストサマリー",
            inline_comments=sample_inline_comments,
        )
        assert isinstance(review_id, int)
        assert review_id > 0

    def test_save_review_stores_data(self, store, sample_inline_comments):
        """保存したデータが取得できること"""
        review_id = store.save_review(
            repo_full_name="owner/repo",
            pr_number=42,
            provider="claude",
            model="claude-sonnet-4-6",
            summary="テストサマリー",
            inline_comments=sample_inline_comments,
        )

        review = store.get_review(review_id)
        assert review is not None
        assert review["repo_full_name"] == "owner/repo"
        assert review["pr_number"] == 42
        assert review["provider"] == "claude"
        assert review["inline_count"] == 2
        assert review["critical_count"] == 1

    def test_save_review_stores_inline_comments(self, store, sample_inline_comments):
        """インラインコメントが保存されること"""
        review_id = store.save_review(
            repo_full_name="owner/repo",
            pr_number=1,
            provider="claude",
            model="claude-sonnet-4-6",
            summary="サマリー",
            inline_comments=sample_inline_comments,
        )

        comments = store.get_comments_for_review(review_id)
        assert len(comments) == 2
        assert comments[0]["path"] == "src/auth.py"
        assert comments[0]["severity"] == "critical"

    def test_multiple_reviews_per_repo(self, store):
        """同じリポジトリに複数のレビューを保存できること"""
        for i in range(3):
            store.save_review(
                repo_full_name="owner/repo",
                pr_number=i + 1,
                provider="claude",
                model="claude-sonnet-4-6",
                summary=f"サマリー {i}",
                inline_comments=[],
            )

        reviews = store.get_reviews_for_repo("owner/repo")
        assert len(reviews) == 3

    def test_get_reviews_limit(self, store):
        """get_reviews_for_repo の limit が機能すること"""
        for i in range(5):
            store.save_review(
                repo_full_name="owner/repo",
                pr_number=i + 1,
                provider="claude",
                model="model",
                summary="s",
                inline_comments=[],
            )

        reviews = store.get_reviews_for_repo("owner/repo", limit=2)
        assert len(reviews) == 2

    def test_get_review_nonexistent_returns_none(self, store):
        """存在しないIDでNoneが返ること"""
        result = store.get_review(99999)
        assert result is None

    def test_save_review_empty_inline_comments(self, store):
        """インラインコメントなしでも保存できること"""
        review_id = store.save_review(
            repo_full_name="owner/repo",
            pr_number=1,
            provider="claude",
            model="model",
            summary="問題なし",
            inline_comments=[],
        )
        review = store.get_review(review_id)
        assert review["inline_count"] == 0
        assert review["critical_count"] == 0


# ─────────────────────────────────────────────────────────────────
# ReviewStore.save_feedback テスト
# ─────────────────────────────────────────────────────────────────

class TestSaveFeedback:
    """ReviewStore フィードバック機能のテスト"""

    @pytest.fixture
    def review_id(self, store):
        return store.save_review(
            repo_full_name="owner/repo",
            pr_number=10,
            provider="claude",
            model="model",
            summary="サマリー",
            inline_comments=[],
        )

    def test_save_feedback_positive(self, store, review_id):
        """正のフィードバックが保存されること"""
        feedback_id = store.save_feedback(review_id=review_id, rating=1, reason="良いレビューでした")
        assert feedback_id > 0

    def test_save_feedback_negative(self, store, review_id):
        """負のフィードバックが保存されること"""
        feedback_id = store.save_feedback(review_id=review_id, rating=-1)
        assert feedback_id > 0

    def test_save_feedback_invalid_rating(self, store, review_id):
        """無効なratingでValueErrorが発生すること"""
        with pytest.raises(ValueError, match="rating"):
            store.save_feedback(review_id=review_id, rating=2)

    def test_get_feedback_stats(self, store, review_id):
        """フィードバック統計が正しく集計されること"""
        store.save_feedback(review_id=review_id, rating=1)
        store.save_feedback(review_id=review_id, rating=1)
        store.save_feedback(review_id=review_id, rating=-1)

        stats = store.get_feedback_stats("owner/repo")
        assert stats["total"] == 3
        assert stats["positive"] == 2
        assert stats["negative"] == 1
        assert stats["neutral"] == 0

    def test_feedback_stats_empty(self, store):
        """フィードバックがない場合、ゼロを返すこと"""
        stats = store.get_feedback_stats("no-reviews/empty")
        assert stats["total"] == 0
