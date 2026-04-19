"""
CodeHawk Tests — LLMRouter
プロバイダー選択・フォールバック動作のテスト
"""
from __future__ import annotations

import pytest

from src.engine.llm_router import LLMRouter
from src.engine.providers.base import BaseLLMProvider, LLMResponse
from src.engine.providers.claude import ClaudeProvider
from src.engine.providers.ollama import OllamaProvider
from src.gateway.config import CodeHawkYaml, LLMConfig, Settings


# ─────────────────────────────────────────────────────────────────
# テスト用フィクスチャ
# ─────────────────────────────────────────────────────────────────

@pytest.fixture
def test_settings():
    """テスト用Settings（実際のAPIキーは不要）"""
    # 環境変数なしでSettingsを直接生成
    return Settings(
        github_webhook_secret="test-secret",
        github_pat="ghp_test",
        anthropic_api_key="sk-ant-test",
        claude_model="claude-sonnet-4-6",
        ollama_base_url="http://mdl-ollama:11434",
    )


@pytest.fixture
def claude_config():
    """Claude プライマリ・Ollamaフォールバック設定"""
    return CodeHawkYaml(
        llm=LLMConfig(
            provider="claude",
            model="claude-sonnet-4-6",
            fallback="ollama",
            fallback_model="codellama:34b",
        )
    )


@pytest.fixture
def ollama_config():
    """Ollama プライマリ設定（フォールバックなし）"""
    return CodeHawkYaml(
        llm=LLMConfig(
            provider="ollama",
            model="codellama:34b",
            fallback=None,
        )
    )


# ─────────────────────────────────────────────────────────────────
# LLMRouter._build_provider テスト
# ─────────────────────────────────────────────────────────────────

class TestBuildProvider:
    """LLMRouter._build_provider のプロバイダー生成テスト"""

    def test_builds_claude_provider(self, test_settings, claude_config):
        """providerが'claude'の場合、ClaudeProviderが生成されること"""
        router = LLMRouter(settings=test_settings, repo_config=claude_config)
        provider = router._build_provider("claude", "claude-sonnet-4-6")
        assert isinstance(provider, ClaudeProvider)
        assert provider.provider_name == "claude"

    def test_builds_ollama_provider(self, test_settings, claude_config):
        """providerが'ollama'の場合、OllamaProviderが生成されること"""
        router = LLMRouter(settings=test_settings, repo_config=claude_config)
        provider = router._build_provider("ollama", "codellama:34b")
        assert isinstance(provider, OllamaProvider)
        assert provider.provider_name == "ollama"

    def test_unknown_provider_falls_back_to_claude(self, test_settings, claude_config):
        """未知のプロバイダー名でClaudeにフォールバックすること"""
        router = LLMRouter(settings=test_settings, repo_config=claude_config)
        provider = router._build_provider("unknown_provider", "")
        assert isinstance(provider, ClaudeProvider)

    def test_uses_settings_model_when_model_empty(self, test_settings, claude_config):
        """model引数が空の場合、Settings.claude_modelが使用されること"""
        router = LLMRouter(settings=test_settings, repo_config=claude_config)
        provider = router._build_provider("claude", "")
        assert isinstance(provider, ClaudeProvider)
        assert provider.model_name == "claude-sonnet-4-6"


# ─────────────────────────────────────────────────────────────────
# LLMRouter.get_provider テスト
# ─────────────────────────────────────────────────────────────────

class TestGetProvider:
    """LLMRouter.get_provider のフォールバック動作テスト"""

    async def test_returns_primary_when_healthy(self, test_settings, claude_config, mocker):
        """プライマリが正常な場合、プライマリプロバイダーが返ること"""
        mocker.patch.object(ClaudeProvider, "health_check", return_value=True)

        router = LLMRouter(settings=test_settings, repo_config=claude_config)
        provider = await router.get_provider()

        assert isinstance(provider, ClaudeProvider)

    async def test_falls_back_when_primary_unhealthy(
        self, test_settings, claude_config, mocker
    ):
        """プライマリが不健全な場合、フォールバックプロバイダーが返ること"""
        mocker.patch.object(ClaudeProvider, "health_check", return_value=False)
        mocker.patch.object(OllamaProvider, "health_check", return_value=True)

        router = LLMRouter(settings=test_settings, repo_config=claude_config)
        provider = await router.get_provider()

        assert isinstance(provider, OllamaProvider)

    async def test_returns_primary_when_all_unhealthy(
        self, test_settings, claude_config, mocker
    ):
        """全プロバイダーが不健全な場合でもプライマリをそのまま返すこと"""
        mocker.patch.object(ClaudeProvider, "health_check", return_value=False)
        mocker.patch.object(OllamaProvider, "health_check", return_value=False)

        router = LLMRouter(settings=test_settings, repo_config=claude_config)
        provider = await router.get_provider()

        # 全失敗時はプライマリをそのまま返す（エラーはタスクレベルで処理）
        assert isinstance(provider, ClaudeProvider)

    async def test_no_fallback_config(self, test_settings, mocker):
        """fallback未設定時にプライマリが不健全でもクラッシュしないこと"""
        no_fallback_config = CodeHawkYaml(
            llm=LLMConfig(
                provider="claude",
                model="claude-sonnet-4-6",
                fallback=None,
            )
        )
        mocker.patch.object(ClaudeProvider, "health_check", return_value=False)

        router = LLMRouter(settings=test_settings, repo_config=no_fallback_config)
        provider = await router.get_provider()

        # フォールバックなし → プライマリをそのまま返す
        assert isinstance(provider, ClaudeProvider)

    async def test_uses_repo_config_model(self, test_settings, claude_config, mocker):
        """.CodeHawk.yaml の model 設定が優先されること"""
        mocker.patch.object(ClaudeProvider, "health_check", return_value=True)

        router = LLMRouter(settings=test_settings, repo_config=claude_config)
        provider = await router.get_provider()

        assert provider.model_name == "claude-sonnet-4-6"

    async def test_ollama_primary_with_health_check(
        self, test_settings, ollama_config, mocker
    ):
        """Ollama がプライマリの場合で health_check が通れば返ること"""
        mocker.patch.object(OllamaProvider, "health_check", return_value=True)

        router = LLMRouter(settings=test_settings, repo_config=ollama_config)
        provider = await router.get_provider()

        assert isinstance(provider, OllamaProvider)
