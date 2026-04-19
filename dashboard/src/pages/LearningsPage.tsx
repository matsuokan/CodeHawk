// LearningsPage.tsx — チーム学習ルール管理
import { useState } from "react";
import { useLearnings, useAddLearning, useDeleteLearning } from "../api/hooks";

const LANGUAGE_OPTIONS = [
  { value: "",            label: "すべて" },
  { value: "python",      label: "Python" },
  { value: "javascript",  label: "JavaScript" },
  { value: "typescript",  label: "TypeScript" },
  { value: "go",          label: "Go" },
  { value: "rust",        label: "Rust" },
  { value: "java",        label: "Java" },
  { value: "all",         label: "全言語共通" },
];

export const LearningsPage = () => {
  const [langFilter, setLangFilter] = useState("");
  const { data, isLoading } = useLearnings(langFilter || undefined);
  const addMutation = useAddLearning();
  const deleteMutation = useDeleteLearning();

  // 追加フォーム
  const [showAdd, setShowAdd] = useState(false);
  const [ruleText, setRuleText] = useState("");
  const [ruleLang, setRuleLang] = useState("all");
  const [ruleContext, setRuleContext] = useState("");
  const [formErr, setFormErr] = useState("");

  // 削除確認
  const [deleteId, setDeleteId] = useState<number | null>(null);

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormErr("");
    if (!ruleText.trim()) {
      setFormErr("ルールテキストは必須です");
      return;
    }
    try {
      await addMutation.mutateAsync({
        rule_text: ruleText.trim(),
        language: ruleLang,
        context: ruleContext.trim(),
      });
      setRuleText(""); setRuleContext(""); setShowAdd(false);
    } catch {
      setFormErr("追加に失敗しました");
    }
  };

  const handleDelete = async (id: number) => {
    try {
      await deleteMutation.mutateAsync(id);
    } catch {
      // 楽観的UIでカバー
    }
    setDeleteId(null);
  };

  return (
    <>
      <div className="page-header">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="page-title">🧠 チーム学習ルール</h1>
            <p className="page-subtitle">レビューに反映される学習済みルールの管理</p>
          </div>
          <button
            className="btn btn-primary"
            onClick={() => setShowAdd(!showAdd)}
            data-testid="add-learning-btn"
          >
            {showAdd ? "✕ 閉じる" : "+ 手動追加"}
          </button>
        </div>
      </div>

      <div className="page-body">
        {/* 追加フォーム */}
        {showAdd && (
          <div className="card" style={{ marginBottom: "1.5rem" }}>
            <h3 style={{ fontSize: "1rem", fontWeight: 600, marginBottom: "1rem" }}>📝 ルールを追加</h3>
            <form onSubmit={handleAdd}>
              <div style={{ marginBottom: "0.75rem" }}>
                <label style={{ fontSize: "0.8rem", color: "var(--text-muted)", display: "block", marginBottom: "0.25rem" }}>
                  ルールテキスト *
                </label>
                <textarea
                  value={ruleText}
                  onChange={(e) => setRuleText(e.target.value)}
                  placeholder="例: SQLはパラメータ化クエリを使用すること"
                  rows={3}
                  data-testid="learning-rule-input"
                  style={{
                    width: "100%",
                    background: "var(--bg-tertiary)",
                    color: "var(--text-primary)",
                    border: "1px solid var(--border-color)",
                    borderRadius: "8px",
                    padding: "0.5rem 0.75rem",
                    fontSize: "0.875rem",
                    resize: "vertical",
                    outline: "none",
                    fontFamily: "inherit",
                  }}
                />
              </div>

              <div className="flex gap-4" style={{ marginBottom: "0.75rem" }}>
                <div style={{ flex: 1 }}>
                  <label style={{ fontSize: "0.8rem", color: "var(--text-muted)", display: "block", marginBottom: "0.25rem" }}>
                    対象言語
                  </label>
                  <select
                    value={ruleLang}
                    onChange={(e) => setRuleLang(e.target.value)}
                    data-testid="learning-lang-select"
                    style={{
                      width: "100%",
                      background: "var(--bg-tertiary)",
                      color: "var(--text-primary)",
                      border: "1px solid var(--border-color)",
                      borderRadius: "8px",
                      padding: "0.5rem 0.75rem",
                      fontSize: "0.875rem",
                      outline: "none",
                    }}
                  >
                    {LANGUAGE_OPTIONS.filter((o) => o.value !== "").map((opt) => (
                      <option key={opt.value} value={opt.value}>{opt.label}</option>
                    ))}
                  </select>
                </div>
                <div style={{ flex: 2 }}>
                  <label style={{ fontSize: "0.8rem", color: "var(--text-muted)", display: "block", marginBottom: "0.25rem" }}>
                    コンテキスト（任意）
                  </label>
                  <input
                    type="text"
                    value={ruleContext}
                    onChange={(e) => setRuleContext(e.target.value)}
                    placeholder="例: セキュリティポリシー"
                    style={{
                      width: "100%",
                      background: "var(--bg-tertiary)",
                      color: "var(--text-primary)",
                      border: "1px solid var(--border-color)",
                      borderRadius: "8px",
                      padding: "0.5rem 0.75rem",
                      fontSize: "0.875rem",
                      outline: "none",
                    }}
                  />
                </div>
              </div>

              <div className="flex gap-2 items-center">
                <button className="btn btn-primary" type="submit" disabled={addMutation.isPending}>
                  {addMutation.isPending ? "追加中..." : "追加"}
                </button>
                {formErr && <span style={{ color: "var(--risk-high)", fontSize: "0.8rem" }}>{formErr}</span>}
              </div>
            </form>
          </div>
        )}

        {/* フィルター */}
        <div className="flex gap-2" style={{ marginBottom: "1.5rem" }}>
          {LANGUAGE_OPTIONS.map((opt) => (
            <button
              key={opt.value}
              className={`btn ${langFilter === opt.value ? "btn-primary" : "btn-secondary"}`}
              onClick={() => setLangFilter(opt.value)}
            >
              {opt.label}
            </button>
          ))}
        </div>

        {/* ルール一覧 */}
        {isLoading ? (
          <div className="skeleton" style={{ height: "200px" }} />
        ) : !data || data.items.length === 0 ? (
          <div className="card" style={{ textAlign: "center", padding: "3rem", color: "var(--text-muted)" }}>
            <div style={{ fontSize: "3rem", marginBottom: "1rem" }}>📚</div>
            <p>学習ルールがありません</p>
            <p style={{ fontSize: "0.85rem", marginTop: "0.5rem" }}>
              「手動追加」ボタンからルールを登録するか、レビュー結果から自動学習されます
            </p>
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
            {data.items.map((item) => (
              <div
                key={item.id}
                className="card"
                style={{ padding: "1rem 1.25rem", display: "flex", alignItems: "flex-start", gap: "1rem" }}
              >
                <div style={{ flex: 1 }}>
                  <p style={{ fontSize: "0.95rem", lineHeight: 1.6, color: "var(--text-primary)" }}>
                    {item.rule_text}
                  </p>
                  <div className="flex gap-4 items-center" style={{ marginTop: "0.5rem" }}>
                    <span
                      className="badge"
                      style={{
                        background: item.language === "all" ? "rgba(88,166,255,0.12)" : "rgba(63,185,80,0.12)",
                        color: item.language === "all" ? "var(--accent)" : "var(--risk-low)",
                      }}
                    >
                      {item.language === "all" ? "全言語" : item.language}
                    </span>
                    <span style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
                      使用 {item.usage_count}回
                    </span>
                    <span style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
                      追加: {new Date(item.created_at).toLocaleDateString("ja-JP")}
                    </span>
                    {item.context && (
                      <span style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
                        📎 {item.context}
                      </span>
                    )}
                  </div>
                </div>

                {/* 削除ボタン */}
                {deleteId === item.id ? (
                  <div className="flex gap-2">
                    <button
                      className="btn btn-danger"
                      onClick={() => handleDelete(item.id)}
                      disabled={deleteMutation.isPending}
                      style={{ fontSize: "0.75rem", padding: "4px 10px" }}
                    >
                      確認
                    </button>
                    <button
                      className="btn btn-secondary"
                      onClick={() => setDeleteId(null)}
                      style={{ fontSize: "0.75rem", padding: "4px 10px" }}
                    >
                      取消
                    </button>
                  </div>
                ) : (
                  <button
                    className="btn btn-secondary"
                    onClick={() => setDeleteId(item.id)}
                    style={{ fontSize: "0.75rem", padding: "4px 10px", flexShrink: 0 }}
                    data-testid={`delete-learning-${item.id}`}
                  >
                    🗑
                  </button>
                )}
              </div>
            ))}
          </div>
        )}

        {/* 総件数 */}
        {data && data.total > 0 && (
          <p style={{ marginTop: "1rem", fontSize: "0.8rem", color: "var(--text-muted)", textAlign: "center" }}>
            全 {data.total} 件
          </p>
        )}
      </div>
    </>
  );
};
