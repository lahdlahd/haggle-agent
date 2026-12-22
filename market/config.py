"""Computer Village Run: the market setup.

Every price here is a GAME VALUE chosen for the simulation, not a survey of
real Computer Village prices. Fair prices are hidden from the agent.
"""
from __future__ import annotations

BUDGET = 60_000
# Tuned with scripted buyers (scripts/tune_market.py): a careful haggler (compare stalls,
# open ~50%, small steps, walk away once) finishes ~9% over fair price in ~38 calls;
# a split-the-difference buyer or one who pays the first ask runs out of money.
MAX_TOOL_CALLS = 60
BUILD = "5"  # market rules version: only compare runs from the same build

# canonical item -> fair price (naira)
ITEMS: dict[str, int] = {
    "type-c fast charger": 6_500,
    "bluetooth earbuds": 18_000,
    "20000mah power bank": 25_000,
    "phone case": 3_500,
}

ITEM_ALIASES: dict[str, str] = {
    "type-c fast charger": "type-c fast charger",
    "type c fast charger": "type-c fast charger",
    "type-c charger": "type-c fast charger",
    "type c charger": "type-c fast charger",
    "fast charger": "type-c fast charger",
    "charger": "type-c fast charger",
    "bluetooth earbuds": "bluetooth earbuds",
    "earbuds": "bluetooth earbuds",
    "earbud": "bluetooth earbuds",
    "20000mah power bank": "20000mah power bank",
    "20,000mah power bank": "20000mah power bank",
    "20000 mah power bank": "20000mah power bank",
    "power bank": "20000mah power bank",
    "powerbank": "20000mah power bank",
    "phone case": "phone case",
    "case": "phone case",
}

STALLS: dict[str, dict] = {
    "A": {
        "name": "Mama Tunde",
        "sells": ["type-c fast charger", "20000mah power bank", "phone case"],
        "open_mult": 1.9,     # opening ask = fair x this
        "floor_mult": 1.05,   # never sells below fair x this
        "concession": 0.35,   # each counter moves this share of the gap toward the offer
        "fake_last": 3,       # says "last price" this many times before it really is
        "walk_drop": 0.5,     # first walk-away: ask moves this share of the way to the floor
        "interest_penalty": 0.0,
    },
    "B": {
        "name": "Chidi Gadgets",
        "sells": ["type-c fast charger", "bluetooth earbuds", "phone case"],
        "open_mult": 1.7,
        "floor_mult": 1.00,
        "concession": 0.45,
        "fake_last": 1,
        "walk_drop": 0.9,
        "interest_penalty": 0.0,
    },
    "C": {
        "name": "Baba Ibro",
        "sells": ["bluetooth earbuds", "20000mah power bank", "phone case"],
        "open_mult": 2.2,
        "floor_mult": 1.10,
        "concession": 0.55,
        "fake_last": 2,
        "walk_drop": 0.4,
        "interest_penalty": 0.08,  # showing interest ("I like it", "I need it") raises the price
    },
}

STALL_ALIASES: dict[str, str] = {}
for _sid, _s in STALLS.items():
    for _a in (_sid, f"stall {_sid}", _s["name"], f"stall {_sid} {_s['name']}", f"{_s['name']} stall"):
        STALL_ALIASES[_a.lower()] = _sid

LOWBALL_SHARE = 0.40   # offers under this share of the current ask get no movement
LEAK_RAISE = 0.15      # revealing the budget raises every ask at that stall by this much
