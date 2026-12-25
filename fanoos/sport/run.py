"""Sport pipeline: load matches and odds, predict, let Claude check team news, log paper bets, settle them.

Request budget per day on the free plan (100): leagues ~1, fixtures 7, odds up to 14, injuries up to 8,
closing odds a few, evening results up to 7.
"""

from __future__ import annotations

import html
import json
import logging
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from fanoos.config import Settings
from fanoos.llm.client import LLMClient, load_prompt
from fanoos.pipeline.facts import _number_ok, _numbers
from fanoos.report.notify import send_telegram
from fanoos.sources import news
from fanoos.sport import model as m
from fanoos.sport.api_football import (
    CANCELLED,
    FINISHED,
    LEAGUES,
    ApiFootball,
    BudgetSpent,
    FootballApiError,
    parse_fixture,
    parse_injuries,
    parse_league,
    parse_odds,
)
from fanoos.sport.models import SportBet, SportLeague, SportMatch, SportOdds, SportPrediction, SportTeam, SportUsage

log = logging.getLogger(__name__)
CUPS = {2}  # Champions League: teams from different leagues, so Elo only
PROMPT_VERSION = "sport_v1"
ODDS_DAYS = 2  # fetch odds for matches today and tomorrow
MAX_ADJUST = 0.08


def now_utc() -> datetime:
    return datetime.now(UTC)


def aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


# ---- request budget ---------------------------------------------------------------------------------


def make_spender(session: Session, limit: int):
    def spend() -> bool:
        today = now_utc().date()
        row = session.get(SportUsage, today) or SportUsage(day=today, requests=0)
        if row.requests >= limit:
            return False
        row.requests += 1
        session.add(row)
        session.commit()
        return True

    return spend


def note_error(session: Session, msg: str) -> None:
    today = now_utc().date()
    row = session.get(SportUsage, today) or SportUsage(day=today, requests=0)
    row.last_error = msg[:500]
    session.add(row)
    session.commit()


def configured(settings: Settings) -> list[tuple[str, int]]:
    codes = [c.strip().upper() for c in settings.sport_leagues.split(",") if c.strip()]
    return [(c, LEAGUES[c]) for c in codes if c in LEAGUES]


# ---- loading --------------------------------------------------------------------------------------


def sync_leagues(session: Session, api: ApiFootball, settings: Settings) -> list[SportLeague]:
    out = []
    for code, lid in configured(settings):
        row = session.get(SportLeague, lid) or SportLeague(id=lid, code=code, name=code)
        row.code = code
        session.add(row)
        stale = row.checked_at is None or aware(row.checked_at) < now_utc() - timedelta(days=7) or row.season is None
        if stale:
            try:
                info = api.league(lid)
                if info:
                    p = parse_league(info)
                    row.name, row.country, row.season, row.error = p["name"], p["country"], p["season"], None
                else:
                    row.error = "League not found"
                row.checked_at = now_utc()
            except BudgetSpent:
                raise
            except Exception as exc:
                row.error = f"{exc}"[:300]
        out.append(row)
    session.commit()
    return out


def store_fixtures(session: Session, league_id: int, season: int, rows: list[dict]) -> int:
    n = 0
    for r in rows:
        f = parse_fixture(r)
        if not f["id"] or not f["home"].get("id") or not f["away"].get("id"):
            continue
        for t in (f["home"], f["away"]):
            team = session.get(SportTeam, t["id"]) or SportTeam(id=t["id"], name=t.get("name") or "?")
            team.name, team.logo = t.get("name") or team.name, t.get("logo")
            session.merge(team)
        match = session.get(SportMatch, f["id"]) or SportMatch(id=f["id"])
        match.league_id, match.season, match.kickoff, match.round = league_id, season, f["kickoff"], f["round"]
        match.home_id, match.away_id, match.status = f["home"]["id"], f["away"]["id"], f["status"]
        match.home_goals, match.away_goals, match.updated_at = f["home_goals"], f["away_goals"], now_utc()
        session.merge(match)
        n += 1
    session.commit()
    return n


def load_fixtures(session: Session, api: ApiFootball, leagues: list[SportLeague], only_today: bool = False) -> dict:
    loaded = {}
    today = now_utc().date()
    for lg in leagues:
        if not lg.season:
            continue
        if only_today:
            has_today = session.scalar(select(SportMatch.id).where(
                SportMatch.league_id == lg.id, func.date(SportMatch.kickoff) == today).limit(1))
            if not has_today:
                continue
        try:
            loaded[lg.code] = store_fixtures(session, lg.id, lg.season, api.fixtures(lg.id, lg.season))
            if not only_today and lg.history_season != lg.season - 1:
                store_fixtures(session, lg.id, lg.season - 1, api.fixtures(lg.id, lg.season - 1))
                lg.history_season = lg.season - 1
            lg.error = None
        except BudgetSpent:
            raise
        except FootballApiError as exc:
            lg.error = f"{exc}"[:300]
        session.commit()
    return loaded


def load_odds(session: Session, api: ApiFootball, leagues: list[SportLeague]) -> int:
    stored = 0
    today = now_utc().date()
    for lg in leagues:
        if not lg.season:
            continue
        for d in range(ODDS_DAYS):
            day = today + timedelta(days=d)
            ids = set(session.scalars(select(SportMatch.id).where(
                SportMatch.league_id == lg.id, SportMatch.status == "NS", func.date(SportMatch.kickoff) == day)))
            if not ids:
                continue  # no request when there is nothing to price
            try:
                rows = api.odds(lg.id, lg.season, day.isoformat())
            except BudgetSpent:
                raise
            except FootballApiError as exc:
                lg.error = f"odds: {exc}"[:300]
                continue
            for row in rows:
                fid, snap = parse_odds(row)
                if fid in ids and snap["best"]:
                    session.add(SportOdds(match_id=fid, bookmakers=snap["bookmakers"], best=snap["best"],
                                          avg=snap["avg"]))
                    stored += 1
    session.commit()
    return stored


# ---- predictions ----------------------------------------------------------------------------------


def finished_results(session: Session) -> list[m.Result]:
    rows = session.scalars(select(SportMatch).where(SportMatch.status.in_(FINISHED),
                                                    SportMatch.home_goals.is_not(None)))
    return [m.Result(aware(r.kickoff), r.league_id, r.home_id, r.away_id, r.home_goals, r.away_goals) for r in rows]


def latest_odds(session: Session, match_id: int, closing: bool | None = None) -> SportOdds | None:
    q = select(SportOdds).where(SportOdds.match_id == match_id)
    if closing is not None:
        q = q.where(SportOdds.closing.is_(closing))
    return session.scalar(q.order_by(SportOdds.id.desc()).limit(1))


def league_rates(results: list[m.Result]) -> dict[int, tuple[float, float]]:
    agg: dict[int, list[float]] = defaultdict(lambda: [0, 0, 0])
    for r in results:
        a = agg[r.league]
        a[0] += 1
        a[1] += r.hg == r.ag
        a[2] += r.hg + r.ag
    return {lg: (d / n, g / n) for lg, (n, d, g) in agg.items() if n >= 20}


def predict_upcoming(session: Session, days: int = ODDS_DAYS + 1) -> list[SportPrediction]:
    results = finished_results(session)
    now = now_utc()
    by_league: dict[int, list[m.Result]] = defaultdict(list)
    for r in results:
        by_league[r.league].append(r)
    goal_models = {lg: m.fit_goals(rs, now) for lg, rs in by_league.items()}
    elo = m.fit_elo(results)
    rates = league_rates(results)
    out = []
    upcoming = session.scalars(select(SportMatch).where(SportMatch.status == "NS", SportMatch.kickoff >= now,
                                                         SportMatch.kickoff <= now + timedelta(days=days)))
    for match in upcoming:
        draw_rate, goals = rates.get(match.league_id, (0.26, 2.7))
        p = m.predict(goal_models.get(match.league_id), elo, match.home_id, match.away_id,
                      match.league_id in CUPS, draw_rate, goals)
        odds = latest_odds(session, match.id)
        market = None
        if odds:
            mk = m.devig(odds.avg, ("home", "draw", "away"))
            ou = m.devig(odds.avg, ("over", "under"))
            market = {**(mk or {}), **(ou or {})} or None
        final = {**m.blend(p, market, ("home", "draw", "away")),
                 **m.blend(p, market if market and "over" in market else None, ("over", "under"))}
        pred = session.scalar(select(SportPrediction).where(SportPrediction.match_id == match.id,
                                                            SportPrediction.analysis.is_(None))
                              .order_by(SportPrediction.id.desc()).limit(1))
        pred = pred or SportPrediction(match_id=match.id)
        pred.model = {k: round(v, 4) for k, v in p.items()}
        pred.market = {k: round(v, 4) for k, v in market.items()} if market else None
        pred.final = {k: round(v, 4) for k, v in final.items()}
        pred.model_version, pred.created_at = m.MODEL_VERSION, now
        session.add(pred)
        out.append(pred)
    session.commit()
    return out


MARKETS = {"home": "1X2", "draw": "1X2", "away": "1X2", "over": "OU25", "under": "OU25"}


def best_value(pred: SportPrediction, odds: SportOdds | None, settings: Settings, cup: bool,
               min_edge: float) -> dict | None:
    """The selection with the biggest edge = chance x best odds - 1, within the safety limits."""
    if odds is None or pred.market is None:
        return None
    best = None
    for sel, price in (odds.best or {}).items():
        if sel not in pred.final or (cup and MARKETS[sel] == "OU25") or (pred.model.get("rough_goals")
                                                                        and MARKETS[sel] == "OU25"):
            continue
        p = pred.final[sel]
        edge = p * price - 1
        ok = edge >= min_edge and p >= settings.bet_min_prob and price <= settings.bet_max_odds
        if ok and (best is None or edge > best["edge"]):
            best = {"selection": sel, "market": MARKETS[sel], "odds": price, "prob": round(p, 4),
                    "edge": round(edge, 4)}
    return best


# ---- Claude's check -----------------------------------------------------------------------------------


class SportFact(BaseModel):
    text: str = Field(max_length=200)
    source_id: str


class SportAnalysis(BaseModel):
    adjust: dict[str, float] = Field(default_factory=dict)
    verdict: Literal["bet", "skip"] = "skip"
    verdict_reason: str = Field("", max_length=300)
    confidence: Literal["low", "medium", "high"] = "low"
    facts: list[SportFact] = Field(default_factory=list, max_length=6)
    risks: list[str] = Field(default_factory=list, max_length=4)


def table_and_form(session: Session, match: SportMatch) -> dict[str, Any]:
    rows = session.scalars(select(SportMatch).where(SportMatch.league_id == match.league_id,
                                                    SportMatch.season == match.season,
                                                    SportMatch.status.in_(FINISHED)).order_by(SportMatch.kickoff))
    pts: dict[int, list[int]] = defaultdict(lambda: [0, 0, 0])  # points, goal diff, played
    form: dict[int, list[str]] = defaultdict(list)
    for r in rows:
        if r.home_goals is None:
            continue
        hp, ap = (3, 0) if r.home_goals > r.away_goals else (1, 1) if r.home_goals == r.away_goals else (0, 3)
        for team, p, gd in ((r.home_id, hp, r.home_goals - r.away_goals), (r.away_id, ap, r.away_goals - r.home_goals)):
            pts[team][0] += p
            pts[team][1] += gd
            pts[team][2] += 1
            form[team].append({3: "W", 1: "D", 0: "L"}[p])
    order = sorted(pts, key=lambda t: (-pts[t][0], -pts[t][1]))
    pos = {t: i + 1 for i, t in enumerate(order)}
    return {"positions": pos, "points": pts, "form": {t: "".join(f[-5:]) for t, f in form.items()},
            "teams": len(order)}


def match_sheet(session: Session, match: SportMatch, pred: SportPrediction, cand: dict, injuries: list[dict],
                headlines: list[news.NewsItem]) -> dict[str, Any]:
    home, away = session.get(SportTeam, match.home_id), session.get(SportTeam, match.away_id)
    lg = session.get(SportLeague, match.league_id)
    tf = table_and_form(session, match)
    items: list[dict[str, Any]] = [
        {"id": "model", "kind": "model", "chances": pred.model},
        {"id": "market", "kind": "market", "chances": pred.market},
        {"id": "final", "kind": "final", "chances": pred.final},
        {"id": "candidate", "kind": "candidate", **cand},
    ]
    if match.league_id not in CUPS and tf["teams"]:
        items.append({"id": "table", "kind": "table", "teams_in_league": tf["teams"],
                      "home_position": tf["positions"].get(match.home_id),
                      "home_points": tf["points"][match.home_id][0], "home_played": tf["points"][match.home_id][2],
                      "away_position": tf["positions"].get(match.away_id),
                      "away_points": tf["points"][match.away_id][0], "away_played": tf["points"][match.away_id][2]})
    items.append({"id": "form:home", "kind": "form", "team": home.name, "last5": tf["form"].get(match.home_id, "")})
    items.append({"id": "form:away", "kind": "form", "team": away.name, "last5": tf["form"].get(match.away_id, "")})
    for i, inj in enumerate(injuries[:16]):
        items.append({"id": f"injury:{i}", "kind": "injury", **inj})
    for i, h in enumerate(headlines[:8]):
        items.append({"id": f"news:{i}", "kind": "news", "title": h.title, "source": h.source, "url": h.url,
                      "date": h.published_at.date().isoformat()})
    return {"match": {"league": lg.name if lg else "", "home": home.name, "away": away.name,
                      "kickoff": aware(match.kickoff).isoformat(timespec="minutes"), "round": match.round},
            "items": items}


def apply_analysis(pred: SportPrediction, sheet: dict, a: SportAnalysis) -> dict:
    """Clamp Claude's changes, keep the chances consistent, and drop facts without a real source."""
    adj = {k: max(-MAX_ADJUST, min(MAX_ADJUST, float(a.adjust.get(k, 0) or 0))) for k in ("home", "draw", "away")}
    shift = sum(adj.values()) / 3
    adj = {k: v - shift for k, v in adj.items()}  # must add up to 0
    final = dict(pred.final)
    for k, v in adj.items():
        final[k] = min(0.97, max(0.02, final[k] + v))
    s = final["home"] + final["draw"] + final["away"]
    for k in ("home", "draw", "away"):
        final[k] = round(final[k] / s, 4)
    if "over" in final:
        over = max(-MAX_ADJUST, min(MAX_ADJUST, float(a.adjust.get("over", 0) or 0)))
        final["over"] = round(min(0.97, max(0.03, final["over"] + over)), 4)
        final["under"] = round(1 - final["over"], 4)
    index = {it["id"]: it for it in sheet["items"]}
    facts = []
    for f in a.facts:
        item = index.get(f.source_id)
        if item is None:
            continue
        allowed = _numbers(json.dumps(item, ensure_ascii=False))
        if all(_number_ok(n, allowed) for n in _numbers(f.text)):
            facts.append({"text": f.text, "source_id": f.source_id, "url": item.get("url")})
    pred.final = final
    pred.analysis = {"verdict": a.verdict, "reason": a.verdict_reason, "confidence": a.confidence, "facts": facts,
                     "risks": a.risks, "adjust": {k: round(v, 3) for k, v in adj.items()},
                     "injuries": [it for it in sheet["items"] if it["kind"] == "injury"],
                     "news": [it for it in sheet["items"] if it["kind"] == "news"]}
    return final


def bankroll(session: Session, settings: Settings) -> float:
    profit = session.scalar(select(func.coalesce(func.sum(SportBet.profit), 0.0))
                            .where(SportBet.result.in_(("won", "lost", "void")))) or 0.0
    return settings.paper_bankroll + float(profit)


def stake_for(settings: Settings, bank: float, prob: float, odds: float) -> float:
    """Quarter Kelly, capped at max_stake_pct of the paper bankroll, rounded to 10 kr."""
    kelly = (prob * odds - 1) / (odds - 1) if odds > 1 else 0
    pct = min(settings.max_stake_pct, max(0.0, settings.kelly_fraction * kelly))
    return max(10.0, round(bank * pct / 10) * 10) if pct > 0 else 0.0


def analyse_and_bet(session: Session, settings: Settings, api: ApiFootball, llm: LLMClient | None,
                    client: httpx.Client, preds: list[SportPrediction]) -> list[SportBet]:
    have_bet = set(session.scalars(select(SportBet.match_id)))
    cands = []
    for pred in preds:
        match = session.get(SportMatch, pred.match_id)
        if match.id in have_bet:
            continue
        c = best_value(pred, latest_odds(session, match.id), settings, match.league_id in CUPS,
                       min_edge=settings.bet_min_edge * 0.6)  # wider net; Claude and the final check narrow it
        if c:
            cands.append((c["edge"], match, pred, c))
    cands.sort(key=lambda x: -x[0])
    bets = []
    for _, match, pred, cand in cands[: settings.sport_candidates_per_day]:
        injuries: list[dict] = []
        try:
            injuries = parse_injuries(api.injuries(match.id))
        except BudgetSpent:
            pass
        except Exception as exc:
            log.info("injuries %s: %s", match.id, exc)
        home, away = session.get(SportTeam, match.home_id), session.get(SportTeam, match.away_id)
        try:
            heads = news.fetch_feed(client, news.bing_news_url(f'"{home.name}" "{away.name}"'), "Bing News")
        except Exception:
            heads = []
        sheet = match_sheet(session, match, pred, cand, injuries, heads)
        verdict = "bet"
        if llm is not None and llm.status().mode != "blocked":
            a = llm.json_call(stage="sport", model=settings.model_views, system=load_prompt(PROMPT_VERSION),
                              user="Match sheet:\n" + json.dumps(sheet, ensure_ascii=False, default=str),
                              schema=SportAnalysis, max_tokens=900)
            if a is None:
                continue
            apply_analysis(pred, sheet, a)
            verdict = a.verdict
        session.add(pred)
        final_c = best_value(pred, latest_odds(session, match.id), settings, match.league_id in CUPS,
                             min_edge=settings.bet_min_edge)
        if verdict == "bet" and final_c:
            bank = bankroll(session, settings)
            stake = stake_for(settings, bank, final_c["prob"], final_c["odds"])
            if stake > 0:
                bet = SportBet(match_id=match.id, prediction_id=pred.id, market=final_c["market"],
                               selection=final_c["selection"], odds=final_c["odds"], prob=final_c["prob"],
                               edge=final_c["edge"], stake=stake)
                session.add(bet)
                bets.append(bet)
        session.commit()
    return bets


# ---- settling and closing odds -------------------------------------------------------------------------


def outcome(match: SportMatch, selection: str) -> bool | None:
    if match.home_goals is None or match.away_goals is None:
        return None
    h, a = match.home_goals, match.away_goals
    return {"home": h > a, "draw": h == a, "away": h < a, "over": h + a >= 3, "under": h + a <= 2}[selection]


def settle(session: Session) -> int:
    n = 0
    for bet in session.scalars(select(SportBet).where(SportBet.result == "open")):
        match = session.get(SportMatch, bet.match_id)
        if match.status in CANCELLED:
            bet.result, bet.profit = "void", 0.0
        elif match.status in FINISHED:
            won = outcome(match, bet.selection)
            if won is None:
                continue
            bet.result = "won" if won else "lost"
            bet.profit = round(bet.stake * (bet.odds - 1), 2) if won else -bet.stake
        else:
            continue
        bet.settled_at = now_utc()
        n += 1
    session.commit()
    return n


def record_closing(session: Session, api: ApiFootball, within_minutes: int = 100) -> int:
    """Price each open bet shortly before kickoff: beating the closing price is the best early sign of an edge."""
    now = now_utc()
    n = 0
    for bet in session.scalars(select(SportBet).where(SportBet.result == "open", SportBet.closing_odds.is_(None))):
        match = session.get(SportMatch, bet.match_id)
        ko = aware(match.kickoff)
        if not (now <= ko <= now + timedelta(minutes=within_minutes)):
            continue
        try:
            rows = api.fixture_odds(match.id)
        except BudgetSpent:
            break
        except Exception as exc:
            log.info("closing odds %s: %s", match.id, exc)
            continue
        for row in rows:
            fid, snap = parse_odds(row)
            if fid == match.id and snap["best"]:
                session.add(SportOdds(match_id=fid, bookmakers=snap["bookmakers"], best=snap["best"],
                                      avg=snap["avg"], closing=True))
                bet.closing_odds = snap["best"].get(bet.selection)
                n += 1
    session.commit()
    return n


# ---- jobs -----------------------------------------------------------------------------------------


def _api(session: Session, settings: Settings, client: httpx.Client) -> ApiFootball:
    return ApiFootball(client, settings.api_football_key, make_spender(session, settings.sport_daily_requests))


SEL_WORD = {"home": "{home} to win", "draw": "Draw", "away": "{away} to win", "over": "Over 2.5 goals",
            "under": "Under 2.5 goals"}


def bet_label(selection: str, home: str, away: str) -> str:
    return SEL_WORD[selection].format(home=home, away=away)


def telegram_bets(session: Session, settings: Settings, bets: list[SportBet]) -> None:
    if not bets or not (settings.telegram_bot_token and settings.telegram_chat_id):
        return
    lines = [f"<b>Fanoos Sport: {len(bets)} paper bet{'s' if len(bets) > 1 else ''}</b>"]
    for b in bets:
        match = session.get(SportMatch, b.match_id)
        h, a = session.get(SportTeam, match.home_id).name, session.get(SportTeam, match.away_id).name
        ko = aware(match.kickoff).astimezone().strftime("%a %H:%M")
        lines.append(f"\n<b>{html.escape(h)} v {html.escape(a)}</b>, {ko}\n"
                     f"{html.escape(bet_label(b.selection, h, a))} at {b.odds:.2f}, "
                     f"chance {b.prob * 100:.0f}%, stake {b.stake:.0f} kr (paper)")
    lines.append("\n<i>Paper bets only, no real money. Gambling can be addictive: stodlinjen.se</i>")
    try:
        send_telegram(settings, "\n".join(lines))
    except Exception as exc:
        log.warning("telegram sport message failed: %s", exc)


def run_sport(session: Session, settings: Settings, llm: LLMClient | None, client: httpx.Client) -> dict:
    """Morning run: matches, results, odds, predictions, Claude's check, paper bets."""
    if not settings.api_football_key:
        return {"skipped": "API_FOOTBALL_KEY not set"}
    api = _api(session, settings, client)
    summary: dict[str, Any] = {}
    try:
        leagues = sync_leagues(session, api, settings)
        summary["fixtures"] = load_fixtures(session, api, leagues)
        summary["settled"] = settle(session)
        summary["odds"] = load_odds(session, api, leagues)
        preds = predict_upcoming(session)
        summary["predictions"] = len(preds)
        bets = analyse_and_bet(session, settings, api, llm, client, preds)
        summary["bets"] = len(bets)
        telegram_bets(session, settings, bets)
    except BudgetSpent as exc:
        note_error(session, str(exc))
        summary["stopped"] = "daily request budget used up"
    except FootballApiError as exc:
        note_error(session, str(exc))
        summary["error"] = str(exc)[:200]
    return summary


def run_sport_close(session: Session, settings: Settings, client: httpx.Client) -> dict:
    """Every 30 minutes: closing prices for bets about to start; after 23:00 also results for today's matches."""
    if not settings.api_football_key:
        return {"skipped": "API_FOOTBALL_KEY not set"}
    has_open = session.scalar(select(SportBet.id).where(SportBet.result == "open").limit(1))
    if not has_open:
        return {"nothing_open": True}
    api = _api(session, settings, client)
    out: dict[str, Any] = {}
    try:
        out["closing"] = record_closing(session, api)
        local = datetime.now().astimezone()
        if local.hour == 23 and local.minute < 30:
            leagues = list(session.scalars(select(SportLeague)))
            load_fixtures(session, api, leagues, only_today=True)
            out["settled"] = settle(session)
    except BudgetSpent as exc:
        note_error(session, str(exc))
    return out


def usage_today(session: Session) -> SportUsage | None:
    return session.get(SportUsage, now_utc().date())
