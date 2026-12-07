import json

import pytest
from conftest import FakeAnthropic

from fanoos.db.models import LlmCall
from fanoos.llm.client import BudgetExceeded, LLMClient, budget_status, extract_json
from fanoos.llm.pricing import cost_usd
from fanoos.llm.schemas import TriageOut


def test_cost_haiku_short_and_long_prompt():
    assert cost_usd("claude-haiku-5-5", 100_000, 10_000) == pytest.approx(0.015)
    # over 100k prompt tokens the higher price applies to the whole request
    assert cost_usd("claude-haiku-5-5", 150_000, 0) == pytest.approx(0.075)
    assert cost_usd("claude-sonnet-5-5", 1_000_000, 100_000) == pytest.approx(3.0)
    assert cost_usd("claude-sonnet-5-5", 1_000_000, 100_000, batch=True) == pytest.approx(1.5)


def test_extract_json_handles_fences():
    assert extract_json('```json\n{"items": []}\n```') == {"items": []}
    assert extract_json('Here you go: {"a": 1} thanks') == {"a": 1}


def test_json_call_logs_usage(session, settings):
    fake = FakeAnthropic(lambda kw: json.dumps({"items": []}))
    llm = LLMClient(session, settings, fake)
    out = llm.json_call(stage="triage", model="claude-haiku-5-5", system="s", user="u", schema=TriageOut,
                        max_tokens=100)
    assert out == TriageOut(items=[])
    calls = session.query(LlmCall).all()
    assert len(calls) == 1 and calls[0].status == "ok" and calls[0].cost_usd > 0
    # system prompt is sent with cache control
    assert fake.calls[0]["system"][0]["cache_control"] == {"type": "ephemeral"}


def test_invalid_output_is_retried_once(session, settings):
    replies = iter(["not json", json.dumps({"items": []})])
    fake = FakeAnthropic(lambda kw: next(replies))
    llm = LLMClient(session, settings, fake)
    out = llm.json_call(stage="triage", model="claude-haiku-5-5", system="s", user="u", schema=TriageOut,
                        max_tokens=100)
    assert out is not None
    assert [c.status for c in session.query(LlmCall).order_by(LlmCall.id)] == ["invalid_output", "ok"]


def test_budget_blocks_call(session, settings):
    session.add(LlmCall(stage="week", model="claude-sonnet-5-5", cost_usd=14.999, status="ok"))
    session.commit()
    fake = FakeAnthropic(lambda kw: "{}")
    llm = LLMClient(session, settings, fake)
    with pytest.raises(BudgetExceeded):
        llm.json_call(stage="week", model="claude-sonnet-5-5", system="s" * 3000, user="u", schema=TriageOut,
                      max_tokens=2000)
    assert fake.calls == []
    assert session.query(LlmCall).filter_by(status="budget_blocked").count() == 1


def test_budget_modes(session, settings):
    assert budget_status(session, settings).mode == "normal"
    session.add(LlmCall(stage="week", model="m", cost_usd=12.5, status="ok"))
    session.commit()
    assert budget_status(session, settings).mode == "economy"


def test_batch_path(session, settings):
    settings.use_batch_api = True
    fake = FakeAnthropic(lambda kw: json.dumps({"items": []}))
    llm = LLMClient(session, settings, fake)
    out = llm.run(stage="triage", model="claude-haiku-5-5", system="s",
                  items=[("a", "u1", 100), ("b", "u2", 100)], schema=TriageOut)
    assert set(out) == {"a", "b"} and all(v is not None for v in out.values())
    assert all(c.batch for c in session.query(LlmCall))
