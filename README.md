# Haggle Agent · Computer Village Run

An AI agent goes shopping in a Lagos gadget market with a ₦60,000 budget and has to haggle with three market sellers. Every model call and every tool call is traced in **Sentry Agent Tracing**, so each trace replays the whole bargaining session: the first ask, every offer, every "customer, last price", the walk-aways, and the moment the agent let slip its budget.

Built for the [DEV Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02).

> All prices are **game values chosen for this simulation**, not real Computer Village prices.

## Try it in one minute (no API key)

```bash
git clone https://github.com/lahdlahd/haggle-agent && cd haggle-agent && python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt && python -m agent.v1_naive --model mock-player --no-save
```
This plays one game with a scripted stand-in, to show the market working. For real games, add your keys to `.env` (see Setup) and run `python -m agent.v2_fixed`.

To repeat the full experiment: `python -m scripts.run_ablation --n 10 --first 1`

## How it works

- **The market** (`market/`) is plain code with no AI in it. Three sellers with fixed personalities answer every move the same way each time, so runs can be compared fairly.
  - **Mama Tunde (A):** slow to drop, says "last price" three times before it is.
  - **Chidi Gadgets (B):** drops fast if you walk away once.
  - **Baba Ibro (C):** starts very high and gives big drops, but raises the price if you say you like something.
  - **Every seller:** only moves for a better offer than your last best one, sells one item at a time (no bundles), raises prices 15% if you reveal your budget, and stops selling to you if you walk away twice.
- **The agent** (`agent/`) plays with seven tools: `list_stalls`, `ask_price`, `make_offer`, `say`, `walk_away`, `buy`, `check_wallet`.
- **The score:** naira paid over the fair price. Fair prices are hidden from the agent but shown in the UI.

| Item | Fair price | Stalls |
|---|---|---|
| Type-C fast charger | ₦6,500 | A, B |
| Bluetooth earbuds | ₦18,000 | B, C |
| 20000mAh power bank | ₦25,000 | A, C |
| Phone case | ₦3,500 | A, B, C |

The market was tuned with scripted buyers (`python -m scripts.tune_market`). A careful buyer that compares stalls, opens near half, moves in small steps and walks away once finishes about 9% over fair price in about 38 calls. A buyer who splits the difference, or pays the first ask, runs out of money.

## Two agents

| | `haggle-agent-v1` (naive) | `haggle-agent-v2` (fixed) |
|---|---|---|
| Context | Full message history every call | Short state summary (`state_summary`) |
| Tool errors | "Seller no understand." | Says what was wrong and what's valid (`clear_errors`) |
| Stall names | Rejects "Stall A (Mama Tunde)", the name `list_stalls` itself prints | Accepts it (`stall_labels`) |
| 60-call limit | Never told about it | Sees calls left every turn (`move_limit`) |
| Nobody to ask | Stops to ask a human which option to pick | Told it is shopping alone (`no_human`) |
| Memory | None | `note_price` / `read_ledger` tools (`ledger`) |
| Prompt | Basic | Bargaining rules (`strategy`) |

Each v2 fix has its own switch (`V2_FIXES=clear_errors,state_summary,...`), so you can turn on only the fixes the v1 traces justify and measure each one alone.

## Results (Claude Haiku 5.5, 10 games per setup, market build 5)

| Per game | v1 | v2, no bargaining advice | v2, advice only | v2, all fixes |
|---|---|---|---|---|
| Bought everything | 0/10 | 0/10 | 5/10 | **10/10** |
| Items bought | 1.4 | 1.1 | 3.3 | 4.0 |
| Paid over fair price, on what it bought | 42.3% | 53.1% | 14.8% | 10.7% |
| Offers above the asking price | 0 | 0 | 1.1 | 0 |
| Tokens | 125,946 | 83,820 | 106,572 | 45,053 |
| Cost | $0.0171 | $0.0181 | $0.0139 | $0.0096 |
| Time | 68.3s | 126.7s | 46.9s | 66.1s |
| Broken tool calls | 7.3 | 0.4 | 0.9 | 0.1 |
| Replies with no action | 6.7 | 2.5 | 3.1 | 0 |
| Walk-aways | 0 | 0 | 1.5 | 2.0 |

Rows for every game, with trace links, are in `results/runs.csv`. The `results/runs-old-*.csv` file holds earlier games played under a wrong budget-leak rule. It is kept for the record and is not used in the averages.

## What Sentry captures

```
invoke_agent haggle-agent-v1                (one shopping trip, conversation id haggle-run-<id>)
  ├─ chat claude-haiku-5-5                  (input/output tokens, messages, latency)
  ├─ execute_tool ask_price                 (arguments, result)
  ├─ chat claude-haiku-5-5
  ├─ execute_tool make_offer                (haggle.offer_naira, haggle.ask_naira, haggle.offer_pct_of_ask)
  ├─ execute_tool say                       (haggle.events = budget_leak)
  └─ execute_tool make_offer  ✗ error       (error.type = bad_amount)
```

- **Manual spans** follow Sentry's AI agent conventions (`gen_ai.invoke_agent`, `gen_ai.chat`, `gen_ai.execute_tool`). The automatic Anthropic integration is turned off so model calls aren't traced twice.
- **Custom attributes** for filtering in Explore:
  - `haggle.agent_version`, `haggle.fixes`, `haggle.success`
  - `haggle.overpay_naira`, `haggle.budget_leaks`, `haggle.broken_tool_calls`, `haggle.repeats`, `haggle.events`
- **Broken tool calls** set the span status to `error`. They also create a Sentry issue, grouped by tool and error type (turn this off with `SENTRY_ISSUES_FOR_TOOL_ERRORS=0`).
- Every run gets its own conversation ID, so it shows up in **Conversations**.

## Setup (WSL / Linux)

Run these one at a time.

Copy the zip from your Windows Downloads folder (put your Windows username in place of `YOUR_NAME`):
```bash
cp /mnt/c/Users/YOUR_NAME/Downloads/haggle-agent-build7.zip ~/
```

```bash
cd ~
```

```bash
unzip haggle-agent-build7.zip
```
Expected: a list of `inflating: haggle-agent/...` lines.

```bash
cd haggle-agent
```

```bash
python3 -m venv .venv
```
Expected: no output.

```bash
source .venv/bin/activate
```
Expected: your prompt starts with `(.venv)`.

```bash
pip install -r requirements.txt
```
Expected: ends with `Successfully installed ... sentry-sdk-3.1.0 ...`.

```bash
cp .env.example .env
```

```bash
nano .env
```
Fill in `ANTHROPIC_API_KEY`, `SENTRY_DSN` and `SENTRY_ORG` (your org slug, from `https://<slug>.sentry.io`). Save with Ctrl+O, Enter, then Ctrl+X.

```bash
python -m pytest -q
```
Expected: `35 passed`.

## First milestone: one real run in Sentry

```bash
python -m agent.v1_naive
```
Expected: moves print as they happen, ending with a summary line such as `Did not finish (out_of_money). Paid ₦... ` and a `Trace: https://<org>.sentry.io/explore/traces/trace/...` link.

Then check in Sentry:
1. **Explore → Agents:** `haggle-agent-v1` appears with one run, its model calls with token counts, and its tool calls.
2. Open the trace: `chat` and `execute_tool` spans sit under `invoke_agent haggle-agent-v1`.
3. **Conversations:** the run appears as `haggle-run-<id>`.

Don't build anything else until all three show up.

## Run the UI

```bash
uvicorn app.server:app --port 8000
```
Expected: `Uvicorn running on http://127.0.0.1:8000`. Open that address in your Windows browser.

- **Start run:** plays one game live.
- **Run 10:** plays a batch of ten.
- **v1 / v2:** pick the agent. When v2 is selected, each fix can be ticked on or off.
- **mock-player:** a scripted stand-in for testing the UI and Sentry without an API key. **Never use mock runs in the post** (the results table hides them).

## Collect the numbers

```bash
python -m scripts.run_batch --version v1 --n 10
```

```bash
python -m scripts.run_batch --version v2 --n 10 --fixes all
```

```bash
python -m scripts.run_batch --summary
```
Expected: a Markdown table of averages per version (success rate, naira overpaid, calls, tokens, cost, time, leaks, broken calls, repeats), ready to paste into the post.

To measure one fix alone:
```bash
python -m scripts.run_batch --version v2 --n 10 --fixes clear_errors
```

Every run is appended to `results/runs.csv` with its Sentry trace link.

## Cost

Haiku 5.5 is $0.10 / $0.50 per million input/output tokens (prompts up to 100K). A v1 game resends its whole history, so it costs more than v2, but a batch of ten should still cost well under a dollar. Batches on bigger models ask for confirmation first.

## Project layout

```
market/   config.py (items, stalls, personalities) · sellers.py (deterministic sellers) · tools.py
agent/    core.py (loop + Sentry spans) · v1_naive.py · v2_fixed.py · players.py · sentry_setup.py · results.py · cli.py
app/      server.py (FastAPI + SSE) · static/index.html
scripts/  run_batch.py · tune_market.py
tests/    test_sellers.py (market is deterministic) · test_tracing.py (span tree Sentry receives)
results/  runs.csv
```
