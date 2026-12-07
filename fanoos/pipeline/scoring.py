"""Score each card once its horizon has passed: did the asset beat its benchmark in the lean's direction?"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from fanoos.db.models import Asset, Card, CardScore
from fanoos.pipeline.facts import HORIZON_DAYS, close_on_or_before, price_series

HIT_MARGIN = 0.5  # percentage points beyond the benchmark for a positive/negative hit
NEUTRAL_BAND = 2.0  # neutral is a hit if within this many points of the benchmark
MAX_STALE_DAYS = 4  # end price may be at most this many days before the horizon end (weekends, holidays)


def is_hit(lean: str, ret: float, bench: float) -> bool:
    excess = ret - bench
    if lean == "positive":
        return excess > HIT_MARGIN
    if lean == "negative":
        return excess < -HIT_MARGIN
    return abs(excess) <= NEUTRAL_BAND


def _period_return(series: list[tuple[date, float]], start: date, end: date) -> tuple[float, float] | None:
    a, b = close_on_or_before(series, start), None
    for d, c in series:
        if d <= end:
            if d >= end - timedelta(days=MAX_STALE_DAYS):
                b = c
        else:
            break
    if a is None or b is None:
        return None
    return a, b


def run_scoring(session: Session, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    scored = no_data = 0
    cards = session.scalars(select(Card).outerjoin(CardScore).where(CardScore.card_id.is_(None)))
    for card in cards:
        created = card.created_at if card.created_at.tzinfo else card.created_at.replace(tzinfo=UTC)
        end = created + timedelta(days=HORIZON_DAYS[card.horizon])
        if end > now:
            continue
        start_d, end_d = created.date(), end.date()
        asset = session.get(Asset, card.asset_id)
        series = price_series(session, card.asset_id, start_d - timedelta(days=10))
        period = _period_return(series, start_d, end_d)
        if period is None:
            no_data += 1
            continue
        p0 = card.price_at_call or period[0]
        p1 = period[1]
        ret = (p1 - p0) / p0 * 100

        bench_ret = 0.0
        if asset and asset.benchmark_symbol and asset.benchmark_symbol != "USD":
            bench = session.scalar(select(Asset).where(Asset.symbol == asset.benchmark_symbol))
            if bench is None:
                no_data += 1
                continue
            bp = _period_return(price_series(session, bench.id, start_d - timedelta(days=10)), start_d, end_d)
            if bp is None:
                no_data += 1
                continue
            bench_ret = (bp[1] - bp[0]) / bp[0] * 100

        session.add(CardScore(card_id=card.id, price_at_call=p0, price_at_end=p1, return_pct=round(ret, 2),
                              benchmark_return_pct=round(bench_ret, 2), hit=is_hit(card.lean, ret, bench_ret)))
        scored += 1
    session.commit()
    return {"scored": scored, "no_price_data": no_data}
