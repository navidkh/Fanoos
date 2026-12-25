import { Link, useParams } from "react-router-dom";
import { DemoNote, Problem, Skeleton } from "../components/Common";
import { useApi } from "../lib/api";
import { ago, pct } from "../lib/format";
import type { Chances, SportBetInfo, SportMatchDetail, SportOverview } from "../lib/types";

const kr = (v: number) => `${v.toLocaleString("en-GB", { maximumFractionDigits: 0 })} kr`;
const pc = (v: number | undefined) => (v == null ? "–" : `${Math.round(v * 100)}%`);
const kickoff = (iso: string) =>
  new Date(iso).toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

function Footer() {
  return (
    <p className="fine">
      Paper bets only: nothing is placed and no money moves. If you bet for real, use a Swedish-licensed site with deposit
      limits. If betting stops being fun, talk to <a href="https://stodlinjen.se" target="_blank" rel="noreferrer noopener">Stödlinjen</a>{" "}
      or block yourself at <a href="https://www.spelpaus.se" target="_blank" rel="noreferrer noopener">Spelpaus</a>.
    </p>
  );
}

function Chance3({ c }: { c: Chances }) {
  return (
    <span className="chance3" aria-label={`Home ${pc(c.home)}, draw ${pc(c.draw)}, away ${pc(c.away)}`}>
      {(["home", "draw", "away"] as const).map((k) => (
        <span key={k} className={`c3 ${k}`} style={{ flexGrow: Math.max(0.04, c[k] ?? 0) }}>
          {pc(c[k])}
        </span>
      ))}
    </span>
  );
}

function BetRow({ b }: { b: SportBetInfo }) {
  return (
    <li>
      <Link to={`/sport/match/${b.match_id}`} className="bet-row">
        <div>
          <p className="muted small">
            {b.league}, {kickoff(b.kickoff)}
          </p>
          <p>
            {b.home} v {b.away}
            {b.score ? <span className="muted"> {b.score}</span> : null}
          </p>
          <p className="bet-label">{b.label}</p>
          <p className="muted small num">
            Odds {b.odds.toFixed(2)}, chance {pc(b.prob)}, edge {pct(b.edge * 100)}, stake {kr(b.stake)}
            {b.clv_pct != null ? `, closing ${pct(b.clv_pct)}` : ""}
          </p>
        </div>
        {b.result === "open" ? (
          <span className="muted small">Open</span>
        ) : (
          <span className={`result ${b.result === "won" ? "hit" : b.result === "lost" ? "miss" : ""}`}>
            {b.result === "won" ? `+${kr(b.profit ?? 0)}` : b.result === "lost" ? `−${kr(b.stake)}` : "Void"}
          </span>
        )}
      </Link>
    </li>
  );
}

export function SportScreen() {
  const { data, error, loading, reload } = useApi<SportOverview>("/api/sport", 5 * 60_000);
  const r = data?.record;
  const headline = !data
    ? "Sport"
    : !data.enabled
      ? "Set up Sport to get match predictions."
      : data.open.length
        ? `${data.open.length} paper bet${data.open.length > 1 ? "s" : ""} open.`
        : "No match is priced wrong enough today.";

  return (
    <section className="page" aria-labelledby="sport-title">
      <header>
        <h1 id="sport-title" className="headline">{headline}</h1>
        <DemoNote show={data?.demo} />
      </header>
      {error && !data && <Problem error={error} onRetry={reload} />}
      {loading && !data && <Skeleton lines={6} />}

      {data && !data.enabled && (
        <section className="setup">
          <ol>
            <li>Create a free account at dashboard.api-football.com and copy your API key (100 requests a day).</li>
            <li>In CasaOS, open the Fanoos settings, add <code>API_FOOTBALL_KEY</code> with that key, and save.</li>
            <li>Come back here and choose Run now on "Football predictions" in Status.</li>
          </ol>
        </section>
      )}

      {data && data.enabled && r && (
        <section className="bankroll" aria-label="Paper bankroll">
          <p className="muted small">Paper bankroll</p>
          <p className="bank num">{kr(r.current)}</p>
          <p className={`num ${r.profit < 0 ? "down" : "up"}`}>
            {r.profit >= 0 ? "+" : "−"}
            {kr(Math.abs(r.profit))} since the start ({kr(r.start)})
          </p>
          <dl className="facts-dl">
            <dt>Bets settled</dt>
            <dd className="num">
              {r.won + r.lost} ({r.won} won, {r.lost} lost)
            </dd>
            <dt>Return on stakes</dt>
            <dd className="num">{r.roi_pct == null ? "–" : pct(r.roi_pct)}</dd>
            <dt>Beat the closing odds by</dt>
            <dd className="num">{r.clv_pct == null ? "–" : `${pct(r.clv_pct)} on average`}</dd>
          </dl>
          <p className="muted small">
            Beating the closing odds is the earliest sign of a real edge. Judge the results after 100 or more bets; until then
            luck dominates.
          </p>
        </section>
      )}

      {data && data.open.length > 0 && (
        <section aria-labelledby="open-title">
          <h2 id="open-title" className="section-title">Open paper bets</h2>
          <ul className="bets">
            {data.open.map((b) => (
              <BetRow key={b.id} b={b} />
            ))}
          </ul>
        </section>
      )}

      {data && data.upcoming.length > 0 && (
        <section aria-labelledby="up-title">
          <h2 id="up-title" className="section-title">
            Next 3 days <span className="muted small">home, draw, away</span>
          </h2>
          {data.upcoming.map((lg) => (
            <details key={lg.league} className="league" open={data.upcoming.length <= 2}>
              <summary>
                {lg.league} <span className="muted small">{lg.matches.length} match{lg.matches.length > 1 ? "es" : ""}</span>
              </summary>
              <ul>
                {lg.matches.map((mt) => (
                  <li key={mt.match_id}>
                    <Link to={`/sport/match/${mt.match_id}`} className="match-row">
                      <span>
                        {mt.home} v {mt.away}
                        <span className="muted small block">{kickoff(mt.kickoff)}</span>
                      </span>
                      <Chance3 c={mt.final} />
                    </Link>
                  </li>
                ))}
              </ul>
            </details>
          ))}
        </section>
      )}

      {data && data.recent.length > 0 && (
        <section aria-labelledby="recent-sport">
          <h2 id="recent-sport" className="section-title">Settled</h2>
          <ul className="bets">
            {data.recent.map((b) => (
              <BetRow key={b.id} b={b} />
            ))}
          </ul>
        </section>
      )}

      {data && data.enabled && (
        <p className="muted small">
          A bet is logged only when our chance times the best odds is at least {Math.round(data.rules.min_edge_pct)}% above
          even, odds are at most {data.rules.max_odds}, and the stake is at most {data.rules.max_stake_pct}% of the bankroll.
          API-Football today: {data.usage.requests} of {data.usage.limit} requests.
          {data.leagues.filter((l) => l.error).map((l) => ` ${l.name}: ${l.error}.`)}
        </p>
      )}
      <Footer />
    </section>
  );
}

const ROWS: [string, string][] = [
  ["home", "Home win"],
  ["draw", "Draw"],
  ["away", "Away win"],
  ["over", "Over 2.5 goals"],
  ["under", "Under 2.5 goals"],
];

export function SportMatchScreen() {
  const { id = "" } = useParams();
  const { data, error, loading, reload } = useApi<SportMatchDetail>(`/api/sport/matches/${encodeURIComponent(id)}`);
  if (error && !data) return <div className="page"><Problem error={error} onRetry={reload} /></div>;
  if (loading && !data) return <div className="page"><Skeleton lines={8} /></div>;
  if (!data) return null;
  const { match, prediction: p, odds, bet } = data;
  const a = p?.analysis;

  return (
    <article className="page" aria-labelledby="match-title">
      <Link to="/sport" className="back">Sport</Link>
      <DemoNote show={data.demo} />
      <header>
        <p className="muted">
          {match.league}
          {match.round ? `, ${match.round}` : ""}
        </p>
        <h1 id="match-title" className="headline">
          {match.home} v {match.away}
        </h1>
        <p className="muted">{match.score ? `Full time ${match.score}` : kickoff(match.kickoff)}</p>
      </header>

      {bet && (
        <section className={`verdict ${bet.result === "lost" ? "cool" : "warm"}`} aria-label="Paper bet">
          <div />
          <div>
            <p className="verdict-lean">{bet.label}</p>
            <p className="action-reason num">
              Odds {bet.odds.toFixed(2)}, our chance {pc(bet.prob)}, stake {kr(bet.stake)} (paper)
            </p>
            <p className="muted">
              {bet.result === "open" ? "Open" : bet.result === "won" ? `Won ${kr(bet.profit ?? 0)}` : bet.result === "lost" ? `Lost ${kr(bet.stake)}` : "Void"}
              {bet.closing_odds ? `. Closing odds ${bet.closing_odds.toFixed(2)} (${pct(bet.clv_pct)} vs ours).` : "."}
            </p>
          </div>
        </section>
      )}

      {p && (
        <section aria-labelledby="chance-title">
          <h2 id="chance-title" className="section-title">Chances</h2>
          <table className="calls">
            <thead>
              <tr>
                <th scope="col">Outcome</th>
                <th scope="col" className="r">Model</th>
                <th scope="col" className="r">Books</th>
                <th scope="col" className="r">Final</th>
                <th scope="col" className="r">Odds</th>
              </tr>
            </thead>
            <tbody>
              {ROWS.filter(([k]) => p.final[k] != null).map(([k, label]) => (
                <tr key={k}>
                  <td>{label}</td>
                  <td className="r num">{pc(p.model[k])}</td>
                  <td className="r num">{pc(p.market?.[k])}</td>
                  <td className="r num strong">{pc(p.final[k])}</td>
                  <td className="r num">{odds?.best[k] ? odds.best[k].toFixed(2) : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small">
            Model is our statistics, Books the bookmakers' chances with their margin removed, Odds the best price found.
            Final is half our model and half the bookmakers' view{a ? ", then adjusted for team news" : ""}.
            {p.model.xg_home != null ? ` Expected goals ${p.model.xg_home} to ${p.model.xg_away}.` : ""}
            {odds ? ` Odds from ${odds.bookmakers} bookmakers, ${ago(odds.fetched_at)}.` : " No odds yet."}
            {match.cup ? " Cup match: the over/under chances are rough." : ""}
          </p>
        </section>
      )}

      {a && (
        <section aria-labelledby="claude-title">
          <h2 id="claude-title" className="section-title">Team news check</h2>
          <p>
            <strong>{a.verdict === "bet" ? "Worth a paper bet" : "Skip"}</strong>, {a.confidence} confidence. {a.reason}
          </p>
          {a.facts.length > 0 && (
            <ul className="plain">
              {a.facts.map((f) => (
                <li key={f.text}>{f.url ? <a href={f.url} target="_blank" rel="noreferrer noopener">{f.text}</a> : f.text}</li>
              ))}
            </ul>
          )}
          {a.risks.length > 0 && (
            <>
              <h3 className="sub">Risks</h3>
              <ul className="plain">
                {a.risks.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
            </>
          )}
          {a.injuries.length > 0 && (
            <>
              <h3 className="sub">Missing players</h3>
              <ul className="plain">
                {a.injuries.map((i) => (
                  <li key={i.team + i.player}>
                    {i.player}, {i.team}
                    {i.reason ? ` (${i.reason})` : ""}
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      )}
      {p && !a && <p className="muted">Claude checks team news only for matches that look mispriced.</p>}
      <Footer />
    </article>
  );
}
