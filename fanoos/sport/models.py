"""Database tables for the Sport tab: leagues, matches, odds, predictions and paper bets."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from fanoos.db.models import Base, BigId, JsonType, utcnow


class SportLeague(Base):
    __tablename__ = "sport_leagues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)  # API-Football league id
    code: Mapped[str] = mapped_column(String(24))
    name: Mapped[str] = mapped_column(String(128))
    country: Mapped[str | None] = mapped_column(String(64))
    season: Mapped[int | None] = mapped_column(Integer)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    history_season: Mapped[int | None] = mapped_column(Integer)  # previous season already loaded
    error: Mapped[str | None] = mapped_column(Text)


class SportTeam(Base):
    __tablename__ = "sport_teams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    logo: Mapped[str | None] = mapped_column(Text)


class SportMatch(Base):
    __tablename__ = "sport_matches"

    id: Mapped[int] = mapped_column(BigId, primary_key=True)  # API-Football fixture id
    league_id: Mapped[int] = mapped_column(ForeignKey("sport_leagues.id"), index=True)
    season: Mapped[int] = mapped_column(Integer)
    kickoff: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    round: Mapped[str | None] = mapped_column(String(64))
    home_id: Mapped[int] = mapped_column(ForeignKey("sport_teams.id"))
    away_id: Mapped[int] = mapped_column(ForeignKey("sport_teams.id"))
    status: Mapped[str] = mapped_column(String(8))  # NS, FT, AET, PEN, PST, CANC, ...
    home_goals: Mapped[int | None] = mapped_column(Integer)  # after 90 minutes
    away_goals: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SportOdds(Base):
    """A snapshot of bookmaker prices for one match. Best price and the average across bookmakers."""

    __tablename__ = "sport_odds"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("sport_matches.id"), index=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    bookmakers: Mapped[int] = mapped_column(Integer, default=0)
    best: Mapped[dict[str, Any]] = mapped_column(JsonType)  # selection -> best decimal odds
    avg: Mapped[dict[str, Any]] = mapped_column(JsonType)  # selection -> average decimal odds
    closing: Mapped[bool] = mapped_column(Boolean, default=False)


class SportPrediction(Base):
    __tablename__ = "sport_predictions"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("sport_matches.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    model: Mapped[dict[str, Any]] = mapped_column(JsonType)  # home/draw/away/over/under from the stats model
    market: Mapped[dict[str, Any] | None] = mapped_column(JsonType)  # bookmaker chances, margin removed
    final: Mapped[dict[str, Any]] = mapped_column(JsonType)  # what bets are judged on
    analysis: Mapped[dict[str, Any] | None] = mapped_column(JsonType)  # Claude: facts, risks, verdict
    model_version: Mapped[str] = mapped_column(String(24))


class SportBet(Base):
    """A paper bet: logged as if placed, settled on the result. No real money."""

    __tablename__ = "sport_bets"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("sport_matches.id"), index=True)
    prediction_id: Mapped[int | None] = mapped_column(ForeignKey("sport_predictions.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    market: Mapped[str] = mapped_column(String(8))  # 1X2 | OU25
    selection: Mapped[str] = mapped_column(String(8))  # home | draw | away | over | under
    odds: Mapped[float] = mapped_column(Float)
    prob: Mapped[float] = mapped_column(Float)
    edge: Mapped[float] = mapped_column(Float)
    stake: Mapped[float] = mapped_column(Float)
    closing_odds: Mapped[float | None] = mapped_column(Float)
    result: Mapped[str] = mapped_column(String(8), default="open")  # open | won | lost | void
    profit: Mapped[float | None] = mapped_column(Float)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SportUsage(Base):
    """API-Football requests per UTC day, to stay inside the free plan's 100."""

    __tablename__ = "sport_usage"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    requests: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
