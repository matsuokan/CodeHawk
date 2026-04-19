// AuthCallbackPage.tsx — OAuthコールバック処理ページ
// URL: /auth/callback?token=JWT
import { useEffect } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";

export const AuthCallbackPage = () => {
  const [params] = useSearchParams();
  const { setToken } = useAuth();
  const navigate = useNavigate();

  useEffect(() => {
    const token = params.get("token");
    const error = params.get("error");

    if (token) {
      setToken(token);
      navigate("/dashboard", { replace: true });
    } else {
      navigate(`/login?error=${error ?? "no_token"}`, { replace: true });
    }
  }, []);

  return (
    <div style={{ display: "flex", justifyContent: "center", alignItems: "center", height: "100vh", background: "var(--bg-primary)" }}>
      <div style={{ textAlign: "center" }}>
        <div className="spinner" style={{ margin: "0 auto 1rem" }} />
        <p style={{ color: "var(--text-secondary)" }}>認証中...</p>
      </div>
    </div>
  );
};
