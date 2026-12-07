import { Link, useParams } from "react-router-dom";
import { Sparkline } from "../components/Charts";
import { DemoNote, HorizonToggle, Problem, Skeleton, useHorizon } from "../components/Common";
import { Lantern } from "../components/Lantern";
import { useApi } from "../lib/api";
import { actionTone, actionWord, ago, horizonLong, pct, weekday } from "../lib/format";
import type { Today as TodayData, TodayAsset } from "../lib/types";

function joinNames(xs: string[]): string {
  if (xs.length <= 1) return xs.join("");
  return `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;
}

const nb = (sym: string) => sym.replace(/-/g, "\u2011"); // keep ERIC-B on one line

function headline(assets: TodayAsset[], when: string): string {
  if (!assets.some((a) => a.action)) return `No views written for ${when} yet.`;
  const pick = (act: string) => assets.filter((a) => a.action === act && a.status === "ok").map((a) => nb(a.symbol));
  const sell = pick("consider_selling");
  const add = pick("consider_adding");
  const buy = pick("consider_buying");
  const parts: string[] = [];
  if (sell.length) parts.push(`Consider selling ${joinNames(sell)}.`);
  if (add.length) parts.push(`Consider adding to ${joinNames(add)}.`);
  if (buy.length) parts.push(`${joinNames(buy)} ${buy.length > 1 ? "look" : "looks"} worth buying.`);
  if (!parts.length) return `Nothing needs action ${when}.`;
  return parts.join(" ");
}

function Row({ a, active }: { a: TodayAsset; active: boolean }) {
  const label = !a.action ? "No view yet" : a.status === "insufficient" ? "Thin evidence" : actionWord[a.action];
  const tone = a.action && a.status !== "insufficient" ? actionTone[a.action] : "none";
  const sub = a.holding?.gain_pct != null ? `${pct(a.holding.gain_pct)} since bought` : pct(a.change_pct);
  return (
    <li>
      <Link to={`/asset/${encodeURIComponent(a.symbol)}`} className={`row${active ? " active" : ""}`} aria-current={active ? "page" : undefined}>
        <Lantern lean={a.lean} confidence={a.confidence} />
        <span className="row-name">
          <span className="sym">{a.symbol}</span>
          <span className="muted small">{a.name}</span>
        </span>
        <Sparkline values={a.spark} />
        <span className="row-figures">
          <span className={`action-word ${tone}`}>{label}</span>
          <span className="muted small num">{sub}</span>
        </span>
      </Link>
    </li>
  );
}

export function TodayList() {
  const { horizon } = useHorizon();
  const { symbol } = useParams();
  const { data, error, loading, reload } = useApi<TodayData>(`/api/today?horizon=${horizon}`, 5 * 60_000);

  return (
    <section className="today" aria-labelledby="today-title">
      <header className="today-head">
        <p className="wordmark-mobile" lang="fa" aria-hidden="true">فانوس</p>
        <h1 id="today-title" className="headline">
          {data ? headline(data.assets, horizonLong[horizon]) : "Your watchlist"}
        </h1>
        <div className="today-meta">
          <HorizonToggle />
          {data?.generated_at && <span className="muted small">Written {ago(data.generated_at)}</span>}
        </div>
        <DemoNote show={data?.demo} />
      </header>

      {error && !data && <Problem error={error} onRetry={reload} />}
      {loading && !data && <Skeleton lines={6} />}

      {data && data.events.length > 0 && (
        <section className="events" aria-labelledby="events-title">
          <h2 id="events-title" className="section-title">Coming up</h2>
          <ul>
            {data.events.map((e) => (
              <li key={`${e.date}${e.name}`}>
                <span className="event-date num">{weekday(e.date)}</span>
                <span>{e.name}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {data && data.assets.some((a) => a.held) && (
        <section aria-labelledby="own-title">
          <h2 id="own-title" className="section-title">You own</h2>
          <ul className="rows">
            {data.assets.filter((a) => a.held).map((a) => (
              <Row key={a.symbol} a={a} active={a.symbol === symbol} />
            ))}
          </ul>
        </section>
      )}

      {data && (
        <section aria-labelledby="watch-title">
          <h2 id="watch-title" className="section-title">
            Watching <span className="muted small">change over {horizon === "week" ? "the last week" : "the last month"}</span>
            <Link to="/ideas#add" className="title-action">Add an asset</Link>
          </h2>
          {data.assets.length === 0 ? (
            <p className="empty">
              You aren't watching anything yet. <Link to="/ideas#add">Add a stock or coin</Link> to get started.
            </p>
          ) : (
            <ul className="rows">
              {data.assets.filter((a) => !a.held).map((a) => (
                <Row key={a.symbol} a={a} active={a.symbol === symbol} />
              ))}
            </ul>
          )}
          {data.assets.length > 0 && !data.assets.some((a) => a.lean) && (
            <p className="empty">
              Weekly views are written on Sunday evening and monthly views on the 1st. To write one now, go to{" "}
              <Link to="/status">Status</Link> and choose Run now.
            </p>
          )}
        </section>
      )}
    </section>
  );
}

export function PickAsset() {
  return (
    <div className="pick">
      <Lantern lean={null} confidence={null} size={72} />
      <p className="muted">Choose an asset to read its view, the facts behind it and how past calls went.</p>
    </div>
  );
}
