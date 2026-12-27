"""Real local tools the agent calls. Each call is wrapped in a tool span."""
from __future__ import annotations

import os
import re

from .tracing import Tracer, args_hash


class Tools:
    def __init__(self, tracer: Tracer, root: str):
        self.tracer = tracer
        self.root = root

    def list_files(self, suffix: str = ".log") -> list[str]:
        args = {"suffix": suffix}
        with self.tracer.span(
            "list_files", "tool",
            {"tool.name": "list_files", "tool.args_hash": args_hash(args)},
        ) as s:
            names = sorted(
                n for n in os.listdir(self.root) if n.endswith(suffix)
            )
            s.attributes["tool.result_count"] = len(names)
            return names

    def read_file(self, name: str) -> str:
        args = {"name": name}
        with self.tracer.span(
            "read_file", "tool",
            {"tool.name": "read_file", "tool.args_hash": args_hash(args),
             "tool.args.name": name},
        ) as s:
            with open(os.path.join(self.root, name), encoding="utf-8") as fh:
                text = fh.read()
            s.attributes["tool.result_bytes"] = len(text.encode())
            s.attributes["tool.result_lines"] = text.count("\n")
            return text

    def search_pattern(self, pattern: str, texts: dict[str, str]) -> list[str]:
        """Return matching lines across already-loaded texts (no disk I/O)."""
        args = {"pattern": pattern, "files": sorted(texts)}
        with self.tracer.span(
            "search_pattern", "tool",
            {"tool.name": "search_pattern", "tool.args_hash": args_hash(args),
             "tool.args.pattern": pattern},
        ) as s:
            rx = re.compile(pattern)
            hits = [
                f"{name}: {line}"
                for name, text in texts.items()
                for line in text.splitlines()
                if rx.search(line)
            ]
            s.attributes["tool.result_count"] = len(hits)
            return hits
