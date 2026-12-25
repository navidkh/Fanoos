"""Read the main text of a news article: paragraph text only, no scripts, menus or footers."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

import httpx

SKIP_TAGS = {"script", "style", "noscript", "nav", "footer", "header", "aside", "form", "figure", "button"}
NO_TEXT_HOSTS = ("news.google.com", "bing.com")
MIN_CHARS = 400  # less than this is usually a paywall or a cookie wall
MAX_CHARS = 3000


class _Paragraphs(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.in_p = 0
        self.current: list[str] = []
        self.paragraphs: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip += 1
        elif tag == "p" and not self.skip:
            self.in_p += 1

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS and self.skip:
            self.skip -= 1
        elif tag == "p" and self.in_p:
            self.in_p -= 1
            text = re.sub(r"\s+", " ", "".join(self.current)).strip()
            if len(text) >= 60:
                self.paragraphs.append(text)
            self.current = []

    def handle_data(self, data):
        if self.in_p and not self.skip:
            self.current.append(data)


def extract_text(html: str) -> str | None:
    parser = _Paragraphs()
    try:
        parser.feed(html)
    except Exception:
        return None
    text = "\n".join(dict.fromkeys(parser.paragraphs))  # drop repeated blocks
    return text[:MAX_CHARS] if len(text) >= MIN_CHARS else None


def fetch_text(client: httpx.Client, url: str) -> str | None:
    host = urlsplit(url).netloc.lower()
    if not host or any(host.endswith(h) for h in NO_TEXT_HOSTS):
        return None
    resp = client.get(url, headers={"Accept": "text/html", "Accept-Language": "en,sv;q=0.8"})
    if resp.status_code != 200 or "html" not in resp.headers.get("content-type", "html"):
        return None
    final_host = urlsplit(str(resp.url)).netloc.lower()
    if any(final_host.endswith(h) for h in NO_TEXT_HOSTS):
        return None
    return extract_text(resp.text[:2_000_000])
