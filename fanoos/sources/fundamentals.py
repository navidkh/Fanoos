"""Fundamentals: Finnhub basic metrics for stocks (optional key), DefiLlama TVL for crypto protocols."""

from __future__ import annotations

from datetime import date, timedelta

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


def parse_recommendations(rows: list[dict]) -> dict[str, float]:
    """Finnhub monthly analyst counts -> share recommending buy, and its change vs about 3 months earlier."""
    rows = sorted([r for r in rows or [] if r.get("period")], key=lambda r: r["period"], reverse=True)
    if not rows:
        return {}

    def buy_pct(r: dict) -> tuple[float, int]:
        total = sum(int(r.get(k) or 0) for k in ("strongBuy", "buy", "hold", "sell", "strongSell"))
        buys = int(r.get("strongBuy") or 0) + int(r.get("buy") or 0)
        return (buys / total * 100 if total else 0.0), total

    now_pct, count = buy_pct(rows[0])
    out = {"analyst_buy_pct": round(now_pct, 1), "analyst_count": float(count)}
    if len(rows) >= 4:
        out["analyst_buy_pct_change_3m"] = round(now_pct - buy_pct(rows[3])[0], 1)
    return out


def finnhub_recommendations(client: httpx.Client, symbol: str, api_key: str) -> dict[str, float]:
    resp = client.get("https://finnhub.io/api/v1/stock/recommendation", params={"symbol": symbol, "token": api_key})
    resp.raise_for_status()
    return parse_recommendations(resp.json())


def finnhub_next_earnings(client: httpx.Client, symbol: str, api_key: str, days: int = 60) -> dict | None:
    today = date.today()
    resp = client.get("https://finnhub.io/api/v1/calendar/earnings",
                      params={"from": str(today), "to": str(today + timedelta(days=days)), "symbol": symbol,
                              "token": api_key})
    resp.raise_for_status()
    rows = sorted((resp.json() or {}).get("earningsCalendar") or [], key=lambda r: r.get("date") or "")
    return rows[0] if rows else None


def parse_insider_sentiment(payload: dict) -> dict[str, float]:
    """Monthly share purchase ratio (MSPR, -100..100): positive means insiders bought more than they sold."""
    rows = sorted((payload or {}).get("data") or [], key=lambda r: (r.get("year", 0), r.get("month", 0)))[-3:]
    vals = [float(r["mspr"]) for r in rows if isinstance(r.get("mspr"), int | float)]
    return {"insider_mspr_3m": round(sum(vals) / len(vals), 1)} if vals else {}


def finnhub_insider_sentiment(client: httpx.Client, symbol: str, api_key: str) -> dict[str, float]:
    today = date.today()
    resp = client.get("https://finnhub.io/api/v1/stock/insider-sentiment",
                      params={"symbol": symbol, "from": str(today - timedelta(days=120)), "to": str(today),
                              "token": api_key})
    resp.raise_for_status()
    return parse_insider_sentiment(resp.json())
