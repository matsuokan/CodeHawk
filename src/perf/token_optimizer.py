"""
CodeHawk Perf — Token Optimizer
Phase 5: diffフィルタリング・コンテキストウィンドウ管理・インクリメンタルdiff

目的:
  - トークン消費削減: 現状15,000 → 目標10,000以下
  - テスト/生成ファイルの変更をプロンプトから除外
  - コンテキストウィンドウ内での優先度付きコンテンツ管理
"""
from __future__ import annotations

import fnmatch
import logging
import re
from typing import List, Optional, Tuple

logger = logging.getLogger(__name__)

# テスト・生成ファイルのパスパターン（プロンプトから除外）
_SKIP_PATTERNS: List[str] = [
    "*/test_*.py",
    "*_test.py",
    "*/tests/*",
    "*.test.ts",
    "*.test.js",
    "*.spec.ts",
    "*.spec.js",
    "*/node_modules/*",
    "*/__pycache__/*",
    "*.pyc",
    "*/migrations/*",
    "*/.git/*",
    "*/dist/*",
    "*/build/*",
    "*/*.lock",
    "*/package-lock.json",
    "*/yarn.lock",
    "*.min.js",
    "*.min.css",
    "*/vendor/*",
]

# コンテキスト行のみの変更（実質的な差分なし）を除外する閾値
# 追加/削除行の割合がこれ以下は除外対象
_MEANINGFUL_CHANGE_THRESHOLD = 0.1

# 平均的なトークン/文字比率（英語: ≈4文字/トークン）
_CHARS_PER_TOKEN = 4


def filter_diff_for_prompt(
    diff: str,
    max_lines: int = 300,
    skip_patterns: Optional[List[str]] = None,
) -> Tuple[str, int, int]:
    """
    プロンプト用にdiffをフィルタリング・圧縮する。

    フィルタリング内容:
    1. テスト・生成ファイルの変更ブロックを除外
    2. コメント行のみの変更を除外
    3. max_lines を超える場合はファイル別にトリミング

    Args:
        diff: 元のdiff文字列 (unified diff形式)
        max_lines: 最大行数 (デフォルト300)
        skip_patterns: 除外ファイルパターン (Noneのとき組み込みパターンを使用)

    Returns:
        Tuple[str, int, int]: (フィルタリング後diff, 元の行数, フィルタリング後行数)
    """
    if not diff.strip():
        return diff, 0, 0

    patterns = skip_patterns if skip_patterns is not None else _SKIP_PATTERNS
    original_lines = diff.count("\n")

    # ファイル別のブロックに分割 (diff --git a/... b/... で始まる)
    file_blocks = re.split(r"(?=^diff --git )", diff, flags=re.MULTILINE)
    filtered_blocks: List[str] = []
    total_filtered_lines = 0

    for block in file_blocks:
        if not block.strip():
            continue

        # ファイルパスを抽出
        file_path = _extract_file_path(block)

        # スキップパターンにマッチするファイルは除外
        if file_path and _should_skip_file(file_path, patterns):
            logger.debug("Token optimizer: skipping file %s", file_path)
            continue

        # コメント行のみの変更を除外
        block = _remove_comment_only_hunks(block)
        if not block.strip():
            continue

        block_lines = block.count("\n")

        # max_lines を超えるブロックはトリミング
        if total_filtered_lines + block_lines > max_lines:
            remaining = max_lines - total_filtered_lines
            if remaining <= 20:
                # 残り行が少なすぎる場合はそのファイルはスキップ
                logger.debug(
                    "Token optimizer: skipping %s (no remaining line budget)", file_path
                )
                continue
            block = _trim_block(block, remaining)
            block_lines = block.count("\n")

        filtered_blocks.append(block)
        total_filtered_lines += block_lines

        if total_filtered_lines >= max_lines:
            logger.debug("Token optimizer: reached max_lines=%d, stopping", max_lines)
            break

    filtered_diff = "".join(filtered_blocks)

    if original_lines != total_filtered_lines:
        logger.info(
            "Token optimizer: diff filtered %d → %d lines (%.0f%% reduction)",
            original_lines,
            total_filtered_lines,
            (1 - total_filtered_lines / max(original_lines, 1)) * 100,
        )

    return filtered_diff, original_lines, total_filtered_lines


def build_context_aware_prompt(
    diff: str,
    findings_text: str = "",
    issues_text: str = "",
    graph_text: str = "",
    max_tokens: int = 6000,
) -> str:
    """
    コンテキストウィンドウを考慮してプロンプトコンポーネントを組み立てる。

    優先度 (高→低): diff > findings > issues > graph
    max_tokens を超えない範囲で各コンポーネントを収める。

    Args:
        diff: フィルタリング済みdiff文字列
        findings_text: Linter/SAST検出結果の文字列
        issues_text: 関連Issueの文字列
        graph_text: AST/コード構造の文字列
        max_tokens: 最大トークン数 (デフォルト6000)

    Returns:
        str: 組み立てられたコンテキスト文字列
    """
    max_chars = max_tokens * _CHARS_PER_TOKEN
    parts: List[str] = []
    used_chars = 0

    components = [
        ("## 変更差分\n```diff\n", diff, "\n```\n"),
        ("## 静的解析結果\n", findings_text, "\n"),
        ("## 関連Issue\n", issues_text, "\n"),
        ("## コード構造\n", graph_text, "\n"),
    ]

    for header, content, footer in components:
        if not content or not content.strip():
            continue

        section = f"{header}{content}{footer}"
        section_chars = len(section)

        if used_chars + section_chars > max_chars:
            # 収まる分だけ切り詰める
            remaining = max_chars - used_chars - len(header) - len(footer) - 50
            if remaining < 100:
                logger.debug(
                    "Token optimizer: skipping component (only %d chars remaining)", remaining
                )
                continue
            truncated_content = content[:remaining] + "\n... (省略)"
            section = f"{header}{truncated_content}{footer}"
            parts.append(section)
            used_chars += len(section)
            logger.info(
                "Token optimizer: truncated component to fit %d token budget", max_tokens
            )
            break

        parts.append(section)
        used_chars += section_chars

    result = "\n".join(parts)
    logger.debug(
        "Token optimizer: context assembled | chars=%d | estimated_tokens=%d",
        len(result),
        len(result) // _CHARS_PER_TOKEN,
    )
    return result


def compute_incremental_diff(new_diff: str, previous_diff: str) -> str:
    """
    前回レビュー以降の差分のみを抽出する（インクリメンタルレビュー用）。

    同一ファイルブロックを比較し、前回と異なる部分のみを返す。
    PRに追加コミットがあった場合、変更のないファイルはスキップする。

    Args:
        new_diff: 最新のdiff全体
        previous_diff: 前回レビュー時のdiff全体

    Returns:
        str: 前回から変更されたファイルのdiffのみ
    """
    if not previous_diff:
        return new_diff

    # ファイルブロックに分割
    new_blocks: dict[str, str] = _split_by_file(new_diff)
    prev_blocks: dict[str, str] = _split_by_file(previous_diff)

    incremental_blocks: List[str] = []
    new_files: List[str] = []
    changed_files: List[str] = []

    for file_path, block in new_blocks.items():
        if file_path not in prev_blocks:
            # 新規ファイル
            incremental_blocks.append(block)
            new_files.append(file_path)
        elif block != prev_blocks[file_path]:
            # 変更あり
            incremental_blocks.append(block)
            changed_files.append(file_path)
        # else: 変更なし → スキップ

    if new_files or changed_files:
        logger.info(
            "Incremental diff | new_files=%d | changed_files=%d | skipped=%d",
            len(new_files),
            len(changed_files),
            len(new_blocks) - len(new_files) - len(changed_files),
        )

    return "".join(incremental_blocks)


def estimate_tokens(text: str) -> int:
    """テキストのおおよそのトークン数を推定する (簡易計算)"""
    return len(text) // _CHARS_PER_TOKEN


# ─────────────────────────────────────────────────────────────────
# 内部ヘルパー関数
# ─────────────────────────────────────────────────────────────────

def _extract_file_path(block: str) -> Optional[str]:
    """diff ブロックから b/ 側のファイルパスを抽出する"""
    match = re.search(r"^diff --git a/.+ b/(.+)$", block, re.MULTILINE)
    if match:
        return match.group(1).strip()
    # +++ b/path 形式のフォールバック
    match = re.search(r"^\+\+\+ b/(.+)$", block, re.MULTILINE)
    if match:
        return match.group(1).strip()
    return None


def _should_skip_file(file_path: str, patterns: Optional[List[str]]) -> bool:
    """ファイルパスがスキップパターンにマッチするか確認する"""
    if patterns is None:
        patterns = _SKIP_PATTERNS
    for pattern in patterns:
        if fnmatch.fnmatch(file_path, pattern):
            return True
        # パスの末尾部分でも一致確認
        if fnmatch.fnmatch("/" + file_path, pattern):
            return True
    return False


def _remove_comment_only_hunks(block: str) -> str:
    """コメント行のみの変更（実質的な差分なし）のhunkを除外する"""
    lines = block.split("\n")
    result_lines: List[str] = []
    current_hunk: List[str] = []
    in_hunk = False

    for line in lines:
        if line.startswith("@@"):
            # 前のhunkを処理
            if current_hunk and not _is_comment_only_hunk(current_hunk):
                result_lines.extend(current_hunk)
            current_hunk = [line]
            in_hunk = True
        elif in_hunk:
            current_hunk.append(line)
        else:
            result_lines.append(line)

    # 最後のhunkを処理
    if current_hunk and not _is_comment_only_hunk(current_hunk):
        result_lines.extend(current_hunk)

    return "\n".join(result_lines)


def _is_comment_only_hunk(hunk_lines: List[str]) -> bool:
    """hunkが変更内容をコメント行のみに持つか確認する"""
    added_or_removed = [l for l in hunk_lines if l.startswith("+") or l.startswith("-")]
    if not added_or_removed:
        return False

    comment_patterns = [
        re.compile(r"^[+-]\s*#"),          # Python コメント
        re.compile(r"^[+-]\s*//"),         # JS/TS コメント
        re.compile(r"^[+-]\s*/\*"),        # C系ブロックコメント開始
        re.compile(r"^[+-]\s*\*"),         # C系ブロックコメント継続
        re.compile(r"^[+-]\s*$"),          # 空行のみ
    ]

    non_comment = [
        l for l in added_or_removed
        if not any(p.match(l) for p in comment_patterns)
    ]
    return len(non_comment) == 0


def _trim_block(block: str, max_lines: int) -> str:
    """ブロックを指定行数に切り詰める"""
    lines = block.split("\n")
    if len(lines) <= max_lines:
        return block
    trimmed = lines[:max_lines]
    trimmed.append("... (残りの差分は省略されました)")
    return "\n".join(trimmed)


def _split_by_file(diff: str) -> dict[str, str]:
    """unified diff をファイルパス → ブロック の dict に分割する"""
    blocks: dict[str, str] = {}
    file_blocks = re.split(r"(?=^diff --git )", diff, flags=re.MULTILINE)
    for block in file_blocks:
        if not block.strip():
            continue
        file_path = _extract_file_path(block)
        if file_path:
            blocks[file_path] = block
    return blocks
