"""Deterministic LOCAL planner — an honest stand-in for an LLM call.

This prototype runs fully offline with no API key, so the "model" is a
small rule-based planner, clearly labelled as such in every span
(gen_ai.system = "local-deterministic-planner", model name
"local-planner-v1"). It exists so the tracing shape (model spans, token
usage, tool spans nested under the agent span) is real and measurable
before any hosted model or Sentry account is wired in. Swapping in a
real LLM means replacing `plan()` / `summarize()` bodies; the span
attributes already use Sentry's gen_ai.* naming.

Token counts are ESTIMATES (chars / 4, the usual rough heuristic) and are
labelled `token_estimate: true` in span attributes. They are useful for
relative before/after comparison, not billing.
"""
from __future__ import annotations

from .tracing import Tracer

MODEL_NAME = "local-planner-v1"


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class LocalPlanner:
    def __init__(self, tracer: Tracer):
        self.tracer = tracer

    def _call(self, purpose: str, prompt: str, produce) -> str:
        with self.tracer.span(
            f"model.{purpose}", "model",
            {
                "gen_ai.system": "local-deterministic-planner",
                "gen_ai.request.model": MODEL_NAME,
                "gen_ai.operation.name": "chat",
                "token_estimate": True,
                "model.purpose": purpose,
            },
        ) as s:
            output = produce()
            s.attributes["gen_ai.usage.input_tokens"] = estimate_tokens(prompt)
            s.attributes["gen_ai.usage.output_tokens"] = estimate_tokens(output)
            s.attributes["model.input_chars"] = len(prompt)
            s.attributes["model.output_chars"] = len(output)
            return output

    def plan(self, task: str, patterns: list[str]) -> str:
        prompt = f"Task: {task}\nPatterns to audit: {patterns}"
        return self._call(
            "plan", prompt,
            lambda: "Plan: list log files, read them, search each pattern, "
                    "then summarise error signatures.",
        )

    def summarize(self, context: str, findings: dict[str, list[str]]) -> str:
        """`context` is whatever the agent chose to put in front of the
        model. In naive mode that is the full raw logs; in optimized mode
        only the matched lines. The trace makes the cost difference
        visible as input tokens."""
        prompt = context + "\n\nFindings:\n" + "\n".join(
            f"{p}: {len(h)} hits" for p, h in findings.items()
        )

        def produce() -> str:
            lines = ["Audit summary:"]
            for pattern, hits in findings.items():
                lines.append(f"- {pattern}: {len(hits)} matching lines")
            return "\n".join(lines)

        return self._call("summarize", prompt, produce)
