from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fanoos.config import AssetConfig, BenchmarkConfig, Settings, Watchlist
from fanoos.db.models import Base


@pytest.fixture
def engine():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=__import__("sqlalchemy.pool", fromlist=["StaticPool"]).StaticPool)
    Base.metadata.create_all(eng)
    return eng


@pytest.fixture
def session(engine) -> Session:
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    yield s
    s.close()


@pytest.fixture
def settings() -> Settings:
    return Settings(database_url="sqlite://", anthropic_api_key="test", use_batch_api=False,
                    monthly_budget_usd=15.0, _env_file=None)


@pytest.fixture
def watchlist() -> Watchlist:
    return Watchlist(
        assets=[
            AssetConfig(symbol="ASML", name="ASML Holding", asset_class="stock", ticker="ASML",
                        exchange="NASDAQ", benchmark="SPX", aliases=["ASML"]),
            AssetConfig(symbol="BTC", name="Bitcoin", asset_class="crypto", coingecko_id="bitcoin",
                        benchmark="USD"),
        ],
        benchmarks=[BenchmarkConfig(symbol="SPX", name="S&P 500", ticker="^GSPC")],
    )


def message(text: str, inp: int = 1000, out: int = 200) -> SimpleNamespace:
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)],
                           usage=SimpleNamespace(input_tokens=inp, output_tokens=out, cache_read_input_tokens=0,
                                                 cache_creation_input_tokens=0))


class FakeAnthropic:
    """Answers messages.create with a function of the request; records calls."""

    def __init__(self, responder: Callable[[dict], str]):
        self.responder = responder
        self.calls: list[dict] = []
        self.messages = SimpleNamespace(create=self._create, batches=SimpleNamespace(
            create=self._batch_create, retrieve=self._batch_retrieve, results=self._batch_results,
            cancel=lambda _id: None))
        self._batch: list[dict] = []

    def _create(self, **kw):
        self.calls.append(kw)
        return message(self.responder(kw))

    def _batch_create(self, requests):
        self._batch = list(requests)
        return SimpleNamespace(id="b1", processing_status="ended")

    def _batch_retrieve(self, _id):
        return SimpleNamespace(id="b1", processing_status="ended")

    def _batch_results(self, _id):
        for r in self._batch:
            self.calls.append(r["params"])
            yield SimpleNamespace(custom_id=r["custom_id"], result=SimpleNamespace(
                type="succeeded", message=message(self.responder(r["params"]))))


def user_text(kw: dict) -> str:
    return kw["messages"][-1]["content"] if kw["messages"][-1]["role"] == "user" else ""


def seed_prices(session, asset_id: int, start: float, daily_pct: float, days: int = 120,
                end: date | None = None) -> None:
    from fanoos.db.models import PriceDaily

    end = end or date.today()
    price = start
    for i in range(days):
        d = end - timedelta(days=days - 1 - i)
        session.add(PriceDaily(asset_id=asset_id, date=d, close=round(price, 4)))
        price *= 1 + daily_pct / 100
    session.commit()


def now() -> datetime:
    return datetime.now(UTC)


__all__ = ["FakeAnthropic", "json", "seed_prices", "user_text", "now"]
