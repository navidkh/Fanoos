import { Link, useParams } from "react-router-dom";
import { PriceChart } from "../components/Charts";
import { DemoNote, Problem, Skeleton, useHorizon } from "../components/Common";
import { Lantern } from "../components/Lantern";
import { useApi } from "../lib/api";
import { confWord, day, horizonWord, leanShort, leanWord, money, pct, weekday } from "../lib/format";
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
  const { data, error, loading, reload } = useApi<AssetDetail>(`/api/assets/${encodeURIComponent(symbol)}?horizon=${horizon}`);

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

      {card ? (
        <section className={`verdict ${card.lean}`} aria-label="Current view">
          <Lantern lean={card.lean} confidence={card.confidence} size={88} />
          <div>
            <p className="verdict-lean">{leanWord[card.lean]}</p>
            <p className="muted">
              {confWord[card.confidence]}. {horizonWord[card.horizon]} view, written {day(card.created_at)}.
            </p>
            <p className="thesis">{card.thesis}</p>
            {card.status === "insufficient" && (
              <p className="warn small">Fewer than two facts passed the source check, so this view is marked low confidence.</p>
            )}
            {data.other && (
              <button type="button" className="link-button small" onClick={() => setHorizon(data.other!.horizon)}>
                {horizonWord[data.other.horizon]} view: {leanShort[data.other.lean].toLowerCase()}, {data.other.confidence} confidence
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

      <p className="fine">
        {card ? `Written by ${card.model} from the facts above. ` : ""}Decision support for your own research, not financial advice.
      </p>
    </article>
  );
}
