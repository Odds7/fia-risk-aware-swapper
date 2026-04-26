export type Verdict = "safe" | "risky" | "blocked" | "error";
export type Action = "PROCEED" | "CAUTION" | "REJECT";
export type Confidence = "low" | "medium" | "high";

export interface TokenResult {
  token_address: string;
  verdict: Verdict;
  action: Action;
  safety_score: number;
  confidence: Confidence;
  chain: string;
  reasons: string[];
  warnings: string[];
  sources: string[];
  raw_checks?: Record<string, unknown>;
}

export interface BatchSummary {
  safe: number;
  risky: number;
  blocked: number;
  error: number;
}

export interface BatchResult {
  count: number;
  limit: number;
  chain: string;
  summary: BatchSummary;
  results: TokenResult[];
}

export interface RunLog {
  ts: string;
  chain: string;
  tokens: string[];
  verdict: Action | "DRY_RUN" | "ERROR";
  http_status: number | null;
  payment_present: boolean;
  settle_status: "settled" | "dry_run" | "failed" | null;
  x_request_id: string | null;
  summary?: BatchSummary;
  error?: string;
}
