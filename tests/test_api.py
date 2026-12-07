import json

import httpx
import pytest
from conftest import FakeAnthropic
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from test_pipeline import responder, transport

from fanoos.api import main
from fanoos.llm.client import LLMClient
from fanoos.pipeline.ingest import run_ingest
from fanoos.pipeline.triage import run_triage
from fanoos.pipeline.views import run_views


@pytest.fixture
def client_for(engine, settings):
    def make(demo: bool) -> TestClient:
        settings.demo_mode = demo
        main.app.dependency_overrides[main.settings_dep] = lambda: settings
        maker = sessionmaker(bind=engine, expire_on_commit=False)

        def db():
            s = maker()
            try:
                yield s
            finally:
                s.close()

        main.app.dependency_overrides[main.db] = db
        return TestClient(main.app)

    yield make
    main.app.dependency_overrides.clear()


@pytest.mark.parametrize("path", ["/api/today?horizon=week", "/api/today", "/api/assets/ASML", "/api/record",
                                  "/api/status"])
def test_demo_endpoints(client_for, path):
    r = client_for(True).get(path)
    assert r.status_code == 200 and r.json()["demo"] is True


def test_real_endpoints(client_for, session, settings, watchlist, monkeypatch):
    monkeypatch.setattr("fanoos.api.queries.load_watchlist", lambda: watchlist)
    with httpx.Client(transport=transport()) as c:
        run_ingest(session, settings, watchlist, c)
    llm = LLMClient(session, settings, FakeAnthropic(responder))
    run_triage(session, settings, watchlist, llm)
    run_views(session, settings, "month", llm)

    api = client_for(False)
    today = api.get("/api/today?horizon=month").json()
    assert today["demo"] is False
    asml = next(a for a in today["assets"] if a["symbol"] == "ASML")
    assert asml["lean"] == "positive" and len(asml["spark"]) == 30

    detail = api.get("/api/assets/ASML").json()
    assert detail["card"]["facts"] and detail["card"]["facts"][0]["source"]["label"]
    assert detail["news"] and detail["prices"]
    assert api.get("/api/assets/NOPE").status_code == 404

    st = api.get("/api/status").json()
    assert st["counts"]["cards"] == 2 and st["budget"]["spent_usd"] > 0
    json.dumps(api.get("/api/record").json())

    r = api.post("/api/jobs/ingest")
    assert r.status_code == 202 and r.json()["queued"] is True
    assert api.post("/api/jobs/ingest").json()["queued"] is False
    assert api.post("/api/jobs/nope").status_code == 404
