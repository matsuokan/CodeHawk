// CodeHawk Dashboard — API型定義
// バックエンドのPydanticモデル (src/gateway/schemas.py) と1対1で対応する。
// schemas.py を変更した場合はこのファイルも更新すること。

export type PlanTier = "free" | "pro" | "team" | "enterprise";
export type RiskLevel = "low" | "medium" | "high" | "critical";
export type ReviewStatus = "pending" | "in_progress" | "completed" | "failed";
export type CommentSeverity = "error" | "warning" | "suggestion" | "info";
export type CommentSource = "ai" | "linter" | "sast";

// ── 認証 ──────────────────────────────────────────────────────────
export interface Me {
  github_login: string;
  plan: PlanTier;
  expires_at: number;
}

// ── 統計 ──────────────────────────────────────────────────────────
export interface RiskBreakdown {
  low: number;
  medium: number;
  high: number;
  critical: number;
}

export interface IssueCategoryCount {
  category: string;
  count: number;
}

export interface Stats {
  total_prs_reviewed: number;
  total_comments: number;
  total_security_findings: number;
  total_input_tokens: number;
  total_output_tokens: number;
  risk_breakdown: RiskBreakdown;
  top_issue_categories: IssueCategoryCount[];
  this_month_prs: number;
  plan: PlanTier;
  plan_limit_prs: number;
  plan_usage_pct: number;
}

// ── レビュー ──────────────────────────────────────────────────────
export interface ReviewComment {
  id: number;
  file_path: string | null;
  line_number: number | null;
  severity: CommentSeverity;
  category: string;
  title: string;
  body: string;
  suggestion: string | null;
  source: CommentSource;
}

export interface ReviewSummaryItem {
  id: number;
  pr_number: number;
  pr_title: string | null;
  repo: string;
  risk_level: RiskLevel;
  status: ReviewStatus;
  total_comments: number;
  total_security_findings: number;
  provider_used: string | null;
  duration_ms: number | null;
  started_at: string;
}

export interface ReviewDetail extends ReviewSummaryItem {
  pr_author: string | null;
  summary_text: string | null;
  comments: ReviewComment[];
  passes_completed: string[];
  input_tokens: number;
  output_tokens: number;
}

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  per_page: number;
}

// ── リポジトリ ────────────────────────────────────────────────────
export interface Repository {
  id: number;
  owner: string;
  name: string;
  full_name: string;
  primary_language: string | null;
  enabled: boolean;
  review_count: number;
  last_reviewed_at: string | null;
}

export interface RepositoryListResponse {
  items: Repository[];
  total: number;
}

export interface AddRepositoryRequest {
  owner: string;
  name: string;
  primary_language?: string;
}

// ── 使用量 ────────────────────────────────────────────────────────
export interface TokenUsage {
  input: number;
  output: number;
}

export interface Usage {
  year_month: string;
  prs_reviewed: number;
  limit: number;
  remaining: number;
  reset_at: string;
  token_usage: TokenUsage;
  plan: PlanTier;
}

// ── 設定 ──────────────────────────────────────────────────────────
export interface WebhookSecretResponse {
  masked_secret: string;
  webhook_url: string;
}

export interface ConfigYamlResponse {
  yaml_content: string;
}

// ── 学習ルール ────────────────────────────────────────────────────
export interface LearningItem {
  id: number;
  rule_text: string;
  language: string;
  context: string;
  usage_count: number;
  created_at: string;
}

export interface AddLearningRequest {
  rule_text: string;
  language?: string;
  context?: string;
}

export interface LearningListResponse {
  items: LearningItem[];
  total: number;
}
