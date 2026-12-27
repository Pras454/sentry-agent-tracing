"""Generate deterministic sample service logs (seeded, reproducible)."""
import os
import random

SERVICES = ["api", "worker", "billing", "auth", "gateway", "scheduler"]
INFO = ["request completed in {n}ms", "cache hit ratio {n}%", "job {n} done",
        "health check ok", "connection pool size {n}"]
WARN = ["retry attempt {n} for upstream", "slow query {n}ms",
        "retry budget nearly exhausted", "deprecated endpoint called"]
ERROR = ["timeout after {n}ms calling upstream", "connection refused by db",
         "timeout waiting for lock", "unhandled exception in handler"]


def make(out_dir: str, lines_per_file: int = 400) -> list[str]:
    os.makedirs(out_dir, exist_ok=True)
    written = []
    for i, svc in enumerate(SERVICES):
        rng = random.Random(1000 + i)
        path = os.path.join(out_dir, f"{svc}.log")
        with open(path, "w", encoding="utf-8") as fh:
            for j in range(lines_per_file):
                r = rng.random()
                if r < 0.72:
                    level, pool = "INFO", INFO
                elif r < 0.90:
                    level, pool = "WARN", WARN
                else:
                    level, pool = "ERROR", ERROR
                msg = rng.choice(pool).format(n=rng.randint(2, 9000))
                fh.write(f"2026-12-14T{j // 60:02d}:{j % 60:02d}:00Z "
                         f"{level} {svc} {msg}\n")
        written.append(path)
    return written


if __name__ == "__main__":
    for p in make(os.path.join(os.path.dirname(__file__), "sample_logs")):
        print(p, os.path.getsize(p), "bytes")
