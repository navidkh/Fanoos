"""Telegram alerts when important news hits something the user owns."""

from __future__ import annotations

import html
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from fanoos.config import Settings
from fanoos.db.models import Alert, Article, ArticleTag, Asset, Card, Holding
from fanoos.llm.client import LLMClient
from fanoos.pipeline.views import run_views
from fanoos.report.notify import ACTION_WORD, send_telegram

log = logging.getLogger(__name__)
MAX_ASSETS_PER_RUN = 5
FRESH_HOURS = 48


def alert_worthy(tag: ArticleTag) -> bool:
    """Clearly bad news of some weight, or anything the tagger rates as top impact."""
    return (tag.impact >= 2 and tag.sentiment <= -1) or tag.impact >= 3


def pending_alerts(session: Session) -> dict[int, list[tuple[Article, ArticleTag]]]:
    held_ids = set(session.scalars(select(Holding.asset_id).where(Holding.closed_at.is_(None))))
    if not held_ids:
        return {}
    since = datetime.now(UTC) - timedelta(hours=FRESH_HOURS)
    done = {(a, b) for a, b in session.execute(select(Alert.asset_id, Alert.article_id))}
    rows = session.execute(
        select(Article, ArticleTag).join(ArticleTag, ArticleTag.article_id == Article.id)
        .where(ArticleTag.asset_id.in_(held_ids), Article.published_at >= since)
        .order_by(ArticleTag.impact.desc(), Article.published_at.desc())).all()
    out: dict[int, list[tuple[Article, ArticleTag]]] = {}
    for art, tag in rows:
        if alert_worthy(tag) and (tag.asset_id, art.id) not in done:
            out.setdefault(tag.asset_id, []).append((art, tag))
    return out


def render_alert(asset: Asset, news: list[tuple[Article, ArticleTag]], card: Card | None, public_url: str) -> str:
    art, tag = news[0]
    lines = [f"<b>Fanoos alert: {html.escape(asset.symbol)}</b> ({html.escape(asset.name)})",
             f"{'Bad' if tag.sentiment < 0 else 'Important'} news: {html.escape(tag.summary)}",
             f'<a href="{html.escape(art.url)}">{html.escape(art.source)}</a>']
    if len(news) > 1:
        lines.append(f"Plus {len(news) - 1} more important article{'s' if len(news) > 2 else ''}.")
    if card is not None:
        b = card.body or {}
        action = ACTION_WORD.get(b.get("action", ""), card.lean)
        lines.append(f"\nFresh 1-week view: <b>{action}</b>, {card.confidence} confidence.")
        if b.get("action_reason"):
            lines.append(html.escape(b["action_reason"]))
    if public_url:
        link = f"{public_url.rstrip('/')}/asset/{asset.symbol}"
        lines.append(f'\n<a href="{html.escape(link)}">Open in Fanoos</a>')
    lines.append("<i>Decision support only, not financial advice.</i>")
    return "\n".join(lines)


def run_alerts(session: Session, settings: Settings, llm: LLMClient | None, send=send_telegram) -> dict:
    if not (settings.telegram_bot_token and settings.telegram_chat_id):
        return {"skipped": "Telegram not set up"}
    pending = pending_alerts(session)
    sent = 0
    for asset_id, news in list(pending.items())[:MAX_ASSETS_PER_RUN]:
        asset = session.get(Asset, asset_id)
        card = None
        if llm is not None:
            try:
                res = run_views(session, settings, "week", llm, only=[asset.symbol])
                if res.get("card_ids"):
                    card = session.get(Card, res["card_ids"][0])
            except Exception as exc:  # the alert still goes out without a fresh view
                log.warning("alert view for %s failed: %s", asset.symbol, exc)
        text = render_alert(asset, news, card, settings.public_url)
        try:
            send(settings, text)
        except Exception as exc:
            log.warning("telegram alert for %s failed: %s", asset.symbol, exc)
            continue
        for art, _ in news:
            session.add(Alert(asset_id=asset_id, article_id=art.id, card_id=card.id if card else None, text=text))
        sent += 1
    session.commit()
    return {"alerts": sent}
