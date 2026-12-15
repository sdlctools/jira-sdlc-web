/**
 * Settings → Prices (JSW-38, `backend/server/core/run_costs.py`): each model's API prices per million tokens, which
 * price a run's tokens and a follow-up's estimate (API-equivalent), and K, the dollars per 1% of a subscription's
 * 5-hour window. Reading needs no session; saving a staff one.
 */
import { apiRequest } from "./client";

export const PRICE_FIELDS = ["input", "cache_read", "cache_write_5m", "cache_write_1h", "output"] as const;
export type PriceField = (typeof PRICE_FIELDS)[number];

/** `context_window` (JSW-58): the model's context window in tokens, which a live run's context meter reads; null =
 * unknown (the meter shows the tokens only). */
export type ModelPrice = Record<PriceField, number> & { model: string; context_window?: number | null; updated_by?: string; updated?: string };

export type Prices = {
  models: ModelPrice[];
  window_k_usd: number | null;
  /** The follow-up badge's session sizes: a warm session resumes up to `short` tokens for a short fix (and by default),
   * up to `long` for a long one (`backlog/cache-resume-vs-fresh.md` §7). */
  resume_short_max_tokens: number;
  resume_long_max_tokens: number;
  resume_defaults: { short: number; long: number };
  /** A live run's context warnings (JSW-58, `run.context_high`), percent of its window: 0 < warn < high < 100. */
  context_warn_pct: number;
  context_high_pct: number;
  context_defaults: { warn: number; high: number };
  window_updated_by: string;
  window_updated: string | null;
};

export type CostSettings = {
  window_k_usd: number | null;
  resume_short_max_tokens: number;
  resume_long_max_tokens: number;
  context_warn_pct: number;
  context_high_pct: number;
};

export const getPrices = () => apiRequest<Prices>("/prices/");

/** Save the whole table (a model left out is removed), K (null: none) and the badge's session sizes. 400 names the
 * field at fault. */
export const savePrices = (models: ModelPrice[], settings: CostSettings) =>
  apiRequest<Prices>("/prices/", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ models, ...settings }),
  });
