*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02)*

## What I Built

A small **log-audit agent** in Python (standard library only) that audits service logs for error/warning signatures. It plans, calls tools (`list_files`, `read_file`, `search_pattern`) over six real log files, and summarizes what it finds — and every step is traced: one trace per run, spans for the agent, each model call (with token usage), and each tool call.

Full disclosure on the setup: the agent runs offline at zero cost, so the "model" is a deterministic local planner, labelled `local-planner-v1` (`gen_ai.system = local-deterministic-planner`) in every span, and token counts are estimates (chars / 4, flagged `token_estimate: true`). The tools, files, and traces are real, and the span shape is exactly what a hosted LLM would produce: `gen_ai.invoke_agent` → `gen_ai.chat` / `gen_ai.execute_tool`, with `gen_ai.usage.input_tokens` / `output_tokens` attributes. Swapping in a real model changes one function, not the tracing.

One piece I built to be reusable: a **duplicate-call detector** over the trace. Every tool span carries a hash of its arguments; the analyzer groups spans by `tool_name:args_hash` and reports any group that ran more than once. That detector is what found the bug below.

## Demo

[DEMO_EMBED]

Run it yourself (no account, no API key, no network):

```bash
python3 run_demo.py                       # naive vs optimized + comparison
python3 -m unittest discover -s tests -v  # 6 tests
```

## Code

[REPO_URL]

Layout: `agent/tracing.py` (Tracer/Span, JSON export, duplicate-call analysis), `agent/tools.py` (real local tools, each wrapped in a tool span), `agent/planner.py` (local deterministic planner emitting model spans), `agent/audit_agent.py` (the agent, `naive` and `optimized` modes), `agent/sentry_adapter.py` (Sentry switch-on adapter).

## How I Traced My Agent with Sentry

The agent always produces a local trace; sending it to Sentry is one environment variable. The adapter initializes the SDK with `traces_sample_rate=1.0` and replays each run as a Sentry transaction whose child spans use Sentry's AI-monitoring ops and `gen_ai.*` attributes — the shape the AI Agents view renders:

```python
sentry_sdk.init(dsn=os.environ["SENTRY_DSN"], traces_sample_rate=1.0,
                send_default_pii=False)

with sentry_sdk.start_transaction(op="gen_ai.invoke_agent",
                                  name=trace["trace_name"]) as txn:
    for span in child_spans:
        op = "gen_ai.chat" if span.kind == "model" else "gen_ai.execute_tool"
        with txn.start_child(op=op, description=span.name) as child:
            for key, value in span.attributes.items():
                child.set_data(key, value)   # gen_ai.usage.*, tool name, args hash…
```

No DSN is hardcoded; without `SENTRY_DSN` the adapter is a printed no-op and the local JSON trace is still written. Both traces below were sent to a real Sentry project on 27 Dec 2026 and verified in Explore Traces: `log-audit-naive` (43 spans) and `log-audit-optimized` (15 spans).

## What the Traces Showed

The first version (`naive` mode) produced a correct audit. It also, invisibly, for 6 log files × 5 search patterns:

- called `list_files` **5 times** with identical arguments,
- read each of the 6 log files **5 times** — 30 `read_file` calls,
- read **674,455 bytes** from disk for 134,891 bytes of actual logs,
- pasted the full raw logs, duplicated once per search pattern, into the summarize model call: **~168,685 estimated input tokens** to summarize 1,099 matching lines.

None of that was visible in the final answer. In the trace it was unmissable: **28 duplicate tool-call spans** with identical argument hashes, and one model span whose input dwarfed everything else.

### The fix, measured by the same trace

List once, read each file once into a cache, search all patterns against the cache, and send the model only the matched lines. Identical findings (ERROR 235, WARN 461, timeout 110, connection refused 59, retry 234), before/after from the traces on the same input:

| metric | before | after | change |
|---|---|---|---|
| tool calls | 40 | 12 | 70% fewer |
| duplicate tool calls | 28 | 0 | eliminated |
| read_file calls | 30 | 6 | 80% fewer |
| bytes read from disk | 674,455 | 134,891 | 80% fewer |
| model calls | 2 | 2 | — |
| est. input tokens | 168,685 | 20,400 | 87.9% fewer |
| est. output tokens | 62 | 62 | — |

(Counts and token estimates are deterministic for the seeded sample logs; wall time also dropped, roughly 12 ms → 9 ms in the Sentry run, but that varies per run so I don't lean on it.)

### Takeaway

Agent waste hides in the loop, not the answer. Re-fetching context you already hold costs tool calls, latency, and — once a real model is in the loop — real token money, and only the trace makes it visible. Duplicate spans with identical arguments are the first thing I'll check in any agent trace from now on, which is why the duplicate-call detector stays in the codebase as a regression check: if a future change reintroduces a repeated call, the trace analysis fails loudly instead of the bill arriving quietly.

## Traces and Screenshots

The naive trace in Sentry Explore Traces — 43 spans, the repeated `list_files` / `read_file` pattern is the bug:

![log-audit-naive trace in Sentry](IMG_NAIVE)

The optimized trace — same findings, 15 spans:

![log-audit-optimized trace in Sentry](IMG_OPTIMIZED)

A `gen_ai.chat` span detail with its `gen_ai.usage.*` token attributes:

![gen_ai.chat span detail](IMG_CHAT)

## Bonus

**Wasted tokens, found by the trace.** The duplicate tool calls were only half the waste: because the naive loop pasted the full raw logs into the summarize model call once per search pattern, that single span carried an estimated 168,685 input tokens to summarize 1,099 matching lines. After the fix — cache the files, send only matched lines — the same span carries an estimated 20,400 input tokens for identical findings: 87.9% of the input tokens were pure waste, and nothing in the final answer hinted at it. The duplicate-call detector now runs as a regression check so the waste cannot silently come back.
