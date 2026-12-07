import { DemoNote, Problem, Skeleton } from "../components/Common";
import { useApi } from "../lib/api";
import { day, horizonWord, leanShort, pct } from "../lib/format";
import type { Group, RecordData } from "../lib/types";

const KEY_WORD: Record<string, string> = {
  week: "1-week views",
  month: "1-month views",
  high: "High confidence",
  medium: "Medium confidence",
  low: "Low confidence",
  stock: "Stocks",
  crypto: "Crypto",
};

function Bars({ groups, label }: { groups: Group[]; label: string }) {
  if (!groups.length) return null;
  return (
    <section aria-label={label}>
      <h2 className="section-title">{label}</h2>
      <ul className="bars">
        {groups.map((g) => (
          <li key={g.key}>
            <span className="bar-label">{KEY_WORD[g.key] ?? g.key}</span>
            <span className="bar-track" aria-hidden="true">
              <span className="bar-fill" style={{ width: `${g.rate ?? 0}%` }} />
              <span className="bar-chance" />
            </span>
            <span className="bar-figure num">
              {g.rate == null ? "–" : `${Math.round(g.rate)}%`}
              <span className="muted small"> of {g.calls}</span>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function summary(d: RecordData): string {
  const total = d.by_horizon.reduce((s, g) => s + g.calls, 0);
  if (!total) return "No calls have been scored yet.";
  const hits = d.by_horizon.reduce((s, g) => s + g.hits, 0);
  return `${Math.round((hits / total) * 100)}% of ${total} scored calls were right.`;
}

export function RecordScreen() {
  const { data, error, loading, reload } = useApi<RecordData>("/api/record");
  return (
    <section className="page" aria-labelledby="rec-title">
      <header>
        <h1 id="rec-title" className="headline">{data ? summary(data) : "Track record"}</h1>
        <p className="muted measure">
          A call is right when the asset beats its benchmark by more than 0.5 points in the direction of the lean, or
          stays within 2 points of it for a neutral view. The line on each bar marks 50%, a coin toss.
        </p>
        <DemoNote show={data?.demo} />
      </header>
      {error && !data && <Problem error={error} onRetry={reload} />}
      {loading && !data && <Skeleton lines={6} />}
      {data && (
        <>
          <Bars groups={data.by_horizon} label="By horizon" />
          <Bars groups={data.by_confidence} label="By confidence" />
          <Bars groups={data.by_class} label="By asset type" />
          {data.recent.length > 0 && (
            <section aria-labelledby="recent-title">
              <h2 id="recent-title" className="section-title">Latest scored calls</h2>
              <ul className="scored">
                {data.recent.map((r) => (
                  <li key={r.symbol + r.created_at}>
                    <div>
                      <p><span className="sym-sm">{r.symbol}</span> <span className="muted small num">{day(r.created_at)}</span></p>
                      <p className="muted small">{horizonWord[r.horizon]}, {leanShort[r.lean].toLowerCase()}, {r.confidence} confidence</p>
                    </div>
                    <div className="r">
                      <p className={`result ${r.hit ? "hit" : "miss"}`}>{r.hit ? "Right" : "Wrong"}</p>
                      <p className="muted small num">{pct(r.return_pct)}, benchmark {pct(r.benchmark_return_pct)}</p>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {data.pending > 0 && <p className="muted small">{data.pending} more calls are waiting for their horizon to end.</p>}
        </>
      )}
    </section>
  );
}
