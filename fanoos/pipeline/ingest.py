"""Fetch prices, news, fundamentals and macro events into the database. No LLM calls."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from fanoos.config import Settings, Watchlist
from fanoos.db.models import Article, Asset, Fundamental, MacroEvent, PriceDaily
from fanoos.sources import fundamentals, macro, news, prices

log = logging.getLogger(__name__)


def sync_assets(session: Session, wl: Watchlist) -> dict[str, Asset]:
    """Bring assets from watchlist.yaml into the database. The database is the real watchlist: assets
    added in the app stay, and assets removed in the app are not re-added from the file."""
    existing = {a.symbol: a for a in session.scalars(select(Asset))}
    in_config: set[str] = set()
    for a in wl.assets:
        in_config.add(a.symbol)
        row = existing.get(a.symbol)
        if row is not None and row.removed:
            continue
        if row is None:
            row = Asset(symbol=a.symbol, origin="config")
            session.add(row)
        row.name, row.asset_class, row.exchange = a.name, a.asset_class, a.exchange
        row.aliases, row.benchmark_symbol = a.aliases, a.benchmark
        row.ticker = a.ticker or (a.symbol if a.asset_class == "stock" else None)
        row.coingecko_id, row.defillama, row.news_query = a.coingecko_id, a.defillama, a.news_query
        row.is_benchmark, row.active, row.removed = False, True, False
        row.origin = row.origin or "config"
    for b in wl.benchmarks:
        in_config.add(b.symbol)
        row = existing.get(b.symbol)
        if row is None:
            row = Asset(symbol=b.symbol, origin="config", aliases=[])
            session.add(row)
        if not row.is_benchmark and row.active and not row.removed:
            continue  # also a watched asset: keep it as one
        row.name, row.asset_class, row.is_benchmark, row.active = b.name, b.asset_class, True, True
        row.ticker, row.coingecko_id = b.ticker, b.coingecko_id
        row.origin = row.origin or "config"
    for sym, row in existing.items():
        # Only assets that came from the file leave when they leave the file.
        if sym not in in_config and (row.origin or "config") == "config":
            row.active = False
    session.flush()
    return {a.symbol: a for a in session.scalars(select(Asset))}


def watched_assets(session: Session) -> list[Asset]:
    return list(session.scalars(select(Asset).where(Asset.active.is_(True), Asset.is_benchmark.is_(False))
                                .order_by(Asset.symbol)))


def news_query_for(a: Asset) -> str:
    return a.news_query or (f'"{a.name}" stock' if a.asset_class == "stock" else f"{a.name} crypto")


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


def store_events(session: Session, events: list[macro.Event], asset_id: int | None = None) -> int:
    added = 0
    for e in events:
        if asset_id is not None:
            # A company has one upcoming report: drop older guesses for it when the date moves.
            for old in session.scalars(select(MacroEvent).where(MacroEvent.asset_id == asset_id,
                                                                 MacroEvent.event_date >= date.today())):
                if old.event_date != e.date or old.name != e.name:
                    session.delete(old)
            session.flush()
        exists = session.scalar(select(MacroEvent.id).where(
            MacroEvent.event_date == e.date, MacroEvent.region == e.region, MacroEvent.name == e.name))
        if not exists:
            session.add(MacroEvent(event_date=e.date, region=e.region, name=e.name, importance=e.importance,
                                   source=e.source, asset_id=asset_id))
            added += 1
    session.flush()
    return added


def _price_bars(client: httpx.Client, settings: Settings, a: Asset) -> list[prices.Bar]:
    if a.coingecko_id:
        return prices.coingecko_daily(client, a.coingecko_id, api_key=settings.coingecko_api_key)
    ticker = a.ticker or (a.symbol if a.asset_class == "stock" else None)
    if ticker:
        return prices.yahoo_daily(client, ticker)
    return []


def run_ingest(session: Session, settings: Settings, wl: Watchlist, client: httpx.Client,
               only: list[str] | None = None) -> dict:
    """Fetch everything for the watched assets (or only the given symbols)."""
    summary = {"prices": 0, "articles": 0, "events": 0, "fundamentals": 0, "errors": []}
    sync_assets(session, wl)
    active = list(session.scalars(select(Asset).where(Asset.active.is_(True)).order_by(Asset.symbol)))
    watched = [a for a in active if not a.is_benchmark]
    if only:
        wanted = set(only)
        bench = {a.benchmark_symbol for a in watched if a.symbol in wanted}
        active = [a for a in active if a.symbol in wanted or a.symbol in bench]
        watched = [a for a in watched if a.symbol in wanted]

    def guard(label: str, fn):
        try:
            return fn()
        except Exception as exc:  # one failing source must not stop the run
            log.warning("ingest %s failed: %s", label, exc)
            summary["errors"].append(f"{label}: {exc.__class__.__name__}")
            return None

    # Prices for watched assets and benchmarks
    for a in active:
        bars = guard(f"prices {a.symbol}", lambda a=a: _price_bars(client, settings, a))
        if bars:
            summary["prices"] += store_bars(session, a, bars)

    # News
    items: list[news.NewsItem] = []
    for a in watched:
        got = guard(f"news {a.symbol}", lambda a=a: news.fetch_feed(
            client, news.google_news_url(news_query_for(a), settings.news_lookback_days), "Google News"))
        items.extend(got or [])
        got = guard(f"bing news {a.symbol}", lambda a=a: news.fetch_feed(
            client, news.bing_news_url(news_query_for(a)), "Bing News"))
        items.extend(got or [])
        if settings.finnhub_api_key and a.asset_class == "stock" and (a.exchange or "").upper() in (
                "NASDAQ", "NYSE", "NMS", "NYQ", "NGM", "NCM"):
            got = guard(f"finnhub news {a.symbol}", lambda a=a: news.finnhub_company_news(
                client, a.ticker or a.symbol, settings.finnhub_api_key, settings.news_lookback_days))
            items.extend(got or [])
    if not only:
        for url in wl.feeds:
            items.extend(guard(f"feed {url}", lambda url=url: news.fetch_feed(client, url)) or [])
    summary["articles"] = store_news(session, items, settings.news_lookback_days)

    # Fundamentals
    today = date.today()
    for a in watched:
        metrics: dict[str, float] = {}
        source = ""
        if a.asset_class == "stock" and settings.finnhub_api_key:
            sym = a.ticker or a.symbol
            metrics = guard(f"fundamentals {a.symbol}", lambda sym=sym: fundamentals.finnhub_metrics(
                client, sym, settings.finnhub_api_key)) or {}
            metrics.update(guard(f"analysts {a.symbol}", lambda sym=sym: fundamentals.finnhub_recommendations(
                client, sym, settings.finnhub_api_key)) or {})
            metrics.update(guard(f"insiders {a.symbol}", lambda sym=sym: fundamentals.finnhub_insider_sentiment(
                client, sym, settings.finnhub_api_key)) or {})
            nxt = guard(f"earnings {a.symbol}", lambda sym=sym: fundamentals.finnhub_next_earnings(
                client, sym, settings.finnhub_api_key))
            if nxt and nxt.get("date"):
                est = nxt.get("epsEstimate")
                name = f"{a.symbol} earnings report" + (f" (EPS estimate {est:.2f})" if isinstance(est, int | float)
                                                        else "")
                store_events(session, [macro.Event(date.fromisoformat(nxt["date"]), name, a.symbol, 3, "finnhub")],
                             asset_id=a.id)
            source = "finnhub"
        elif a.defillama:
            tvl = guard(f"tvl {a.symbol}", lambda a=a: fundamentals.defillama_tvl(client, a.defillama))
            metrics = {"tvl_usd": tvl} if tvl else {}
            source = "defillama"
        for name, value in metrics.items():
            session.merge(Fundamental(asset_id=a.id, as_of=today, metric=name, value=value, source=source))
            summary["fundamentals"] += 1

    # Macro calendar
    if not only:
        events = [macro.Event(e.date, e.name, e.region, e.importance, "config") for e in wl.events]
        if settings.fred_api_key:
            events.extend(guard("fred", lambda: macro.fred_upcoming(client, settings.fred_api_key)) or [])
        summary["events"] = store_events(session, events)

    session.commit()
    return summary
