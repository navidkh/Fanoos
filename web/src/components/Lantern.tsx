import { useId } from "react";
import type { Confidence, Lean } from "../lib/types";

const GLOW: Record<Confidence, number> = { low: 0.35, medium: 0.65, high: 1 };

interface Props {
  lean: Lean | null;
  confidence: Confidence | null;
  size?: number;
}

/**
 * The lean mark. Positive: a warm lit flame. Negative: a cool, low flame. Neutral or no view: unlit.
 * Glow strength follows confidence, so a bright lantern means a strong, well-evidenced view.
 */
export function Lantern({ lean, confidence, size = 40 }: Props) {
  const id = useId().replace(/:/g, "");
  const lit = lean === "positive" || lean === "negative";
  const warm = lean === "positive";
  const glow = lit && confidence ? GLOW[confidence] : 0;
  const core = warm ? "#FFE3A3" : "#D6E1F5";
  const edge = warm ? "#F2B544" : "#8FA6CF";
  const label = lean ? `${lean} lean${confidence ? `, ${confidence} confidence` : ""}` : "no view yet";

  return (
    <svg width={size} height={size} viewBox="0 0 48 48" role="img" aria-label={label} className="lantern">
      <defs>
        <radialGradient id={`g${id}`} cx="50%" cy="58%" r="50%">
          <stop offset="0" stopColor={edge} stopOpacity={0.75 * glow} />
          <stop offset="1" stopColor={edge} stopOpacity="0" />
        </radialGradient>
        <linearGradient id={`f${id}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={core} />
          <stop offset="1" stopColor={edge} />
        </linearGradient>
      </defs>
      {lit && <circle cx="24" cy="28" r="23" fill={`url(#g${id})`} />}
      <g fill="none" stroke="var(--parchment)" strokeOpacity={lean ? 0.9 : 0.45} strokeWidth="1.8" strokeLinejoin="round">
        <circle cx="24" cy="7.5" r="2.3" />
        <path d="M19 12.5h10l-1.6-2.7h-6.8z" />
        <path d="M18 14h12c.7 4 .8 11 0 17H18c-.8-6-.7-13 0-17z" />
        <path d="M17 31h14v3H17z" />
      </g>
      {lit ? (
        <path
          d={warm ? "M24 17.5c2.4 3.1 3.4 5.2 3.4 7.2a3.4 3.4 0 0 1-6.8 0c0-2 1-4.1 3.4-7.2z" : "M24 21.5c1.8 2.2 2.6 3.6 2.6 5a2.6 2.6 0 0 1-5.2 0c0-1.4.8-2.8 2.6-5z"}
          fill={`url(#f${id})`}
        />
      ) : (
        <circle cx="24" cy="27" r="1.4" fill="var(--mist)" opacity={lean ? 0.9 : 0.4} />
      )}
    </svg>
  );
}
