"""Daily closing prices. Stocks: Yahoo chart endpoint (unofficial, no key). Crypto: CoinGecko."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import httpx


@dataclass(frozen=True)
class Bar:
    date: date
    close: float
    volume: float | None = None


def parse_yahoo_chart(payload: dict) -> list[Bar]:
    result = (payload.get("chart") or {}).get("result") or []
    if not result:
        return []
    r = result[0]
    offset = timedelta(seconds=int((r.get("meta") or {}).get("gmtoffset") or 0))
    stamps = r.get("timestamp") or []
    quote = ((r.get("indicators") or {}).get("quote") or [{}])[0]
    closes, volumes = quote.get("close") or [], quote.get("volume") or []
    bars: dict[date, Bar] = {}
    for i, ts in enumerate(stamps):
        close = closes[i] if i < len(closes) else None
        if close is None:
            continue
        d = (datetime.fromtimestamp(ts, UTC) + offset).date()
        vol = volumes[i] if i < len(volumes) else None
        bars[d] = Bar(d, float(close), float(vol) if vol is not None else None)
    return sorted(bars.values(), key=lambda b: b.date)


def yahoo_daily(client: httpx.Client, ticker: str, range_: str = "6mo") -> list[Bar]:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
    resp = client.get(url, params={"range": range_, "interval": "1d"})
    resp.raise_for_status()
    return parse_yahoo_chart(resp.json())


def parse_coingecko_chart(payload: dict) -> list[Bar]:
    vols = {int(ms) // 86_400_000: v for ms, v in payload.get("total_volumes") or []}
    bars: dict[date, Bar] = {}
    for ms, price in payload.get("prices") or []:
        day = int(ms) // 86_400_000
        d = datetime.fromtimestamp(day * 86_400, UTC).date()
        bars[d] = Bar(d, float(price), vols.get(day))
    return sorted(bars.values(), key=lambda b: b.date)


def coingecko_daily(client: httpx.Client, coin_id: str, days: int = 180, api_key: str = "") -> list[Bar]:
    headers = {"x-cg-demo-api-key": api_key} if api_key else {}
    resp = client.get(
        f"https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart",
        params={"vs_currency": "usd", "days": days, "interval": "daily"},
        headers=headers,
    )
    resp.raise_for_status()
    return parse_coingecko_chart(resp.json())
