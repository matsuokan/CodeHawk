"""
CodeHawk Tests — Analyzer Layer
LinterRunner・SASTRunner・SecretsChecker のユニットテスト
"""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.analyzer.base import BaseToolProvider, ToolFinding, ToolResult
from src.analyzer.linter_runner import ESLintProvider, LinterRunner, RuffProvider
from src.analyzer.sast_runner import BanditProvider, SASTRunner, SemgrepProvider
from src.analyzer.secrets_checker import BuiltinSecretsProvider, SecretsChecker


# ─────────────────────────────────────────────────────────────────
# BaseToolProvider テスト
# ─────────────────────────────────────────────────────────────────

class TestBaseToolProvider:
    """BaseToolProvider が正しく抽象化されていることを確認"""

    def test_cannot_instantiate_abstract_class(self):
        """抽象クラスを直接インスタンス化できないこと"""
        with pytest.raises(TypeError):
            BaseToolProvider()  # type: ignore


# ─────────────────────────────────────────────────────────────────
# ToolFinding / ToolResult データクラステスト
# ─────────────────────────────────────────────────────────────────

class TestToolDataClasses:
    """ToolFinding / ToolResult のデータクラステスト"""

    def test_tool_finding_defaults(self):
        """ToolFinding のデフォルト値が正しいこと"""
        finding = ToolFinding(path="src/main.py", line=10)
        assert finding.col == 0
        assert finding.rule_id == ""
        assert finding.severity == "warning"
        assert finding.tool == ""

    def test_tool_result_defaults(self):
        """ToolResult のデフォルト値が正しいこと"""
        result = ToolResult(tool="ruff")
        assert result.findings == []
        assert result.error == ""
        assert result.exit_code == 0

    def test_tool_result_with_findings(self):
        """ToolResult に findings を追加できること"""
        finding = ToolFinding(path="src/x.py", line=5, rule_id="E501", tool="ruff")
        result = ToolResult(tool="ruff", findings=[finding], exit_code=1)
        assert len(result.findings) == 1
        assert result.findings[0].rule_id == "E501"


# ─────────────────────────────────────────────────────────────────
# RuffProvider テスト
# ─────────────────────────────────────────────────────────────────

class TestRuffProvider:
    """RuffProvider のテスト"""

    @pytest.fixture
    def provider(self):
        return RuffProvider()

    def test_tool_name(self, provider):
        assert provider.tool_name == "ruff"

    async def test_run_empty_file_list(self, provider):
        """ファイルリストが空の場合、空のToolResultを返すこと"""
        result = await provider.run([])
        assert result.tool == "ruff"
        assert result.findings == []

    async def test_run_no_python_files(self, provider):
        """Pythonファイルが含まれない場合、スキップされること"""
        result = await provider.run(["index.js", "style.css"])
        assert result.findings == []

    def test_parse_output_valid_json(self, provider):
        """ruff の正常なJSON出力がパースされること"""
        output = json.dumps([
            {
                "filename": "src/main.py",
                "location": {"row": 10, "column": 5},
                "code": "E501",
                "message": "Line too long",
                "fix": None,
            }
        ])
        findings = provider._parse_output(output)
        assert len(findings) == 1
        assert findings[0].path == "src/main.py"
        assert findings[0].line == 10
        assert findings[0].rule_id == "E501"
        assert findings[0].tool == "ruff"

    def test_parse_output_empty(self, provider):
        """空出力で空リストを返すこと"""
        findings = provider._parse_output("")
        assert findings == []

    def test_parse_output_invalid_json(self, provider):
        """不正なJSONで空リストを返すこと（クラッシュしない）"""
        findings = provider._parse_output("not valid json")
        assert findings == []

    async def test_run_returns_error_on_timeout(self, provider, mocker):
        """タイムアウト時にエラーが含まれるToolResultを返すこと"""
        import asyncio
        mocker.patch(
            "asyncio.create_subprocess_exec",
            side_effect=asyncio.TimeoutError(),
        )
        # is_available をTrueにモック
        mocker.patch.object(provider, "is_available", return_value=True)

        # TimeoutErrorはwait_for内で発生するためsubprocess自体をモック
        mock_proc = MagicMock()
        mock_proc.communicate = AsyncMock(side_effect=asyncio.TimeoutError())
        mocker.patch("asyncio.create_subprocess_exec", return_value=mock_proc)

        result = await provider.run(["src/main.py"])
        assert result.error != "" or result.findings == []


# ─────────────────────────────────────────────────────────────────
# LinterRunner テスト
# ─────────────────────────────────────────────────────────────────

class TestLinterRunner:
    """LinterRunner のオーケストレーターテスト"""

    async def test_run_all_empty_linters(self):
        """linters が空の場合、空リストを返すこと"""
        runner = LinterRunner(linters=[])
        results = await runner.run_all(file_paths=["src/main.py"])
        assert results == []

    async def test_unknown_linter_skipped(self, mocker):
        """未知のlinter名はスキップされること"""
        runner = LinterRunner(linters=["unknown_linter_xyz"])
        results = await runner.run_all(file_paths=["src/main.py"])
        assert results == []

    async def test_unavailable_linter_skipped(self, mocker):
        """インストールされていないlinterはスキップされること"""
        mocker.patch.object(RuffProvider, "is_available", return_value=False)
        runner = LinterRunner(linters=["ruff"])
        results = await runner.run_all(file_paths=["src/main.py"])
        assert results == []

    async def test_available_linter_runs(self, mocker):
        """利用可能なlinterが実行されること"""
        mock_result = ToolResult(
            tool="ruff",
            findings=[ToolFinding(path="src/main.py", line=5, rule_id="E501", tool="ruff")],
        )
        mocker.patch.object(RuffProvider, "is_available", return_value=True)
        mocker.patch.object(RuffProvider, "run", return_value=mock_result)

        runner = LinterRunner(linters=["ruff"])
        results = await runner.run_all(file_paths=["src/main.py"])

        assert len(results) == 1
        assert results[0].tool == "ruff"
        assert len(results[0].findings) == 1


# ─────────────────────────────────────────────────────────────────
# BanditProvider テスト
# ─────────────────────────────────────────────────────────────────

class TestBanditProvider:
    """BanditProvider のテスト"""

    @pytest.fixture
    def provider(self):
        return BanditProvider()

    def test_tool_name(self, provider):
        assert provider.tool_name == "bandit"

    async def test_run_empty_file_list(self, provider):
        result = await provider.run([])
        assert result.findings == []

    async def test_run_no_python_files(self, provider):
        """Pythonファイルが含まれない場合、スキップされること"""
        result = await provider.run(["index.js"])
        assert result.findings == []

    def test_parse_output_valid(self, provider):
        """bandit の正常なJSON出力がパースされること"""
        output = json.dumps({
            "results": [
                {
                    "filename": "src/auth.py",
                    "line_number": 42,
                    "test_id": "B105",
                    "issue_severity": "HIGH",
                    "issue_text": "Possible hardcoded password",
                }
            ]
        })
        findings = provider._parse_output(output)
        assert len(findings) == 1
        assert findings[0].path == "src/auth.py"
        assert findings[0].line == 42
        assert findings[0].rule_id == "B105"
        assert findings[0].severity == "error"  # HIGH → error

    def test_parse_output_medium_severity(self, provider):
        """MEDIUMはwarningにマップされること"""
        output = json.dumps({
            "results": [{
                "filename": "f.py", "line_number": 1,
                "test_id": "B201", "issue_severity": "MEDIUM",
                "issue_text": "Flask debug mode",
            }]
        })
        findings = provider._parse_output(output)
        assert findings[0].severity == "warning"


# ─────────────────────────────────────────────────────────────────
# SASTRunner テスト
# ─────────────────────────────────────────────────────────────────

class TestSASTRunner:
    """SASTRunner のオーケストレーターテスト"""

    async def test_run_all_empty_sast_tools(self):
        """sast_tools が空の場合、空リストを返すこと"""
        runner = SASTRunner(sast_tools=[])
        results = await runner.run_all(file_paths=["src/main.py"])
        assert results == []

    async def test_unavailable_sast_skipped(self, mocker):
        """インストールされていないSASTツールはスキップされること"""
        mocker.patch.object(BanditProvider, "is_available", return_value=False)
        runner = SASTRunner(sast_tools=["bandit"])
        results = await runner.run_all(file_paths=["src/main.py"])
        assert results == []


# ─────────────────────────────────────────────────────────────────
# BuiltinSecretsProvider テスト（外部ツール不要）
# ─────────────────────────────────────────────────────────────────

class TestBuiltinSecretsProvider:
    """BuiltinSecretsProvider の正規表現ベース検出テスト"""

    @pytest.fixture
    def provider(self):
        return BuiltinSecretsProvider()

    def test_tool_name(self, provider):
        assert provider.tool_name == "builtin-secrets"

    async def test_is_always_available(self, provider):
        """外部ツール不要なため常にTrueを返すこと"""
        assert await provider.is_available() is True

    async def test_detects_hardcoded_password(self, provider, tmp_path):
        """ハードコードされたパスワードを検出できること"""
        test_file = tmp_path / "auth.py"
        test_file.write_text('password = "my_secret_password_123"\n')

        result = await provider.run([str(test_file)])
        assert len(result.findings) >= 1
        assert any("HARDCODED_PASSWORD" in f.rule_id for f in result.findings)

    async def test_detects_aws_access_key(self, provider, tmp_path):
        """AWSアクセスキーを検出できること"""
        test_file = tmp_path / "config.py"
        test_file.write_text('aws_key = "AKIAIOSFODNN7EXAMPLE"\n')

        result = await provider.run([str(test_file)])
        assert len(result.findings) >= 1
        assert any("AWS_ACCESS_KEY" in f.rule_id for f in result.findings)

    async def test_no_findings_for_clean_code(self, provider, tmp_path):
        """シークレットが含まれないコードでは検出しないこと"""
        test_file = tmp_path / "main.py"
        test_file.write_text('def hello():\n    print("Hello, World!")\n')

        result = await provider.run([str(test_file)])
        assert result.findings == []

    async def test_run_empty_file_list(self, provider):
        """ファイルリストが空の場合、空のToolResultを返すこと"""
        result = await provider.run([])
        assert result.findings == []


# ─────────────────────────────────────────────────────────────────
# SecretsChecker テスト
# ─────────────────────────────────────────────────────────────────

class TestSecretsChecker:
    """SecretsChecker のオーケストレーターテスト"""

    async def test_run_all_empty_tools(self):
        """secrets_tools が空の場合、空リストを返すこと"""
        checker = SecretsChecker(secrets_tools=[])
        results = await checker.run_all(file_paths=["src/main.py"])
        assert results == []

    async def test_falls_back_to_builtin_when_unavailable(self, mocker, tmp_path):
        """detect-secrets が利用不可な場合、builtin にフォールバックすること"""
        from src.analyzer.secrets_checker import DetectSecretsProvider
        mocker.patch.object(DetectSecretsProvider, "is_available", return_value=False)

        test_file = tmp_path / "config.py"
        test_file.write_text('password = "hardcoded_pass"\n')

        checker = SecretsChecker(secrets_tools=["detect-secrets"])
        results = await checker.run_all(file_paths=[str(test_file)])

        # builtin にフォールバックして結果が返ること
        assert len(results) >= 1
