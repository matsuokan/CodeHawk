"""
CodeHawk Engine — Claude API Provider
Anthropic SDK を使用した Claude APIプロバイダー実装
"""
from __future__ import annotations

import logging

import anthropic

from src.engine.providers.base import BaseLLMProvider, LLMResponse

logger = logging.getLogger(__name__)

# Claude APIの最大出力トークン数
# claude-sonnet-4-6 は最大8192トークン出力可能
MAX_TOKENS = 8192


class ClaudeProvider(BaseLLMProvider):
    """
    Anthropic Claude APIプロバイダー。

    対応モデル:
    - claude-haiku-4-5-20251001  (高速・低コスト)
    - claude-sonnet-4-6          (バランス型・推奨デフォルト)
    - claude-opus-4-6            (最高品質)

    NOTE: claude-opus-4-7 はAPIに破壊的変更があるため、
          現バージョンでは claude-opus-4-6 以下を使用すること。
    """

    def __init__(self, api_key: str, model: str = "claude-sonnet-4-6") -> None:
        self._client = anthropic.AsyncAnthropic(api_key=api_key)
        self._model = model

    @property
    def provider_name(self) -> str:
        return "claude"

    @property
    def model_name(self) -> str:
        return self._model

    async def complete(self, prompt: str, system: str = "") -> LLMResponse:
        """
        Claude APIにメッセージを送信し、レスポンスを返す。

        Args:
            prompt: ユーザーメッセージ（プロンプト）
            system: システムプロンプト

        Returns:
            LLMResponse: テキストコンテンツとトークン使用量
        """
        logger.debug(
            "Sending request to Claude | model=%s | prompt_len=%d | system_len=%d",
            self._model,
            len(prompt),
            len(system),
        )

        kwargs: dict = {
            "model": self._model,
            "max_tokens": MAX_TOKENS,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            kwargs["system"] = system

        message = await self._client.messages.create(**kwargs)

        content = message.content[0].text if message.content else ""
        input_tokens = message.usage.input_tokens if message.usage else 0
        output_tokens = message.usage.output_tokens if message.usage else 0

        logger.info(
            "Claude response received | model=%s | in_tokens=%d | out_tokens=%d",
            self._model,
            input_tokens,
            output_tokens,
        )

        return LLMResponse(
            content=content,
            provider="claude",
            model=self._model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    async def health_check(self) -> bool:
        """
        APIキーが設定されているかの簡易チェック。
        NOTE: 実際のAPI疎通テストはコスト節約のため行わない。
        """
        return bool(self._client.api_key)
