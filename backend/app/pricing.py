"""Versioned standard USD token prices, verified against official API pricing.
Cache writes replace ordinary input billing; reasoning is already in output.
"""
from decimal import Decimal

PRICING = {
    "version": "openai-standard-2026-11-02",
    "verified_at": "2026-11-02",
    "source": "https://developers.openai.com/api/docs/pricing",
    "basis": "Standard processing, USD per million tokens; default 30-minute cache writes",
    "long_context_threshold": 272_000,
}
# input, cached input, output. Long prompts: 2x input/cache, 1.5x output.
RATES = {
    "gpt-6-sol": ("2", "0.20", "10"),
    "gpt-6-luna": ("0.10", "0.01", "0.50"),
    "gpt-6-astra": ("10", "1", "50"),
    "gpt-6.1-sol": ("2", "0.10", "10"),
    "gpt-6.1-terra": ("1", "0.05", "5"),
}


def estimate(model, input_tokens, cached_tokens, cache_write_tokens, output_tokens):
    rates = RATES.get(model)
    if rates is None:
        return None, None
    if min(input_tokens, cached_tokens, cache_write_tokens, output_tokens) < 0 or cached_tokens + cache_write_tokens > input_tokens:
        return None, None
    uncached = input_tokens - cached_tokens - cache_write_tokens
    inp, cached, out = map(Decimal, rates)
    long = input_tokens > PRICING["long_context_threshold"]
    if long:
        inp, cached, out = inp * 2, cached * 2, out * Decimal("1.5")
    write = inp * Decimal("1.25")
    cost = (uncached * inp + cached_tokens * cached + cache_write_tokens * write + output_tokens * out) / 1_000_000
    snapshot = {**PRICING, "model": model, "context": "long" if long else "short",
        "input_per_million": str(inp), "cached_per_million": str(cached),
        "cache_write_per_million": str(write), "output_per_million": str(out)}
    return str(cost.quantize(Decimal("0.000000000001"))), snapshot
