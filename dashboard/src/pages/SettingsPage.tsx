// SettingsPage.tsx — プラン・使用量・Webhook設定・YAML設定プレビュー
import { useState } from "react";
import { useUsage, useWebhookSecret, useConfigYaml } from "../api/hooks";
import type { PlanTier } from "../api/types";

// ── プランごとの制限値 ────────────────────────────────────────────
const PLAN_LIMITS: Record<PlanTier, { prs: number; repos: number; members: number }> = {
  free:       { prs: 50,   repos: 5,   members: 1  },
  pro:        { prs: 500,  repos: 20,  members: 1  },
  team:       { prs: 2000, repos: 100, members: 25 },
  enterprise: { prs: -1,   repos: -1,  members: -1 },
};

const PLAN_PRICES: Record<PlanTier, string> = {
  free:       "無料",
  pro:        "$24/月",
  team:       "$99/月",
  enterprise: "お問い合わせ",
};

// ── 使用量ゲージ ──────────────────────────────────────────────────
const UsageBar = ({ label, used, limit }: { label: string; used: number; limit: number }) => {
  if (limit < 0) return null; // 無制限は非表示
  const pct = Math.min((used / limit) * 100, 100);
  const cls = pct < 60 ? "safe" : pct < 85 ? "warn" : "danger";
  return (
    <div style={{ marginBottom: "0.75rem" }}>
      <div className="flex justify-between" style={{ fontSize: "0.85rem", marginBottom: "0.25rem" }}>
        <span style={{ color: "var(--text-secondary)" }}>{label}</span>
        <span className="font-mono" style={{ color: "var(--text-primary)" }}>
          {used} / {limit}
          <span style={{ marginLeft: "0.5rem", color: "var(--text-muted)", fontSize: "0.75rem" }}>
            {pct.toFixed(1)}%
          </span>
        </span>
      </div>
      <div className="usage-bar">
        <div className={`usage-bar-fill ${cls}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
};

// ── コピーボタン ──────────────────────────────────────────────────
const CopyButton = ({ text }: { text: string }) => {
  const [copied, setCopied] = useState(false);
  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // fallback
    }
  };
  return (
    <button
      className="btn btn-secondary"
      onClick={handleCopy}
      style={{ fontSize: "0.75rem", padding: "4px 10px" }}
      data-testid="copy-btn"
    >
      {copied ? "✓ コピー済み" : "📋 コピー"}
    </button>
  );
};

export const SettingsPage = () => {
  const { data: usage, isLoading: usageLoading } = useUsage();
  const { data: webhookData, isLoading: webhookLoading } = useWebhookSecret();
  const { data: yamlData, isLoading: yamlLoading } = useConfigYaml();

  const plan = (usage?.plan ?? "free") as PlanTier;
  const limits = PLAN_LIMITS[plan];

  return (
    <>
      <div className="page-header">
        <h1 className="page-title">⚙️ 設定</h1>
        <p className="page-subtitle">プラン・使用量・Webhook設定</p>
      </div>

      <div className="page-body">
        {/* ── プランカード ── */}
        <div className="card" style={{ marginBottom: "1.5rem" }}>
          <div className="flex items-center justify-between" style={{ marginBottom: "1.25rem" }}>
            <h3 style={{ fontSize: "1.1rem", fontWeight: 700 }}>プラン</h3>
            <span
              className="badge"
              style={{
                background: "linear-gradient(135deg, var(--accent), #a5c8ff)",
                color: "#0d1117",
                fontSize: "0.8rem",
                padding: "4px 12px",
              }}
            >
              {plan.toUpperCase()} — {PLAN_PRICES[plan]}
            </span>
          </div>

          {usageLoading ? (
            <div className="skeleton" style={{ height: "120px" }} />
          ) : (
            <>
              <UsageBar
                label="PRレビュー"
                used={usage?.prs_reviewed ?? 0}
                limit={limits.prs}
              />
              <UsageBar
                label="リポジトリ"
                used={0}
                limit={limits.repos}
              />
              <UsageBar
                label="メンバー"
                used={1}
                limit={limits.members}
              />
              {usage && (
                <p style={{ fontSize: "0.75rem", color: "var(--text-muted)", marginTop: "0.5rem" }}>
                  リセット日: {new Date(usage.reset_at).toLocaleDateString("ja-JP")}
                </p>
              )}
            </>
          )}

          {plan === "free" && (
            <div style={{ marginTop: "1rem" }}>
              <button className="btn btn-primary" style={{ opacity: 0.6, cursor: "not-allowed" }} disabled>
                🚀 アップグレード → (準備中)
              </button>
            </div>
          )}
        </div>

        {/* ── Webhook設定 ── */}
        <div className="card" style={{ marginBottom: "1.5rem" }}>
          <h3 style={{ fontSize: "1rem", fontWeight: 600, marginBottom: "1rem" }}>🔗 Webhook設定</h3>
          {webhookLoading ? (
            <div className="skeleton" style={{ height: "80px" }} />
          ) : (
            <>
              <div style={{ marginBottom: "0.75rem" }}>
                <label style={{ fontSize: "0.8rem", color: "var(--text-muted)", display: "block", marginBottom: "0.25rem" }}>
                  Webhook URL
                </label>
                <div className="flex gap-2 items-center">
                  <code
                    style={{
                      flex: 1,
                      background: "var(--bg-tertiary)",
                      padding: "0.5rem 0.75rem",
                      borderRadius: "6px",
                      fontSize: "0.85rem",
                      color: "var(--accent)",
                      wordBreak: "break-all",
                    }}
                    data-testid="webhook-url"
                  >
                    {webhookData?.webhook_url ?? "—"}
                  </code>
                  <CopyButton text={webhookData?.webhook_url ?? ""} />
                </div>
              </div>

              <div>
                <label style={{ fontSize: "0.8rem", color: "var(--text-muted)", display: "block", marginBottom: "0.25rem" }}>
                  Webhook Secret
                </label>
                <div className="flex gap-2 items-center">
                  <code
                    style={{
                      flex: 1,
                      background: "var(--bg-tertiary)",
                      padding: "0.5rem 0.75rem",
                      borderRadius: "6px",
                      fontSize: "0.85rem",
                      color: "var(--text-secondary)",
                    }}
                    data-testid="webhook-secret"
                  >
                    {webhookData?.masked_secret ?? "—"}
                  </code>
                  <CopyButton text={webhookData?.masked_secret ?? ""} />
                </div>
              </div>
            </>
          )}
        </div>

        {/* ── .CodeHawk.yaml プレビュー ── */}
        <div className="card">
          <h3 style={{ fontSize: "1rem", fontWeight: 600, marginBottom: "1rem" }}>📄 .CodeHawk.yaml 設定テンプレート</h3>
          <p style={{ fontSize: "0.8rem", color: "var(--text-muted)", marginBottom: "0.75rem" }}>
            以下の内容をリポジトリのルートに <code>.CodeHawk.yaml</code> として配置してください
          </p>
          {yamlLoading ? (
            <div className="skeleton" style={{ height: "200px" }} />
          ) : (
            <div style={{ position: "relative" }}>
              <pre
                className="font-mono"
                style={{
                  background: "var(--bg-tertiary)",
                  padding: "1rem",
                  borderRadius: "8px",
                  fontSize: "0.8rem",
                  lineHeight: 1.7,
                  color: "var(--text-primary)",
                  overflow: "auto",
                  maxHeight: "400px",
                }}
                data-testid="yaml-preview"
              >
                {yamlData?.yaml_content ?? ""}
              </pre>
              <div style={{ position: "absolute", top: "8px", right: "8px" }}>
                <CopyButton text={yamlData?.yaml_content ?? ""} />
              </div>
            </div>
          )}
        </div>
      </div>
    </>
  );
};
