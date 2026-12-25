import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { DemoNote, HorizonToggle, Problem, Skeleton, useHorizon } from "../components/Common";
import { Lantern } from "../components/Lantern";
import { requestJob, send, useApi } from "../lib/api";
import { ago, confWord, day, oddsSentence } from "../lib/format";
import type { Found, Ideas } from "../lib/types";

function AddAsset() {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<Found[]>();
  const [errors, setErrors] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string>();
  const navigate = useNavigate();
  const input = useRef<HTMLInputElement>(null);
  const { hash } = useLocation();

  useEffect(() => {
    if (hash === "#add") input.current?.focus();
  }, [hash]);

  const search = async (e: FormEvent) => {
    e.preventDefault();
    if (!q.trim()) return;
    setBusy(true);
    setMsg(undefined);
    try {
      const res = await fetch(`/api/search?q=${encodeURIComponent(q.trim())}`);
      if (!res.ok) throw new Error(res.statusText);
      const data = await res.json();
      setResults(data.results);
      setErrors(data.errors ?? []);
    } catch (err) {
      setMsg(`Search failed: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  const add = async (f: Found) => {
    try {
      const r = await send<{ symbol: string }>("POST", "/api/assets", f);
      navigate(`/asset/${encodeURIComponent(r.symbol)}`);
    } catch (err) {
      setMsg(`Couldn't add ${f.symbol}: ${(err as Error).message}`);
    }
  };

  return (
    <section id="add" aria-labelledby="add-title">
      <h2 id="add-title" className="section-title">Add a stock or coin</h2>
      <form className="search" onSubmit={search} role="search">
        <label className="visually-hidden" htmlFor="q">Name or ticker</label>
        <input id="q" ref={input} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name or ticker, e.g. Saab or SOL"
          autoComplete="off" enterKeyHint="search" />
        <button type="submit" className="button" disabled={busy || !q.trim()}>
          Search
        </button>
      </form>
      {msg && <p className="warn small">{msg}</p>}
      {errors.map((e) => (
        <p key={e} className="muted small">{e}</p>
      ))}
      {results && results.length === 0 && <p className="muted">Nothing found for "{q}". Try the company's full name or its ticker.</p>}
      {results && results.length > 0 && (
        <ul className="found">
          {results.map((f) => (
            <li key={`${f.asset_class}${f.ticker ?? f.coingecko_id}`}>
              <div>
                <p>
                  <span className="sym-sm">{f.symbol}</span> {f.name}
                </p>
                <p className="muted small">
                  {f.asset_class === "crypto" ? `Crypto${f.rank ? `, rank ${f.rank} by market value` : ""}` : `Stock${f.exchange ? `, ${f.exchange}` : ""}`}
                </p>
              </div>
              {f.watched ? (
                <span className="muted small">Watching</span>
              ) : (
                <button type="button" className="button" onClick={() => add(f)}>
                  Add
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function IdeasScreen() {
  const { horizon } = useHorizon();
  const { data, error, loading, reload } = useApi<Ideas>(`/api/ideas?horizon=${horizon}`);
  const navigate = useNavigate();
  const [msg, setMsg] = useState<string>();
  const [scan, setScan] = useState<"queued">();
  const scanNow = async () => {
    try {
      await requestJob("discover");
      setScan("queued");
    } catch (err) {
      setMsg(`Couldn't start the scan: ${(err as Error).message}`);
    }
  };

  const act = async (id: number, action: "add" | "dismiss", symbol: string) => {
    try {
      const r = await send<{ symbol?: string }>("POST", `/api/suggestions/${id}/${action}`);
      if (action === "add" && r.symbol) navigate(`/asset/${encodeURIComponent(r.symbol)}`);
      else reload();
    } catch (err) {
      setMsg(`Couldn't update ${symbol}: ${(err as Error).message}`);
    }
  };

  return (
    <section className="page" aria-labelledby="ideas-title">
      <header>
        <h1 id="ideas-title" className="headline">
          {data ? (data.picks.length ? `${data.picks.length} of your watched assets look worth buying.` : "Nothing you watch looks worth buying right now.") : "Ideas"}
        </h1>
        <div className="today-meta">
          <HorizonToggle />
        </div>
        <DemoNote show={data?.demo} />
      </header>
      {error && !data && <Problem error={error} onRetry={reload} />}
      {loading && !data && <Skeleton lines={5} />}
      {msg && <p className="warn small">{msg}</p>}

      {data && data.picks.length > 0 && (
        <section aria-labelledby="picks-title">
          <h2 id="picks-title" className="section-title">Worth a look</h2>
          <ul className="picks">
            {data.picks.map((p) => (
              <li key={p.symbol}>
                <Link to={`/asset/${encodeURIComponent(p.symbol)}`} className="pick-row">
                  <Lantern lean={p.lean} confidence={p.confidence} />
                  <div>
                    <p>
                      <span className="sym-sm">{p.symbol}</span> <span className="muted small">{p.name}</span>
                    </p>
                    {p.both && <p className="both small">Looks good over both 1 week and 1 month</p>}
                    <p>{p.reason}</p>
                    <p className="muted small">
                      {confWord[p.confidence]}. {oddsSentence(p.odds)}
                    </p>
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      {data && (
        <section aria-labelledby="sugg-title">
          <h2 id="sugg-title" className="section-title">
            New ideas <span className="muted small">{data.last_scan ? `scanned ${ago(data.last_scan)}` : "scanned every morning"}</span>
          </h2>
          {data.suggestions.length === 0 ? (
            <div className="scan-empty">
              <p className="muted">
                No new suggestions. Every morning Fanoos screens Stockholm and US stocks and the top 100 coins for strength, reads the news behind it, and suggests the best ones you don't watch yet.
              </p>
              {!data.demo && (
                <button type="button" className="button" onClick={scanNow} disabled={scan === "queued"}>
                  {scan === "queued" ? "Scanning, check back in a few minutes" : "Scan now"}
                </button>
              )}
            </div>
          ) : (
            <ul className="found">
              {data.suggestions.map((s) => (
                <li key={s.id}>
                  <div>
                    <p>
                      <span className="sym-sm">{s.symbol}</span> {s.name}
                    </p>
                    <p>{s.reason}</p>
                    <p className="muted small">
                      {s.url ? (
                        <a href={s.url} target="_blank" rel="noreferrer noopener" className="source">
                          {s.source ?? "Source"}
                        </a>
                      ) : null}
                      {s.url ? ", " : ""}
                      {day(s.created_at)}
                    </p>
                  </div>
                  <div className="stack">
                    <button type="button" className="button" disabled={data.demo} onClick={() => act(s.id, "add", s.symbol)}>
                      Watch
                    </button>
                    <button type="button" className="button quiet" disabled={data.demo} onClick={() => act(s.id, "dismiss", s.symbol)}>
                      Not interested
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      <AddAsset />
    </section>
  );
}
