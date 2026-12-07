"""Find stocks (Yahoo Finance search, unofficial) and coins (CoinGecko search) by name or ticker."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import httpx

STOCK_TYPES = {"EQUITY", "ETF"}
# Yahoo exchange codes we can name for the user
EXCHANGES = {"NMS": "NASDAQ", "NGM": "NASDAQ", "NCM": "NASDAQ", "NYQ": "NYSE", "STO": "XSTO", "PCX": "NYSE Arca"}


@dataclass(frozen=True)
class Found:
    symbol: str
    name: str
    asset_class: str  # stock | crypto
    ticker: str | None = None
    coingecko_id: str | None = None
    exchange: str | None = None
    rank: int | None = None  # CoinGecko market-cap rank

    def as_dict(self) -> dict:
        return asdict(self)


def display_symbol(yahoo_symbol: str) -> str:
    """VOLV-B.ST -> VOLV-B; ASML -> ASML."""
    return yahoo_symbol.split(".", 1)[0] if "." in yahoo_symbol else yahoo_symbol


def parse_yahoo_search(payload: dict) -> list[Found]:
    out = []
    for q in payload.get("quotes") or []:
        if q.get("quoteType") not in STOCK_TYPES or not q.get("symbol"):
            continue
        name = q.get("longname") or q.get("shortname") or q["symbol"]
        exch = q.get("exchange")
        out.append(Found(display_symbol(q["symbol"]), str(name)[:128], "stock", ticker=q["symbol"],
                         exchange=EXCHANGES.get(exch, q.get("exchDisp") or exch)))
    return out


def yahoo_search(client: httpx.Client, query: str) -> list[Found]:
    resp = client.get("https://query2.finance.yahoo.com/v1/finance/search",
                      params={"q": query, "quotesCount": 8, "newsCount": 0, "listsCount": 0})
    resp.raise_for_status()
    return parse_yahoo_search(resp.json())


def parse_coingecko_search(payload: dict, limit: int = 6) -> list[Found]:
    out = []
    for c in (payload.get("coins") or [])[:limit]:
        if not c.get("id") or not c.get("symbol"):
            continue
        out.append(Found(str(c["symbol"]).upper(), str(c.get("name") or c["id"])[:128], "crypto",
                         coingecko_id=c["id"], rank=c.get("market_cap_rank")))
    return out


def coingecko_search(client: httpx.Client, query: str, api_key: str = "") -> list[Found]:
    headers = {"x-cg-demo-api-key": api_key} if api_key else {}
    resp = client.get("https://api.coingecko.com/api/v3/search", params={"query": query}, headers=headers)
    resp.raise_for_status()
    return parse_coingecko_search(resp.json())


def search_all(client: httpx.Client, query: str, coingecko_key: str = "") -> tuple[list[Found], list[str]]:
    """Stocks first, then coins. Returns (results, errors)."""
    results: list[Found] = []
    errors: list[str] = []
    for label, fn in (("stocks", lambda: yahoo_search(client, query)),
                      ("crypto", lambda: coingecko_search(client, query, coingecko_key))):
        try:
            results.extend(fn())
        except Exception as exc:  # one source down should not break search
            errors.append(f"{label} search unavailable ({exc.__class__.__name__})")
    return results, errors
