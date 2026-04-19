"""
CodeHawk Analyzer — Secrets Checker
Phase 2: .CodeHawk.yaml の tools.secrets 設定に基づくシークレット検出

検出対象:
- ハードコードされたAPIキー、トークン、パスワード
- AWSクレデンシャル、Private Key PEM等

サポートツール:
- detect-secrets: Yelp製シークレット検出ツール
- trufflehog   : git履歴も含む深掘り検出（将来実装）
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
from dataclasses import dataclass, field
from typing import List

from src.analyzer.base import BaseToolProvider, ToolFinding, ToolResult

logger = logging.getLogger(__name__)

# 基本的なシークレットパターン（detect-secretsが利用不可な場合のフォールバック）
BUILTIN_SECRET_PATTERNS: List[tuple[str, str, re.Pattern]] = [
    ("HARDCODED_PASSWORD", "warning", re.compile(
        r'(?i)(password|passwd|pwd)\s*=\s*["\'][^"\'\s]{4,}["\']'
    )),
    ("HARDCODED_API_KEY", "error", re.compile(
        r'(?i)(api[_-]?key|secret[_-]?key|access[_-]?key)\s*=\s*["\'][^"\'\s]{8,}["\']'
    )),
    ("AWS_ACCESS_KEY", "error", re.compile(
        r'AKIA[0-9A-Z]{16}'
    )),
    ("PRIVATE_KEY_HEADER", "error", re.compile(
        r'-----BEGIN (RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----'
    )),
    ("GENERIC_TOKEN", "warning", re.compile(
        r'(?i)(token|auth[_-]?token|bearer)\s*=\s*["\'][^"\'\s]{16,}["\']'
    )),
]


class DetectSecretsProvider(BaseToolProvider):
    """
    detect-secrets プロバイダー。

    detect-secrets scan を使用してシークレットを検出する。
    """

    @property
    def tool_name(self) -> str:
        return "detect-secrets"

    async def is_available(self) -> bool:
        return shutil.which("detect-secrets") is not None

    async def run(self, file_paths: List[str], cwd: str = ".") -> ToolResult:
        """
        指定ファイルに対して detect-secrets を実行する。
        """
        if not file_paths:
            return ToolResult(tool=self.tool_name)

        cmd = ["detect-secrets", "scan", "--json", *file_paths]
        logger.info("Running detect-secrets | files=%d", len(file_paths))

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=30.0)
            exit_code = proc.returncode or 0

            findings = self._parse_output(stdout.decode("utf-8", errors="replace"))
            result = ToolResult(tool=self.tool_name, findings=findings, exit_code=exit_code)
            logger.info("detect-secrets complete | findings=%d", len(findings))
            return result

        except asyncio.TimeoutError:
            return ToolResult(tool=self.tool_name, error="detect-secrets timed out", exit_code=-1)
        except Exception as exc:
            logger.warning("detect-secrets execution failed: %s", exc)
            return ToolResult(tool=self.tool_name, error=str(exc), exit_code=-1)

    def _parse_output(self, stdout: str) -> List[ToolFinding]:
        """detect-secrets JSON出力をToolFindingリストに変換する"""
        if not stdout.strip():
            return []

        try:
            data = json.loads(stdout)
        except json.JSONDecodeError:
            return []

        findings: List[ToolFinding] = []
        for file_path, secrets in data.get("results", {}).items():
            for secret in secrets:
                findings.append(ToolFinding(
                    path=file_path,
                    line=secret.get("line_number", 0),
                    col=0,
                    rule_id=secret.get("type", "SECRET"),
                    message=f"Potential secret detected: {secret.get('type', 'unknown')}",
                    severity="error",
                    tool=self.tool_name,
                ))

        return findings


class BuiltinSecretsProvider(BaseToolProvider):
    """
    組み込みシークレット検出プロバイダー（正規表現ベース）。

    detect-secrets が利用不可な場合のフォールバックとして機能する。
    外部ツール不要で動作する。
    """

    @property
    def tool_name(self) -> str:
        return "builtin-secrets"

    async def is_available(self) -> bool:
        """常に利用可能（外部ツール不要）"""
        return True

    async def run(self, file_paths: List[str], cwd: str = ".") -> ToolResult:
        """
        指定ファイルに対して正規表現シークレット検出を実行する。
        """
        if not file_paths:
            return ToolResult(tool=self.tool_name)

        findings: List[ToolFinding] = []

        for file_path in file_paths:
            try:
                with open(file_path, encoding="utf-8", errors="replace") as f:
                    lines = f.readlines()
            except OSError as exc:
                logger.debug("Cannot read file %s: %s", file_path, exc)
                continue

            for line_no, line in enumerate(lines, start=1):
                for rule_id, severity, pattern in BUILTIN_SECRET_PATTERNS:
                    if pattern.search(line):
                        findings.append(ToolFinding(
                            path=file_path,
                            line=line_no,
                            col=0,
                            rule_id=rule_id,
                            message=f"Potential hardcoded secret detected ({rule_id})",
                            severity=severity,
                            tool=self.tool_name,
                        ))
                        break  # 1行に1つのルールのみ報告

        logger.info(
            "builtin-secrets complete | files=%d | findings=%d",
            len(file_paths),
            len(findings),
        )
        return ToolResult(tool=self.tool_name, findings=findings)


class SecretsChecker:
    """
    .CodeHawk.yaml の tools.secrets 設定に基づいてシークレット検出を実行するオーケストレーター。

    detect-secrets が利用可能な場合はそちらを優先し、
    利用不可な場合は BuiltinSecretsProvider にフォールバックする。

    使用例:
        checker = SecretsChecker(secrets_tools=["detect-secrets"])
        results = await checker.run_all(file_paths=[...], cwd="/path/to/repo")
    """

    _PROVIDERS: dict[str, type[BaseToolProvider]] = {
        "detect-secrets": DetectSecretsProvider,
        "builtin": BuiltinSecretsProvider,
    }

    def __init__(self, secrets_tools: List[str]) -> None:
        """
        Args:
            secrets_tools: 有効化するシークレット検出ツールのリスト
        """
        self._secrets_tools = secrets_tools

    async def run_all(self, file_paths: List[str], cwd: str = ".") -> List[ToolResult]:
        """
        設定されたシークレット検出ツールを並列実行する。

        Args:
            file_paths: 解析対象ファイルパス
            cwd: ツール実行時のカレントディレクトリ

        Returns:
            List[ToolResult]: 各ツールの実行結果
        """
        tasks = []
        for tool_name in self._secrets_tools:
            provider_cls = self._PROVIDERS.get(tool_name.lower())
            if not provider_cls:
                logger.warning("Unknown secrets tool: %s. Skipping.", tool_name)
                continue

            provider = provider_cls()
            if not await provider.is_available():
                logger.info(
                    "Secrets tool '%s' is not available. Falling back to builtin.", tool_name
                )
                # フォールバック: 組み込みプロバイダーを使用
                provider = BuiltinSecretsProvider()

            tasks.append(provider.run(file_paths, cwd=cwd))

        if not tasks:
            logger.info("No secrets tools configured.")
            return []

        results = await asyncio.gather(*tasks, return_exceptions=True)

        tool_results: List[ToolResult] = []
        for r in results:
            if isinstance(r, Exception):
                logger.warning("Secrets task raised exception: %s", r)
            elif isinstance(r, ToolResult):
                tool_results.append(r)

        return tool_results
