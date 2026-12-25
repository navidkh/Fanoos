"""News: Google News RSS search per asset, extra RSS feeds, and Finnhub company news (optional key)."""

from __future__ import annotations

import calendar
import hashlib
import html
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit, urlunsplit

import feedparser
import httpx

TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "oc", "guccounter"}
TAG_RE = re.compile(r"<[^>]+>")


@dataclass(frozen=True)
class NewsItem:
    url: str
    title: str
    lead: str
    source: str
    published_at: datetime

    @property
    def url_hash(self) -> str:
        return sha(normalize_url(self.url))

    @property
    def title_hash(self) -> str:
        return sha(normalize_title(self.title))


def sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def normalize_url(url: str) -> str:
    parts = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query) if k.lower() not in TRACKING_PARAMS]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), urlencode(query), ""))


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", title.lower()).strip()


def clean_text(s: str, limit: int = 600) -> str:
    s = html.unescape(TAG_RE.sub(" ", s or ""))
    return re.sub(r"\s+", " ", s).strip()[:limit]


def unwrap_link(link: str) -> str:
    """Bing News wraps article links in a click tracker; the real address is in its url parameter."""
    parts = urlsplit(link)
    if parts.netloc.endswith("bing.com") and "apiclick" in parts.path:
        target = dict(parse_qsl(parts.query)).get("url")
        if target and target.startswith("http"):
            return target
    return link


def parse_feed(content: bytes | str, default_source: str = "rss") -> list[NewsItem]:
    feed = feedparser.parse(content)
    items: list[NewsItem] = []
    for e in feed.entries:
        link, title = e.get("link"), clean_text(e.get("title", ""), 300)
        link = unwrap_link(link) if link else link
        if not link or not title:
            continue
        stamp = e.get("published_parsed") or e.get("updated_parsed")
        published = datetime.fromtimestamp(calendar.timegm(stamp), UTC) if stamp else datetime.now(UTC)
        source = (e.get("source") or {}).get("title") or e.get("news_source") or default_source
        # Google News titles end in " - Source"
        if source and title.endswith(f" - {source}"):
            title = title[: -len(source) - 3]
        lead = clean_text(e.get("summary", ""))
        if lead.startswith(title):
            lead = ""
        items.append(NewsItem(link, title, lead, str(source)[:128], published))
    return items


def google_news_url(query: str, days: int) -> str:
    return f"https://news.google.com/rss/search?q={quote_plus(f'{query} when:{days}d')}&hl=en-US&gl=US&ceid=US:en"


def bing_news_url(query: str) -> str:
    """Bing News RSS: links point straight at the publisher, so the article text can be read."""
    return f"https://www.bing.com/news/search?q={quote_plus(query)}&format=rss&setmkt=en-US&qft=sortbydate%3d%221%22"


def fetch_feed(client: httpx.Client, url: str, default_source: str = "rss") -> list[NewsItem]:
    resp = client.get(url)
    resp.raise_for_status()
    return parse_feed(resp.content, default_source)


def finnhub_company_news(client: httpx.Client, symbol: str, api_key: str, days: int) -> list[NewsItem]:
    today = date.today()
    resp = client.get(
        "https://finnhub.io/api/v1/company-news",
        params={"symbol": symbol, "from": str(today - timedelta(days=days)), "to": str(today), "token": api_key},
    )
    resp.raise_for_status()
    items = []
    for n in resp.json() or []:
        if not n.get("url") or not n.get("headline"):
            continue
        items.append(
            NewsItem(n["url"], clean_text(n["headline"], 300), clean_text(n.get("summary", "")),
                     str(n.get("source") or "finnhub")[:128],
                     datetime.fromtimestamp(int(n.get("datetime") or 0), UTC))
        )
    return items
