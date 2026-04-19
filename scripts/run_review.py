#!/usr/bin/env python3
"""
CodeHawk — PR Review Runner Script
Phase 5: コマンドラインからPRレビューを直接実行するスクリプト

Usage:
    python scripts/run_review.py --owner ORG --repo REPO --pr 42 [--dry-run]

環境変数:
    ANTHROPIC_API_KEY   必須: Claude API キー
    GITHUB_TOKEN        必須: GitHub Personal Access Token
    GITHUB_WEBHOOK_SECRET  任意: Webhook Secret (スクリプト実行では不要)
    CODEHAWK_DRY_RUN    環境変数で dry_run を指定可能 (true/false)

例:
    # DRY RUNモード (GitHub投稿しない)
    ANTHROPIC_API_KEY=sk-ant-... GITHUB_TOKEN=ghp_... \\
        python scripts/run_review.py --owner matsuokan --repo CodeHawk --pr 1 --dry-run

    # 本番モード (実際にPRにコメントを投稿)
    ANTHROPIC_API_KEY=sk-ant-... GITHUB_TOKEN=ghp_... \\
        python scripts/run_review.py --owner matsuokan --repo CodeHawk --pr 1
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

# プロジェクトルートをsys.pathに追加
sys.path.insert(0, str(Path(__file__).parent.parent))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger("run_review")

LOGS_DIR = Path(__file__).parent.parent / "logs"


def _check_env() -> None:
    """必要な環境変数が設定されているか確認する"""
    missing = []
    for var in ["ANTHROPIC_API_KEY", "GITHUB_TOKEN"]:
        if not os.environ.get(var):
            missing.append(var)

    if missing:
        logger.error("必要な環境変数が設定されていません: %s", ", ".join(missing))
        logger.error("例: export ANTHROPIC_API_KEY=sk-ant-... GITHUB_TOKEN=ghp_...")
        sys.exit(1)

    # GITHUB_TOKEN を GITHUB_PAT としても利用可能にする
    if not os.environ.get("GITHUB_PAT"):
        os.environ["GITHUB_PAT"] = os.environ["GITHUB_TOKEN"]

    # Webhook Secret のデフォルト値 (スクリプト実行では不要)
    if not os.environ.get("GITHUB_WEBHOOK_SECRET"):
        os.environ["GITHUB_WEBHOOK_SECRET"] = "script-mode-placeholder"


async def run_review(
    repo_full_name: str,
    pr_number: int,
    dry_run: bool,
) -> dict:
    """レビューパイプラインを直接実行する"""
    from src.worker._review_pipeline import run_review_pipeline

    logger.info("🦅 CodeHawk Review Starting")
    logger.info("  Repo    : %s", repo_full_name)
    logger.info("  PR      : #%d", pr_number)
    logger.info("  Dry Run : %s", dry_run)
    logger.info("  Provider: %s", os.environ.get("LLM_PROVIDER", "claude"))
    logger.info("")

    result = await run_review_pipeline(
        repo_full_name=repo_full_name,
        pr_number=pr_number,
        dry_run=dry_run,
    )
    return result


def _save_result(result: dict, pr_number: int) -> Path:
    """結果をJSONファイルに保存する"""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    out_path = LOGS_DIR / f"review_{pr_number}_{ts}.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    return out_path


def _print_result(result: dict) -> None:
    """レビュー結果を人間が読みやすい形式で出力する"""
    print("\n" + "=" * 60)
    print("🦅 CodeHawk Review Result")
    print("=" * 60)
    print(f"Repo      : {result.get('repo', 'N/A')}")
    print(f"PR        : #{result.get('pr_number', 'N/A')}")
    print(f"Provider  : {result.get('provider', 'N/A')} / {result.get('model', 'N/A')}")
    print(f"Dry Run   : {result.get('dry_run', False)}")
    print(f"Cache Hit : {result.get('cache_hit', False)}")
    print(f"Comments  : {result.get('inline_count', 0)} inline")
    if not result.get("dry_run"):
        print(f"Posted    : {result.get('comment_count', 0)} comments")

    # メトリクス
    metrics = result.get("metrics", {})
    if metrics:
        print("\n📊 Performance Metrics:")
        print(f"  Total time   : {metrics.get('total_ms', 0)}ms")
        print(f"  Config       : {metrics.get('config_ms', 0)}ms")
        print(f"  PR fetch     : {metrics.get('pr_fetch_ms', 0)}ms")
        print(f"  Pass 1       : {metrics.get('pass1_ms', 0)}ms")
        print(f"  Pass 2       : {metrics.get('pass2_ms', 0)}ms")
        print(f"  Pass 3       : {metrics.get('pass3_ms', 0)}ms")
        print(f"  Input tokens : {metrics.get('input_tokens', 0)}")
        print(f"  Output tokens: {metrics.get('output_tokens', 0)}")
        orig = metrics.get("diff_lines_original", 0)
        filt = metrics.get("diff_lines_filtered", 0)
        if orig:
            reduction = (1 - filt / orig) * 100 if orig else 0
            print(f"  Diff lines   : {orig} → {filt} ({reduction:.0f}% reduction)")

    # サマリー
    summary = result.get("summary", "")
    if summary:
        print("\n📝 Review Summary:")
        print("-" * 40)
        # 最初の500文字だけ表示
        preview = summary[:500]
        if len(summary) > 500:
            preview += f"\n... (全{len(summary)}文字)"
        print(preview)

    print("=" * 60)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="CodeHawk PR Review Runner",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--owner", required=True, help="GitHubオーナー (org or user)")
    parser.add_argument("--repo", required=True, help="リポジトリ名")
    parser.add_argument("--pr", type=int, required=True, help="PRナンバー")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=os.environ.get("CODEHAWK_DRY_RUN", "false").lower() == "true",
        help="GitHub投稿をスキップしてstdoutに出力のみ (default: CODEHAWK_DRY_RUN env)",
    )
    parser.add_argument(
        "--output",
        help="結果をJSONで保存するファイルパス (省略時は logs/review_{pr}_{ts}.json)",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="ファイル保存をスキップする",
    )
    args = parser.parse_args()

    # 環境変数チェック
    _check_env()

    repo_full_name = f"{args.owner}/{args.repo}"

    try:
        result = asyncio.run(
            run_review(
                repo_full_name=repo_full_name,
                pr_number=args.pr,
                dry_run=args.dry_run,
            )
        )
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
        sys.exit(130)
    except Exception as exc:
        logger.exception("Review failed: %s", exc)
        sys.exit(1)

    # 結果表示
    _print_result(result)

    # 結果保存
    if not args.no_save:
        out_path = args.output or None
        if out_path is None:
            saved = _save_result(result, args.pr)
        else:
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(result, f, ensure_ascii=False, indent=2)
            saved = Path(out_path)
        print(f"\n💾 Result saved: {saved}")

    # 終了コード: Critical問題があれば1を返す
    metrics = result.get("metrics", {})
    inline_comments = result.get("inline_count", 0)
    if inline_comments > 0:
        sys.exit(0)  # レビューコメントがあっても正常終了


if __name__ == "__main__":
    main()
