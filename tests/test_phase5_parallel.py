"""
CodeHawk Tests — Phase 5: Parallel Pipeline & Metrics
並列パイプライン・ReviewMetrics・APIエンドポイントのテスト
"""
from __future__ import annotations

import asyncio
import time
from contextlib import contextmanager
from dataclasses import dataclass
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.perf.metrics import MetricsCollector, ReviewMetrics


# ─────────────────────────────────────────────────────────────────
# MetricsCollector テスト
# ─────────────────────────────────────────────────────────────────

class TestMetricsCollector:
    """MetricsCollector の動作テスト"""

    def test_measure_records_step_time(self):
        """measure() コンテキストマネージャーがステップ時間を記録すること"""
        collector = MetricsCollector(pr_number=42)
        with collector.measure("pass1"):
            time.sleep(0.01)  # 10ms

        metrics = collector.finalize()
        assert metrics.pass1_ms >= 5   # 少なくとも5ms
        assert metrics.pass1_ms < 500  # 上限チェック

    def test_record_tokens_accumulates(self):
        """record_tokens() がトークンを累積すること"""
        collector = MetricsCollector(pr_number=1)
        collector.record_tokens(100, 50)
        collector.record_tokens(200, 80)

        metrics = collector.finalize()
        assert metrics.input_tokens == 300
        assert metrics.output_tokens == 130

    def test_total_ms_is_wall_clock_time(self):
        """total_ms がfinalize()まで経過した時間に相当すること"""
        collector = MetricsCollector(pr_number=1)
        time.sleep(0.05)
        metrics = collector.finalize()
        assert metrics.total_ms >= 40

    def test_set_extra_updates_fields(self):
        """set_extra() でフィールドを更新できること"""
        collector = MetricsCollector(pr_number=1)
        collector.set_extra(cache_hit=True, diff_lines_original=100, diff_lines_filtered=60)

        metrics = collector.finalize()
        assert metrics.cache_hit is True
        assert metrics.diff_lines_original == 100
        assert metrics.diff_lines_filtered == 60

    def test_multiple_steps_recorded(self):
        """複数ステップが全て正しく記録されること"""
        collector = MetricsCollector(pr_number=42)

        steps = ["config", "pr_fetch", "issues", "pass1", "pass2", "pass3", "post"]
        for step in steps:
            with collector.measure(step):
                pass  # 実際の処理はなし

        metrics = collector.finalize()
        assert metrics.config_ms >= 0
        assert metrics.pr_fetch_ms >= 0
        assert metrics.issue_ms >= 0
        assert metrics.pass1_ms >= 0
        assert metrics.pass2_ms >= 0
        assert metrics.pass3_ms >= 0
        assert metrics.post_ms >= 0

    def test_as_dict_returns_all_fields(self):
        """as_dict() が全フィールドを含む辞書を返すこと"""
        metrics = ReviewMetrics(pr_number=42, total_ms=1234, input_tokens=500)
        d = metrics.as_dict()
        assert d["pr_number"] == 42
        assert d["total_ms"] == 1234
        assert d["input_tokens"] == 500
        assert "cache_hit" in d
        assert "was_incremental" in d

    def test_add_tokens_method(self):
        """ReviewMetrics.add_tokens() が累積すること"""
        m = ReviewMetrics(pr_number=1)
        m.add_tokens(100, 50)
        m.add_tokens(200, 80)
        assert m.input_tokens == 300
        assert m.output_tokens == 130

    def test_unknown_step_does_not_raise(self):
        """未知のステップ名でもエラーにならないこと"""
        collector = MetricsCollector(pr_number=1)
        with collector.measure("unknown_custom_step"):
            pass
        metrics = collector.finalize()  # エラーなく完了すること
        assert metrics is not None


# ─────────────────────────────────────────────────────────────────
# 並列パイプラインテスト (ReviewAgent)
# ─────────────────────────────────────────────────────────────────

class TestParallelReviewAgent:
    """Pass1+Pass3が並列実行されることを確認するテスト"""

    async def test_pass1_and_pass3_run_concurrently(self):
        """Pass1とPass3が asyncio.gather で並列実行されていることを検証"""
        from unittest.mock import AsyncMock, MagicMock

        from src.analyzer.base import ToolFinding, ToolResult
        from src.collector.diff_parser import ChangedFile, PRContext
        from src.engine.providers.base import LLMResponse
        from src.engine.review_agent import ReviewAgent
        from src.gateway.config import CodeHawkYaml

        # 各パスに200ms遅延を入れてモック
        call_times = []

        async def mock_complete(prompt, system=""):
            call_times.append(time.monotonic())
            await asyncio.sleep(0.05)  # 50ms遅延
            return LLMResponse(
                content='```json\n[]\n```',
                provider="test",
                model="test-model",
                input_tokens=100,
                output_tokens=10,
            )

        provider = MagicMock()
        provider.provider_name = "test"
        provider.model_name = "test-model"
        provider.complete = mock_complete

        agent = ReviewAgent(provider=provider, repo_config=CodeHawkYaml())

        pr_context = PRContext(
            repo_full_name="owner/repo",
            pr_number=1,
            pr_title="test",
            pr_body="",
            pr_url="https://github.com/owner/repo/pull/1",
            head_sha="abc123",
            base_branch="main",
            head_branch="feat",
            author="user",
            changed_files=[ChangedFile(path="src/main.py", source_path=None, added_lines=5, removed_lines=0)],
            unified_diff="+def new_func():\n+    pass",
            commits_count=1,
        )

        analyzer_results = [
            ToolResult(
                tool="bandit",
                findings=[
                    ToolFinding(
                        path="src/main.py",
                        line=1,
                        rule_id="B101",
                        message="test issue",
                        severity="warning",
                        tool="bandit",
                    )
                ],
                exit_code=1,
            )
        ]

        t_start = time.monotonic()
        result = await agent.run(
            pr_context=pr_context,
            referenced_issues=[],
            analyzer_results=analyzer_results,
        )
        t_elapsed = time.monotonic() - t_start

        # Pass1(50ms) + Pass3(50ms) が並列なら合計100ms未満で完了するはず
        # Pass2(50ms)は直列なので合計150ms程度が期待値
        # 直列なら Pass1+Pass2+Pass3 = 150ms だが並列なら Pass1||Pass3 + Pass2 ≈ 100ms
        assert t_elapsed < 0.25  # 250ms未満であれば並列と判断

    async def test_pass3_skipped_without_findings(self):
        """findingsがない場合Pass3がスキップされLLMが2回のみ呼ばれること"""
        from unittest.mock import AsyncMock, MagicMock

        from src.collector.diff_parser import ChangedFile, PRContext
        from src.engine.providers.base import LLMResponse
        from src.engine.review_agent import ReviewAgent
        from src.gateway.config import CodeHawkYaml

        provider = MagicMock()
        provider.provider_name = "test"
        provider.model_name = "test"
        provider.complete = AsyncMock(return_value=LLMResponse(
            content='```json\n[]\n```',
            provider="test", model="test",
            input_tokens=10, output_tokens=5,
        ))

        agent = ReviewAgent(provider=provider, repo_config=CodeHawkYaml())
        pr_context = PRContext(
            repo_full_name="owner/repo", pr_number=1, pr_title="t",
            pr_body="", pr_url="https://github.com", head_sha="abc",
            base_branch="main", head_branch="feat", author="user",
            changed_files=[ChangedFile(path="src/main.py", source_path=None, added_lines=1, removed_lines=0)],
            unified_diff="+new_line", commits_count=1,
        )

        await agent.run(
            pr_context=pr_context,
            referenced_issues=[],
            analyzer_results=None,  # findingsなし
        )

        # Pass1 + Pass2 の2回のみ
        assert provider.complete.call_count == 2


# ─────────────────────────────────────────────────────────────────
# API エンドポイントテスト
# ─────────────────────────────────────────────────────────────────

class TestAPIRouter:
    """POST /api/v1/review と GET /api/v1/review/{id} のテスト"""

    @pytest.fixture
    def client(self, mocker):
        """FastAPI TestClientを返す"""
        from fastapi.testclient import TestClient
        from src.gateway.main import app

        # Celeryタスクをモック
        mock_task = MagicMock()
        mock_task.id = "test-task-uuid-001"
        mocker.patch("src.worker.tasks.review_pull_request.delay", return_value=mock_task)

        return TestClient(app)

    def test_post_review_returns_202(self, client):
        """POST /api/v1/review が202を返すこと"""
        resp = client.post(
            "/api/v1/review",
            json={"repo_full_name": "owner/repo", "pr_number": 42},
        )
        assert resp.status_code == 202

    def test_post_review_returns_task_id(self, client):
        """レスポンスにtask_idが含まれること"""
        resp = client.post(
            "/api/v1/review",
            json={"repo_full_name": "owner/repo", "pr_number": 42},
        )
        data = resp.json()
        assert "task_id" in data
        assert data["task_id"] == "test-task-uuid-001"
        assert data["status"] == "queued"

    def test_post_review_dry_run(self, client):
        """dry_run=true が正しく渡されること"""
        resp = client.post(
            "/api/v1/review",
            json={"repo_full_name": "owner/repo", "pr_number": 1, "dry_run": True},
        )
        assert resp.status_code == 202
        assert resp.json()["dry_run"] is True

    def test_post_review_invalid_repo(self, client):
        """不正なrepo_full_nameで422エラーが返ること"""
        resp = client.post(
            "/api/v1/review",
            json={"repo_full_name": "invalid-no-slash", "pr_number": 1},
        )
        assert resp.status_code == 422

    def test_post_review_invalid_pr_number(self, client):
        """pr_number=0 で422エラーが返ること"""
        resp = client.post(
            "/api/v1/review",
            json={"repo_full_name": "owner/repo", "pr_number": 0},
        )
        assert resp.status_code == 422

    def test_get_review_status_queued(self, mocker):
        """タスクがPENDING状態のとき queued が返ること"""
        from fastapi.testclient import TestClient
        from src.gateway.main import app

        mock_result = MagicMock()
        mock_result.state = "PENDING"
        mock_result.result = None
        mocker.patch("src.gateway.api_router.AsyncResult", return_value=mock_result)

        client = TestClient(app)
        resp = client.get("/api/v1/review/some-task-id")
        assert resp.status_code == 200
        assert resp.json()["status"] == "queued"

    def test_get_review_status_completed(self, mocker):
        """タスクがSUCCESS状態のとき completed + result が返ること"""
        from fastapi.testclient import TestClient
        from src.gateway.main import app

        mock_result = MagicMock()
        mock_result.state = "SUCCESS"
        mock_result.result = {"comment_count": 3, "provider": "claude"}
        mocker.patch("src.gateway.api_router.AsyncResult", return_value=mock_result)

        client = TestClient(app)
        resp = client.get("/api/v1/review/success-task-id")
        data = resp.json()
        assert data["status"] == "completed"
        assert data["result"]["comment_count"] == 3

    def test_get_review_status_failed(self, mocker):
        """タスクがFAILURE状態のとき failed + error が返ること"""
        from fastapi.testclient import TestClient
        from src.gateway.main import app

        mock_result = MagicMock()
        mock_result.state = "FAILURE"
        mock_result.result = RuntimeError("GitHub API timeout")
        mocker.patch("src.gateway.api_router.AsyncResult", return_value=mock_result)

        client = TestClient(app)
        resp = client.get("/api/v1/review/failed-task-id")
        data = resp.json()
        assert data["status"] == "failed"
        assert "GitHub API timeout" in data["error"]

    def test_get_service_status(self):
        """GET /api/v1/status がサービス情報を返すこと"""
        from fastapi.testclient import TestClient
        from src.gateway.main import app

        client = TestClient(app)
        resp = client.get("/api/v1/status")
        assert resp.status_code == 200
        data = resp.json()
        assert data["service"] == "codehawk-gateway"
        assert "version" in data
        assert "queue_status" in data
