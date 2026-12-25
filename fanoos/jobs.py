"""Worker: scheduled jobs plus manual run requests made from the app.

Run the scheduler:   python -m fanoos.jobs   (or RUN_WORKER=true inside the API process)
Run one job now:     python -m fanoos.jobs run ingest|triage|week|month|discover|scoring|asset:SYM
"""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.schedulers.base import BaseScheduler
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import func, select

from fanoos.config import get_settings, load_watchlist
from fanoos.db import init_db, session_scope
from fanoos.db.models import Card, JobRun
from fanoos.llm.client import BudgetExceeded, LLMClient
from fanoos.pipeline.alerts import run_alerts
from fanoos.pipeline.discover import run_discover
from fanoos.pipeline.ingest import run_ingest
from fanoos.pipeline.scoring import run_scoring
from fanoos.pipeline.triage import run_triage
from fanoos.pipeline.views import run_fill, run_views
from fanoos.report.notify import notify
from fanoos.sources.http import make_client
from fanoos.sport.run import run_sport, run_sport_close

log = logging.getLogger("fanoos.jobs")
JOB_NAMES = ("ingest", "triage", "week", "month", "fill", "discover", "scoring", "sport")
ASSET_JOB = "asset:"  # asset:SYM = fetch, tag and write both views for one newly added asset
_lock = threading.Lock()  # one job at a time keeps DB and API usage simple


def _job(name: str) -> dict:
    settings = get_settings()
    wl = load_watchlist()
    with session_scope() as s:
        if name == "ingest":
            with make_client() as client:
                return run_ingest(s, settings, wl, client)
        if name == "scoring":
            return run_scoring(s)
        if name == "sport_close":
            with make_client() as client:
                return run_sport_close(s, settings, client)
        if name == "sport":
            llm = LLMClient(s, settings) if settings.anthropic_api_key else None
            with make_client() as client:
                return run_sport(s, settings, llm, client)
        if not settings.anthropic_api_key:
            return {"skipped": "ANTHROPIC_API_KEY not set"}
        llm = LLMClient(s, settings)
        if name == "triage":
            result = run_triage(s, settings, wl, llm)
            result["alerts"] = run_alerts(s, settings, llm)
            return result
        if name in ("week", "month"):
            before = s.scalar(select(func.coalesce(func.max(Card.id), 0))) or 0
            # Fresh news first, so the view sees it.
            with make_client() as client:
                run_ingest(s, settings, wl, client)
                run_triage(s, settings, wl, llm)
                run_alerts(s, settings, llm)
                result = run_views(s, settings, name, llm, client=client)
            result.pop("card_ids", None)
            result["notify"] = notify(s, settings, name, since_id=before)
            return result
        if name == "fill":
            with make_client() as client:
                return run_fill(s, settings, llm, client)
        if name == "discover":
            with make_client() as client:
                return run_discover(s, settings, wl, llm, client)
        if name.startswith(ASSET_JOB):
            symbol = name[len(ASSET_JOB):]
            with make_client() as client:
                run_ingest(s, settings, wl, client, only=[symbol])
                run_triage(s, settings, wl, llm)
                week = run_views(s, settings, "week", llm, only=[symbol], client=client)
                month = run_views(s, settings, "month", llm, only=[symbol], client=client)
            return {"symbol": symbol, "views": week["cards"] + month["cards"]}
    raise ValueError(f"unknown job {name}")


def execute(name: str, run_id: int | None = None, quiet: bool = False) -> None:
    """Run a job and record it in job_runs (quiet jobs, which run often, are only logged when they fail)."""
    if quiet:
        with _lock:
            try:
                _job(name)
            except Exception:
                log.exception("job %s failed", name)
        return
    with _lock:
        with session_scope() as s:
            run = s.get(JobRun, run_id) if run_id else None
            if run is None:
                run = JobRun(name=name, status="running")
                s.add(run)
            run.status, run.started_at = "running", datetime.now(UTC)
            s.flush()
            run_id = run.id
        status, message = "ok", ""
        try:
            result = _job(name)
            message = str(result)[:2000]
            if isinstance(result, dict) and "skipped" in result:
                status = "skipped"
        except BudgetExceeded as exc:
            status, message = "skipped", str(exc)
        except Exception as exc:
            log.exception("job %s failed", name)
            status, message = "error", f"{exc.__class__.__name__}: {exc}"[:2000]
        with session_scope() as s:
            run = s.get(JobRun, run_id)
            run.status, run.message, run.finished_at = status, message, datetime.now(UTC)
        log.info("job %s %s %s", name, status, message[:200])


def reset_interrupted() -> int:
    """A restart kills a running job. Mark it as stopped so the app doesn't show it as running forever."""
    with session_scope() as s:
        runs = list(s.scalars(select(JobRun).where(JobRun.status == "running")))
        for r in runs:
            r.status, r.finished_at = "error", datetime.now(UTC)
            r.message = "Stopped by an app restart. Choose Run now to start it again."
        return len(runs)


def poll_requests() -> None:
    """Pick up 'Run now' requests made in the app."""
    with session_scope() as s:
        stale = datetime.now(UTC) - timedelta(hours=6)
        reqs = list(s.scalars(select(JobRun).where(JobRun.status == "requested", JobRun.requested_at >= stale)
                              .order_by(JobRun.id)))
        ids = [(r.id, r.name) for r in reqs]
    for run_id, name in ids:
        execute(name, run_id)


def _add(scheduler: BaseScheduler, name: str, cron: str, tz: str, fn: Callable[[], None]) -> None:
    scheduler.add_job(fn, CronTrigger.from_crontab(cron, timezone=tz), id=name, max_instances=1,
                      coalesce=True, misfire_grace_time=3600)


def configure(scheduler: BaseScheduler) -> BaseScheduler:
    """Add every scheduled job, plus polling for 'Run now' requests from the app."""
    tz = get_settings().timezone
    sched = load_watchlist().schedule
    _add(scheduler, "ingest", sched.ingest_cron, tz, lambda: execute("ingest"))
    _add(scheduler, "triage", sched.triage_cron, tz, lambda: execute("triage"))
    _add(scheduler, "week", sched.weekly_cron, tz, lambda: execute("week"))
    _add(scheduler, "month", sched.monthly_cron, tz, lambda: execute("month"))
    _add(scheduler, "discover", sched.discover_cron, tz, lambda: execute("discover"))
    _add(scheduler, "fill", sched.fill_cron, tz, lambda: execute("fill"))
    if get_settings().api_football_key:
        _add(scheduler, "sport", sched.sport_cron, tz, lambda: execute("sport"))
        scheduler.add_job(lambda: execute("sport_close", quiet=True), "interval", minutes=30, id="sport_close",
                          max_instances=1, coalesce=True)
    # On start, write any views that are missing (e.g. no monthly views yet).
    scheduler.add_job(lambda: execute("fill"), "date", id="fill-on-start",
                      run_date=datetime.now(UTC) + timedelta(minutes=2))
    _add(scheduler, "scoring", sched.scoring_cron, tz, lambda: execute("scoring"))
    scheduler.add_job(poll_requests, "interval", seconds=30, id="requests", max_instances=1, coalesce=True)
    if get_settings().telegram_bot_token:
        from fanoos.report.telegram_bot import poll_once

        scheduler.add_job(lambda: poll_once(get_settings()), "interval", seconds=20, id="telegram",
                          max_instances=1, coalesce=True)
    return scheduler


def start_background() -> BackgroundScheduler:
    """Run the worker inside the API process (one-container setup, e.g. CasaOS)."""
    scheduler = configure(BackgroundScheduler(timezone=get_settings().timezone))
    scheduler.start()
    log.info("background worker started, timezone %s", get_settings().timezone)
    return scheduler


def main(argv: list[str]) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = get_settings()
    init_db()
    from fanoos.pipeline.triage import repair_failed_triage

    with session_scope() as s:
        repair_failed_triage(s)
    reset_interrupted()
    if len(argv) >= 2 and argv[0] == "run":
        if argv[1] not in JOB_NAMES and not argv[1].startswith(ASSET_JOB):
            sys.exit(f"unknown job; choose from {', '.join(JOB_NAMES)}")
        execute(argv[1])
        return
    scheduler = configure(BlockingScheduler(timezone=settings.timezone))
    log.info("worker started, timezone %s", settings.timezone)
    scheduler.start()


if __name__ == "__main__":
    main(sys.argv[1:])
