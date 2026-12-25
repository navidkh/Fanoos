"""FastAPI app: JSON API under /api and the PWA from web/dist."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from fanoos import __version__
from fanoos.api import demo, queries
from fanoos.config import Settings, get_settings
from fanoos.db import init_db
from fanoos.db.models import Asset, Holding, JobRun, Suggestion
from fanoos.db.session import get_sessionmaker
from fanoos.jobs import ASSET_JOB, JOB_NAMES
from fanoos.pipeline.facts import open_holding
from fanoos.pipeline.watchlist import AssetHeld, add_asset, remove_asset
from fanoos.report.notify import TelegramError, send_telegram
from fanoos.sources.http import make_client
from fanoos.sources.search import Found, search_all
from fanoos.sport import queries as sport_q

Horizon = Literal["week", "month"]


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    scheduler = None
    if not settings.demo_mode:
        init_db()
        from fanoos.db import session_scope
        from fanoos.pipeline.triage import repair_failed_triage

        with session_scope() as s:
            repair_failed_triage(s)
        if settings.run_worker:
            from fanoos.jobs import reset_interrupted

            reset_interrupted()
        if settings.run_worker:
            from fanoos.jobs import start_background

            scheduler = start_background()
    yield
    if scheduler is not None:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Fanoos", version=__version__, lifespan=lifespan, docs_url="/api/docs",
              openapi_url="/api/openapi.json")


def db() -> Iterator[Session]:
    s = get_sessionmaker()()
    try:
        yield s
    finally:
        s.close()


def settings_dep() -> Settings:
    return get_settings()


@app.get("/api/health")
def health(settings: Settings = Depends(settings_dep)) -> dict:
    return {"ok": True, "version": __version__, "demo": settings.demo_mode}


@app.get("/api/today")
def get_today(horizon: Horizon = "month", settings: Settings = Depends(settings_dep),
              s: Session = Depends(db)) -> dict:
    return demo.today(horizon) if settings.demo_mode else queries.today(s, settings, horizon)


@app.get("/api/assets/{symbol}")
def get_asset(symbol: str, horizon: Horizon = "month", settings: Settings = Depends(settings_dep),
              s: Session = Depends(db)) -> dict:
    data = demo.asset_detail(symbol, horizon) if settings.demo_mode else queries.asset_detail(s, symbol, horizon)
    if data is None:
        raise HTTPException(404, "Unknown asset")
    return data


@app.get("/api/record")
def get_record(settings: Settings = Depends(settings_dep), s: Session = Depends(db)) -> dict:
    return demo.record() if settings.demo_mode else queries.record(s)


@app.get("/api/status")
def get_status(settings: Settings = Depends(settings_dep), s: Session = Depends(db)) -> dict:
    return demo.status() if settings.demo_mode else queries.status(s, settings)


@app.post("/api/jobs/{name}", status_code=202)
def request_job(name: str, settings: Settings = Depends(settings_dep), s: Session = Depends(db)) -> dict:
    if name not in JOB_NAMES:
        raise HTTPException(404, "Unknown job")
    if settings.demo_mode:
        return {"queued": False, "demo": True}
    pending = s.scalar(select(JobRun.id).where(JobRun.name == name, JobRun.status.in_(("requested", "running"))))
    if pending:
        return {"queued": False, "id": pending, "reason": "already queued"}
    run_id = _queue(s, name)
    s.commit()
    return {"queued": True, "id": run_id}


# ---- watchlist, holdings, ideas ----------------------------------------------------------------------


class NewAsset(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=128)
    asset_class: Literal["stock", "crypto"]
    ticker: str | None = Field(None, max_length=32)
    coingecko_id: str | None = Field(None, max_length=64)
    exchange: str | None = Field(None, max_length=32)


class HoldingIn(BaseModel):
    buy_price: float | None = Field(None, gt=0)
    buy_date: date | None = None
    quantity: float | None = Field(None, gt=0)
    note: str | None = Field(None, max_length=500)


def _no_demo(settings: Settings) -> None:
    if settings.demo_mode:
        raise HTTPException(409, "Not available in demo mode")


def _queue(s: Session, name: str) -> int:
    pending = s.scalar(select(JobRun.id).where(JobRun.name == name, JobRun.status.in_(("requested", "running"))))
    if pending:
        return pending
    run = JobRun(name=name, status="requested")
    s.add(run)
    s.flush()
    return run.id


@app.get("/api/search")
def search_assets(q: str = Query(min_length=1, max_length=60), settings: Settings = Depends(settings_dep),
                  s: Session = Depends(db)) -> dict:
    if settings.demo_mode:
        return demo.search(q)
    with make_client() as client:
        found, errors = search_all(client, q, settings.coingecko_api_key)
    watched = {a.symbol for a in s.scalars(select(Asset).where(Asset.active.is_(True), Asset.is_benchmark.is_(False)))}
    return {"demo": False, "errors": errors,
            "results": [{**f.as_dict(), "watched": f.symbol in watched} for f in found]}


@app.post("/api/assets", status_code=201)
def add_watched(body: NewAsset, settings: Settings = Depends(settings_dep), s: Session = Depends(db)) -> dict:
    _no_demo(settings)
    if not (body.ticker or body.coingecko_id):
        raise HTTPException(422, "A stock needs a ticker and a coin needs a CoinGecko id")
    row = add_asset(s, Found(body.symbol, body.name, body.asset_class, body.ticker, body.coingecko_id, body.exchange))
    _queue(s, f"{ASSET_JOB}{row.symbol}")
    s.commit()
    return {"symbol": row.symbol}


@app.delete("/api/assets/{symbol}")
def remove_watched(symbol: str, settings: Settings = Depends(settings_dep), s: Session = Depends(db)) -> dict:
    _no_demo(settings)
    try:
        ok = remove_asset(s, symbol)
    except AssetHeld as exc:
        raise HTTPException(409, "You own this asset. Mark it as sold first.") from exc
    if not ok:
        raise HTTPException(404, "Unknown asset")
    s.commit()
    return {"removed": symbol}


@app.post("/api/assets/{symbol}/refresh", status_code=202)
def refresh_asset(symbol: str, settings: Settings = Depends(settings_dep), s: Session = Depends(db)) -> dict:
    _no_demo(settings)
    if s.scalar(select(Asset.id).where(Asset.symbol == symbol, Asset.active.is_(True))) is None:
        raise HTTPException(404, "Unknown asset")
    run_id = _queue(s, f"{ASSET_JOB}{symbol}")
    s.commit()
    return {"queued": True, "id": run_id}


@app.put("/api/assets/{symbol}/holding")
def set_holding(symbol: str, body: HoldingIn, settings: Settings = Depends(settings_dep),
                s: Session = Depends(db)) -> dict:
    """Mark an asset as owned, or update the open holding."""
    _no_demo(settings)
    asset = s.scalar(select(Asset).where(Asset.symbol == symbol, Asset.active.is_(True)))
    if asset is None:
        raise HTTPException(404, "Unknown asset")
    h = open_holding(s, asset.id) or Holding(asset_id=asset.id)
    h.buy_price, h.buy_date, h.quantity, h.note = body.buy_price, body.buy_date, body.quantity, body.note
    s.add(h)
    s.commit()
    return {"id": h.id}


@app.post("/api/assets/{symbol}/holding/close")
def close_holding(symbol: str, settings: Settings = Depends(settings_dep), s: Session = Depends(db)) -> dict:
    """Mark the holding as sold. The asset stays on the watchlist."""
    _no_demo(settings)
    asset = s.scalar(select(Asset).where(Asset.symbol == symbol))
    h = open_holding(s, asset.id) if asset else None
    if h is None:
        raise HTTPException(404, "You don't own this asset")
    h.closed_at = datetime.now(UTC)
    s.commit()
    return {"closed": h.id}


@app.get("/api/ideas")
def get_ideas(horizon: Horizon = "month", settings: Settings = Depends(settings_dep),
              s: Session = Depends(db)) -> dict:
    return demo.ideas(horizon) if settings.demo_mode else queries.ideas(s, horizon)


@app.post("/api/suggestions/{sid}/{action}")
def act_on_suggestion(sid: int, action: Literal["add", "dismiss"], settings: Settings = Depends(settings_dep),
                      s: Session = Depends(db)) -> dict:
    _no_demo(settings)
    sug = s.get(Suggestion, sid)
    if sug is None:
        raise HTTPException(404, "Unknown suggestion")
    if action == "dismiss":
        sug.status = "dismissed"
        s.commit()
        return {"dismissed": sid}
    row = add_asset(s, Found(sug.symbol, sug.name, sug.asset_class, sug.ticker, sug.coingecko_id, sug.exchange),
                    origin="discovered")
    sug.status = "added"
    _queue(s, f"{ASSET_JOB}{row.symbol}")
    s.commit()
    return {"symbol": row.symbol}


@app.get("/api/sport")
def get_sport(settings: Settings = Depends(settings_dep), s: Session = Depends(db)) -> dict:
    return sport_q.demo_overview() if settings.demo_mode else sport_q.overview(s, settings)


@app.get("/api/sport/matches/{match_id}")
def get_sport_match(match_id: int, settings: Settings = Depends(settings_dep), s: Session = Depends(db)) -> dict:
    data = sport_q.demo_match() if settings.demo_mode else sport_q.match_detail(s, match_id)
    if data is None:
        raise HTTPException(404, "Unknown match")
    return data


@app.post("/api/telegram/test")
def telegram_test(settings: Settings = Depends(settings_dep)) -> dict:
    """Send a test message and report Telegram's own answer, so setup problems are visible."""
    _no_demo(settings)
    if not settings.telegram_bot_token:
        raise HTTPException(400, "TELEGRAM_BOT_TOKEN is empty. Add it in the Fanoos settings in CasaOS.")
    if not settings.telegram_chat_id:
        raise HTTPException(400, "TELEGRAM_CHAT_ID is empty. Send /start to your bot; it replies with the number.")
    try:
        send_telegram(settings, "<b>Fanoos test message.</b>\nAlerts and views will arrive in this chat.")
    except TelegramError as exc:
        hint = ""
        if "chat not found" in str(exc).lower():
            hint = (" The chat ID is wrong, or you haven't messaged the bot yet. Send /start to your bot;"
                    " it replies with the right number.")
        elif "unauthorized" in str(exc).lower():
            hint = " The bot token is wrong. Copy it again from @BotFather."
        raise HTTPException(400, f"Telegram says: {exc}.{hint}") from exc
    except Exception as exc:
        raise HTTPException(502, f"Couldn't reach Telegram: {exc.__class__.__name__}") from exc
    return {"sent": True}


# ---- PWA --------------------------------------------------------------------------------------------

DIST = Path(get_settings().web_dist)
NO_CACHE = {"Cache-Control": "no-cache"}

if (DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    candidate = (DIST / path).resolve()
    if path and candidate.is_file() and DIST.resolve() in candidate.parents:
        headers = NO_CACHE if candidate.name in ("sw.js", "manifest.webmanifest", "registerSW.js") else None
        return FileResponse(candidate, headers=headers)
    index = DIST / "index.html"
    if index.is_file():
        return FileResponse(index, headers=NO_CACHE)
    return JSONResponse({"detail": "Front end not built. Run `npm run build` in web/."}, status_code=404)
