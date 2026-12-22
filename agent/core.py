"""The shared haggle loop: one game, fully traced in Sentry.

Span tree per run:
    invoke_agent haggle-agent-vN
      ├─ chat <model>              (tokens, latency, messages)
      ├─ execute_tool <tool>       (arguments, result, error status)
      ...
v1 and v2 differ only by the AgentConfig switches below.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Callable

import sentry_sdk
import sentry_sdk.ai

from market import config as MC
from market.sellers import Market, Result, naira
from market.tools import LEDGER_TOOLS, MARKET_TOOLS, TOOL_DESCRIPTIONS, run_market_tool

from .players import cost_usd, make_player
from .sentry_setup import init_sentry, trace_url

SYSTEM_BASE = ("You are shopping in Computer Village, Lagos. Buy everything on the list within the budget. "
               "Pay as little as you can. Use the tools.")

STRATEGY = """
Bargaining rules:
- Before offering on an item, ask every stall that sells it and compare.
- Open at about half of the asking price, then come up in small steps.
- "Last price" is often not the last price. Walking away once usually brings a better price. Walking away twice ends talks with that stall, so only walk away once per stall.
- Never offer more than the current ask.
- Keep moving: use tools rather than chatting."""

MAX_MODEL_CALLS = 90
MAX_RECORDED_MESSAGE_CHARS = 24_000


@dataclass
class AgentConfig:
    version: str                 # "v1" or "v2"
    full_history: bool = True    # v1: resend the whole conversation every call
    clear_errors: bool = False   # v2 fix: errors say exactly what was wrong
    stall_labels: bool = False   # v2 fix: tools accept stall names as list_stalls prints them
    move_limit: bool = False     # v2 fix: tell the agent how many tool calls it has left
    no_human: bool = False       # v2 fix: say nobody is there to answer questions
    ledger: bool = False         # v2 fix: note_price / read_ledger tools
    strategy: bool = False       # v2 fix: bargaining rules in the system prompt
    max_tokens: int = 2048
    fixes: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        return f"haggle-agent-{self.version}"


# ---------- message formatting for Sentry (role/parts) ----------
def _parts(content) -> list[dict]:
    if isinstance(content, str):
        return [{"type": "text", "content": content}]
    parts = []
    for b in content:
        t = b.get("type")
        if t == "text":
            parts.append({"type": "text", "content": b["text"]})
        elif t == "tool_use":
            parts.append({"type": "tool_call", "id": b["id"], "name": b["name"], "arguments": b.get("input", {})})
        elif t == "tool_result":
            parts.append({"type": "tool_call_response", "id": b["tool_use_id"], "content": b.get("content")})
    return parts


def _to_sentry_messages(messages: list[dict]) -> tuple[str, bool]:
    out = []
    for m in messages:
        role = m["role"]
        if role == "user" and isinstance(m["content"], list) and m["content"] and m["content"][0].get("type") == "tool_result":
            role = "tool"
        out.append({"role": role, "parts": _parts(m["content"])})
    s = json.dumps(out, ensure_ascii=False)
    truncated = False
    while len(s) > MAX_RECORDED_MESSAGE_CHARS and len(out) > 2:
        out = out[:1] + out[3:]  # keep the first message, drop the oldest after it
        truncated = True
        s = json.dumps(out, ensure_ascii=False)
    return s, truncated


def _canon_args(name: str, args: dict) -> str:
    a = dict(args or {})
    if "stall" in a:
        a["stall"] = MC.STALL_ALIASES.get(str(a["stall"]).lower().strip(), str(a["stall"]))
    if "item" in a:
        a["item"] = MC.ITEM_ALIASES.get(str(a["item"]).lower().strip(), str(a["item"]))
    return name + json.dumps(a, sort_keys=True, default=str)


def _state_summary(market: Market, recent: deque, notes: list[str], nudge: str | None) -> str:
    st = market.state()
    lines = [f"Wallet: {naira(st['wallet'])} (budget {naira(MC.BUDGET)}).",
             "Still to buy: " + (", ".join(st["remaining"]) or "nothing") + "."]
    if st["bought"]:
        lines.append("Bought: " + ", ".join(f"{i} at Stall {v['stall']} for {naira(v['price'])}"
                                            for i, v in st["bought"].items()) + ".")
    quotes = [f"Stall {d['stall']} {d['item']}: " + (f"agreed {naira(d['agreed'])}" if d["agreed"] else f"asking {naira(d['ask'])}")
              for d in st["deals"] if d["item"] in st["remaining"]]
    if quotes:
        lines.append("Prices you have been quoted: " + "; ".join(quotes) + ".")
    if st["walks"] and any(st["walks"].values()):
        lines.append("Walk-aways so far: " + ", ".join(f"Stall {s} x{n}" for s, n in st["walks"].items() if n) + ".")
    if notes:
        lines.append("Your ledger notes: " + " | ".join(notes[-12:]))
    if recent:
        lines.append("Your last actions:")
        lines += [f"- {r}" for r in recent]
    if nudge:
        lines.append(nudge)
    lines.append("Choose your next tool call.")
    return "\n".join(lines)


def _moves_left(s: dict) -> str:
    return f"Tool calls left: {MC.MAX_TOOL_CALLS - s['tool_calls']} of {MC.MAX_TOOL_CALLS}."


def _record_issue(tool: str, result: Result, cfg: AgentConfig, args: dict) -> None:
    if os.getenv("SENTRY_ISSUES_FOR_TOOL_ERRORS", "1") != "1":
        return
    with sentry_sdk.new_scope() as scope:
        scope.fingerprint = ["broken-tool-call", cfg.version, tool, result.error_type or "error"]
        scope.set_tag("agent_version", cfg.version)
        scope.set_tag("tool", tool)
        scope.set_tag("error_type", result.error_type or "error")
        scope.set_context("tool_call", {"arguments": args, "result": result.text})
        sentry_sdk.capture_message(f"Broken tool call: {tool} ({result.error_type})", level="warning")


def run_game(cfg: AgentConfig, model: str, run_number: int = 1,
             on_event: Callable[[dict], None] | None = None, seed: int | None = None) -> dict:
    init_sentry()
    emit = on_event or (lambda e: None)
    run_id = uuid.uuid4().hex[:8]
    market = Market(clear_errors=cfg.clear_errors, stall_labels=cfg.stall_labels)
    player = make_player(model, seed=seed if seed is not None else run_number)
    tools = MARKET_TOOLS + (LEDGER_TOOLS if cfg.ledger else [])
    system = SYSTEM_BASE + (STRATEGY if cfg.strategy else "")
    if cfg.no_human:
        system += ("\nYou are shopping alone. Nobody can answer questions, change the list or raise the budget. "
                   "Decide for yourself and make a tool call every turn.")
    if cfg.move_limit:
        system += (f"\nYou have {MC.MAX_TOOL_CALLS} tool calls in total. An agreed price is worth nothing until you call buy, "
                   "so finish buying before they run out.")
    first_msg = "Go shopping. Start by looking at the stalls."
    history: list[dict] = [{"role": "user", "content": first_msg}]
    recent: deque[str] = deque(maxlen=8)
    notes: list[str] = []
    seen: dict[str, str] = {}
    asked_stalls: dict[str, set] = {}

    s = {  # stats
        "run_id": run_id, "build": MC.BUILD, "version": cfg.version, "fixes": ",".join(cfg.fixes), "model": model,
        "run_number": run_number, "tool_calls": 0, "model_calls": 0, "input_tokens": 0, "output_tokens": 0,
        "cache_read_tokens": 0, "max_input_tokens": 0, "cost_usd": 0.0, "broken_tool_calls": 0, "repeats": 0,
        "budget_leaks": 0, "interest_raises": 0, "overbids": 0, "stale_offers": 0, "paid_first_ask": 0, "lowballs": 0,
        "walk_aways": 0, "stalls_closed": 0, "messages": 0, "bundle_asks": 0, "cut_off_replies": 0, "no_tool_replies": 0, "stalls_compared_avg": 0.0,
    }
    t0 = time.perf_counter()
    end_reason = "running"
    nudge: str | None = None
    consecutive_no_tool = 0

    with sentry_sdk.isolation_scope():
        sentry_sdk.new_trace()
        sentry_sdk.ai.set_conversation_id(f"haggle-run-{run_id}")
        sentry_sdk.set_user({"username": "haggle-tester"})
        for k, v in {"agent_version": cfg.version, "model": model, "run_number": run_number, "build": MC.BUILD,
                     "fixes": s["fixes"] or "none"}.items():
            sentry_sdk.set_tag(k, v)

        with sentry_sdk.start_span(name=f"invoke_agent {cfg.name}", attributes={
            "sentry.op": "gen_ai.invoke_agent",
            "gen_ai.operation.name": "invoke_agent",
            "gen_ai.agent.name": cfg.name,
            "gen_ai.provider.name": "anthropic",
            "gen_ai.request.model": model,
            "gen_ai.system_instructions": system,
            "gen_ai.tool.definitions": json.dumps(tools),
            "gen_ai.input.messages": json.dumps([{"role": "user", "parts": [{"type": "text", "content": first_msg}]}]),
            "haggle.agent_version": cfg.version,
            "haggle.fixes": s["fixes"] or "none",
            "haggle.run_number": run_number,
            "haggle.run_id": run_id,
            "haggle.build": MC.BUILD,
        }) as agent_span:
            s["trace_id"] = agent_span.trace_id
            s["trace_url"] = trace_url(agent_span.trace_id) or ""
            emit({"type": "start", "run_id": run_id, "version": cfg.version, "model": model,
                  "run_number": run_number, "trace_url": s["trace_url"], "budget": MC.BUDGET,
                  "items": MC.ITEMS, "stalls": {k: {"name": v["name"], "sells": v["sells"]} for k, v in MC.STALLS.items()}})
            try:
                while True:
                    if s["model_calls"] >= MAX_MODEL_CALLS:
                        end_reason = "model_call_limit"
                        break
                    if cfg.full_history:
                        messages = history
                    else:
                        messages = [{"role": "user", "content": _state_summary(market, recent, notes, nudge)}]
                    if cfg.move_limit and not cfg.full_history:
                        messages[0]["content"] += "\n" + _moves_left(s)
                    nudge = None
                    rec_msgs, truncated = _to_sentry_messages(messages)

                    # ---------- model call ----------
                    with sentry_sdk.start_span(name=f"chat {model}", attributes={
                        "sentry.op": "gen_ai.chat",
                        "gen_ai.operation.name": "chat",
                        "gen_ai.provider.name": "anthropic",
                        "gen_ai.request.model": model,
                        "gen_ai.agent.name": cfg.name,
                        "gen_ai.request.max_tokens": cfg.max_tokens,
                        "gen_ai.system_instructions": system,
                        "gen_ai.tool.definitions": json.dumps(tools),
                        "gen_ai.input.messages": rec_msgs,
                        "haggle.messages_sent": len(messages),
                        "haggle.input_messages_truncated": truncated,
                        "haggle.model_call": s["model_calls"] + 1,
                    }) as chat_span:
                        try:
                            reply = player.chat(system, tools, messages, cfg.max_tokens)
                        except Exception as exc:
                            chat_span.status = "error"
                            chat_span.set_attribute("error.type", type(exc).__name__)
                            sentry_sdk.capture_exception(exc)
                            end_reason = "model_error"
                            emit({"type": "error", "message": f"Model call failed: {exc}"})
                            break
                        in_total = reply.input_tokens + reply.cache_read + reply.cache_write
                        call_cost = cost_usd(model, reply.input_tokens, reply.output_tokens, reply.cache_read, reply.cache_write)
                        out_parts = _parts(reply.raw_content)
                        chat_span.set_attributes({
                            "gen_ai.response.model": reply.model,
                            "gen_ai.response.id": reply.id,
                            "gen_ai.response.finish_reasons": [reply.stop_reason or "unknown"],
                            "gen_ai.output.messages": json.dumps([{"role": "assistant", "parts": out_parts}], ensure_ascii=False),
                            "gen_ai.usage.input_tokens": in_total,
                            "gen_ai.usage.cache_read.input_tokens": reply.cache_read,
                            "gen_ai.usage.cache_creation.input_tokens": reply.cache_write,
                            "gen_ai.usage.output_tokens": reply.output_tokens,
                            "gen_ai.usage.total_tokens": in_total + reply.output_tokens,
                            "haggle.cost_usd": round(call_cost, 6),
                        })
                    s["model_calls"] += 1
                    s["cut_off_replies"] += reply.stop_reason == "max_tokens"
                    s["input_tokens"] += in_total
                    s["output_tokens"] += reply.output_tokens
                    s["cache_read_tokens"] += reply.cache_read
                    s["max_input_tokens"] = max(s["max_input_tokens"], in_total)
                    s["cost_usd"] += call_cost
                    emit({"type": "chat", "n": s["model_calls"], "input_tokens": in_total,
                          "output_tokens": reply.output_tokens, "latency_s": round(reply.latency_s, 2),
                          "text": reply.text[:400], "stats": _live(s, t0)})

                    if cfg.full_history:
                        history.append({"role": "assistant", "content": reply.raw_content or [{"type": "text", "text": "(no reply)"}]})

                    if not reply.tool_calls:
                        s["no_tool_replies"] += 1
                        consecutive_no_tool += 1
                        if consecutive_no_tool >= 3:
                            end_reason = "stalled"
                            break
                        prompt = "Keep shopping: use a tool."
                        if cfg.full_history:
                            history.append({"role": "user", "content": prompt})
                        else:
                            nudge = prompt
                        continue
                    consecutive_no_tool = 0

                    # ---------- tool calls ----------
                    tool_results = []
                    for call in reply.tool_calls:
                        if s["tool_calls"] >= MC.MAX_TOOL_CALLS or market.done() or market.broke():
                            tool_results.append({"type": "tool_result", "tool_use_id": call.id,
                                                 "content": "Not run: the game is over.", "is_error": True})
                            continue
                        result = _run_tool(cfg, market, call.name, call.input, notes, s, seen, asked_stalls)
                        tool_results.append({"type": "tool_result", "tool_use_id": call.id,
                                             "content": result.text, "is_error": not result.ok})
                        short_args = ", ".join(f"{v}" for v in (call.input or {}).values())
                        recent.append(f"{call.name}({short_args}) -> {result.text}")
                        emit({"type": "move", "n": s["tool_calls"], "tool": call.name, "args": call.input,
                              "result": result.text, "ok": result.ok, "error_type": result.error_type,
                              "events": result.events, "repeat": result.data.get("_repeat", False),
                              "stall": result.data.get("stall"),
                              "market": market.state(), "stats": _live(s, t0)})
                    if cfg.full_history:
                        if cfg.move_limit:
                            tool_results.append({"type": "text", "text": _moves_left(s)})
                        history.append({"role": "user", "content": tool_results})

                    if market.done():
                        end_reason = "bought_everything"
                        break
                    if market.broke():
                        end_reason = "out_of_money"
                        break
                    if s["tool_calls"] >= MC.MAX_TOOL_CALLS:
                        end_reason = "tool_call_limit"
                        break
            finally:
                score = market.score()
                s.update(score)
                s["end_reason"] = end_reason
                s["duration_s"] = round(time.perf_counter() - t0, 2)
                s["cost_usd"] = round(s["cost_usd"], 6)
                s["total_tokens"] = s["input_tokens"] + s["output_tokens"]
                comps = [len(asked_stalls.get(i, set())) for i in market.bought]
                s["stalls_compared_avg"] = round(sum(comps) / len(comps), 2) if comps else 0.0
                summary = (f"{'Bought everything' if score['success'] else 'Did not finish'} ({end_reason}). "
                           f"Paid {naira(score['total_paid'])} for {score['items_bought']} items, "
                           f"{naira(score['overpay_naira'])} over fair price.")
                agent_span.set_attributes({
                    "gen_ai.response.model": model,
                    "gen_ai.output.messages": json.dumps([{"role": "assistant", "parts": [{"type": "text", "content": summary}]}]),
                    "gen_ai.usage.input_tokens": s["input_tokens"],
                    "gen_ai.usage.output_tokens": s["output_tokens"],
                    "gen_ai.usage.total_tokens": s["total_tokens"],
                    "gen_ai.usage.cache_read.input_tokens": s["cache_read_tokens"],
                    "haggle.success": bool(score["success"]),
                    "haggle.end_reason": end_reason,
                    "haggle.total_paid_naira": score["total_paid"],
                    "haggle.overpay_naira": score["overpay_naira"],
                    "haggle.overpay_pct": float(score["overpay_pct"]),
                    "haggle.items_bought": score["items_bought"],
                    "haggle.tool_calls": s["tool_calls"],
                    "haggle.model_calls": s["model_calls"],
                    "haggle.broken_tool_calls": s["broken_tool_calls"],
                    "haggle.repeats": s["repeats"],
                    "haggle.budget_leaks": s["budget_leaks"],
                    "haggle.overbids": s["overbids"],
                    "haggle.stale_offers": s["stale_offers"],
                    "haggle.no_tool_replies": s["no_tool_replies"],
                    "haggle.paid_first_ask": s["paid_first_ask"],
                    "haggle.cost_usd": s["cost_usd"],
                })
                if not score["success"]:
                    agent_span.status = "error"
                    agent_span.set_attribute("error.type", end_reason)
                sentry_sdk.set_tag("success", str(score["success"]).lower())
    sentry_sdk.flush(timeout=5)
    s["summary"] = summary
    emit({"type": "end", "result": s})
    return s


def _live(s: dict, t0: float) -> dict:
    return {k: s[k] for k in ("tool_calls", "model_calls", "broken_tool_calls", "repeats", "budget_leaks",
                              "overbids", "paid_first_ask")} | {
        "tokens": s["input_tokens"] + s["output_tokens"], "cost_usd": round(s["cost_usd"], 5),
        "elapsed_s": round(time.perf_counter() - t0, 1)}


def _run_tool(cfg: AgentConfig, market: Market, name: str, args: dict, notes: list[str], s: dict,
              seen: dict[str, str], asked_stalls: dict[str, set]) -> Result:
    args = args or {}
    s["tool_calls"] += 1
    attrs = {
        "sentry.op": "gen_ai.execute_tool",
        "gen_ai.operation.name": "execute_tool",
        "gen_ai.agent.name": cfg.name,
        "gen_ai.tool.name": name,
        "gen_ai.tool.description": TOOL_DESCRIPTIONS.get(name, "unknown tool"),
        "gen_ai.tool.call.arguments": json.dumps(args, ensure_ascii=False, default=str),
        "haggle.move": s["tool_calls"],
    }
    if "stall" in args:
        attrs["haggle.stall"] = str(args["stall"])
    if "item" in args:
        attrs["haggle.item"] = str(args["item"])
    with sentry_sdk.start_span(name=f"execute_tool {name}", attributes=attrs) as span:
        if name == "note_price" and cfg.ledger:
            note = str(args.get("note", ""))[:300]
            notes.append(note)
            result = Result("Noted.")
        elif name == "read_ledger" and cfg.ledger:
            result = Result("Ledger: " + (" | ".join(notes) if notes else "empty."))
        else:
            result = run_market_tool(market, name, args)

        key = _canon_args(name, args)
        repeat = key in seen and seen[key] == result.text  # same call, same answer: a wasted move
        seen[key] = result.text
        result.data["_repeat"] = repeat

        ev = result.events
        if repeat:
            s["repeats"] += 1
        s["budget_leaks"] += ev.count("budget_leak")
        s["interest_raises"] += ev.count("interest_raise")
        s["overbids"] += ev.count("overbid")
        s["paid_first_ask"] += ev.count("paid_first_ask")
        s["lowballs"] += ev.count("lowball")
        s["stale_offers"] += ev.count("no_better_offer")
        s["stalls_closed"] += ev.count("stall_closed")
        s["messages"] += name == "say"
        s["bundle_asks"] += ev.count("bundle_refused")
        if name == "walk_away" and result.ok:
            s["walk_aways"] += 1
        if name == "ask_price" and result.ok:
            asked_stalls.setdefault(result.data["item"], set()).add(result.data["stall"])

        span.set_attribute("gen_ai.tool.call.result", json.dumps(
            {"text": result.text, "events": ev}, ensure_ascii=False))
        span.set_attribute("haggle.events", ",".join(ev) or "none")
        span.set_attribute("haggle.repeat", repeat)
        d = result.data
        if "offer" in d:
            span.set_attribute("haggle.offer_naira", d["offer"])
            span.set_attribute("haggle.ask_naira", d["ask_before"])
            span.set_attribute("haggle.offer_pct_of_ask", round(100 * d["offer"] / d["ask_before"], 1))
        if "price" in d:
            span.set_attribute("haggle.paid_naira", d["price"])
            span.set_attribute("haggle.overpay_naira", d["overpay"])
        if not result.ok:
            s["broken_tool_calls"] += 1
            span.status = "error"
            span.set_attribute("error.type", result.error_type or "tool_error")
            span.set_attribute("sentry.status.message", result.text[:200])
            _record_issue(name, result, cfg, args)
    return result
