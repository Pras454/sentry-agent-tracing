"""Log-audit agent, in two modes.

`naive` is the first version as originally written: for every pattern it
re-lists the directory and re-reads every file from disk, and it pastes
the full raw logs into the summarize model call. It produces a correct
answer — wastefully.

`optimized` is the fix after reading the naive trace (see README /
WRITEUP_DEV_DRAFT.md): list once, read each file once into a cache,
search all patterns against the cache, and give the model only the
matched lines. Same findings, far fewer tool calls and input tokens.

Both modes run the identical task on identical input so the traces are
directly comparable.
"""
from __future__ import annotations

from .planner import LocalPlanner
from .tools import Tools
from .tracing import Tracer

PATTERNS = [
    r"ERROR",
    r"WARN",
    r"timeout",
    r"connection refused",
    r"retry",
]

TASK = "Audit the service logs: count error/warning signatures per pattern."


def run_audit(log_dir: str, mode: str) -> tuple[dict, Tracer]:
    if mode not in ("naive", "optimized"):
        raise ValueError(f"unknown mode: {mode}")
    tracer = Tracer(f"log-audit-{mode}")
    tools = Tools(tracer, log_dir)
    planner = LocalPlanner(tracer)
    findings: dict[str, list[str]] = {}

    with tracer.span(
        "agent.log_audit", "agent",
        {"agent.name": "log-audit-agent", "agent.mode": mode, "agent.task": TASK},
    ):
        planner.plan(TASK, PATTERNS)
        if mode == "naive":
            full_context_parts: list[str] = []
            for pattern in PATTERNS:
                names = tools.list_files()          # re-list per pattern
                texts = {n: tools.read_file(n) for n in names}  # re-read all
                findings[pattern] = tools.search_pattern(pattern, texts)
                full_context_parts.extend(texts.values())
            # Full raw logs (duplicated once per pattern) into the model.
            context = "\n".join(full_context_parts)
        else:
            names = tools.list_files()              # list once
            texts = {n: tools.read_file(n) for n in names}  # read once, cache
            for pattern in PATTERNS:
                findings[pattern] = tools.search_pattern(pattern, texts)
            # Only matched lines go to the model.
            context = "\n".join(
                hit for hits in findings.values() for hit in hits
            )
        report = planner.summarize(context, findings)

    result = {
        "mode": mode,
        "report": report,
        "hit_counts": {p: len(h) for p, h in findings.items()},
    }
    return result, tracer
