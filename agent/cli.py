"""Run one game in the terminal and print each move."""
from __future__ import annotations

import argparse
import json
import os

from dotenv import load_dotenv

from .core import AgentConfig, run_game
from .results import append_run


def _print(e: dict) -> None:
    t = e["type"]
    if t == "start":
        print(f"\n=== {e['version']} · {e['model']} · run {e['run_number']} ===")
        if e["trace_url"]:
            print(f"Trace: {e['trace_url']}")
        if not os.getenv("SENTRY_DSN"):
            print("!! SENTRY_DSN is not set in .env: this run is NOT being traced.")
        elif not e["trace_url"]:
            print("!! SENTRY_ORG is not set in .env: the run is traced, but there is no link to it.")
    elif t == "move":
        flag = " ✗" if not e["ok"] else ""
        flag += " 🔁" if e["repeat"] else ""
        flag += " ⚠ BUDGET LEAK" if "budget_leak" in e["events"] else ""
        print(f"#{e['n']:>2} {e['tool']}({json.dumps(e['args'], ensure_ascii=False)}){flag}\n     → {e['result']}")
    elif t == "error":
        print("ERROR:", e["message"])
    elif t == "end":
        r = e["result"]
        print(f"\n{r['summary']}\n tool calls {r['tool_calls']} · tokens {r['total_tokens']:,} · "
              f"cost ${r['cost_usd']:.4f} · {r['duration_s']}s · broken {r['broken_tool_calls']} · "
              f"repeats {r['repeats']} · leaks {r['budget_leaks']}")


def run_cli(cfg: AgentConfig) -> None:
    load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="claude-haiku-5-5")
    ap.add_argument("--run-number", type=int, default=1)
    ap.add_argument("--no-save", action="store_true")
    a = ap.parse_args()
    result = run_game(cfg, a.model, run_number=a.run_number, on_event=_print)
    if not a.no_save:
        append_run(result)
