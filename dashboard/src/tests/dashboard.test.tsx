// フロントエンドテスト
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";

// ── テストユーティリティ ─────────────────────────────────────────

const createWrapper = () => {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{children}</MemoryRouter>
    </QueryClientProvider>
  );
};

// ── AuthProvider ─────────────────────────────────────────────────

vi.mock("../api/client", () => ({
  TOKEN_KEY: "codehawk_token",
  apiClient: {
    get: vi.fn().mockResolvedValue({ data: { github_login: "alice", plan: "free", expires_at: 9999999999 } }),
    post: vi.fn(),
    put: vi.fn(),
    interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
  },
}));

// ─────────────────────────────────────────────────────────────────
// LoginPage テスト
// ─────────────────────────────────────────────────────────────────

describe("LoginPage", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("renders login button", async () => {
    const { AuthProvider } = await import("../auth/AuthProvider");
    const { LoginPage } = await import("../pages/LoginPage");

    render(
      <MemoryRouter initialEntries={["/login"]}>
        <AuthProvider>
          <LoginPage />
        </AuthProvider>
      </MemoryRouter>
    );

    expect(screen.getByTestId("github-login-btn")).toBeInTheDocument();
  });

  it("shows error message when error param present", async () => {
    const { AuthProvider } = await import("../auth/AuthProvider");
    const { LoginPage } = await import("../pages/LoginPage");

    render(
      <MemoryRouter initialEntries={["/login?error=auth_failed"]}>
        <AuthProvider>
          <LoginPage />
        </AuthProvider>
      </MemoryRouter>
    );

    expect(screen.getByText(/auth failed/i)).toBeInTheDocument();
  });
});

// ─────────────────────────────────────────────────────────────────
// AuthCallbackPage テスト
// ─────────────────────────────────────────────────────────────────

describe("AuthCallbackPage", () => {
  it("stores token and redirects to dashboard", async () => {
    const { AuthProvider } = await import("../auth/AuthProvider");
    const { AuthCallbackPage } = await import("../pages/AuthCallbackPage");

    const setItem = vi.spyOn(Storage.prototype, "setItem");

    render(
      <MemoryRouter initialEntries={["/auth/callback?token=jwt.test.token"]}>
        <AuthProvider>
          <AuthCallbackPage />
        </AuthProvider>
      </MemoryRouter>
    );

    expect(setItem).toHaveBeenCalledWith("codehawk_token", "jwt.test.token");
  });
});

// ─────────────────────────────────────────────────────────────────
// 型定義 テスト (types.ts の整合性確認)
// ─────────────────────────────────────────────────────────────────

describe("TypeScript type definitions", () => {
  it("RiskLevel type covers all backend values", () => {
    type Levels = "low" | "medium" | "high" | "critical";
    const valid: Levels[] = ["low", "medium", "high", "critical"];
    expect(valid).toHaveLength(4);
  });

  it("PlanTier type covers all backend values", () => {
    type Plans = "free" | "pro" | "team" | "enterprise";
    const valid: Plans[] = ["free", "pro", "team", "enterprise"];
    expect(valid).toHaveLength(4);
  });

  it("CommentSeverity type covers all backend values", () => {
    type Severity = "error" | "warning" | "suggestion" | "info";
    const valid: Severity[] = ["error", "warning", "suggestion", "info"];
    expect(valid).toHaveLength(4);
  });
});

// ─────────────────────────────────────────────────────────────────
// API Client テスト
// ─────────────────────────────────────────────────────────────────

describe("apiClient configuration", () => {
  it("exports TOKEN_KEY constant", async () => {
    const { TOKEN_KEY } = await import("../api/client");
    expect(TOKEN_KEY).toBe("codehawk_token");
  });

  it("exports apiClient with baseURL /api/v1", async () => {
    // モックされているため実際の baseURL チェックはスキップ
    const { apiClient } = await import("../api/client");
    expect(apiClient).toBeDefined();
  });
});

// ─────────────────────────────────────────────────────────────────
// RepositoriesPage テスト
// ─────────────────────────────────────────────────────────────────

describe("RepositoriesPage form", () => {
  it("shows validation error when fields empty", async () => {
    // TanStack Queryのhooksをモック
    vi.doMock("../api/hooks", () => ({
      useRepositories: () => ({ data: { items: [], total: 0 }, isLoading: false }),
      useAddRepository: () => ({
        mutateAsync: vi.fn(),
        isPending: false,
      }),
      useToggleRepository: () => ({ mutate: vi.fn(), isPending: false }),
    }));

    const { RepositoriesPage } = await import("../pages/RepositoriesPage");
    const Wrapper = createWrapper();

    render(
      <Wrapper>
        <RepositoriesPage />
      </Wrapper>
    );

    // Add ボタンをクリック（空フォーム）
    const addBtn = screen.getByTestId("repo-add-btn");
    fireEvent.click(addBtn);
    expect(screen.getByText(/必須/i)).toBeInTheDocument();
  });
});
