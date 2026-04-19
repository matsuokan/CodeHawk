"""
CodeHawk Engine — Ollama Provider (Phase 2)

Ollama HTTP APIを使用するローカルLLMプロバイダー。
対応モデル: codellama:34b, deepseek-coder:33b, llama3:70b 等
"""
from __future__ import annotations

import logging

import httpx

from src.engine.providers.base import BaseLLMProvider, LLMResponse

logger = logging.getLogger(__name__)

OLLAMA_GENERATE_PATH = "/api/generate"
OLLAMA_TAGS_PATH = "/api/tags"

# Ollamaのデフォルト推論タイムアウト（大規模モデル対応）
DEFAULT_TIMEOUT = 120.0


class OllamaProvider(BaseLLMProvider):
    """
    Ollama ローカルLLMプロバイダー。

    Phase 2 実装:
      - POST {base_url}/api/generate でLLM推論
      - systemプロンプトに対応（[INST] 形式で包括）
      - トークン数はレスポンスから推定
      - health_check: GET /api/tags の死活確認

    対応モデル例:
    - codellama:34b
    - deepseek-coder:33b
    - llama3:70b
    """

    def __init__(
        self,
        base_url: str = "http://mdl-ollama:11434",
        model: str = "codellama:34b",
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout

    @property
    def provider_name(self) -> str:
        return "ollama"

    @property
    def model_name(self) -> str:
        return self._model

    async def complete(self, prompt: str, system: str = "") -> LLMResponse:
        """
        Ollama HTTP API で推論を実行する。

        Args:
            prompt: ユーザープロンプト
            system: システムプロンプト（省略可）

        Returns:
            LLMResponse: 推論結果

        Raises:
            httpx.HTTPStatusError: APIリクエスト失敗時
            httpx.RequestError: ネットワークエラー時
        """
        # systemプロンプトを持つモデル向け [INST] 形式で連結
        if system:
            full_prompt = f"[INST] <<SYS>>\n{system}\n<</SYS>>\n\n{prompt} [/INST]"
        else:
            full_prompt = prompt

        payload = {
            "model": self._model,
            "prompt": full_prompt,
            "stream": False,
        }

        logger.debug(
            "Ollama inference request | model=%s | prompt_len=%d",
            self._model,
            len(full_prompt),
        )

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(
                f"{self._base_url}{OLLAMA_GENERATE_PATH}",
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()

        content = data.get("response", "")
        # Ollamaはトークン数を eval_count / prompt_eval_count で返す
        input_tokens = data.get("prompt_eval_count", 0)
        output_tokens = data.get("eval_count", 0)

        logger.info(
            "Ollama inference complete | model=%s | in_tokens=%d | out_tokens=%d | response_len=%d",
            self._model,
            input_tokens,
            output_tokens,
            len(content),
        )

        return LLMResponse(
            content=content,
            provider="ollama",
            model=self._model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    async def health_check(self) -> bool:
        """Ollamaサーバーの死活確認（GET /api/tags）"""
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                resp = await client.get(f"{self._base_url}{OLLAMA_TAGS_PATH}")
                is_healthy = resp.status_code == 200
                if not is_healthy:
                    logger.warning(
                        "Ollama health check failed | status=%d | url=%s",
                        resp.status_code,
                        self._base_url,
                    )
                return is_healthy
        except Exception as exc:
            logger.warning("Ollama unreachable | url=%s | error=%s", self._base_url, exc)
            return False
