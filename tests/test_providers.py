"""
CodeHawk Tests — LLM Providers
ClaudeProvider・OllamaProvider・LLMRouterのモックテスト
"""
from __future__ import annotations

import pytest

from src.engine.providers.base import BaseLLMProvider, LLMResponse
from src.engine.providers.claude import ClaudeProvider
from src.engine.providers.ollama import OllamaProvider
from src.engine.review_agent import ReviewAgent
from src.gateway.config import CodeHawkYaml


# ─────────────────────────────────────────────────────────────────
# BaseLLMProvider インターフェーステスト
# ─────────────────────────────────────────────────────────────────

class TestBaseLLMProvider:
    """BaseLLMProvider が正しく抽象化されていることを確認"""

    def test_cannot_instantiate_abstract_class(self):
        """抽象クラスを直接インスタンス化できないこと"""
        with pytest.raises(TypeError):
            BaseLLMProvider()  # type: ignore


# ─────────────────────────────────────────────────────────────────
# ClaudeProvider テスト
# ─────────────────────────────────────────────────────────────────

class TestClaudeProvider:
    """ClaudeProvider の動作テスト（Anthropic SDKをモック）"""

    @pytest.fixture
    def claude_provider(self):
        return ClaudeProvider(api_key="sk-ant-test", model="claude-sonnet-4-6")

    def test_provider_name(self, claude_provider):
        assert claude_provider.provider_name == "claude"

    def test_model_name(self, claude_provider):
        assert claude_provider.model_name == "claude-sonnet-4-6"

    async def test_health_check_with_api_key(self, claude_provider):
        """APIキーが設定されている場合、health_check()はTrueを返すこと"""
        result = await claude_provider.health_check()
        assert result is True

    async def test_health_check_without_api_key(self):
        """APIキーが空の場合、health_check()はFalseを返すこと"""
        provider = ClaudeProvider(api_key="", model="claude-sonnet-4-6")
        result = await provider.health_check()
        assert result is False

    async def test_complete_calls_anthropic_api(self, claude_provider, mocker):
        """complete()がAnthropicのmessages.createを呼び出すこと"""
        # Anthropic SDK のモック
        mock_message = mocker.MagicMock()
        mock_message.content = [mocker.MagicMock(text="テストレビュー結果")]
        mock_message.usage.input_tokens = 100
        mock_message.usage.output_tokens = 50

        mock_create = mocker.AsyncMock(return_value=mock_message)
        mocker.patch.object(
            claude_provider._client.messages,
            "create",
            side_effect=mock_create,
        )

        response = await claude_provider.complete(
            prompt="このコードをレビューしてください",
            system="あなたはコードレビュアーです",
        )

        assert isinstance(response, LLMResponse)
        assert response.content == "テストレビュー結果"
        assert response.provider == "claude"
        assert response.model == "claude-sonnet-4-6"
        assert response.input_tokens == 100
        assert response.output_tokens == 50

        # APIが呼び出されたことを確認
        mock_create.assert_called_once()
        call_kwargs = mock_create.call_args.kwargs
        assert call_kwargs["model"] == "claude-sonnet-4-6"
        assert call_kwargs["system"] == "あなたはコードレビュアーです"

    async def test_complete_without_system_prompt(self, claude_provider, mocker):
        """systemプロンプトなしでもcomplete()が動作すること"""
        mock_message = mocker.MagicMock()
        mock_message.content = [mocker.MagicMock(text="レスポンス")]
        mock_message.usage.input_tokens = 50
        mock_message.usage.output_tokens = 20

        mocker.patch.object(
            claude_provider._client.messages,
            "create",
            new_callable=mocker.AsyncMock,
            return_value=mock_message,
        )

        response = await claude_provider.complete(prompt="テスト")
        assert response.content == "レスポンス"


# ─────────────────────────────────────────────────────────────────
# OllamaProvider テスト
# ─────────────────────────────────────────────────────────────────

class TestOllamaProvider:
    """OllamaProvider のスタブ動作テスト"""

    @pytest.fixture
    def ollama_provider(self):
        return OllamaProvider(
            base_url="http://mdl-ollama:11434",
            model="codellama:34b",
        )

    def test_provider_name(self, ollama_provider):
        assert ollama_provider.provider_name == "ollama"

    def test_model_name(self, ollama_provider):
        assert ollama_provider.model_name == "codellama:34b"

    async def test_complete_raises_not_implemented(self, ollama_provider):
        """Phase 1では complete() が NotImplementedError を発生させること"""
        with pytest.raises(NotImplementedError, match="Phase 2"):
            await ollama_provider.complete("test prompt")

    async def test_health_check_returns_false_when_offline(self, ollama_provider, mocker):
        """Ollamaサーバーが起動していない場合、health_check()はFalseを返すこと"""
        mocker.patch("httpx.AsyncClient.get", side_effect=Exception("Connection refused"))
        result = await ollama_provider.health_check()
        assert result is False


# ─────────────────────────────────────────────────────────────────
# ReviewAgent._parse_inline_comments テスト
# ─────────────────────────────────────────────────────────────────

class TestInlineCommentParsing:
    """ReviewAgent のJSONパース処理テスト"""

    @pytest.fixture
    def review_agent(self, mocker):
        mock_provider = mocker.MagicMock()
        mock_provider.provider_name = "claude"
        mock_provider.model_name = "claude-sonnet-4-6"
        config = CodeHawkYaml()
        return ReviewAgent(provider=mock_provider, repo_config=config)

    def test_valid_json_array(self, review_agent):
        """正しいJSON配列がパースされること"""
        llm_output = '''```json
[
  {
    "path": "src/gateway/webhook.py",
    "line": 42,
    "severity": "critical",
    "body": "HMAC検証が不完全です"
  },
  {
    "path": "src/engine/llm_router.py",
    "line": 88,
    "severity": "warning",
    "body": "未知のプロバイダーでログが不足しています"
  }
]
```'''
        comments = review_agent._parse_inline_comments(llm_output)
        assert len(comments) == 2
        assert comments[0].path == "src/gateway/webhook.py"
        assert comments[0].line == 42
        assert comments[0].severity == "critical"
        assert comments[1].severity == "warning"

    def test_empty_json_array(self, review_agent):
        """空のJSON配列が空リストを返すこと"""
        llm_output = "```json\n[]\n```"
        comments = review_agent._parse_inline_comments(llm_output)
        assert comments == []

    def test_invalid_json_returns_empty(self, review_agent):
        """不正なJSONが空リストを返すこと（クラッシュしないこと）"""
        llm_output = "これは問題ありませんでした。コードは良好です。"
        comments = review_agent._parse_inline_comments(llm_output)
        assert comments == []

    def test_malformed_comment_skipped(self, review_agent):
        """必須フィールドが欠けているコメントはスキップされること"""
        llm_output = '''```json
[
  {"path": "src/main.py", "line": 10, "severity": "info", "body": "正常"},
  {"path": "missing_line_field", "severity": "warning", "body": "lineがない"}
]
```'''
        comments = review_agent._parse_inline_comments(llm_output)
        # line が欠けているコメントはスキップ
        assert len(comments) == 1
        assert comments[0].path == "src/main.py"

    def test_max_comments_cap(self, review_agent):
        """MAX_INLINE_COMMENTS (20件) を超えるコメントが切り捨てられること"""
        items = [
            {"path": f"src/file_{i}.py", "line": i + 1, "severity": "info", "body": f"コメント{i}"}
            for i in range(30)
        ]
        import json
        llm_output = f"```json\n{json.dumps(items)}\n```"
        comments = review_agent._parse_inline_comments(llm_output)
        assert len(comments) == 20

    def test_dict_with_comments_key(self, review_agent):
        """{"comments": [...]} 形式のレスポンスが正しくパースされること"""
        import json
        data = {"comments": [
            {"path": "src/main.py", "line": 5, "severity": "info", "body": "テスト"}
        ]}
        llm_output = f"```json\n{json.dumps(data)}\n```"
        comments = review_agent._parse_inline_comments(llm_output)
        assert len(comments) == 1
