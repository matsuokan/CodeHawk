# AGENTS.md — CodeHawk マルチAIエージェント開発仕様

このドキュメントは、CodeHawkをAIエージェントを用いて開発する際のスコープ防衛仕様を定義する。
複数のAIエージェントが並行して作業する場合、このドキュメントの制約に従うこと。

---

## 設計原則（全エージェント共通）

1. **応急処置禁止・根本修正のみ**: 全ての修正は根本原因の解決であること。回避策（ワークアラウンド）の実装は禁止。
2. **YAGNI**: 現フェーズで必要なもののみ実装。ただしインターフェースは拡張性を考慮して設計。
3. **Provider Pattern**: LLM・ツール・通知等、全てプラガブルなアダプターパターンで実装。
4. **Zero Trust**: 全ての入力を検証、全ての実行を分離。
5. **Observability First**: 全レイヤーに構造化ログ（logging モジュール使用）とメトリクスを埋め込むこと。

---

## レイヤー別スコープ定義

### ✅ 自由に変更可能
- `prompts/` — Jinja2プロンプトテンプレート
- `tests/` — テストコード・フィクスチャ
- `docs/` — ドキュメント

### ⚠️ レイヤー責任者の承認が必要
| レイヤー | パス | 責任範囲 |
|---------|------|---------|
| Gateway | `src/gateway/` | Webhook受信・HMAC検証・設定ロード・OAuth・REST API |
| Worker | `src/worker/` | Celeryタスク・パイプライン実行 |
| Collector | `src/collector/` | diff取得・Issue取得 |
| Engine | `src/engine/` | LLMプロバイダー・プロンプト構築・レビュー実行 |
| Output | `src/output/` | GitHub投稿・フォーマット |
| Platform | `src/platform/` | Gitプラットフォーム抽象化・GitHub/GitLab/Bitbucket |

### 🔒 FROZEN — 変更禁止（変更は設計レビュー必須）
| ファイル/項目 | 理由 |
|-------------|------|
| `src/engine/providers/base.py` の `BaseLLMProvider` インターフェース | 全プロバイダーが依存 |
| `src/gateway/config.py` の `CodeHawkYaml` スキーマ | `.CodeHawk.yaml`の後方互換性 |
| `src/collector/diff_parser.py` の `PRContext` / `ChangedFile` データクラス | 全レイヤーが依存 |
| `src/engine/review_agent.py` の `ReviewResult` / `InlineComment` データクラス | Output層が依存 |
| `src/platform/base.py` の `GitPlatform` インターフェース | 全プラットフォームが依存 |
| `docker-compose.yml` のネットワーク名・サービス名 | 外部依存（Cloudflare設定等）に影響 |

---

## フェーズ別実装可能範囲

| フェーズ | 状態 | 実装可能範囲 |
|---------|------|------------|
| Phase 1 | ✅ done | Gateway, Worker, Collector(diff/issue), Engine(Claude), Output |
| Phase 2 | ✅ done | `src/analyzer/`, Linter/SAST, SecretsChecker, Ollama, 3パスレビュー |
| Phase 3 | ✅ done | `src/knowledge/`, Discord通知, @codehawk チャット |
| Phase 4 | ✅ done | `src/saas/`, GitHub App OAuth, マルチテナント, レートリミット |
| Phase 5 | ✅ done | 並列化, DiffCache/ReviewCache, トークン最適化, MetricsCollector |
| Phase 6 | ✅ done | Webダッシュボード(React+TS), REST API, Settings, Learnings, `src/platform/` |
| Phase 7 | 🔲 next | GitLab本実装, Stripe課金, Bitbucket拡張, WebSocket通知 |

---

## コーディング規約

```python
# ✅ 良い例: プロバイダーは必ずBaseLLMProviderを継承
class NewProvider(BaseLLMProvider):
    async def complete(self, prompt: str, system: str = "") -> LLMResponse: ...

# ❌ 悪い例: 直接anthropicクライアントを呼び出す
anthropic_client.messages.create(...)  # engine/providers/claude.py の外では禁止

# ✅ 良い例: 環境変数はSettingsクラス経由
settings = get_settings()
api_key = settings.anthropic_api_key

# ❌ 悪い例: 環境変数を直接取得
api_key = os.environ["ANTHROPIC_API_KEY"]  # gateway/config.py の外では使わない
```

---

## PR・コミットルール

- コミットメッセージ: `feat(layer): description` 形式 (e.g., `feat(engine): add Ollama provider`)
- レイヤー境界を跨ぐ変更は1PRにまとめないこと
- FROZENファイルの変更は必ず `breaking:` プレフィックスを付けること
