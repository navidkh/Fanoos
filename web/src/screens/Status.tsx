import { useEffect, useState } from "react";
import { DemoNote, Problem, Skeleton } from "../components/Common";
import { requestJob, send, useApi } from "../lib/api";
import { ago, tokens, usd } from "../lib/format";
import type { StatusData } from "../lib/types";

const JOB_WORD: Record<string, string> = {
  ingest: "Fetch news and prices",
  triage: "Tag new articles",
  week: "Write 1-week views",
  month: "Write 1-month views",
  fill: "Write missing views",
  sport: "Football predictions",
  discover: "Scan the market for new ideas",
  scoring: "Score past calls",
};
const STAGE_WORD: Record<string, string> = {
  triage: "Tagging articles",
  week: "1-week views",
  month: "1-month views",
  discover: "Scanning for ideas",
  sport: "Football team news",
};

interface InstallEvent extends Event {
  prompt: () => Promise<void>;
}

function useInstall() {
  const [evt, setEvt] = useState<InstallEvent | null>(null);
  const [installed, setInstalled] = useState(window.matchMedia("(display-mode: standalone)").matches);
  useEffect(() => {
    const onPrompt = (e: Event) => {
      e.preventDefault();
      setEvt(e as InstallEvent);
    };
    const onInstalled = () => setInstalled(true);
    window.addEventListener("beforeinstallprompt", onPrompt);
    window.addEventListener("appinstalled", onInstalled);
    return () => {
      window.removeEventListener("beforeinstallprompt", onPrompt);
      window.removeEventListener("appinstalled", onInstalled);
    };
  }, []);
  return { evt, installed };
}

function Install() {
  const { evt, installed } = useInstall();
  const ios = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  if (installed) return <p className="muted">Fanoos is installed on this device.</p>;
  if (evt) {
    return (
      <button type="button" className="button primary" onClick={() => evt.prompt()}>
        Install Fanoos
      </button>
    );
  }
  if (ios) return <p>In Safari, tap Share, then Add to Home Screen.</p>;
  return <p className="muted">Open Fanoos in Chrome or Edge over HTTPS and use Install app in the address bar.</p>;
}

export function StatusScreen() {
  const { data, error, loading, reload } = useApi<StatusData>("/api/status", 30_000);
  const [queued, setQueued] = useState<Record<string, string>>({});

  const run = async (name: string) => {
    setQueued((q) => ({ ...q, [name]: "Asking the worker" }));
    try {
      const r = await requestJob(name);
      setQueued((q) => ({ ...q, [name]: r.demo ? "Not available in demo mode" : r.queued ? "Queued" : "Already queued" }));
      reload();
    } catch (e) {
      setQueued((q) => ({ ...q, [name]: `Couldn't queue: ${(e as Error).message}` }));
    }
  };

  const [tg, setTg] = useState<{ ok: boolean; text: string }>();
  const testTelegram = async () => {
    setTg({ ok: true, text: "Sending…" });
    try {
      await send("POST", "/api/telegram/test");
      setTg({ ok: true, text: "Sent. Check Telegram." });
    } catch (e) {
      setTg({ ok: false, text: (e as Error).message });
    }
  };

  const month = new Date().toLocaleDateString("en-GB", { month: "long" });

  return (
    <section className="page" aria-labelledby="st-title">
      <header>
        <h1 id="st-title" className="headline">
          {data ? `${usd(data.budget.spent_usd)} of ${usd(data.budget.cap_usd)} spent on Claude in ${month}.` : "Status"}
        </h1>
        <DemoNote show={data?.demo} />
      </header>
      {error && !data && <Problem error={error} onRetry={reload} />}
      {loading && !data && <Skeleton lines={6} />}
      {data && (
        <>
          <section aria-label="Budget">
            <div className="meter" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(data.budget.ratio * 100)} aria-label="Budget used">
              <span className="meter-fill" style={{ width: `${Math.min(100, data.budget.ratio * 100)}%` }} />
              <span className="meter-mark" style={{ left: "80%" }} />
            </div>
            <p className="muted small">
              {data.budget.mode === "normal" && "At 80% Fanoos switches to economy mode; at 100% it stops calling Claude until next month."}
              {data.budget.mode === "economy" && "Economy mode: fewer articles are tagged and monthly views only cover assets with big news."}
              {data.budget.mode === "blocked" && "The monthly cap is reached. No Claude calls until next month, or raise MONTHLY_BUDGET_USD."}
            </p>
            {data.by_stage.length > 0 && (
              <table className="calls">
                <thead>
                  <tr>
                    <th scope="col">Used for</th>
                    <th scope="col" className="r">Calls</th>
                    <th scope="col" className="r">Tokens</th>
                    <th scope="col" className="r">Cost</th>
                  </tr>
                </thead>
                <tbody>
                  {data.by_stage.map((s) => (
                    <tr key={s.stage}>
                      <td>{STAGE_WORD[s.stage] ?? s.stage}</td>
                      <td className="r num">
                        {s.calls}
                        {s.failed > 0 && <span className="warn small"> ({s.failed} unusable)</span>}
                      </td>
                      <td className="r num">
                        {tokens(s.input_tokens)} / {tokens(s.output_tokens)}
                      </td>
                      <td className="r num">{usd(s.cost_usd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <section aria-labelledby="jobs-title">
            <h2 id="jobs-title" className="section-title">Jobs</h2>
            <ul className="jobs">
              {data.jobs.map((j) => (
                <li key={j.name}>
                  <div>
                    <p>{JOB_WORD[j.name] ?? j.name}</p>
                    <p className="muted small">
                      {j.pending ? "Queued or running" : j.last ? `Last run ${ago(j.last.finished_at)}, ${j.last.status}` : "Not run yet"}
                      {queued[j.name] ? `. ${queued[j.name]}` : ""}
                    </p>
                    {j.last?.status === "error" && <p className="warn small">{j.last.message}</p>}
                  </div>
                  <button type="button" className="button" disabled={j.pending} onClick={() => run(j.name)}>
                    Run now
                  </button>
                </li>
              ))}
            </ul>
            <p className="muted small">Writing views also fetches and tags the latest news first, so it can take a few minutes.</p>
          </section>

          <section aria-labelledby="data-title" className="two-col">
            <div>
              <h2 id="data-title" className="section-title">Data</h2>
              <dl className="facts-dl">
                <dt>Assets watched</dt>
                <dd className="num">{data.counts.assets}</dd>
                <dt>Articles stored</dt>
                <dd className="num">{data.counts.articles}</dd>
                <dt>Articles tagged to an asset</dt>
                <dd className="num">{data.counts.tagged}</dd>
                <dt>Views written</dt>
                <dd className="num">{data.counts.cards}</dd>
              </dl>
            </div>
            <div>
              <h2 className="section-title">Setup</h2>
              <dl className="facts-dl">
                <dt>Fanoos version</dt>
                <dd>{data.config.version}</dd>
                <dt>Claude API key</dt>
                <dd>{data.config.api_key_set ? "Set" : "Missing"}</dd>
                <dt>Tagging model</dt>
                <dd>{data.config.model_triage}</dd>
                <dt>Views model</dt>
                <dd>{data.config.model_views}</dd>
                <dt>Finnhub key</dt>
                <dd>{data.config.finnhub_set ? "Set" : "Missing: fewer facts for US stocks"}</dd>
                <dt>API-Football key</dt>
                <dd>{data.config.sport_set ? "Set" : "Missing: Sport is off"}</dd>
                <dt>Batch API</dt>
                <dd>{data.config.use_batch_api ? "On, half price" : "Off"}</dd>
              </dl>
            </div>
          </section>

          <section aria-labelledby="tg-title">
            <h2 id="tg-title" className="section-title">Telegram alerts</h2>
            <p className="muted">
              {data.config.telegram_set
                ? "You get the weekly and monthly views, and an alert when important bad news hits something you own."
                : "Off. Set TELEGRAM_BOT_TOKEN in the Fanoos settings in CasaOS, then send /start to your bot: it replies with the number for TELEGRAM_CHAT_ID."}
            </p>
            {!data.demo && (
              <div className="tg-test">
                <button type="button" className="button" onClick={testTelegram}>
                  Send test message
                </button>
                {tg && <p className={`small ${tg.ok ? "" : "warn"}`} role="status">{tg.text}</p>}
              </div>
            )}
          </section>

          <section aria-labelledby="install-title">
            <h2 id="install-title" className="section-title">Install on this device</h2>
            <Install />
          </section>
        </>
      )}
    </section>
  );
}
