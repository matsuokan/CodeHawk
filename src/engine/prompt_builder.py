"""
CodeHawk Engine — Prompt Builder
Jinja2テンプレートを使用したプロンプト構築・パスフィルタリング
"""
from __future__ import annotations

import fnmatch
import logging
from pathlib import Path
from typing import List, Optional

from jinja2 import Environment, FileSystemLoader, select_autoescape

from src.collector.diff_parser import PRContext
from src.collector.issue_linker import IssueContext
from src.gateway.config import CodeHawkYaml

logger = logging.getLogger(__name__)

# prompts/ ディレクトリのパス（リポジトリルートからの相対パスを解決）
PROMPTS_DIR = Path(__file__).parent.parent.parent / "prompts"


def _matches_glob(path: str, pattern: str) -> bool:
    """
    ファイルパスがグロブパターンにマッチするか判定する。
    ** glob をサポートし、Pythonバージョンに依存しない実装。

    サポートパターン例:
    - "**/*.md"       → README.md, docs/ARCH.md にマッチ
    - "**/tests/**"   → tests/foo.py, a/tests/b.py にマッチ
    - "src/api/**"    → src/api/foo.py, src/api/v1/bar.py にマッチ
    - "**/*.rs"       → main.rs, src/lib.rs にマッチ
    """
    # ダイレクトマッチ（** なしのパターン）
    if fnmatch.fnmatch(path, pattern):
        return True

    if "**" not in pattern:
        return False

    # ** を含む場合: パターンをサブパスからマッチ倏試み
    # "**/*.md" → ファイル名部分のチェック
    path_parts = path.split("/")
    # 各サブパスからマッチを試みる（記号なしパターンに展開）
    clean = pattern.replace("**/", "").replace("/**", "/*").replace("**", "*")
    for i in range(len(path_parts)):
        subpath = "/".join(path_parts[i:])
        if fnmatch.fnmatch(subpath, clean):
            return True
        # ファイル名のみでチェック
        if fnmatch.fnmatch(path_parts[-1], clean):
            return True

    return False


class PromptBuilder:
    """
    Jinja2テンプレートを使用してLLMプロンプトを構築する。

    テンプレートファイル:
    - prompts/summary.j2    : Pass 1 (PRサマリー生成)
    - prompts/line_review.j2: Pass 2 (インラインコメント生成)
    """

    def __init__(self, repo_config: CodeHawkYaml) -> None:
        self._config = repo_config
        self._env = Environment(
            loader=FileSystemLoader(str(PROMPTS_DIR)),
            autoescape=select_autoescape([]),
            trim_blocks=True,
            lstrip_blocks=True,
            keep_trailing_newline=True,
        )

    def build_summary_prompt(
        self,
        pr_context: PRContext,
        referenced_issues: List[IssueContext],
    ) -> tuple[str, str]:
        """
        Pass 1 (Summary) のプロンプトを構築する。

        Returns:
            tuple[str, str]: (system_prompt, user_prompt)
        """
        template = self._env.get_template("summary.j2")
        user_prompt = template.render(
            pr=pr_context,
            issues=referenced_issues,
            config=self._config,
            language=self._config.language,
        )
        system_prompt = self._build_system_prompt()
        return system_prompt, user_prompt

    def build_line_review_prompt(
        self,
        pr_context: PRContext,
        referenced_issues: List[IssueContext],
        path_instruction: Optional[str] = None,
    ) -> tuple[str, str]:
        """
        Pass 2 (Line Review) のプロンプトを構築する。

        Returns:
            tuple[str, str]: (system_prompt, user_prompt)
        """
        template = self._env.get_template("line_review.j2")
        user_prompt = template.render(
            pr=pr_context,
            issues=referenced_issues,
            config=self._config,
            language=self._config.language,
            path_instruction=path_instruction,
        )
        system_prompt = self._build_system_prompt()
        return system_prompt, user_prompt

    def build_analyzer_review_prompt(
        self,
        pr_context: PRContext,
        tool_findings: List,
    ) -> tuple[str, str]:
        """
        Pass 3 (Analyzer Integration) のプロンプトを構築する。

        Args:
            pr_context: PR diff・メタ情報
            tool_findings: Linter/SAST/シークレット検出の検出結果リスト

        Returns:
            tuple[str, str]: (system_prompt, user_prompt)
        """
        template = self._env.get_template("analyzer_review.j2")
        user_prompt = template.render(
            pr=pr_context,
            tool_findings=tool_findings,
            config=self._config,
            language=self._config.language,
        )
        system_prompt = self._build_system_prompt()
        logger.debug(
            "Pass 3 prompt built | findings=%d | prompt_len=%d",
            len(tool_findings),
            len(user_prompt),
        )
        return system_prompt, user_prompt

    def _build_system_prompt(self) -> str:
        """言語設定に基づいてシステムプロンプトを生成する"""
        if self._config.language == "ja":
            lang_instruction = (
                "レビューコメントは日本語で記述してください。"
                "ただし、関数名・変数名・クラス名・エラーメッセージ・コードスニペット等の"
                "技術用語は英語のまま保持し、バッククォートで囲んでください。"
            )
        else:
            lang_instruction = "Write all review comments in English."

        return (
            "あなたは CodeHawk — 高精度AIコードレビューシステムです。\n"
            "以下の観点でコードを分析し、具体的で実行可能なフィードバックを提供してください:\n"
            "- バグ・ロジックエラー（最優先）\n"
            "- セキュリティ脆弱性（インジェクション、認証、データ保護等）\n"
            "- パフォーマンス問題（N+1クエリ、不要なループ、メモリリーク等）\n"
            "- 設計・アーキテクチャ上の問題\n"
            "- コードの可読性・保守性\n"
            f"\n{lang_instruction}\n"
            "推測ではなく、diffの証拠に基づいたコメントのみを提供してください。"
        )

    def get_path_instruction(self, file_path: str) -> Optional[str]:
        """
        ファイルパスに対応するカスタム指示を返す。
        最初に一致した path_instruction を返す。
        """
        for pi in self._config.reviews.path_instructions:
            if _matches_glob(file_path, pi.path):
                logger.debug(
                    "Path instruction matched | path=%s | pattern=%s",
                    file_path,
                    pi.path,
                )
                return pi.instructions
        return None

    def should_skip_file(self, file_path: str) -> bool:
        """
        path_filters の設定に基づいてファイルをスキップすべきか判定する。

        ルール:
        - "!pattern" で始まる場合: マッチしたファイルをスキップ（除外）
        - "pattern" の場合: マッチしたファイルのみを含める（未実装のため将来拡張）

        Returns:
            True: スキップすべき / False: レビュー対象
        """
        for pattern in self._config.reviews.path_filters:
            if pattern.startswith("!"):
                clean_pattern = pattern[1:]
                if _matches_glob(file_path, clean_pattern):
                    logger.debug("Skipping file (path_filter match) | path=%s | pattern=%s",
                                 file_path, pattern)
                    return True
        return False
