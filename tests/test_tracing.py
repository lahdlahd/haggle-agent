"""Checks the span tree Sentry receives, using the mock player and a transport
that records envelopes instead of sending them."""
import json

import sentry_sdk
from sentry_sdk.transport import Transport

import agent.sentry_setup as ss
from agent.core import run_game
from agent.v1_naive import CONFIG as V1
from agent.v2_fixed import make_config

CAPTURED = []


class Capture(Transport):
    def capture_envelope(self, envelope):
        CAPTURED.append(envelope)

    def flush(self, *a, **k):
        pass


def _spans():
    spans = []
    for env in CAPTURED:
        for item in env.items:
            payload = item.payload.json if item.payload.json is not None else json.loads(item.payload.get_bytes() or b"null")
            if isinstance(payload, dict) and "items" in payload:
                spans += payload["items"]
    return spans


def _attr(span, key):
    a = span.get("attributes", {}).get(key)
    return a.get("value") if isinstance(a, dict) else a


def setup_module(_):
    sentry_sdk.init(dsn="https://public@o1.ingest.sentry.io/1", traces_sample_rate=1.0, transport=Capture,
                    data_collection={"gen_ai": {"inputs": True, "outputs": True}})
    ss._initialized = True


def test_span_tree_v1():
    CAPTURED.clear()
    r = run_game(V1, "mock-player", run_number=1, seed=3)
    sentry_sdk.flush()
    spans = [sp for sp in _spans() if sp.get("trace_id") == r["trace_id"]]
    ops = [_attr(sp, "sentry.op") for sp in spans]
    assert ops.count("gen_ai.invoke_agent") == 1
    assert ops.count("gen_ai.chat") == r["model_calls"]
    assert ops.count("gen_ai.execute_tool") == r["tool_calls"]
    root = next(sp for sp in spans if _attr(sp, "sentry.op") == "gen_ai.invoke_agent")
    assert root["name"] == "invoke_agent haggle-agent-v1"
    chats = [sp for sp in spans if _attr(sp, "sentry.op") == "gen_ai.chat"]
    assert all(_attr(c, "gen_ai.usage.input_tokens") > 0 for c in chats)
    assert all(_attr(c, "gen_ai.conversation.id", ) == f"haggle-run-{r['run_id']}" for c in chats)
    tools = [sp for sp in spans if _attr(sp, "sentry.op") == "gen_ai.execute_tool"]
    assert all(_attr(t, "gen_ai.tool.call.arguments") is not None for t in tools)
    assert all(sp.get("parent_span_id") == root["span_id"] for sp in chats + tools)
    # v1 resends history: input tokens grow
    toks = [_attr(c, "gen_ai.usage.input_tokens") for c in chats]
    assert toks[-1] > toks[0]
    print("\nv1 mock:", r["summary"], "| spans:", len(spans), "| broken:", r["broken_tool_calls"],
          "| leaks:", r["budget_leaks"], "| tokens first/last:", toks[0], toks[-1])


def test_broken_calls_marked_error():
    CAPTURED.clear()
    r = run_game(V1, "mock-player", run_number=2, seed=11)
    sentry_sdk.flush()
    spans = [sp for sp in _spans() if sp.get("trace_id") == r["trace_id"]]
    errs = [sp for sp in spans if _attr(sp, "sentry.op") == "gen_ai.execute_tool" and sp.get("status") == "error"]
    assert len(errs) == r["broken_tool_calls"]


def test_v2_summary_keeps_tokens_flat():
    CAPTURED.clear()
    r = run_game(make_config("all"), "mock-player", run_number=1, seed=3)
    sentry_sdk.flush()
    spans = [sp for sp in _spans() if sp.get("trace_id") == r["trace_id"]]
    chats = [sp for sp in spans if _attr(sp, "sentry.op") == "gen_ai.chat"]
    toks = [_attr(c, "gen_ai.usage.input_tokens") for c in chats]
    assert max(toks) < 3 * toks[0]
    print("\nv2 mock:", r["summary"], "| tokens first/max:", toks[0], max(toks))


def _sent(cfg):
    """Everything the model is shown on its second call."""
    import agent.core as core
    from agent.players import MockPlayer
    seen = []

    class Spy(MockPlayer):
        def chat(self, system, tools, messages, max_tokens):
            seen.append(system + json.dumps(messages))
            return super().chat(system, tools, messages, max_tokens)

    orig = core.make_player
    core.make_player = lambda model, seed=0: Spy(seed)
    try:
        core.run_game(cfg, "mock-player")
    finally:
        core.make_player = orig
    return seen[1]


def test_v1_never_hears_about_the_limit():
    assert "Tool calls left" not in _sent(V1)


def test_move_limit_shown_with_and_without_history():
    for fixes in ("move_limit", "move_limit,state_summary"):
        assert "Tool calls left: 59 of 60." in _sent(make_config(fixes))


def test_no_human_line_is_v2_only():
    assert "shopping alone" not in _sent(V1)
    assert "shopping alone" in _sent(make_config("no_human"))
