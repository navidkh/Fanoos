"""Weekly scan of market news for stocks and coins outside the watchlist that may be worth a look."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from fanoos.config import Settings, Watchlist
from fanoos.db.models import Asset, Suggestion
from fanoos.llm.client import LLMClient, load_prompt
from fanoos.llm.schemas import DiscoveryOut
from fanoos.sources import news, search

log = logging.getLogger(__name__)
PROMPT_VERSION = "discover_v1"
QUERIES = [
    "stock beats estimates raises guidance",
    "shares jump record contract OR approval",
    "Stockholm stock rises report",
    "analyst upgrade stock buy rating",
    "crypto ETF inflows upgrade listing",
]
MAX_HEADLINES = 120
SUGGESTION_MEMORY_DAYS = 60


def collect_headlines(client: httpx.Client, wl: Watchlist, days: int = 7) -> list[news.NewsItem]:
    items: list[news.NewsItem] = []
    for q in QUERIES:
        try:
            items.extend(news.fetch_feed(client, news.google_news_url(q, days), "Google News"))
        except Exception as exc:
            log.warning("discover feed %r failed: %s", q, exc)
    for url in wl.feeds:
        try:
            items.extend(news.fetch_feed(client, url))
        except Exception as exc:
            log.warning("discover feed %s failed: %s", url, exc)
    seen, out = set(), []
    for it in sorted(items, key=lambda i: i.published_at, reverse=True):
        if it.title_hash not in seen:
            seen.add(it.title_hash)
            out.append(it)
    return out[:MAX_HEADLINES]


def resolve(client: httpx.Client, settings: Settings, name: str, kind: str, hint: str) -> search.Found | None:
    """Turn a name from a headline into a real, tradable listing."""
    queries = [q for q in (hint, name) if q]
    for q in queries:
        try:
            found = (search.yahoo_search(client, q) if kind == "stock"
                     else search.coingecko_search(client, q, settings.coingecko_api_key))
        except Exception as exc:
            log.warning("resolve %s failed: %s", q, exc)
            continue
        if kind == "crypto":
            found = [f for f in found if f.rank and f.rank <= 200]
        if found:
            return found[0]
    return None


def run_discover(session: Session, settings: Settings, wl: Watchlist, llm: LLMClient, client: httpx.Client) -> dict:
    status = llm.status()
    if status.mode != "normal":
        return {"skipped": f"budget mode {status.mode}"}
    headlines = collect_headlines(client, wl)
    if not headlines:
        return {"skipped": "no headlines"}

    watched = list(session.scalars(select(Asset).where(Asset.active.is_(True))))
    recent = datetime.now(UTC) - timedelta(days=SUGGESTION_MEMORY_DAYS)
    known = {a.symbol for a in watched} | {a.ticker for a in watched if a.ticker} | {
        a.coingecko_id for a in watched if a.coingecko_id}
    for s in session.scalars(select(Suggestion).where(Suggestion.created_at >= recent)):
        known |= {s.symbol, s.ticker, s.coingecko_id}

    user = ("Watchlist:\n" + json.dumps([{"symbol": a.symbol, "name": a.name} for a in watched], ensure_ascii=False)
            + "\n\nHeadlines:\n" + json.dumps([{"id": i, "title": h.title, "source": h.source,
                                                "date": h.published_at.date().isoformat()}
                                               for i, h in enumerate(headlines)], ensure_ascii=False))
    out = llm.json_call(stage="discover", model=settings.model_triage, system=load_prompt(PROMPT_VERSION),
                        user=user, schema=DiscoveryOut, max_tokens=1500)
    if out is None:
        return {"suggestions": 0, "failed": True}

    added = 0
    for item in out.items:
        found = resolve(client, settings, item.name, item.kind, item.ticker_hint)
        if found is None or {found.symbol, found.ticker, found.coingecko_id} & (known - {None}):
            continue
        h = headlines[item.headline_id] if item.headline_id is not None and 0 <= item.headline_id < len(headlines) \
            else None
        session.add(Suggestion(symbol=found.symbol, name=found.name, asset_class=found.asset_class,
                               ticker=found.ticker, coingecko_id=found.coingecko_id, exchange=found.exchange,
                               reason=item.reason, url=h.url if h else None, source=h.source if h else None))
        known |= {found.symbol, found.ticker, found.coingecko_id}
        added += 1
    session.commit()
    return {"suggestions": added, "headlines": len(headlines)}
