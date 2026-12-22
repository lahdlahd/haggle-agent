"""Play every setup in turn, N games each, and append to results/runs.csv.

    python -m scripts.run_ablation --n 20

The four setups take turns (v1, no advice, advice only, all fixes, v1, ...), so a slow
spell at the API affects them all equally. Games cut short by an API error are not
saved, because they say nothing about the agent.
"""
from __future__ import annotations

import argparse

from dotenv import load_dotenv

load_dotenv()

from agent.core import run_game  # noqa: E402
from agent.results import append_run  # noqa: E402
from agent.v1_naive import CONFIG as V1  # noqa: E402
from agent.v2_fixed import ALL_FIXES, make_config  # noqa: E402
from scripts.run_batch import CHEAP, print_summary  # noqa: E402


def setups():
    return [("v1", V1),
            ("no advice", make_config(",".join(f for f in ALL_FIXES if f != "strategy"))),
            ("advice only", make_config("strategy")),
            ("all fixes", make_config("all"))]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20, help="games per setup")
    ap.add_argument("--model", default="claude-haiku-5-5")
    ap.add_argument("--first", type=int, default=11, help="number of the first game")
    a = ap.parse_args()
    if a.model not in CHEAP:
        raise SystemExit("Use run_batch for bigger models: it asks before spending.")
    errors_in_a_row = 0
    for i in range(a.n):
        for name, cfg in setups():
            r = run_game(cfg, a.model, run_number=a.first + i)
            if r["end_reason"] == "model_error":
                errors_in_a_row += 1
                print(f"[{i + 1}/{a.n}] {name}: API error, not saved")
                if errors_in_a_row >= 3:
                    raise SystemExit("Three API errors in a row. Check your credit and key, then run again.")
                continue
            errors_in_a_row = 0
            append_run(r)
            print(f"[{i + 1}/{a.n}] {name}: {r['summary']} {r.get('trace_url', '')}", flush=True)
    print()
    print_summary()


if __name__ == "__main__":
    main()
