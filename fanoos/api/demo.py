"""Sample data with the same shapes as the real API, for DEMO_MODE. Every response says demo: true."""

from __future__ import annotations

import math
import random
from datetime import UTC, date, datetime, timedelta
from typing import Any

ASSETS = [
    ("ASML", "ASML Holding", "stock", "NASDAQ", 1010.0, "positive", "medium",
     "Orders are recovering while the valuation sits below its 5-year average; export-rule news looks priced in."),
    ("ERIC-B", "Ericsson B", "stock", "XSTO", 84.0, "negative", "medium",
     "Network spending stays weak and the last guidance was cut; few catalysts inside the month."),
    ("NVDA", "NVIDIA", "stock", "NASDAQ", 182.0, "positive", "high",
     "Data-centre demand keeps beating estimates and margins are stable; earnings date is outside the horizon."),
    ("VOLV-B", "Volvo B", "stock", "XSTO", 291.0, "neutral", "low",
     "Truck orders are mixed and the rate decision could move cyclicals either way."),
    ("BTC", "Bitcoin", "crypto", None, 94000.0, "neutral", "low",
     "ETF flows turned flat and macro dates dominate; evidence points both ways."),
    ("ETH", "Ethereum", "crypto", None, 3150.0, "negative", "medium",
     "Network fees keep falling and a large token unlock is due; flows lag Bitcoin."),
]


def _series(symbol: str, start: float, days: int = 180) -> list[tuple[date, float]]:
    rnd = random.Random(symbol)
    today = date.today()
    price, out = start, []
    drift = rnd.uniform(-0.0015, 0.002)
    for i in range(days):
        d = today - timedelta(days=days - 1 - i)
        price *= 1 + drift + rnd.gauss(0, 0.018) + 0.004 * math.sin(i / 9)
        out.append((d, round(price, 2)))
    scale = start / out[-1][1]
    return [(d, round(p * scale, 2)) for d, p in out]


def _ret(series, days):
    ref = series[-1][0] - timedelta(days=days)
    past = next((c for d, c in reversed(series) if d <= ref), series[0][1])
    return round((series[-1][1] - past) / past * 100, 1)


def _events() -> list[dict[str, Any]]:
    t = date.today()
    return [
        {"date": (t + timedelta(days=2)).isoformat(), "name": "Fed rate decision", "region": "US", "importance": 3},
        {"date": (t + timedelta(days=3)).isoformat(), "name": "US consumer prices (CPI)", "region": "US",
         "importance": 3},
        {"date": (t + timedelta(days=10)).isoformat(), "name": "Riksbank rate decision", "region": "SE",
         "importance": 2},
    ]


def _budget() -> dict[str, Any]:
    return {"spent_usd": 3.1, "cap_usd": 15.0, "ratio": 0.2067, "mode": "normal"}


HELD = {"ERIC-B": (88.0, 40), "BTC": (78000.0, 0.05)}  # symbol -> (buy price, quantity)
ACTIONS = {"ASML": "consider_buying", "ERIC-B": "consider_selling", "NVDA": "consider_buying", "VOLV-B": "wait",
           "BTC": "hold", "ETH": "wait"}
REASONS = {"consider_buying": "Orders are recovering and the valuation is below its average; no big event in the way.",
           "consider_selling": "Guidance was cut and network spending stays weak; the reason to own it has weakened.",
           "hold": "Evidence points both ways; nothing has changed the case for owning it.",
           "wait": "No clear edge right now; check again after the rate decision."}


def _holding(sym: str, last: float) -> dict[str, Any] | None:
    if sym not in HELD:
        return None
    price, qty = HELD[sym]
    return {"id": 1, "buy_price": price, "buy_date": (date.today() - timedelta(days=64)).isoformat(),
            "quantity": qty, "gain_pct": round((last - price) / price * 100, 1), "value": round(qty * last, 2)}


def today(horizon: str) -> dict[str, Any]:
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    assets = []
    for sym, name, cls, _ex, px, lean, conf, thesis in ASSETS:
        s = _series(sym, px)
        assets.append({"symbol": sym, "name": name, "asset_class": cls, "held": sym in HELD,
                       "holding": _holding(sym, s[-1][1]), "action": ACTIONS[sym],
                       "action_reason": REASONS[ACTIONS[sym]], "lean": lean, "confidence": conf,
                       "status": "ok", "thesis": thesis, "card_date": now.isoformat(), "last_close": s[-1][1],
                       "change_pct": _ret(s, 7 if horizon == "week" else 30), "spark": [c for _, c in s[-30:]]})
    return {"demo": True, "horizon": horizon, "generated_at": now.isoformat(), "budget": _budget(),
            "events": _events(), "assets": assets}


def asset_detail(symbol: str, horizon: str) -> dict[str, Any] | None:
    row = next((a for a in ASSETS if a[0] == symbol), None)
    if row is None:
        return None
    sym, name, cls, ex, px, lean, conf, thesis = row
    s = _series(sym, px)
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    ev = _events()
    facts = [
        {"text": f"Price {'up' if _ret(s, 30) >= 0 else 'down'} {abs(_ret(s, 30))}% over the last month",
         "source": {"kind": "price", "label": "Calculated: price change over the last month, %"}},
        {"text": "Q3 orders up 20% year on year" if cls == "stock" else "Exchange reserves fell for a third week",
         "source": {"kind": "news", "label": "Sample source, last week", "url": "https://example.com/sample",
                    "title": "Sample article headline"}},
        {"text": "P/E 31, below its 5-year average of 38" if cls == "stock" else "Network fees down 18% in a month",
         "source": {"kind": "fundamental", "label": "Sample fundamentals provider"}},
        {"text": f"{ev[0]['name']} on {ev[0]['date']}",
         "source": {"kind": "event", "label": f"Calendar: {ev[0]['name']}, {ev[0]['date']}"}},
    ]
    history = []
    for i in range(1, 7):
        created = now - timedelta(days=7 * i + 3)
        hit = (i % 3) != 0
        history.append({"id": 100 - i, "created_at": created.isoformat(), "horizon": "week" if i % 2 else "month",
                        "lean": ["positive", "neutral", "negative"][i % 3], "confidence": ["low", "medium", "high"][i % 3],
                        "score": {"return_pct": round(2.4 - i * 0.9, 1), "benchmark_return_pct": 0.8, "hit": hit}
                        if i > 1 else None})
    return {
        "demo": True,
        "asset": {"symbol": sym, "name": name, "asset_class": cls, "exchange": ex, "watched": True},
        "holding": _holding(sym, s[-1][1]),
        "preparing": False,
        "odds": {"calls": 14, "hits": 8, "rate": 57.1},
        "last_close": s[-1][1],
        "change": {"ret_1w": _ret(s, 7), "ret_1m": _ret(s, 30), "ret_3m": _ret(s, 91)},
        "prices": [{"date": d.isoformat(), "close": c} for d, c in s[-120:]],
        "card": {"id": 101, "horizon": horizon, "created_at": now.isoformat(), "lean": lean, "confidence": conf,
                 "action": ACTIONS[sym], "action_reason": REASONS[ACTIONS[sym]],
                 "status": "ok", "thesis": thesis, "facts": facts,
                 "risks": ["A hawkish rate surprise hits the whole sector",
                           "Guidance cut at the next report"],
                 "upcoming_events": ev[:2], "invalidation": "A cut to guidance or a clear break below the 90-day low.",
                 "model": "claude-sonnet-5-5"},
        "other": {"horizon": "week" if horizon == "month" else "month", "lean": "neutral", "confidence": "low",
                  "action": "hold" if sym in HELD else "wait"},
        "history": history,
        "news": [{"title": "Sample headline about the company", "url": "https://example.com/sample",
                  "source": "Sample News", "date": (now - timedelta(days=d)).isoformat(), "sentiment": sent,
                  "impact": imp, "summary": "Sample one-line summary written by the triage step."}
                 for d, sent, imp in ((1, 1, 2), (3, -1, 1), (6, 0, 1))],
    }


def record() -> dict[str, Any]:
    recent = []
    for i, (sym, *_rest) in enumerate(ASSETS * 2):
        hit = i % 3 != 2
        recent.append({"symbol": sym, "horizon": "week" if i % 2 else "month",
                       "lean": ["positive", "negative", "neutral"][i % 3], "confidence": ["high", "medium", "low"][i % 3],
                       "created_at": (datetime.now(UTC) - timedelta(days=8 + i * 4)).isoformat(),
                       "return_pct": round(3.2 - i * 0.7, 1), "benchmark_return_pct": 0.6, "hit": hit})
    return {
        "demo": True,
        "by_horizon": [{"key": "week", "calls": 48, "hits": 26, "rate": 54.2},
                       {"key": "month", "calls": 18, "hits": 11, "rate": 61.1}],
        "by_confidence": [{"key": "high", "calls": 19, "hits": 13, "rate": 68.4},
                          {"key": "medium", "calls": 28, "hits": 16, "rate": 57.1},
                          {"key": "low", "calls": 19, "hits": 8, "rate": 42.1}],
        "by_class": [{"key": "stock", "calls": 40, "hits": 24, "rate": 60.0},
                     {"key": "crypto", "calls": 26, "hits": 13, "rate": 50.0}],
        "recent": recent[:10],
        "pending": 12,
    }


def status() -> dict[str, Any]:
    now = datetime.now(UTC)
    return {
        "demo": True,
        "budget": _budget(),
        "by_stage": [{"stage": "triage", "calls": 310, "failed": 2, "cost_usd": 0.42, "input_tokens": 4_100_000,
                      "output_tokens": 520_000},
                     {"stage": "week", "calls": 6, "failed": 0, "cost_usd": 1.9, "input_tokens": 150_000, "output_tokens": 12_000},
                     {"stage": "month", "calls": 6, "failed": 0, "cost_usd": 0.78, "input_tokens": 300_000, "output_tokens": 18_000}],
        "jobs": [{"name": n, "pending": False,
                  "last": {"status": "ok", "finished_at": (now - timedelta(hours=h)).isoformat(), "message": ""}}
                 for n, h in (("ingest", 1), ("triage", 1), ("week", 20), ("month", 160), ("discover", 50), ("scoring", 3))],
        "counts": {"assets": len(ASSETS), "articles": 2140, "tagged": 1310, "cards": 84},
        "config": {"version": "demo", "finnhub_set": False, "sport_set": True, "model_triage": "claude-haiku-5-5", "model_views": "claude-sonnet-5-5", "use_batch_api": True,
                   "api_key_set": False, "telegram_set": False,
                   "schedule": {"ingest_cron": "15 */2 * * *", "triage_cron": "35 */2 * * *",
                                "weekly_cron": "0 18 * * SUN", "monthly_cron": "0 8 1 * *",
                                "scoring_cron": "0 7 * * *"}},
    }


def ideas(horizon: str) -> dict[str, Any]:
    now = datetime.now(UTC)
    picks = [{"symbol": sym, "name": name, "asset_class": cls, "lean": lean, "confidence": conf,
              "reason": REASONS["consider_buying"], "card_date": now.isoformat(), "both": sym == "NVDA",
              "other": {"horizon": "week" if horizon == "month" else "month", "action": "consider_buying"}
              if sym == "NVDA" else None,
              "odds": {"calls": 9, "hits": 6, "rate": 66.7} if conf == "high" else {"calls": 14, "hits": 8, "rate": 57.1}}
             for sym, name, cls, _ex, _px, lean, conf, _t in ASSETS if ACTIONS[sym] == "consider_buying"]
    picks.sort(key=lambda p: (not p["both"], p["confidence"] != "high"))
    return {"demo": True, "horizon": horizon, "picks": picks, "last_scan": (now - timedelta(days=2)).isoformat(),
            "suggestions": [
                {"id": 1, "symbol": "SAAB-B", "name": "Saab AB", "asset_class": "stock", "exchange": "XSTO",
                 "reason": "Sample: won a large defence contract and raised its full-year sales outlook.",
                 "url": "https://example.com/sample", "source": "Sample News", "created_at": now.isoformat()},
                {"id": 2, "symbol": "SOL", "name": "Solana", "asset_class": "crypto", "exchange": None,
                 "reason": "Sample: a spot ETF application moved forward and inflows rose for three weeks.",
                 "url": "https://example.com/sample", "source": "Sample News", "created_at": now.isoformat()}]}


def search(q: str) -> dict[str, Any]:
    pool = [{"symbol": "SAAB-B", "name": "Saab AB", "asset_class": "stock", "ticker": "SAAB-B.ST", "coingecko_id": None,
             "exchange": "XSTO", "rank": None},
            {"symbol": "ASML", "name": "ASML Holding N.V.", "asset_class": "stock", "ticker": "ASML",
             "coingecko_id": None, "exchange": "NASDAQ", "rank": None},
            {"symbol": "SOL", "name": "Solana", "asset_class": "crypto", "ticker": None, "coingecko_id": "solana",
             "exchange": None, "rank": 6}]
    ql = q.lower()
    hits = [p for p in pool if ql in p["name"].lower() or ql in p["symbol"].lower()] or pool
    return {"demo": True, "errors": [], "results": [{**p, "watched": p["symbol"] == "ASML"} for p in hits]}
