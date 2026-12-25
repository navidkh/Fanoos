"""Pydantic models for the JSON the LLM must return."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

EventType = Literal[
    "earnings",
    "guidance",
    "regulation",
    "legal",
    "m_and_a",
    "product",
    "macro",
    "security_incident",
    "listing",
    "flows",
    "other",
]


class TriageItem(BaseModel):
    article_id: int
    assets: list[str] = Field(default_factory=list)
    event_type: EventType = "other"
    sentiment: int = Field(0, ge=-2, le=2)
    impact: int = Field(0, ge=0, le=3)
    summary: str = Field("", max_length=300)


class TriageOut(BaseModel):
    items: list[TriageItem]


class CardFact(BaseModel):
    text: str = Field(max_length=200)
    source_id: str


class CardEvent(BaseModel):
    date: date
    name: str


Action = Literal["consider_buying", "wait", "hold", "consider_adding", "consider_selling"]


class CardOut(BaseModel):
    asset: str
    horizon: Literal["week", "month"]
    lean: Literal["positive", "neutral", "negative"]
    confidence: Literal["low", "medium", "high"]
    action: Action | None = None
    action_reason: str = Field("", max_length=300)
    thesis: str = Field(max_length=300)
    facts: list[CardFact] = Field(min_length=1, max_length=6)
    risks: list[str] = Field(default_factory=list, max_length=4)
    upcoming_events: list[CardEvent] = Field(default_factory=list)
    invalidation: str = Field("", max_length=240)


class DiscoveryItem(BaseModel):
    name: str
    kind: Literal["stock", "crypto"]
    ticker_hint: str = ""
    reason: str = Field(max_length=300)
    headline_id: int | None = None


class DiscoveryOut(BaseModel):
    items: list[DiscoveryItem] = Field(default_factory=list, max_length=12)


class ScreenPick(BaseModel):
    symbol: str
    reason: str = Field(max_length=400)
    headline_id: int | None = None


class ScreenOut(BaseModel):
    items: list[ScreenPick] = Field(default_factory=list, max_length=8)
