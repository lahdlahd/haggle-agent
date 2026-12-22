"""results/runs.csv: one row per run. Every number in the post comes from here or from Sentry."""
from __future__ import annotations

import csv
import os
from datetime import datetime, timezone
from pathlib import Path

RESULTS = Path(os.getenv("RESULTS_CSV", Path(__file__).resolve().parent.parent / "results" / "runs.csv"))

COLUMNS = ["timestamp", "run_id", "build", "version", "fixes", "model", "run_number", "success", "end_reason",
           "items_bought", "total_paid", "fair_of_bought", "overpay_naira", "overpay_pct", "wallet_left",
           "tool_calls", "model_calls", "input_tokens", "output_tokens", "total_tokens", "max_input_tokens",
           "cost_usd", "duration_s", "broken_tool_calls", "repeats", "budget_leaks", "interest_raises",
           "overbids", "stale_offers", "paid_first_ask", "lowballs", "walk_aways", "stalls_closed", "stalls_compared_avg",
           "messages", "bundle_asks", "cut_off_replies", "no_tool_replies", "trace_id", "trace_url"]


def append_run(r: dict) -> None:
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    if RESULTS.exists():  # an older build wrote different columns: keep that file, start a new one
        with RESULTS.open(encoding="utf-8") as f:
            header = next(csv.reader(f), [])
        if header != COLUMNS:
            old = RESULTS.with_name(f"runs-old-{datetime.now():%Y%m%d-%H%M%S}.csv")
            RESULTS.rename(old)
            print(f"Older results moved to {old.name}")
    new = not RESULTS.exists()
    row = {c: r.get(c, "") for c in COLUMNS}
    row["timestamp"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with RESULTS.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        if new:
            w.writeheader()
        w.writerow(row)


def read_runs() -> list[dict]:
    if not RESULTS.exists():
        return []
    with RESULTS.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


NUMERIC = ["items_bought", "overpay_naira", "overpay_pct", "tool_calls", "total_tokens", "max_input_tokens", "cost_usd",
           "duration_s", "broken_tool_calls", "repeats", "budget_leaks", "overbids", "stale_offers", "messages", "bundle_asks", "cut_off_replies", "no_tool_replies", "walk_aways", "paid_first_ask",
           "stalls_compared_avg"]


def summarize(rows: list[dict], include_mock: bool = False) -> list[dict]:
    """Averages per (version, fixes, model). Mock runs are left out unless asked."""
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        if r["model"] == "mock-player" and not include_mock:
            continue
        groups.setdefault((r["version"], r["fixes"] or "none", r["model"]), []).append(r)
    out = []
    for (v, fixes, model), rs in sorted(groups.items()):
        row = {"version": v, "fixes": fixes, "model": model, "runs": len(rs),
               "success": f"{sum(r['success'] == 'True' for r in rs)}/{len(rs)}"}
        for k in NUMERIC:
            vals = [float(r[k]) for r in rs if r.get(k) not in ("", None)]
            row[f"avg_{k}"] = round(sum(vals) / len(vals), 4 if k == "cost_usd" else 1) if vals else ""
        out.append(row)
    return out
