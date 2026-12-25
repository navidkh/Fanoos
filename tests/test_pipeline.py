import json
from datetime import UTC, datetime, timedelta

import httpx
from conftest import FakeAnthropic, seed_prices, user_text

from fanoos.db.models import Article, ArticleTag, Asset, Card, CardScore, LlmCall
from fanoos.llm.client import LLMClient
from fanoos.llm.schemas import CardFact, CardOut
from fanoos.pipeline.facts import build_fact_sheet, validate_card
from fanoos.pipeline.ingest import run_ingest
from fanoos.pipeline.scoring import is_hit, run_scoring
from fanoos.pipeline.triage import run_triage
from fanoos.pipeline.views import run_views

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>{title} - Reuters</title><link>https://n.example.com/{slug}</link>
<pubDate>{date}</pubDate><source url="https://r.com">Reuters</source></item></channel></rss>"""


def transport() -> httpx.MockTransport:
    now = datetime.now(UTC)
    stamps = [int((now - timedelta(days=d)).timestamp()) for d in range(60, 0, -1)]

    def handler(req: httpx.Request) -> httpx.Response:
        host, path = req.url.host, req.url.path
        if host == "query1.finance.yahoo.com":
            base = 100.0 if "ASML" in path else 5000.0
            closes = [base * (1 + 0.002 * i) for i in range(len(stamps))]
            return httpx.Response(200, json={"chart": {"result": [{"meta": {"gmtoffset": 0}, "timestamp": stamps,
                                  "indicators": {"quote": [{"close": closes, "volume": [1] * len(stamps)}]}}]}})
        if host == "api.coingecko.com":
            pts = [[s * 1000, 90000 + i * 10] for i, s in enumerate(stamps)]
            return httpx.Response(200, json={"prices": pts, "total_volumes": pts})
        if host == "news.google.com":
            q = req.url.params["q"]
            slug = "asml" if "ASML" in q else "btc"
            title = "ASML orders jump 20% as chip demand recovers" if slug == "asml" else "Bitcoin ETF flows slow"
            date = (now - timedelta(hours=5)).strftime("%a, %d %b %Y %H:%M:%S GMT")
            return httpx.Response(200, content=RSS.format(title=title, slug=slug, date=date).encode())
        if host == "www.bing.com":
            q = req.url.params["q"]
            date = (now - timedelta(hours=3)).strftime("%a, %d %b %Y %H:%M:%S GMT")
            if "ASML" not in q:
                return httpx.Response(200, content=b"<rss version='2.0'><channel><title>b</title></channel></rss>")
            link = "http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;url=https%3a%2f%2fpub.example.com%2fasml-story"
            body = ("<?xml version='1.0'?><rss version='2.0' xmlns:News='https://www.bing.com/news/search?q=x'>"
                    "<channel><title>Bing</title><item><title>ASML wins record EUV order from TSMC</title>"
                    f"<link>{link}</link><pubDate>{date}</pubDate><News:Source>Financial Times</News:Source>"
                    "</item></channel></rss>")
            return httpx.Response(200, content=body.encode())
        if host == "pub.example.com":
            p1 = "ASML said on Monday that TSMC placed its largest order for EUV machines so far. " * 3
            p2 = "Analysts expect the order to lift ASML's 2027 sales, with deliveries starting in the spring. " * 3
            html = (f"<html><nav><p>{'Menu item ' * 10}</p></nav><article><p>{p1}</p><p>{p2}</p></article>"
                    "<script>var x = '<p>not text</p>';</script></html>")
            return httpx.Response(200, content=html.encode(), headers={"content-type": "text/html"})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def responder(kw: dict) -> str:
    text = user_text(kw)
    if text.startswith("Watchlist:"):
        arts = json.loads(text.split("Articles:\n", 1)[1])
        items = [{"article_id": a["article_id"], "assets": ["ASML"] if "ASML" in a["title"] else ["BTC"],
                  "event_type": "earnings", "sentiment": 1, "impact": 2, "summary": a["title"]} for a in arts]
        return json.dumps({"items": items})
    sheet = json.loads(text.split("Fact sheet:\n", 1)[1])
    sym = sheet["asset"]["symbol"]
    ids = {it["id"]: it for it in sheet["items"]}
    news_ids = [i for i in ids if i.startswith("news:")]
    news_id = next((i for i in news_ids if "20%" in ids[i]["title"]), news_ids[0])
    ret_id = f"calc:{sym}:ret_1m"
    return json.dumps({
        "asset": sym, "horizon": sheet["horizon"], "lean": "positive", "confidence": "medium",
        "thesis": "Evidence leans positive.",
        "facts": [{"text": f"Price up {ids[ret_id]['value']}% in a month", "source_id": ret_id},
                  {"text": "Orders jumped 20%" if sym == "ASML" else "ETF flows slowed", "source_id": news_id},
                  {"text": "Made-up fact", "source_id": "news:999999"},
                  {"text": "Revenue up 75%", "source_id": ret_id}],
        "risks": ["Macro"], "upcoming_events": [], "invalidation": "Guidance cut.",
    })


def test_full_pipeline(session, settings, watchlist):
    with httpx.Client(transport=transport()) as client:
        summary = run_ingest(session, settings, watchlist, client)
    assert summary["errors"] == []
    assert summary["articles"] == 3 and summary["prices"] > 100
    bing = session.query(Article).filter(Article.source == "Financial Times").one()
    assert bing.url == "https://pub.example.com/asml-story"  # tracker link unwrapped

    fake = FakeAnthropic(responder)
    llm = LLMClient(session, settings, fake)
    tri = run_triage(session, settings, watchlist, llm)
    assert tri["triaged"] == 3 and tri["tags"] == 3
    assert session.query(Article).filter(Article.triaged_at.is_(None)).count() == 0

    res = run_views(session, settings, "month", llm)
    assert res["cards"] == 2 and res["insufficient"] == 0
    card = session.query(Card).join(Asset).filter(Asset.symbol == "ASML").one()
    texts = [f["text"] for f in card.body["facts"]]
    assert "Made-up fact" not in texts and "Revenue up 75%" not in texts  # unknown source + wrong number
    assert len(card.body["dropped"]) == 2
    assert card.price_at_call is not None
    assert session.query(LlmCall).count() == 3  # one triage chunk + one view per asset


def test_fact_sheet_and_validation(session):
    a = Asset(symbol="X", name="X Corp", asset_class="stock", aliases=[])
    session.add(a)
    session.commit()
    seed_prices(session, a.id, 100, 0.1)
    sheet = build_fact_sheet(session, a, "week")
    ids = {it["id"] for it in sheet["items"]}
    assert {"calc:X:last_close", "calc:X:ret_1w", "calc:X:ret_1m"} <= ids
    ret = next(it["value"] for it in sheet["items"] if it["id"] == "calc:X:ret_1w")
    card = CardOut(asset="X", horizon="week", lean="neutral", confidence="low", thesis="t",
                   facts=[CardFact(text=f"Up {ret}% this week", source_id="calc:X:ret_1w"),
                          CardFact(text="Up 9.9% this week", source_id="calc:X:ret_1w")])
    body, status, dropped = validate_card(card, sheet)
    assert len(body["facts"]) == 1 and status == "insufficient" and len(dropped) == 1


def test_scoring(session):
    assert is_hit("positive", 5, 1) and not is_hit("positive", 1.2, 1)
    assert is_hit("negative", -3, 0) and is_hit("neutral", 1.5, 0) and not is_hit("neutral", 5, 0)

    a = Asset(symbol="Y", name="Y", asset_class="crypto", aliases=[], benchmark_symbol="USD")
    session.add(a)
    session.commit()
    seed_prices(session, a.id, 100, 1.0, days=60)
    created = datetime.now(UTC) - timedelta(days=40)
    session.add(Card(asset_id=a.id, horizon="month", lean="positive", confidence="high", body={}, fact_sheet={},
                     prompt_version="v", model="m", created_at=created))
    session.add(Card(asset_id=a.id, horizon="month", lean="positive", confidence="high", body={}, fact_sheet={},
                     prompt_version="v", model="m"))  # not due yet
    session.commit()
    assert run_scoring(session) == {"scored": 1, "no_price_data": 0}
    s = session.query(CardScore).one()
    assert s.hit and s.return_pct > 30


def test_triage_respects_economy_cap(session, settings, watchlist):
    from fanoos.pipeline.ingest import sync_assets

    sync_assets(session, watchlist)
    session.add(LlmCall(stage="week", model="m", cost_usd=13.0, status="ok"))  # economy mode
    for i in range(130):
        session.add(Article(url=f"https://e.com/{i}", url_hash=f"u{i}", title_hash=f"t{i}", title=f"ASML {i}",
                            source="s", published_at=datetime.now(UTC)))
    session.commit()
    fake = FakeAnthropic(responder)
    res = run_triage(session, settings, watchlist, LLMClient(session, settings, fake))
    assert res["triaged"] == 100
    assert session.query(ArticleTag).count() == 100


def test_unusable_reply_keeps_articles_queued(session, settings, watchlist):
    from fanoos.pipeline.ingest import sync_assets
    from fanoos.pipeline.triage import repair_failed_triage

    sync_assets(session, watchlist)
    for i in range(5):
        session.add(Article(url=f"https://e.com/{i}", url_hash=f"u{i}", title_hash=f"t{i}", title=f"ASML {i}",
                            source="s", published_at=datetime.now(UTC)))
    session.commit()
    bad = FakeAnthropic(lambda kw: '{"items": [{"article_id": 1, "assets": ["AS')  # cut off mid-reply
    res = run_triage(session, settings, watchlist, LLMClient(session, settings, bad))
    assert res["failed"] == 5 and res["triaged"] == 0
    assert session.query(Article).filter(Article.triaged_at.is_(None)).count() == 5

    # an empty, valid reply means "nothing relevant": articles are done, no tags
    empty = FakeAnthropic(lambda kw: '{"items": []}')
    res = run_triage(session, settings, watchlist, LLMClient(session, settings, empty))
    assert res["triaged"] == 5 and res["tags"] == 0

    # the 0.1.1 repair puts them back when nothing was ever tagged
    assert repair_failed_triage(session) == 5
    good = FakeAnthropic(responder)
    run_triage(session, settings, watchlist, LLMClient(session, settings, good))
    assert session.query(ArticleTag).count() == 5
    assert repair_failed_triage(session) == 0


def test_reset_interrupted(engine, monkeypatch):
    from sqlalchemy.orm import sessionmaker as sm

    from fanoos import jobs
    from fanoos.db.models import JobRun

    maker = sm(bind=engine, expire_on_commit=False)
    from contextlib import contextmanager

    @contextmanager
    def scope():
        s = maker()
        yield s
        s.commit()
        s.close()

    monkeypatch.setattr(jobs, "session_scope", scope)
    with scope() as s:
        s.add(JobRun(name="week", status="running"))
        s.add(JobRun(name="ingest", status="ok"))
    assert jobs.reset_interrupted() == 1
    with scope() as s:
        assert s.query(JobRun).filter_by(status="running").count() == 0


def test_views_read_full_text_of_important_news(session, settings, watchlist):
    with httpx.Client(transport=transport()) as client:
        run_ingest(session, settings, watchlist, client)
        llm = LLMClient(session, settings, FakeAnthropic(responder))
        run_triage(session, settings, watchlist, llm)
        run_views(session, settings, "week", llm, client=client)
    ft = session.query(Article).filter(Article.source == "Financial Times").one()
    assert ft.body_fetched and "largest order for EUV" in ft.body and "Menu item" not in ft.body
    google = session.query(Article).filter(Article.source == "Reuters", Article.title.like("ASML%")).one()
    assert google.body is None  # Google News links can't be read
    card = session.query(Card).join(Asset).filter(Asset.symbol == "ASML").one()
    texts = [it.get("text", "") for it in card.fact_sheet["items"]]
    assert any("largest order for EUV" in t for t in texts)
