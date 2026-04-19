// LearningsPage テスト
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";

// APIクライアントモック
vi.mock("../api/client", () => ({
  TOKEN_KEY: "codehawk_token",
  apiClient: {
    get: vi.fn().mockImplementation((url: string) => {
      if (url === "/me") return Promise.resolve({ data: { github_login: "alice", plan: "free", expires_at: 9999999999 } });
      return Promise.resolve({
        data: {
          items: [
            { id: 1, rule_text: "SQLはパラメータ化クエリを使用", language: "python", context: "セキュリティ", usage_count: 12, created_at: "2026-04-15T00:00:00Z" },
            { id: 2, rule_text: "APIは認証チェック必須", language: "all", context: "", usage_count: 8, created_at: "2026-04-10T00:00:00Z" },
          ],
          total: 2,
        }
      });
    }),
    post: vi.fn().mockResolvedValue({ data: { id: 3, rule_text: "new", language: "all", context: "", usage_count: 0, created_at: "2026-04-19T00:00:00Z" } }),
    put: vi.fn(),
    delete: vi.fn().mockResolvedValue({ data: { deleted: true } }),
    interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
  },
}));

const createWrapper = () => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{children}</MemoryRouter>
    </QueryClientProvider>
  );
};

describe("LearningsPage", () => {
  beforeEach(() => { localStorage.setItem("codehawk_token", "dummy"); });

  it("renders learning list", async () => {
    const { LearningsPage } = await import("../pages/LearningsPage");
    const Wrapper = createWrapper();
    render(<Wrapper><LearningsPage /></Wrapper>);

    expect(await screen.findByText(/パラメータ化クエリ/)).toBeInTheDocument();
    expect(screen.getByText(/認証チェック必須/)).toBeInTheDocument();
  });

  it("shows add form when button clicked", async () => {
    const { LearningsPage } = await import("../pages/LearningsPage");
    const Wrapper = createWrapper();
    render(<Wrapper><LearningsPage /></Wrapper>);

    const addBtn = await screen.findByTestId("add-learning-btn");
    fireEvent.click(addBtn);
    expect(screen.getByTestId("learning-rule-input")).toBeInTheDocument();
  });

  it("delete shows confirmation", async () => {
    const { LearningsPage } = await import("../pages/LearningsPage");
    const Wrapper = createWrapper();
    render(<Wrapper><LearningsPage /></Wrapper>);

    // 削除ボタンをクリック
    const delBtn = await screen.findByTestId("delete-learning-1");
    fireEvent.click(delBtn);
    // 確認ボタンが表示される
    expect(screen.getByText("確認")).toBeInTheDocument();
    expect(screen.getByText("取消")).toBeInTheDocument();
  });
});
