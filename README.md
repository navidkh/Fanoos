# Fanoos · فانوس

Fanoos ("lantern") reads news, fundamentals and macro data for your watchlist of stocks and crypto, and
writes a sourced **1-week** and **1-month** view for each asset. Every fact in a view links to where it came
from, and every view is scored once its horizon ends, so you can see whether it's worth listening to.

For assets you own it suggests **hold, consider adding or consider selling**; for the rest, **consider
buying or wait**, always with the reasons and how often similar past calls were right. A weekly news scan
suggests new stocks and coins, and Telegram alerts you when important bad news hits something you own.

It never places trades. Decision support for your own research, not financial advice. Personal use only.

- Installable PWA for iPhone, iPad and Windows, works offline with the last views
- Claude Haiku tags the news, Claude Sonnet writes the views; spend is capped per month
- One container with a built-in scheduler and a SQLite database (Postgres optional) on a home server such as CasaOS

Design: [docs/design.md](docs/design.md)

## Install on CasaOS

The `Image` workflow publishes a ready-made image to `ghcr.io/navidkh/fanoos` (amd64 and arm64) on every
push to `main`, tagged `latest` and with the version from `pyproject.toml` (for example `0.1.1`), so CasaOS
doesn't need to build anything. To update, change the app's **Tag** in CasaOS to the new version.

1. In CasaOS, open **App Store**, choose **Custom Install** (the + icon), then **Import**, and paste
   [`casaos/docker-compose.yml`](casaos/docker-compose.yml).
2. In the form, set `ANTHROPIC_API_KEY` on the *fanoos* container (and `MONTHLY_BUDGET_USD` if not 15). Install.
3. Data is kept in `/DATA/AppData/fanoos/data` (one SQLite file). Edit `/DATA/AppData/fanoos/config/watchlist.yaml` (CasaOS **Files** app) to list your assets, then restart
   the app. On first start it is filled with the example watchlist.
4. Publish it to your tailnet with HTTPS, which a PWA needs to install and work offline. On the server:

   ```bash
   sudo tailscale serve --bg --https=443 http://127.0.0.1:47320
   ```

   Open `https://<server-name>.<your-tailnet>.ts.net`, then **Share → Add to Home Screen** (iPhone/iPad) or
   **Install app** (Chrome/Edge on Windows).
5. In the app, go to **Status** and choose **Run now** on *Fetch news and prices*, then *Write 1-week views*.

CasaOS publishes the app on port 47320 over plain HTTP (its install form can't limit a port to
`127.0.0.1`), so anyone on your home network can open it there (port 47320). Use the HTTPS tailnet address on your devices.
Set a monthly spend limit in the Claude Console as well.

## Run it with plain Docker Compose

```bash
cp .env.example .env                                     # set POSTGRES_PASSWORD and ANTHROPIC_API_KEY
docker compose up -d --build                             # builds the image from source
```

`config/watchlist.yaml` is created from the example on first start. Try it without any keys by setting
`DEMO_MODE=true`: every screen then shows clearly labelled sample data.

## Telegram alerts

1. In Telegram, open **@BotFather**, send `/newbot`, pick a name. It replies with a **token**.
2. In CasaOS, open the Fanoos settings, set `TELEGRAM_BOT_TOKEN`, and save.
3. Send `/start` to your new bot. Fanoos replies with your **chat ID**. Put it in `TELEGRAM_CHAT_ID`, set
   `PUBLIC_URL` to your Fanoos address so alerts link to the app, and save.
4. Send `/start` again (it says *connected*), or use **Send test message** on the Status screen.

Use a bot made only for Fanoos: a bot token can only be read by one app at a time.

You then get the weekly and monthly views, and an alert (with a fresh 1-week view) when news rated
important and negative, or top impact, hits an asset you own.

## Sport: football predictions and paper bets

1. Create a free account at **dashboard.api-football.com** and copy your API key (100 requests a day).
2. In CasaOS, add `API_FOOTBALL_KEY` to the Fanoos settings and save.
3. In Status, choose **Run now** on *Football predictions*. After that it runs every morning at 09:15.

Leagues: Premier League, Allsvenskan, Champions League, La Liga, Serie A, Bundesliga and the Persian Gulf
Pro League (change with `SPORT_LEAGUES`). Fanoos predicts the next days' matches from past results, compares
them with the bookmakers' odds, asks Claude to check team news for matches that look mispriced, and logs a
**paper bet** (no money) only when the edge is at least 5%, the odds are at most 6, and the stake is at most 2%
of a virtual 1,000 kr bankroll. Bets are settled on the result and compared with the closing odds. Judge the
record after 100+ bets. Paper bets only; if betting stops being fun, see stodlinjen.se or spelpaus.se.

## Data sources

| Data | Source | Key |
| --- | --- | --- |
| Stock prices | Yahoo Finance chart endpoint (unofficial) | none |
| Crypto prices | CoinGecko | optional demo key |
| News | Google News and Bing News RSS per asset, extra RSS feeds; article text for important news | none |
| Idea screen | Yahoo charts (Stockholm), Yahoo screeners (US), CoinGecko top 100 | none |
| US company news, fundamentals, analyst ratings, insider trades, earnings dates | Finnhub | `FINNHUB_API_KEY` (free tier) |
| Crypto TVL | DefiLlama | none |
| US release dates (CPI, jobs, GDP, retail sales) | FRED | `FRED_API_KEY` (free) |
| Central bank meetings | `events:` in `config/watchlist.yaml` | none |
| Football fixtures, results, odds, injuries | API-Football | `API_FOOTBALL_KEY` (free: 100 requests a day) |

Check each provider's terms before relying on it. The free sources can change without notice; one failing
source never stops a run, and the Status screen shows the last error.

## Develop

```bash
pip install -e ".[dev]"
DEMO_MODE=true uvicorn fanoos.api.main:app --reload     # API on :8000
cd web && npm install && npm run dev                    # app on :5173, proxies /api
pytest && ruff check .
python -m fanoos.jobs run ingest                         # run one job by hand
```

Without `DATABASE_URL` the app uses a local SQLite file, which is fine for development.
