"""
CodeHawk Analyzer — SAST Runner
Phase 2: .CodeHawk.yaml の tools.sast 設定に基づくSAST実行

サポートSASTツール:
- bandit  : Python セキュリティ静的解析 (OWASP Top10 対応)
- semgrep : 多言語対応セキュリティパターンマッチング
"""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
from typing import List

from src.analyzer.base import BaseToolProvider, ToolFinding, ToolResult

logger = logging.getLogger(__name__)


class BanditProvider(BaseToolProvider):
    """
    Bandit (Python SAST) プロバイダー。

    bandit -f json を使用して脆弱性パターンを検出する。
    """

    @property
    def tool_name(self) -> str:
        return "bandit"

    async def is_available(self) -> bool:
        return shutil.which("bandit") is not None

    async def run(self, file_paths: List[str], cwd: str = ".") -> ToolResult:
        """
        指定ファイルに対して bandit を実行する。
        """
        if not file_paths:
            return ToolResult(tool=self.tool_name)

        py_files = [f for f in file_paths if f.endswith(".py")]
        if not py_files:
            logger.debug("bandit: no Python files to analyze")
            return ToolResult(tool=self.tool_name)

        cmd = ["bandit", "-f", "json", "-q", *py_files]
        logger.info("Running bandit | files=%d", len(py_files))

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=60.0)
            exit_code = proc.returncode or 0

            findings = self._parse_output(stdout.decode("utf-8", errors="replace"))
            result = ToolResult(tool=self.tool_name, findings=findings, exit_code=exit_code)

            logger.info("bandit complete | findings=%d | exit_code=%d", len(findings), exit_code)
            return result

        except asyncio.TimeoutError:
            return ToolResult(tool=self.tool_name, error="bandit timed out", exit_code=-1)
        except Exception as exc:
            logger.warning("bandit execution failed: %s", exc)
            return ToolResult(tool=self.tool_name, error=str(exc), exit_code=-1)

    def _parse_output(self, stdout: str) -> List[ToolFinding]:
        """bandit JSON出力をToolFindingリストに変換する"""
        if not stdout.strip():
            return []

        try:
            data = json.loads(stdout)
        except json.JSONDecodeError:
            return []

        findings: List[ToolFinding] = []
        for issue in data.get("results", []):
            severity_map = {"HIGH": "error", "MEDIUM": "warning", "LOW": "info"}
            severity = severity_map.get(issue.get("issue_severity", "LOW"), "info")
            findings.append(ToolFinding(
                path=issue.get("filename", ""),
                line=issue.get("line_number", 0),
                col=0,
                rule_id=issue.get("test_id", ""),
                message=f"[{issue.get('issue_severity', '')}] {issue.get('issue_text', '')}",
                severity=severity,
                tool=self.tool_name,
            ))

        return findings


class SemgrepProvider(BaseToolProvider):
    """
    Semgrep (多言語 SAST) プロバイダー。

    semgrep --config auto --json を使用してセキュリティパターンを検出する。
    """

    def __init__(self, ruleset: str = "auto") -> None:
        """
        Args:
            ruleset: semgrepルールセット（例: "auto", "p/security-audit", "p/owasp-top-ten"）
        """
        self._ruleset = ruleset

    @property
    def tool_name(self) -> str:
        return "semgrep"

    async def is_available(self) -> bool:
        return shutil.which("semgrep") is not None

    async def run(self, file_paths: List[str], cwd: str = ".") -> ToolResult:
        """
        指定ファイルに対して semgrep を実行する。
        """
        if not file_paths:
            return ToolResult(tool=self.tool_name)

        cmd = [
            "semgrep",
            "--config", self._ruleset,
            "--json",
            "--quiet",
            *file_paths,
        ]
        logger.info("Running semgrep | ruleset=%s | files=%d", self._ruleset, len(file_paths))

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=120.0)
            exit_code = proc.returncode or 0

            findings = self._parse_output(stdout.decode("utf-8", errors="replace"))
            result = ToolResult(tool=self.tool_name, findings=findings, exit_code=exit_code)

            logger.info(
                "semgrep complete | findings=%d | exit_code=%d",
                len(findings),
                exit_code,
            )
            return result

        except asyncio.TimeoutError:
            return ToolResult(tool=self.tool_name, error="semgrep timed out (120s)", exit_code=-1)
        except Exception as exc:
            logger.warning("semgrep execution failed: %s", exc)
            return ToolResult(tool=self.tool_name, error=str(exc), exit_code=-1)

    def _parse_output(self, stdout: str) -> List[ToolFinding]:
        """semgrep JSON出力をToolFindingリストに変換する"""
        if not stdout.strip():
            return []

        try:
            data = json.loads(stdout)
        except json.JSONDecodeError:
            return []

        findings: List[ToolFinding] = []
        for result in data.get("results", []):
            meta = result.get("extra", {})
            severity_map = {
                "ERROR": "error",
                "WARNING": "warning",
                "INFO": "info",
            }
            sev_str = meta.get("severity", "WARNING").upper()
            severity = severity_map.get(sev_str, "warning")
            start = result.get("start", {})
            findings.append(ToolFinding(
                path=result.get("path", ""),
                line=start.get("line", 0),
                col=start.get("col", 0),
                rule_id=result.get("check_id", ""),
                message=meta.get("message", ""),
                severity=severity,
                tool=self.tool_name,
            ))

        return findings


class SASTRunner:
    """
    .CodeHawk.yaml の tools.sast 設定に基づいてSASTツールを実行するオーケストレーター。

    使用例:
        runner = SASTRunner(sast_tools=["bandit", "semgrep"])
        results = await runner.run_all(file_paths=[...], cwd="/path/to/repo")
    """

    _PROVIDERS: dict[str, type[BaseToolProvider]] = {
        "bandit": BanditProvider,
        "semgrep": SemgrepProvider,
    }

    def __init__(self, sast_tools: List[str]) -> None:
        """
        Args:
            sast_tools: 有効化するSASTツールのリスト（.CodeHawk.yaml の tools.sast）
        """
        self._sast_tools = sast_tools

    async def run_all(self, file_paths: List[str], cwd: str = ".") -> List[ToolResult]:
        """
        設定されたSASTツールを並列実行する。

        Args:
            file_paths: 解析対象ファイルパス
            cwd: ツール実行時のカレントディレクトリ

        Returns:
            List[ToolResult]: 各SASTツールの実行結果
        """
        tasks = []
        for tool_name in self._sast_tools:
            provider_cls = self._PROVIDERS.get(tool_name.lower())
            if not provider_cls:
                logger.warning("Unknown SAST tool: %s. Skipping.", tool_name)
                continue

            provider = provider_cls()
            if not await provider.is_available():
                logger.info(
                    "SAST tool '%s' is not available in this environment. Skipping.",
                    tool_name,
                )
                continue

            tasks.append(provider.run(file_paths, cwd=cwd))

        if not tasks:
            logger.info("No available SAST tools configured.")
            return []

        results = await asyncio.gather(*tasks, return_exceptions=True)

        tool_results: List[ToolResult] = []
        for r in results:
            if isinstance(r, Exception):
                logger.warning("SAST task raised exception: %s", r)
            elif isinstance(r, ToolResult):
                tool_results.append(r)

        return tool_results
