"""Pure helpers of workers/cbomkit/main.py (loaded by path: workers are scripts, not a package)."""

import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("websocket")

_spec = importlib.util.spec_from_file_location(
    "cbomkit_worker_main", Path(__file__).resolve().parents[1] / "workers" / "cbomkit" / "main.py"
)
cbomkit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cbomkit)


def test_parse_progress_recognizes_cbomkit_messages():
    assert cbomkit.parse_progress('{"type":"LABEL","message":"Finished"}') == ("LABEL", "Finished")
    assert cbomkit.parse_progress('{"type":"ERROR","message":"Git clone failed: Revision not found: master"}') == (
        "ERROR",
        "Git clone failed: Revision not found: master",
    )
    assert cbomkit.parse_progress('{"type":"BRANCH","message":"main"}') == ("BRANCH", "main")


def test_parse_progress_tolerates_non_progress_payloads():
    assert cbomkit.parse_progress("not json") == ("", "")
    assert cbomkit.parse_progress("[1, 2]") == ("", "")
    assert cbomkit.parse_progress('{"message": "no type"}') == ("", "no type")


def test_a_timeout_restarts_the_backend_and_the_restart_wait_comes_off_the_scan_budget(monkeypatch):
    # a job's timeout kills only the worker's process group: the backend's scan would go on beside the next job's
    calls = []

    class FakeClient:
        notes: list = []

        def wait_restarted(self, max_wait):
            calls.append(("wait", max_wait))
            monkeypatch.setattr(cbomkit.time, "monotonic", lambda: 1000.0 + 30.0)  # the restart took 30 s

        def generate_cbom(self, git_url, branch, commit, budget):
            calls.append(("scan", round(budget)))
            return None, budget, "ws_not_finished"

    monkeypatch.setattr(cbomkit.time, "monotonic", lambda: 1000.0)
    monkeypatch.setattr(cbomkit, "CbomKitClient", FakeClient)
    monkeypatch.setattr(cbomkit, "stop_backend", lambda: calls.append(("stop",)))
    monkeypatch.setattr(cbomkit, "TIMEOUT_SEC", 3600)
    repo = type("Repo", (), {"full_name": "o/r", "git_url": "https://gitserver/o/r.git", "branch": "main",
                             "commit": "a" * 40})()  # fmt: skip
    instr = type("Instr", (), {"repo_info": repo})()
    with pytest.raises(TimeoutError, match="ws_not_finished"):
        cbomkit._produce(instr, cbomkit.Trace())
    assert calls == [("wait", cbomkit.RESTART_WAIT_SEC), ("scan", 3600 - 5 - 30), ("stop",)]


REPO = type("Repo", (), {"full_name": "o/r", "git_url": "https://gitserver/o/r", "branch": "bfcbom/x",
                         "commit": "abcdef1" + "0" * 33})()  # fmt: skip


def _instr():
    return type("Instr", (), {"repo_info": REPO})()


def test_a_websocket_lost_after_the_scan_was_sent_never_sends_it_again(monkeypatch):
    # a resend ran a second scan of the same repository beside the first in one 16 GB heap (review of 2026-12-03)
    client = cbomkit.CbomKitClient(base_url="http://127.0.0.1:1")
    sent = []

    class FakeApp:
        def send(self, payload):
            sent.append(payload)
            client._ws_error = "ws_error:ping/pong timed out"

        def close(self):
            pass

    def ensure_ws(timeout_sec=3.0, *, force_new=False):
        client._ws_app = FakeApp()
        return True

    monkeypatch.setattr(client, "_wait_backend_ready", lambda max_wait: True)
    monkeypatch.setattr(client, "_ensure_ws", ensure_ws)
    monkeypatch.setattr(client, "_oom_flagged_within", lambda seconds: False)
    assert client.trigger_scan_ws(REPO.git_url, REPO.branch, 30) == (
        True,
        False,
        "ws_lost:ws_error:ping/pong timed out",
    )
    assert len(sent) == 1


def test_after_a_lost_websocket_the_cbom_is_fetched_by_its_id(monkeypatch):
    client = cbomkit.CbomKitClient(base_url="http://127.0.0.1:1")
    deleted, fetched = [], []
    replies = iter([(404, None, ""), (404, None, ""), (200, {"bomFormat": "CycloneDX", "components": []}, "")])

    def get_cbom(rid):
        fetched.append(rid)
        return next(replies, (404, None, ""))

    monkeypatch.setattr(client, "delete_cbom_by_id", lambda pid, **kw: deleted.append(pid))
    monkeypatch.setattr(client, "_get_last_raw", lambda: None)
    monkeypatch.setattr(client, "trigger_scan_ws", lambda url, branch, budget: (True, False, "ws_lost:reset"))
    monkeypatch.setattr(client, "get_cbom", get_cbom)
    monkeypatch.setattr(cbomkit.time, "sleep", lambda s: None)
    raw, _, err = client.generate_cbom(REPO.git_url, REPO.branch, REPO.commit, budget=600)
    assert err is None and cbomkit.json.loads(raw)["bomFormat"] == "CycloneDX"
    assert "WebSocket lost during the scan (reset); CBOM fetched by its id" in client.notes[0]
    # the snapshot's stale CBOMs went before the scan, the fetched one after it
    candidates = client._build_purl_candidates("gitserver/o", "r", REPO.branch, "abcdef1")
    assert deleted[: len(candidates)] == candidates and deleted[-1] in candidates


@pytest.mark.parametrize(
    ("err", "raised", "message"),
    [
        ("scan_error:Git clone failed: Revision not found", RuntimeError, "cbomkit_scan_error: Git clone failed"),
        ("ws_lost:reset", RuntimeError, "cbomkit_ws_lost"),
        ("ws_lost_timeout:reset", TimeoutError, "cbomkit_ws_lost_timeout"),
    ],
)
def test_a_scan_that_may_still_run_in_the_backend_restarts_it(monkeypatch, err, raised, message):
    stops = []

    class FakeClient:
        notes: list = []

        def wait_restarted(self, max_wait):
            pass

        def generate_cbom(self, git_url, branch, commit, budget):
            return None, 1.0, err

    monkeypatch.setattr(cbomkit, "CbomKitClient", FakeClient)
    monkeypatch.setattr(cbomkit, "stop_backend", lambda: stops.append(1))
    with pytest.raises(raised, match=message):
        cbomkit._produce(_instr(), cbomkit.Trace())
    assert stops == [1]
