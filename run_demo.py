"""Run the audit agent in naive and optimized mode; compare traces.

Usage: python3 run_demo.py
Writes traces/trace-naive.json, traces/trace-optimized.json and
traces/comparison.json. If SENTRY_DSN is set and sentry-sdk installed,
both traces are also sent to Sentry (see agent/sentry_adapter.py);
otherwise that step is a printed no-op.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agent.audit_agent import run_audit
from agent.sentry_adapter import init_sentry, send_trace
import make_sample_logs

HERE = os.path.dirname(os.path.abspath(__file__))


def main() -> int:
    log_dir = os.path.join(HERE, "sample_logs")
    if not os.listdir(log_dir):
        make_sample_logs.make(log_dir)
    os.makedirs(os.path.join(HERE, "traces"), exist_ok=True)
    init_sentry()

    summaries = {}
    for mode in ("naive", "optimized"):
        result, tracer = run_audit(log_dir, mode)
        data = tracer.export_json(
            os.path.join(HERE, "traces", f"trace-{mode}.json"))
        summaries[mode] = {**data["summary"], "hit_counts": result["hit_counts"]}
        send_trace(data)
        print(f"\n=== {mode} ===")
        print(result["report"])

    n, o = summaries["naive"], summaries["optimized"]
    assert n["hit_counts"] == o["hit_counts"], "findings differ between modes!"

    def pct(a, b):
        return f"{(1 - b / a) * 100:.1f}% fewer" if a else "n/a"

    rows = [
        ("tool calls", n["tool_calls"], o["tool_calls"]),
        ("duplicate tool calls", n["duplicate_tool_call_count"],
         o["duplicate_tool_call_count"]),
        ("read_file calls", n["tool_calls_by_name"].get("read_file", 0),
         o["tool_calls_by_name"].get("read_file", 0)),
        ("bytes read from disk", n["bytes_read"], o["bytes_read"]),
        ("model calls", n["model_calls"], o["model_calls"]),
        ("est. input tokens", n["est_input_tokens"], o["est_input_tokens"]),
        ("est. output tokens", n["est_output_tokens"], o["est_output_tokens"]),
        ("wall time (ms)", n["duration_ms"], o["duration_ms"]),
    ]
    print("\n=== trace comparison (same findings both modes) ===")
    print(f"{'metric':<26}{'naive':>14}{'optimized':>14}  change")
    for label, a, b in rows:
        print(f"{label:<26}{a:>14}{b:>14}  {pct(a, b) if isinstance(a,(int,float)) and a else ''}")

    with open(os.path.join(HERE, "traces", "comparison.json"), "w") as fh:
        json.dump(summaries, fh, indent=2)
    print("\nTraces written to traces/trace-naive.json, "
          "traces/trace-optimized.json, traces/comparison.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
