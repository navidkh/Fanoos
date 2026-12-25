from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from fanoos.config import get_settings
from fanoos.db.models import Base

log = logging.getLogger(__name__)


@lru_cache
def get_engine(url: str | None = None) -> Engine:
    url = url or get_settings().database_url
    if not url.startswith("sqlite"):
        return create_engine(url, pool_pre_ping=True)

    db_file = url.split("sqlite:///", 1)[-1]
    if db_file and db_file != ":memory:":
        Path(db_file).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _):  # the API and the scheduler share one file
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    return engine


def get_sessionmaker(engine: Engine | None = None) -> sessionmaker[Session]:
    return sessionmaker(bind=engine or get_engine(), expire_on_commit=False)


def migrate(engine: Engine) -> list[str]:
    """Add columns that newer versions introduced to tables that already exist. Only nullable/defaulted
    columns are ever added, which every database supports with a plain ALTER TABLE."""
    insp = inspect(engine)
    added = []
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                coltype = col.type.compile(dialect=engine.dialect)
                default = ""
                if col.default is not None and getattr(col.default, "is_scalar", False):
                    v = col.default.arg
                    default = f" DEFAULT {'TRUE' if v is True else 'FALSE' if v is False else repr(v)}"
                conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN {col.name} {coltype}{default}'))
                added.append(f"{table.name}.{col.name}")
    if added:
        log.info("database upgraded, added columns: %s", ", ".join(added))
    return added


def init_db(engine: Engine | None = None, attempts: int = 30, delay: float = 2.0) -> None:
    """Create tables. Retries for a while, because a database container may still be starting."""
    import fanoos.sport.models  # noqa: F401  (registers the sport tables)

    engine = engine or get_engine()
    for attempt in range(1, attempts + 1):
        try:
            Base.metadata.create_all(engine)
            migrate(engine)
            return
        except OperationalError as exc:
            if attempt == attempts:
                raise
            log.warning("database not reachable yet (attempt %d of %d): %s", attempt, attempts,
                        str(exc).splitlines()[0])
            time.sleep(delay)


@contextmanager
def session_scope(engine: Engine | None = None) -> Iterator[Session]:
    session = get_sessionmaker(engine)()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
