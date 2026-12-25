export type Horizon = "week" | "month";
export type Lean = "positive" | "neutral" | "negative";
export type Confidence = "low" | "medium" | "high";
export type Action = "consider_buying" | "wait" | "hold" | "consider_adding" | "consider_selling";

export interface HoldingInfo {
  id: number;
  buy_price: number | null;
  buy_date: string | null;
  quantity: number | null;
  gain_pct: number | null;
  value: number | null;
}

export interface Odds {
  calls: number;
  hits: number;
  rate: number | null;
}

export interface Budget {
  spent_usd: number;
  cap_usd: number;
  ratio: number;
  mode: "normal" | "economy" | "blocked";
}

export interface CalendarEvent {
  date: string;
  name: string;
  region?: string;
  importance?: number;
}

export interface TodayAsset {
  symbol: string;
  name: string;
  asset_class: "stock" | "crypto";
  held: boolean;
  holding: HoldingInfo | null;
  action: Action | null;
  action_reason: string | null;
  lean: Lean | null;
  confidence: Confidence | null;
  status: "ok" | "insufficient" | null;
  thesis: string | null;
  card_date: string | null;
  last_close: number | null;
  change_pct: number | null;
  spark: number[];
}

export interface Today {
  demo: boolean;
  horizon: Horizon;
  generated_at: string | null;
  budget: Budget;
  events: CalendarEvent[];
  assets: TodayAsset[];
}

export interface FactSource {
  kind: "news" | "fundamental" | "event" | "price" | "benchmark" | "calc";
  label: string;
  url?: string;
  title?: string;
}

export interface CardView {
  id: number;
  horizon: Horizon;
  created_at: string;
  lean: Lean;
  confidence: Confidence;
  action: Action;
  action_reason: string;
  status: "ok" | "insufficient";
  thesis: string;
  facts: { text: string; source: FactSource }[];
  risks: string[];
  upcoming_events: CalendarEvent[];
  invalidation: string;
  model: string;
}

export interface Score {
  return_pct: number;
  benchmark_return_pct: number;
  hit: boolean;
}

export interface AssetDetail {
  demo: boolean;
  asset: { symbol: string; name: string; asset_class: "stock" | "crypto"; exchange: string | null; watched: boolean };
  holding: HoldingInfo | null;
  preparing: boolean;
  odds: Odds | null;
  last_close: number | null;
  change: { ret_1w?: number | null; ret_1m?: number | null; ret_3m?: number | null };
  prices: { date: string; close: number }[];
  card: CardView | null;
  other: { horizon: Horizon; lean: Lean; confidence: Confidence; action: Action } | null;
  history: { id: number; created_at: string; horizon: Horizon; lean: Lean; confidence: Confidence; score: Score | null }[];
  news: { title: string; url: string; source: string; date: string; sentiment: number; impact: number; summary: string }[];
}

export interface Group {
  key: string;
  calls: number;
  hits: number;
  rate: number | null;
}

export interface RecordData {
  demo: boolean;
  by_horizon: Group[];
  by_confidence: Group[];
  by_class: Group[];
  recent: {
    symbol: string;
    horizon: Horizon;
    lean: Lean;
    confidence: Confidence;
    created_at: string;
    return_pct: number;
    benchmark_return_pct: number;
    hit: boolean;
  }[];
  pending: number;
}

export interface StatusData {
  demo: boolean;
  budget: Budget;
  by_stage: { stage: string; calls: number; failed: number; cost_usd: number; input_tokens: number; output_tokens: number }[];
  jobs: { name: string; pending: boolean; last: { status: string; finished_at: string | null; message: string } | null }[];
  counts: { assets: number; articles: number; tagged: number; cards: number };
  config: {
    model_triage: string;
    model_views: string;
    use_batch_api: boolean;
    api_key_set: boolean;
    version: string;
    finnhub_set: boolean;
    telegram_set: boolean;
    schedule: Record<string, string>;
  };
}

export interface Ideas {
  demo: boolean;
  horizon: Horizon;
  picks: { symbol: string; name: string; asset_class: string; lean: Lean; confidence: Confidence; reason: string; card_date: string; odds: Odds; both: boolean; other: { horizon: Horizon; action: Action } | null }[];
  suggestions: { id: number; symbol: string; name: string; asset_class: string; exchange: string | null; reason: string; url: string | null; source: string | null; created_at: string }[];
  last_scan: string | null;
}

export interface Found {
  symbol: string;
  name: string;
  asset_class: "stock" | "crypto";
  ticker: string | null;
  coingecko_id: string | null;
  exchange: string | null;
  rank: number | null;
  watched: boolean;
}
