# 🦅 CodeHawk

> AI Code Review & Security Check System — Phase 1: Foundation

GitHub PRのWebhookを受信し、Claude APIによるAIコードレビューを自動実行してPRにコメントを投稿するシステムです。

---

## アーキテクチャ

```
GitHub PR → Cloudflare Tunnel → FastAPI Gateway → Redis/Celery → AI Review → PR Comment
```

| Layer | 技術 | 役割 |
|-------|------|------|
| Gateway | FastAPI + uvicorn | Webhook受信・HMAC-SHA256検証 |
| Queue | Redis + Celery | 非同期タスク管理 |
| Collector | httpx + unidiff | PR diff・Issue取得 |
| Engine | Claude API (Anthropic) | AIレビュー実行 |
| Output | GitHub Review API | PRコメント投稿 |
| Tunnel | Cloudflare Tunnel | 外部からのWebhook受信 |

## クイックスタート

### 1. 環境変数の設定

```bash
cp .env.example .env
# .env を編集して各値を入力
```

必要な値:
- `GITHUB_WEBHOOK_SECRET` — GitHubリポジトリのWebhook設定で発行
- `GITHUB_PAT` — `repo` スコープのGitHub Personal Access Token
- `ANTHROPIC_API_KEY` — Anthropic APIキー
- `CLOUDFLARE_TUNNEL_TOKEN` — Cloudflare Zero TrustのトンネルToken

### 2. 起動

```bash
docker compose up -d
```

### 3. ヘルスチェック

```bash
curl http://localhost:8080/health
# {"status":"ok","service":"codehawk-gateway","version":"1.0.0"}
```

### 4. GitHub Webhook設定

1. GitHubリポジトリ → Settings → Webhooks → Add webhook
2. Payload URL: `https://your-tunnel-url.trycloudflare.com/webhook/github`
3. Content type: `application/json`
4. Secret: `.env` の `GITHUB_WEBHOOK_SECRET` と同じ値
5. Events: `Pull requests` のみ選択

### 5. リポジトリ設定 (任意)

レビュー対象リポジトリのルートに `.CodeHawk.yaml` を配置することで動作をカスタマイズできます:

```yaml
language: ja
llm:
  provider: claude
  model: claude-sonnet-4-6
reviews:
  path_filters:
    - "!**/*.md"
```

## 開発

### ローカルセットアップ (uv使用)

```bash
# uvのインストール (未インストールの場合)
curl -LsSf https://astral.sh/uv/install.sh | sh

# 依存関係インストール
uv sync --extra dev

# テスト実行
uv run pytest tests/ -v
```

### テストのみ実行

```bash
# 全テスト
pytest tests/ -v

# 特定テスト
pytest tests/test_webhook.py -v
pytest tests/test_diff_parser.py -v
pytest tests/test_providers.py -v
```

## フェーズ計画

| フェーズ | 状態 | 内容 |
|---------|------|------|
| Phase 1: Foundation | ✅ **現在** | Webhook + Claude API + PRコメント |
| Phase 2: Analysis Engine | ⏳ 予定 | サンドボックス + Linter/SAST + AST + Ollama |
| Phase 3: Intelligence | ⏳ 予定 | pgvector学習 + チャットIF + Discord通知 |
| Phase 4: SaaS Ready | ⏳ 予定 | マルチテナント + Webダッシュボード + GitHub App |

## ライセンス

Confidential — mdl-systems Infrastructure Team
