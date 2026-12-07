"""FastAPI app: JSON API under /api and the PWA from web/dist."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session

from fanoos import __version__
from fanoos.api import demo, queries
from fanoos.config import Settings, get_settings
from fanoos.db import init_db
from fanoos.db.models import JobRun
from fanoos.db.session import get_sessionmaker
from fanoos.jobs import JOB_NAMES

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
    run = JobRun(name=name, status="requested")
    s.add(run)
    s.commit()
    return {"queued": True, "id": run.id}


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
