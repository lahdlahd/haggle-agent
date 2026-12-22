"""haggle-agent-v2: the fixed agent. Every fix has its own switch so you only
turn on what the v1 traces justify, and can measure each one alone.

    V2_FIXES=all                                  (default)
    V2_FIXES=clear_errors,state_summary           (any subset)

    stall_labels   tools accept "Stall A (Mama Tunde)", the name list_stalls prints
    clear_errors   errors say exactly what was wrong and what is valid
    state_summary  send a short state summary instead of the full history
    move_limit     tell the agent how many tool calls it has left
    no_human       say that nobody is there to answer questions
    ledger         note_price / read_ledger tools
    strategy       bargaining rules in the system prompt

    python -m agent.v2_fixed --model claude-haiku-5-5
"""
from __future__ import annotations

import os

from .core import AgentConfig

ALL_FIXES = ["stall_labels", "clear_errors", "state_summary", "move_limit", "no_human", "ledger", "strategy"]


def make_config(fixes: str | None = None) -> AgentConfig:
    raw = (fixes if fixes is not None else os.getenv("V2_FIXES", "all")).strip().lower()
    chosen = ALL_FIXES if raw in ("", "all") else [] if raw == "none" else [f.strip() for f in raw.split(",") if f.strip()]
    unknown = set(chosen) - set(ALL_FIXES)
    if unknown:
        raise ValueError(f"Unknown V2_FIXES: {sorted(unknown)}. Valid: {ALL_FIXES}")
    return AgentConfig(version="v2", full_history="state_summary" not in chosen,
                       clear_errors="clear_errors" in chosen, stall_labels="stall_labels" in chosen, ledger="ledger" in chosen, move_limit="move_limit" in chosen, no_human="no_human" in chosen,
                       strategy="strategy" in chosen, fixes=[f for f in ALL_FIXES if f in chosen])


def main() -> None:
    from .cli import run_cli
    run_cli(make_config())


if __name__ == "__main__":
    main()
