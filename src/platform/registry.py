"""
CodeHawk Platform — プラットフォーム選択レジストリ
Provider Pattern に従い、platform名からインスタンスを生成する。
"""
from __future__ import annotations

from typing import Dict, Type

from src.platform.base import GitPlatform
from src.platform.github import GitHubPlatform
from src.platform.gitlab import GitLabPlatform

_PLATFORMS: Dict[str, Type[GitPlatform]] = {
    "github": GitHubPlatform,
    "gitlab": GitLabPlatform,
}


def get_platform(name: str, **kwargs) -> GitPlatform:
    """
    プラットフォーム名からインスタンスを生成する。

    Args:
        name: "github" | "gitlab"
        **kwargs: 各プラットフォームの初期化引数 (token, webhook_secret 等)

    Returns:
        GitPlatform インスタンス

    Raises:
        ValueError: 未知のプラットフォーム名
    """
    cls = _PLATFORMS.get(name)
    if cls is None:
        raise ValueError(f"Unknown platform: {name}. Available: {list(_PLATFORMS.keys())}")
    return cls(**kwargs)


def register_platform(name: str, cls: Type[GitPlatform]) -> None:
    """カスタムプラットフォームを登録する（Phase 8+ 用）"""
    _PLATFORMS[name] = cls
