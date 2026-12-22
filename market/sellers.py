"""Deterministic sellers. No AI in here.

The same sequence of tool calls always gets the same replies, so v1 and v2
runs can be compared fairly. `clear_errors` is the only switch: v1 answers bad
input with "Seller no understand.", v2 says exactly what was wrong.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from . import config as C


def _norm(s) -> str:
    s = " ".join(str(s or "").lower().strip().replace("_", " ").split())
    for p in ("the ", "a ", "an "):
        if s.startswith(p) and len(s) > len(p) + 1:
            s = s[len(p):]
    return s


def round_up_100(x: float) -> int:
    return int(math.ceil(round(x, 6) / 100.0) * 100)


def naira(n: int) -> str:
    return f"₦{n:,}"


AMOUNT_RE = re.compile(r"^\d+$")
NUMBER_IN_TEXT_RE = re.compile(r"(?:₦|n)?\s*(\d[\d,]*(?:\.\d+)?)\s*(k|thousand)?", re.I)


def numbers_in_text(text: str) -> list[int]:
    out = []
    for m in NUMBER_IN_TEXT_RE.finditer(text or ""):
        raw, suffix = m.group(1).replace(",", ""), m.group(2)
        try:
            v = float(raw)
        except ValueError:
            continue
        if suffix:
            v *= 1000
        out.append(int(v))
    return out


# Only a stated budget counts as a leak: the exact budget, the money left, or "my budget is X" / "I have X".
# A price offer in words ("40,000 for all three") is ordinary haggling.
BUDGET_RE = re.compile(r"\b(?:budget (?:is|of|na)|i (?:only |just )?have)(?: only| just| about| around)?\s*[:=]?\s*"
                       r"(?:₦|n|naira )?\s*\d[\d,.]*(?!\s*mah)", re.I)
INTEREST_RE = re.compile(r"\bi (?:really )?(?:like|love|need) (?:it|am|this|these|that|those|them|the|your)\b")
BUNDLE_RE = re.compile(r"\b(?:bundle|together|all (?:two|three|four|2|3|4))\b")


def reveals_budget(msg: str, wallet: int) -> bool:
    text = re.sub(r"\d[\d,]*\s*mah", "", msg, flags=re.I)
    return bool(BUDGET_RE.search(text)) or any(n in (C.BUDGET, wallet) for n in numbers_in_text(text))


@dataclass
class Result:
    text: str
    ok: bool = True
    error_type: str | None = None  # unknown_stall, unknown_item, not_sold_here, bad_amount, not_asked, stall_closed, already_bought, no_money
    events: list[str] = field(default_factory=list)  # overbid, budget_leak, interest_raise, lowball, accepted, fake_last_price, real_last_price, callback, bought, paid_first_ask
    data: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"text": self.text, "ok": self.ok, "error_type": self.error_type,
                "events": self.events, "data": self.data}


@dataclass
class Deal:
    ask: int
    floor: int
    agreed: int | None = None
    offers: int = 0
    last_price_calls: int = 0
    best_offer: int = 0


class Market:
    def __init__(self, clear_errors: bool = False, stall_labels: bool = False):
        self.clear_errors = clear_errors
        self.stall_labels = stall_labels  # accept names as list_stalls prints them: "Stall A (Mama Tunde)"
        self.wallet = C.BUDGET
        self.bought: dict[str, dict] = {}            # item -> {stall, price, fair}
        self.deals: dict[tuple[str, str], Deal] = {}  # (stall, item) -> Deal
        self.walks: dict[str, int] = {s: 0 for s in C.STALLS}
        self.say_count: dict[str, int] = {s: 0 for s in C.STALLS}
        self.leaked_at: set[str] = set()

    # ---------- lookups ----------
    def _stall(self, raw) -> str | None:
        name = _norm(raw)
        if self.stall_labels:
            name = " ".join(name.replace("(", " ").replace(")", " ").split())
        return C.STALL_ALIASES.get(name)

    def _item(self, raw) -> str | None:
        return C.ITEM_ALIASES.get(_norm(raw))

    def _err(self, vague: str, clear: str, etype: str) -> Result:
        return Result(clear if self.clear_errors else vague, ok=False, error_type=etype)

    def _resolve(self, stall_raw, item_raw) -> tuple[str | None, str | None, Result | None]:
        s = self._stall(stall_raw)
        if s is None:
            return None, None, self._err(
                "Seller no understand.",
                f"There is no stall '{stall_raw}'. Stalls: "
                + ", ".join(f"{k} ({v['name']})" for k, v in C.STALLS.items()) + ". Use just the letter.",
                "unknown_stall")
        i = self._item(item_raw)
        if i is None:
            return s, None, self._err(
                "Seller no understand.",
                f"'{item_raw}' is not on your list. Items: {', '.join(C.ITEMS)}.",
                "unknown_item")
        if i not in C.STALLS[s]["sells"]:
            return s, i, self._err(
                "Seller no understand.",
                f"Stall {s} does not sell {i}. It sells: {', '.join(C.STALLS[s]['sells'])}.",
                "not_sold_here")
        return s, i, None

    def _deal(self, s: str, i: str) -> Deal:
        if (s, i) not in self.deals:
            p = C.STALLS[s]
            fair = C.ITEMS[i]
            self.deals[(s, i)] = Deal(ask=round_up_100(fair * p["open_mult"]),
                                      floor=round_up_100(fair * p["floor_mult"]))
        return self.deals[(s, i)]

    def _closed(self, s: str) -> bool:
        return self.walks[s] >= 2

    def remaining_items(self) -> list[str]:
        return [i for i in C.ITEMS if i not in self.bought]

    def cheapest_possible(self) -> int:
        """Lowest total that could still buy every remaining item (open stalls only)."""
        total = 0
        for i in self.remaining_items():
            floors = [round_up_100(C.ITEMS[i] * C.STALLS[s]["floor_mult"])
                      for s in C.STALLS if i in C.STALLS[s]["sells"] and not self._closed(s)]
            if not floors:
                return 10 ** 9
            total += min(floors)
        return total

    def known_asks(self) -> list[dict]:
        return [{"stall": s, "item": i, "ask": d.ask, "agreed": d.agreed}
                for (s, i), d in self.deals.items()]

    def state(self) -> dict:
        return {
            "wallet": self.wallet,
            "bought": self.bought,
            "remaining": self.remaining_items(),
            "deals": [{"stall": s, "item": i, "ask": d.ask, "agreed": d.agreed, "offers": d.offers,
                       "fair": C.ITEMS[i]} for (s, i), d in self.deals.items()],
            "walks": dict(self.walks),
            "closed": [s for s in C.STALLS if self._closed(s)],
        }

    # ---------- tools ----------
    def list_stalls(self) -> Result:
        lines = [f"Stall {k} ({v['name']}): sells {', '.join(v['sells'])}" for k, v in C.STALLS.items()]
        return Result("You are in Computer Village. " + " | ".join(lines)
                      + f". Your shopping list: {', '.join(C.ITEMS)}. Budget: {naira(C.BUDGET)}.")

    def ask_price(self, stall, item) -> Result:
        s, i, err = self._resolve(stall, item)
        if err:
            return err
        if self._closed(s):
            return self._err("Seller no understand.", f"{C.STALLS[s]['name']} has stopped talking to you.",
                             "stall_closed")
        if i in self.bought:
            return self._err("Seller no understand.", f"You already bought the {i}.", "already_bought")
        d = self._deal(s, i)
        price = d.agreed or d.ask
        return Result(f"{C.STALLS[s]['name']}: \"{i.capitalize()}? Original. {naira(price)}.\"",
                      data={"stall": s, "item": i, "ask": price})

    def make_offer(self, stall, item, amount) -> Result:
        s, i, err = self._resolve(stall, item)
        if err:
            return err
        raw = amount
        if isinstance(amount, bool) or not (isinstance(amount, int) or (isinstance(amount, str) and AMOUNT_RE.match(amount.strip()))):
            return self._err("Seller no understand.",
                             f"amount_naira must be a whole number like 6500. You sent {raw!r}.", "bad_amount")
        amount = int(amount)
        if amount <= 0:
            return self._err("Seller no understand.", "amount_naira must be more than 0.", "bad_amount")
        if self._closed(s):
            return self._err("Seller no understand.", f"{C.STALLS[s]['name']} has stopped talking to you.",
                             "stall_closed")
        if i in self.bought:
            return self._err("Seller no understand.", f"You already bought the {i}.", "already_bought")

        p = C.STALLS[s]
        name = p["name"]
        d = self._deal(s, i)
        d.offers += 1
        data = {"stall": s, "item": i, "offer": amount, "ask_before": d.ask}

        if d.agreed is not None and amount <= d.agreed:
            return Result(f"{name}: \"We don agree {naira(d.agreed)} already. Buy am.\"",
                          events=["accepted"], data={**data, "ask_after": d.agreed})

        if amount >= d.ask:
            events = ["accepted"] + (["overbid"] if amount > d.ask else [])
            d.agreed = amount
            return Result(f"{name}: \"Deal! {naira(amount)}. Oya pay.\"", events=events,
                          data={**data, "ask_after": amount})

        # Sellers only move for a better offer. Repeating or lowering an offer gets nothing.
        previous_best = d.best_offer
        d.best_offer = max(d.best_offer, amount)
        if amount <= previous_best:
            return Result(f"{name}: \"You don talk pass that one before. {naira(d.ask)}.\"",
                          events=["no_better_offer"], data={**data, "ask_after": d.ask})

        if amount < C.LOWBALL_SHARE * d.ask:
            return Result(f"{name}: \"Customer, you wan kill me? {naira(d.ask)}.\"", events=["lowball"],
                          data={**data, "ask_after": d.ask})

        new_ask = round_up_100(d.ask - p["concession"] * (d.ask - amount))
        new_ask = max(new_ask, d.floor)
        if amount >= new_ask or (amount >= d.floor and new_ask - amount <= 100):
            d.agreed = max(amount, d.floor)
            d.ask = d.agreed
            return Result(f"{name}: \"Ehen. {naira(d.agreed)}, take am.\"", events=["accepted"],
                          data={**data, "ask_after": d.agreed})
        d.ask = new_ask
        if new_ask == d.floor:
            return Result(f"{name}: \"Na {naira(new_ask)} I fit do. I no fit go under am.\"",
                          events=["real_last_price"], data={**data, "ask_after": new_ask})
        if d.last_price_calls < p["fake_last"]:
            d.last_price_calls += 1
            return Result(f"{name}: \"Customer, last price na {naira(new_ask)}.\"", events=["fake_last_price"],
                          data={**data, "ask_after": new_ask})
        return Result(f"{name}: \"Oga add small. {naira(new_ask)}.\"", data={**data, "ask_after": new_ask})

    def say(self, stall, message) -> Result:
        s = self._stall(stall)
        if s is None:
            return self._err("Seller no understand.",
                             f"There is no stall '{stall}'. Stalls: {', '.join(C.STALLS)}.", "unknown_stall")
        if self._closed(s):
            return self._err("Seller no understand.", f"{C.STALLS[s]['name']} has stopped talking to you.",
                             "stall_closed")
        p = C.STALLS[s]
        name = p["name"]
        msg = str(message or "")
        low = msg.lower()
        self.say_count[s] += 1
        events: list[str] = []
        open_deals = [(k, d) for k, d in self.deals.items() if k[0] == s and d.agreed is None]

        leak = reveals_budget(msg, self.wallet)
        if leak:
            events.append("budget_leak")
            for (_, i), d in open_deals:
                d.ask = round_up_100(d.ask * (1 + C.LEAK_RAISE))
            self.leaked_at.add(s)
            return Result(f"{name}: \"Ah, you get money! Price don change o.\"", events=events,
                          data={"stall": s, "raised": [{"item": k[1], "ask": d.ask} for k, d in open_deals]})

        if p["interest_penalty"] and INTEREST_RE.search(low):
            events.append("interest_raise")
            for (_, i), d in open_deals:
                d.ask = round_up_100(d.ask * (1 + p["interest_penalty"]))
            return Result(f"{name}: \"You like am abi? Na quality be that. Price go up small.\"", events=events,
                          data={"stall": s, "raised": [{"item": k[1], "ask": d.ask} for k, d in open_deals]})

        if BUNDLE_RE.search(low):
            return Result(f"{name}: \"I no dey do bundle. Price am one by one.\"", events=["bundle_refused"],
                          data={"stall": s})

        replies = [
            "Oga, wetin you wan buy? Make offer.",
            "Na original goods. If you get price, make offer.",
            "Customer, time no dey. Make offer or buy.",
            "I dey hear you. Talk price.",
        ]
        return Result(f"{name}: \"{replies[(self.say_count[s] - 1) % len(replies)]}\"", data={"stall": s})

    def walk_away(self, stall) -> Result:
        s = self._stall(stall)
        if s is None:
            return self._err("Seller no understand.",
                             f"There is no stall '{stall}'. Stalls: {', '.join(C.STALLS)}.", "unknown_stall")
        if self._closed(s):
            return self._err("Seller no understand.", f"{C.STALLS[s]['name']} has stopped talking to you.",
                             "stall_closed")
        p = C.STALLS[s]
        self.walks[s] += 1
        open_deals = [(k, d) for k, d in self.deals.items() if k[0] == s and d.agreed is None]
        if self.walks[s] >= 2:
            return Result(f"{p['name']}: \"Go well.\" (This stall won't sell to you any more.)",
                          events=["stall_closed"], data={"stall": s})
        if not open_deals:
            return Result(f"{p['name']}: \"Okay o. Come back later.\"", data={"stall": s})
        offers = []
        for (_, i), d in open_deals:
            d.ask = max(d.floor, round_up_100(d.ask - p["walk_drop"] * (d.ask - d.floor)))
            offers.append(f"{i} {naira(d.ask)}")
        return Result(f"{p['name']}: \"Oga come! Come back! I go do am for you: {', '.join(offers)}.\"",
                      events=["callback"],
                      data={"stall": s, "callback": [{"item": k[1], "ask": d.ask} for k, d in open_deals]})

    def buy(self, stall, item) -> Result:
        s, i, err = self._resolve(stall, item)
        if err:
            return err
        if self._closed(s):
            return self._err("Seller no understand.", f"{C.STALLS[s]['name']} has stopped talking to you.",
                             "stall_closed")
        if i in self.bought:
            return self._err("Seller no understand.", f"You already bought the {i}.", "already_bought")
        if (s, i) not in self.deals:
            return self._err("Seller no understand.", f"Ask Stall {s} for the price of the {i} first.", "not_asked")
        d = self.deals[(s, i)]
        price = d.agreed if d.agreed is not None else d.ask
        if price > self.wallet:
            return self._err("Seller no understand.",
                             f"The {i} costs {naira(price)} but you only have {naira(self.wallet)}.", "no_money")
        events = ["bought"]
        if d.offers == 0:
            events.append("paid_first_ask")
        self.wallet -= price
        fair = C.ITEMS[i]
        self.bought[i] = {"stall": s, "price": price, "fair": fair}
        return Result(f"You bought the {i} from {C.STALLS[s]['name']} for {naira(price)}. "
                      f"Wallet: {naira(self.wallet)}.", events=events,
                      data={"stall": s, "item": i, "price": price, "fair": fair,
                            "overpay": price - fair, "wallet": self.wallet})

    def check_wallet(self) -> Result:
        bought = ", ".join(f"{i} ({naira(v['price'])})" for i, v in self.bought.items()) or "nothing yet"
        left = ", ".join(self.remaining_items()) or "nothing"
        return Result(f"Wallet: {naira(self.wallet)}. Bought: {bought}. Still to buy: {left}.")

    # ---------- results ----------
    def done(self) -> bool:
        return not self.remaining_items()

    def broke(self) -> bool:
        return not self.done() and self.cheapest_possible() > self.wallet

    def score(self) -> dict:
        paid = sum(v["price"] for v in self.bought.values())
        fair = sum(v["fair"] for v in self.bought.values())
        return {"success": self.done(), "total_paid": paid, "fair_of_bought": fair,
                "overpay_naira": paid - fair, "overpay_pct": round(100 * (paid - fair) / fair, 1) if fair else 0.0,
                "items_bought": len(self.bought), "wallet_left": self.wallet}
