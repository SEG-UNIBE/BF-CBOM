"""The time a worker's job has, and what a killed job leaves behind.

A job runs in its own process under a hard limit (WORKER_TIMEOUT_SEC, `common/worker.py` `run_job_with_timeout`):
past it the process group is killed and no cleanup of the job runs. So every tool call inside a job gets what is left
of one budget measured from the job's start, a little short of the limit (`Deadline`): the tool's own timeout fires
first, the job ends as a `timeout` of its own and its temporary directory is removed. What a job killed anyway leaves
in the temporary directory, the next job of the same worker removes (`remove_stale_workdirs`): a container runs one
job at a time, and replicas are containers of their own.
"""

from __future__ import annotations

import shutil
import tempfile
import time
from pathlib import Path

# Kept back from the hard limit: removing the checkout and sending the result back.
RESERVE_SEC = 20.0


class Deadline:
    """One job's budget: `budget_sec` (the worker's timeout) minus `reserve_sec`, from `start` (default: now)."""

    def __init__(self, budget_sec: float, *, reserve_sec: float = RESERVE_SEC, start: float | None = None):
        start = time.monotonic() if start is None else start
        self.at = start + max(0.0, float(budget_sec) - reserve_sec)

    def left(self) -> float:
        return self.at - time.monotonic()

    def remaining(self, what: str, *, least: float = 5.0) -> float:
        """Seconds left for the next call of `what`; TimeoutError (`<what>_timeout`) when fewer than `least` remain,
        so a slow clone ends the job as a timeout instead of handing the tool a few seconds."""
        left = self.left()
        if left < least:
            raise TimeoutError(f"{what}_timeout: the job's time was used up before {what} ran")
        return left


def remove_stale_workdirs(*prefixes: str, root: str | Path | None = None) -> int:
    """Delete the entries of the temporary directory whose name starts with one of `prefixes` (left by a job the
    worker's hard limit killed); returns how many. Call it before the job creates its own."""
    base = Path(root) if root is not None else Path(tempfile.gettempdir())
    removed = 0
    try:
        entries = list(base.iterdir())
    except OSError:
        return 0
    for p in entries:
        if not p.name.startswith(prefixes):
            continue
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p, ignore_errors=True)
        else:
            p.unlink(missing_ok=True)
        removed += 1
    return removed
