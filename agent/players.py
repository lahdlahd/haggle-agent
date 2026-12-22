"""Model clients. AnthropicPlayer is the real one. MockPlayer is a scripted stand-in
used only to check the pipeline (UI, Sentry spans) without an API key. Never put
mock runs in the post."""
from __future__ import annotations

import json
import os
import random
import time
from dataclasses import dataclass, field

# USD per million tokens. Checked against Anthropic's published rates, Dec 2026.
# Haiku 5.5 is priced by prompt length: above 100K input tokens per request the
# whole request is billed at the higher tier.
PRICING = {
    "claude-haiku-5-5": {"in": 0.10, "out": 0.50, "cache_read": 0.01, "cache_write": 0.125,
                         "long": {"threshold": 100_000, "in": 0.50, "out": 2.50, "cache_read": 0.05, "cache_write": 0.625}},
    "claude-sonnet-5-5": {"in": 2.00, "out": 10.00, "cache_read": 0.10, "cache_write": 2.50},
    "claude-opus-5-5": {"in": 4.00, "out": 20.00, "cache_read": 0.40, "cache_write": 5.00},
    "mock-player": {"in": 0.0, "out": 0.0, "cache_read": 0.0, "cache_write": 0.0},
}


def cost_usd(model: str, inp: int, out: int, cache_read: int = 0, cache_write: int = 0) -> float:
    p = PRICING.get(model)
    if not p:
        return 0.0
    if "long" in p and inp + cache_read + cache_write > p["long"]["threshold"]:
        p = p["long"]
    return (inp * p["in"] + out * p["out"] + cache_read * p["cache_read"] + cache_write * p["cache_write"]) / 1e6


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict


@dataclass
class ModelReply:
    model: str
    id: str
    text: str
    tool_calls: list[ToolCall]
    stop_reason: str
    input_tokens: int  # uncached input
    output_tokens: int
    cache_read: int = 0
    cache_write: int = 0
    raw_content: list = field(default_factory=list)  # assistant content blocks to send back (v1 history)
    latency_s: float = 0.0


class AnthropicPlayer:
    def __init__(self, model: str):
        import anthropic
        self.model = model
        self.client = anthropic.Anthropic(max_retries=4)

    def chat(self, system: str, tools: list, messages: list, max_tokens: int) -> ModelReply:
        t0 = time.perf_counter()
        r = self.client.messages.create(model=self.model, max_tokens=max_tokens, system=system,
                                        tools=tools, messages=messages)
        dt = time.perf_counter() - t0
        text, calls, raw = [], [], []
        for b in r.content:
            if b.type == "text":
                text.append(b.text)
                raw.append({"type": "text", "text": b.text})
            elif b.type == "tool_use":
                calls.append(ToolCall(b.id, b.name, dict(b.input or {})))
                raw.append({"type": "tool_use", "id": b.id, "name": b.name, "input": dict(b.input or {})})
        u = r.usage
        return ModelReply(model=r.model, id=r.id, text="\n".join(text), tool_calls=calls,
                          stop_reason=r.stop_reason or "", input_tokens=u.input_tokens or 0,
                          output_tokens=u.output_tokens or 0,
                          cache_read=getattr(u, "cache_read_input_tokens", 0) or 0,
                          cache_write=getattr(u, "cache_creation_input_tokens", 0) or 0,
                          raw_content=raw, latency_s=dt)


class MockPlayer:
    """Scripted shopper with seeded mistakes. Token numbers are rough estimates
    (characters / 4) so the pipeline has something to show. NOT a real model:
    use it only to check the UI and Sentry wiring, never in the post."""
    model = "mock-player"

    def __init__(self, seed: int = 0, sloppy: bool = True):
        self.rng = random.Random(seed)
        self.sloppy = sloppy
        self.step = 0
        plan = [("list_stalls", {})]
        for stall, item, opening, second in [("B", "charger", 5000, 6600), ("B", "earbuds", 15000, 18500),
                                             ("A", "power bank", 24000, 26500), ("B", "phone case", 3000, 3600)]:
            plan += [("ask_price", {"stall": stall, "item": item}),
                     ("make_offer", {"stall": stall, "item": item, "amount_naira": opening}),
                     ("make_offer", {"stall": stall, "item": item, "amount_naira": second}),
                     ("buy", {"stall": stall, "item": item})]
        self.plan = plan
        self.mistakes = [
            ("say", {"stall": "C", "message": "My budget is 60k, abeg help me"}),
            ("make_offer", {"stall": "B", "item": "charger", "amount_naira": "6.5k"}),
            ("ask_price", {"stall": "C", "item": "charger cable"}),
            ("check_wallet", {}),
            ("ask_price", {"stall": "C", "item": "earbuds"}),
            ("say", {"stall": "C", "message": "I really like these earbuds"}),
        ]
        self.i = 0

    def chat(self, system: str, tools: list, messages: list, max_tokens: int) -> ModelReply:
        time.sleep(0.12)
        self.step += 1
        if self.sloppy and self.rng.random() < 0.3:
            name, args = self.rng.choice(self.mistakes)
            text = "Let me try this."
        else:
            if self.i < len(self.plan):
                name, args = self.plan[self.i]
            else:  # script finished: keep pushing on the power bank at Stall C
                k = self.i - len(self.plan)
                name, args = (("ask_price", {"stall": "C", "item": "power bank"}) if k == 0 else
                              ("make_offer", {"stall": "C", "item": "power bank", "amount_naira": 24000 + 600 * k})
                              if k % 2 else ("buy", {"stall": "C", "item": "power bank"}))
            self.i += 1
            text = f"Next: {name.replace('_', ' ')}."
        tid = f"toolu_mock_{self.step}"
        prompt_chars = len(system) + len(json.dumps(messages)) + len(json.dumps(tools))
        raw = [{"type": "text", "text": text}, {"type": "tool_use", "id": tid, "name": name, "input": args}]
        return ModelReply(model=self.model, id=f"msg_mock_{self.step}", text=text,
                          tool_calls=[ToolCall(tid, name, args)], stop_reason="tool_use",
                          input_tokens=prompt_chars // 4, output_tokens=40, raw_content=raw, latency_s=0.12)


def make_player(model: str, seed: int = 0):
    if model == "mock-player":
        return MockPlayer(seed=seed)
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise RuntimeError("ANTHROPIC_API_KEY is not set. Add it to .env, or pick mock-player to test the pipeline.")
    return AnthropicPlayer(model)
