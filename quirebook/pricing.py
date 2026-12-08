"""Cost estimate from usage records, using the official Anthropic price lists (direct API).

Prices in $ per million tokens, updated as of November 2026. Each request is made up of:
  uncached input            base price
  5 min cache write         1.25 × base
  1 hour cache write        2 × base
  cache read                the model's "read" price (0.1 × base, less on recent models)
  output                    output price
Fast mode (usage.speed == "fast") costs double.

Used for sessions that are still open: Claude Code records the real cost (cost-state) only
when the session closes. It is an estimate: it knows nothing about discounts or other providers' price lists.
"""
from __future__ import annotations

PRICES: dict[str, dict[str, float]] = {
    # model:                input  output  cache read
    "claude-fable-5-2":   {"in": 8.0,  "out": 40.0, "read": 0.20},
    "claude-mythos-5-2":  {"in": 8.0,  "out": 40.0, "read": 0.20},
    "claude-fable-5-1":   {"in": 10.0, "out": 50.0, "read": 0.25},
    "claude-mythos-5-1":  {"in": 10.0, "out": 50.0, "read": 0.25},
    "claude-fable-5":     {"in": 10.0, "out": 50.0, "read": 1.00},
    "claude-opus-5-5":    {"in": 4.0,  "out": 20.0, "read": 0.20},
    "claude-opus-5":      {"in": 5.0,  "out": 25.0, "read": 0.50},
    "claude-opus-4-8":    {"in": 5.0,  "out": 25.0, "read": 0.50},
    "claude-opus-4-7":    {"in": 5.0,  "out": 25.0, "read": 0.50},
    "claude-opus-4-6":    {"in": 5.0,  "out": 25.0, "read": 0.50},
    "claude-sonnet-5-5":  {"in": 2.0,  "out": 10.0, "read": 0.10},
    "claude-sonnet-5":    {"in": 2.0,  "out": 10.0, "read": 0.20},
    "claude-sonnet-4-6":  {"in": 3.0,  "out": 15.0, "read": 0.30},
    "claude-haiku-5-5":   {"in": 0.10, "out": 0.50, "read": 0.01},
    "claude-haiku-4-5":   {"in": 1.0,  "out": 5.0,  "read": 0.10},
}
# Haiku 5.5 costs 5 times as much beyond 100k prompt tokens
HAIKU_55_LONG = {"in": 0.50, "out": 2.50, "read": 0.05}

CONTEXT_WINDOW = {"claude-haiku-4-5": 200_000}        # other current models: 1M
DEFAULT_WINDOW = 1_000_000


def _base(model: str | None) -> str | None:
    if not model:
        return None
    for name in PRICES:                                # also accepts suffixes (e.g. -fast, [1m])
        if model.startswith(name):
            return name
    return None


def known(model: str | None) -> bool:
    return _base(model) is not None


def context_window(model: str | None) -> int:
    return CONTEXT_WINDOW.get(_base(model) or "", DEFAULT_WINDOW)


def cost(model: str | None, usage: dict) -> float | None:
    """Cost in $ of a response, from its usage block. None if the model is unknown."""
    name = _base(model)
    if not name or not usage:
        return None
    p = PRICES[name]
    num = lambda x: x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0   # noqa: E731
    inp = num(usage.get("input_tokens"))
    read = num(usage.get("cache_read_input_tokens"))
    write = num(usage.get("cache_creation_input_tokens"))
    out = num(usage.get("output_tokens"))
    cc = usage.get("cache_creation") if isinstance(usage.get("cache_creation"), dict) else {}
    w1h = num(cc.get("ephemeral_1h_input_tokens"))
    w5m = cc.get("ephemeral_5m_input_tokens")
    w5m = (write - w1h) if w5m is None else num(w5m)
    if name == "claude-haiku-5-5" and inp + read + write > 100_000:
        p = HAIKU_55_LONG
    usd = (inp * p["in"] + w5m * p["in"] * 1.25 + w1h * p["in"] * 2 + read * p["read"] + out * p["out"]) / 1e6
    if usage.get("speed") == "fast":
        usd *= 2
    return usd