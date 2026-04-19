"""
CodeHawk Worker — Chat Pipeline
Phase 3: @codehawk コマンドに対するチャット応答パイプライン

サポートコマンド:
- @codehawk review     : PRの再レビューを実行
- @codehawk explain    : 特定の問題を詳細説明
- @codehawk help       : コマンド一覧を表示
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

import httpx

from src.engine.llm_router import LLMRouter
from src.gateway.config import get_settings

logger = logging.getLogger(__name__)

GITHUB_API_BASE = "https://api.github.com"

# サポートコマンドのヘルプ文字列
HELP_TEXT = """## 🦅 CodeHawk コマンドヘルプ

| コマンド | 説明 |
|---------|------|
| `@codehawk review` | このPRを再レビューします |
| `@codehawk explain <問題のパス:行>` | 特定の問題を詳しく説明します |
| `@codehawk help` | このヘルプを表示します |

---
<sub>🦅 Powered by **CodeHawk** — AI Code Review & Security System</sub>
"""


async def run_chat_pipeline(
    repo_full_name: str,
    pr_number: int,
    command: str,
    args: str = "",
    comment_id: int = 0,
) -> Dict[str, Any]:
    """
    @codehawk コマンドに対するチャット応答パイプライン。

    Args:
        repo_full_name: "owner/repo" 形式
        pr_number: PRナンバー
        command: コマンド名 (review, explain, help)
        args: コマンド引数
        comment_id: 返信元のコメントID

    Returns:
        dict: 実行結果
    """
    settings = get_settings()

    logger.info(
        "Chat pipeline | repo=%s | pr=#%d | command=%s | args=%s",
        repo_full_name,
        pr_number,
        command,
        args,
    )

    handler_map = {
        "review": _handle_review_command,
        "explain": _handle_explain_command,
        "help": _handle_help_command,
    }

    handler = handler_map.get(command.lower())
    if not handler:
        response_body = (
            f"❓ 未知のコマンドです: `@codehawk {command}`\n\n"
            f"`@codehawk help` でコマンド一覧を確認してください。"
        )
        await _post_comment(
            github_pat=settings.github_pat,
            repo_full_name=repo_full_name,
            pr_number=pr_number,
            body=response_body,
        )
        return {"status": "unknown_command", "command": command}

    return await handler(
        settings=settings,
        repo_full_name=repo_full_name,
        pr_number=pr_number,
        args=args,
        comment_id=comment_id,
    )


async def _handle_help_command(
    settings,
    repo_full_name: str,
    pr_number: int,
    args: str = "",
    comment_id: int = 0,
) -> Dict[str, Any]:
    """@codehawk help コマンドハンドラー"""
    await _post_comment(
        github_pat=settings.github_pat,
        repo_full_name=repo_full_name,
        pr_number=pr_number,
        body=HELP_TEXT,
    )
    return {"status": "ok", "command": "help"}


async def _handle_review_command(
    settings,
    repo_full_name: str,
    pr_number: int,
    args: str = "",
    comment_id: int = 0,
) -> Dict[str, Any]:
    """
    @codehawk review コマンドハンドラー。
    PRを再レビューしてCeleryタスクをエンキューする。
    """
    from src.worker.tasks import review_pull_request

    # 受付確認コメントを投稿
    await _post_comment(
        github_pat=settings.github_pat,
        repo_full_name=repo_full_name,
        pr_number=pr_number,
        body="✅ **CodeHawk** — レビューを開始しました。完了後に結果をコメントします。",
    )

    # 再レビュータスクをエンキュー
    task = review_pull_request.delay(
        repo_full_name=repo_full_name,
        pr_number=pr_number,
    )

    logger.info(
        "Re-review enqueued | repo=%s | pr=#%d | task_id=%s",
        repo_full_name,
        pr_number,
        task.id,
    )
    return {"status": "ok", "command": "review", "task_id": task.id}


async def _handle_explain_command(
    settings,
    repo_full_name: str,
    pr_number: int,
    args: str = "",
    comment_id: int = 0,
) -> Dict[str, Any]:
    """
    @codehawk explain <target> コマンドハンドラー。
    LLMを使用して問題の詳細説明を生成する。
    """
    if not args.strip():
        await _post_comment(
            github_pat=settings.github_pat,
            repo_full_name=repo_full_name,
            pr_number=pr_number,
            body=(
                "❓ `explain` コマンドには対象を指定してください。\n\n"
                "例: `@codehawk explain src/auth.py:42`"
            ),
        )
        return {"status": "error", "command": "explain", "reason": "no args"}

    from src.gateway.config import CodeHawkYaml

    repo_config = CodeHawkYaml()  # デフォルト設定
    llm_router = LLMRouter(settings=settings, repo_config=repo_config)
    provider = await llm_router.get_provider()

    prompt = (
        f"以下のコード位置に関する問題について、詳しく説明してください。\n\n"
        f"対象: {args}\n"
        f"リポジトリ: {repo_full_name}\n"
        f"PR: #{pr_number}\n\n"
        f"問題の根本原因、リスク、具体的な修正方法を日本語で説明してください。"
    )
    system = "あなたは CodeHawk — 高精度 AI コードレビューシステムです。"

    try:
        response = await provider.complete(prompt, system=system)
        body = (
            f"## 🦅 CodeHawk — `{args}` の詳細説明\n\n"
            f"{response.content}\n\n"
            f"---\n<sub>Provider: {response.provider}/{response.model}</sub>"
        )
    except Exception as exc:
        logger.warning("explain command failed: %s", exc)
        body = f"❌ 説明の生成中にエラーが発生しました: {exc}"

    await _post_comment(
        github_pat=settings.github_pat,
        repo_full_name=repo_full_name,
        pr_number=pr_number,
        body=body,
    )
    return {"status": "ok", "command": "explain", "target": args}


async def _post_comment(
    github_pat: str,
    repo_full_name: str,
    pr_number: int,
    body: str,
) -> None:
    """GitHub PR にコメントを投稿する"""
    url = f"{GITHUB_API_BASE}/repos/{repo_full_name}/issues/{pr_number}/comments"
    headers = {
        "Authorization": f"token {github_pat}",
        "Accept": "application/vnd.github.v3+json",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(url, headers=headers, json={"body": body})
        resp.raise_for_status()
        logger.info(
            "Comment posted | repo=%s | pr=#%d | comment_id=%s",
            repo_full_name,
            pr_number,
            resp.json().get("id"),
        )
