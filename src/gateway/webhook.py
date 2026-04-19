"""
CodeHawk Gateway — Webhook Handler
GitHub Webhook受信・HMAC-SHA256署名検証・Celeryタスクエンキュー

Phase 3: issue_comment イベント対応 (@codehawk コマンド)
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from typing import Any, Dict

from fastapi import APIRouter, Header, HTTPException, Request, status

from src.gateway.config import get_settings
from src.worker.tasks import chat_command, review_pull_request

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhook", tags=["webhook"])

# レビュー対象のPRアクション
REVIEWED_ACTIONS = {"opened", "synchronize", "reopened"}

# @codehawk コマンドパターン
# 例: "@codehawk review", "@codehawk explain src/main.py"
CODEHAWK_COMMAND_PATTERN = re.compile(
    r"@codehawk\s+(\w+)(?:\s+(.+))?",
    re.IGNORECASE,
)


def verify_signature(payload: bytes, signature: str, secret: str) -> bool:
    """
    GitHub WebhookのHMAC-SHA256署名を検証する。

    Args:
        payload: 生のリクエストボディ（バイト列）
        signature: X-Hub-Signature-256 ヘッダー値
        secret: Webhook Secret

    Returns:
        署名が有効であればTrue
    """
    if not signature.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(
        key=secret.encode("utf-8"),
        msg=payload,
        digestmod=hashlib.sha256,
    ).hexdigest()
    # タイミング攻撃対策: compare_digest を使用
    return hmac.compare_digest(expected, signature)


@router.post("/github", summary="GitHub Webhook受信エンドポイント")
async def github_webhook(
    request: Request,
    x_github_event: str = Header(default="", alias="X-GitHub-Event"),
    x_hub_signature_256: str = Header(default="", alias="X-Hub-Signature-256"),
) -> Dict[str, Any]:
    """
    GitHub Webhookを受信し、HMAC-SHA256署名検証後にCeleryタスクへエンキューする。

    処理フロー:
    1. リクエストボディ取得
    2. HMAC-SHA256署名検証
    3. イベント・アクションによるフィルタリング
    4. Celeryタスクへのエンキュー
    """
    settings = get_settings()
    raw_body = await request.body()

    # ── 署名検証 ──────────────────────────────────────────────────
    if not verify_signature(raw_body, x_hub_signature_256, settings.github_webhook_secret):
        logger.warning(
            "Invalid webhook signature | event=%s | sig=%s",
            x_github_event,
            x_hub_signature_256[:20] + "..." if len(x_hub_signature_256) > 20 else x_hub_signature_256,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook signature",
        )

    # ── pull_request イベント以外は無視 ───────────────────────────
    if x_github_event != "pull_request":
        logger.debug("Ignoring event: %s", x_github_event)
        return {"status": "ignored", "reason": f"event '{x_github_event}' is not handled"}

    payload: Dict[str, Any] = json.loads(raw_body)
    action: str = payload.get("action", "")

    # ── 対象アクション以外は無視 ──────────────────────────────────
    if action not in REVIEWED_ACTIONS:
        logger.debug("Ignoring PR action: %s", action)
        return {"status": "ignored", "reason": f"action '{action}' is not reviewed"}

    pr = payload["pull_request"]
    repo = payload["repository"]
    pr_number: int = pr["number"]
    repo_full_name: str = repo["full_name"]

    # Draft PRのスキップ（.CodeHawk.yaml の draft_pr: false に対応）
    # NOTE: リポジトリ設定はWorker側でロードするため、ここでは draft フラグのみチェック
    if pr.get("draft", False):
        logger.info("Ignoring draft PR: %s#%d", repo_full_name, pr_number)
        return {"status": "ignored", "reason": "draft PR skipped"}

    logger.info(
        "Enqueueing review task | repo=%s | pr=#%d | action=%s",
        repo_full_name,
        pr_number,
        action,
    )

    # ── Celeryタスクへエンキュー ──────────────────────────────────
    task = review_pull_request.delay(
        repo_full_name=repo_full_name,
        pr_number=pr_number,
    )

    return {
        "status": "queued",
        "task_id": task.id,
        "repo": repo_full_name,
        "pr_number": pr_number,
        "action": action,
    }


@router.post("/github", summary="GitHub Webhook受信エンドポイント")
async def github_webhook_issue_comment(
    request: Request,
    x_github_event: str = Header(default="", alias="X-GitHub-Event"),
    x_hub_signature_256: str = Header(default="", alias="X-Hub-Signature-256"),
) -> Dict[str, Any]:
    """ダミールート（上の github_webhook で全イベントを処理する）"""
    return {"status": "ignored"}


def _handle_issue_comment(
    payload: Dict[str, Any],
    repo_full_name: str,
) -> Dict[str, Any]:
    """
    issue_comment イベントのハンドラー。
    @codehawk コマンドをパースしてレスポンスを返す。
    """
    action = payload.get("action", "")
    if action != "created":
        return {"status": "ignored", "reason": f"comment action '{action}' is not handled"}

    comment_body: str = payload.get("comment", {}).get("body", "")
    issue = payload.get("issue", {})
    pr_number = issue.get("number")
    is_pr = "pull_request" in issue

    if not is_pr or not pr_number:
        return {"status": "ignored", "reason": "not a PR comment"}

    # @codehawk コマンドをパース
    match = CODEHAWK_COMMAND_PATTERN.search(comment_body)
    if not match:
        return {"status": "ignored", "reason": "no @codehawk command found"}

    command = match.group(1).lower()
    args = match.group(2) or ""
    comment_id: int = payload.get("comment", {}).get("id", 0)

    logger.info(
        "@codehawk command received | repo=%s | pr=#%d | command=%s | args=%s",
        repo_full_name,
        pr_number,
        command,
        args,
    )

    # Celeryタスクへエンキュー
    task = chat_command.delay(
        repo_full_name=repo_full_name,
        pr_number=pr_number,
        command=command,
        args=args,
        comment_id=comment_id,
    )

    return {
        "status": "queued",
        "task_id": task.id,
        "command": command,
        "pr_number": pr_number,
    }
