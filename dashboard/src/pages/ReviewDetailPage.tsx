// ReviewDetailPage.tsx — レビュー詳細
import { useParams, Link } from "react-router-dom";
import { useReviewDetail } from "../api/hooks";
import type { CommentSeverity } from "../api/types";

const SeverityColor: Record<CommentSeverity, string> = {
  error:      "var(--risk-high)",
  warning:    "var(--risk-medium)",
  suggestion: "var(--accent)",
  info:       "var(--text-secondary)",
};

export const ReviewDetailPage = () => {
  const { id } = useParams<{ id: string }>();
  const reviewId = parseInt(id ?? "0", 10);
  const { data, isLoading, error } = useReviewDetail(reviewId);

  if (isLoading) {
    return (
      <div className="page-body">
        <div className="skeleton" style={{ height: "400px", borderRadius: "16px" }} />
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="page-body" style={{ textAlign: "center", paddingTop: "4rem" }}>
        <div style={{ fontSize: "3rem" }}>😔</div>
        <h2 style={{ marginTop: "1rem" }}>レビューが見つかりません</h2>
        <Link to="/reviews" className="btn btn-secondary" style={{ display: "inline-flex", marginTop: "1rem" }}>
          ← 一覧に戻る
        </Link>
      </div>
    );
  }

  return (
    <>
      <div className="page-header">
        <div className="flex items-center gap-4">
          <Link to="/reviews" style={{ color: "var(--text-muted)", fontSize: "0.875rem" }}>
            ← レビュー一覧
          </Link>
        </div>
        <h1 className="page-title" style={{ marginTop: "0.5rem" }}>
          PR #{data.pr_number}
          <span className="font-mono" style={{ fontSize: "1rem", color: "var(--text-muted)", marginLeft: "0.75rem" }}>
            {data.repo}
          </span>
        </h1>
        <p className="page-subtitle">
          {new Date(data.started_at).toLocaleString("ja-JP")} ·{" "}
          {data.provider_used ?? "—"} ·{" "}
          {data.duration_ms ? `${(data.duration_ms / 1000).toFixed(1)}s` : "—"}
        </p>
      </div>

      <div className="page-body">
        {/* サマリー */}
        {data.summary_text && (
          <div className="card" style={{ marginBottom: "1.5rem" }}>
            <h3 style={{ marginBottom: "0.75rem", fontSize: "1rem", fontWeight: 600 }}>📝 レビューサマリー</h3>
            <p style={{ color: "var(--text-secondary)", lineHeight: 1.8, whiteSpace: "pre-wrap" }}>
              {data.summary_text}
            </p>
          </div>
        )}

        {/* トークン消費 */}
        <div className="kpi-grid" style={{ marginBottom: "1.5rem" }}>
          {[
            { icon: "💬", label: "コメント数", value: data.total_comments },
            { icon: "🔒", label: "セキュリティ指摘", value: data.total_security_findings },
            { icon: "📥", label: "入力トークン", value: data.input_tokens.toLocaleString() },
            { icon: "📤", label: "出力トークン", value: data.output_tokens.toLocaleString() },
          ].map((k) => (
            <div key={k.label} className="kpi-card">
              <div style={{ fontSize: "1.2rem" }}>{k.icon}</div>
              <div className="kpi-value" style={{ fontSize: "1.5rem" }}>{k.value}</div>
              <div className="kpi-label">{k.label}</div>
            </div>
          ))}
        </div>

        {/* インラインコメント */}
        <div className="card">
          <h3 style={{ marginBottom: "1rem", fontSize: "1rem", fontWeight: 600 }}>
            🗨 インラインコメント ({data.comments.length})
          </h3>
          {data.comments.length === 0 ? (
            <p style={{ color: "var(--text-muted)", textAlign: "center", padding: "2rem" }}>
              コメントはありません
            </p>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
              {data.comments.map((c) => (
                <div
                  key={c.id}
                  style={{
                    background: "var(--bg-tertiary)",
                    border: `1px solid ${SeverityColor[c.severity]}30`,
                    borderLeft: `3px solid ${SeverityColor[c.severity]}`,
                    borderRadius: "8px",
                    padding: "0.875rem 1rem",
                  }}
                >
                  {c.file_path && (
                    <div className="font-mono text-xs" style={{ color: "var(--text-muted)", marginBottom: "0.35rem" }}>
                      {c.file_path}{c.line_number ? `:${c.line_number}` : ""}
                    </div>
                  )}
                  <p style={{ color: "var(--text-primary)", lineHeight: 1.7 }}>{c.body}</p>
                  {c.suggestion && (
                    <div
                      style={{
                        marginTop: "0.5rem",
                        padding: "0.5rem 0.75rem",
                        background: "rgba(88,166,255,0.08)",
                        borderRadius: "6px",
                        fontSize: "0.85rem",
                        color: "var(--accent)",
                      }}
                    >
                      💡 {c.suggestion}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </>
  );
};
