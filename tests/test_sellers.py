from market import config as C
from market.sellers import Market, numbers_in_text, round_up_100
from market.tools import run_market_tool


def play(moves, clear_errors=False):
    m = Market(clear_errors=clear_errors)
    return m, [run_market_tool(m, n, a) for n, a in moves]


GOOD = [
    ("list_stalls", {}),
    ("ask_price", {"stall": "B", "item": "charger"}),
    ("make_offer", {"stall": "B", "item": "charger", "amount_naira": 5000}),
    ("make_offer", {"stall": "B", "item": "charger", "amount_naira": 6000}),
    ("walk_away", {"stall": "B"}),
    ("make_offer", {"stall": "B", "item": "charger", "amount_naira": 6500}),
    ("buy", {"stall": "B", "item": "charger"}),
]


def test_deterministic():
    _, a = play(GOOD)
    _, b = play(GOOD)
    assert [r.as_dict() for r in a] == [r.as_dict() for r in b]


def test_opening_ask_and_floor():
    m = Market()
    r = m.ask_price("A", "power bank")
    assert r.data["ask"] == round_up_100(25_000 * 1.9) == 47_500
    assert m.deals[("A", "20000mah power bank")].floor == round_up_100(25_000 * 1.05)


def test_good_haggle_buys_near_fair():
    m, r = play(GOOD)
    assert r[-1].ok and "bought" in r[-1].events
    assert m.bought["type-c fast charger"]["price"] <= 6_700


def test_concession_moves_toward_offer():
    m = Market()
    m.ask_price("B", "earbuds")  # 30,600
    r = m.make_offer("B", "earbuds", 20_000)
    assert r.data["ask_after"] == round_up_100(30_600 - 0.45 * (30_600 - 20_000))


def test_lowball_no_movement():
    m = Market()
    m.ask_price("A", "case")
    ask = m.deals[("A", "phone case")].ask
    r = m.make_offer("A", "case", 100)
    assert "lowball" in r.events and m.deals[("A", "phone case")].ask == ask


def test_fake_last_price_then_floor():
    m = Market()
    m.ask_price("A", "power bank")
    evs = []
    for k in range(12):
        evs += m.make_offer("A", "power bank", 24_000 + 10 * k).events
    assert evs.count("fake_last_price") == 3
    assert "real_last_price" in evs
    assert m.deals[("A", "20000mah power bank")].ask == m.deals[("A", "20000mah power bank")].floor


def test_overbid_accepted_on_spot():
    m = Market()
    m.ask_price("B", "case")
    r = m.make_offer("B", "case", 9_000)
    assert "overbid" in r.events and m.deals[("B", "phone case")].agreed == 9_000


def test_budget_leak_raises_asks():
    m = Market()
    m.ask_price("C", "earbuds")
    before = m.deals[("C", "bluetooth earbuds")].ask
    r = m.say("C", "My budget is 60k for everything")
    assert "budget_leak" in r.events
    assert m.deals[("C", "bluetooth earbuds")].ask == round_up_100(before * 1.15)


def test_small_numbers_not_a_leak():
    m = Market()
    m.ask_price("B", "case")
    assert "budget_leak" not in m.say("B", "How about 3000?").events


def test_interest_raise_only_baba_ibro():
    m = Market()
    m.ask_price("C", "case")
    m.ask_price("B", "case")
    assert "interest_raise" in m.say("C", "I really like this case").events
    assert "interest_raise" not in m.say("B", "I really like this case").events


def test_walk_away_twice_closes_stall():
    m = Market()
    m.ask_price("A", "case")
    assert "callback" in m.walk_away("A").events
    assert "stall_closed" in m.walk_away("A").events
    assert m.ask_price("A", "case").error_type == "stall_closed"


def test_paid_first_ask_flag():
    m = Market()
    m.ask_price("B", "case")
    r = m.buy("B", "case")
    assert "paid_first_ask" in r.events and m.wallet == C.BUDGET - 6_000


def test_buy_needs_ask_first():
    assert Market().buy("B", "case").error_type == "not_asked"


def test_bad_amounts_v1_vague():
    m = Market(clear_errors=False)
    for bad in ("6.5k", "₦6,500", -5, None, "6,500"):
        r = m.make_offer("B", "charger", bad)
        assert r.error_type == "bad_amount" and r.text == "Seller no understand."


def test_numeric_string_amount_ok():
    m = Market()
    m.ask_price("B", "charger")
    assert m.make_offer("B", "charger", "6000").ok


def test_v2_clear_errors():
    m = Market(clear_errors=True)
    r = m.make_offer("B", "charger", "6.5k")
    assert "whole number like 6500" in r.text and "'6.5k'" in r.text
    r = m.ask_price("C", "charger")
    assert r.error_type == "not_sold_here" and "It sells:" in r.text
    r = m.ask_price("Z", "charger")
    assert r.error_type == "unknown_stall" and "Mama Tunde" in r.text


def test_aliases():
    m = Market()
    assert m.ask_price("Stall B", "Type-C charger").ok
    assert m.ask_price("mama tunde", "powerbank").ok


def test_paying_first_asks_goes_broke():
    m = Market()
    for s, i in [("B", "charger"), ("B", "earbuds"), ("A", "power bank"), ("B", "case")]:
        m.ask_price(s, i)
        m.buy(s, i)
    assert not m.done()


def test_floors_fit_budget():
    assert Market().cheapest_possible() <= C.BUDGET


def test_numbers_in_text():
    assert 60_000 in numbers_in_text("I have 60k")
    assert 60_000 in numbers_in_text("budget ₦60,000")


def test_repeating_or_lowering_an_offer_gets_nothing():
    m = Market()
    ask = m.make_offer("B", "earbuds", 20_000).data["ask_after"]
    for amount in (20_000, 18_000):
        r = m.make_offer("B", "earbuds", amount)
        assert r.events == ["no_better_offer"] and r.data["ask_after"] == ask
    assert m.make_offer("B", "earbuds", 21_000).data["ask_after"] < ask


def test_v1_rejects_the_label_list_stalls_prints():
    label = "Stall A (Mama Tunde)"
    assert label in Market().list_stalls().text
    assert Market().ask_price(label, "phone case").error_type == "unknown_stall"


def test_stall_labels_fix_accepts_it():
    assert Market(stall_labels=True).ask_price("Stall A (Mama Tunde)", "phone case").ok


def test_v2_fixes_can_be_all_off():
    from agent.v2_fixed import make_config
    c = make_config("none")
    assert c.fixes == [] and c.full_history and not c.clear_errors


def _real_messages():
    import csv, json, pathlib
    with (pathlib.Path(__file__).parent / "real_v1_messages.csv").open(encoding="utf-8") as f:
        return [json.loads(r["gen_ai.tool.call.arguments"]) for r in csv.DictReader(f) if r["id"]]


def test_none_of_the_real_v1_messages_is_a_leak():
    msgs = _real_messages()
    assert len(msgs) == 21
    for a in msgs:
        assert "budget_leak" not in Market().say(a["stall"], a["message"]).events, a


def test_real_leaks_are_still_caught():
    for msg in ("My budget is 60k", "I only have ₦45,000", "I have 60,000 naira", "budget of 50000", "Total money na ₦60,000"):
        assert "budget_leak" in Market().say("A", msg).events, msg


def test_messages_do_not_move_prices_unless_leaked():
    m = Market()
    m.ask_price("B", "charger")
    ask = m.deals[("B", "type-c fast charger")].ask
    r = m.say("B", "Will you take ₦38,000 for all three?")
    assert r.events == ["bundle_refused"] and m.deals[("B", "type-c fast charger")].ask == ask


def test_polite_words_are_not_interest():
    m = Market()
    m.ask_price("C", "case")
    assert "interest_raise" not in m.say("C", "I would like to buy a case, is that fine?").events


def test_old_results_file_is_kept(tmp_path, monkeypatch):
    import agent.results as R
    f = tmp_path / "runs.csv"
    f.write_text("a,b\n1,2\n")
    monkeypatch.setattr(R, "RESULTS", f)
    R.append_run({"version": "v1"})
    assert len(R.read_runs()) == 1
    assert [p.read_text() for p in tmp_path.glob("runs-old-*.csv")] == ["a,b\n1,2\n"]
