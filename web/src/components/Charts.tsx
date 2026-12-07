import { useId } from "react";
import { day, money } from "../lib/format";

export function Sparkline({ values, width = 64, height = 28 }: { values: number[]; width?: number; height?: number }) {
  if (values.length < 2) return <svg width={width} height={height} aria-hidden="true" />;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const pts = values.map((v, i) => [(i / (values.length - 1)) * (width - 4) + 2, height - 3 - ((v - min) / span) * (height - 6)]);
  const last = pts[pts.length - 1];
  return (
    <svg width={width} height={height} aria-hidden="true" className="spark">
      <polyline points={pts.map((p) => p.join(",")).join(" ")} fill="none" stroke="var(--mist)" strokeWidth="1.4" strokeLinejoin="round" />
      <circle cx={last[0]} cy={last[1]} r="2.4" fill="var(--parchment)" />
    </svg>
  );
}

interface Marker {
  date: string;
  tone: "warm" | "cool" | "plain";
}

/** Price line for the asset screen, with dots on the days a view was written. */
export function PriceChart({ prices, markers = [] }: { prices: { date: string; close: number }[]; markers?: Marker[] }) {
  const id = useId().replace(/:/g, "");
  if (prices.length < 2) return <p className="muted">No price history yet.</p>;
  const W = 640;
  const H = 180;
  const padY = 14;
  const closes = prices.map((p) => p.close);
  const min = Math.min(...closes);
  const max = Math.max(...closes);
  const span = max - min || 1;
  const x = (i: number) => (i / (prices.length - 1)) * W;
  const y = (v: number) => H - padY - ((v - min) / span) * (H - padY * 2);
  const line = prices.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(p.close).toFixed(1)}`).join("");
  const byDate = new Map(prices.map((p, i) => [p.date, i]));
  const hiIdx = closes.indexOf(max);
  const loIdx = closes.indexOf(min);

  return (
    <figure className="price-chart">
      <div className="chart-box">
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img"
        aria-label={`Price from ${day(prices[0].date)} to ${day(prices[prices.length - 1].date)}, between ${money(min)} and ${money(max)}`}>
        <defs>
          <linearGradient id={`a${id}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="var(--parchment)" stopOpacity="0.14" />
            <stop offset="1" stopColor="var(--parchment)" stopOpacity="0" />
          </linearGradient>
        </defs>
        <path d={`${line}L${W} ${H}L0 ${H}Z`} fill={`url(#a${id})`} />
        <path d={line} fill="none" stroke="var(--parchment)" strokeWidth="1.6" vectorEffect="non-scaling-stroke" />
      </svg>
      {markers.map((m) => {
        const i = byDate.get(m.date.slice(0, 10));
        if (i == null) return null;
        return (
          <span key={m.date} className={`marker ${m.tone}`} aria-hidden="true"
            style={{ left: `${(x(i) / W) * 100}%`, top: `${(y(prices[i].close) / H) * 100}%` }} />
        );
      })}
      </div>
      <figcaption>
        <span>{day(prices[0].date)}</span>
        <span>
          High {money(max)} on {day(prices[hiIdx].date)}, low {money(min)} on {day(prices[loIdx].date)}
        </span>
        <span>{day(prices[prices.length - 1].date)}</span>
      </figcaption>
    </figure>
  );
}
