import json
from datetime import UTC, datetime, timedelta

import httpx
from conftest import FakeAnthropic, user_text
from test_api import client_for  # noqa: F401  (fixture)
from test_pipeline import responder, transport

from fanoos.db.models import Alert, Article, ArticleTag, Asset, Card, Holding, JobRun, Suggestion
from fanoos.llm.client import LLMClient
from fanoos.pipeline.alerts import run_alerts
from fanoos.pipeline.discover import run_discover
from fanoos.pipeline.facts import build_fact_sheet, fit_action
from fanoos.pipeline.ingest import run_ingest, sync_assets
from fanoos.pipeline.triage import run_triage
from fanoos.pipeline.views import run_views
from fanoos.pipeline.watchlist import AssetHeld, add_asset, remove_asset
from fanoos.sources.search import Found, parse_coingecko_search, parse_yahoo_search


def test_fit_action():
    assert fit_action("consider_buying", "positive", "high", held=True) == "consider_adding"
    assert fit_action("hold", "positive", "high", held=False) == "consider_buying"
    assert fit_action(None, "negative", "medium", held=True) == "consider_selling"
    assert fit_action(None, "negative", "low", held=True) == "hold"
    assert fit_action(None, "positive", "low", held=False) == "wait"


def test_search_parsers():
    y = parse_yahoo_search({"quotes": [
        {"symbol": "SAAB-B.ST", "shortname": "Saab AB ser. B", "quoteType": "EQUITY", "exchange": "STO"},
        {"symbol": "SAAB.FUT", "quoteType": "FUTURE"}]})
    assert [(f.symbol, f.ticker, f.exchange) for f in y] == [("SAAB-B", "SAAB-B.ST", "XSTO")]
    c = parse_coingecko_search({"coins": [{"id": "solana", "symbol": "sol", "name": "Solana", "market_cap_rank": 6}]})
    assert c[0].symbol == "SOL" and c[0].coingecko_id == "solana"


def test_watchlist_in_db_survives_config(session, watchlist):
    sync_assets(session, watchlist)
    add_asset(session, Found("SAAB-B", "Saab AB", "stock", ticker="SAAB-B.ST", exchange="XSTO"))
    remove_asset(session, "BTC")
    session.commit()
    sync_assets(session, watchlist)  # config sync must not undo app changes
    active = {a.symbol for a in session.query(Asset).filter_by(active=True, is_benchmark=False)}
    assert active == {"ASML", "SAAB-B"}
    saab = session.query(Asset).filter_by(symbol="SAAB-B").one()
    assert saab.origin == "app" and saab.benchmark_symbol == "SPX"


def test_cannot_remove_held_asset(session, watchlist):
    assets = sync_assets(session, watchlist)
    session.add(Holding(asset_id=assets["ASML"].id, buy_price=100))
    session.commit()
    try:
        remove_asset(session, "ASML")
        raise AssertionError("expected AssetHeld")
    except AssetHeld:
        pass


def test_views_know_about_holdings(session, settings, watchlist):
    with httpx.Client(transport=transport()) as c:
        run_ingest(session, settings, watchlist, c)
    asml = session.query(Asset).filter_by(symbol="ASML").one()
    session.add(Holding(asset_id=asml.id, buy_price=100.0))
    session.commit()
    sheet = build_fact_sheet(session, asml, "month")
    holding = next(it for it in sheet["items"] if it["kind"] == "holding")
    assert holding["buy_price"] == 100.0 and holding["gain_since_buy_pct"] > 0

    llm = LLMClient(session, settings, FakeAnthropic(responder))
    run_triage(session, settings, watchlist, llm)
    run_views(session, settings, "month", llm)
    card = session.query(Card).filter_by(asset_id=asml.id).one()
    assert card.body["held"] is True and card.body["action"] in ("hold", "consider_adding", "consider_selling")
    btc = session.query(Card).join(Asset).filter(Asset.symbol == "BTC").one()
    assert btc.body["action"] in ("consider_buying", "wait")


def test_alerts_for_bad_news_on_holdings(session, settings, watchlist):
    settings.telegram_bot_token, settings.telegram_chat_id = "t", "c"
    with httpx.Client(transport=transport()) as c:
        run_ingest(session, settings, watchlist, c)
    asml = session.query(Asset).filter_by(symbol="ASML").one()
    session.add(Holding(asset_id=asml.id, buy_price=100.0))
    art = Article(url="https://n.example.com/bad", url_hash="bad", title_hash="bad", title="ASML guidance cut",
                  source="Reuters", published_at=datetime.now(UTC) - timedelta(hours=2))
    session.add(art)
    session.flush()
    session.add(ArticleTag(article_id=art.id, asset_id=asml.id, event_type="guidance", sentiment=-2, impact=3,
                           summary="ASML cut its full-year guidance.", prompt_version="t"))
    session.commit()
    sent = []
    llm = LLMClient(session, settings, FakeAnthropic(responder))
    res = run_alerts(session, settings, llm, send=lambda st, text: sent.append(text))
    assert res == {"alerts": 1} and "ASML" in sent[0] and "guidance" in sent[0] and "1-week view" in sent[0]
    assert session.query(Alert).count() == 1
    # same news never alerts twice
    assert run_alerts(session, settings, llm, send=lambda st, text: sent.append(text)) == {"alerts": 0}


def test_discover_suggests_new_assets(session, settings, watchlist):
    sync_assets(session, watchlist)
    rss = ("<?xml version='1.0'?><rss version='2.0'><channel><title>t</title><item>"
           "<title>Saab wins record order, raises outlook - Reuters</title><link>https://n.example.com/saab</link>"
           "<pubDate>{d}</pubDate></item></channel></rss>").format(
        d=(datetime.now(UTC) - timedelta(hours=3)).strftime("%a, %d %b %Y %H:%M:%S GMT"))

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "news.google.com":
            return httpx.Response(200, content=rss.encode())
        if req.url.host == "query2.finance.yahoo.com":
            return httpx.Response(200, json={"quotes": [{"symbol": "SAAB-B.ST", "longname": "Saab AB",
                                                         "quoteType": "EQUITY", "exchange": "STO"}]})
        return httpx.Response(404)

    def llm_reply(kw):
        heads = json.loads(user_text(kw).split("Headlines:\n", 1)[1])
        return json.dumps({"items": [
            {"name": "Saab", "kind": "stock", "ticker_hint": "", "reason": "Record order and raised outlook.",
             "headline_id": heads[0]["id"]},
            {"name": "ASML", "kind": "stock", "ticker_hint": "ASML", "reason": "Already watched.", "headline_id": 0}]})

    llm = LLMClient(session, settings, FakeAnthropic(llm_reply))
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        res = run_discover(session, settings, watchlist, llm, c)
        assert res["suggestions"] == 1
        again = run_discover(session, settings, watchlist, llm, c)
    s = session.query(Suggestion).one()
    assert s.symbol == "SAAB-B" and s.ticker == "SAAB-B.ST" and s.url == "https://n.example.com/saab"
    assert again["suggestions"] == 0  # remembered


def test_api_watchlist_holdings_ideas(client_for, session, settings, watchlist, monkeypatch):  # noqa: F811
    monkeypatch.setattr("fanoos.api.queries.load_watchlist", lambda: watchlist)
    monkeypatch.setattr("fanoos.api.main.search_all", lambda client, q, key: (
        [Found("SAAB-B", "Saab AB", "stock", ticker="SAAB-B.ST", exchange="XSTO")], []))
    with httpx.Client(transport=transport()) as c:
        run_ingest(session, settings, watchlist, c)
    llm = LLMClient(session, settings, FakeAnthropic(responder))
    run_triage(session, settings, watchlist, llm)
    run_views(session, settings, "month", llm)
    api = client_for(False)

    found = api.get("/api/search?q=saab").json()["results"]
    assert found[0]["symbol"] == "SAAB-B" and found[0]["watched"] is False
    assert api.post("/api/assets", json=found[0]).status_code == 201
    assert session.query(JobRun).filter_by(name="asset:SAAB-B", status="requested").count() == 1

    r = api.put("/api/assets/ASML/holding", json={"buy_price": 90, "buy_date": "2026-10-01", "quantity": 3})
    assert r.status_code == 200
    asml = next(a for a in api.get("/api/today").json()["assets"] if a["symbol"] == "ASML")
    assert asml["held"] and asml["holding"]["gain_pct"] is not None
    assert asml["action"] in ("hold", "consider_adding", "consider_selling")
    assert api.delete("/api/assets/ASML").status_code == 409
    detail = api.get("/api/assets/ASML").json()
    assert detail["holding"]["quantity"] == 3 and detail["odds"]["calls"] == 0

    ideas = api.get("/api/ideas").json()
    assert all(p["symbol"] != "ASML" for p in ideas["picks"])  # owned: not an idea

    assert api.post("/api/assets/ASML/holding/close").status_code == 200
    assert api.delete("/api/assets/ASML").status_code == 200

    session.add(Suggestion(symbol="SOL", name="Solana", asset_class="crypto", coingecko_id="solana", reason="r"))
    session.commit()
    sid = api.get("/api/ideas").json()["suggestions"][0]["id"]
    assert api.post(f"/api/suggestions/{sid}/add").json()["symbol"] == "SOL"
    assert session.query(Asset).filter_by(symbol="SOL", active=True).count() == 1
    assert api.put("/api/assets/NOPE/holding", json={}).status_code == 404


def test_demo_new_endpoints(client_for):  # noqa: F811
    api = client_for(True)
    assert api.get("/api/ideas").json()["picks"]
    assert api.get("/api/search?q=saab").json()["results"][0]["symbol"] == "SAAB-B"
    new = {"symbol": "X", "name": "X", "asset_class": "stock", "ticker": "X"}
    assert api.post("/api/assets", json=new).status_code == 409
    assert api.get("/api/assets/ERIC-B").json()["holding"] is not None


def test_screen_scoring_and_parsers():
    from fanoos.sources import screens

    c = screens.score_stock(screens.Candidate("X", "X", "stock"), last=99, high_52w=100, vol_ratio=2.6, ret_1m=8)
    assert c.score == 5 and "near its 52-week high" in c.signals
    hot = screens.score_stock(screens.Candidate("Y", "Y", "stock"), last=50, high_52w=100, vol_ratio=1.0, ret_1m=60)
    assert hot.score == -2
    coins = screens.parse_coingecko_markets([
        {"id": "tether", "symbol": "usdt", "name": "Tether"},
        {"id": "solana", "symbol": "sol", "name": "Solana", "price_change_percentage_30d_in_currency": 20,
         "price_change_percentage_7d_in_currency": 3, "market_cap": 1e11, "total_volume": 2e10,
         "current_price": 250, "ath": 290, "market_cap_rank": 6}])
    assert [c.symbol for c in coins] == ["SOL"] and coins[0].score == 4
    us = screens.parse_yahoo_screen({"finance": {"result": [{"quotes": [
        {"symbol": "TINY", "quoteType": "EQUITY", "marketCap": 1e8},
        {"symbol": "BIG", "quoteType": "EQUITY", "marketCap": 5e10, "regularMarketPrice": 99, "fiftyTwoWeekHigh": 100,
         "regularMarketVolume": 3e6, "averageDailyVolume3Month": 1e6, "longName": "Big Corp", "exchange": "NMS"}]}]}})
    assert [c.symbol for c in us] == ["BIG"] and us[0].exchange == "NASDAQ" and us[0].score == 4


def test_screen_suggestions(session, settings, watchlist, monkeypatch):
    from fanoos.pipeline import discover
    from fanoos.sources import screens

    sync_assets(session, watchlist)
    cand = screens.Candidate("SAAB-B", "SAAB-B.ST", "stock", ticker="SAAB-B.ST", exchange="XSTO", score=4,
                             signals=["near its 52-week high", "volume 2.6x normal"], facts={"volume_vs_3m_avg": 2.6})
    monkeypatch.setattr(discover, "screen_candidates", lambda client, st, wl, known: [cand])
    monkeypatch.setattr(discover.news, "fetch_feed", lambda client, url, src="rss": [
        discover.news.NewsItem("https://pub.example.com/saab", "Saab wins big order", "", "Reuters",
                               datetime.now(UTC))])

    def reply(kw):
        assert "Candidates:" in user_text(kw)
        return json.dumps({"items": [{"symbol": "SAAB-B", "reason": "Big order; volume 2.6x normal.", "headline_id": 0},
                                     {"symbol": "NOPE", "reason": "x"}]})

    llm = LLMClient(session, settings, FakeAnthropic(reply))
    assert discover.run_screen(session, settings, watchlist, llm, None, set()) == 1
    s = session.query(Suggestion).one()
    assert s.url == "https://pub.example.com/saab" and s.source.startswith("Screen: near its 52-week high")
