// DashboardPage.tsx — メインダッシュボード
// KPIカード・リスクドーナツ・使用量ゲージ・最近のレビュー
import { Link } from "react-router-dom";
import { PieChart, Pie, Cell, Tooltip, ResponsiveContainer } from "recharts";
import { useStats, useUsage, useReviews } from "../api/hooks";
import type { RiskLevel } from "../api/types";

// ── KPIカード ────────────────────────────────────────────────────
const KpiCard = ({
  label,
  value,
  color,
  icon,
}: {
  label: string;
  value: string | number;
  color?: string;
  icon: string;
}) => (
  <div className="kpi-card">
    <div style={{ fontSize: "1.5rem" }}>{icon}</div>
    <div className="kpi-value" style={color ? { color } : undefined}>
      {value}
    </div>
    <div className="kpi-label">{label}</div>
  </div>
);

// ── リスクバッジ ─────────────────────────────────────────────────
const RiskBadge = ({ level }: { level: RiskLevel }) => (
  <span className={`badge badge-${level}`}>
    {level === "low" && "✓ "}
    {level === "medium" && "⚠ "}
    {level === "high" && "⚡ "}
    {level === "critical" && "🚨 "}
    {level.toUpperCase()}
  </span>
);

// ── 使用量ゲージ ─────────────────────────────────────────────────
const UsageGauge = () => {
  const { data, isLoading } = useUsage();

  if (isLoading || !data) {
    return <div className="skeleton" style={{ height: "120px" }} />;
  }

  const pct = data.limit < 0 ? 0 : Math.min((data.prs_reviewed / data.limit) * 100, 100);
  const gaugeClass = pct < 60 ? "safe" : pct < 85 ? "warn" : "danger";

  return (
    <div className="card">
      <div className="flex items-center justify-between mb-6" style={{ marginBottom: "1rem" }}>
        <h3 style={{ fontSize: "1rem", fontWeight: 600 }}>今月の使用量</h3>
        <span className="badge" style={{ background: "var(--bg-tertiary)", color: "var(--text-secondary)" }}>
          {data.plan.toUpperCase()}
        </span>
      </div>
      <div style={{ fontSize: "2rem", fontWeight: 700, marginBottom: "0.5rem" }}>
        {data.prs_reviewed}
        <span style={{ fontSize: "1rem", color: "var(--text-secondary)", fontWeight: 400 }}>
          {" "}/ {data.limit < 0 ? "∞" : data.limit} PR
        </span>
      </div>
      <div className="usage-bar">
        <div
          className={`usage-bar-fill ${gaugeClass}`}
          style={{ width: `${pct}%` }}
        />
      </div>
      <p style={{ fontSize: "0.75rem", color: "var(--text-muted)", marginTop: "0.5rem" }}>
        リセット日: {new Date(data.reset_at).toLocaleDateString("ja-JP")}
      </p>
    </div>
  );
};

// ── リスクドーナツ ────────────────────────────────────────────────
const DONUT_COLORS = {
  low:      "#3fb950",
  medium:   "#d29922",
  high:     "#f85149",
  critical: "#ff7b72",
};

const RiskDonut = () => {
  const { data, isLoading } = useStats();

  if (isLoading || !data) {
    return <div className="skeleton" style={{ height: "280px" }} />;
  }

  const rb = data.risk_breakdown;
  const chartData = [
    { name: "Low",      value: rb.low,      color: DONUT_COLORS.low },
    { name: "Medium",   value: rb.medium,   color: DONUT_COLORS.medium },
    { name: "High",     value: rb.high,     color: DONUT_COLORS.high },
    { name: "Critical", value: rb.critical, color: DONUT_COLORS.critical },
  ].filter((d) => d.value > 0);

  const total = data.total_prs_reviewed;

  return (
    <div className="card">
      <h3 style={{ fontSize: "1rem", fontWeight: 600, marginBottom: "1rem" }}>リスク分布</h3>
      {total === 0 ? (
        <div style={{ height: "220px", display: "flex", alignItems: "center", justifyContent: "center", color: "var(--text-muted)" }}>
          データがありません
        </div>
      ) : (
        <ResponsiveContainer width="100%" height={220}>
          <PieChart>
            <Pie
              data={chartData}
              cx="50%"
              cy="50%"
              innerRadius={60}
              outerRadius={95}
              paddingAngle={2}
              dataKey="value"
            >
              {chartData.map((entry, i) => (
                <Cell key={i} fill={entry.color} />
              ))}
            </Pie>
            <Tooltip
              formatter={(v: number) => [`${v} PR`, ""]}
              contentStyle={{
                background: "var(--bg-secondary)",
                border: "1px solid var(--border-color)",
                borderRadius: "8px",
              }}
            />
          </PieChart>
        </ResponsiveContainer>
      )}
    </div>
  );
};

// ── 最近のレビュー ────────────────────────────────────────────────
const RecentReviews = () => {
  const { data, isLoading } = useReviews(1, 5);

  if (isLoading) {
    return <div className="skeleton" style={{ height: "200px" }} />;
  }

  return (
    <div className="card">
      <div className="flex items-center justify-between" style={{ marginBottom: "1rem" }}>
        <h3 style={{ fontSize: "1rem", fontWeight: 600 }}>最近のレビュー</h3>
        <Link to="/reviews" style={{ fontSize: "0.825rem" }}>すべて見る →</Link>
      </div>
      {!data || data.items.length === 0 ? (
        <p style={{ color: "var(--text-muted)", textAlign: "center", padding: "2rem" }}>
          まだレビューがありません
        </p>
      ) : (
        <div className="table-container">
          <table>
            <thead>
              <tr>
                <th>PR</th>
                <th>リポジトリ</th>
                <th>リスク</th>
                <th>コメント</th>
                <th>日時</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((r) => (
                <tr key={r.id}>
                  <td>
                    <Link to={`/reviews/${r.id}`} className="font-mono">
                      #{r.pr_number}
                    </Link>
                  </td>
                  <td className="text-sm text-muted">{r.repo}</td>
                  <td><RiskBadge level={r.risk_level} /></td>
                  <td className="text-sm">{r.total_comments}</td>
                  <td className="text-xs text-muted">
                    {new Date(r.started_at).toLocaleDateString("ja-JP")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};

// ── DashboardPage ─────────────────────────────────────────────────
export const DashboardPage = () => {
  const { data: stats, isLoading } = useStats();

  return (
    <>
      <div className="page-header">
        <h1 className="page-title">📊 ダッシュボード</h1>
        <p className="page-subtitle">AIコードレビューの概要と統計</p>
      </div>
      <div className="page-body">
        {/* KPI カード */}
        <div className="kpi-grid">
          <KpiCard
            icon="📋"
            label="総レビュー数"
            value={isLoading ? "…" : stats?.total_prs_reviewed ?? 0}
          />
          <KpiCard
            icon="💬"
            label="総コメント数"
            value={isLoading ? "…" : stats?.total_comments ?? 0}
          />
          <KpiCard
            icon="🔒"
            label="セキュリティ指摘"
            value={isLoading ? "…" : stats?.total_security_findings ?? 0}
            color="var(--risk-high)"
          />
          <KpiCard
            icon="📅"
            label="今月のレビュー"
            value={isLoading ? "…" : stats?.this_month_prs ?? 0}
            color="var(--accent)"
          />
        </div>

        {/* チャートとゲージ */}
        <div className="charts-grid">
          <RiskDonut />
          <UsageGauge />
        </div>

        {/* 最近のレビュー */}
        <RecentReviews />
      </div>
    </>
  );
};
