import { useEffect, useRef, useState } from "react";
import { registerSW } from "virtual:pwa-register";

const CHECK_EVERY_MS = 30 * 60 * 1000;

/** Shows "Update available" when the server has a newer app, instead of waiting for the next restart. */
export function UpdateBanner() {
  const [ready, setReady] = useState(false);
  const update = useRef<((reload?: boolean) => Promise<void>) | null>(null);

  useEffect(() => {
    update.current = registerSW({
      immediate: true,
      onNeedRefresh: () => setReady(true),
      onRegisteredSW: (_url, reg) => {
        if (!reg) return;
        const check = () => reg.update().catch(() => undefined);
        window.setInterval(check, CHECK_EVERY_MS);
        document.addEventListener("visibilitychange", () => document.visibilityState === "visible" && check());
      },
    });
  }, []);

  if (!ready) return null;
  return (
    <div className="update-banner" role="status">
      <span>A new version of Fanoos is ready.</span>
      <button type="button" className="button primary" onClick={() => update.current?.(true)}>
        Update now
      </button>
    </div>
  );
}
