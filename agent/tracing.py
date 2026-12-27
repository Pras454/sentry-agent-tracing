"""Structured local tracing for the audit agent.

Stdlib only. Every agent run produces one trace: a tree of spans
(agent -> model calls / tool calls). The trace is exported as JSON so it
can be inspected offline, and the same span data is what the Sentry
adapter (sentry_adapter.py) maps onto Sentry transactions/spans once a
real DSN exists.

Span kinds follow the shape Sentry's AI Agent Monitoring expects:
  - "agent"  : the whole run (root span)
  - "model"  : one planner/model invocation (op: gen_ai.chat)
  - "tool"   : one tool execution        (op: gen_ai.execute_tool)
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field, asdict


def args_hash(args: dict) -> str:
    """Stable short hash of tool arguments, used to spot duplicate calls."""
    blob = json.dumps(args, sort_keys=True, default=str).encode()
    return hashlib.sha256(blob).hexdigest()[:12]


@dataclass
class Span:
    span_id: str
    parent_id: str | None
    name: str
    kind: str  # "agent" | "model" | "tool"
    start_ms: float
    end_ms: float | None = None
    status: str = "ok"
    attributes: dict = field(default_factory=dict)

    @property
    def duration_ms(self) -> float:
        if self.end_ms is None:
            return 0.0
        return round(self.end_ms - self.start_ms, 3)


class Tracer:
    def __init__(self, trace_name: str):
        self.trace_id = uuid.uuid4().hex
        self.trace_name = trace_name
        self.spans: list[Span] = []
        self._stack: list[Span] = []
        self._t0 = time.perf_counter()

    def _now_ms(self) -> float:
        return round((time.perf_counter() - self._t0) * 1000, 3)

    @contextmanager
    def span(self, name: str, kind: str, attributes: dict | None = None):
        parent = self._stack[-1] if self._stack else None
        s = Span(
            span_id=uuid.uuid4().hex[:16],
            parent_id=parent.span_id if parent else None,
            name=name,
            kind=kind,
            start_ms=self._now_ms(),
            attributes=dict(attributes or {}),
        )
        self.spans.append(s)
        self._stack.append(s)
        try:
            yield s
        except Exception as exc:  # record, then re-raise: never swallow
            s.status = "error"
            s.attributes["error.type"] = type(exc).__name__
            s.attributes["error.message"] = str(exc)[:300]
            raise
        finally:
            s.end_ms = self._now_ms()
            self._stack.pop()

    # -- analysis ---------------------------------------------------------
    def summary(self) -> dict:
        tools = [s for s in self.spans if s.kind == "tool"]
        models = [s for s in self.spans if s.kind == "model"]
        by_tool: dict[str, int] = {}
        seen: dict[str, int] = {}
        for s in tools:
            by_tool[s.name] = by_tool.get(s.name, 0) + 1
            key = f"{s.name}:{s.attributes.get('tool.args_hash', '')}"
            seen[key] = seen.get(key, 0) + 1
        duplicates = {k: v for k, v in seen.items() if v > 1}
        return {
            "trace_id": self.trace_id,
            "trace_name": self.trace_name,
            "total_spans": len(self.spans),
            "tool_calls": len(tools),
            "tool_calls_by_name": by_tool,
            "duplicate_tool_calls": duplicates,
            "duplicate_tool_call_count": sum(v - 1 for v in duplicates.values()),
            "model_calls": len(models),
            "est_input_tokens": sum(
                s.attributes.get("gen_ai.usage.input_tokens", 0) for s in models
            ),
            "est_output_tokens": sum(
                s.attributes.get("gen_ai.usage.output_tokens", 0) for s in models
            ),
            "bytes_read": sum(
                s.attributes.get("tool.result_bytes", 0)
                for s in tools
                if s.name == "read_file"
            ),
            "duration_ms": round(max((s.end_ms or 0) for s in self.spans), 3)
            if self.spans
            else 0.0,
            "errors": sum(1 for s in self.spans if s.status == "error"),
        }

    def to_dict(self) -> dict:
        return {
            "trace_id": self.trace_id,
            "trace_name": self.trace_name,
            "summary": self.summary(),
            "spans": [
                {**asdict(s), "duration_ms": s.duration_ms} for s in self.spans
            ],
        }

    def export_json(self, path: str) -> dict:
        data = self.to_dict()
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        return data
