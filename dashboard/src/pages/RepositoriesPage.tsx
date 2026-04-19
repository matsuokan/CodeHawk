// RepositoriesPage.tsx — リポジトリ管理
import { useState } from "react";
import { useRepositories, useAddRepository, useToggleRepository } from "../api/hooks";

export const RepositoriesPage = () => {
  const { data, isLoading } = useRepositories();
  const addMutation = useAddRepository();
  const toggleMutation = useToggleRepository();

  const [owner, setOwner] = useState("");
  const [name, setName] = useState("");
  const [lang, setLang] = useState("");
  const [formErr, setFormErr] = useState("");

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormErr("");
    if (!owner || !name) {
      setFormErr("オーナーとリポジトリ名は必須です");
      return;
    }
    try {
      await addMutation.mutateAsync({ owner, name, primary_language: lang || undefined });
      setOwner(""); setName(""); setLang("");
    } catch {
      setFormErr("追加に失敗しました。もう一度試してください");
    }
  };

  return (
    <>
      <div className="page-header">
        <h1 className="page-title">📁 リポジトリ</h1>
        <p className="page-subtitle">監視対象リポジトリの管理</p>
      </div>

      <div className="page-body">
        {/* 追加フォーム */}
        <div className="card" style={{ marginBottom: "1.5rem" }}>
          <h3 style={{ marginBottom: "1rem", fontSize: "1rem", fontWeight: 600 }}>
            ➕ リポジトリを追加
          </h3>
          <form onSubmit={handleAdd} style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap" }}>
            <input
              type="text"
              placeholder="owner (例: matsuokan)"
              value={owner}
              onChange={(e) => setOwner(e.target.value)}
              style={{ flex: "1", minWidth: "140px", ...inputStyle }}
              data-testid="repo-owner-input"
            />
            <input
              type="text"
              placeholder="name (例: CodeHawk)"
              value={name}
              onChange={(e) => setName(e.target.value)}
              style={{ flex: "1", minWidth: "140px", ...inputStyle }}
              data-testid="repo-name-input"
            />
            <input
              type="text"
              placeholder="言語 (任意)"
              value={lang}
              onChange={(e) => setLang(e.target.value)}
              style={{ flex: "0 0 120px", ...inputStyle }}
            />
            <button
              className="btn btn-primary"
              type="submit"
              disabled={addMutation.isPending}
              data-testid="repo-add-btn"
            >
              {addMutation.isPending ? "追加中..." : "追加"}
            </button>
          </form>
          {formErr && (
            <p style={{ color: "var(--risk-high)", fontSize: "0.8rem", marginTop: "0.5rem" }}>{formErr}</p>
          )}
        </div>

        {/* リストテーブル */}
        {isLoading ? (
          <div className="skeleton" style={{ height: "200px" }} />
        ) : (
          <div className="table-container">
            <table>
              <thead>
                <tr>
                  <th>リポジトリ</th>
                  <th>言語</th>
                  <th>レビュー数</th>
                  <th>最終レビュー</th>
                  <th>状態</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {data?.items.length === 0 ? (
                  <tr>
                    <td colSpan={6} style={{ textAlign: "center", color: "var(--text-muted)", padding: "3rem" }}>
                      リポジトリが登録されていません
                    </td>
                  </tr>
                ) : (
                  data?.items.map((repo) => (
                    <tr key={repo.id}>
                      <td className="font-mono text-sm">{repo.full_name}</td>
                      <td className="text-sm text-muted">{repo.primary_language ?? "—"}</td>
                      <td className="text-sm">{repo.review_count}</td>
                      <td className="text-xs text-muted">
                        {repo.last_reviewed_at
                          ? new Date(repo.last_reviewed_at).toLocaleDateString("ja-JP")
                          : "—"}
                      </td>
                      <td>
                        <span
                          className="badge"
                          style={{
                            background: repo.enabled ? "rgba(63,185,80,0.15)" : "rgba(139,148,158,0.15)",
                            color: repo.enabled ? "var(--risk-low)" : "var(--text-muted)",
                          }}
                        >
                          {repo.enabled ? "✓ 有効" : "✗ 無効"}
                        </span>
                      </td>
                      <td>
                        <button
                          className={`btn ${repo.enabled ? "btn-danger" : "btn-secondary"}`}
                          onClick={() => toggleMutation.mutate(repo.id)}
                          disabled={toggleMutation.isPending}
                          style={{ fontSize: "0.75rem", padding: "4px 10px" }}
                        >
                          {repo.enabled ? "無効化" : "有効化"}
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );
};

const inputStyle: React.CSSProperties = {
  background: "var(--bg-tertiary)",
  border: "1px solid var(--border-color)",
  borderRadius: "8px",
  padding: "0.5rem 0.75rem",
  color: "var(--text-primary)",
  fontSize: "0.875rem",
  outline: "none",
};
