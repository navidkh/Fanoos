"""Match model: team goal rates (Poisson, recent matches weigh more) blended with Elo ratings.

Everything here is plain arithmetic on past results; no network, no LLM.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

MODEL_VERSION = "poisson-elo-v1"
HALF_LIFE_DAYS = 120
MAX_GOALS = 10
DC_RHO = -0.08  # Dixon-Coles correction: slightly more 0-0 and 1-1 than plain Poisson
PRIOR_MATCHES = 4.0  # shrink teams with few games towards the league average
ELO_K = 20.0
ELO_HOME = 60.0


@dataclass(frozen=True)
class Result:
    when: datetime
    league: int
    home: int
    away: int
    hg: int
    ag: int


@dataclass
class GoalModel:
    attack: dict[int, float]
    defence: dict[int, float]
    home_adv: float
    games: dict[int, float]

    def rates(self, home: int, away: int) -> tuple[float, float]:
        a_h, d_h = self.attack.get(home, 1.0), self.defence.get(home, 1.0)
        a_a, d_a = self.attack.get(away, 1.0), self.defence.get(away, 1.0)
        return a_h * d_a * self.home_adv, a_a * d_h


def fit_goals(results: list[Result], now: datetime, iterations: int = 40) -> GoalModel | None:
    """Maher-style multiplicative fit with time decay. Needs about 40 finished matches to be useful."""
    if len(results) < 40:
        return None
    decay = math.log(2) / HALF_LIFE_DAYS
    rows = [(r, math.exp(-decay * max(0.0, (now - r.when).total_seconds() / 86400))) for r in results]
    teams = {r.home for r in results} | {r.away for r in results}
    att = dict.fromkeys(teams, 1.0)
    dfn = dict.fromkeys(teams, 1.0)
    games: dict[int, float] = defaultdict(float)
    for r, w in rows:
        games[r.home] += w
        games[r.away] += w
    mean_goals = sum(w * (r.hg + r.ag) for r, w in rows) / (2 * sum(w for _, w in rows))
    home = 1.25
    for _ in range(iterations):
        scored, exp_scored = defaultdict(float), defaultdict(float)
        conceded, exp_conceded = defaultdict(float), defaultdict(float)
        for r, w in rows:
            scored[r.home] += w * r.hg
            exp_scored[r.home] += w * dfn[r.away] * home
            scored[r.away] += w * r.ag
            exp_scored[r.away] += w * dfn[r.home]
        for t in teams:  # prior: PRIOR_MATCHES average games
            att[t] = (scored[t] + PRIOR_MATCHES * mean_goals) / (exp_scored[t] + PRIOR_MATCHES)
        for r, w in rows:
            conceded[r.home] += w * r.ag
            exp_conceded[r.home] += w * att[r.away]
            conceded[r.away] += w * r.hg
            exp_conceded[r.away] += w * att[r.home] * home
        for t in teams:
            dfn[t] = (conceded[t] + PRIOR_MATCHES * mean_goals) / (exp_conceded[t] + PRIOR_MATCHES * mean_goals)
        hg = sum(w * r.hg for r, w in rows)
        exp_hg = sum(w * att[r.home] * dfn[r.away] for r, w in rows)
        home = hg / exp_hg if exp_hg else 1.25
    return GoalModel(att, dfn, home, dict(games))


def score_matrix(lh: float, la: float, rho: float = DC_RHO) -> list[list[float]]:
    def pmf(lam: float) -> list[float]:
        out, p = [], math.exp(-lam)
        for k in range(MAX_GOALS + 1):
            out.append(p)
            p *= lam / (k + 1)
        return out

    ph, pa = pmf(lh), pmf(la)
    m = [[ph[i] * pa[j] for j in range(MAX_GOALS + 1)] for i in range(MAX_GOALS + 1)]
    # Dixon-Coles adjustment of the four low scores
    m[0][0] *= 1 - lh * la * rho
    m[0][1] *= 1 + lh * rho
    m[1][0] *= 1 + la * rho
    m[1][1] *= 1 - rho
    total = sum(map(sum, m))
    return [[v / total for v in row] for row in m]


def outcome_probs(m: list[list[float]]) -> dict[str, float]:
    home = sum(m[i][j] for i in range(len(m)) for j in range(len(m)) if i > j)
    draw = sum(m[i][i] for i in range(len(m)))
    over = sum(m[i][j] for i in range(len(m)) for j in range(len(m)) if i + j >= 3)
    return {"home": home, "draw": draw, "away": 1 - home - draw, "over": over, "under": 1 - over}


# ---- Elo across every league we load, so Champions League ties connect the leagues ----------------


def fit_elo(results: list[Result]) -> dict[int, float]:
    elo: dict[int, float] = defaultdict(lambda: 1500.0)
    for r in sorted(results, key=lambda r: r.when):
        exp_home = 1 / (1 + 10 ** (-(elo[r.home] + ELO_HOME - elo[r.away]) / 400))
        score = 1.0 if r.hg > r.ag else 0.5 if r.hg == r.ag else 0.0
        margin = math.log(abs(r.hg - r.ag) + 1) + 1 if r.hg != r.ag else 1.0
        delta = ELO_K * margin * (score - exp_home)
        elo[r.home] += delta
        elo[r.away] -= delta
    return dict(elo)


def elo_probs(elo: dict[int, float], home: int, away: int, draw_rate: float = 0.26,
              neutral: bool = False) -> dict[str, float]:
    diff = elo.get(home, 1500.0) - elo.get(away, 1500.0) + (0 if neutral else ELO_HOME)
    e = 1 / (1 + 10 ** (-diff / 400))
    draw = max(0.12, draw_rate * (1 - (2 * e - 1) ** 2) + 0.06)
    home_p = max(0.02, e - draw / 2)
    away_p = max(0.02, 1 - home_p - draw)
    s = home_p + draw + away_p
    return {"home": home_p / s, "draw": draw / s, "away": away_p / s}


# ---- the bookmakers' view and the blend ----------------------------------------------------------


def devig(odds: dict[str, float], keys: tuple[str, ...]) -> dict[str, float] | None:
    """Turn average decimal odds into chances that add up to 1 (the bookmaker margin removed)."""
    if not all(k in odds and odds[k] > 1 for k in keys):
        return None
    inv = {k: 1 / odds[k] for k in keys}
    total = sum(inv.values())
    return {k: v / total for k, v in inv.items()}


MODEL_WEIGHT = 0.5  # the market is hard to beat: final = half our model, half the bookmakers' view


def blend(model: dict[str, float], market: dict[str, float] | None, keys: tuple[str, ...]) -> dict[str, float]:
    if not market:
        return {k: model[k] for k in keys}
    return {k: MODEL_WEIGHT * model[k] + (1 - MODEL_WEIGHT) * market[k] for k in keys}


def predict(goals: GoalModel | None, elo: dict[int, float], home: int, away: int, cup: bool,
            league_draw_rate: float = 0.26, league_goals: float = 2.7) -> dict[str, float]:
    """Chances for home/draw/away and over/under 2.5 goals."""
    e = elo_probs(elo, home, away, league_draw_rate)
    if goals is not None and not cup and home in goals.attack and away in goals.attack:
        lh, la = goals.rates(home, away)
        p = outcome_probs(score_matrix(lh, la))
        out = {k: 0.65 * p[k] + 0.35 * e[k] for k in ("home", "draw", "away")}
        out["over"], out["under"] = p["over"], p["under"]
        out["xg_home"], out["xg_away"] = round(lh, 2), round(la, 2)
        return out
    # Cup ties or too little data: Elo for the result, a league-average goal split for over/under.
    share = e["home"] + e["draw"] / 2
    lh, la = league_goals * (0.35 + 0.3 * share), league_goals * (0.65 - 0.3 * share)
    p = outcome_probs(score_matrix(lh, la))
    return {**e, "over": p["over"], "under": p["under"], "xg_home": round(lh, 2), "xg_away": round(la, 2),
            "rough_goals": 1.0}
