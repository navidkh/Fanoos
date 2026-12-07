from datetime import date

import httpx

from fanoos.sources import fundamentals, news, prices

GOOGLE_RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>"ASML" stock - Google News</title>
<item><title>ASML orders jump as chip demand recovers - Reuters</title>
<link>https://news.example.com/a?utm_source=x</link>
<pubDate>Mon, 07 Dec 2026 08:00:00 GMT</pubDate>
<description>&lt;a href="x"&gt;ASML orders jump as chip demand recovers&lt;/a&gt;</description>
<source url="https://www.reuters.com">Reuters</source></item>
</channel></rss>"""


def test_parse_google_news_feed():
    items = news.parse_feed(GOOGLE_RSS)
    assert len(items) == 1
    it = items[0]
    assert it.title == "ASML orders jump as chip demand recovers"
    assert it.source == "Reuters"
    assert it.lead == ""  # lead that only repeats the title is dropped
    assert it.published_at.date() == date(2026, 12, 7)


def test_normalize_url_drops_tracking():
    assert news.normalize_url("https://Ex.com/a/?utm_source=x&id=1") == "https://ex.com/a?id=1"


def test_parse_yahoo_chart():
    payload = {"chart": {"result": [{"meta": {"gmtoffset": 3600}, "timestamp": [1765094400, 1765180800],
                                     "indicators": {"quote": [{"close": [10.0, None], "volume": [5, 6]}]}}]}}
    bars = prices.parse_yahoo_chart(payload)
    assert len(bars) == 1 and bars[0].close == 10.0


def test_parse_coingecko_chart():
    payload = {"prices": [[1765065600000, 100.0], [1765152000000, 110.0]],
               "total_volumes": [[1765065600000, 1.0], [1765152000000, 2.0]]}
    bars = prices.parse_coingecko_chart(payload)
    assert [b.close for b in bars] == [100.0, 110.0] and bars[1].volume == 2.0


def test_finnhub_metrics_mapping():
    out = fundamentals.parse_finnhub_metrics({"metric": {"peTTM": 31.2, "52WeekHigh": 1100, "junk": "x"}})
    assert out == {"pe_ttm": 31.2, "high_52w": 1100.0}


def test_yahoo_daily_uses_endpoint():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/VOLV-B.ST")
        return httpx.Response(200, json={"chart": {"result": []}})

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        assert prices.yahoo_daily(c, "VOLV-B.ST") == []
