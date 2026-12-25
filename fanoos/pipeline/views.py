"""Sonnet writes one weekly or monthly card per asset from its fact sheet."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from fanoos.config import Settings
from fanoos.db.models import Article, ArticleTag, Asset, Card
from fanoos.llm.client import LLMClient, load_prompt
from fanoos.llm.schemas import CardOut
from fanoos.pipeline.facts import NEWS_WINDOW_DAYS, build_fact_sheet, validate_card
from fanoos.sources.article import fetch_text

log = logging.getLogger(__name__)
PROMPT_VERSION = "view_v2"
MAX_TOKENS = {"week": 1200, "month": 1600}


def _has_big_news(session: Session, asset_id: int, horizon: str) -> bool:
    since = datetime.now(UTC) - timedelta(days=NEWS_WINDOW_DAYS[horizon])
    return session.scalar(
        select(ArticleTag.article_id).join(Article, Article.id == ArticleTag.article_id)
        .where(ArticleTag.asset_id == asset_id, ArticleTag.impact >= 2, Article.published_at >= since).limit(1)
    ) is not None


BODIES_PER_ASSET = 3


def fetch_bodies(session: Session, assets: list[Asset], horizon: str, client: httpx.Client) -> int:
    """Read the full text of each asset's most important recent articles (once per article)."""
    since = datetime.now(UTC) - timedelta(days=NEWS_WINDOW_DAYS[horizon])
    fetched = 0
    for a in assets:
        rows = session.scalars(
            select(Article).join(ArticleTag, ArticleTag.article_id == Article.id)
            .where(ArticleTag.asset_id == a.id, ArticleTag.impact >= 2, Article.published_at >= since,
                   Article.body_fetched.is_not(True))
            .order_by(ArticleTag.impact.desc(), Article.published_at.desc()).limit(BODIES_PER_ASSET))
        for art in rows:
            try:
                art.body = fetch_text(client, art.url)
            except Exception as exc:  # unreachable or blocked site: keep the headline only
                log.info("article text for %s failed: %s", art.url, exc.__class__.__name__)
            art.body_fetched = True
            fetched += art.body is not None
    session.commit()
    return fetched


def run_views(session: Session, settings: Settings, horizon: str, llm: LLMClient,
              only: list[str] | None = None, batch: bool = False, client: httpx.Client | None = None) -> dict:
    """Write cards for every watched asset, or only the given symbols (then always one call each, no batch)."""
    if horizon not in ("week", "month"):
        raise ValueError(horizon)
    status = llm.status()
    if status.mode == "blocked":
        return {"skipped": "budget"}

    assets = list(session.scalars(select(Asset).where(Asset.active.is_(True), Asset.is_benchmark.is_(False))
                                  .order_by(Asset.symbol)))
    if only:
        assets = [a for a in assets if a.symbol in set(only)]
    elif status.mode == "economy":
        assets = [a for a in assets if _has_big_news(session, a.id, horizon)]

    if client is not None:
        fetch_bodies(session, assets, horizon, client)

    sheets: dict[str, tuple[Asset, dict]] = {}
    items = []
    for a in assets:
        sheet = build_fact_sheet(session, a, horizon, settings.view_max_articles_per_asset)
        if not sheet["items"]:
            continue
        cid = f"a{a.id}"
        sheets[cid] = (a, sheet)
        items.append((cid, f"Fact sheet:\n{json.dumps(sheet, ensure_ascii=False)}", MAX_TOKENS[horizon]))

    model = settings.model_views
    system = load_prompt(PROMPT_VERSION)
    if only and not batch:
        results = {cid: llm.json_call(stage=horizon, model=model, system=system, user=u, schema=CardOut,
                                      max_tokens=mt) for cid, u, mt in items}
    else:
        results = llm.run(stage=horizon, model=model, system=system, items=items, schema=CardOut)
    made, insufficient, failed = 0, 0, 0
    new_cards: list[Card] = []
    for cid, (asset, sheet) in sheets.items():
        card = results.get(cid)
        if card is None:
            failed += 1
            continue
        body, card_status, dropped = validate_card(card, sheet)
        if dropped:
            log.info("%s %s: dropped %d facts", asset.symbol, horizon, len(dropped))
        last_close = next((it["value"] for it in sheet["items"] if it["id"].endswith(":last_close")), None)
        row = Card(asset_id=asset.id, horizon=horizon, lean=card.lean,
                   confidence=card.confidence if card_status == "ok" else "low",
                   body=body, fact_sheet=sheet, prompt_version=PROMPT_VERSION, model=model,
                   status=card_status, price_at_call=last_close)
        session.add(row)
        new_cards.append(row)
        made += 1
        insufficient += card_status != "ok"
    session.commit()
    return {"cards": made, "insufficient": insufficient, "failed": failed, "mode": status.mode,
            "card_ids": [c.id for c in new_cards]}


FRESH_DAYS = {"week": 8, "month": 35}


def missing_views(session: Session, horizon: str, now: datetime | None = None) -> list[str]:
    """Watched assets with no recent card for this horizon (new assets, or a month that hasn't run yet)."""
    now = now or datetime.now(UTC)
    since = now - timedelta(days=FRESH_DAYS[horizon])
    out = []
    for a in session.scalars(select(Asset).where(Asset.active.is_(True), Asset.is_benchmark.is_(False))
                             .order_by(Asset.symbol)):
        last = session.scalar(select(Card.created_at).where(Card.asset_id == a.id, Card.horizon == horizon)
                              .order_by(Card.id.desc()).limit(1))
        if last is not None and last.tzinfo is None:
            last = last.replace(tzinfo=UTC)
        if last is None or last < since:
            out.append(a.symbol)
    return out


def run_fill(session: Session, settings: Settings, llm: LLMClient, client: httpx.Client | None = None) -> dict:
    """Write the views that are missing, so neither tab is ever empty."""
    done = {}
    for horizon in ("week", "month"):
        symbols = missing_views(session, horizon)
        if not symbols:
            continue
        res = llm.status()
        if res.mode == "blocked":
            return {"skipped": "budget", **done}
        out = run_views(session, settings, horizon, llm, only=symbols, batch=len(symbols) > 1, client=client)
        done[horizon] = out.get("cards", 0)
    return done or {"nothing_missing": True}
