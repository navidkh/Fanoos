"""Add and remove watched assets from the app."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from fanoos.db.models import Asset, Holding
from fanoos.sources.search import Found


def default_benchmark(session: Session, found: Found) -> str:
    have = set(session.scalars(select(Asset.symbol)))
    if found.asset_class == "crypto":
        return "USD" if found.symbol == "BTC" else ("BTC" if "BTC" in have else "USD")
    if found.ticker and found.ticker.endswith(".ST") and "OMXS30" in have:
        return "OMXS30"
    return "SPX" if "SPX" in have else "USD"


def add_asset(session: Session, found: Found, origin: str = "app") -> Asset:
    row = session.scalar(select(Asset).where(Asset.symbol == found.symbol))
    if row is not None and row.is_benchmark and not row.active:
        row = None
    if row is not None and (row.ticker or row.coingecko_id) and (row.ticker, row.coingecko_id) != (
            found.ticker, found.coingecko_id) and row.active and not row.removed:
        # Same short symbol, different listing: keep both by using the full ticker.
        found = Found(found.ticker or f"{found.symbol}-{found.coingecko_id}", found.name, found.asset_class,
                      found.ticker, found.coingecko_id, found.exchange)
        row = session.scalar(select(Asset).where(Asset.symbol == found.symbol))
    if row is None:
        row = Asset(symbol=found.symbol, aliases=[])
        session.add(row)
    row.name, row.asset_class, row.exchange = found.name, found.asset_class, found.exchange
    row.ticker, row.coingecko_id = found.ticker, found.coingecko_id
    row.aliases = list(dict.fromkeys([*(row.aliases or []), found.name]))
    row.benchmark_symbol = default_benchmark(session, found)
    row.is_benchmark, row.active, row.removed = False, True, False
    row.origin = row.origin if row.origin == "config" else origin
    session.flush()
    return row


class AssetHeld(Exception):
    pass


def remove_asset(session: Session, symbol: str) -> bool:
    """Stop watching an asset. Refused while you own it, so a holding is never left unmonitored."""
    row = session.scalar(select(Asset).where(Asset.symbol == symbol, Asset.is_benchmark.is_(False)))
    if row is None:
        return False
    if session.scalar(select(Holding.id).where(Holding.asset_id == row.id, Holding.closed_at.is_(None))):
        raise AssetHeld(symbol)
    row.active, row.removed = False, True
    session.flush()
    return True
