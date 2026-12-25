"""Settings from the environment plus the watchlist YAML."""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./data/fanoos.db"
    watchlist_path: Path = Path("config/watchlist.yaml")
    web_dist: Path = Path("web/dist")
    demo_mode: bool = False
    run_worker: bool = False  # run scheduled jobs inside the API process (single-container setup)
    timezone: str = "Europe/Stockholm"

    # Claude API
    anthropic_api_key: str = ""
    model_triage: str = "claude-haiku-5-5"
    model_views: str = "claude-sonnet-5-5"
    monthly_budget_usd: float = 15.0
    budget_warn_ratio: float = 0.8
    use_batch_api: bool = True
    batch_poll_seconds: int = 30
    batch_max_wait_seconds: int = 6 * 3600

    # Pipeline limits
    triage_max_articles_per_day: int = 300
    triage_batch_size: int = 20
    view_max_articles_per_asset: int = 15
    haiku_max_prompt_tokens: int = 90_000
    news_lookback_days: int = 3

    # Data sources (all optional)
    finnhub_api_key: str = ""
    fred_api_key: str = ""
    coingecko_api_key: str = ""

    # Sport (football paper betting). Free key at dashboard.api-football.com: 100 requests a day.
    api_football_key: str = ""
    sport_leagues: str = "PL,ALLSVENSKAN,CL,LALIGA,SERIEA,BUNDESLIGA,IRAN"
    sport_daily_requests: int = 90  # stay under the free plan's 100
    sport_candidates_per_day: int = 8  # matches Claude checks per day
    paper_bankroll: float = 1000.0  # kr, virtual
    bet_min_edge: float = 0.05  # chance x odds - 1 must be at least 5%
    bet_min_prob: float = 0.25  # no long shots
    bet_max_odds: float = 6.0
    kelly_fraction: float = 0.25
    max_stake_pct: float = 0.02  # never more than 2% of the paper bankroll on one bet

    # Notifications (all optional)
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    smtp_url: str = ""  # smtp+starttls://user:pass@host:587
    report_email_to: str = ""
    public_url: str = ""  # e.g. https://fanoos.your-tailnet.ts.net, used for links in reports


class AssetConfig(BaseModel):
    symbol: str
    name: str
    asset_class: Literal["stock", "crypto"]
    ticker: str | None = None  # Yahoo-style price ticker, e.g. VOLV-B.ST
    coingecko_id: str | None = None
    defillama: str | None = None  # protocol slug for TVL
    exchange: str | None = None
    benchmark: str | None = None  # symbol of a benchmark entry, or "USD"
    aliases: list[str] = Field(default_factory=list)
    news_query: str | None = None  # override for the news search query

    @property
    def price_ticker(self) -> str:
        return self.ticker or self.symbol


class BenchmarkConfig(BaseModel):
    symbol: str
    name: str
    asset_class: Literal["stock", "crypto"] = "stock"
    ticker: str | None = None
    coingecko_id: str | None = None


class ManualEvent(BaseModel):
    date: date
    name: str
    region: str = "global"
    importance: int = 3


class Schedule(BaseModel):
    ingest_cron: str = "15 */2 * * *"
    triage_cron: str = "35 */2 * * *"
    weekly_cron: str = "0 18 * * SUN"
    monthly_cron: str = "0 8 1 * *"
    discover_cron: str = "30 7 * * *"  # every morning; a scan costs about $0.001
    scoring_cron: str = "0 7 * * *"
    fill_cron: str = "45 6 * * *"  # write missing views (new assets, empty month tab)
    sport_cron: str = "15 9 * * *"  # football: matches, odds, predictions, paper bets


class Watchlist(BaseModel):
    assets: list[AssetConfig]
    benchmarks: list[BenchmarkConfig] = Field(default_factory=list)
    feeds: list[str] = Field(default_factory=list)  # extra RSS feeds for general market news
    events: list[ManualEvent] = Field(default_factory=list)
    screen_stockholm: list[str] | None = None  # Yahoo tickers to screen for ideas; None = built-in large caps
    schedule: Schedule = Field(default_factory=Schedule)


@lru_cache
def get_settings() -> Settings:
    return Settings()


EXAMPLE_PATHS = (Path("config/watchlist.example.yaml"), Path("/app/defaults/watchlist.example.yaml"))


def load_watchlist(path: Path | None = None) -> Watchlist:
    p = path or get_settings().watchlist_path
    if not p.exists():
        example = next((e for e in EXAMPLE_PATHS if e.exists()), None)
        if example is None:
            return Watchlist(assets=[])
        p = example
    with p.open(encoding="utf-8") as fh:
        return Watchlist.model_validate(yaml.safe_load(fh) or {})
