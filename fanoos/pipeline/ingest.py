"""Fetch prices, news, fundamentals and macro events into the database. No LLM calls."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from fanoos.config import AssetConfig, Settings, Watchlist
from fanoos.db.models import Article, Asset, Fundamental, MacroEvent, PriceDaily
from fanoos.sources import fundamentals, macro, news, prices

log = logging.getLogger(__name__)


def sync_assets(session: Session, wl: Watchlist) -> dict[str, Asset]:
    """Make the assets table match the watchlist (benchmarks included, marked as such)."""
    existing = {a.symbol: a for a in session.scalars(select(Asset))}
    seen: set[str] = set()
    for a in wl.assets:
        row = existing.get(a.symbol) or Asset(symbol=a.symbol)
        row.name, row.asset_class, row.exchange = a.name, a.asset_class, a.exchange
        row.aliases, row.benchmark_symbol = a.aliases, a.benchmark
        row.is_benchmark, row.active = False, True
        session.add(row)
        seen.add(a.symbol)
    for b in wl.benchmarks:
        if b.symbol in seen:
            continue
        row = existing.get(b.symbol) or Asset(symbol=b.symbol)
        row.name, row.asset_class, row.is_benchmark, row.active = b.name, b.asset_class, True, True
        row.aliases = row.aliases or []
        session.add(row)
        seen.add(b.symbol)
    for sym, row in existing.items():
        if sym not in seen:
            row.active = False
    session.flush()
    return {a.symbol: a for a in session.scalars(select(Asset))}


def store_bars(session: Session, asset: Asset, bars: list[prices.Bar]) -> int:
    for b in bars:
        session.merge(PriceDaily(asset_id=asset.id, date=b.date, close=b.close, volume=b.volume))
    return len(bars)


def store_news(session: Session, items: list[news.NewsItem], lookback_days: int) -> int:
    cutoff = datetime.now(UTC) - timedelta(days=lookback_days + 1)
    added = 0
    seen_url: set[str] = set()
    seen_title: set[str] = set()
    for item in items:
        published = item.published_at if item.published_at.tzinfo else item.published_at.replace(tzinfo=UTC)
        if published < cutoff:
            continue
        uh, th = item.url_hash, item.title_hash
        if uh in seen_url or th in seen_title:
            continue
        seen_url.add(uh)
        seen_title.add(th)
        dup = session.scalar(select(Article.id).where((Article.url_hash == uh) | (Article.title_hash == th)))
        if dup:
            continue
        session.add(Article(url=item.url, url_hash=uh, title_hash=th, title=item.title, lead=item.lead or None,
                            source=item.source, published_at=published))
        added += 1
    session.flush()
    return added


def store_events(session: Session, events: list[macro.Event]) -> int:
    added = 0
    for e in events:
        exists = session.scalar(select(MacroEvent.id).where(
            MacroEvent.event_date == e.date, MacroEvent.region == e.region, MacroEvent.name == e.name))
        if not exists:
            session.add(MacroEvent(event_date=e.date, region=e.region, name=e.name, importance=e.importance,
                                   source=e.source))
            added += 1
    session.flush()
    return added


def _price_bars(client: httpx.Client, settings: Settings, cfg: AssetConfig | None, ticker: str | None,
                coingecko_id: str | None) -> list[prices.Bar]:
    if coingecko_id:
        return prices.coingecko_daily(client, coingecko_id, api_key=settings.coingecko_api_key)
    if ticker:
        return prices.yahoo_daily(client, ticker)
    return []


def run_ingest(session: Session, settings: Settings, wl: Watchlist, client: httpx.Client) -> dict:
    summary = {"prices": 0, "articles": 0, "events": 0, "fundamentals": 0, "errors": []}
    assets = sync_assets(session, wl)

    def guard(label: str, fn):
        try:
            return fn()
        except Exception as exc:  # one failing source must not stop the run
            log.warning("ingest %s failed: %s", label, exc)
            summary["errors"].append(f"{label}: {exc.__class__.__name__}")
            return None

    # Prices for watchlist assets and benchmarks
    for a in wl.assets:
        bars = guard(f"prices {a.symbol}", lambda a=a: _price_bars(
            client, settings, a, None if a.asset_class == "crypto" else a.price_ticker, a.coingecko_id))
        if bars:
            summary["prices"] += store_bars(session, assets[a.symbol], bars)
    for b in wl.benchmarks:
        bars = guard(f"prices {b.symbol}", lambda b=b: _price_bars(
            client, settings, None, b.ticker if not b.coingecko_id else None, b.coingecko_id))
        if bars:
            summary["prices"] += store_bars(session, assets[b.symbol], bars)

    # News
    items: list[news.NewsItem] = []
    for a in wl.assets:
        query = a.news_query or (f'"{a.name}" stock' if a.asset_class == "stock" else f"{a.name} crypto")
        got = guard(f"news {a.symbol}", lambda q=query: news.fetch_feed(
            client, news.google_news_url(q, settings.news_lookback_days), "Google News"))
        items.extend(got or [])
        if settings.finnhub_api_key and a.asset_class == "stock" and (a.exchange or "").upper() in (
                "NASDAQ", "NYSE"):
            got = guard(f"finnhub news {a.symbol}", lambda a=a: news.finnhub_company_news(
                client, a.price_ticker, settings.finnhub_api_key, settings.news_lookback_days))
            items.extend(got or [])
    for url in wl.feeds:
        items.extend(guard(f"feed {url}", lambda url=url: news.fetch_feed(client, url)) or [])
    summary["articles"] = store_news(session, items, settings.news_lookback_days)

    # Fundamentals
    today = date.today()
    for a in wl.assets:
        metrics: dict[str, float] = {}
        if a.asset_class == "stock" and settings.finnhub_api_key:
            metrics = guard(f"fundamentals {a.symbol}", lambda a=a: fundamentals.finnhub_metrics(
                client, a.price_ticker, settings.finnhub_api_key)) or {}
            source = "finnhub"
        elif a.defillama:
            tvl = guard(f"tvl {a.symbol}", lambda a=a: fundamentals.defillama_tvl(client, a.defillama))
            metrics = {"tvl_usd": tvl} if tvl else {}
            source = "defillama"
        for name, value in metrics.items():
            session.merge(Fundamental(asset_id=assets[a.symbol].id, as_of=today, metric=name, value=value,
                                      source=source))
            summary["fundamentals"] += 1

    # Macro calendar
    events = [macro.Event(e.date, e.name, e.region, e.importance, "config") for e in wl.events]
    if settings.fred_api_key:
        events.extend(guard("fred", lambda: macro.fred_upcoming(client, settings.fred_api_key)) or [])
    summary["events"] = store_events(session, events)

    session.commit()
    return summary
