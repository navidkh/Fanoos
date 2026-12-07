"""Haiku tags each new article: which assets, event type, sentiment, impact, one-line summary."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from fanoos.config import Settings, Watchlist
from fanoos.db.models import Article, ArticleTag, Asset
from fanoos.llm.client import LLMClient, load_prompt
from fanoos.llm.pricing import estimate_tokens
from fanoos.llm.schemas import TriageOut
from fanoos.pipeline.ingest import watched_assets

log = logging.getLogger(__name__)
PROMPT_VERSION = "triage_v2"
ECONOMY_DAILY_CAP = 100


def _chunks(seq: list, n: int) -> list[list]:
    return [seq[i : i + n] for i in range(0, len(seq), n)]


def build_user_message(assets: list[Asset], articles: list[Article]) -> str:
    watch = [{"symbol": a.symbol, "name": a.name, "aliases": a.aliases or []} for a in assets]
    arts = [
        {"article_id": a.id, "title": a.title, "lead": (a.lead or "")[:400], "source": a.source,
         "published": a.published_at.date().isoformat()}
        for a in articles
    ]
    return ("Watchlist:\n" + json.dumps(watch, ensure_ascii=False)
            + "\n\nArticles:\n" + json.dumps(arts, ensure_ascii=False))


def run_triage(session: Session, settings: Settings, wl: Watchlist, llm: LLMClient) -> dict:
    status = llm.status()
    if status.mode == "blocked":
        return {"skipped": "budget"}
    cap = settings.triage_max_articles_per_day
    if status.mode == "economy":
        cap = min(cap, ECONOMY_DAILY_CAP)
    day_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    done_today = session.scalar(select(func.count(Article.id)).where(Article.triaged_at >= day_start)) or 0
    remaining = max(0, cap - done_today)
    if remaining == 0:
        return {"skipped": "daily cap reached", "triaged_today": done_today}

    recent = datetime.now(UTC) - timedelta(days=settings.news_lookback_days + 1)
    articles = list(session.scalars(
        select(Article).where(Article.triaged_at.is_(None), Article.published_at >= recent)
        .order_by(Article.published_at.desc()).limit(remaining)
    ))
    if not articles:
        return {"triaged": 0}

    watched = watched_assets(session)
    if not watched:
        return {"skipped": "watchlist is empty"}
    system = load_prompt(PROMPT_VERSION)
    chunks = _chunks(articles, settings.triage_batch_size)
    items = []
    for i, chunk in enumerate(chunks):
        user = build_user_message(watched, chunk)
        while estimate_tokens(system + user) > settings.haiku_max_prompt_tokens and len(chunk) > 1:
            chunk = chunk[: len(chunk) // 2]
            chunks[i] = chunk
            user = build_user_message(watched, chunk)
        items.append((f"c{i}", user, 220 * len(chunk) + 400))

    results = llm.run(stage="triage", model=settings.model_triage, system=system, items=items, schema=TriageOut)

    assets = {a.symbol: a for a in session.scalars(select(Asset).where(Asset.is_benchmark.is_(False)))}
    now = datetime.now(UTC)
    tagged = failed = 0
    for i, chunk in enumerate(chunks):
        out = results.get(f"c{i}")
        by_id = {a.id: a for a in chunk}
        if out is None:
            # Unusable reply: leave these articles for the next run (they drop out after the lookback window).
            failed += len(chunk)
            continue
        if out:
            for item in out.items:
                art = by_id.get(item.article_id)
                if not art:
                    continue
                for sym in dict.fromkeys(item.assets):
                    asset = assets.get(sym)
                    if asset is None:
                        continue
                    session.merge(ArticleTag(article_id=art.id, asset_id=asset.id, event_type=item.event_type,
                                             sentiment=item.sentiment, impact=item.impact,
                                             summary=item.summary or art.title, prompt_version=PROMPT_VERSION))
                    tagged += 1
        for art in chunk:
            art.triaged_at = now
    session.commit()
    return {"triaged": sum(len(c) for c in chunks) - failed, "failed": failed, "tags": tagged}


def repair_failed_triage(session: Session) -> int:
    """0.1.1 marked articles as tagged even when Claude's reply was unusable. If nothing at all was ever
    tagged, those articles were never really read: put the recent ones back in the queue."""
    if session.scalar(select(func.count()).select_from(ArticleTag)):
        return 0
    rows = list(session.scalars(select(Article).where(Article.triaged_at.is_not(None))))
    for a in rows:
        a.triaged_at = None
    session.commit()
    if rows:
        log.warning("re-queued %d articles whose tagging had failed", len(rows))
    return len(rows)
