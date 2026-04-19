"""
CodeHawk Engine — Ollama Provider (Phase 2 スタブ)

NOTE: Phase 1では未実装。Phase 2でOllama HTTP APIを実装する。
      フォールバック時に NotImplementedError を発生させるため、
      LLMRouter はClaudeへの再試行を行う。
"""
from __future__ import annotations

import logging

import httpx

from src.engine.providers.base import BaseLLMProvider, LLMResponse

logger = logging.getLogger(__name__)

OLLAMA_GENERATE_PATH = "/api/generate"


class OllamaProvider(BaseLLMProvider):
    """
    Ollama ローカルLLMプロバイダー。

    Phase 1: スタブ実装（NotImplementedError）
    Phase 2 実装予定:
      - POST {base_url}/api/generate でLLM推論
      - ストリーミングレスポンス対応
      - モデルのプル状態確認

    対応予定モデル:
    - codellama:34b
    - deepseek-coder:33b
    """

    def __init__(
        self,
        base_url: str = "http://mdl-ollama:11434",
        model: str = "codellama:34b",
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model

    @property
    def provider_name(self) -> str:
        return "ollama"

    @property
    def model_name(self) -> str:
        return self._model

    async def complete(self, prompt: str, system: str = "") -> LLMResponse:
        """
        TODO Phase 2: Ollama HTTP APIで推論を実行する。

        現在は NotImplementedError を発生させ、
        呼び出し元でClaudeへのフォールバックを促す。
        """
        # TODO Phase 2 実装:
        # payload = {
        #     "model": self._model,
        #     "prompt": f"[INST] {system}\n{prompt} [/INST]" if system else prompt,
        #     "stream": False,
        # }
        # async with httpx.AsyncClient(timeout=120.0) as client:
        #     resp = await client.post(
        #         f"{self._base_url}{OLLAMA_GENERATE_PATH}",
        #         json=payload,
        #     )
        #     resp.raise_for_status()
        #     data = resp.json()
        # return LLMResponse(
        #     content=data.get("response", ""),
        #     provider="ollama",
        #     model=self._model,
        # )

        raise NotImplementedError(
            f"Ollama provider is not yet implemented (Phase 2 pending). "
            f"Attempted model: {self._model} @ {self._base_url}"
        )

    async def health_check(self) -> bool:
        """Ollamaサーバーの死活確認"""
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                resp = await client.get(f"{self._base_url}/api/tags")
                return resp.status_code == 200
        except Exception:
            return False
