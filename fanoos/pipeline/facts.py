"""Build the per-asset fact sheet (pure code, no LLM) and validate cards against it."""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from fanoos.db.models import Article, ArticleTag, Asset, Fundamental, Holding, MacroEvent, PriceDaily
from fanoos.llm.schemas import CardOut

HORIZON_DAYS = {"week": 7, "month": 30}
NEWS_WINDOW_DAYS = {"week": 10, "month": 35}
FUNDAMENTAL_LABELS = {
    "pe_ttm": "P/E ratio (trailing 12 months)",
    "pb": "Price to book",
    "ps_ttm": "Price to sales (trailing 12 months)",
    "revenue_growth_yoy_pct": "Revenue growth year on year, %",
    "eps_growth_yoy_pct": "EPS growth year on year, %",
    "net_margin_pct": "Net profit margin, %",
    "gross_margin_pct": "Gross margin, %",
    "debt_to_equity": "Debt to equity",
    "dividend_yield_pct": "Dividend yield, %",
    "high_52w": "52-week high",
    "low_52w": "52-week low",
    "tvl_usd": "Total value locked, USD",
    "analyst_buy_pct": "Analysts rating it buy or strong buy, %",
    "analyst_count": "Number of analysts covering it",
    "analyst_buy_pct_change_3m": "Change in analysts rating it buy over 3 months, percentage points",
    "insider_mspr_3m": "Insider buying vs selling over 3 months (-100 all selling, +100 all buying)",
}


def price_series(session: Session, asset_id: int, since: date | None = None) -> list[tuple[date, float]]:
    q = select(PriceDaily.date, PriceDaily.close).where(PriceDaily.asset_id == asset_id)
    if since:
        q = q.where(PriceDaily.date >= since)
    return [(d, c) for d, c in session.execute(q.order_by(PriceDaily.date))]


def close_on_or_before(series: list[tuple[date, float]], d: date) -> float | None:
    best = None
    for day, close in series:
        if day <= d:
            best = close
        else:
            break
    return best


def pct(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or a == 0:
        return None
    return round((b - a) / a * 100, 1)


def returns(series: list[tuple[date, float]], ref: date | None = None) -> dict[str, float | None]:
    if not series:
        return {}
    last_day, last = series[-1]
    ref = ref or last_day
    out = {
        "ret_1w": pct(close_on_or_before(series, ref - timedelta(days=7)), last),
        "ret_1m": pct(close_on_or_before(series, ref - timedelta(days=30)), last),
        "ret_3m": pct(close_on_or_before(series, ref - timedelta(days=91)), last),
    }
    window = [c for d, c in series if d >= ref - timedelta(days=90)]
    if window:
        out["from_90d_high"] = pct(max(window), last)
    return out


RETURN_LABELS = {
    "ret_1w": "Price change over the last week, %",
    "ret_1m": "Price change over the last month, %",
    "ret_3m": "Price change over the last 3 months, %",
    "from_90d_high": "Distance from the 90-day high, %",
}


def build_fact_sheet(session: Session, asset: Asset, horizon: str, max_articles: int = 15,
                     now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    today = now.date()
    items: list[dict[str, Any]] = []

    series = price_series(session, asset.id, today - timedelta(days=200))
    if series:
        items.append({"id": f"calc:{asset.symbol}:last_close", "kind": "price",
                      "label": f"Last close ({series[-1][0].isoformat()})", "value": round(series[-1][1], 2)})
        for key, value in returns(series).items():
            if value is not None:
                items.append({"id": f"calc:{asset.symbol}:{key}", "kind": "price", "label": RETURN_LABELS[key],
                              "value": value})

    if asset.benchmark_symbol and asset.benchmark_symbol != "USD":
        bench = session.scalar(select(Asset).where(Asset.symbol == asset.benchmark_symbol))
        if bench:
            bret = returns(price_series(session, bench.id, today - timedelta(days=100)))
            key = "ret_1w" if horizon == "week" else "ret_1m"
            if bret.get(key) is not None:
                items.append({"id": f"calc:{bench.symbol}:{key}", "kind": "benchmark",
                              "label": f"Benchmark {bench.name}, {RETURN_LABELS[key].lower()}",
                              "value": bret[key]})

    latest: dict[str, Fundamental] = {}
    for f in session.scalars(select(Fundamental).where(Fundamental.asset_id == asset.id)
                             .order_by(Fundamental.as_of)):
        latest[f.metric] = f
    for metric, f in latest.items():
        items.append({"id": f"fund:{asset.symbol}:{metric}", "kind": "fundamental",
                      "label": FUNDAMENTAL_LABELS.get(metric, metric), "value": round(f.value, 2),
                      "as_of": f.as_of.isoformat(), "source": f.source})

    since = now - timedelta(days=NEWS_WINDOW_DAYS[horizon])
    rows = session.execute(
        select(Article, ArticleTag).join(ArticleTag, ArticleTag.article_id == Article.id)
        .where(ArticleTag.asset_id == asset.id, ArticleTag.impact >= 1, Article.published_at >= since)
        .order_by(ArticleTag.impact.desc(), Article.published_at.desc()).limit(max_articles)
    ).all()
    for art, tag in rows:
        pub = art.published_at if art.published_at.tzinfo else art.published_at.replace(tzinfo=UTC)
        item = {"id": f"news:{art.id}", "kind": "news", "date": pub.date().isoformat(), "title": art.title,
                "summary": tag.summary, "source": art.source, "url": art.url, "event_type": tag.event_type,
                "sentiment": tag.sentiment, "impact": tag.impact}
        if art.body:
            item["text"] = art.body[:1500]  # the article itself, for the most important news
        if series:
            since_news = pct(close_on_or_before(series, pub.date() - timedelta(days=1)), series[-1][1])
            if since_news is not None:
                item["price_change_since_pct"] = since_news
        items.append(item)

    holding = open_holding(session, asset.id)
    if holding is not None:
        item: dict[str, Any] = {"id": f"holding:{asset.symbol}", "kind": "holding",
                                "label": "The investor owns this asset"}
        if holding.buy_date:
            item["buy_date"] = holding.buy_date.isoformat()
            item["days_held"] = (today - holding.buy_date).days
        if holding.buy_price:
            item["buy_price"] = round(holding.buy_price, 4)
            if series:
                item["gain_since_buy_pct"] = pct(holding.buy_price, series[-1][1])
        items.append(item)

    horizon_end = today + timedelta(days=HORIZON_DAYS[horizon])
    mine = MacroEvent.asset_id.is_(None) | (MacroEvent.asset_id == asset.id)
    for ev in session.scalars(select(MacroEvent).where(MacroEvent.event_date >= today,
                                                       MacroEvent.event_date <= horizon_end, mine)
                              .order_by(MacroEvent.event_date)):
        items.append({"id": f"event:{ev.id}", "kind": "event", "date": ev.event_date.isoformat(),
                      "name": ev.name, "region": ev.region, "importance": ev.importance})

    return {"asset": {"symbol": asset.symbol, "name": asset.name, "class": asset.asset_class},
            "horizon": horizon, "as_of": now.isoformat(timespec="minutes"), "items": items}


def open_holding(session: Session, asset_id: int) -> Holding | None:
    return session.scalar(select(Holding).where(Holding.asset_id == asset_id, Holding.closed_at.is_(None))
                          .order_by(Holding.id.desc()).limit(1))


HELD_ACTIONS = {"hold", "consider_adding", "consider_selling"}
FREE_ACTIONS = {"consider_buying", "wait"}


def fit_action(action: str | None, lean: str, confidence: str, held: bool) -> str:
    """Make sure the suggested action fits whether the investor owns the asset."""
    strong = confidence in ("medium", "high")
    if held:
        if action in HELD_ACTIONS:
            return action
        if action == "consider_buying":
            return "consider_adding"
        return "consider_selling" if lean == "negative" and strong else "hold"
    if action in FREE_ACTIONS:
        return action
    return "consider_buying" if lean == "positive" and strong else "wait"


# ---- validation ------------------------------------------------------------------------------------

NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> list[float]:
    out = []
    for m in NUM_RE.findall(text.replace("−", "-")):
        try:
            out.append(abs(float(m.replace(",", ""))))
        except ValueError:
            pass
    return out


def _number_ok(n: float, allowed: list[float]) -> bool:
    return any(abs(n - a) <= max(0.051, 0.005 * abs(a)) for a in allowed)


def source_info(item: dict[str, Any]) -> dict[str, Any]:
    kind = item.get("kind")
    if kind == "news":
        return {"kind": "news", "label": f"{item.get('source')}, {item.get('date')}", "url": item.get("url"),
                "title": item.get("title")}
    if kind == "fundamental":
        return {"kind": "fundamental", "label": f"{item.get('label')} ({item.get('source')}, {item.get('as_of')})"}
    if kind == "holding":
        return {"kind": "holding", "label": "Your holding"}
    if kind == "event":
        return {"kind": "event", "label": f"Calendar: {item.get('name')}, {item.get('date')}"}
    return {"kind": kind or "calc", "label": f"Calculated: {item.get('label')}"}


def validate_card(card: CardOut, sheet: dict[str, Any]) -> tuple[dict[str, Any], str, list[str]]:
    """Drop facts that cite unknown sources or state numbers not in their source. Returns (body, status, dropped)."""
    index = {it["id"]: it for it in sheet.get("items", [])}
    facts, dropped = [], []
    for f in card.facts:
        item = index.get(f.source_id)
        if item is None:
            dropped.append(f"unknown source: {f.text}")
            continue
        allowed = _numbers(json.dumps(item, ensure_ascii=False))
        if not all(_number_ok(n, allowed) for n in _numbers(f.text)):
            dropped.append(f"number mismatch: {f.text}")
            continue
        facts.append({"text": f.text, "source_id": f.source_id, "source": source_info(item)})

    event_dates = {(it["date"], it["name"]) for it in index.values() if it.get("kind") == "event"}
    event_days = {d for d, _ in event_dates}
    events = [{"date": e.date.isoformat(), "name": e.name} for e in card.upcoming_events
              if e.date.isoformat() in event_days]

    held = any(it.get("kind") == "holding" for it in index.values())
    action = fit_action(card.action, card.lean, card.confidence if len(facts) >= 2 else "low", held)
    body = {
        "action": action,
        "action_reason": card.action_reason,
        "held": held,
        "thesis": card.thesis,
        "facts": facts,
        "risks": card.risks,
        "upcoming_events": events,
        "invalidation": card.invalidation,
        "dropped": dropped,
    }
    status = "ok" if len(facts) >= 2 else "insufficient"
    return body, status, dropped
