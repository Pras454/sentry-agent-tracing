"""Sentry adapter — ready to switch on, inert until then.

Behaviour:
  - No SENTRY_DSN in the environment  -> no-op (returns False).
  - DSN set but `sentry_sdk` not installed -> no-op with a clear message
    (install with: pip install sentry-sdk). Nothing is downloaded here.
  - DSN set and SDK present -> initialises Sentry with tracing enabled
    and replays a finished local trace as one transaction whose child
    spans use Sentry AI-monitoring ops/attributes:
        model span -> op "gen_ai.chat",         gen_ai.* attributes
        tool span  -> op "gen_ai.execute_tool", gen_ai.tool.name
    That is the shape Sentry's Agent Tracing / AI Agents view renders.

No DSN is hardcoded anywhere; it must come from the environment
(SENTRY_DSN) after the Sentry account exists.
"""
from __future__ import annotations

import os


def sentry_available() -> tuple[bool, str]:
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn:
        return False, "SENTRY_DSN not set: running with local trace export only."
    try:
        import sentry_sdk  # noqa: F401
    except ImportError:
        return False, ("SENTRY_DSN is set but sentry-sdk is not installed; "
                       "run: pip install sentry-sdk")
    return True, "Sentry SDK present and SENTRY_DSN set."


def init_sentry() -> bool:
    ok, reason = sentry_available()
    if not ok:
        print(f"[sentry-adapter] no-op: {reason}")
        return False
    import sentry_sdk

    sentry_sdk.init(
        dsn=os.environ["SENTRY_DSN"],
        traces_sample_rate=1.0,
        send_default_pii=False,
    )
    print("[sentry-adapter] Sentry initialised (traces_sample_rate=1.0).")
    return True


def send_trace(trace: dict) -> bool:
    """Replay a local trace dict (Tracer.to_dict()) into Sentry.

    Returns False (no-op) when Sentry is not configured. Durations are
    preserved by offsetting span start/end from the local trace clock.
    """
    ok, reason = sentry_available()
    if not ok:
        print(f"[sentry-adapter] send skipped: {reason}")
        return False
    import sentry_sdk
    from datetime import datetime, timedelta, timezone

    spans = trace["spans"]
    root = next(s for s in spans if s["kind"] == "agent")
    base = datetime.now(timezone.utc) - timedelta(
        milliseconds=root["end_ms"] or 0
    )

    def ts(ms: float) -> datetime:
        return base + timedelta(milliseconds=ms)

    with sentry_sdk.start_transaction(
        op="gen_ai.invoke_agent",
        name=trace["trace_name"],
        start_timestamp=ts(root["start_ms"]),
    ) as txn:
        txn.set_data("agent.mode", root["attributes"].get("agent.mode"))
        for s in spans:
            if s["kind"] == "agent":
                continue
            op = "gen_ai.chat" if s["kind"] == "model" else "gen_ai.execute_tool"
            with txn.start_child(
                op=op, description=s["name"], start_timestamp=ts(s["start_ms"])
            ) as child:
                for key, value in s["attributes"].items():
                    child.set_data(key, value)
                if s["kind"] == "tool":
                    child.set_data("gen_ai.tool.name", s["name"])
                child.finish(end_timestamp=ts(s["end_ms"] or s["start_ms"]))
        txn.finish(end_timestamp=ts(root["end_ms"] or root["start_ms"]))
    print(f"[sentry-adapter] trace '{trace['trace_name']}' sent to Sentry.")
    return True
