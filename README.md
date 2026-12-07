# Fanoos · فانوس

Fanoos ("lantern") reads news, fundamentals and macro data for your watchlist of stocks and crypto, and
writes a sourced **1-week** and **1-month** view for each asset. Every fact in a view links to where it came
from, and every view is scored once its horizon ends, so you can see whether it's worth listening to.

It never places trades. Decision support for your own research, not financial advice. Personal use only.

- Installable PWA for iPhone, iPad and Windows, works offline with the last views
- Claude Haiku tags the news, Claude Sonnet writes the views; spend is capped per month
- Runs as one Docker Compose stack (Postgres, API + app, worker) on a home server such as CasaOS

Design: [docs/design.md](docs/design.md)

## Run it on CasaOS

1. Copy the repo to the server and create the config files:

   ```bash
   git clone https://github.com/navidkh/Fanoos.git && cd Fanoos
   cp .env.example .env                                  # set POSTGRES_PASSWORD and ANTHROPIC_API_KEY
   cp config/watchlist.example.yaml config/watchlist.yaml   # your assets
   ```

2. Start it:

   ```bash
   docker compose up -d --build
   ```

   The app listens on `127.0.0.1:8088` on the server only.

3. Publish it to your tailnet with HTTPS. A PWA needs HTTPS to install and work offline, and
   `tailscale serve` gives you a `*.ts.net` certificate while keeping it private:

   ```bash
   sudo tailscale serve --bg --https=443 http://127.0.0.1:8088
   ```

   Open `https://<server-name>.<your-tailnet>.ts.net` on your phone, then **Share → Add to Home Screen**
   (iPhone/iPad) or **Install app** (Chrome/Edge on Windows).

4. In the app, go to **Status** and choose **Run now** on *Fetch news and prices*, then *Write 1-week views*.
   After that the worker runs on its own schedule (see `config/watchlist.yaml`).

Also set a monthly spend limit in the Claude Console as a second safety net. Fanoos stops calling
Claude when it reaches `MONTHLY_BUDGET_USD` and switches to economy mode at 80%.

Try it without any keys: set `DEMO_MODE=true` in `.env` and every screen shows clearly labelled sample data.

## Data sources

| Data | Source | Key |
| --- | --- | --- |
| Stock prices | Yahoo Finance chart endpoint (unofficial) | none |
| Crypto prices | CoinGecko | optional demo key |
| News | Google News RSS search per asset, extra RSS feeds | none |
| US company news, stock fundamentals | Finnhub | `FINNHUB_API_KEY` (free tier) |
| Crypto TVL | DefiLlama | none |
| US release dates (CPI, jobs, GDP, retail sales) | FRED | `FRED_API_KEY` (free) |
| Central bank meetings | `events:` in `config/watchlist.yaml` | none |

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
