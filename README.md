# Fanoos

Personal decision-support tool: reads news, fundamentals and macro data for a watchlist of stocks and
crypto, and produces sourced weekly and monthly views per asset. It never places trades.

Not financial advice. For personal use only.

- Technical design: [docs/design.md](docs/design.md)
- Card output schema: [schemas/card.schema.json](schemas/card.schema.json)

## Run (once code exists)

```bash
cp .env.example .env              # fill in keys
cp config/watchlist.example.yaml config/watchlist.yaml
docker compose up -d --build
```

The dashboard is served on `${TAILSCALE_IP}:8088`, reachable only over Tailscale.
