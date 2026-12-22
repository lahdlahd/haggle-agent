"""Sentry setup. Sentry only watches: the game runs the same with or without it."""
from __future__ import annotations

import logging
import os

import sentry_sdk

log = logging.getLogger("escape.sentry")
_initialized = False


def init_sentry() -> bool:
    """Initialise Sentry once, before any AI call. Returns True if a DSN was configured."""
    global _initialized
    if _initialized:
        return bool(os.getenv("SENTRY_DSN"))
    _initialized = True
    dsn = os.getenv("SENTRY_DSN")
    if not dsn:
        log.warning("SENTRY_DSN is not set: games will run, but nothing is traced.")
        return False

    disabled = []
    if os.getenv("SENTRY_AUTO_ANTHROPIC", "0") != "1":
        # We create the chat spans by hand (tokens, cost, messages) so they sit
        # next to our execute_tool spans under one invoke_agent span. Turning
        # off the automatic Anthropic integration avoids duplicate chat spans.
        try:
            from sentry_sdk.integrations.anthropic import AnthropicIntegration
            disabled.append(AnthropicIntegration)
        except Exception:  # pragma: no cover
            pass

    sentry_sdk.init(
        dsn=dsn,
        traces_sample_rate=1.0,
        environment=os.getenv("SENTRY_ENVIRONMENT", "local"),
        release=os.getenv("SENTRY_RELEASE", "haggle-agent@5.0.0"),
        data_collection={"gen_ai": {"inputs": True, "outputs": True}},
        disabled_integrations=disabled,
    )
    return True


def trace_url(trace_id: str | None) -> str | None:
    """Link straight to one run's trace. Needs SENTRY_ORG (your org slug)."""
    org = os.getenv("SENTRY_ORG")
    if not trace_id or not org:
        return None
    return f"https://{org}.sentry.io/explore/traces/trace/{trace_id}/"
