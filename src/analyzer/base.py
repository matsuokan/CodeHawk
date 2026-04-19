"""
CodeHawk Analyzer — Base Tool Provider
Phase 2: Linter/SAST/シークレット検出ツールの抽象基底クラス
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List


@dataclass
class ToolFinding:
    """
    ツール実行で検出された問題を表すデータクラス。

    各ツールプロバイダーはこの形式で結果を統一して返す。
    """

    path: str                  # 対象ファイルパス
    line: int                  # 問題行番号（0の場合はファイル全体）
    col: int = 0               # 列番号（0の場合は不明）
    rule_id: str = ""          # ツール固有のルールID（例: "E501", "B105"）
    message: str = ""          # 問題の説明
    severity: str = "warning"  # "error" | "warning" | "info"
    tool: str = ""             # ツール名（例: "ruff", "bandit"）


@dataclass
class ToolResult:
    """
    ツール実行全体の結果を表すデータクラス。
    """

    tool: str                                       # ツール名
    findings: List[ToolFinding] = field(default_factory=list)
    error: str = ""                                 # 実行エラーメッセージ（あれば）
    exit_code: int = 0                              # ツールの終了コード


class BaseToolProvider(ABC):
    """
    Linter/SASTツールの抽象基底クラス。

    新しいツールを追加する場合はこのクラスを継承し、
    run() メソッドを実装すること。

    コーディング規約 (AGENTS.md):
    - Provider Pattern に準拠
    - run() は常に ToolResult を返す（例外は内部で捕捉してerrorフィールドに格納）
    """

    @property
    @abstractmethod
    def tool_name(self) -> str:
        """ツール名（例: "ruff", "bandit"）"""

    @abstractmethod
    async def run(self, file_paths: List[str], cwd: str = ".") -> ToolResult:
        """
        指定ファイル群に対してツールを実行する。

        Args:
            file_paths: 解析対象ファイルパスのリスト
            cwd: ツール実行時のカレントディレクトリ

        Returns:
            ToolResult: 検出結果（エラー時もToolResultを返す）
        """

    async def is_available(self) -> bool:
        """
        ツールが実行環境に存在するか確認する。
        デフォルト実装は常にTrueを返す（サブクラスでオーバーライド推奨）。
        """
        return True
