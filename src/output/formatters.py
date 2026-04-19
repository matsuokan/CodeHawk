"""
CodeHawk Output — Formatters
LLMレスポンス → GitHub PRコメントのMarkdownフォーマット変換
"""
from __future__ import annotations

from src.collector.diff_parser import PRContext
from src.engine.review_agent import InlineComment, ReviewResult

# 重大度別の絵文字マッピング
SEVERITY_EMOJI: dict[str, str] = {
    "critical": "🚨",
    "warning": "⚠️",
    "info": "ℹ️",
    "suggestion": "💡",
}

SEVERITY_LABEL: dict[str, str] = {
    "critical": "**[Critical]**",
    "warning": "**[Warning]**",
    "info": "[Info]",
    "suggestion": "**[Suggestion]**",
}


def format_pr_summary(review_result: ReviewResult, pr_context: PRContext) -> str:
    """
    GitHub PRのサマリーコメントを生成する。
    CodeRabbit準拠のフォーマット（折りたたみセクション付き）。

    Args:
        review_result: AIレビュー結果
        pr_context: PRコンテキスト

    Returns:
        GitHub Markdownフォーマットのコメント文字列
    """
    lines = [
        "<!-- codehawk-review -->",
        "## 🦅 CodeHawk レビュー",
        "",
        f"> **モデル**: `{review_result.provider_used}/{review_result.model_used}`  ",
        f"> **対象**: [{pr_context.repo_full_name}#{pr_context.pr_number}]({pr_context.pr_url})  ",
        f"> **変更ファイル**: {len(pr_context.changed_files)}件  ",
        f"> **差分**: +{sum(f.added_lines for f in pr_context.changed_files)} / "
        f"-{sum(f.removed_lines for f in pr_context.changed_files)}",
        "",
        "---",
        "",
    ]

    # メインサマリー本文（LLMが生成）
    lines.append(review_result.summary)

    # クリティカル問題のサマリーセクション（インラインコメントから抽出）
    critical_comments = [
        c for c in review_result.inline_comments if c.severity == "critical"
    ]
    if critical_comments:
        lines += [
            "",
            "---",
            f"### 🚨 クリティカル問題 ({len(critical_comments)}件)",
            "",
        ]
        for comment in critical_comments:
            lines.append(f"- **`{comment.path}` L{comment.line}**: {comment.body}")

    # フッター
    lines += [
        "",
        "---",
        "<sub>🦅 Powered by **[CodeHawk](https://github.com/mdl-systems/CodeHawk)** "
        "— AI Code Review & Security System</sub>",
    ]

    return "\n".join(lines)


def format_inline_comment(comment: InlineComment) -> str:
    """
    インラインコメントの本文をフォーマットする。

    Args:
        comment: インラインコメントデータ

    Returns:
        GitHub Markdownフォーマットのコメント文字列
    """
    emoji = SEVERITY_EMOJI.get(comment.severity, "ℹ️")
    label = SEVERITY_LABEL.get(comment.severity, "[Info]")
    return f"{emoji} **[CodeHawk]** {label}\n\n{comment.body}"
