# Log-Audit Agent with Agent Tracing (offline prototype)

A small Python (stdlib-only) agent that audits local service logs, fully
instrumented with structured tracing: one trace per run, spans for the
agent, each model call, and each tool call, with token-usage estimates.
Built for the DEV **Sentry Agent Tracing Challenge** (3 × $1,000, due
28 Dec 2026 14:59 WIB). The agent itself runs offline at zero cost;
its traces are sent to a real Sentry project (see below).

## Honest scope

- The "model" is a deterministic **local planner**
  (`agent/planner.py`, labelled `local-planner-v1` /
  `gen_ai.system = local-deterministic-planner` in every span). It is a
  stand-in so the tracing shape is real and measurable before a hosted
  LLM is wired in. Token counts are **estimates** (chars / 4) and are
  flagged `token_estimate: true` in span attributes.
- Tool calls are real: `list_files`, `read_file`, `search_pattern`
  operate on real files in `sample_logs/` (deterministic, seeded;
  regenerate with `python3 make_sample_logs.py`).
- Sentry **is** connected: on 27 Dec 2026 both traces
  (`log-audit-naive`, 43 spans, and `log-audit-optimized`, 15 spans)
  were sent to a real Sentry project and verified in Explore Traces.
  `agent/sentry_adapter.py` does this with `SENTRY_DSN` set in the
  environment and `sentry-sdk` 2.x installed
  (`pip install "sentry-sdk>=2,<3"`): it initialises Sentry
  (`traces_sample_rate=1.0`) and replays each local trace as a Sentry
  transaction with `gen_ai.invoke_agent` / `gen_ai.chat` /
  `gen_ai.execute_tool` spans and `gen_ai.*` attributes. Without a DSN
  or the SDK it is a printed no-op. No DSN is hardcoded.

## Run

```bash
python3 run_demo.py                      # naive vs optimized + comparison
python3 -m unittest discover -s tests -v # 6 tests
```

Outputs: `traces/trace-naive.json`, `traces/trace-optimized.json`,
`traces/comparison.json`.

## The debugging finding (from the trace, not guessed)

The first version (`naive` mode) answered correctly but wastefully. Its
trace showed, for 6 log files × 5 search patterns:

- **28 duplicate tool calls**: `list_files` ran 5× with identical args;
  each `read_file` ran 5× (30 reads of 6 files).
- **674,455 bytes read from disk** for 134,891 bytes of actual logs.
- **~168,685 estimated input tokens** in the summarize model call,
  because the full raw logs (duplicated once per pattern) were pasted
  into the model context.

Fix (`optimized` mode): list once, read each file once into a cache,
search all patterns against the cache, send the model only matched
lines. Same findings (ERROR 235, WARN 461, timeout 110,
connection refused 59, retry 234), measured on the same input:

| metric | naive | optimized | change |
|---|---|---|---|
| tool calls | 40 | 12 | 70.0% fewer |
| duplicate tool calls | 28 | 0 | 100% fewer |
| read_file calls | 30 | 6 | 80.0% fewer |
| bytes read from disk | 674,455 | 134,891 | 80.0% fewer |
| model calls | 2 | 2 | — |
| est. input tokens | 168,685 | 20,400 | 87.9% fewer |
| est. output tokens | 62 | 62 | — |
| wall time (one run) | 7.844 ms | 3.603 ms | 54.1% fewer |

Wall time varies per run; counts and token estimates are deterministic
for the seeded sample logs. The lesson the trace taught: in an agent
loop, *re-fetching context you already have* is invisible in the final
answer and obvious in the trace — duplicate spans with identical
argument hashes are the tell.

## Layout

- `agent/tracing.py` — Tracer/Span, JSON export, duplicate-call analysis
- `agent/tools.py` — real local tools, each wrapped in a tool span
- `agent/planner.py` — local deterministic planner (model spans)
- `agent/audit_agent.py` — the agent, `naive` and `optimized` modes
- `agent/sentry_adapter.py` — Sentry switch-on adapter (no-op offline)
- `run_demo.py`, `make_sample_logs.py`, `tests/test_agent.py`
- `WRITEUP_DEV_DRAFT.md` — draft DEV submission post (screenshot pending)
