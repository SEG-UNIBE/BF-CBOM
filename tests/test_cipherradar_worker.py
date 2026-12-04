"""CipherRadar worker: the command and where it runs, crash-trigger prefilter, crashes as results (no cradar binary
needed)."""

import importlib.util
import subprocess
import time
from pathlib import Path

import pytest

from common.models import Trace

_SPEC = importlib.util.spec_from_file_location(
    "cipherradar_main", Path(__file__).resolve().parents[1] / "workers" / "cipherradar" / "main.py"
)
cw = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(cw)


def test_prefilter_lists_only_files_with_the_crash_trigger(tmp_path: Path):
    src = tmp_path / "src" / "main" / "java" / "x"
    src.mkdir(parents=True)
    (src / "Crash.java").write_text("class A { Object o = new ECGenParameterSpec(curveName); }\n")
    (src / "CrashArg.java").write_text("class B { void f() { g(new ECGenParameterSpec( name , 1)); } }\n")
    (src / "Literal.java").write_text('class C { Object o = new ECGenParameterSpec("secp256r1"); }\n')
    (src / "Call.java").write_text("class D { Object o = new ECGenParameterSpec(getName()); }\n")
    (tmp_path / "notes.txt").write_text("new ECGenParameterSpec(curveName)\n")
    assert cw.prefilter_crashers(tmp_path) == [
        "src/main/java/x/Crash.java",
        "src/main/java/x/CrashArg.java",
    ]


def _crashing_java_repo(tmp_path: Path, monkeypatch) -> Path:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "Crash.java").write_text("class A { Object o = new ECGenParameterSpec(curveName); }\n")
    crash = "scanning src/Crash.java\npanic: runtime error: invalid memory address or nil pointer dereference\n"
    monkeypatch.setattr(cw.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 2, "", crash))
    return repo


def test_a_crash_fails_the_run_and_nothing_is_excluded_by_default(tmp_path: Path, monkeypatch):
    repo = _crashing_java_repo(tmp_path, monkeypatch)
    assert cw.EXCLUDE_CRASHERS is False
    with pytest.raises(RuntimeError, match="cradar_no_output rc=2"):
        cw.run_cradar(repo, tmp_path / "out.json", tmp_path, Trace(), deadline=time.monotonic() + 60)
    assert not (repo / ".cradarignore").exists()


def test_the_switch_excludes_the_files_with_the_crash_trigger(tmp_path: Path, monkeypatch):
    repo = _crashing_java_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(cw, "EXCLUDE_CRASHERS", True)
    with pytest.raises(RuntimeError, match="cradar_no_output"):  # the fake crashes on every attempt
        cw.run_cradar(repo, tmp_path / "out.json", tmp_path, Trace(), deadline=time.monotonic() + 60)
    assert (repo / ".cradarignore").read_text() == "src/Crash.java\n"


def test_cradar_runs_as_documented_outside_the_clone_and_keeps_a_cbom_that_failed_validation(tmp_path, monkeypatch):
    """The documented command, run from a directory of its own (a `.cradar.yml` the repository commits cannot change
    the scan) with a home of its own. Exit code 3 with a CBOM written (its own schema validation failed) is the tool's
    result and is kept with a note."""
    repo, home, out = tmp_path / "repo", tmp_path / "home", tmp_path / "out.json"
    repo.mkdir()
    home.mkdir()
    (repo / ".cradar.yml").write_text("passes: [1]\n")
    seen = {}

    def run(cmd, **kw):
        seen.update(cmd=cmd, cwd=kw["cwd"], env=kw["env"])
        out.write_text('{"bomFormat": "CycloneDX"}')
        return subprocess.CompletedProcess(cmd, 3, "", "validation failed: 2 errors\n")

    monkeypatch.setattr(cw.subprocess, "run", run)
    trace = Trace()
    assert cw.run_cradar(repo, out, home, trace, deadline=time.monotonic() + 60) == []
    assert seen["cmd"] == [cw.BINARY, "--verbose", "scan", str(repo), "-o", str(out), "--validate", "--no-baseline",
                           "--passes", "1,2"]  # fmt: skip
    assert seen["cwd"] == str(home) and seen["env"]["HOME"] == str(home) and seen["env"]["DO_NOT_TRACK"] == "1"
    assert seen["env"]["SEMGREP_SEND_METRICS"] == seen["env"]["OPENGREP_SEND_METRICS"] == "off"
    assert out.read_text() == '{"bomFormat": "CycloneDX"}' and not (repo / ".cradarignore").exists()
    assert any(n.startswith("cradar exit code 3 (output written): validation failed") for n in trace._items)
    monkeypatch.setattr(cw.subprocess, "run", lambda *a, **k: pytest.fail("no scan without time left"))
    with pytest.raises(TimeoutError, match="cradar_timeout"):
        cw.run_cradar(repo, out, home, Trace(), deadline=time.monotonic() + 1)


def test_with_the_switch_a_crash_is_retried_without_the_file_its_output_names(tmp_path, monkeypatch):
    repo, home, out = tmp_path / "repo", tmp_path / "home", tmp_path / "out.json"
    (repo / "src").mkdir(parents=True)
    home.mkdir()
    (repo / "src" / "Ok.java").write_text("class Ok {}\n")
    (repo / "src" / "Odd.java").write_text("class Odd {}\n")
    runs = []

    def run(cmd, **kw):
        runs.append((repo / ".cradarignore").read_text() if (repo / ".cradarignore").exists() else "")
        if len(runs) == 1:
            crash = f"scanning src/Ok.java\nprocessing {repo}/src/Odd.java\npanic: runtime error: index out of range\n"
            return subprocess.CompletedProcess(cmd, 2, "", crash)
        out.write_text("{}")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(cw.subprocess, "run", run)
    monkeypatch.setattr(cw, "EXCLUDE_CRASHERS", True)
    trace = Trace()
    assert cw.run_cradar(repo, out, home, trace, deadline=time.monotonic() + 60) == ["src/Odd.java"]
    assert runs == ["", "src/Odd.java\n"]  # the second scan ran without the file named last before the panic
    assert any("crashed on src/Odd.java; added to .cradarignore and retrying (1)" in n for n in trace._items)


def test_the_culprit_of_a_crash_is_the_last_existing_file_named_before_the_panic(tmp_path):
    repo = tmp_path / "repo"
    (repo / "a").mkdir(parents=True)
    (repo / "a" / "A.java").write_text("")
    (tmp_path / "Outside.java").write_text("")
    panic = "panic: runtime error: nil pointer\n"
    assert cw._crashed_file(f"scanning a/A.java\n{panic}", repo) == "a/A.java"
    assert cw._crashed_file(f"scanning {repo}/a/A.java\nscanning a/Gone.java\n{panic}", repo) == "a/A.java"
    assert cw._crashed_file(f"scanning {tmp_path}/Outside.java\n{panic}", repo) is None  # not a file of the repository
    assert cw._crashed_file("scanning a/A.java\nerror: unknown flag\n", repo) is None  # no crash: nothing to exclude
