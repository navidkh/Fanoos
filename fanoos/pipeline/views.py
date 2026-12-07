"""Sonnet writes one weekly or monthly card per asset from its fact sheet."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from fanoos.config import Settings
from fanoos.db.models import Article, ArticleTag, Asset, Card
from fanoos.llm.client import LLMClient, load_prompt
from fanoos.llm.schemas import CardOut
from fanoos.pipeline.facts import NEWS_WINDOW_DAYS, build_fact_sheet, validate_card

log = logging.getLogger(__name__)
PROMPT_VERSION = "view_v1"
MAX_TOKENS = {"week": 1200, "month": 1600}


def _has_big_news(session: Session, asset_id: int, horizon: str) -> bool:
    since = datetime.now(UTC) - timedelta(days=NEWS_WINDOW_DAYS[horizon])
    return session.scalar(
        select(ArticleTag.article_id).join(Article, Article.id == ArticleTag.article_id)
        .where(ArticleTag.asset_id == asset_id, ArticleTag.impact >= 2, Article.published_at >= since).limit(1)
    ) is not None


def run_views(session: Session, settings: Settings, horizon: str, llm: LLMClient) -> dict:
    if horizon not in ("week", "month"):
        raise ValueError(horizon)
    status = llm.status()
    if status.mode == "blocked":
        return {"skipped": "budget"}

    assets = list(session.scalars(select(Asset).where(Asset.active.is_(True), Asset.is_benchmark.is_(False))
                                  .order_by(Asset.symbol)))
    if status.mode == "economy":
        assets = [a for a in assets if _has_big_news(session, a.id, horizon)]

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
    results = llm.run(stage=horizon, model=model, system=load_prompt(PROMPT_VERSION), items=items,
                      schema=CardOut)
    made, insufficient, failed = 0, 0, 0
    for cid, (asset, sheet) in sheets.items():
        card = results.get(cid)
        if card is None:
            failed += 1
            continue
        body, card_status, dropped = validate_card(card, sheet)
        if dropped:
            log.info("%s %s: dropped %d facts", asset.symbol, horizon, len(dropped))
        last_close = next((it["value"] for it in sheet["items"] if it["id"].endswith(":last_close")), None)
        session.add(Card(asset_id=asset.id, horizon=horizon, lean=card.lean,
                         confidence=card.confidence if card_status == "ok" else "low",
                         body=body, fact_sheet=sheet, prompt_version=PROMPT_VERSION, model=model,
                         status=card_status, price_at_call=last_close))
        made += 1
        insufficient += card_status != "ok"
    session.commit()
    return {"cards": made, "insufficient": insufficient, "failed": failed, "mode": status.mode}
