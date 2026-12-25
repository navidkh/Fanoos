# Fanoos — Technical Design

Status: v0.1, implemented in the first release (2026-12-07) · Owner: Navid
Product spec: [News-Driven Investment Assistant — Spec](https://claude.ai/artifact/Jjsr2SnexfVNwhmtYdf7ct)

Fanoos is a personal decision-support tool. It reads news, fundamentals and macro data for a
watchlist and produces sourced **weekly** and **monthly** views per asset. It never trades.

---

## 1. Goals and non-goals

**Goals**
- Weekly (event-driven) and monthly (fundamentals + news) view per asset, every claim linked to a source.
- Runs as one Docker Compose stack on the CasaOS server.
- Claude API spend is hard-capped (default USD 15/month) and visible.
- Every view is logged and scored later, so accuracy is measured.

**Non-goals (v1)**
- Broker integration or automatic orders.
- Intraday or daily trade signals.
- Multi-user access or offering advice to others (regulatory reasons).

---

## 2. Components

| Container | Tech | Responsibility |
| --- | --- | --- |
| `db` | PostgreSQL 16 | All state: articles, prices, metrics, cards, call log, token usage |
| `worker` | Python 3.12, APScheduler | Scheduled jobs: ingest, triage, views, scoring. Runs inside the `fanoos` app container (`RUN_WORKER=true`) or as its own process (`python -m fanoos.jobs`) |
| `api` | Python 3.12, FastAPI | JSON API + serves the PWA front end; reachable only over Tailscale |
| `notifier` | part of `worker` (v1) | Sends reports to Telegram bot and/or email |

One Python package (`fanoos`) is shared by `worker` and `api`; both images are built from the same
Dockerfile with different commands.

```
fanoos/
  config.py          # settings from env + config/watchlist.yaml
  db/                # SQLAlchemy models, Alembic migrations
  sources/           # one adapter per provider (news, prices, fundamentals, macro, onchain)
  pipeline/
    ingest.py        # fetch + normalize + dedupe
    triage.py        # Haiku: relevance, asset tags, sentiment
    facts.py         # build per-asset fact sheet (pure code, no LLM)
    views.py         # Sonnet: weekly / monthly cards
    scoring.py       # evaluate past calls against prices
  llm/
    client.py        # Anthropic SDK wrapper: budget guard, logging, retries
    prompts/         # versioned prompt files (triage_v2.md, view_v1.md)
    schemas.py       # pydantic models for LLM JSON output
  report/            # render markdown/HTML report, Telegram, email
  api/               # FastAPI app
  jobs.py            # APScheduler job definitions
web/                 # PWA: Vite + React + TypeScript, built into the api image
```

### 2.1 Front end (PWA)

- Vite + React + TypeScript, `vite-plugin-pwa` (Workbox). Built in the Docker image and served by FastAPI.
- Installable on iPhone, iPad and Windows: web manifest, maskable icons, standalone display, dark theme.
- Offline: app shell precached; `/api/*` responses cached network-first, so the last report opens offline.
- Screens: **Today** (horizon switch, upcoming events, watchlist leans), **Asset** (thesis, sourced facts,
  risks, invalidation, history of past calls), **Record** (hit rates, recent calls), **Settings** (budget,
  pipeline status, run jobs manually).
- Service workers need HTTPS: serve it with `tailscale serve --https=443 http://127.0.0.1:8088`, which gives a
  `*.ts.net` certificate and keeps it private to the tailnet.
- `DEMO_MODE=true` serves sample data (clearly labelled) so the UI can be built and tested without keys.

---

## 3. Data flow

1. **Ingest** (every 2 h, at :15): each source adapter fetches new items and writes them to `articles`,
   `prices_daily`, `fundamentals`, `macro_events`, `onchain_metrics`. Articles are deduped by
   normalized URL and by title hash.
2. **Triage** (every 2 h, at :35): untriaged articles are sent to Haiku in batches of 20. Output
   per article: relevant assets, event type, sentiment (-2..+2), impact (0..3), one-line summary.
   Irrelevant articles (no asset, impact 0) are kept but excluded downstream.
3. **Fact sheet** (before each view): pure code builds a JSON fact sheet per asset: price changes,
   valuation metrics, latest fundamentals, upcoming events, top-N triaged articles by impact. All
   numbers are computed here, never by the LLM.
4. **View** (weekly Sunday 18:00, monthly 1st of month 08:00, Europe/Stockholm): Sonnet receives the fact
   sheet and returns a card (schema in §5). Cards are validated; any fact without a `source_id` that
   exists in the fact sheet is dropped. A card with fewer than 2 valid facts is marked `insufficient`.
5. **Report**: cards are rendered into one report and sent via Telegram/email; also shown in the dashboard.
6. **Scoring** (daily 07:00): for every card whose horizon has ended, record the realized return vs the
   benchmark and mark the call as hit/miss.

Daily brief (optional, v1.1): Haiku summarizes the day's high-impact items per asset at 07:30.

---

## 4. Data model (summary)

Source of truth: SQLAlchemy models in [`fanoos/db/models.py`](../fanoos/db/models.py); tables are created on startup in v1, Alembic later.

| Table | Key columns |
| --- | --- |
| `assets` | `id`, `symbol`, `name`, `asset_class` (stock/crypto), `exchange`, `benchmark_symbol`, `active` |
| `articles` | `id`, `url`, `url_hash`, `title`, `lead`, `source`, `published_at`, `fetched_at`, `triaged_at` |
| `article_tags` | `article_id`, `asset_id`, `event_type`, `sentiment`, `impact`, `summary`, `prompt_version` |
| `prices_daily` | `asset_id`, `date`, `open`, `high`, `low`, `close`, `volume` |
| `fundamentals` | `asset_id`, `as_of`, `metric`, `value`, `source` |
| `macro_events` | `id`, `event_date`, `region`, `name`, `importance`, `actual`, `forecast`, `previous` |
| `cards` | `id`, `asset_id`, `horizon` (week/month), `created_at`, `lean`, `confidence`, `body` (jsonb), `fact_sheet` (jsonb), `prompt_version`, `model`, `status` |
| `card_scores` | `card_id`, `scored_at`, `price_at_call`, `price_at_end`, `return_pct`, `benchmark_return_pct`, `hit` |
| `llm_calls` | `id`, `ts`, `stage`, `model`, `batch`, `input_tokens`, `output_tokens`, `cache_read_tokens`, `cost_usd`, `status` |

---

## 5. LLM contracts

All LLM output is JSON validated with pydantic; invalid output is retried once, then logged and skipped.
Prompts live in `fanoos/llm/prompts/` and carry a version; the version is stored with every result
so prompt changes can be compared in scoring.

### 5.1 Triage (Haiku 5.5)

Input: system prompt (cached) + watchlist (symbol, name, aliases) + up to 20 articles (id, title, lead).
Output:

```json
{"items": [
  {"article_id": 123, "assets": ["ASML"], "event_type": "regulation",
   "sentiment": -1, "impact": 2, "summary": "New Dutch export rule limits DUV sales to China."}
]}
```

`event_type` ∈ earnings, guidance, regulation, legal, m_and_a, product, macro, security_incident,
listing, flows, other.

### 5.2 Weekly / monthly card (Sonnet 5.5)

Input: system prompt (cached) + fact sheet JSON. Output: [`schemas/card.schema.json`](../schemas/card.schema.json).

```json
{
  "asset": "ASML", "horizon": "month",
  "lean": "positive", "confidence": "medium",
  "thesis": "Orders recovering while valuation sits below its 5-year average.",
  "facts": [
    {"text": "Q3 orders up 20% year on year", "source_id": "fund:ASML:orders_q3"},
    {"text": "Stock down 12% since export-rule news", "source_id": "calc:ASML:ret_since_2026-11-14"}
  ],
  "risks": ["China revenue exposure"],
  "upcoming_events": [{"date": "2027-01-21", "name": "Q4 earnings"}],
  "invalidation": "Orders guidance cut at Q4 earnings"
}
```

Rules enforced in code after the call:
- `lean` ∈ positive / neutral / negative; never "buy"/"sell".
- every `source_id` must exist in the fact sheet, else the fact is dropped.
- numbers in `facts.text` must match a value in the fact sheet (tolerance 0.5 pp), else dropped.

---

## 6. Token budget guard

Implemented in `fanoos/llm/client.py`; every Claude call goes through it.

1. Before a call: estimate cost = `count_tokens(input)` × input price + `max_tokens` × output price.
2. If `month_spend + estimate > MONTHLY_BUDGET_USD` → refuse, log `status=budget_blocked`, notify once.
3. At 80% of budget → notify and switch to **economy mode**: skip daily brief, cap triage at 100
   articles/day, monthly views only for assets with impact ≥ 2 news.
4. After a call: write actual usage from the API response to `llm_calls`.
5. Scheduled stages use the Message Batches API (50% cheaper); results are polled by the worker.

Second line of defence: a monthly spend limit set in the Claude Console.

Defaults (env): `MONTHLY_BUDGET_USD=15`, `TRIAGE_MAX_ARTICLES_PER_DAY=300`, `TRIAGE_BATCH_SIZE=20`,
`VIEW_MAX_ARTICLES_PER_ASSET=15`, `HAIKU_MAX_PROMPT_TOKENS=90000` (stays under the 100k price step).

---

## 7. Scoring

- Weekly card: return from close on the card date to close 5 trading days later (crypto: 7 days).
- Monthly card: 21 trading days (crypto: 30 days).
- Hit: positive lean and return > benchmark + 0.5%; negative lean and return < benchmark − 0.5%;
  neutral and |return − benchmark| ≤ 2%.
- Benchmarks: OMXS30 for Swedish stocks, S&P 500 for US stocks, BTC for other crypto, USD for BTC.
- Dashboard shows hit rate by horizon, confidence, asset class and prompt version.

---

## 8. Security and operations

- Secrets in `.env` (not committed); API keys read-only where providers allow.
- No public ports. The dashboard binds to the Tailscale interface or is reached through it.
- Postgres volume backed up nightly (`pg_dump` to the CasaOS data share, keep 14 days).
- Logs to stdout (JSON); `docker compose logs` or CasaOS log view.
- Healthcheck endpoints: `api /health`, worker heartbeat row in DB.
- CI (GitHub Actions): Ruff, pytest, build images. Deploy: pull + `docker compose up -d` on the server.

---

## 9. Open decisions

1. Starting watchlist (which 10 assets; how many Swedish stocks).
2. Paid data: start free-only, or budget for one paid fundamentals API?
3. Report channel: Telegram, email, or both.
4. Project name (placeholder: Fanoos).

---

## 10. Holdings, actions, ideas and alerts (0.2)

- The **database is the watchlist**. `watchlist.yaml` seeds it; assets added in the app (search via Yahoo
  and CoinGecko) stay, and assets removed in the app are not re-added from the file. New columns are added
  to existing databases on start (`migrate()`).
- **Holdings**: buy price, date and quantity per asset. The fact sheet gets a `holding` item (gain since
  buy, days held), and the view prompt (`view_v2`) returns an `action`: `hold`, `consider_adding` or
  `consider_selling` when owned, `consider_buying` or `wait` when not. Code makes the action fit the
  ownership state.
- **Odds**: every view shows how often past scored calls with the same horizon, lean and confidence were
  right. No model-made probabilities.
- **Ideas**: owned assets excluded, `consider_buying` views ranked by confidence, plus daily **discovery**
  (07:30, about $0.001 a run): Haiku reads ~120 market headlines and names up to 8 assets outside the watchlist; each is
  resolved to a real listing before it is suggested, and remembered for 60 days.
- **Alerts**: after every tagging run, owned assets with fresh news rated impact ≥2 and negative, or impact 3,
  get a fresh 1-week view and one Telegram message per batch of news, sent once.
- Adding an asset queues `asset:SYM`: fetch its data, tag news, write both views.

## 11. Better suggestions (0.3)

- **No empty tabs**: a daily `fill` job (06:45, and two minutes after start) writes views for any watched asset
  without a 1-week view in 8 days or a 1-month view in 35 days. Ideas lists assets that look worth buying on
  both horizons first.
- **More facts (Finnhub, optional key)**: analyst buy share and its 3-month change, insider buying vs selling
  (MSPR), and the next earnings date as a company event in the fact sheet. Free tier: US stocks.
- **Wider idea scan**: every morning a price screen without Claude (Stockholm large caps via Yahoo charts, US via
  Yahoo predefined screeners, CoinGecko top 100) scores strength, volume and momentum; the top 10 unknown
  candidates get Bing headlines and Sonnet suggests at most 5, each with a reason tied to a headline.
- **Full articles**: Bing News is a second news source because its links point at the publisher. Before views are
  written, the text of each asset's 3 most important recent articles is read once and given to Sonnet.
- **App updates**: the PWA checks for a new version every 30 minutes and on opening, and shows an update banner.

## 12. Sport: football paper betting (0.4)

- **Data**: API-Football (free plan, all competitions, 100 requests a day; Fanoos stops at 90). Per day: league
  check (weekly), each league's season fixtures and results (7), last season once, odds for today and tomorrow
  only where matches exist, injuries for the matches Claude checks (up to 8), closing odds for open bets, and in
  the evening results for leagues that played today.
- **Model** (`fanoos/sport/model.py`): per league, team attack and defence rates with a 120-day half-life and a
  Dixon-Coles low-score correction, blended 65/35 with Elo for home/draw/away; Elo runs across all leagues so
  Champions League ties connect them (cup matches use Elo only). Over/under 2.5 from the score matrix.
- **Final chances** = 50% model, 50% the bookmakers' average with the margin removed: the market is hard to beat,
  so the model only moves it. Claude (Sonnet) reads injuries, form, table and headlines for at most 8 mispriced
  matches a day and may move each outcome by at most 8 points, with sourced facts (unsourced ones are dropped).
- **Paper bet** only if chance x best odds - 1 >= 5%, chance >= 25%, odds <= 6 and Claude says bet. Stake:
  quarter Kelly, at most 2% of the virtual bankroll (1,000 kr). Settled on the 90-minute result; void if
  postponed. Closing odds are recorded shortly before kickoff, and beating them (CLV) is the early test of an edge.
