"""Fundamentals: Finnhub basic metrics for stocks (optional key), DefiLlama TVL for crypto protocols."""

from __future__ import annotations

import httpx

# Finnhub metric name -> Fanoos metric name. Missing keys are skipped.
FINNHUB_METRICS = {
    "peTTM": "pe_ttm",
    "pbQuarterly": "pb",
    "psTTM": "ps_ttm",
    "revenueGrowthTTMYoy": "revenue_growth_yoy_pct",
    "epsGrowthTTMYoy": "eps_growth_yoy_pct",
    "netProfitMarginTTM": "net_margin_pct",
    "grossMarginTTM": "gross_margin_pct",
    "totalDebt/totalEquityQuarterly": "debt_to_equity",
    "dividendYieldIndicatedAnnual": "dividend_yield_pct",
    "52WeekHigh": "high_52w",
    "52WeekLow": "low_52w",
}


def parse_finnhub_metrics(payload: dict) -> dict[str, float]:
    metric = payload.get("metric") or {}
    out: dict[str, float] = {}
    for src, dst in FINNHUB_METRICS.items():
        v = metric.get(src)
        if isinstance(v, int | float):
            out[dst] = float(v)
    return out


def finnhub_metrics(client: httpx.Client, symbol: str, api_key: str) -> dict[str, float]:
    resp = client.get("https://finnhub.io/api/v1/stock/metric",
                      params={"symbol": symbol, "metric": "all", "token": api_key})
    resp.raise_for_status()
    return parse_finnhub_metrics(resp.json())


def defillama_tvl(client: httpx.Client, slug: str) -> float | None:
    resp = client.get(f"https://api.llama.fi/tvl/{slug}")
    resp.raise_for_status()
    try:
        return float(resp.json())
    except (TypeError, ValueError):
        return None
