"""Local web app: watch the agent haggle live, run batches, see results.

    uvicorn app.server:app --port 8000
"""
from __future__ import annotations

import json
import os
import queue
import threading
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, HTTPException, Query  # noqa: E402
from fastapi.responses import FileResponse, StreamingResponse  # noqa: E402

from agent.core import run_game  # noqa: E402
from agent.results import append_run, read_runs, summarize  # noqa: E402
from agent.sentry_setup import init_sentry  # noqa: E402
from agent.v1_naive import CONFIG as V1  # noqa: E402
from agent.v2_fixed import ALL_FIXES, make_config  # noqa: E402
from market import config as MC  # noqa: E402

app = FastAPI(title="Haggle Agent")
STATIC = Path(__file__).parent / "static"
MODELS = ["claude-haiku-5-5", "claude-sonnet-5-5", "mock-player"]
CHEAP = {"claude-haiku-5-5", "mock-player"}
_busy = threading.Lock()

init_sentry()


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/config")
def config():
    return {"models": MODELS, "fixes": ALL_FIXES, "budget": MC.BUDGET, "items": MC.ITEMS,
            "stalls": {k: {"name": v["name"], "sells": v["sells"]} for k, v in MC.STALLS.items()},
            "max_tool_calls": MC.MAX_TOOL_CALLS,
            "sentry": bool(os.getenv("SENTRY_DSN")), "sentry_org": bool(os.getenv("SENTRY_ORG")),
            "anthropic": bool(os.getenv("ANTHROPIC_API_KEY"))}


@app.get("/api/results")
def results(include_mock: bool = False):
    rows = read_runs()
    if not include_mock:
        rows = [r for r in rows if r["model"] != "mock-player"]
    return {"runs": rows[-200:], "summary": summarize(rows, include_mock=include_mock)}


def _cfg(version: str, fixes: str):
    if version == "v1":
        return V1
    if version == "v2":
        return make_config(fixes or "all")
    raise HTTPException(400, "version must be v1 or v2")


def _stream(version: str, model: str, fixes: str, n: int):
    if model not in MODELS:
        raise HTTPException(400, f"model must be one of {MODELS}")
    cfg = _cfg(version, fixes)
    if not _busy.acquire(blocking=False):
        raise HTTPException(409, "A run is already in progress.")
    q: queue.Queue = queue.Queue()

    def worker():
        try:
            for i in range(1, n + 1):
                q.put({"type": "batch", "index": i, "total": n})
                result = run_game(cfg, model, run_number=i, on_event=q.put)
                append_run(result)
        except Exception as exc:  # surface errors to the page
            q.put({"type": "error", "message": str(exc)})
        finally:
            q.put({"type": "done"})
            _busy.release()

    threading.Thread(target=worker, daemon=True).start()

    def gen():
        while True:
            e = q.get()
            yield f"data: {json.dumps(e, ensure_ascii=False, default=str)}\n\n"
            if e["type"] == "done":
                break

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/run")
def run(version: str = "v1", model: str = "claude-haiku-5-5", fixes: str = "all"):
    return _stream(version, model, fixes, 1)


@app.get("/api/batch")
def batch(version: str = "v1", model: str = "claude-haiku-5-5", fixes: str = "all",
          n: int = Query(10, ge=1, le=20), confirm_spend: bool = False):
    if model not in CHEAP and not confirm_spend:
        raise HTTPException(400, "Batches on this model cost more. Confirm the spend first.")
    return _stream(version, model, fixes, n)
