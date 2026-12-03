"""common/deadline.py: one time budget per job, and the work dirs a killed job leaves behind."""

import os
from pathlib import Path

import pytest

from common.deadline import RESERVE_SEC, Deadline, remove_stale_workdirs
from workers.pqcheck import main as pqcheck


def test_a_tool_gets_what_is_left_of_the_jobs_time():
    d = Deadline(100, start=1_000.0)
    assert d.at == 1_000.0 + 100 - RESERVE_SEC
    assert 0 < Deadline(100).remaining("tool") <= 100 - RESERVE_SEC
    with pytest.raises(TimeoutError, match="cdxgen_timeout"):
        Deadline(RESERVE_SEC + 3).remaining("cdxgen")  # fewer than 5 s left: the job is a timeout, not a 3 s scan


def test_only_the_workers_own_stale_work_dirs_go(tmp_path):
    (tmp_path / "pqcheck-abc" / "repo").mkdir(parents=True)
    (tmp_path / "pqcheck-file").write_text("x")
    (tmp_path / "keep").mkdir()
    target = tmp_path / "keep" / "inside"
    target.mkdir()
    os.symlink(target, tmp_path / "pqcheck-link")  # a link is removed, never followed
    assert remove_stale_workdirs("pqcheck-", root=tmp_path) == 3
    assert sorted(p.name for p in tmp_path.iterdir()) == ["keep"] and target.is_dir()
    assert remove_stale_workdirs("pqcheck-", root=tmp_path / "missing") == 0


def test_a_slow_clone_ends_the_job_as_a_timeout_and_cleans_up(monkeypatch, tmp_path):
    """The tool is never started with a few seconds left: the job is a `timeout` of its own, before the worker's hard
    limit kills it, and the checkout is removed with the job's work dir."""
    seen = []

    def clone(git_url, branch, target_dir, commit=None):
        Path(target_dir).mkdir(parents=True)
        seen.append(target_dir)
        return target_dir

    monkeypatch.setattr(pqcheck, "clone_repo", clone)
    monkeypatch.setattr(pqcheck, "TIMEOUT_SEC", int(RESERVE_SEC) + 1)
    monkeypatch.setattr(pqcheck, "run_pqcheck", lambda *a, **k: pytest.fail("no time left for the tool"))
    monkeypatch.setattr(pqcheck.tempfile, "tempdir", str(tmp_path))
    repo = type("Repo", (), {"git_url": "https://gitserver/o/r", "branch": "main", "commit": "a" * 40,
                             "full_name": "o/r", "main_language": "python"})()  # fmt: skip
    with pytest.raises(TimeoutError, match="pqcheck_timeout"):
        pqcheck._produce(type("Instr", (), {"repo_info": repo})(), pqcheck.Trace())
    assert seen and not Path(seen[0]).exists()
