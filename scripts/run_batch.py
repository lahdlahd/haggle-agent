"""Run N games and append them to results/runs.csv, then print the v1 vs v2 table.

    python -m scripts.run_batch --version v1 --n 10
    python -m scripts.run_batch --version v2 --n 10 --fixes all
    python -m scripts.run_batch --version v2 --n 10 --fixes clear_errors      (one fix alone)
    python -m scripts.run_batch --summary                                     (table only)
"""
from __future__ import annotations

import argparse

from dotenv import load_dotenv

load_dotenv()

from agent.core import run_game  # noqa: E402
from agent.results import append_run, read_runs, summarize  # noqa: E402
from agent.v1_naive import CONFIG as V1  # noqa: E402
from agent.v2_fixed import make_config  # noqa: E402

CHEAP = {"claude-haiku-5-5", "mock-player"}


def print_summary(include_mock: bool = False) -> None:
    rows = summarize(read_runs(), include_mock=include_mock)
    if not rows:
        print("No runs yet.")
        return
    cols = ["version", "fixes", "model", "runs", "success", "avg_items_bought", "avg_overpay_naira", "avg_overpay_pct", "avg_tool_calls",
            "avg_total_tokens", "avg_max_input_tokens", "avg_cost_usd", "avg_duration_s", "avg_budget_leaks",
            "avg_broken_tool_calls", "avg_repeats", "avg_overbids", "avg_stale_offers", "avg_messages", "avg_bundle_asks", "avg_cut_off_replies", "avg_no_tool_replies", "avg_walk_aways", "avg_paid_first_ask", "avg_stalls_compared_avg"]
    print("| " + " | ".join(c.replace("avg_", "") for c in cols) + " |")
    print("|" + "---|" * len(cols))
    for r in rows:
        print("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", choices=["v1", "v2"], default="v1")
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--model", default="claude-haiku-5-5")
    ap.add_argument("--fixes", default="all", help="v2 only: all, or a comma list")
    ap.add_argument("--yes", action="store_true", help="skip the cost check for non-Haiku models")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--include-mock", action="store_true")
    a = ap.parse_args()
    if a.summary:
        print_summary(a.include_mock)
        return
    if a.model not in CHEAP and not a.yes:
        if input(f"{a.n} games on {a.model} cost more than Haiku. Type yes to continue: ").strip().lower() != "yes":
            return
    cfg = V1 if a.version == "v1" else make_config(a.fixes)
    for i in range(1, a.n + 1):
        r = run_game(cfg, a.model, run_number=i)
        append_run(r)
        print(f"[{i}/{a.n}] {r['summary']} calls={r['tool_calls']} tokens={r['total_tokens']:,} "
              f"cost=${r['cost_usd']:.4f} leaks={r['budget_leaks']} broken={r['broken_tool_calls']} "
              f"repeats={r['repeats']} {r.get('trace_url', '')}")
    print()
    print_summary(a.include_mock)


if __name__ == "__main__":
    main()
