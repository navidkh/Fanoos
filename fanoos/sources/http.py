from __future__ import annotations

import httpx

USER_AGENT = "Fanoos/0.1 (personal research tool)"


def make_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(20.0, connect=10.0),
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
        transport=transport,
    )
