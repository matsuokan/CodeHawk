// AuthProvider: JWT管理 + GitHub OAuthリダイレクト
import { createContext, useContext, useState, useEffect, ReactNode } from "react";
import { apiClient, TOKEN_KEY } from "../api/client";
import type { Me } from "../api/types";

interface AuthContextType {
  user: Me | null;
  token: string | null;
  login: () => void;
  logout: () => void;
  setToken: (token: string) => void;
  isLoading: boolean;
}

const AuthContext = createContext<AuthContextType | null>(null);

export const AuthProvider = ({ children }: { children: ReactNode }) => {
  const [token, setTokenState] = useState<string | null>(
    localStorage.getItem(TOKEN_KEY)
  );
  const [user, setUser] = useState<Me | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  const setToken = (t: string) => {
    localStorage.setItem(TOKEN_KEY, t);
    setTokenState(t);
  };

  const logout = () => {
    localStorage.removeItem(TOKEN_KEY);
    setTokenState(null);
    setUser(null);
  };

  const login = () => {
    window.location.href = "/auth/github";
  };

  // トークンが存在する場合はユーザー情報を取得
  useEffect(() => {
    if (!token) {
      setIsLoading(false);
      return;
    }
    setIsLoading(true);
    apiClient
      .get<Me>("/me")
      .then((res) => setUser(res.data))
      .catch(() => {
        logout();
      })
      .finally(() => setIsLoading(false));
  }, [token]);

  return (
    <AuthContext.Provider value={{ user, token, login, logout, setToken, isLoading }}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
};
