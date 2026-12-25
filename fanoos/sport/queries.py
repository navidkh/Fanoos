"""Read models for the Sport tab."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from fanoos.config import Settings
from fanoos.sport.models import SportBet, SportLeague, SportMatch, SportOdds, SportPrediction, SportTeam, SportUsage
from fanoos.sport.run import CUPS, aware, bankroll, bet_label, latest_odds


def _iso(dt: datetime | None) -> str | None:
    return aware(dt).isoformat() if dt else None


def _teams(session: Session, match: SportMatch) -> tuple[SportTeam, SportTeam]:
    return session.get(SportTeam, match.home_id), session.get(SportTeam, match.away_id)


def bet_dict(session: Session, b: SportBet) -> dict[str, Any]:
    match = session.get(SportMatch, b.match_id)
    home, away = _teams(session, match)
    lg = session.get(SportLeague, match.league_id)
    clv = round((b.odds / b.closing_odds - 1) * 100, 1) if b.closing_odds else None
    return {"id": b.id, "match_id": match.id, "league": lg.name if lg else "", "home": home.name, "away": away.name,
            "kickoff": _iso(match.kickoff), "label": bet_label(b.selection, home.name, away.name),
            "market": b.market, "selection": b.selection, "odds": b.odds, "prob": b.prob, "edge": b.edge,
            "stake": b.stake, "closing_odds": b.closing_odds, "clv_pct": clv, "result": b.result,
            "profit": b.profit, "score": f"{match.home_goals}-{match.away_goals}" if match.home_goals is not None
            else None}


def record(session: Session, settings: Settings) -> dict[str, Any]:
    bets = list(session.scalars(select(SportBet)))
    settled = [b for b in bets if b.result in ("won", "lost")]
    staked = sum(b.stake for b in settled)
    profit = sum(b.profit or 0 for b in settled)
    clvs = [b.odds / b.closing_odds - 1 for b in bets if b.closing_odds]
    return {"start": settings.paper_bankroll, "current": round(bankroll(session, settings), 2),
            "profit": round(profit, 2), "roi_pct": round(profit / staked * 100, 1) if staked else None,
            "bets": len(bets), "won": sum(b.result == "won" for b in bets),
            "lost": sum(b.result == "lost" for b in bets), "open": sum(b.result == "open" for b in bets),
            "clv_pct": round(sum(clvs) / len(clvs) * 100, 1) if clvs else None, "clv_bets": len(clvs)}


def overview(session: Session, settings: Settings) -> dict[str, Any]:
    now = datetime.now(UTC)
    open_bets = [bet_dict(session, b) for b in session.scalars(
        select(SportBet).where(SportBet.result == "open").order_by(SportBet.id.desc()))]
    recent = [bet_dict(session, b) for b in session.scalars(
        select(SportBet).where(SportBet.result != "open").order_by(SportBet.settled_at.desc()).limit(15))]
    upcoming: dict[str, list[dict]] = defaultdict(list)
    matches = session.scalars(select(SportMatch).where(SportMatch.status == "NS", SportMatch.kickoff >= now,
                                                       SportMatch.kickoff <= now + timedelta(days=3))
                              .order_by(SportMatch.kickoff))
    for match in matches:
        pred = session.scalar(select(SportPrediction).where(SportPrediction.match_id == match.id)
                              .order_by(SportPrediction.id.desc()).limit(1))
        if pred is None:
            continue
        home, away = _teams(session, match)
        lg = session.get(SportLeague, match.league_id)
        odds = latest_odds(session, match.id)
        upcoming[lg.name if lg else "?"].append({
            "match_id": match.id, "home": home.name, "away": away.name, "kickoff": _iso(match.kickoff),
            "final": pred.final, "has_odds": odds is not None, "checked": pred.analysis is not None})
    usage = session.get(SportUsage, now.date())
    leagues = [{"code": lg.code, "name": lg.name, "country": lg.country, "season": lg.season, "error": lg.error}
               for lg in session.scalars(select(SportLeague).order_by(SportLeague.code))]
    return {
        "demo": False, "enabled": bool(settings.api_football_key),
        "record": record(session, settings), "open": open_bets, "recent": recent,
        "upcoming": [{"league": k, "matches": v} for k, v in upcoming.items()],
        "usage": {"requests": usage.requests if usage else 0, "limit": settings.sport_daily_requests,
                  "last_error": usage.last_error if usage else None},
        "leagues": leagues,
        "rules": {"min_edge_pct": settings.bet_min_edge * 100, "max_stake_pct": settings.max_stake_pct * 100,
                  "max_odds": settings.bet_max_odds},
    }


def match_detail(session: Session, match_id: int) -> dict[str, Any] | None:
    match = session.get(SportMatch, match_id)
    if match is None:
        return None
    home, away = _teams(session, match)
    lg = session.get(SportLeague, match.league_id)
    pred = session.scalar(select(SportPrediction).where(SportPrediction.match_id == match.id)
                          .order_by(SportPrediction.id.desc()).limit(1))
    odds = latest_odds(session, match.id, closing=False)
    closing = latest_odds(session, match.id, closing=True)
    bet = session.scalar(select(SportBet).where(SportBet.match_id == match.id).limit(1))
    return {
        "demo": False,
        "match": {"id": match.id, "league": lg.name if lg else "", "home": home.name, "away": away.name,
                  "home_logo": home.logo, "away_logo": away.logo, "kickoff": _iso(match.kickoff),
                  "status": match.status, "round": match.round,
                  "score": f"{match.home_goals}-{match.away_goals}" if match.home_goals is not None else None,
                  "cup": match.league_id in CUPS},
        "prediction": {"model": pred.model, "market": pred.market, "final": pred.final, "analysis": pred.analysis,
                       "created_at": _iso(pred.created_at)} if pred else None,
        "odds": {"best": odds.best, "avg": odds.avg, "bookmakers": odds.bookmakers,
                 "fetched_at": _iso(odds.fetched_at)} if odds else None,
        "closing": {"best": closing.best, "fetched_at": _iso(closing.fetched_at)} if closing else None,
        "bet": bet_dict(session, bet) if bet else None,
    }


def demo_overview() -> dict[str, Any]:
    now = datetime.now(UTC)
    ko = (now + timedelta(hours=20)).replace(minute=0, second=0, microsecond=0)

    def b(i, home, away, label, odds, prob, stake, result="open", profit=None, clv=None, score=None):
        return {"id": i, "match_id": i, "league": "Premier League", "home": home, "away": away,
                "kickoff": ko.isoformat(), "label": label, "market": "1X2", "selection": "home", "odds": odds,
                "prob": prob, "edge": round(prob * odds - 1, 3), "stake": stake, "closing_odds": None,
                "clv_pct": clv, "result": result, "profit": profit, "score": score}

    return {
        "demo": True, "enabled": True,
        "record": {"start": 1000, "current": 1046.4, "profit": 46.4, "roi_pct": 7.7, "bets": 31, "won": 14,
                   "lost": 15, "open": 2, "clv_pct": 1.8, "clv_bets": 27},
        "open": [b(1, "Sample United", "Sample City", "Sample United to win", 2.45, 0.47, 20),
                 b(2, "Sample IF", "Sample FF", "Over 2.5 goals", 2.05, 0.53, 10)],
        "recent": [b(3, "Sample Rovers", "Sample Town", "Draw", 3.6, 0.31, 10, "won", 26.0, 3.1, "1-1"),
                   b(4, "Sample Athletic", "Sample Wanderers", "Sample Athletic to win", 1.95, 0.56, 20, "lost",
                     -20, -1.2, "0-2")],
        "upcoming": [{"league": "Premier League", "matches": [
            {"match_id": 1, "home": "Sample United", "away": "Sample City", "kickoff": ko.isoformat(),
             "final": {"home": 0.47, "draw": 0.26, "away": 0.27}, "has_odds": True, "checked": True}]},
                     {"league": "Persian Gulf Pro League", "matches": [
            {"match_id": 5, "home": "Sample Tehran", "away": "Sample Tabriz", "kickoff": ko.isoformat(),
             "final": {"home": 0.44, "draw": 0.33, "away": 0.23}, "has_odds": True, "checked": False}]}],
        "usage": {"requests": 34, "limit": 90, "last_error": None},
        "leagues": [{"code": "PL", "name": "Premier League", "country": "England", "season": 2026, "error": None}],
        "rules": {"min_edge_pct": 5.0, "max_stake_pct": 2.0, "max_odds": 6.0},
    }


def demo_match() -> dict[str, Any]:
    ko = (datetime.now(UTC) + timedelta(hours=20)).replace(minute=0, second=0, microsecond=0)
    return {
        "demo": True,
        "match": {"id": 1, "league": "Premier League", "home": "Sample United", "away": "Sample City",
                  "home_logo": None, "away_logo": None, "kickoff": ko.isoformat(), "status": "NS",
                  "round": "Regular Season - 18", "score": None, "cup": False},
        "prediction": {"model": {"home": 0.52, "draw": 0.25, "away": 0.23, "over": 0.55, "under": 0.45,
                                 "xg_home": 1.7, "xg_away": 1.0},
                       "market": {"home": 0.41, "draw": 0.28, "away": 0.31, "over": 0.52, "under": 0.48},
                       "final": {"home": 0.47, "draw": 0.26, "away": 0.27, "over": 0.53, "under": 0.47},
                       "analysis": {"verdict": "bet", "confidence": "medium",
                                    "reason": "Sample: the away side misses its first-choice centre-backs.",
                                    "facts": [{"text": "Sample: two away defenders are injured",
                                               "source_id": "injury:0"},
                                              {"text": "Sample: home side has won 4 of its last 5",
                                               "source_id": "form:home"}],
                                    "risks": ["Sample: early red card", "Sample: rotation before a cup tie"],
                                    "adjust": {"home": 0.02, "draw": -0.01, "away": -0.01},
                                    "injuries": [{"team": "Sample City", "player": "Sample Defender",
                                                  "reason": "Hamstring"}], "news": []},
                       "created_at": datetime.now(UTC).isoformat()},
        "odds": {"best": {"home": 2.45, "draw": 3.5, "away": 3.1, "over": 1.95, "under": 1.95},
                 "avg": {"home": 2.35, "draw": 3.4, "away": 3.0}, "bookmakers": 11,
                 "fetched_at": datetime.now(UTC).isoformat()},
        "closing": None,
        "bet": None,
    }


__all__ = ["overview", "match_detail", "demo_overview", "demo_match", "SportOdds"]
