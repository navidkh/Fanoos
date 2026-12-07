"""Claude API list prices in USD per million tokens.

Source: https://platform.claude.com/docs/en/about-claude/pricing (checked 2026-12-07).
Update here if prices change; costs in the app are estimates from these numbers.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    cache_read_multiplier: float = 0.1
    cache_write_multiplier: float = 1.25  # 5-minute cache writes
    # Haiku 5.5 is priced by prompt length: above this many prompt tokens the long prices apply.
    long_threshold: int | None = None
    long_input: float | None = None
    long_output: float | None = None


PRICES: dict[str, Price] = {
    "claude-haiku-5-5": Price(0.10, 0.50, long_threshold=100_000, long_input=0.50, long_output=2.50),
    "claude-sonnet-5-5": Price(2.0, 10.0, cache_read_multiplier=0.05),
    "claude-opus-5-5": Price(4.0, 20.0, cache_read_multiplier=0.05),
}
FALLBACK = PRICES["claude-sonnet-5-5"]
BATCH_DISCOUNT = 0.5


def price_for(model: str) -> Price:
    for key, price in PRICES.items():
        if model.startswith(key):
            return price
    return FALLBACK


def cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    batch: bool = False,
) -> float:
    p = price_for(model)
    prompt_tokens = input_tokens + cache_read_tokens + cache_write_tokens
    in_rate, out_rate = p.input, p.output
    if p.long_threshold and prompt_tokens > p.long_threshold:
        in_rate, out_rate = p.long_input or in_rate, p.long_output or out_rate
    cost = (
        input_tokens * in_rate
        + cache_read_tokens * in_rate * p.cache_read_multiplier
        + cache_write_tokens * in_rate * p.cache_write_multiplier
        + output_tokens * out_rate
    ) / 1_000_000
    return cost * (BATCH_DISCOUNT if batch else 1.0)


def estimate_tokens(text: str) -> int:
    """Conservative token estimate without an API call (about 3 characters per token)."""
    return len(text) // 3 + 1
