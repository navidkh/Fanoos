import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { PriceChart } from "../components/Charts";
import { DemoNote, Problem, Skeleton, useHorizon } from "../components/Common";
import { Lantern } from "../components/Lantern";
import { send, useApi } from "../lib/api";
import { HoldingPanel } from "../components/HoldingPanel";
import { actionTone, actionWord, confWord, day, horizonWord, leanShort, money, oddsSentence, pct, weekday } from "../lib/format";
import type { AssetDetail, FactSource } from "../lib/types";

function Source({ s }: { s: FactSource }) {
  if (s.url) {
    return (
      <a className="source" href={s.url} target="_blank" rel="noreferrer noopener">
        {s.title ? `${s.title}, ` : ""}
        {s.label}
      </a>
    );
  }
  return <span className="source">{s.label}</span>;
}

function sentimentWord(s: number): string {
  if (s >= 1) return "Good news";
  if (s <= -1) return "Bad news";
  return "Mixed";
}

export function AssetView() {
  const { symbol = "" } = useParams();
  const { horizon, setHorizon } = useHorizon();
  const navigate = useNavigate();
  const [note, setNote] = useState<string>();
  const { data, error, loading, reload } = useApi<AssetDetail>(
    `/api/assets/${encodeURIComponent(symbol)}?horizon=${horizon}`,
    note ? 20_000 : 0,
  );

  const act = async (fn: () => Promise<unknown>, done: string) => {
    try {
      await fn();
      setNote(done);
      reload();
    } catch (e) {
      setNote((e as Error).message);
    }
  };

  if (error && !data) return <div className="asset"><Problem error={error} onRetry={reload} /></div>;
  if (loading && !data) return <div className="asset"><Skeleton lines={9} /></div>;
  if (!data) return null;

  const { asset, card } = data;
  const markers = data.history.map((h) => ({
    date: h.created_at,
    tone: h.lean === "positive" ? ("warm" as const) : h.lean === "negative" ? ("cool" as const) : ("plain" as const),
  }));
  const ch = horizon === "week" ? data.change.ret_1w : data.change.ret_1m;

  return (
    <article className="asset" aria-labelledby="asset-title">
      <Link to="/" className="back">Watchlist</Link>
      <DemoNote show={data.demo} />

      <header className="asset-head">
        <div>
          <h1 id="asset-title" className="asset-sym">{asset.symbol}</h1>
          <p className="muted">
            {asset.name}
            {asset.exchange ? `, ${asset.exchange}` : ""}
          </p>
        </div>
        <div className="asset-price">
          <span className="price num">{money(data.last_close)}</span>
          <span className={`num small ${ch != null && ch < 0 ? "down" : "up"}`}>
            {pct(ch)} over {horizon === "week" ? "1 week" : "1 month"}
          </span>
        </div>
      </header>

      {data.preparing && (
        <p className="preparing">Fanoos is fetching news and writing views for {asset.symbol}. This takes a few minutes.</p>
      )}

      {card ? (
        <section className={`verdict ${actionTone[card.action]}`} aria-label="Current view">
          <Lantern lean={card.lean} confidence={card.confidence} size={88} />
          <div>
            <p className="verdict-lean">{actionWord[card.action]}</p>
            {card.action_reason && <p className="action-reason">{card.action_reason}</p>}
            <p className="muted">
              {leanShort[card.lean]} lean, {confWord[card.confidence].toLowerCase()}. {horizonWord[card.horizon]} view, written{" "}
              {day(card.created_at)}.
            </p>
            <p className="odds small">{oddsSentence(data.odds)}</p>
            <p className="thesis">{card.thesis}</p>
            {card.status === "insufficient" && (
              <p className="warn small">Fewer than two facts passed the source check, so this view is marked low confidence.</p>
            )}
            {data.other && (
              <button type="button" className="link-button small" onClick={() => setHorizon(data.other!.horizon)}>
                {horizonWord[data.other.horizon]} view: {actionWord[data.other.action].toLowerCase()}, {data.other.confidence} confidence
              </button>
            )}
          </div>
        </section>
      ) : (
        <section className="verdict none">
          <Lantern lean={null} confidence={null} size={88} />
          <p className="muted">No {horizonWord[horizon]} view for {asset.symbol} yet.</p>
        </section>
      )}

      {asset.watched && (
        <HoldingPanel symbol={asset.symbol} holding={data.holding} lastClose={data.last_close} demo={data.demo} onChange={reload} />
      )}

      <PriceChart prices={data.prices} markers={markers} />

      {card && card.facts.length > 0 && (
        <section aria-labelledby="facts-title">
          <h2 id="facts-title" className="section-title">Why</h2>
          <ul className="facts">
            {card.facts.map((f) => (
              <li key={f.text}>
                <p>{f.text}</p>
                <Source s={f.source} />
              </li>
            ))}
          </ul>
        </section>
      )}

      {card && (card.risks.length > 0 || card.invalidation) && (
        <section className="two-col">
          {card.risks.length > 0 && (
            <div>
              <h2 className="section-title">Risks</h2>
              <ul className="plain">
                {card.risks.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
            </div>
          )}
          {card.invalidation && (
            <div>
              <h2 className="section-title">What would change this view</h2>
              <p>{card.invalidation}</p>
            </div>
          )}
        </section>
      )}

      {card && card.upcoming_events.length > 0 && (
        <section aria-labelledby="ev-title">
          <h2 id="ev-title" className="section-title">Dates inside this view</h2>
          <ul className="events-inline">
            {card.upcoming_events.map((e) => (
              <li key={e.date + e.name}>
                <span className="event-date num">{weekday(e.date)}</span> {e.name}
              </li>
            ))}
          </ul>
        </section>
      )}

      {data.news.length > 0 && (
        <section aria-labelledby="news-title">
          <h2 id="news-title" className="section-title">Recent news that mattered</h2>
          <ul className="news">
            {data.news.map((n) => (
              <li key={n.url + n.date}>
                <a href={n.url} target="_blank" rel="noreferrer noopener">{n.title}</a>
                <p className="muted small">
                  {n.source}, {day(n.date)}. {sentimentWord(n.sentiment)}, impact {n.impact} of 3.
                </p>
              </li>
            ))}
          </ul>
        </section>
      )}

      {data.history.length > 0 && (
        <section aria-labelledby="hist-title">
          <h2 id="hist-title" className="section-title">Past calls</h2>
          <table className="calls">
            <thead>
              <tr>
                <th scope="col">Written</th>
                <th scope="col">View</th>
                <th scope="col" className="r">Return</th>
                <th scope="col" className="r">Result</th>
              </tr>
            </thead>
            <tbody>
              {data.history.map((h) => (
                <tr key={h.id}>
                  <td className="num">{day(h.created_at)}</td>
                  <td>
                    {horizonWord[h.horizon]}, {leanShort[h.lean].toLowerCase()}
                  </td>
                  <td className="r num">{h.score ? pct(h.score.return_pct) : "–"}</td>
                  <td className="r">
                    {h.score ? <span className={`result ${h.score.hit ? "hit" : "miss"}`}>{h.score.hit ? "Right" : "Wrong"}</span> : <span className="muted">Waiting</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {note && <p className="muted small" role="status">{note}</p>}
      {asset.watched && !data.demo && (
        <div className="asset-tools">
          <button type="button" className="button" disabled={data.preparing}
            onClick={() => act(() => send("POST", `/api/assets/${encodeURIComponent(asset.symbol)}/refresh`), "Queued. Fresh views arrive in a few minutes.")}>
            Write fresh views now
          </button>
          <button type="button" className="button quiet" disabled={!!data.holding}
            title={data.holding ? "Mark it as sold first" : undefined}
            onClick={() => act(async () => {
              await send("DELETE", `/api/assets/${encodeURIComponent(asset.symbol)}`);
              navigate("/");
            }, "Removed")}>
            Stop watching
          </button>
        </div>
      )}

      <p className="fine">
        {card ? `Written by ${card.model} from the facts above. ` : ""}Decision support for your own research, not financial advice.
      </p>
    </article>
  );
}
