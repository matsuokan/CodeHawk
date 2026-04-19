"""
CodeHawk Engine — LLM Provider 抽象基底クラス (Provider Pattern)

FROZEN: このファイルの変更はAGENTS.mdの設計レビューが必要。
全プロバイダーがこのインターフェースに依存しているため、互換性を破壊する変更は禁止。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class LLMResponse:
    """LLMの完了レスポンスを表すデータクラス"""

    content: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


class BaseLLMProvider(ABC):
    """
    全LLMプロバイダーの抽象インターフェース。

    新しいプロバイダーを追加する場合:
    1. このクラスを継承して `src/engine/providers/` 以下に配置する
    2. `provider_name` と `model_name` プロパティを実装する
    3. `complete()` メソッドを実装する
    4. `LLMRouter` に新しいプロバイダーの生成ロジックを追加する
    """

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """プロバイダー識別子（例: "claude", "ollama", "gemini"）"""
        ...

    @property
    @abstractmethod
    def model_name(self) -> str:
        """使用中のモデル名（例: "claude-sonnet-4-6"）"""
        ...

    @abstractmethod
    async def complete(self, prompt: str, system: str = "") -> LLMResponse:
        """
        プロンプトをLLMに送信してレスポンスを受け取る。

        Args:
            prompt: ユーザーメッセージ
            system: システムプロンプト（任意）

        Returns:
            LLMResponse: コンテンツとトークン使用量を含むレスポンス

        Raises:
            Exception: API エラー、レート制限、タイムアウト等
        """
        ...

    async def health_check(self) -> bool:
        """
        プロバイダーが利用可能かどうかを確認する。
        デフォルト実装: True を返す（軽量な設定確認のみ）。
        実際のAPI疎通確認が必要な場合はオーバーライドすること。
        """
        return True
