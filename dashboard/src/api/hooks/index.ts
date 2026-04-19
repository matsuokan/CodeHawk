// TanStack Query フック群
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "../client";
import type { Stats, PaginatedResponse, ReviewSummaryItem, ReviewDetail, Repository, RepositoryListResponse, AddRepositoryRequest, Usage } from "../types";

// ── Stats ──────────────────────────────────────────────────────────
export const useStats = () =>
  useQuery<Stats>({
    queryKey: ["stats"],
    queryFn: async () => (await apiClient.get<Stats>("/stats")).data,
    staleTime: 30_000,
  });

// ── Reviews ───────────────────────────────────────────────────────
export const useReviews = (page = 1, perPage = 20, risk?: string, repo?: string) =>
  useQuery<PaginatedResponse<ReviewSummaryItem>>({
    queryKey: ["reviews", page, perPage, risk, repo],
    queryFn: async () => {
      const params: Record<string, string | number> = { page, per_page: perPage };
      if (risk) params.risk = risk;
      if (repo) params.repo = repo;
      return (await apiClient.get("/reviews", { params })).data;
    },
    staleTime: 15_000,
  });

export const useReviewDetail = (id: number) =>
  useQuery<ReviewDetail>({
    queryKey: ["review", id],
    queryFn: async () => (await apiClient.get<ReviewDetail>(`/reviews/${id}`)).data,
    enabled: id > 0,
  });

// ── Repositories ──────────────────────────────────────────────────
export const useRepositories = () =>
  useQuery<RepositoryListResponse>({
    queryKey: ["repositories"],
    queryFn: async () => (await apiClient.get<RepositoryListResponse>("/repositories")).data,
    staleTime: 60_000,
  });

export const useAddRepository = () => {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: AddRepositoryRequest) =>
      apiClient.post<Repository>("/repositories", data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["repositories"] }),
  });
};

export const useToggleRepository = () => {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.put<Repository>(`/repositories/${id}/toggle`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["repositories"] }),
  });
};

// ── Usage ─────────────────────────────────────────────────────────
export const useUsage = () =>
  useQuery<Usage>({
    queryKey: ["usage"],
    queryFn: async () => (await apiClient.get<Usage>("/usage")).data,
    staleTime: 60_000,
  });

// ── Settings ──────────────────────────────────────────────────────
interface WebhookSecretResponse {
  masked_secret: string;
  webhook_url: string;
}

interface ConfigYamlResponse {
  yaml_content: string;
}

export const useWebhookSecret = () =>
  useQuery<WebhookSecretResponse>({
    queryKey: ["webhook-secret"],
    queryFn: async () => (await apiClient.get<WebhookSecretResponse>("/settings/webhook-secret")).data,
    staleTime: 120_000,
  });

export const useConfigYaml = () =>
  useQuery<ConfigYamlResponse>({
    queryKey: ["config-yaml"],
    queryFn: async () => (await apiClient.get<ConfigYamlResponse>("/settings/config-yaml")).data,
    staleTime: 300_000,
  });

// ── Learnings ─────────────────────────────────────────────────────
interface LearningItem {
  id: number;
  rule_text: string;
  language: string;
  context: string;
  usage_count: number;
  created_at: string;
}

interface LearningListResponse {
  items: LearningItem[];
  total: number;
}

interface AddLearningRequest {
  rule_text: string;
  language?: string;
  context?: string;
}

export const useLearnings = (language?: string) =>
  useQuery<LearningListResponse>({
    queryKey: ["learnings", language],
    queryFn: async () => {
      const params: Record<string, string> = {};
      if (language) params.language = language;
      return (await apiClient.get<LearningListResponse>("/learnings", { params })).data;
    },
    staleTime: 30_000,
  });

export const useAddLearning = () => {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: AddLearningRequest) =>
      apiClient.post<LearningItem>("/learnings", data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["learnings"] }),
  });
};

export const useDeleteLearning = () => {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.delete(`/learnings/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["learnings"] }),
  });
};
