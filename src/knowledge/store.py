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
    tenant_id       TEXT NOT NULL DEFAULT '',
    provider        TEXT NOT NULL,
    model           TEXT NOT NULL,
    summary         TEXT NOT NULL,
    inline_count    INTEGER NOT NULL DEFAULT 0,
    critical_count  INTEGER NOT NULL DEFAULT 0,
    input_tokens    INTEGER NOT NULL DEFAULT 0,
    output_tokens   INTEGER NOT NULL DEFAULT 0,
    duration_ms     INTEGER NOT NULL DEFAULT 0,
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

# DDL: リポジトリ管理テーブル (Phase 6)
CREATE_REPOSITORIES_TABLE = """
CREATE TABLE IF NOT EXISTS repositories (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id           TEXT NOT NULL,
    owner               TEXT NOT NULL,
    name                TEXT NOT NULL,
    full_name           TEXT NOT NULL,
    primary_language    TEXT DEFAULT NULL,
    enabled             INTEGER NOT NULL DEFAULT 1,
    created_at          TEXT NOT NULL,
    UNIQUE(tenant_id, full_name)
);
"""

# DDL: 学習ルールテーブル (Phase 6b)
CREATE_LEARNINGS_TABLE = """
CREATE TABLE IF NOT EXISTS learnings (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id     TEXT NOT NULL,
    rule_text     TEXT NOT NULL,
    language      TEXT NOT NULL DEFAULT 'all',
    context       TEXT DEFAULT '',
    usage_count   INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL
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
        """DBとテーブルを初期化する（マイグレーション対応）"""
        with self._get_conn() as conn:
            conn.execute(CREATE_REVIEWS_TABLE)
            conn.execute(CREATE_COMMENTS_TABLE)
            conn.execute(CREATE_FEEDBACK_TABLE)
            conn.execute(CREATE_REPOSITORIES_TABLE)
            conn.execute(CREATE_LEARNINGS_TABLE)
            # 追加カラムのマイグレーション（既存DBに対する後方互换ALTER）
            for col, col_type, default in [
                ("tenant_id", "TEXT", "''"),
                ("input_tokens", "INTEGER", "0"),
                ("output_tokens", "INTEGER", "0"),
                ("duration_ms", "INTEGER", "0"),
            ]:
                try:
                    conn.execute(
                        f"ALTER TABLE reviews ADD COLUMN {col} {col_type} NOT NULL DEFAULT {default}"
                    )
                    logger.info("Migration: added column reviews.%s", col)
                except Exception:
                    pass  # 既に存在する場合はスキップ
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
        tenant_id: str = "",
        input_tokens: int = 0,
        output_tokens: int = 0,
        duration_ms: int = 0,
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
                    (repo_full_name, pr_number, tenant_id, provider, model, summary,
                     inline_count, critical_count, input_tokens, output_tokens,
                     duration_ms, created_at, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    repo_full_name,
                    pr_number,
                    tenant_id,
                    provider,
                    model,
                    summary,
                    len(inline_comments),
                    critical_count,
                    input_tokens,
                    output_tokens,
                    duration_ms,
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

    # ─────────────────────────────────────────────────────────────
    # Phase 6: ダッシュボードAPI用クエリメソッド
    # ─────────────────────────────────────────────────────────────

    def get_stats(self, tenant_id: str) -> dict:
        """
        テナントのレビュー統計を返す。

        Returns:
            dict: StatsResponse 相当の集計データ
        """
        with self._get_conn() as conn:
            # 全件集計
            row = conn.execute(
                """
                SELECT
                    COUNT(*)                   as total_prs,
                    COALESCE(SUM(inline_count), 0)   as total_comments,
                    COALESCE(SUM(critical_count), 0) as total_critical,
                    COALESCE(SUM(input_tokens), 0)   as total_input_tokens,
                    COALESCE(SUM(output_tokens), 0)  as total_output_tokens
                FROM reviews
                WHERE tenant_id = ?
                """,
                (tenant_id,),
            ).fetchone()

            # 今月の件数
            import datetime as dt
            this_month = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")
            month_row = conn.execute(
                """
                SELECT COUNT(*) as cnt
                FROM reviews
                WHERE tenant_id = ? AND created_at LIKE ?
                """,
                (tenant_id, f"{this_month}%"),
            ).fetchone()

        return {
            "total_prs_reviewed": row["total_prs"] or 0,
            "total_comments": row["total_comments"] or 0,
            "total_security_findings": row["total_critical"] or 0,
            "total_input_tokens": row["total_input_tokens"] or 0,
            "total_output_tokens": row["total_output_tokens"] or 0,
            "this_month_prs": month_row["cnt"] or 0,
        }

    def get_reviews_paginated(
        self,
        tenant_id: str,
        page: int = 1,
        per_page: int = 20,
        risk_filter: Optional[str] = None,
        repo_filter: Optional[str] = None,
    ) -> tuple[List[dict], int]:
        """
        テナントのレビュー一覧をページネーションで返す。

        Returns:
            Tuple[List[dict], int]: (レビューリスト, 総件数)
        """
        offset = (page - 1) * per_page
        conditions = ["tenant_id = ?"]
        params: list = [tenant_id]

        if risk_filter:
            # critical_count > 0 → high/critical 扱い
            if risk_filter in ("high", "critical"):
                conditions.append("critical_count > 0")
            elif risk_filter == "medium":
                conditions.append("critical_count = 0 AND inline_count > 3")
            elif risk_filter == "low":
                conditions.append("critical_count = 0 AND inline_count <= 3")

        if repo_filter:
            conditions.append("repo_full_name LIKE ?")
            params.append(f"%{repo_filter}%")

        where = " AND ".join(conditions)

        with self._get_conn() as conn:
            total_row = conn.execute(
                f"SELECT COUNT(*) as cnt FROM reviews WHERE {where}", params
            ).fetchone()
            total = total_row["cnt"] or 0

            rows = conn.execute(
                f"""
                SELECT * FROM reviews
                WHERE {where}
                ORDER BY created_at DESC
                LIMIT ? OFFSET ?
                """,
                params + [per_page, offset],
            ).fetchall()

        return [dict(r) for r in rows], total

    def get_usage_this_month(self, tenant_id: str) -> dict:
        """今月の使用量を返す"""
        import datetime as dt
        this_month = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")
        with self._get_conn() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) as prs_reviewed,
                    COALESCE(SUM(input_tokens), 0) as input_tokens,
                    COALESCE(SUM(output_tokens), 0) as output_tokens
                FROM reviews
                WHERE tenant_id = ? AND created_at LIKE ?
                """,
                (tenant_id, f"{this_month}%"),
            ).fetchone()
        return {
            "year_month": this_month,
            "prs_reviewed": row["prs_reviewed"] or 0,
            "input_tokens": row["input_tokens"] or 0,
            "output_tokens": row["output_tokens"] or 0,
        }

    # ─────────────────────────────────────────────────────────────
    # Phase 6: リポジトリ管理
    # ─────────────────────────────────────────────────────────────

    def list_repositories(self, tenant_id: str) -> List[dict]:
        """テナントのリポジトリ一覧を返す"""
        with self._get_conn() as conn:
            rows = conn.execute(
                """
                SELECT r.*,
                       (SELECT COUNT(*) FROM reviews rv
                        WHERE rv.tenant_id = r.tenant_id
                          AND rv.repo_full_name = r.full_name) as review_count,
                       (SELECT MAX(rv.created_at) FROM reviews rv
                        WHERE rv.tenant_id = r.tenant_id
                          AND rv.repo_full_name = r.full_name) as last_reviewed_at
                FROM repositories r
                WHERE r.tenant_id = ?
                ORDER BY r.full_name ASC
                """,
                (tenant_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def add_repository(
        self,
        tenant_id: str,
        owner: str,
        name: str,
        primary_language: Optional[str] = None,
    ) -> int:
        """リポジトリを追加する（既存の場合はUPSERT）"""
        now = datetime.now(timezone.utc).isoformat()
        full_name = f"{owner}/{name}"
        with self._get_conn() as conn:
            cursor = conn.execute(
                """
                INSERT INTO repositories (tenant_id, owner, name, full_name, primary_language, enabled, created_at)
                VALUES (?, ?, ?, ?, ?, 1, ?)
                ON CONFLICT(tenant_id, full_name) DO NOTHING
                """,
                (tenant_id, owner, name, full_name, primary_language, now),
            )
        logger.info("Repository added | tenant=%s | repo=%s", tenant_id, full_name)
        return cursor.lastrowid or 0

    def toggle_repository(self, repo_id: int, tenant_id: str) -> Optional[dict]:
        """リポジトリの有効/無効を切り替える"""
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT * FROM repositories WHERE id = ? AND tenant_id = ?",
                (repo_id, tenant_id),
            ).fetchone()
            if row is None:
                return None
            new_enabled = 0 if row["enabled"] else 1
            conn.execute(
                "UPDATE repositories SET enabled = ? WHERE id = ?",
                (new_enabled, repo_id),
            )
            updated = conn.execute(
                "SELECT * FROM repositories WHERE id = ?", (repo_id,)
            ).fetchone()
        return dict(updated)

    # ─────────────────────────────────────────────────────────────
    # 学習ルール (Learnings) — Phase 6b
    # ─────────────────────────────────────────────────────────────

    def list_learnings(
        self, tenant_id: str, language: Optional[str] = None
    ) -> List[dict]:
        """テナントの学習ルール一覧を取得する"""
        with self._get_conn() as conn:
            if language and language != "all":
                rows = conn.execute(
                    """SELECT * FROM learnings
                       WHERE tenant_id = ? AND (language = ? OR language = 'all')
                       ORDER BY created_at DESC""",
                    (tenant_id, language),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT * FROM learnings
                       WHERE tenant_id = ?
                       ORDER BY created_at DESC""",
                    (tenant_id,),
                ).fetchall()
        return [dict(r) for r in rows]

    def add_learning(
        self,
        tenant_id: str,
        rule_text: str,
        language: str = "all",
        context: str = "",
    ) -> int:
        """学習ルールを追加する"""
        now = datetime.now(timezone.utc).isoformat()
        with self._get_conn() as conn:
            cursor = conn.execute(
                """INSERT INTO learnings
                   (tenant_id, rule_text, language, context, usage_count, created_at)
                   VALUES (?, ?, ?, ?, 0, ?)""",
                (tenant_id, rule_text, language, context, now),
            )
        learning_id = cursor.lastrowid or 0
        logger.info(
            "Learning added | tenant=%s | id=%s | lang=%s",
            tenant_id, learning_id, language,
        )
        return learning_id

    def delete_learning(self, learning_id: int, tenant_id: str) -> bool:
        """学習ルールを削除する。成功=True, 存在しない=False"""
        with self._get_conn() as conn:
            cursor = conn.execute(
                "DELETE FROM learnings WHERE id = ? AND tenant_id = ?",
                (learning_id, tenant_id),
            )
        deleted = cursor.rowcount > 0
        if deleted:
            logger.info("Learning deleted | tenant=%s | id=%s", tenant_id, learning_id)
        return deleted
