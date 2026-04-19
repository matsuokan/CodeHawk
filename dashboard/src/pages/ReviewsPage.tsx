// ReviewsPage.tsx — レビュー履歴一覧
import { useState } from "react";
import { Link } from "react-router-dom";
import { useReviews } from "../api/hooks";
import type { RiskLevel } from "../api/types";

const RISK_OPTIONS: { label: string; value: string }[] = [
  { label: "すべて", value: "" },
  { label: "Low",   value: "low" },
  { label: "Medium",value: "medium" },
  { label: "High",  value: "high" },
];

const RiskBadge = ({ level }: { level: RiskLevel }) => (
  <span className={`badge badge-${level}`}>{level.toUpperCase()}</span>
);

export const ReviewsPage = () => {
  const [page, setPage] = useState(1);
  const [riskFilter, setRiskFilter] = useState("");
  const { data, isLoading } = useReviews(page, 20, riskFilter || undefined);

  const totalPages = data ? Math.ceil(data.total / data.per_page) : 1;

  return (
    <>
      <div className="page-header">
        <h1 className="page-title">🔍 レビュー履歴</h1>
        <p className="page-subtitle">AIコードレビューの実行履歴</p>
      </div>

      <div className="page-body">
        {/* フィルター */}
        <div className="flex gap-2" style={{ marginBottom: "1.5rem" }}>
          {RISK_OPTIONS.map((opt) => (
            <button
              key={opt.value}
              className={`btn ${riskFilter === opt.value ? "btn-primary" : "btn-secondary"}`}
              onClick={() => { setRiskFilter(opt.value); setPage(1); }}
            >
              {opt.label}
            </button>
          ))}
        </div>

        {/* テーブル */}
        {isLoading ? (
          <div className="skeleton" style={{ height: "300px" }} />
        ) : (
          <div className="table-container">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>PR</th>
                  <th>リポジトリ</th>
                  <th>リスク</th>
                  <th>コメント</th>
                  <th>セキュリティ</th>
                  <th>プロバイダー</th>
                  <th>日時</th>
                </tr>
              </thead>
              <tbody>
                {data?.items.length === 0 ? (
                  <tr>
                    <td colSpan={8} style={{ textAlign: "center", color: "var(--text-muted)", padding: "3rem" }}>
                      レビューがありません
                    </td>
                  </tr>
                ) : (
                  data?.items.map((r) => (
                    <tr key={r.id}>
                      <td className="font-mono text-sm">#{r.id}</td>
                      <td>
                        <Link to={`/reviews/${r.id}`} className="font-mono">
                          PR #{r.pr_number}
                        </Link>
                      </td>
                      <td className="text-sm text-muted">{r.repo}</td>
                      <td><RiskBadge level={r.risk_level} /></td>
                      <td className="text-sm">{r.total_comments}</td>
                      <td className="text-sm" style={{ color: r.total_security_findings > 0 ? "var(--risk-high)" : "inherit" }}>
                        {r.total_security_findings}
                      </td>
                      <td className="text-xs text-muted font-mono">{r.provider_used ?? "—"}</td>
                      <td className="text-xs text-muted">
                        {new Date(r.started_at).toLocaleString("ja-JP")}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}

        {/* ページネーション */}
        {data && totalPages > 1 && (
          <div className="flex gap-2 items-center" style={{ marginTop: "1.5rem", justifyContent: "center" }}>
            <button
              className="btn btn-secondary"
              disabled={page <= 1}
              onClick={() => setPage((p) => p - 1)}
            >
              ← 前
            </button>
            <span style={{ color: "var(--text-secondary)", fontSize: "0.875rem" }}>
              {page} / {totalPages}
            </span>
            <button
              className="btn btn-secondary"
              disabled={page >= totalPages}
              onClick={() => setPage((p) => p + 1)}
            >
              次 →
            </button>
          </div>
        )}
      </div>
    </>
  );
};
