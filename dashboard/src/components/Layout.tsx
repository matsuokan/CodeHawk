// Layout.tsx — サイドバーナビゲーション
import { Outlet, NavLink } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";

const NAV_ITEMS = [
  { path: "/dashboard",    icon: "📊", label: "ダッシュボード" },
  { path: "/reviews",      icon: "🔍", label: "レビュー履歴" },
  { path: "/repositories", icon: "📁", label: "リポジトリ" },
  { path: "/learnings",    icon: "🧠", label: "学習ルール" },
  { path: "/settings",     icon: "⚙️", label: "設定" },
];

export const Layout = () => {
  const { user, logout } = useAuth();
  const initial = user?.github_login?.[0]?.toUpperCase() ?? "?";

  return (
    <div className="layout">
      {/* ── Sidebar ── */}
      <aside className="sidebar">
        <div className="sidebar-logo">
          <span className="sidebar-logo-icon">🦅</span>
          <span className="sidebar-logo-text">CodeHawk</span>
        </div>

        <nav>
          {NAV_ITEMS.map(({ path, icon, label }) => (
            <NavLink
              key={path}
              to={path}
              className={({ isActive }) => `nav-item${isActive ? " active" : ""}`}
            >
              <span className="nav-icon">{icon}</span>
              {label}
            </NavLink>
          ))}
        </nav>

        {/* ユーザー情報 */}
        <div className="sidebar-user">
          <div className="user-avatar">{initial}</div>
          <div className="user-info">
            <div className="user-name">{user?.github_login ?? "..."}</div>
            <div className="user-plan">{user?.plan ?? "free"}</div>
          </div>
          <button
            onClick={logout}
            title="ログアウト"
            style={{ background: "none", border: "none", cursor: "pointer", color: "var(--text-muted)", fontSize: "1rem" }}
          >
            ↩
          </button>
        </div>
      </aside>

      {/* ── Main Content ── */}
      <main className="main-content">
        <Outlet />
      </main>
    </div>
  );
};
