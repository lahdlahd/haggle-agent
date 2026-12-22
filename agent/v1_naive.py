"""haggle-agent-v1: the naive agent. Full history every call, vague errors,
no bargaining guidance, no ledger. Built to show problems in Sentry.

    python -m agent.v1_naive --model claude-haiku-5-5
"""
from __future__ import annotations

from .core import AgentConfig

CONFIG = AgentConfig(version="v1", full_history=True, clear_errors=False, ledger=False, strategy=False, fixes=[])


def main() -> None:
    from .cli import run_cli
    run_cli(CONFIG)


if __name__ == "__main__":
    main()
