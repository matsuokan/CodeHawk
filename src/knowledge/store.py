"""
CodeHawk Knowledge — Review Store
Phase 3: レビュー結果のDB永続化

SQLite (開発環境) / PostgreSQL (本番) 対応の軽量ストア。
依存ライブラリを最小限に抑えるため sqlite3 標準ライブラリを使用する。
将来的に SQLAlchemy / SQLModel に移行可能な設計。
"""
from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)

# デフォルトDBパス（環境変数 CODEHAWK_DB_PATH で上書き可能）
DEFAULT_DB_PATH = Path("./codehawk.db")

# DDL: レビュー結果テーブル
CREATE_REVIEWS_TABLE = """
CREATE TABLE IF NOT EXISTS reviews (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_full_name  TEXT NOT NULL,
    pr_number       INTEGER NOT NULL,
    provider        TEXT NOT NULL,
    model           TEXT NOT NULL,
    summary         TEXT NOT NULL,
    inline_count    INTEGER NOT NULL DEFAULT 0,
    critical_count  INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    metadata        TEXT DEFAULT '{}'
);
"""

# DDL: インラインコメントテーブル
CREATE_COMMENTS_TABLE = """
CREATE TABLE IF NOT EXISTS inline_comments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    review_id   INTEGER NOT NULL REFERENCES reviews(id),
    path        TEXT NOT NULL,
    line        INTEGER NOT NULL,
    severity    TEXT NOT NULL,
    body        TEXT NOT NULL,
    rule_id     TEXT DEFAULT '',
    tool        TEXT DEFAULT 'llm'
);
"""

# DDL: フィードバックテーブル（学習用）
CREATE_FEEDBACK_TABLE = """
CREATE TABLE IF NOT EXISTS feedback (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    review_id   INTEGER NOT NULL REFERENCES reviews(id),
    comment_id  INTEGER REFERENCES inline_comments(id),
    rating      INTEGER NOT NULL CHECK(rating IN (-1, 0, 1)),
    reason      TEXT DEFAULT '',
    created_at  TEXT NOT NULL
);
"""


class ReviewStore:
    """
    レビュー結果のDB永続化クラス。

    SQLite を使用してレビュー結果・インラインコメント・フィードバックを保存する。
    インターフェースは将来のSQL移行を考慮して設計されている。

    使用例:
        store = ReviewStore()
        review_id = store.save_review(
            repo_full_name="owner/repo",
            pr_number=42,
            provider="claude",
            model="claude-sonnet-4-6",
            summary="...",
            inline_comments=[...],
        )
    """

    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self._db_path = db_path
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        """スレッドセーフなDB接続を取得する"""
        conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self) -> None:
        """DBとテーブルを初期化する"""
        with self._get_conn() as conn:
            conn.execute(CREATE_REVIEWS_TABLE)
            conn.execute(CREATE_COMMENTS_TABLE)
            conn.execute(CREATE_FEEDBACK_TABLE)
        logger.info("ReviewStore initialized | db=%s", self._db_path)

    def save_review(
        self,
        repo_full_name: str,
        pr_number: int,
        provider: str,
        model: str,
        summary: str,
        inline_comments: List[dict],
        metadata: Optional[dict] = None,
    ) -> int:
        """
        レビュー結果をDBに保存する。

        Args:
            repo_full_name: "owner/repo" 形式
            pr_number: PRナンバー
            provider: LLMプロバイダー名
            model: 使用モデル名
            summary: PRサマリー
            inline_comments: インラインコメントのリスト (dict形式)
            metadata: 追加メタデータ（任意）

        Returns:
            int: 保存されたレビューのID
        """
        now = datetime.now(timezone.utc).isoformat()
        critical_count = sum(
            1 for c in inline_comments if c.get("severity") == "critical"
        )

        with self._get_conn() as conn:
            cursor = conn.execute(
                """
                INSERT INTO reviews
                    (repo_full_name, pr_number, provider, model, summary,
                     inline_count, critical_count, created_at, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    repo_full_name,
                    pr_number,
                    provider,
                    model,
                    summary,
                    len(inline_comments),
                    critical_count,
                    now,
                    json.dumps(metadata or {}),
                ),
            )
            review_id = cursor.lastrowid

            # インラインコメントを保存
            for comment in inline_comments:
                conn.execute(
                    """
                    INSERT INTO inline_comments
                        (review_id, path, line, severity, body, rule_id, tool)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        review_id,
                        comment.get("path", ""),
                        comment.get("line", 0),
                        comment.get("severity", "info"),
                        comment.get("body", ""),
                        comment.get("rule_id", ""),
                        comment.get("tool", "llm"),
                    ),
                )

        logger.info(
            "Review saved | id=%d | repo=%s | pr=#%d | comments=%d | critical=%d",
            review_id,
            repo_full_name,
            pr_number,
            len(inline_comments),
            critical_count,
        )
        return review_id

    def get_review(self, review_id: int) -> Optional[dict]:
        """IDでレビューを取得する"""
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT * FROM reviews WHERE id = ?", (review_id,)
            ).fetchone()
        return dict(row) if row else None

    def get_reviews_for_repo(
        self, repo_full_name: str, limit: int = 10
    ) -> List[dict]:
        """リポジトリの最新レビューを取得する"""
        with self._get_conn() as conn:
            rows = conn.execute(
                """
                SELECT * FROM reviews
                WHERE repo_full_name = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (repo_full_name, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_comments_for_review(self, review_id: int) -> List[dict]:
        """レビューに紐づくインラインコメントを取得する"""
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM inline_comments WHERE review_id = ?",
                (review_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def save_feedback(
        self,
        review_id: int,
        rating: int,
        reason: str = "",
        comment_id: Optional[int] = None,
    ) -> int:
        """
        フィードバックを保存する。

        Args:
            review_id: 対象レビューのID
            rating: 評価 (-1=NG, 0=中立, 1=良い)
            reason: フィードバック理由
            comment_id: 特定のコメントへのフィードバックの場合

        Returns:
            int: 保存されたフィードバックのID
        """
        if rating not in (-1, 0, 1):
            raise ValueError(f"rating must be -1, 0, or 1, got: {rating}")

        now = datetime.now(timezone.utc).isoformat()
        with self._get_conn() as conn:
            cursor = conn.execute(
                """
                INSERT INTO feedback (review_id, comment_id, rating, reason, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (review_id, comment_id, rating, reason, now),
            )
            feedback_id = cursor.lastrowid

        logger.info(
            "Feedback saved | id=%d | review_id=%d | rating=%d",
            feedback_id,
            review_id,
            rating,
        )
        return feedback_id

    def get_feedback_stats(self, repo_full_name: str) -> dict:
        """
        リポジトリのフィードバック統計を返す。

        Returns:
            dict: {"total": N, "positive": N, "negative": N, "neutral": N}
        """
        with self._get_conn() as conn:
            rows = conn.execute(
                """
                SELECT f.rating, COUNT(*) as cnt
                FROM feedback f
                JOIN reviews r ON f.review_id = r.id
                WHERE r.repo_full_name = ?
                GROUP BY f.rating
                """,
                (repo_full_name,),
            ).fetchall()

        stats = {"total": 0, "positive": 0, "negative": 0, "neutral": 0}
        rating_map = {1: "positive", -1: "negative", 0: "neutral"}
        for row in rows:
            key = rating_map.get(row["rating"], "neutral")
            stats[key] = row["cnt"]
            stats["total"] += row["cnt"]

        return stats
