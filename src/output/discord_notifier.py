"""
CodeHawk Output — Discord Notifier
Phase 3: GitHub PRレビュー結果をDiscord Webhookに通知する

.CodeHawk.yaml の notifications.discord 設定に基づいて動作する。
on_critical: true の場合のみ critical severity のコメントがある場合に通知する。
"""
from __future__ import annotations

import logging
from typing import List, Optional

import httpx

from src.engine.review_agent import InlineComment, ReviewResult

logger = logging.getLogger(__name__)

# Discord Webhook のペイロードサイズ上限 (2000文字)
DISCORD_MAX_CONTENT_CHARS = 2000

# Discord Embed フィールドの上限
DISCORD_MAX_EMBED_FIELDS = 25

# Critical コメントの最大表示件数
MAX_CRITICAL_DISPLAY = 5


class DiscordNotifier:
    """
    Discord Webhook にレビュー結果を通知するプロバイダー。

    通知フォーマット:
    - Embed形式（タイトル・色・フィールド）を使用
    - Critical問題がある場合のみ通知（on_critical: true の場合）
    - Criticalコメントの一覧を最大5件表示

    使用例:
        notifier = DiscordNotifier(webhook_url="https://discord.com/api/webhooks/...")
        await notifier.notify(
            repo_full_name="owner/repo",
            pr_number=42,
            pr_url="https://github.com/owner/repo/pull/42",
            review_result=result,
            on_critical_only=True,
        )
    """

    def __init__(self, webhook_url: str) -> None:
        self._webhook_url = webhook_url

    async def notify(
        self,
        repo_full_name: str,
        pr_number: int,
        pr_url: str,
        review_result: ReviewResult,
        on_critical_only: bool = True,
    ) -> bool:
        """
        Discord Webhook にレビュー結果を送信する。

        Args:
            repo_full_name: "owner/repo" 形式
            pr_number: PRナンバー
            pr_url: GitHub PR URL
            review_result: AIレビュー結果
            on_critical_only: Trueの場合、critical問題がある時のみ通知

        Returns:
            bool: 送信成功した場合 True
        """
        critical_comments = [
            c for c in review_result.inline_comments
            if c.severity == "critical"
        ]

        # on_critical_only の場合、Critical コメントがなければスキップ
        if on_critical_only and not critical_comments:
            logger.info(
                "Discord notification skipped (no critical comments) | repo=%s | pr=#%d",
                repo_full_name,
                pr_number,
            )
            return False

        payload = self._build_payload(
            repo_full_name=repo_full_name,
            pr_number=pr_number,
            pr_url=pr_url,
            review_result=review_result,
            critical_comments=critical_comments,
        )

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(self._webhook_url, json=payload)
                resp.raise_for_status()

            logger.info(
                "Discord notification sent | repo=%s | pr=#%d | critical=%d",
                repo_full_name,
                pr_number,
                len(critical_comments),
            )
            return True

        except httpx.HTTPStatusError as exc:
            logger.warning(
                "Discord notification failed | status=%d | repo=%s | pr=#%d",
                exc.response.status_code,
                repo_full_name,
                pr_number,
            )
            return False
        except Exception as exc:
            logger.warning(
                "Discord notification error | repo=%s | pr=#%d | error=%s",
                repo_full_name,
                pr_number,
                exc,
            )
            return False

    def _build_payload(
        self,
        repo_full_name: str,
        pr_number: int,
        pr_url: str,
        review_result: ReviewResult,
        critical_comments: List[InlineComment],
    ) -> dict:
        """Discord Webhook ペイロード (Embed形式) を構築する"""
        # Critical数に応じてEmbed色を変える (赤=critical, 橙=warning, 緑=clean)
        if critical_comments:
            color = 0xFF0000  # 赤
            title = f"🚨 CodeHawk: Critical問題検出 — {repo_full_name}#{pr_number}"
        else:
            color = 0x00AA00  # 緑
            title = f"✅ CodeHawk: レビュー完了 — {repo_full_name}#{pr_number}"

        # フィールド: Critical コメント一覧
        fields = []
        for comment in critical_comments[:MAX_CRITICAL_DISPLAY]:
            fields.append({
                "name": f"🚨 `{comment.path}` L{comment.line}",
                "value": comment.body[:256],  # Discord フィールド値上限
                "inline": False,
            })

        if len(critical_comments) > MAX_CRITICAL_DISPLAY:
            fields.append({
                "name": "...",
                "value": f"他 {len(critical_comments) - MAX_CRITICAL_DISPLAY} 件",
                "inline": False,
            })

        # 統計フィールド
        fields.append({
            "name": "📊 統計",
            "value": (
                f"合計: {len(review_result.inline_comments)}件 | "
                f"Critical: {len(critical_comments)}件 | "
                f"Provider: {review_result.provider_used}/{review_result.model_used}"
            ),
            "inline": False,
        })

        return {
            "embeds": [
                {
                    "title": title,
                    "url": pr_url,
                    "color": color,
                    "fields": fields[:DISCORD_MAX_EMBED_FIELDS],
                    "footer": {
                        "text": "🦅 CodeHawk — AI Code Review & Security System"
                    },
                }
            ]
        }
