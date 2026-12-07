"""Macro calendar: FRED release dates for key US data (optional key) plus events listed in the config."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import httpx

# FRED release ids for the releases that move markets most.
FRED_RELEASES = {
    10: "US consumer prices (CPI)",
    50: "US jobs report",
    53: "US GDP",
    9: "US retail sales",
}


@dataclass(frozen=True)
class Event:
    date: date
    name: str
    region: str
    importance: int
    source: str


def fred_upcoming(client: httpx.Client, api_key: str, days: int = 45) -> list[Event]:
    today = date.today()
    events: list[Event] = []
    for release_id, name in FRED_RELEASES.items():
        resp = client.get(
            "https://api.stlouisfed.org/fred/release/dates",
            params={"release_id": release_id, "api_key": api_key, "file_type": "json",
                    "realtime_start": str(today), "realtime_end": str(today + timedelta(days=days)),
                    "include_release_dates_with_no_data": "true", "sort_order": "asc"},
        )
        resp.raise_for_status()
        for row in resp.json().get("release_dates", []):
            d = date.fromisoformat(row["date"])
            if today <= d <= today + timedelta(days=days):
                events.append(Event(d, name, "US", 3 if release_id in (10, 50) else 2, "fred"))
    return events
