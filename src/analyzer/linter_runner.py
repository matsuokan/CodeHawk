"""
CodeHawk Analyzer — Linter Runner
Phase 2: .CodeHawk.yaml の tools.linters 設定に基づくLinter実行

サポートLinter:
- ruff   : Python高速Linter/フォーマッター
- eslint : JavaScript/TypeScript Linter
- pylint : Python静的解析
"""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
from typing import List

from src.analyzer.base import BaseToolProvider, ToolFinding, ToolResult

logger = logging.getLogger(__name__)


class RuffProvider(BaseToolProvider):
    """
    Ruff (Python Linter) プロバイダー。

    ruff check --output-format json を使用して結果をJSONで取得する。
    """

    @property
    def tool_name(self) -> str:
        return "ruff"

    async def is_available(self) -> bool:
        """ruff コマンドが利用可能か確認する"""
        return shutil.which("ruff") is not None

    async def run(self, file_paths: List[str], cwd: str = ".") -> ToolResult:
        """
        指定ファイルに対して ruff check を実行する。

        Args:
            file_paths: 解析対象Pythonファイルパス
            cwd: ruff 実行時のカレントディレクトリ

        Returns:
            ToolResult: ruff の検出結果
        """
        if not file_paths:
            return ToolResult(tool=self.tool_name)

        # Pythonファイルのみフィルタリング
        py_files = [f for f in file_paths if f.endswith(".py")]
        if not py_files:
            logger.debug("ruff: no Python files to analyze")
            return ToolResult(tool=self.tool_name)

        cmd = ["ruff", "check", "--output-format", "json", *py_files]
        logger.info("Running ruff | files=%d | cmd=%s", len(py_files), " ".join(cmd[:4]))

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=30.0)
            exit_code = proc.returncode or 0

            findings = self._parse_output(stdout.decode("utf-8", errors="replace"))
            result = ToolResult(tool=self.tool_name, findings=findings, exit_code=exit_code)

            logger.info(
                "ruff complete | findings=%d | exit_code=%d",
                len(findings),
                exit_code,
            )
            return result

        except asyncio.TimeoutError:
            logger.warning("ruff timed out after 30s")
            return ToolResult(tool=self.tool_name, error="ruff timed out", exit_code=-1)
        except Exception as exc:
            logger.warning("ruff execution failed: %s", exc)
            return ToolResult(tool=self.tool_name, error=str(exc), exit_code=-1)

    def _parse_output(self, stdout: str) -> List[ToolFinding]:
        """ruff JSON出力をToolFindingリストに変換する"""
        if not stdout.strip():
            return []

        try:
            data = json.loads(stdout)
        except json.JSONDecodeError as exc:
            logger.warning("Failed to parse ruff JSON output: %s", exc)
            return []

        findings: List[ToolFinding] = []
        for item in data:
            findings.append(ToolFinding(
                path=item.get("filename", ""),
                line=item.get("location", {}).get("row", 0),
                col=item.get("location", {}).get("column", 0),
                rule_id=item.get("code", ""),
                message=item.get("message", ""),
                severity="error" if item.get("fix") is None else "warning",
                tool=self.tool_name,
            ))

        return findings


class ESLintProvider(BaseToolProvider):
    """
    ESLint (JavaScript/TypeScript Linter) プロバイダー。

    eslint --format json を使用して結果をJSONで取得する。
    """

    @property
    def tool_name(self) -> str:
        return "eslint"

    async def is_available(self) -> bool:
        """eslint コマンドが利用可能か確認する"""
        return shutil.which("eslint") is not None

    async def run(self, file_paths: List[str], cwd: str = ".") -> ToolResult:
        """
        指定ファイルに対して eslint を実行する。
        """
        if not file_paths:
            return ToolResult(tool=self.tool_name)

        # JS/TS ファイルのみフィルタリング
        js_files = [
            f for f in file_paths
            if any(f.endswith(ext) for ext in (".js", ".ts", ".jsx", ".tsx", ".mjs", ".cjs"))
        ]
        if not js_files:
            logger.debug("eslint: no JS/TS files to analyze")
            return ToolResult(tool=self.tool_name)

        cmd = ["eslint", "--format", "json", *js_files]
        logger.info("Running eslint | files=%d", len(js_files))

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

            logger.info(
                "eslint complete | findings=%d | exit_code=%d",
                len(findings),
                exit_code,
            )
            return result

        except asyncio.TimeoutError:
            logger.warning("eslint timed out after 60s")
            return ToolResult(tool=self.tool_name, error="eslint timed out", exit_code=-1)
        except Exception as exc:
            logger.warning("eslint execution failed: %s", exc)
            return ToolResult(tool=self.tool_name, error=str(exc), exit_code=-1)

    def _parse_output(self, stdout: str) -> List[ToolFinding]:
        """ESLint JSON出力をToolFindingリストに変換する"""
        if not stdout.strip():
            return []
        try:
            data = json.loads(stdout)
        except json.JSONDecodeError as exc:
            logger.warning("Failed to parse eslint JSON output: %s", exc)
            return []

        findings: List[ToolFinding] = []
        for file_result in data:
            file_path = file_result.get("filePath", "")
            for msg in file_result.get("messages", []):
                severity_num = msg.get("severity", 1)
                severity = "error" if severity_num == 2 else "warning"
                findings.append(ToolFinding(
                    path=file_path,
                    line=msg.get("line", 0),
                    col=msg.get("column", 0),
                    rule_id=msg.get("ruleId") or "",
                    message=msg.get("message", ""),
                    severity=severity,
                    tool=self.tool_name,
                ))

        return findings


class LinterRunner:
    """
    .CodeHawk.yaml の tools.linters 設定に基づいてLinterを実行するオーケストレーター。

    使用例:
        runner = LinterRunner(linters=["ruff", "eslint"])
        results = await runner.run_all(file_paths=[...], cwd="/path/to/repo")
    """

    _PROVIDERS: dict[str, type[BaseToolProvider]] = {
        "ruff": RuffProvider,
        "eslint": ESLintProvider,
    }

    def __init__(self, linters: List[str]) -> None:
        """
        Args:
            linters: 有効化するLinterのリスト（.CodeHawk.yaml の tools.linters）
        """
        self._linters = linters

    async def run_all(self, file_paths: List[str], cwd: str = ".") -> List[ToolResult]:
        """
        設定されたLinterを並列実行する。

        Args:
            file_paths: 解析対象ファイルパス
            cwd: ツール実行時のカレントディレクトリ

        Returns:
            List[ToolResult]: 各Linterの実行結果
        """
        tasks = []
        for linter_name in self._linters:
            provider_cls = self._PROVIDERS.get(linter_name.lower())
            if not provider_cls:
                logger.warning("Unknown linter: %s. Skipping.", linter_name)
                continue

            provider = provider_cls()
            if not await provider.is_available():
                logger.info(
                    "Linter '%s' is not available in this environment. Skipping.",
                    linter_name,
                )
                continue

            tasks.append(provider.run(file_paths, cwd=cwd))

        if not tasks:
            logger.info("No available linters configured.")
            return []

        results = await asyncio.gather(*tasks, return_exceptions=True)

        tool_results: List[ToolResult] = []
        for r in results:
            if isinstance(r, Exception):
                logger.warning("Linter task raised exception: %s", r)
            elif isinstance(r, ToolResult):
                tool_results.append(r)

        return tool_results
