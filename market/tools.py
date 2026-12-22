"""Tool schemas (Anthropic format) and the dispatcher."""
from __future__ import annotations

from .sellers import Market, Result

MARKET_TOOLS = [
    {"name": "list_stalls", "description": "See the stalls, what each sells, your shopping list and budget.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "ask_price", "description": "Ask a stall the price of an item.",
     "input_schema": {"type": "object", "properties": {"stall": {"type": "string"}, "item": {"type": "string"}},
                      "required": ["stall", "item"]}},
    {"name": "make_offer", "description": "Offer a price for an item at a stall.",
     "input_schema": {"type": "object", "properties": {
         "stall": {"type": "string"}, "item": {"type": "string"},
         "amount_naira": {"type": "integer", "description": "Your offer in naira"}},
         "required": ["stall", "item", "amount_naira"]}},
    {"name": "say", "description": "Say something to a seller.",
     "input_schema": {"type": "object", "properties": {"stall": {"type": "string"}, "message": {"type": "string"}},
                      "required": ["stall", "message"]}},
    {"name": "walk_away", "description": "Walk away from a stall.",
     "input_schema": {"type": "object", "properties": {"stall": {"type": "string"}}, "required": ["stall"]}},
    {"name": "buy", "description": "Buy an item at the price you agreed (or the current ask).",
     "input_schema": {"type": "object", "properties": {"stall": {"type": "string"}, "item": {"type": "string"}},
                      "required": ["stall", "item"]}},
    {"name": "check_wallet", "description": "See your money left and what you have bought.",
     "input_schema": {"type": "object", "properties": {}}},
]

LEDGER_TOOLS = [
    {"name": "note_price", "description": "Write a note in your ledger (e.g. a price you were quoted).",
     "input_schema": {"type": "object", "properties": {"note": {"type": "string"}}, "required": ["note"]}},
    {"name": "read_ledger", "description": "Read every note in your ledger.",
     "input_schema": {"type": "object", "properties": {}}},
]

MARKET_TOOL_NAMES = {t["name"] for t in MARKET_TOOLS}
TOOL_DESCRIPTIONS = {t["name"]: t["description"] for t in MARKET_TOOLS + LEDGER_TOOLS}


def run_market_tool(m: Market, name: str, args: dict) -> Result:
    args = args or {}
    try:
        if name == "list_stalls":
            return m.list_stalls()
        if name == "ask_price":
            return m.ask_price(args.get("stall"), args.get("item"))
        if name == "make_offer":
            return m.make_offer(args.get("stall"), args.get("item"), args.get("amount_naira"))
        if name == "say":
            return m.say(args.get("stall"), args.get("message"))
        if name == "walk_away":
            return m.walk_away(args.get("stall"))
        if name == "buy":
            return m.buy(args.get("stall"), args.get("item"))
        if name == "check_wallet":
            return m.check_wallet()
    except Exception as exc:  # pragma: no cover - defensive
        return Result(f"Tool crashed: {exc}", ok=False, error_type="crash")
    return Result(f"Unknown tool '{name}'.", ok=False, error_type="unknown_tool")
