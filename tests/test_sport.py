import json
import math
import random
from datetime import UTC, datetime, timedelta

import httpx
from conftest import FakeAnthropic, user_text
from test_api import client_for  # noqa: F401  (fixture)

from fanoos.llm.client import LLMClient
from fanoos.sport import model as m
from fanoos.sport.models import SportBet, SportLeague, SportMatch, SportOdds, SportPrediction, SportUsage
from fanoos.sport.run import apply_analysis, run_sport, settle, stake_for

NOW = datetime.now(UTC).replace(microsecond=0)
STRENGTH = {t: (t - 110) / 12 for t in range(100, 120)}  # team 119 strongest, 100 weakest


def fixture(fid, home, away, when, status="FT", hg=None, ag=None):
    return {"fixture": {"id": fid, "date": when.isoformat(), "status": {"short": status}},
            "league": {"round": "Regular Season - 1"},
            "teams": {"home": {"id": home, "name": f"Team {home}"}, "away": {"id": away, "name": f"Team {away}"}},
            "goals": {"home": hg, "away": ag}, "score": {"fulltime": {"home": hg, "away": ag}}}


def season_results(season, start_id):
    rnd = random.Random(season)
    teams = list(STRENGTH)
    out = []
    fid = start_id
    for week in range(30):
        rnd.shuffle(teams)
        when = NOW - timedelta(days=(30 - week) * 7 + (0 if season == 2026 else 365))
        for i in range(0, 20, 2):
            h, a = teams[i], teams[i + 1]
            lh = math.exp(0.3 + STRENGTH[h] * 0.5 - STRENGTH[a] * 0.4)
            la = math.exp(0.05 + STRENGTH[a] * 0.5 - STRENGTH[h] * 0.4)

            def pois(lam):
                k, p, lim = 0, 1.0, math.exp(-lam)
                while True:
                    p *= rnd.random()
                    if p < lim:
                        return k
                    k += 1

            out.append(fixture(fid, h, a, when, "FT", pois(lh), pois(la)))
            fid += 1
    return out


UPCOMING = [fixture(9001, 119, 100, NOW + timedelta(hours=20), "NS"),  # strong home side, mispriced below
            fixture(9002, 110, 111, NOW + timedelta(hours=22), "NS")]


def odds_row(fid, home, draw, away, over=1.9, under=1.9):
    vals = [{"value": v, "odd": str(o)} for v, o in (("Home", home), ("Draw", draw), ("Away", away))]
    ou = [{"value": "Over 2.5", "odd": str(over)}, {"value": "Under 2.5", "odd": str(under)}]
    return {"fixture": {"id": fid}, "bookmakers": [
        {"id": 1, "name": "A", "bets": [{"id": 1, "name": "Match Winner", "values": vals},
                                        {"id": 5, "name": "Goals Over/Under", "values": ou}]},
        {"id": 2, "name": "B", "bets": [{"id": 1, "name": "Match Winner", "values": vals}]}]}


class FakeFootball:
    def __init__(self):
        self.calls = []
        self.finished_upcoming = False

    def handler(self, req: httpx.Request) -> httpx.Response:
        host, path, q = req.url.host, req.url.path, dict(req.url.params)
        if host == "www.bing.com":
            return httpx.Response(200, content=b"<rss version='2.0'><channel><title>b</title></channel></rss>")
        assert host == "v3.football.api-sports.io" and req.headers["x-apisports-key"] == "K"
        self.calls.append((path, q))
        if path == "/leagues":
            resp = [{"league": {"id": 39, "name": "Premier League"}, "country": {"name": "England"},
                     "seasons": [{"year": 2026, "current": True}]}]
        elif path == "/fixtures":
            season = int(q["season"])
            resp = season_results(season, 1 if season == 2026 else 5000)
            if season == 2026:
                up = UPCOMING if not self.finished_upcoming else [
                    fixture(9001, 119, 100, NOW - timedelta(hours=2), "FT", 3, 0),
                    fixture(9002, 110, 111, NOW - timedelta(hours=1), "FT", 1, 1)]
                resp = resp + up
        elif path == "/odds":
            # home win for the strongest team priced far too long: a clear "value" case
            resp = [odds_row(9001, 2.6, 3.6, 3.2), odds_row(9002, 2.5, 3.3, 2.9)]
        elif path == "/injuries":
            resp = [{"player": {"name": "Star Striker", "type": "Missing Fixture", "reason": "Knee injury"},
                     "team": {"id": 100, "name": "Team 100"}}]
        else:
            resp = []
        return httpx.Response(200, json={"errors": [], "response": resp})


def analyst(kw):
    sheet = json.loads(user_text(kw).split("Match sheet:\n", 1)[1])
    cand = next(it for it in sheet["items"] if it["id"] == "candidate")
    return json.dumps({"adjust": {"home": 0.03, "draw": -0.01, "away": -0.02, "over": 0},
                       "verdict": "bet", "verdict_reason": "Away side misses its top scorer.", "confidence": "medium",
                       "facts": [{"text": f"Best odds {cand['odds']}", "source_id": "candidate"},
                                 {"text": "Star Striker is out with a knee injury", "source_id": "injury:0"},
                                 {"text": "Invented fact", "source_id": "news:99"}],
                       "risks": ["Early red card"]})


def test_model_basics():
    p = m.outcome_probs(m.score_matrix(1.6, 1.1))
    assert abs(p["home"] + p["draw"] + p["away"] - 1) < 1e-9 and p["home"] > p["away"]
    assert m.devig({"home": 2.0, "draw": 3.5, "away": 4.0}, ("home", "draw", "away"))["home"] > 0.45
    elo = {1: 1700.0, 2: 1400.0}
    e = m.elo_probs(elo, 1, 2)
    assert e["home"] > 0.6 and abs(sum(e.values()) - 1) < 1e-9


def test_stake_is_capped(settings):
    assert stake_for(settings, 1000, 0.6, 2.5) == 20  # 2% cap
    assert stake_for(settings, 1000, 0.3, 3.0) == 0  # no edge, no bet


def test_full_sport_day(session, settings):
    settings.api_football_key, settings.sport_leagues = "K", "PL"
    fake = FakeFootball()
    llm = LLMClient(session, settings, FakeAnthropic(analyst))
    with httpx.Client(transport=httpx.MockTransport(fake.handler)) as c:
        out = run_sport(session, settings, llm, c)
    assert out["predictions"] == 2, out
    lg = session.get(SportLeague, 39)
    assert lg.name == "Premier League" and lg.season == 2026 and lg.history_season == 2025
    assert session.query(SportMatch).count() == 2 * 300 + 2
    bet = session.query(SportBet).one()
    assert bet.match_id == 9001 and bet.selection == "home" and bet.stake == 20 and bet.edge >= 0.05
    pred = session.get(SportPrediction, bet.prediction_id)
    assert pred.analysis["verdict"] == "bet"
    assert [f["source_id"] for f in pred.analysis["facts"]] == ["candidate", "injury:0"]  # invented fact dropped
    assert abs(pred.final["home"] + pred.final["draw"] + pred.final["away"] - 1) < 1e-3
    used = session.query(SportUsage).one().requests
    assert used == len(fake.calls) and used <= 10

    # Next morning the result is in: the paper bet is settled
    fake.finished_upcoming = True
    with httpx.Client(transport=httpx.MockTransport(fake.handler)) as c:
        run_sport(session, settings, llm, c)
    bet = session.query(SportBet).one()
    assert bet.result == "won" and bet.profit == round(20 * (bet.odds - 1), 2)


def test_budget_stops_requests(session, settings):
    settings.api_football_key, settings.sport_leagues, settings.sport_daily_requests = "K", "PL", 2
    fake = FakeFootball()
    with httpx.Client(transport=httpx.MockTransport(fake.handler)) as c:
        out = run_sport(session, settings, None, c)
    assert out.get("stopped") and len(fake.calls) == 2


def test_apply_analysis_clamps(session):
    pred = SportPrediction(match_id=1, model={}, market={}, final={"home": 0.5, "draw": 0.3, "away": 0.2, "over": 0.5,
                                                                    "under": 0.5}, model_version="t")
    from fanoos.sport.run import SportAnalysis
    a = SportAnalysis(adjust={"home": 0.5, "draw": -0.5, "away": 0.0, "over": 0.3})
    final = apply_analysis(pred, {"items": []}, a)
    assert abs(final["home"] + final["draw"] + final["away"] - 1) < 1e-3
    assert final["home"] <= 0.5 + 0.09 and final["over"] == 0.58


def test_settle_void_and_lost(session, settings):
    from fanoos.sport.models import SportTeam
    session.add_all([SportLeague(id=39, code="PL", name="PL"), SportTeam(id=1, name="A"), SportTeam(id=2, name="B")])
    session.add(SportMatch(id=1, league_id=39, season=2026, kickoff=NOW, home_id=1, away_id=2, status="PST"))
    session.add(SportMatch(id=2, league_id=39, season=2026, kickoff=NOW, home_id=1, away_id=2, status="FT",
                           home_goals=0, away_goals=0))
    session.add(SportBet(match_id=1, market="1X2", selection="home", odds=2, prob=0.6, edge=0.2, stake=20))
    session.add(SportBet(match_id=2, market="OU25", selection="over", odds=2, prob=0.6, edge=0.2, stake=20))
    session.commit()
    assert settle(session) == 2
    results = {b.match_id: (b.result, b.profit) for b in session.query(SportBet)}
    assert results == {1: ("void", 0.0), 2: ("lost", -20)}
    assert session.query(SportOdds).count() == 0


def test_sport_api(client_for, session, settings):  # noqa: F811
    settings.api_football_key, settings.sport_leagues = "K", "PL"
    fake = FakeFootball()
    llm = LLMClient(session, settings, FakeAnthropic(analyst))
    with httpx.Client(transport=httpx.MockTransport(fake.handler)) as c:
        run_sport(session, settings, llm, c)
    api = client_for(False)
    ov = api.get("/api/sport").json()
    assert ov["enabled"] and ov["record"]["open"] == 1 and ov["open"][0]["label"] == "Team 119 to win"
    assert ov["upcoming"][0]["league"] == "Premier League" and ov["usage"]["requests"] > 0
    d = api.get("/api/sport/matches/9001").json()
    assert d["bet"]["stake"] == 20 and d["prediction"]["analysis"]["verdict"] == "bet" and d["odds"]["bookmakers"] == 2
    assert api.get("/api/sport/matches/1234567").status_code == 404
    demo_api = client_for(True)
    assert demo_api.get("/api/sport").json()["demo"] and demo_api.get("/api/sport/matches/1").json()["match"]
