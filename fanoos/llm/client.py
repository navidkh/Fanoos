"""Every Claude API call goes through here: budget guard, usage logging, JSON parsing."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import resources
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from fanoos.config import Settings
from fanoos.db.models import LlmCall
from fanoos.llm.pricing import cost_usd, estimate_tokens

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class BudgetExceeded(RuntimeError):
    pass


def load_prompt(name: str) -> str:
    return resources.files("fanoos.llm.prompts").joinpath(f"{name}.md").read_text(encoding="utf-8")


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


@dataclass
class BudgetStatus:
    spent_usd: float
    cap_usd: float
    ratio: float
    mode: str  # normal | economy | blocked

    def as_dict(self) -> dict[str, Any]:
        return {
            "spent_usd": round(self.spent_usd, 4),
            "cap_usd": self.cap_usd,
            "ratio": round(self.ratio, 4),
            "mode": self.mode,
        }


def budget_status(session: Session, settings: Settings) -> BudgetStatus:
    spent = session.scalar(
        select(func.coalesce(func.sum(LlmCall.cost_usd), 0.0)).where(LlmCall.ts >= month_start())
    )
    spent = float(spent or 0.0)
    cap = settings.monthly_budget_usd
    ratio = spent / cap if cap > 0 else 1.0
    mode = "blocked" if ratio >= 1 else "economy" if ratio >= settings.budget_warn_ratio else "normal"
    return BudgetStatus(spent, cap, ratio, mode)


def extract_json(text: str) -> Any:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("\n") + 1 :] if "\n" in text else text
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in reply")
    return json.loads(text[start : end + 1])


def _usage_tokens(usage: Any) -> tuple[int, int, int, int]:
    return (
        int(getattr(usage, "input_tokens", 0) or 0),
        int(getattr(usage, "output_tokens", 0) or 0),
        int(getattr(usage, "cache_read_input_tokens", 0) or 0),
        int(getattr(usage, "cache_creation_input_tokens", 0) or 0),
    )


def _text_of(message: Any) -> str:
    return "".join(getattr(b, "text", "") for b in message.content if getattr(b, "type", "") == "text")


class LLMClient:
    def __init__(self, session: Session, settings: Settings, anthropic_client: Any | None = None):
        self.session = session
        self.settings = settings
        if anthropic_client is None:
            import anthropic

            anthropic_client = anthropic.Anthropic(api_key=settings.anthropic_api_key or None)
        self.api = anthropic_client

    # ---- budget -------------------------------------------------------------------------------------

    def status(self) -> BudgetStatus:
        return budget_status(self.session, self.settings)

    def _check(self, stage: str, model: str, estimate: float) -> None:
        st = self.status()
        if st.spent_usd + estimate > st.cap_usd:
            self._log(stage, model, False, (0, 0, 0, 0), 0.0, "budget_blocked")
            raise BudgetExceeded(
                f"{stage}: estimated ${estimate:.4f} would exceed the monthly cap "
                f"(${st.spent_usd:.2f} of ${st.cap_usd:.2f} spent)"
            )

    def _log(self, stage: str, model: str, batch: bool, tokens: tuple[int, int, int, int], cost: float,
             status: str) -> None:
        inp, out, cread, cwrite = tokens
        self.session.add(
            LlmCall(stage=stage, model=model, batch=batch, input_tokens=inp, output_tokens=out,
                    cache_read_tokens=cread, cache_write_tokens=cwrite, cost_usd=cost, status=status)
        )
        self.session.commit()  # spend must persist even if a later step fails

    def _system(self, system: str) -> list[dict[str, Any]]:
        return [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]

    # ---- single call --------------------------------------------------------------------------------

    def json_call(self, *, stage: str, model: str, system: str, user: str, schema: type[T],
                  max_tokens: int) -> T | None:
        estimate = cost_usd(model, estimate_tokens(system + user), max_tokens)
        messages: list[dict[str, Any]] = [{"role": "user", "content": user}]
        for attempt in range(2):
            self._check(stage, model, estimate)
            try:
                msg = self.api.messages.create(model=model, max_tokens=max_tokens,
                                               system=self._system(system), messages=messages)
            except Exception as exc:  # network / API errors
                log.warning("%s call failed: %s", stage, exc)
                self._log(stage, model, False, (0, 0, 0, 0), 0.0, "error")
                return None
            tokens = _usage_tokens(msg.usage)
            text = _text_of(msg)
            try:
                parsed = schema.model_validate(extract_json(text))
            except (ValueError, ValidationError) as exc:
                status = "truncated" if getattr(msg, "stop_reason", "") == "max_tokens" else "invalid_output"
                self._log(stage, model, False, tokens, cost_usd(model, *tokens), status)
                log.info("%s invalid output (attempt %d): %s", stage, attempt + 1, exc)
                messages = messages + [
                    {"role": "assistant", "content": text or "{}"},
                    {"role": "user", "content": f"That was not valid. Error: {str(exc)[:400]}. "
                                                "Reply again with JSON only, in the required shape."},
                ]
                continue
            self._log(stage, model, False, tokens, cost_usd(model, *tokens), "ok")
            return parsed
        return None

    # ---- batch (50% cheaper, results within hours) --------------------------------------------------

    def json_batch(self, *, stage: str, model: str, system: str, items: list[tuple[str, str, int]],
                   schema: type[T]) -> dict[str, T | None]:
        """items: (custom_id, user_text, max_tokens). Returns custom_id -> parsed result or None."""
        if not items:
            return {}
        estimate = sum(cost_usd(model, estimate_tokens(system + u), mt, batch=True) for _, u, mt in items)
        self._check(stage, model, estimate)
        requests = [
            {"custom_id": cid,
             "params": {"model": model, "max_tokens": mt, "system": self._system(system),
                        "messages": [{"role": "user", "content": u}]}}
            for cid, u, mt in items
        ]
        batch = self.api.messages.batches.create(requests=requests)
        deadline = time.monotonic() + self.settings.batch_max_wait_seconds
        while batch.processing_status != "ended":
            if time.monotonic() > deadline:
                log.warning("%s batch %s not done in time, cancelling", stage, batch.id)
                self.api.messages.batches.cancel(batch.id)
                break
            time.sleep(self.settings.batch_poll_seconds)
            batch = self.api.messages.batches.retrieve(batch.id)

        out: dict[str, T | None] = {cid: None for cid, _, _ in items}
        for entry in self.api.messages.batches.results(batch.id):
            result = entry.result
            if getattr(result, "type", "") != "succeeded":
                self._log(stage, model, True, (0, 0, 0, 0), 0.0, "error")
                continue
            msg = result.message
            tokens = _usage_tokens(msg.usage)
            cost = cost_usd(model, *tokens, batch=True)
            try:
                out[entry.custom_id] = schema.model_validate(extract_json(_text_of(msg)))
                self._log(stage, model, True, tokens, cost, "ok")
            except (ValueError, ValidationError):
                status = "truncated" if getattr(msg, "stop_reason", "") == "max_tokens" else "invalid_output"
                log.warning("%s: unusable reply in batch (%s)", stage, status)
                self._log(stage, model, True, tokens, cost, status)
        return out

    def run(self, *, stage: str, model: str, system: str, items: list[tuple[str, str, int]],
            schema: type[T]) -> dict[str, T | None]:
        """Batch API when enabled, otherwise one call per item."""
        if self.settings.use_batch_api and len(items) > 1:
            return self.json_batch(stage=stage, model=model, system=system, items=items, schema=schema)
        results: dict[str, T | None] = {}
        for cid, user, mt in items:
            results[cid] = self.json_call(stage=stage, model=model, system=system, user=user,
                                          schema=schema, max_tokens=mt)
        return results
