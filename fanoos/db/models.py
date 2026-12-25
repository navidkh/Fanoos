"""SQLAlchemy models. These are the source of truth for the schema in v1."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

JsonType = JSON().with_variant(JSONB(), "postgresql")
BigId = BigInteger().with_variant(Integer(), "sqlite")


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Asset(Base):
    __tablename__ = "assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    asset_class: Mapped[str] = mapped_column(String(16))
    exchange: Mapped[str | None] = mapped_column(String(32))
    aliases: Mapped[list[str]] = mapped_column(JsonType, default=list)
    benchmark_symbol: Mapped[str | None] = mapped_column(String(32))
    is_benchmark: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Where prices and news come from. Kept in the database so assets can be added in the app.
    ticker: Mapped[str | None] = mapped_column(String(32))  # Yahoo-style, e.g. VOLV-B.ST
    coingecko_id: Mapped[str | None] = mapped_column(String(64))
    defillama: Mapped[str | None] = mapped_column(String(64))
    news_query: Mapped[str | None] = mapped_column(String(160))
    origin: Mapped[str | None] = mapped_column(String(16))  # config | app | discovered
    removed: Mapped[bool | None] = mapped_column(Boolean, default=False)  # removed in the app; config won't re-add


class Article(Base):
    __tablename__ = "articles"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    url: Mapped[str] = mapped_column(Text)
    url_hash: Mapped[str] = mapped_column(String(64), unique=True)
    title_hash: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(Text)
    lead: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str | None] = mapped_column(Text)  # main text, fetched only for important articles
    body_fetched: Mapped[bool | None] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(128))
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    triaged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    tags: Mapped[list[ArticleTag]] = relationship(back_populates="article", cascade="all, delete-orphan")

    __table_args__ = (Index("articles_untriaged", "fetched_at", postgresql_where=triaged_at.is_(None)),)


class ArticleTag(Base):
    __tablename__ = "article_tags"

    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(32))
    sentiment: Mapped[int] = mapped_column(SmallInteger)
    impact: Mapped[int] = mapped_column(SmallInteger)
    summary: Mapped[str] = mapped_column(Text)
    prompt_version: Mapped[str] = mapped_column(String(32))

    article: Mapped[Article] = relationship(back_populates="tags")


class PriceDaily(Base):
    __tablename__ = "prices_daily"

    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float | None] = mapped_column(Float)


class Fundamental(Base):
    __tablename__ = "fundamentals"

    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), primary_key=True)
    as_of: Mapped[date] = mapped_column(Date, primary_key=True)
    metric: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(64))


class MacroEvent(Base):
    __tablename__ = "macro_events"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    event_date: Mapped[date] = mapped_column(Date)
    region: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(160))
    importance: Mapped[int] = mapped_column(SmallInteger, default=2)
    source: Mapped[str] = mapped_column(String(64))
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"))  # set for company events (earnings)

    __table_args__ = (UniqueConstraint("event_date", "region", "name"),)


class Card(Base):
    __tablename__ = "cards"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), index=True)
    horizon: Mapped[str] = mapped_column(String(8))  # week | month
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    lean: Mapped[str] = mapped_column(String(8))
    confidence: Mapped[str] = mapped_column(String(8))
    body: Mapped[dict[str, Any]] = mapped_column(JsonType)
    fact_sheet: Mapped[dict[str, Any]] = mapped_column(JsonType)
    prompt_version: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="ok")  # ok | insufficient
    price_at_call: Mapped[float | None] = mapped_column(Float)

    asset: Mapped[Asset] = relationship()
    score: Mapped[CardScore | None] = relationship(back_populates="card", uselist=False)


class CardScore(Base):
    __tablename__ = "card_scores"

    card_id: Mapped[int] = mapped_column(ForeignKey("cards.id", ondelete="CASCADE"), primary_key=True)
    scored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    price_at_call: Mapped[float] = mapped_column(Float)
    price_at_end: Mapped[float] = mapped_column(Float)
    return_pct: Mapped[float] = mapped_column(Float)
    benchmark_return_pct: Mapped[float] = mapped_column(Float)
    hit: Mapped[bool] = mapped_column(Boolean)

    card: Mapped[Card] = relationship(back_populates="score")


class LlmCall(Base):
    __tablename__ = "llm_calls"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    stage: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(64))
    batch: Mapped[bool] = mapped_column(Boolean, default=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(24))  # ok | error | invalid_output | truncated | budget_blocked


class JobRun(Base):
    """Job history, and manual run requests from the app (status=requested)."""

    __tablename__ = "job_runs"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(32), index=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16))  # requested | running | ok | error | skipped
    message: Mapped[str | None] = mapped_column(Text)


class Holding(Base):
    """Something the user owns. A closed holding (sold) is kept for history."""

    __tablename__ = "holdings"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), index=True)
    buy_price: Mapped[float | None] = mapped_column(Float)
    buy_date: Mapped[date | None] = mapped_column(Date)
    quantity: Mapped[float | None] = mapped_column(Float)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    asset: Mapped[Asset] = relationship()


class Suggestion(Base):
    """An asset outside the watchlist that the weekly news scan thinks is worth a look."""

    __tablename__ = "suggestions"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    symbol: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(128))
    asset_class: Mapped[str] = mapped_column(String(16))
    ticker: Mapped[str | None] = mapped_column(String(32))
    coingecko_id: Mapped[str | None] = mapped_column(String(64))
    exchange: Mapped[str | None] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), default="new")  # new | added | dismissed


class Alert(Base):
    """Telegram alerts already sent, so each piece of news alerts once."""

    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), index=True)
    article_id: Mapped[int | None] = mapped_column(ForeignKey("articles.id", ondelete="SET NULL"))
    card_id: Mapped[int | None] = mapped_column(ForeignKey("cards.id", ondelete="SET NULL"))
    text: Mapped[str] = mapped_column(Text)
