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
