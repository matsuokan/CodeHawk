"""
CodeHawk Gateway — Configuration
.CodeHawk.yaml ローダーと環境変数の型安全管理
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, List, Optional

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


# ─────────────────────────────────────────────────────────────────
# .CodeHawk.yaml スキーマ (Pydantic v2)
# ─────────────────────────────────────────────────────────────────

class LLMConfig(BaseModel):
    provider: str = "claude"
    model: str = "claude-sonnet-4-6"
    fallback: Optional[str] = "ollama"
    fallback_model: Optional[str] = "codellama:34b"


class PathInstruction(BaseModel):
    path: str
    instructions: str


class ReviewsConfig(BaseModel):
    auto_review: bool = True
    draft_pr: bool = False
    path_filters: List[str] = Field(default_factory=list)
    path_instructions: List[PathInstruction] = Field(default_factory=list)


class ToolsConfig(BaseModel):
    linters: List[str] = Field(default_factory=list)
    sast: List[str] = Field(default_factory=list)
    secrets: List[str] = Field(default_factory=list)


class DiscordConfig(BaseModel):
    webhook_url: Optional[str] = None
    on_critical: bool = True


class NotificationsConfig(BaseModel):
    discord: Optional[DiscordConfig] = None


class CodeHawkYaml(BaseModel):
    """リポジトリルートの .CodeHawk.yaml スキーマ"""

    language: str = "ja"
    llm: LLMConfig = Field(default_factory=LLMConfig)
    reviews: ReviewsConfig = Field(default_factory=ReviewsConfig)
    tools: ToolsConfig = Field(default_factory=ToolsConfig)
    notifications: NotificationsConfig = Field(default_factory=NotificationsConfig)

    @classmethod
    def load(cls, path: Path) -> "CodeHawkYaml":
        """YAMLファイルからロード。ファイルが存在しない場合はデフォルト値を返す。"""
        if not path.exists():
            return cls()
        with path.open("r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        return cls.model_validate(_expand_env_vars(raw))


def _expand_env_vars(obj: Any) -> Any:
    """YAML値内の ${VAR_NAME} を環境変数で置換する（再帰的）"""
    if isinstance(obj, str):
        return re.sub(
            r"\$\{([^}]+)\}",
            lambda m: os.environ.get(m.group(1), m.group(0)),
            obj,
        )
    if isinstance(obj, dict):
        return {k: _expand_env_vars(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_expand_env_vars(i) for i in obj]
    return obj


# ─────────────────────────────────────────────────────────────────
# 環境変数設定 (pydantic-settings)
# ─────────────────────────────────────────────────────────────────

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # GitHub
    github_webhook_secret: str
    github_pat: str

    # GitHub OAuth App (Phase 6 Dashboard用)
    github_oauth_client_id: str = ""
    github_oauth_client_secret: str = ""

    # JWT (Phase 6 Dashboard認証用)
    # 本番環境では openssl rand -hex 32 で生成した値を使用すること
    jwt_secret: str = "dev-secret-change-in-production"

    # Dashboard URL (OAuthコールバック後のリダイレクト先)
    dashboard_url: str = "http://localhost:5173"

    # Claude / Anthropic
    anthropic_api_key: str
    claude_model: str = "claude-sonnet-4-6"

    # Redis / Celery
    redis_url: str = "redis://mdl-redis:6379/0"

    # Ollama（Phase 2以降）
    ollama_base_url: str = "http://mdl-ollama:11434"

    # Discord（任意）
    discord_webhook_url: Optional[str] = None

    # Gateway
    host: str = "0.0.0.0"
    port: int = 8080
    workers: int = 2


# シングルトン
_settings: Optional[Settings] = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
