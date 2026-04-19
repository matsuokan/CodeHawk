// SettingsPage テスト
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";

const createWrapper = () => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{children}</MemoryRouter>
    </QueryClientProvider>
  );
};

describe("SettingsPage", () => {
  beforeEach(() => {
    vi.resetModules();
    localStorage.setItem("codehawk_token", "dummy");

    vi.doMock("../api/client", () => ({
      TOKEN_KEY: "codehawk_token",
      apiClient: {
        get: vi.fn().mockResolvedValue({ data: { github_login: "alice", plan: "pro", expires_at: 9999999999 } }),
        post: vi.fn(), put: vi.fn(), delete: vi.fn(),
        interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
      },
    }));

    vi.doMock("../api/hooks", () => ({
      useUsage: () => ({
        data: {
          year_month: "2026-04", prs_reviewed: 18, limit: 500,
          remaining: 482, reset_at: "2026-05-01T00:00:00Z",
          token_usage: { input: 50000, output: 25000 }, plan: "pro"
        },
        isLoading: false,
      }),
      useWebhookSecret: () => ({
        data: { masked_secret: "whse••••••••••••••••", webhook_url: "http://localhost:8080/webhook/github" },
        isLoading: false,
      }),
      useConfigYaml: () => ({
        data: { yaml_content: "language: ja\nllm:\n  provider: claude" },
        isLoading: false,
      }),
    }));
  });

  it("shows plan badge with PRO tier", async () => {
    const { SettingsPage } = await import("../pages/SettingsPage");
    const Wrapper = createWrapper();
    render(<Wrapper><SettingsPage /></Wrapper>);
    // plan badge に PRO が含まれること
    expect(screen.getByText(/PRO/)).toBeInTheDocument();
    // h1 のページタイトル
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("設定");
  });

  it("displays webhook URL", async () => {
    const { SettingsPage } = await import("../pages/SettingsPage");
    const Wrapper = createWrapper();
    render(<Wrapper><SettingsPage /></Wrapper>);
    const urlEl = screen.getByTestId("webhook-url");
    expect(urlEl.textContent).toContain("/webhook/github");
  });

  it("displays YAML preview", async () => {
    const { SettingsPage } = await import("../pages/SettingsPage");
    const Wrapper = createWrapper();
    render(<Wrapper><SettingsPage /></Wrapper>);
    const yaml = screen.getByTestId("yaml-preview");
    expect(yaml.textContent).toContain("language: ja");
  });
});
