"""Read models for the API. Every function returns plain dicts shaped like the front end's types."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from fanoos import __version__
from fanoos.config import Settings, load_watchlist
from fanoos.db.models import (
    Article,
    ArticleTag,
    Asset,
    Card,
    CardScore,
    Holding,
    JobRun,
    LlmCall,
    MacroEvent,
    Suggestion,
)
from fanoos.jobs import ASSET_JOB, JOB_NAMES
from fanoos.llm.client import budget_status, month_start
from fanoos.pipeline.facts import HORIZON_DAYS, fit_action, open_holding, pct, price_series, returns


def _iso(dt: datetime | date | None) -> str | None:
    if dt is None:
        return None
    if isinstance(dt, datetime) and dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.isoformat()


def _latest_card(session: Session, asset_id: int, horizon: str) -> Card | None:
    return session.scalar(select(Card).where(Card.asset_id == asset_id, Card.horizon == horizon)
                          .order_by(Card.id.desc()).limit(1))


def card_action(card: Card, held: bool) -> str:
    """Older cards (before 0.2) have no action; derive one so every card shows a suggestion."""
    b = card.body or {}
    action = b.get("action")
    if action and bool(b.get("held")) == held:
        return action
    return fit_action(None, card.lean, card.confidence, held)


def holding_dict(h: Holding | None, last_close: float | None) -> dict[str, Any] | None:
    if h is None:
        return None
    return {"id": h.id, "buy_price": h.buy_price, "buy_date": h.buy_date.isoformat() if h.buy_date else None,
            "quantity": h.quantity, "gain_pct": pct(h.buy_price, last_close) if h.buy_price else None,
            "value": round(h.quantity * last_close, 2) if h.quantity and last_close else None}


def odds(session: Session, horizon: str, lean: str, confidence: str) -> dict[str, Any]:
    """How often past calls with the same horizon, lean and confidence were right."""
    hits = [s.hit for s in session.scalars(
        select(CardScore).join(Card, Card.id == CardScore.card_id)
        .where(Card.horizon == horizon, Card.lean == lean, Card.confidence == confidence))]
    return {"calls": len(hits), "hits": sum(hits), "rate": _rate(len(hits), sum(hits))}


def card_dict(card: Card, held: bool = False) -> dict[str, Any]:
    b = card.body or {}
    return {"id": card.id, "horizon": card.horizon, "created_at": _iso(card.created_at), "lean": card.lean,
            "action": card_action(card, held), "action_reason": b.get("action_reason", ""),
            "confidence": card.confidence, "status": card.status, "thesis": b.get("thesis", ""),
            "facts": [{"text": f["text"], "source": f.get("source", {})} for f in b.get("facts", [])],
            "risks": b.get("risks", []), "upcoming_events": b.get("upcoming_events", []),
            "invalidation": b.get("invalidation", ""), "model": card.model}


def upcoming_events(session: Session, days: int) -> list[dict[str, Any]]:
    today = date.today()
    rows = session.scalars(select(MacroEvent).where(MacroEvent.event_date >= today,
                                                    MacroEvent.event_date <= today + timedelta(days=days))
                           .order_by(MacroEvent.event_date, MacroEvent.importance.desc()).limit(6))
    return [{"date": e.event_date.isoformat(), "name": e.name, "region": e.region, "importance": e.importance}
            for e in rows]


def today(session: Session, settings: Settings, horizon: str) -> dict[str, Any]:
    out_assets = []
    latest_ts = None
    for a in session.scalars(select(Asset).where(Asset.active.is_(True), Asset.is_benchmark.is_(False))
                             .order_by(Asset.symbol)):
        series = price_series(session, a.id, date.today() - timedelta(days=100))
        r = returns(series)
        card = _latest_card(session, a.id, horizon)
        if card and (latest_ts is None or card.created_at > latest_ts):
            latest_ts = card.created_at
        holding = open_holding(session, a.id)
        last = series[-1][1] if series else None
        out_assets.append({
            "symbol": a.symbol, "name": a.name, "asset_class": a.asset_class,
            "held": holding is not None, "holding": holding_dict(holding, last),
            "action": card_action(card, holding is not None) if card else None,
            "action_reason": (card.body or {}).get("action_reason") if card else None,
            "lean": card.lean if card else None, "confidence": card.confidence if card else None,
            "status": card.status if card else None, "thesis": (card.body or {}).get("thesis") if card else None,
            "card_date": _iso(card.created_at) if card else None,
            "last_close": series[-1][1] if series else None,
            "change_pct": r.get("ret_1w" if horizon == "week" else "ret_1m"),
            "spark": [round(c, 4) for _, c in series[-30:]],
        })
    return {"demo": False, "horizon": horizon, "generated_at": _iso(latest_ts),
            "budget": budget_status(session, settings).as_dict(),
            "events": upcoming_events(session, HORIZON_DAYS[horizon] * 2), "assets": out_assets}


def asset_detail(session: Session, symbol: str, horizon: str) -> dict[str, Any] | None:
    a = session.scalar(select(Asset).where(Asset.symbol == symbol))
    if a is None:
        return None
    series = price_series(session, a.id, date.today() - timedelta(days=180))
    card = _latest_card(session, a.id, horizon)
    holding = open_holding(session, a.id)
    held = holding is not None
    preparing = bool(session.scalar(select(JobRun.id).where(JobRun.name == f"{ASSET_JOB}{a.symbol}",
                                                            JobRun.status.in_(("requested", "running")))))
    other_h = "month" if horizon == "week" else "week"
    other = _latest_card(session, a.id, other_h)
    hist_rows = session.execute(
        select(Card, CardScore).outerjoin(CardScore, CardScore.card_id == Card.id)
        .where(Card.asset_id == a.id).order_by(Card.id.desc()).limit(12)).all()
    news_rows = session.execute(
        select(Article, ArticleTag).join(ArticleTag, ArticleTag.article_id == Article.id)
        .where(ArticleTag.asset_id == a.id, ArticleTag.impact >= 1)
        .order_by(Article.published_at.desc()).limit(8)).all()
    return {
        "demo": False,
        "asset": {"symbol": a.symbol, "name": a.name, "asset_class": a.asset_class, "exchange": a.exchange,
                  "watched": bool(a.active and not a.is_benchmark)},
        "holding": holding_dict(holding, series[-1][1] if series else None),
        "preparing": preparing,
        "odds": odds(session, card.horizon, card.lean, card.confidence) if card else None,
        "last_close": series[-1][1] if series else None,
        "change": returns(series),
        "prices": [{"date": d.isoformat(), "close": round(c, 4)} for d, c in series[-120:]],
        "card": card_dict(card, held) if card else None,
        "other": {"horizon": other_h, "lean": other.lean, "confidence": other.confidence,
                  "action": card_action(other, held)} if other else None,
        "history": [{"id": c.id, "created_at": _iso(c.created_at), "horizon": c.horizon, "lean": c.lean,
                     "confidence": c.confidence,
                     "score": {"return_pct": s.return_pct, "benchmark_return_pct": s.benchmark_return_pct,
                               "hit": s.hit} if s else None} for c, s in hist_rows],
        "news": [{"title": art.title, "url": art.url, "source": art.source,
                  "date": _iso(art.published_at), "sentiment": t.sentiment, "impact": t.impact,
                  "summary": t.summary} for art, t in news_rows],
    }


def _rate(calls: int, hits: int) -> float | None:
    return round(hits / calls * 100, 1) if calls else None


def record(session: Session) -> dict[str, Any]:
    rows = session.execute(select(Card, CardScore, Asset).join(CardScore, CardScore.card_id == Card.id)
                           .join(Asset, Asset.id == Card.asset_id).order_by(Card.id.desc())).all()

    def agg(key) -> list[dict[str, Any]]:
        groups: dict[str, list[bool]] = {}
        for c, s, a in rows:
            groups.setdefault(key(c, a), []).append(s.hit)
        return [{"key": k, "calls": len(v), "hits": sum(v), "rate": _rate(len(v), sum(v))}
                for k, v in groups.items()]

    order = {"high": 0, "medium": 1, "low": 2}
    return {
        "demo": False,
        "by_horizon": sorted(agg(lambda c, a: c.horizon), key=lambda g: g["key"] != "week"),
        "by_confidence": sorted(agg(lambda c, a: c.confidence), key=lambda g: order.get(g["key"], 9)),
        "by_class": agg(lambda c, a: a.asset_class),
        "recent": [{"symbol": a.symbol, "horizon": c.horizon, "lean": c.lean, "confidence": c.confidence,
                    "created_at": _iso(c.created_at), "return_pct": s.return_pct,
                    "benchmark_return_pct": s.benchmark_return_pct, "hit": s.hit} for c, s, a in rows[:15]],
        "pending": session.scalar(select(func.count(Card.id)).outerjoin(CardScore)
                                  .where(CardScore.card_id.is_(None))) or 0,
    }


def status(session: Session, settings: Settings) -> dict[str, Any]:
    by_stage = session.execute(
        select(LlmCall.stage, func.count(LlmCall.id), func.coalesce(func.sum(LlmCall.cost_usd), 0.0),
               func.coalesce(func.sum(LlmCall.input_tokens), 0), func.coalesce(func.sum(LlmCall.output_tokens), 0),
               func.sum(case((LlmCall.status.in_(("ok", "budget_blocked")), 0), else_=1)))
        .where(LlmCall.ts >= month_start()).group_by(LlmCall.stage)).all()
    jobs = []
    for name in JOB_NAMES:
        last = session.scalar(select(JobRun).where(JobRun.name == name, JobRun.status != "requested")
                              .order_by(JobRun.id.desc()).limit(1))
        pending = session.scalar(select(func.count(JobRun.id)).where(JobRun.name == name,
                                                                     JobRun.status.in_(("requested", "running"))))
        jobs.append({"name": name, "pending": bool(pending),
                     "last": {"status": last.status, "finished_at": _iso(last.finished_at),
                              "message": (last.message or "")[:300]} if last else None})
    sched = load_watchlist().schedule
    return {
        "demo": False,
        "budget": budget_status(session, settings).as_dict(),
        "by_stage": [{"stage": s, "calls": n, "failed": int(f or 0), "cost_usd": round(c, 4), "input_tokens": int(i),
                      "output_tokens": int(o)} for s, n, c, i, o, f in by_stage],
        "jobs": jobs,
        "counts": {
            "assets": session.scalar(select(func.count(Asset.id)).where(Asset.active.is_(True),
                                                                        Asset.is_benchmark.is_(False))) or 0,
            "articles": session.scalar(select(func.count(Article.id))) or 0,
            "tagged": session.scalar(select(func.count(func.distinct(ArticleTag.article_id)))) or 0,
            "cards": session.scalar(select(func.count(Card.id))) or 0,
        },
        "config": {"version": __version__, "finnhub_set": bool(settings.finnhub_api_key),
                   "sport_set": bool(settings.api_football_key),
                   "model_triage": settings.model_triage, "model_views": settings.model_views,
                   "use_batch_api": settings.use_batch_api, "api_key_set": bool(settings.anthropic_api_key),
                   "telegram_set": bool(settings.telegram_bot_token and settings.telegram_chat_id),
                   "schedule": sched.model_dump()},
    }


def ideas(session: Session, horizon: str) -> dict[str, Any]:
    """Assets you don't own with a 'consider buying' view, strongest first, plus new suggestions."""
    rank = {"high": 0, "medium": 1, "low": 2}
    picks = []
    for a in session.scalars(select(Asset).where(Asset.active.is_(True), Asset.is_benchmark.is_(False))):
        if open_holding(session, a.id) is not None:
            continue
        card = _latest_card(session, a.id, horizon)
        if card is None or card.status != "ok" or card_action(card, False) != "consider_buying":
            continue
        other_h = "month" if horizon == "week" else "week"
        other = _latest_card(session, a.id, other_h)
        other_action = card_action(other, False) if other is not None and other.status == "ok" else None
        b = card.body or {}
        picks.append({"symbol": a.symbol, "name": a.name, "asset_class": a.asset_class, "lean": card.lean,
                      "confidence": card.confidence, "reason": b.get("action_reason") or b.get("thesis", ""),
                      "card_date": _iso(card.created_at), "both": other_action == "consider_buying",
                      "other": {"horizon": other_h, "action": other_action} if other_action else None,
                      "odds": odds(session, card.horizon, card.lean, card.confidence)})
    # Positive on both horizons first, then by confidence.
    picks.sort(key=lambda p: (not p["both"], rank.get(p["confidence"], 9), p["symbol"]))
    sugg = session.scalars(select(Suggestion).where(Suggestion.status == "new").order_by(Suggestion.id.desc())
                           .limit(12))
    last_scan = session.scalar(select(JobRun).where(JobRun.name == "discover", JobRun.status == "ok")
                               .order_by(JobRun.id.desc()).limit(1))
    return {
        "demo": False, "horizon": horizon, "picks": picks,
        "suggestions": [{"id": s.id, "symbol": s.symbol, "name": s.name, "asset_class": s.asset_class,
                         "exchange": s.exchange, "reason": s.reason, "url": s.url, "source": s.source,
                         "created_at": _iso(s.created_at)} for s in sugg],
        "last_scan": _iso(last_scan.finished_at) if last_scan else None,
    }
