"""
CodeHawk Tests — Phase 5: Token Optimizer
diffフィルタリング・コンテキストウィンドウ管理のテスト
"""
from __future__ import annotations

import pytest

from src.perf.token_optimizer import (
    _extract_file_path,
    _is_comment_only_hunk,
    _should_skip_file,
    build_context_aware_prompt,
    compute_incremental_diff,
    estimate_tokens,
    filter_diff_for_prompt,
)


# ─────────────────────────────────────────────────────────────────
# テスト用フィクスチャ
# ─────────────────────────────────────────────────────────────────

PYTHON_DIFF = """\
diff --git a/src/auth.py b/src/auth.py
index abc123..def456 100644
--- a/src/auth.py
+++ b/src/auth.py
@@ -10,6 +10,7 @@
 def login(user, password):
+    if not user or not password:
+        raise ValueError("Invalid credentials")
     return db.authenticate(user, password)
"""

TEST_DIFF = """\
diff --git a/tests/test_auth.py b/tests/test_auth.py
index abc..def 100644
--- a/tests/test_auth.py
+++ b/tests/test_auth.py
@@ -5,4 +5,5 @@
+def test_login_empty():
+    assert login("", "") raises ValueError
"""

COMMENT_DIFF = """\
diff --git a/src/utils.py b/src/utils.py
index abc..def 100644
--- a/src/utils.py
+++ b/src/utils.py
@@ -1,3 +1,4 @@
+# This is a new comment
+# Another comment line
 def helper():
     pass
"""


# ─────────────────────────────────────────────────────────────────
# _should_skip_file テスト
# ─────────────────────────────────────────────────────────────────

class TestShouldSkipFile:
    def test_skip_test_file_py(self):
        assert _should_skip_file("tests/test_auth.py", None) is True

    def test_skip_test_file_ts(self):
        assert _should_skip_file("src/auth.test.ts", None) is True

    def test_skip_spec_file(self):
        assert _should_skip_file("components/Button.spec.js", None) is True

    def test_skip_node_modules(self):
        assert _should_skip_file("node_modules/lodash/index.js", None) is True

    def test_skip_lock_file(self):
        assert _should_skip_file("package-lock.json", None) is True

    def test_allow_source_file(self):
        assert _should_skip_file("src/auth.py", None) is False

    def test_allow_main_ts(self):
        assert _should_skip_file("src/main.ts", None) is False

    def test_custom_patterns(self):
        assert _should_skip_file("docs/README.md", ["docs/*"]) is True


# ─────────────────────────────────────────────────────────────────
# filter_diff_for_prompt テスト
# ─────────────────────────────────────────────────────────────────

class TestFilterDiffForPrompt:
    def test_empty_diff_returns_empty(self):
        result, orig, filtered = filter_diff_for_prompt("")
        assert result == ""
        assert orig == 0
        assert filtered == 0

    def test_source_file_kept(self):
        result, orig, filtered = filter_diff_for_prompt(PYTHON_DIFF)
        assert "src/auth.py" in result
        assert filtered > 0

    def test_test_file_removed(self):
        """テストファイルのブロックが除外されること"""
        combined = PYTHON_DIFF + TEST_DIFF
        result, orig, filtered = filter_diff_for_prompt(combined)
        assert "test_auth.py" not in result
        assert "src/auth.py" in result

    def test_returns_original_line_count(self):
        result, orig, filtered = filter_diff_for_prompt(PYTHON_DIFF)
        assert orig == PYTHON_DIFF.count("\n")

    def test_max_lines_respected(self):
        """max_lines を超えないこと"""
        # 大きなdiffを生成
        big_diff = PYTHON_DIFF * 50
        result, orig, filtered = filter_diff_for_prompt(big_diff, max_lines=50)
        assert filtered <= 60  # 多少の余裕を持たせる

    def test_custom_skip_patterns(self):
        """カスタムパターンでスキップできること"""
        result, orig, filtered = filter_diff_for_prompt(
            PYTHON_DIFF, skip_patterns=["src/auth.py"]
        )
        assert "src/auth.py" not in result


# ─────────────────────────────────────────────────────────────────
# build_context_aware_prompt テスト
# ─────────────────────────────────────────────────────────────────

class TestBuildContextAwarePrompt:
    def test_all_components_included(self):
        result = build_context_aware_prompt(
            diff="diff content",
            findings_text="finding 1",
            issues_text="issue 1",
            max_tokens=10000,
        )
        assert "diff content" in result
        assert "finding 1" in result
        assert "issue 1" in result

    def test_empty_components_skipped(self):
        result = build_context_aware_prompt(
            diff="diff content",
            findings_text="",   # 空は除外
            issues_text="",
        )
        assert "diff content" in result
        assert "静的解析結果" not in result

    def test_respects_token_limit(self):
        """トークン上限内に収まること"""
        long_diff = "+" + "x" * 10000  # 10000文字の差分
        result = build_context_aware_prompt(diff=long_diff, max_tokens=500)
        # 上限500トークン = 2000文字以内に収まること
        assert len(result) <= 2500  # 多少のヘッダー文字を考慮

    def test_priority_diff_over_graph(self):
        """diffがgraphより優先されること"""
        result = build_context_aware_prompt(
            diff="critical_diff",
            graph_text="graph_data",
            max_tokens=20,  # 非常に小さいトークン上限
        )
        # diffが含まれていること (graphは落ちてもOK)
        assert "critical_diff" in result


# ─────────────────────────────────────────────────────────────────
# compute_incremental_diff テスト
# ─────────────────────────────────────────────────────────────────

class TestComputeIncrementalDiff:
    def test_empty_previous_returns_full_diff(self):
        result = compute_incremental_diff(PYTHON_DIFF, previous_diff="")
        assert result == PYTHON_DIFF

    def test_unchanged_file_excluded(self):
        """前回と同一のファイルブロックは除外されること"""
        result = compute_incremental_diff(PYTHON_DIFF, previous_diff=PYTHON_DIFF)
        # 同一内容なので差分なし
        assert "src/auth.py" not in result or result.strip() == ""

    def test_new_file_included(self):
        """前回になかったファイルは含まれること"""
        new_block = """\
diff --git a/src/new_feature.py b/src/new_feature.py
index 000..abc 100644
--- /dev/null
+++ b/src/new_feature.py
@@ -0,0 +1,3 @@
+def new_func():
+    pass
"""
        result = compute_incremental_diff(
            PYTHON_DIFF + new_block,
            previous_diff=PYTHON_DIFF,
        )
        assert "new_feature.py" in result

    def test_changed_file_included(self):
        """変更があったファイルは含まれること"""
        modified_diff = PYTHON_DIFF.replace(
            "raise ValueError", "raise TypeError"
        )
        result = compute_incremental_diff(modified_diff, previous_diff=PYTHON_DIFF)
        assert "src/auth.py" in result


# ─────────────────────────────────────────────────────────────────
# estimate_tokens テスト
# ─────────────────────────────────────────────────────────────────

class TestEstimateTokens:
    def test_empty_string(self):
        assert estimate_tokens("") == 0

    def test_4chars_per_token(self):
        """4文字 ≈ 1トークンの推定"""
        text = "a" * 400
        assert estimate_tokens(text) == 100

    def test_reasonable_estimate(self):
        text = "The quick brown fox jumps over the lazy dog"
        tokens = estimate_tokens(text)
        assert 5 < tokens < 20  # 10-11トークン程度が期待値
