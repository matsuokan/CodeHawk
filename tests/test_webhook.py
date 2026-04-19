"""
CodeHawk Tests — Webhook Handler
HMAC-SHA256署名検証・イベントフィルタリング・タスクエンキューのテスト
"""
from __future__ import annotations

import hashlib
import hmac
import json

import pytest

from src.gateway.webhook import verify_signature
from tests.conftest import TEST_WEBHOOK_SECRET, make_signature


# ─────────────────────────────────────────────────────────────────
# verify_signature 単体テスト
# ─────────────────────────────────────────────────────────────────

class TestVerifySignature:
    """HMAC-SHA256署名検証の単体テスト"""

    def test_valid_signature(self):
        """正しい署名が検証を通過すること"""
        payload = b'{"action": "opened"}'
        sig = make_signature(payload, TEST_WEBHOOK_SECRET)
        assert verify_signature(payload, sig, TEST_WEBHOOK_SECRET) is True

    def test_invalid_secret(self):
        """異なるシークレットで生成した署名は拒否されること"""
        payload = b'{"action": "opened"}'
        sig = make_signature(payload, "wrong-secret")
        assert verify_signature(payload, sig, TEST_WEBHOOK_SECRET) is False

    def test_tampered_payload(self):
        """ペイロードが改ざんされた場合は拒否されること"""
        payload = b'{"action": "opened"}'
        sig = make_signature(payload, TEST_WEBHOOK_SECRET)
        tampered = b'{"action": "closed"}'
        assert verify_signature(tampered, sig, TEST_WEBHOOK_SECRET) is False

    def test_missing_sha256_prefix(self):
        """sha256= プレフィックスがない署名は拒否されること"""
        payload = b'{"action": "opened"}'
        raw_sig = hmac.new(
            key=TEST_WEBHOOK_SECRET.encode(),
            msg=payload,
            digestmod=hashlib.sha256,
        ).hexdigest()
        # プレフィックスなし
        assert verify_signature(payload, raw_sig, TEST_WEBHOOK_SECRET) is False

    def test_empty_signature(self):
        """空の署名は拒否されること（タイミング攻撃対策の確認）"""
        payload = b'{"action": "opened"}'
        assert verify_signature(payload, "", TEST_WEBHOOK_SECRET) is False

    def test_wrong_prefix(self):
        """sha1= プレフィックスの署名は拒否されること"""
        payload = b'{"action": "opened"}'
        fake_sig = "sha1=abc123"
        assert verify_signature(payload, fake_sig, TEST_WEBHOOK_SECRET) is False

    def test_timing_safe(self):
        """compare_digest を使用しており、タイミング攻撃に脆弱でないこと"""
        # compare_digest の使用はコードレビューで確認済みだが、
        # 動作として: 同じ長さの異なるHMACを比較してもTrueにならないことを確認
        payload = b'test'
        valid_sig = make_signature(payload, TEST_WEBHOOK_SECRET)
        # ほとんど同じだが最後の1文字が違う
        tampered_sig = valid_sig[:-1] + ("0" if valid_sig[-1] != "0" else "1")
        assert verify_signature(payload, tampered_sig, TEST_WEBHOOK_SECRET) is False


# ─────────────────────────────────────────────────────────────────
# Webhook エンドポイント統合テスト
# ─────────────────────────────────────────────────────────────────

class TestGithubWebhookEndpoint:
    """GitHub Webhook エンドポイントの統合テスト"""

    def test_health_check(self, gateway_client):
        """ヘルスチェックエンドポイントが200を返すこと"""
        resp = gateway_client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["service"] == "codehawk-gateway"

    def test_pr_opened_valid(self, gateway_client, pr_opened_bytes, valid_signature, mock_celery_task):
        """有効なPR openedイベントがタスクをエンキューすること"""
        resp = gateway_client.post(
            "/webhook/github",
            content=pr_opened_bytes,
            headers={
                "X-GitHub-Event": "pull_request",
                "X-Hub-Signature-256": valid_signature,
                "Content-Type": "application/json",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "queued"
        assert data["repo"] == "mdl-systems/CodeHawk"
        assert data["pr_number"] == 42
        assert data["task_id"] == "test-task-uuid-1234"

    def test_invalid_signature_returns_401(self, gateway_client, pr_opened_bytes):
        """無効な署名が401を返すこと（セキュリティ要件）"""
        resp = gateway_client.post(
            "/webhook/github",
            content=pr_opened_bytes,
            headers={
                "X-GitHub-Event": "pull_request",
                "X-Hub-Signature-256": "sha256=invalid_signature_here",
                "Content-Type": "application/json",
            },
        )
        assert resp.status_code == 401

    def test_missing_signature_returns_401(self, gateway_client, pr_opened_bytes):
        """署名ヘッダーなしが401を返すこと"""
        resp = gateway_client.post(
            "/webhook/github",
            content=pr_opened_bytes,
            headers={
                "X-GitHub-Event": "pull_request",
                "Content-Type": "application/json",
                # X-Hub-Signature-256 なし
            },
        )
        assert resp.status_code == 401

    def test_non_pr_event_ignored(self, gateway_client, pr_opened_bytes, valid_signature):
        """pull_request以外のイベントは無視されること"""
        resp = gateway_client.post(
            "/webhook/github",
            content=pr_opened_bytes,
            headers={
                "X-GitHub-Event": "push",  # pushイベント
                "X-Hub-Signature-256": valid_signature,
                "Content-Type": "application/json",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "ignored"

    def test_pr_closed_action_ignored(self, gateway_client, valid_signature):
        """closedアクションは無視されること"""
        payload = {"action": "closed", "pull_request": {"number": 1, "draft": False},
                   "repository": {"full_name": "test/repo"}}
        raw = json.dumps(payload, separators=(",", ":")).encode()
        sig = make_signature(raw, TEST_WEBHOOK_SECRET)

        resp = gateway_client.post(
            "/webhook/github",
            content=raw,
            headers={
                "X-GitHub-Event": "pull_request",
                "X-Hub-Signature-256": sig,
                "Content-Type": "application/json",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "ignored"

    def test_draft_pr_ignored(self, gateway_client, pr_opened_payload):
        """Draft PRは無視されること"""
        pr_opened_payload["pull_request"]["draft"] = True
        raw = json.dumps(pr_opened_payload, separators=(",", ":")).encode()
        sig = make_signature(raw, TEST_WEBHOOK_SECRET)

        resp = gateway_client.post(
            "/webhook/github",
            content=raw,
            headers={
                "X-GitHub-Event": "pull_request",
                "X-Hub-Signature-256": sig,
                "Content-Type": "application/json",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "ignored"

    def test_pr_synchronize_queued(self, gateway_client, pr_opened_payload, mock_celery_task):
        """synchronizeアクションもキューイングされること"""
        pr_opened_payload["action"] = "synchronize"
        raw = json.dumps(pr_opened_payload, separators=(",", ":")).encode()
        sig = make_signature(raw, TEST_WEBHOOK_SECRET)

        resp = gateway_client.post(
            "/webhook/github",
            content=raw,
            headers={
                "X-GitHub-Event": "pull_request",
                "X-Hub-Signature-256": sig,
                "Content-Type": "application/json",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "queued"
