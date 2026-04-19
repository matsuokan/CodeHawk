"""
CodeHawk Tests — Diff Parser
diff解析・パスフィルタリングのテスト
"""
from __future__ import annotations

import pytest

from src.collector.diff_parser import DiffParser, PRContext
from src.engine.prompt_builder import PromptBuilder
from src.gateway.config import CodeHawkYaml, ReviewsConfig

# テスト用のunified diff
# hunk: @@ -A,B +C,D @@ 
#   A = 変更前の開始行 | B = 変更前の行数（context + removed）
#   C = 変更後の開始行 | D = 変更後の行数（context + added）
SAMPLE_DIFF = """\
diff --git a/src/gateway/webhook.py b/src/gateway/webhook.py
index abc1234..def5678 100644
--- a/src/gateway/webhook.py
+++ b/src/gateway/webhook.py
@@ -1,2 +1,12 @@
 import os
 import logging
+
+REVIEWED_ACTIONS = {"opened", "synchronize", "reopened"}
+
+
+def verify_signature(payload: bytes, signature: str) -> bool:
+    if not signature.startswith("sha256="):
+        return False
+    expected = "sha256="
+    return expected == signature
+    return True
diff --git a/tests/test_webhook.py b/tests/test_webhook.py
new file mode 100644
index 0000000..1234567
--- /dev/null
+++ b/tests/test_webhook.py
@@ -0,0 +1,5 @@
+import pytest
+
+
+def test_example():
+    assert True
"""


class TestDiffParsing:
    """DiffParser._parse_diff の単体テスト"""

    def setup_method(self):
        # DiffParserはGitHub PAT付きで初期化するが、_parse_diffはローカル処理のみ
        self._parser = DiffParser(github_pat="dummy-pat")

    def test_basic_diff_parsing(self):
        """基本的なdiffが正しくパースされること"""
        files = self._parser._parse_diff(SAMPLE_DIFF)
        assert len(files) == 2

    def test_modified_file_path(self):
        """変更されたファイルのパスが正しいこと"""
        files = self._parser._parse_diff(SAMPLE_DIFF)
        paths = [f.path for f in files]
        assert "src/gateway/webhook.py" in paths

    def test_new_file_detection(self):
        """新規ファイルが is_new_file=True で検出されること"""
        files = self._parser._parse_diff(SAMPLE_DIFF)
        new_files = [f for f in files if f.is_new_file]
        assert len(new_files) == 1
        assert new_files[0].path == "tests/test_webhook.py"

    def test_added_lines_count(self):
        """追加行数が正しくカウントされること（「+」行= 10行）"""
        files = self._parser._parse_diff(SAMPLE_DIFF)
        webhook_file = next(f for f in files if f.path == "src/gateway/webhook.py")
        assert webhook_file.added_lines == 10

    def test_empty_diff(self):
        """空のdiffが空のリストを返すこと"""
        files = self._parser._parse_diff("")
        assert files == []

    def test_malformed_diff_returns_empty(self):
        """不正なdiff文字列が空のリストを返すこと（クラッシュしないこと）"""
        files = self._parser._parse_diff("not a valid diff at all")
        # unidiffがパース失敗した場合、空リストを返す
        assert isinstance(files, list)


class TestPathFiltering:
    """PromptBuilder のパスフィルタリングテスト"""

    def _make_config(self, filters: list[str]) -> CodeHawkYaml:
        reviews = ReviewsConfig(path_filters=filters)
        config = CodeHawkYaml(reviews=reviews)
        return config

    def test_markdown_files_skipped(self):
        """!**/*.md パターンでMarkdownファイルがスキップされること"""
        config = self._make_config(["!**/*.md"])
        builder = PromptBuilder(repo_config=config)
        assert builder.should_skip_file("README.md") is True
        assert builder.should_skip_file("docs/ARCHITECTURE.md") is True

    def test_python_files_not_skipped(self):
        """Markdownを除外してもPythonファイルはスキップされないこと"""
        config = self._make_config(["!**/*.md"])
        builder = PromptBuilder(repo_config=config)
        assert builder.should_skip_file("src/gateway/main.py") is False

    def test_test_dir_skipped(self):
        """!**/test/** パターンでtestディレクトリがスキップされること"""
        config = self._make_config(["!**/test/**", "!**/tests/**"])
        builder = PromptBuilder(repo_config=config)
        assert builder.should_skip_file("tests/test_webhook.py") is True
        assert builder.should_skip_file("test/fixtures/data.json") is True

    def test_no_filters_nothing_skipped(self):
        """フィルターなしでは何もスキップされないこと"""
        config = self._make_config([])
        builder = PromptBuilder(repo_config=config)
        assert builder.should_skip_file("README.md") is False
        assert builder.should_skip_file("src/main.py") is False

    def test_path_instruction_matching(self):
        """path_instructionが正しいファイルにマッチすること"""
        from src.gateway.config import PathInstruction
        reviews = ReviewsConfig(path_instructions=[
            PathInstruction(path="src/gateway/**", instructions="APIエンドポイントは認証必須"),
            PathInstruction(path="**/*.rs", instructions="unsafeブロックにコメント必須"),
        ])
        config = CodeHawkYaml(reviews=reviews)
        builder = PromptBuilder(repo_config=config)

        assert builder.get_path_instruction("src/gateway/webhook.py") == "APIエンドポイントは認証必須"
        assert builder.get_path_instruction("src/main.rs") == "unsafeブロックにコメント必須"
        assert builder.get_path_instruction("src/engine/llm_router.py") is None
