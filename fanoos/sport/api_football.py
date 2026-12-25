"""API-Football v3 client (api-sports.io). The free plan allows 100 requests a day; every call is counted."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

BASE = "https://v3.football.api-sports.io"

# Fanoos code -> API-Football league id. The app checks each one and shows the name it resolves to on Status.
LEAGUES = {
    "PL": 39,  # Premier League
    "ALLSVENSKAN": 113,
    "CL": 2,  # UEFA Champions League
    "LALIGA": 140,
    "SERIEA": 135,
    "BUNDESLIGA": 78,
    "IRAN": 290,  # Persian Gulf Pro League
}
FINISHED = {"FT", "AET", "PEN"}
CANCELLED = {"PST", "CANC", "ABD", "AWD", "WO"}


class FootballApiError(RuntimeError):
    pass


class BudgetSpent(FootballApiError):
    pass


class ApiFootball:
    def __init__(self, client: httpx.Client, key: str, spend: Callable[[], bool]):
        """`spend` is called before every request and must return False when today's budget is used up."""
        self.client, self.key, self.spend = client, key, spend

    def get(self, path: str, **params: Any) -> list[dict]:
        if not self.spend():
            raise BudgetSpent("daily API-Football budget used up")
        resp = self.client.get(f"{BASE}{path}", params=params, headers={"x-apisports-key": self.key})
        resp.raise_for_status()
        data = resp.json()
        errors = data.get("errors")
        if errors:  # the API reports problems (bad key, plan limits) with HTTP 200
            msg = "; ".join(f"{k}: {v}" for k, v in errors.items()) if isinstance(errors, dict) else str(errors)
            raise FootballApiError(msg)
        return data.get("response") or []

    def league(self, league_id: int) -> dict | None:
        rows = self.get("/leagues", id=league_id, current="true")
        return rows[0] if rows else None

    def fixtures(self, league_id: int, season: int) -> list[dict]:
        return self.get("/fixtures", league=league_id, season=season)

    def odds(self, league_id: int, season: int, day: str, page: int = 1) -> list[dict]:
        return self.get("/odds", league=league_id, season=season, date=day, page=page)

    def fixture_odds(self, fixture_id: int) -> list[dict]:
        return self.get("/odds", fixture=fixture_id)

    def injuries(self, fixture_id: int) -> list[dict]:
        return self.get("/injuries", fixture=fixture_id)


# ---- parsing --------------------------------------------------------------------------------------------


def parse_league(row: dict) -> dict:
    league, country = row.get("league") or {}, row.get("country") or {}
    seasons = [s for s in row.get("seasons") or [] if s.get("current")] or row.get("seasons") or [{}]
    return {"name": league.get("name") or "?", "country": country.get("name"), "season": seasons[-1].get("year")}


def parse_fixture(row: dict) -> dict:
    fx, teams, score = row.get("fixture") or {}, row.get("teams") or {}, row.get("score") or {}
    full = score.get("fulltime") or {}
    status = ((fx.get("status") or {}).get("short")) or "NS"
    home_goals, away_goals = full.get("home"), full.get("away")
    if home_goals is None and status in FINISHED:
        home_goals, away_goals = (row.get("goals") or {}).get("home"), (row.get("goals") or {}).get("away")
    kickoff = datetime.fromisoformat(fx["date"].replace("Z", "+00:00")) if fx.get("date") else datetime.now(UTC)
    return {
        "id": fx.get("id"), "kickoff": kickoff, "status": status, "round": (row.get("league") or {}).get("round"),
        "home": teams.get("home") or {}, "away": teams.get("away") or {},
        "home_goals": home_goals, "away_goals": away_goals,
    }


SELECTIONS_1X2 = {"Home": "home", "Draw": "draw", "Away": "away"}


def parse_odds(row: dict) -> tuple[int | None, dict]:
    """One /odds item -> (fixture id, {"bookmakers": n, "best": {...}, "avg": {...}}) for 1X2 and over/under 2.5."""
    fid = (row.get("fixture") or {}).get("id")
    prices: dict[str, list[float]] = {}
    books = row.get("bookmakers") or []
    for bk in books:
        for bet in bk.get("bets") or []:
            name = bet.get("name")
            for v in bet.get("values") or []:
                try:
                    odd = float(v.get("odd"))
                except (TypeError, ValueError):
                    continue
                if odd <= 1.0:
                    continue
                if name == "Match Winner" and v.get("value") in SELECTIONS_1X2:
                    prices.setdefault(SELECTIONS_1X2[v["value"]], []).append(odd)
                elif name == "Goals Over/Under" and v.get("value") in ("Over 2.5", "Under 2.5"):
                    prices.setdefault("over" if v["value"].startswith("Over") else "under", []).append(odd)
    return fid, {
        "bookmakers": len(books),
        "best": {k: max(v) for k, v in prices.items()},
        "avg": {k: round(sum(v) / len(v), 3) for k, v in prices.items()},
    }


def parse_injuries(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        p, t = r.get("player") or {}, r.get("team") or {}
        if p.get("name"):
            out.append({"team_id": t.get("id"), "team": t.get("name"), "player": p["name"],
                        "type": p.get("type"), "reason": p.get("reason")})
    return out
