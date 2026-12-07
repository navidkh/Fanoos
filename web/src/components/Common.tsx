import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { horizonWord } from "../lib/format";
import type { Horizon } from "../lib/types";

const KEY = "fanoos.horizon";

function readHorizon(): Horizon {
  try {
    return localStorage.getItem(KEY) === "week" ? "week" : "month";
  } catch {
    return "month";
  }
}

const HorizonCtx = createContext<{ horizon: Horizon; setHorizon: (h: Horizon) => void }>({
  horizon: "month",
  setHorizon: () => {},
});

export function HorizonProvider({ children }: { children: ReactNode }) {
  const [horizon, set] = useState<Horizon>(readHorizon);
  const setHorizon = (h: Horizon) => {
    set(h);
    try {
      localStorage.setItem(KEY, h);
    } catch {
      /* storage unavailable */
    }
  };
  return <HorizonCtx.Provider value={{ horizon, setHorizon }}>{children}</HorizonCtx.Provider>;
}

export const useHorizon = () => useContext(HorizonCtx);

export function HorizonToggle() {
  const { horizon, setHorizon } = useHorizon();
  return (
    <div className="toggle" role="group" aria-label="Horizon">
      {(["week", "month"] as Horizon[]).map((h) => (
        <button key={h} type="button" aria-pressed={horizon === h} onClick={() => setHorizon(h)}>
          {horizonWord[h]}
        </button>
      ))}
    </div>
  );
}

export function DemoNote({ show }: { show?: boolean }) {
  if (!show) return null;
  return <p className="demo-note">Demo mode: everything here is sample data.</p>;
}

export function Problem({ error, onRetry }: { error: Error; onRetry: () => void }) {
  return (
    <div className="problem" role="alert">
      <p>Couldn't reach the Fanoos server: {error.message}. Check that the server is running and that you're on your Tailscale network.</p>
      <button type="button" className="button" onClick={onRetry}>
        Try again
      </button>
    </div>
  );
}

export function Skeleton({ lines = 4 }: { lines?: number }) {
  return (
    <div className="skeleton" aria-busy="true" aria-label="Loading">
      {Array.from({ length: lines }, (_, i) => (
        <div key={i} className="skeleton-line" style={{ width: `${88 - ((i * 17) % 40)}%` }} />
      ))}
    </div>
  );
}

export function OfflineBanner() {
  const [online, setOnline] = useState(navigator.onLine);
  useEffect(() => {
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => {
      window.removeEventListener("online", on);
      window.removeEventListener("offline", off);
    };
  }, []);
  if (online) return null;
  return <div className="offline">You're offline. Showing the last views this device saved.</div>;
}
