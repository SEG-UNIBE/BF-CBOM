"""UI inspections on a fake Redis (coordinator/redis_io.py, misc/cli/cli.py): waves released by several pollers at once,
cancel, lost jobs, repository input, the CBOM ZIP and the config export."""

import io
import json
import time
import zipfile

import fakeredis
import pytest
from typer.testing import CliRunner

from common.jobs import JOB_ROUTING_KEY
from common.models import JobResult, RepoInfo
from coordinator import redis_io, utils
from coordinator.utils import build_minimal_config_dict, enrich_repos_with_github, parse_repo_urls
from misc.cli import cli

SHA = "0" * 40


@pytest.fixture
def r(monkeypatch):
    monkeypatch.setattr(redis_io, "load_tools", lambda: {"a": {"memory_gb": 8}, "b": {"memory_gb": 8}})
    monkeypatch.setattr(redis_io, "resolve_remote_commit", lambda url, ref: SHA)
    monkeypatch.setattr(redis_io, "fetch_top_language", lambda *a: "Java")
    monkeypatch.setattr(redis_io, "fetch_repo_meta", lambda *a: None)
    monkeypatch.setattr(redis_io, "EXPERIMENT_MEMORY_BUDGET_GB", 10.0)  # a and b do not fit together: two waves
    return fakeredis.FakeRedis(decode_responses=True)


def _jobs(r, iid) -> dict[str, dict]:
    return {j: r.hgetall(f"insp:{iid}:job:{j}") for j in r.lrange(f"insp:{iid}:jobs", 0, -1)}


def _started(r, repos=("o/r1", "o/r2"), workers=("a", "b")) -> str:
    iid = redis_io.create_inspection(r, "t", {}, [{"full_name": n, "branch": "main"} for n in repos], list(workers))
    redis_io.start_inspection(r, iid)
    return iid


def _finish_wave_one(r, iid):
    for job_id, job in _jobs(r, iid).items():
        if job["worker"] == "a":
            r.hset(f"insp:{iid}:job:{job_id}", "status", "completed")
    r.delete("jobs:a")


def test_two_pollers_release_each_held_job_once(r, monkeypatch):
    iid = _started(r)
    assert json.loads(r.hget(f"insp:{iid}", "waves_json")) == [["a"], ["b"]]
    _finish_wave_one(r, iid)

    # poller A has read the rows; poller B (the scheduler thread, an open page, `run --wait`) runs fully meanwhile
    claim = redis_io._claim_held
    state = {"b": None}

    def interleaved(rr, key):
        if state["b"] is None:
            state["b"] = 0
            state["b"] = redis_io.release_due_waves(rr, iid)
        return claim(rr, key)

    monkeypatch.setattr(redis_io, "_claim_held", interleaved)
    released_a = redis_io.release_due_waves(r, iid)
    assert (state["b"], released_a) == (2, 0)
    queued = [json.loads(x)["job_id"] for x in r.lrange("jobs:b", 0, -1)]
    assert len(queued) == len(set(queued)) == 2
    b_jobs = {j: job for j, job in _jobs(r, iid).items() if job["worker"] == "b"}
    assert {job["status"] for job in b_jobs.values()} == {"fired"} and set(queued) == set(b_jobs)

    # the worker's ok result lands as completed
    job_id = queued[0]
    result = JobResult(job_id=job_id, status="ok", repo_info=RepoInfo("o/r1", "u", "main", 0), json="{}", worker="b")
    r.rpush("results:b", result.to_json())
    redis_io.ingest_worker_results(r, iid, ["a", "b"])
    assert r.hget(f"insp:{iid}:job:{job_id}", "status") == "completed"


def test_cancel_keeps_finished_and_unsupported_jobs_and_unroutes_the_queued_ones(r, monkeypatch):
    monkeypatch.setattr(redis_io, "load_tools", lambda: {"a": {"memory_gb": 8, "languages": ["go"]},
                                                         "b": {"memory_gb": 8}})  # fmt: skip
    monkeypatch.setattr(redis_io, "EXPERIMENT_MEMORY_BUDGET_GB", 0.0)  # one wave: b's jobs are queued
    iid = _started(r, repos=("o/r1", "o/r2"))
    jobs = _jobs(r, iid)
    unsupported = [j for j, job in jobs.items() if job["status"] == "unsupported"]  # a lists Go only, these are Java
    fired = [j for j, job in jobs.items() if job["status"] == "fired"]
    assert len(unsupported) == len(fired) == 2 and r.llen("jobs:b") == 2
    r.hset(f"insp:{iid}:job:{fired[0]}", "status", "completed")
    assert redis_io.cancel_inspection(r, iid) == 1
    assert [r.hget(f"insp:{iid}:job:{j}", "status") for j in unsupported] == ["unsupported", "unsupported"]
    assert r.hget(f"insp:{iid}:job:{fired[0]}", "status") == "completed"
    assert r.hget(f"insp:{iid}:job:{fired[1]}", "status") == "cancelled"
    assert not r.hexists(JOB_ROUTING_KEY, fired[1])  # a worker that pops it anyway skips it
    assert [json.loads(x)["job_id"] for x in r.lrange("jobs:b", 0, -1)] == [fired[0]]  # only the cancelled one left
    assert r.hget(f"insp:{iid}", "status") == "cancelled"


def test_cancel_keeps_the_routing_of_a_running_job(r):
    iid = _started(r, repos=("o/r1",), workers=("a",))
    (job_id,) = _jobs(r, iid)
    r.hset(f"insp:{iid}:job:{job_id}", "status", "running")
    redis_io.cancel_inspection(r, iid)
    assert r.hget(JOB_ROUTING_KEY, job_id) == iid  # its late result is still filed under the inspection


def test_a_job_no_heartbeat_names_is_lost_after_the_limit_and_a_late_result_still_lands(r):
    iid = _started(r, repos=("o/r1", "o/r2"), workers=("a",))
    old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - redis_io.LOST_JOB_AFTER_SEC - 60))
    lost, busy = list(_jobs(r, iid))
    for job_id in (lost, busy):
        r.hset(f"insp:{iid}:job:{job_id}", mapping={"status": "running", "started_at": old, "worker": "a"})
    r.set("worker:a:replica:host1", json.dumps({"state": "busy", "job_id": busy}))  # a long job still running
    assert redis_io.mark_lost_jobs(r, iid) == 1
    assert r.hmget(f"insp:{iid}:job:{lost}", "status", "worker_status") == ["failed", "lost"]
    assert r.hget(f"insp:{iid}:job:{busy}", "status") == "running"
    assert redis_io.mark_lost_jobs(r, iid, now=time.time() - 3600) == 0  # not past the limit yet

    result = JobResult(job_id=lost, status="ok", repo_info=RepoInfo("o/r1", "u", "main", 0), json="{}", worker="a")
    r.rpush("results:a", result.to_json())
    redis_io.ingest_worker_results(r, iid, ["a"])
    assert r.hmget(f"insp:{iid}:job:{lost}", "status", "worker_status") == ["completed", "ok"]


def test_mark_completed_leaves_a_cancelled_inspection_alone(r):
    iid = _started(r, repos=("o/r1",), workers=("a",))
    assert redis_io.mark_completed(r, iid) and r.hget(f"insp:{iid}", "status") == "completed"
    r.hset(f"insp:{iid}", "status", "cancelled")
    assert not redis_io.mark_completed(r, iid) and r.hget(f"insp:{iid}", "status") == "cancelled"


def test_repositories_need_a_clone_url_git_accepts_as_a_url_and_count_once(r):
    for url in ("--upload-pack=touch /tmp/x", "-c", "file:///etc", "https://h/a b"):
        assert not redis_io.valid_git_url(url)
    for url in ("https://github.com/o/r.git", "ssh://git@h/o/r", "git@github.com:o/r.git"):
        assert redis_io.valid_git_url(url)
    with pytest.raises(ValueError, match="--upload-pack"):
        redis_io.create_inspection(r, "t", {}, [{"full_name": "o/r", "git_url": "--upload-pack=x"}], ["a"])
    iid = redis_io.create_inspection(r, "t", {}, [{"full_name": "o/r"}, {"full_name": "o/r"}], ["a"])
    assert [x["full_name"] for x in redis_io.get_insp_repos(r, iid)] == ["o/r"]

    pasted = "o/r\nhttps://github.com/o/r\nhttps://github.com/org/repo/tree/main/src\nhttps://github.com/x/y.git\nnope"
    assert [x["full_name"] for x in parse_repo_urls(pasted)] == ["o/r", "org/repo", "x/y"]


def test_cbom_zip_holds_the_completed_cboms_and_counts_them(r):
    iid = _started(r, repos=("o/r1",), workers=("a",))
    data, n = redis_io.build_cboms_zip(r, iid)
    assert n == 0 and zipfile.ZipFile(io.BytesIO(data)).namelist() == []
    (job_id,) = _jobs(r, iid)
    result = JobResult(job_id=job_id, status="ok", repo_info=RepoInfo("o/r1", "u", "main", 0),
                       json='{"bom": {"components": []}}', worker="a")  # fmt: skip
    r.rpush("results:a", result.to_json())
    redis_io.ingest_worker_results(r, iid, ["a"])
    data, n = redis_io.build_cboms_zip(r, iid)
    (name,) = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert n == 1 and name == f"{iid}/a/o_r1_a.json"
    assert json.loads(zipfile.ZipFile(io.BytesIO(data)).read(name)) == {"components": []}


def test_config_export_keeps_the_pinned_commit_and_the_explicit_branch(r, monkeypatch):
    iid = _started(r, repos=("o/r1",), workers=("a",))
    r.lset(f"insp:{iid}:repos", 0, json.dumps({"full_name": "o/r1", "branch": "dev", "default_branch": "main",
                                               "commit": SHA, "clone_url": "https://github.com/o/r1.git"}))  # fmt: skip
    expected = {"full_name": "o/r1", "git_url": "https://github.com/o/r1.git", "branch": "dev", "commit": SHA}
    assert build_minimal_config_dict(name="t", workers=["a"], repos=redis_io.get_insp_repos(r, iid))["repos"] == [
        expected
    ]
    monkeypatch.setattr(cli, "_connect_redis", lambda host, port: r)
    result = CliRunner().invoke(cli.app, ["export", "config", iid])
    assert result.exit_code == 0, result.output
    cfg = json.loads(result.stdout)  # stdout is the config alone, ready for `run -c`
    assert cfg["repos"] == [expected] and cfg["workers"] == ["a"]


def test_run_wait_reports_a_cancel_and_does_not_overwrite_it(r, monkeypatch, tmp_path):
    cfg = tmp_path / "insp.json"
    repo = {"full_name": "o/r1", "git_url": "https://github.com/o/r1.git"}
    cfg.write_text(json.dumps({"schema_version": "1", "name": "t", "workers": ["a"], "repos": [repo]}))
    monkeypatch.setattr(cli, "_connect_redis", lambda host, port: r)
    collect = cli.collect_results_once

    def cancel_then_collect(rr, iid):
        if rr.hget(f"insp:{iid}", "status") == "running":
            redis_io.cancel_inspection(rr, iid)
        return collect(rr, iid)

    monkeypatch.setattr(cli, "collect_results_once", cancel_then_collect)
    result = CliRunner().invoke(cli.app, ["run", "-c", str(cfg), "--wait", "--poll-interval", "0"])
    assert result.exit_code == 1, result.output
    iid = result.stdout.splitlines()[0]
    assert r.hget(f"insp:{iid}", "status") == "cancelled"
    summary = json.loads(result.stdout.splitlines()[-1])
    assert summary["counts"]["cancelled"] == 1 and summary["done"] == summary["total"] == 1


def test_run_rejects_a_config_with_an_option_as_its_url(r, monkeypatch, tmp_path):
    cfg = tmp_path / "insp.json"
    cfg.write_text(json.dumps({"schema_version": "1", "name": "t", "workers": ["a"],
                               "repos": [{"full_name": "o/r1", "git_url": "--upload-pack=touch x"}]}))  # fmt: skip
    monkeypatch.setattr(cli, "_connect_redis", lambda host, port: r)
    result = CliRunner().invoke(cli.app, ["run", "-c", str(cfg)])
    assert result.exit_code == 2 and not r.smembers("inspects")


def test_cancel_refuses_an_inspection_that_is_not_running_and_status_counts_unsupported_as_done(r, monkeypatch):
    monkeypatch.setattr(redis_io, "load_tools", lambda: {"a": {"memory_gb": 8, "languages": ["go"]}})
    iid = _started(r, repos=("o/r1",), workers=("a",))  # Java repo, a Go-only tool: unsupported
    redis_io.mark_completed(r, iid)
    monkeypatch.setattr(cli, "_connect_redis", lambda host, port: r)
    result = CliRunner().invoke(cli.app, ["cancel", iid])
    assert result.exit_code == 1 and "not running" in result.output
    assert r.hget(f"insp:{iid}", "status") == "completed"
    result = CliRunner().invoke(cli.app, ["status", iid, "--json"])
    summary = json.loads(result.stdout)
    assert (summary["done"], summary["total"], summary["counts"]["unsupported"], summary["counts"]["pending"]) == (
        1, 1, 1, 0)  # fmt: skip


def test_enriched_repos_carry_what_the_setup_page_shows(monkeypatch):
    github = {"description": "a library", "pushed_at": "2026-12-01T00:00:00Z", "stargazers_count": 5, "size": 10}
    monkeypatch.setattr(utils, "_fetch_repo", lambda full_name, token: github)
    (repo,) = enrich_repos_with_github([{"full_name": "a/b"}])
    assert {k: repo[k] for k in github} == github
