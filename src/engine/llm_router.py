"""
CodeHawk Engine — LLM Router
.CodeHawk.yaml の設定に基づくプロバイダー選択とフォールバック管理
"""
from __future__ import annotations

import logging

from src.engine.providers.base import BaseLLMProvider
from src.engine.providers.claude import ClaudeProvider
from src.engine.providers.ollama import OllamaProvider
from src.gateway.config import CodeHawkYaml, Settings

logger = logging.getLogger(__name__)


class LLMRouter:
    """
    リポジトリの .CodeHawk.yaml と環境設定に基づいてLLMプロバイダーを選択する。

    プロバイダー優先順位:
    1. .CodeHawk.yaml の llm.provider / llm.model
    2. 環境変数 CLAUDE_MODEL（.CodeHawk.yamlにmodelがない場合）

    フォールバック:
    - health_check() で利用不可と判定された場合、llm.fallback プロバイダーを試みる
    - フォールバックも失敗した場合、プライマリをそのまま返す

    NOTE: Phase 1では ClaudeProvider の health_check() は常に True を返す
          （APIキーが設定されているかのみチェック）。
    """

    def __init__(self, settings: Settings, repo_config: CodeHawkYaml) -> None:
        self._settings = settings
        self._repo_config = repo_config

    async def get_provider(self) -> BaseLLMProvider:
        """
        利用可能なLLMプロバイダーを返す。

        Returns:
            BaseLLMProvider: health_check() をパスしたプロバイダー
        """
        llm_config = self._repo_config.llm
        primary = self._build_provider(
            provider_name=llm_config.provider,
            model=llm_config.model,
        )

        if await primary.health_check():
            logger.info(
                "LLM provider selected | provider=%s | model=%s",
                primary.provider_name,
                primary.model_name,
            )
            return primary

        logger.warning(
            "Primary provider unavailable | provider=%s | model=%s | trying fallback...",
            primary.provider_name,
            primary.model_name,
        )

        # フォールバック試行
        if llm_config.fallback:
            fallback = self._build_provider(
                provider_name=llm_config.fallback,
                model=llm_config.fallback_model or "",
            )
            if await fallback.health_check():
                logger.info(
                    "Using fallback provider | provider=%s | model=%s",
                    fallback.provider_name,
                    fallback.model_name,
                )
                return fallback
            logger.error(
                "Fallback provider also unavailable | provider=%s | model=%s",
                fallback.provider_name,
                fallback.model_name,
            )

        # 全プロバイダーが失敗した場合、プライマリをそのまま返す
        # （エラーはタスクレベルのリトライで対処）
        logger.error(
            "All providers unavailable. Returning primary provider as-is: %s/%s",
            primary.provider_name,
            primary.model_name,
        )
        return primary

    def _build_provider(self, provider_name: str, model: str) -> BaseLLMProvider:
        """
        プロバイダー名からProviderインスタンスを生成する。

        新しいプロバイダーを追加する場合:
        1. src/engine/providers/ に新しいプロバイダークラスを作成
        2. ここに elif ブランチを追加
        """
        name = provider_name.lower().strip()

        if name == "claude":
            return ClaudeProvider(
                api_key=self._settings.anthropic_api_key,
                model=model or self._settings.claude_model,
            )

        if name == "ollama":
            return OllamaProvider(
                base_url=self._settings.ollama_base_url,
                model=model or "codellama:34b",
            )

        # 未知のプロバイダー名はClaudeにフォールバック
        logger.warning(
            "Unknown provider '%s', falling back to Claude | model=%s",
            provider_name,
            self._settings.claude_model,
        )
        return ClaudeProvider(
            api_key=self._settings.anthropic_api_key,
            model=self._settings.claude_model,
        )
