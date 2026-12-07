import { useState, type FormEvent } from "react";
import { send } from "../lib/api";
import { money, pct } from "../lib/format";
import type { HoldingInfo } from "../lib/types";

interface Props {
  symbol: string;
  holding: HoldingInfo | null;
  lastClose: number | null;
  demo: boolean;
  onChange: () => void;
}

/** "You own this" box: add, edit or mark a holding as sold. */
export function HoldingPanel({ symbol, holding, lastClose, demo, onChange }: Props) {
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  const save = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const num = (k: string) => {
      const v = String(f.get(k) ?? "").replace(",", ".").trim();
      return v ? Number(v) : null;
    };
    setBusy(true);
    setError(undefined);
    try {
      await send("PUT", `/api/assets/${encodeURIComponent(symbol)}/holding`, {
        buy_price: num("buy_price"),
        quantity: num("quantity"),
        buy_date: String(f.get("buy_date") || "") || null,
      });
      setEditing(false);
      onChange();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const sold = async () => {
    setBusy(true);
    setError(undefined);
    try {
      await send("POST", `/api/assets/${encodeURIComponent(symbol)}/holding/close`);
      onChange();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  if (editing) {
    const today = new Date().toISOString().slice(0, 10);
    return (
      <form className="holding-form" onSubmit={save}>
        <p className="holding-title">{holding ? "Edit what you own" : `You own ${symbol}`}</p>
        <p className="muted small">All fields are optional. With a buy price, Fanoos tracks your gain and weighs it in.</p>
        <div className="fields">
          <label>
            Buy price
            <input name="buy_price" inputMode="decimal" defaultValue={holding?.buy_price ?? lastClose ?? ""} />
          </label>
          <label>
            Quantity
            <input name="quantity" inputMode="decimal" defaultValue={holding?.quantity ?? ""} />
          </label>
          <label>
            Bought on
            <input name="buy_date" type="date" max={today} defaultValue={holding?.buy_date ?? today} />
          </label>
        </div>
        {error && <p className="warn small">{error}</p>}
        <div className="actions">
          <button type="submit" className="button primary" disabled={busy}>
            Save
          </button>
          <button type="button" className="button" onClick={() => setEditing(false)}>
            Cancel
          </button>
        </div>
      </form>
    );
  }

  if (!holding) {
    return (
      <div className="holding none">
        <p className="muted">Own {symbol}? Tell Fanoos, and it will say when to hold, add or sell, and alert you on bad news.</p>
        <button type="button" className="button" disabled={demo} onClick={() => setEditing(true)}>
          I own this
        </button>
      </div>
    );
  }

  return (
    <div className="holding">
      <div>
        <p className="holding-title">You own this</p>
        <p className="muted small">
          {holding.quantity ? `${holding.quantity} at ` : "Bought at "}
          {holding.buy_price ? money(holding.buy_price) : "an unknown price"}
          {holding.buy_date ? ` on ${new Date(holding.buy_date).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })}` : ""}
          {holding.value ? `. Worth about ${money(holding.value)} now.` : "."}
        </p>
        {error && <p className="warn small">{error}</p>}
      </div>
      {holding.gain_pct != null && <p className={`gain num ${holding.gain_pct < 0 ? "down" : "up"}`}>{pct(holding.gain_pct)}</p>}
      <div className="actions">
        <button type="button" className="button" disabled={demo || busy} onClick={() => setEditing(true)}>
          Edit
        </button>
        <button type="button" className="button" disabled={demo || busy} onClick={sold}>
          Mark as sold
        </button>
      </div>
    </div>
  );
}
