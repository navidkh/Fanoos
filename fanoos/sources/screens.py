"""Cheap pre-screen for idea discovery, no LLM: price strength, volume and size.

- Stockholm: daily prices for a list of large caps (Yahoo chart endpoint).
- US: Yahoo's predefined screeners (unofficial; may change or need a key later).
- Crypto: CoinGecko top 100 by market value.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import httpx

from fanoos.sources.prices import yahoo_daily
from fanoos.sources.search import EXCHANGES, display_symbol

# Approximate OMX Stockholm 30 plus a few other large caps. Edit `screen_stockholm` in watchlist.yaml to change.
STOCKHOLM_LARGE_CAPS = [
    "ABB.ST", "ADDT-B.ST", "ALFA.ST", "ASSA-B.ST", "ATCO-A.ST", "AZN.ST", "BOL.ST", "ELUX-B.ST", "EPI-A.ST",
    "ERIC-B.ST", "ESSITY-B.ST", "EVO.ST", "GETI-B.ST", "HEXA-B.ST", "HM-B.ST", "INDU-C.ST", "INVE-B.ST",
    "KINV-B.ST", "LIFCO-B.ST", "NDA-SE.ST", "NIBE-B.ST", "SAAB-B.ST", "SAND.ST", "SCA-B.ST", "SEB-A.ST",
    "SHB-A.ST", "SKA-B.ST", "SKF-B.ST", "SWED-A.ST", "TEL2-B.ST", "TELIA.ST", "VOLV-B.ST",
]
US_SCREENS = ("most_actives", "growth_technology_stocks", "undervalued_growth_stocks", "undervalued_large_caps")
STABLECOINS = {"usdt", "usdc", "dai", "fdusd", "usde", "tusd", "usds", "pyusd", "usdd", "busd", "frax", "usd1",
               "rlusd", "gusd", "usdp", "eurc", "susde"}
MIN_MARKET_CAP_USD = 2e9


@dataclass
class Candidate:
    symbol: str
    name: str
    asset_class: str
    ticker: str | None = None
    coingecko_id: str | None = None
    exchange: str | None = None
    score: float = 0.0
    signals: list[str] = field(default_factory=list)
    facts: dict[str, float] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


def _pct(a: float | None, b: float | None) -> float | None:
    return round((b - a) / a * 100, 1) if a and b is not None else None


def score_stock(c: Candidate, last: float | None, high_52w: float | None, vol_ratio: float | None,
                ret_1m: float | None) -> Candidate:
    if last and high_52w:
        c.facts["from_52w_high_pct"] = _pct(high_52w, last)
        if last >= 0.97 * high_52w:
            c.score += 2
            c.signals.append("near its 52-week high")
    if vol_ratio is not None:
        c.facts["volume_vs_3m_avg"] = round(vol_ratio, 2)
        if vol_ratio >= 2.5:
            c.score += 2
            c.signals.append(f"volume {vol_ratio:.1f}x normal")
        elif vol_ratio >= 1.5:
            c.score += 1
            c.signals.append(f"volume {vol_ratio:.1f}x normal")
    if ret_1m is not None:
        c.facts["return_1m_pct"] = ret_1m
        if 3 <= ret_1m <= 25:
            c.score += 1
            c.signals.append(f"up {ret_1m:.1f}% in a month")
        elif ret_1m > 40:
            c.score -= 2  # already ran hard: often too late
    return c


def stockholm_candidates(client: httpx.Client, tickers: list[str]) -> list[Candidate]:
    out = []
    for t in tickers:
        try:
            bars = yahoo_daily(client, t, range_="1y")
        except Exception:
            continue
        if len(bars) < 60:
            continue
        closes = [b.close for b in bars]
        vols = [b.volume or 0 for b in bars]
        recent = sum(vols[-5:]) / 5
        base = sum(vols[-65:-5]) / 60 or None
        month_ago = closes[-22] if len(closes) >= 22 else closes[0]
        c = Candidate(display_symbol(t), t, "stock", ticker=t, exchange="XSTO")
        out.append(score_stock(c, closes[-1], max(closes), recent / base if base else None,
                               _pct(month_ago, closes[-1])))
    return out


def parse_yahoo_screen(payload: dict) -> list[Candidate]:
    result = ((payload.get("finance") or {}).get("result") or [{}])[0] or {}
    out = []
    for q in result.get("quotes") or []:
        if q.get("quoteType") != "EQUITY" or not q.get("symbol"):
            continue
        if (q.get("marketCap") or 0) < MIN_MARKET_CAP_USD:
            continue
        avg = q.get("averageDailyVolume3Month") or 0
        vol_ratio = (q.get("regularMarketVolume") or 0) / avg if avg else None
        c = Candidate(display_symbol(q["symbol"]), str(q.get("longName") or q.get("shortName") or q["symbol"])[:128],
                      "stock", ticker=q["symbol"], exchange=EXCHANGES.get(q.get("exchange"), q.get("exchange")))
        c.facts["market_cap_usd_bn"] = round((q.get("marketCap") or 0) / 1e9, 1)
        out.append(score_stock(c, q.get("regularMarketPrice"), q.get("fiftyTwoWeekHigh"), vol_ratio, None))
    return out


def us_candidates(client: httpx.Client, screens: tuple[str, ...] = US_SCREENS) -> list[Candidate]:
    out = []
    for scr in screens:
        try:
            resp = client.get("https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved",
                              params={"scrIds": scr, "count": 25})
            resp.raise_for_status()
            out.extend(parse_yahoo_screen(resp.json()))
        except Exception:
            continue
    return out


def parse_coingecko_markets(rows: list[dict]) -> list[Candidate]:
    out = []
    for r in rows or []:
        sym = str(r.get("symbol") or "").lower()
        if not sym or sym in STABLECOINS or not r.get("id"):
            continue
        c = Candidate(sym.upper(), str(r.get("name") or r["id"])[:128], "crypto", coingecko_id=r["id"])
        ch30 = r.get("price_change_percentage_30d_in_currency")
        ch7 = r.get("price_change_percentage_7d_in_currency")
        mcap, vol = r.get("market_cap") or 0, r.get("total_volume") or 0
        price, ath = r.get("current_price"), r.get("ath")
        if isinstance(ch30, int | float):
            c.facts["return_30d_pct"] = round(ch30, 1)
            if 5 <= ch30 <= 60:
                c.score += 1
                c.signals.append(f"up {ch30:.0f}% in 30 days")
            elif ch30 > 100:
                c.score -= 2
        if isinstance(ch7, int | float):
            c.facts["return_7d_pct"] = round(ch7, 1)
            if ch7 > 0:
                c.score += 1
        if mcap:
            c.facts["volume_to_market_cap"] = round(vol / mcap, 3)
            if vol / mcap >= 0.1:
                c.score += 1
                c.signals.append("heavy trading for its size")
        if price and ath:
            c.facts["from_all_time_high_pct"] = _pct(ath, price)
            if price >= 0.8 * ath:
                c.score += 1
                c.signals.append("within 20% of its all-time high")
        if isinstance(r.get("market_cap_rank"), int):
            c.facts["market_cap_rank"] = r["market_cap_rank"]
        out.append(c)
    return out


def crypto_candidates(client: httpx.Client, api_key: str = "") -> list[Candidate]:
    headers = {"x-cg-demo-api-key": api_key} if api_key else {}
    resp = client.get("https://api.coingecko.com/api/v3/coins/markets",
                      params={"vs_currency": "usd", "order": "market_cap_desc", "per_page": 100, "page": 1,
                              "price_change_percentage": "7d,30d"}, headers=headers)
    resp.raise_for_status()
    return parse_coingecko_markets(resp.json())
