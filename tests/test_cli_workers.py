"""The workers that run one command and hand its CBOM on: three tools that failed the bar exam (qelens, cryptarium,
qScan) and four that passed it (Q-DARPAN, securin-xbom, xgrep, pqcheck). Command line, environment, output handling
and failure reporting; for Q-DARPAN also the adapter that copies its locations into `evidence.occurrences`. The tools
are not installed in the test environment; a fake executable stands in."""

import copy
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from common.models import JobInstruction, RepoInfo, Trace

ROOT = Path(__file__).resolve().parents[1]
CBOM = {"bomFormat": "CycloneDX", "specVersion": "1.6", "components": []}


def _worker(name: str):
    spec = importlib.util.spec_from_file_location(f"{name}_worker", ROOT / "workers" / name / "main.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fake(tmp_path: Path, body: str) -> str:
    """A fake tool: `body` is Python run with `args` (argv[1:]) and `out(path)` writing the CBOM to a path."""
    script = tmp_path / "fake-tool"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "args = sys.argv[1:]\n"
        f"def out(p): json.dump({CBOM!r}, open(p, 'w'))\n" + body
    )
    script.chmod(0o755)
    return str(script)


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "work" / "repo"
    path.mkdir(parents=True)
    (path / "a.py").write_text("import hashlib\n")
    return path


def test_qelens_writes_stdout_to_the_cbom_file(tmp_path, repo, monkeypatch):
    qe = _worker("qelens")
    monkeypatch.setattr(
        qe, "BINARY", _fake(tmp_path, f"sys.stderr.write('Scanning...\\n'); print(json.dumps({CBOM!r}))")
    )
    trace, out = Trace(), tmp_path / "work" / "cbom.json"
    qe.run_qelens(repo, out, trace, timeout=30)
    assert json.loads(out.read_text()) == CBOM
    assert any(f"--path {repo} --format cyclonedx" in n for n in trace._items)
    monkeypatch.setattr(qe, "BINARY", _fake(tmp_path, "sys.stderr.write('boom\\n'); sys.exit(3)"))
    with pytest.raises(RuntimeError, match="qelens_no_output rc=3: boom"):
        qe.run_qelens(repo, out, Trace(), timeout=30)


def test_cryptarium_command_and_missing_output(tmp_path, repo, monkeypatch):
    cr = _worker("cryptarium")
    monkeypatch.setattr(cr, "BINARY", _fake(tmp_path, "out(args[args.index('-output') + 1]); sys.exit(0)"))
    trace, out = Trace(), tmp_path / "work" / "cbom.json"
    cr.run_cryptarium(repo, out, trace, timeout=30)
    assert json.loads(out.read_text()) == CBOM
    cmd = next(n for n in trace._items if n.startswith("cryptarium cmd:"))
    assert "scan -format cbom -deterministic -output" in cmd and cmd.endswith(str(repo))
    out.unlink()
    monkeypatch.setattr(cr, "BINARY", _fake(tmp_path, "sys.exit(1)"))
    with pytest.raises(RuntimeError, match="cryptarium_no_output rc=1"):
        cr.run_cryptarium(repo, out, Trace(), timeout=30)


def test_qscan_findings_exit_code_is_no_error_and_no_llm_key_reaches_it(tmp_path, repo, monkeypatch):
    qs = _worker("qscan")
    body = (
        "assert not any(k in os.environ for k in ('ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'QK_LLM_API_KEY'))\n"
        "out(args[args.index('-o') + 1]); sys.exit(1)\n"  # 1 = findings at the severity threshold
    )
    monkeypatch.setattr(qs, "BINARY", _fake(tmp_path, body))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    (repo / qs.CONFIG_FILE).write_text("{}")
    trace, out = Trace(), tmp_path / "work" / "cbom.json"
    qs.run_qscan(repo, out, trace, timeout=30)
    assert json.loads(out.read_text()) == CBOM
    assert any("--format cbom -o" in n for n in trace._items)
    assert any(qs.CONFIG_FILE in n for n in trace._items)  # a repo's own config is recorded
    monkeypatch.setattr(qs, "BINARY", _fake(tmp_path, "out(args[args.index('-o') + 1]); sys.exit(2)"))
    with pytest.raises(RuntimeError, match="qscan_no_output rc=2"):  # 2 = usage or I/O error, even with output
        qs.run_qscan(repo, out, Trace(), timeout=30)


def test_a_hanging_tool_times_out(tmp_path, repo, monkeypatch):
    qe = _worker("qelens")
    monkeypatch.setattr(qe, "BINARY", _fake(tmp_path, "import time; time.sleep(30)"))
    with pytest.raises(TimeoutError, match="qelens_timeout"):
        qe.run_qelens(repo, tmp_path / "cbom.json", Trace(), timeout=0.5)


# ----- the tools that passed the bar -----


def _cmd(trace: Trace, prefix: str) -> list[str]:
    return next(n for n in trace._items if n.startswith(prefix))[len(prefix) :].split()


def test_qdarpan_scans_source_offline_and_takes_the_run_it_wrote(tmp_path, repo, monkeypatch):
    qd = _worker("qdarpan")
    body = (
        "d = os.path.join(args[args.index('--out') + 1], os.environ.get('FAKE_RUN', 'run-2'))\n"
        "os.makedirs(d); out(os.path.join(d, 'cbom.json')); sys.exit(int(os.environ.get('FAKE_RC', '0')))\n"
    )
    monkeypatch.setattr(qd, "BINARY", _fake(tmp_path, body))
    runs, trace = tmp_path / "work" / "runs", Trace()
    runs.mkdir()
    assert qd.run_qdarpan(repo, runs, trace, timeout=30) == runs / "run-2" / "cbom.json"
    binary, *args = _cmd(trace, "qdarpan cmd: ")
    assert args == ["scan", str(repo), "--offline", "--surface", "source", "--out", str(runs), "--quiet"]
    # an exit code with a CBOM written is recorded, not an error; of two runs the later directory is the scan's
    monkeypatch.setenv("FAKE_RUN", "run-3")
    monkeypatch.setenv("FAKE_RC", "2")
    trace = Trace()
    assert qd.run_qdarpan(repo, runs, trace, timeout=30) == runs / "run-3" / "cbom.json"
    assert any(n.startswith("qdarpan exit code 2 (output written)") for n in trace._items)
    monkeypatch.setattr(qd, "BINARY", _fake(tmp_path, "sys.stderr.write('no grammar\\n'); sys.exit(4)"))
    empty = tmp_path / "work" / "empty"
    empty.mkdir()
    with pytest.raises(RuntimeError, match="qdarpan_no_output rc=4: no grammar"):
        qd.run_qdarpan(repo, empty, Trace(), timeout=30)
    monkeypatch.setattr(qd, "BINARY", str(tmp_path / "not-installed"))
    with pytest.raises(RuntimeError, match="qdarpan_not_found"):
        qd.run_qdarpan(repo, empty, Trace(), timeout=30)


def test_qdarpan_locations_become_occurrences_and_nothing_else_changes(tmp_path):
    """Q-DARPAN writes a location only as the property `qdarpan:location.N` = `<absolute path>:<line>`. The adapter
    copies each into `evidence.occurrences` with the path relative to the repository; the properties stay, a
    component without a location stays as it is, and so does everything else in the CBOM."""
    qd = _worker("qdarpan")
    root = tmp_path / "repo"
    root.mkdir()

    def prop(n, value):
        return {"name": f"qdarpan:location.{n}", "value": value}

    at = f"{root.resolve()}/"
    rsa_props = [prop(0, f"{at}src/a/K.java:12"), prop(1, f"{at}src/a/K.java:40"), prop(2, f"{at}src/a/K.java:12")]
    aes_props = [
        prop(0, f"{at}main.go:7"),
        prop(1, f"{at}main.go:9"),
        prop(2, "no line here"),
        prop(3, "/elsewhere/x.go:3"),
    ]
    aes_evidence = {"occurrences": [{"location": "main.go", "line": 7}], "identity": {"field": "name"}}
    cbom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.7",
        "metadata": {"tools": [{"name": "qdarpan"}]},
        "components": [
            {"name": "RSA", "type": "cryptographic-asset", "cryptoProperties": {"assetType": "algorithm"},
             "properties": [*rsa_props, {"name": "qdarpan:confidence", "value": "high"}]},
            {"name": "SHA-256", "type": "cryptographic-asset", "properties": [{"name": "qdarpan:rule", "value": "r1"}]},
            {"name": "AES", "evidence": aes_evidence, "properties": aes_props},
            "not a component",
        ],
    }  # fmt: skip
    before = copy.deepcopy(cbom)
    assert qd.add_occurrences(cbom, root) == (2, 4)
    rsa, sha, aes, _ = cbom["components"]
    assert rsa["evidence"] == {"occurrences": [{"location": "src/a/K.java", "line": 12},
                                               {"location": "src/a/K.java", "line": 40}]}  # fmt: skip
    assert aes["evidence"]["occurrences"] == [{"location": "main.go", "line": 7}, {"location": "main.go", "line": 9},
                                              {"location": "/elsewhere/x.go", "line": 3}]  # fmt: skip
    assert aes["evidence"]["identity"] == {"field": "name"}  # what the tool wrote into evidence stays
    assert sha == before["components"][1] and "evidence" not in sha
    for comp in (rsa, aes):  # apart from the occurrences nothing is touched
        comp.pop("evidence")
    for comp in before["components"][:3]:
        comp.pop("evidence", None)
    assert cbom == before
    assert qd.add_occurrences({"bomFormat": "CycloneDX"}, root) == (0, 0)


def test_qdarpan_job_returns_the_tools_cbom_with_the_occurrences_added(tmp_path, monkeypatch):
    qd = _worker("qdarpan")
    body = (
        "repo = args[1]\n"
        "d = os.path.join(args[args.index('--out') + 1], 'run-1'); os.makedirs(d)\n"
        "comp = {'name': 'RSA', 'properties': [{'name': 'qdarpan:location.0', 'value': repo + '/A.java:3'}]}\n"
        "json.dump({'bomFormat': 'CycloneDX', 'components': [comp]}, open(os.path.join(d, 'cbom.json'), 'w'))\n"
    )
    monkeypatch.setattr(qd, "BINARY", _fake(tmp_path, body))
    asked = []

    def clone(git_url, branch, target_dir, commit=None):
        asked.append((git_url, branch, commit))
        Path(target_dir).mkdir()
        return str(Path(target_dir).resolve())

    monkeypatch.setattr(qd, "clone_repo", clone)
    info = RepoInfo(full_name="o/r", git_url="http://git/o/r.git", branch="main", size_kb=1, commit="a" * 40)
    raw, seconds = qd._produce(JobInstruction(job_id="j", tool="qdarpan", repo_info=info), Trace())
    (comp,) = json.loads(raw)["components"]
    assert comp["evidence"]["occurrences"] == [{"location": "A.java", "line": 3}] and len(comp["properties"]) == 1
    assert asked == [("http://git/o/r.git", "main", "a" * 40)] and seconds >= 0  # the pinned commit is what is scanned
    monkeypatch.setattr(qd, "clone_repo", lambda *a, **k: None)
    with pytest.raises(RuntimeError, match="git_clone_failed"):
        qd._produce(JobInstruction(job_id="j", tool="qdarpan", repo_info=info), Trace())


def test_securin_xbom_runs_its_launcher_offline_with_a_home_of_its_own(tmp_path, repo, monkeypatch):
    xb = _worker("securin-xbom")
    body = (
        "keys = ('HOME', 'HTTPS_PROXY', 'http_proxy', 'ALL_PROXY', 'NO_PROXY', 'SEMGREP_SEND_METRICS', 'PATH',\n"
        "        'SEMGREP_ENABLE_VERSION_CHECK', 'OPENAI_API_KEY', 'ANTHROPIC_API_KEY')\n"
        "env = {k: os.environ.get(k) for k in keys}\n"
        "o = args[args.index('-o') + 1]\n"
        "json.dump({'args': args, 'env': env, 'cwd': os.getcwd()}, open(os.path.join(o, 'seen.json'), 'w'))\n"
        "if not os.environ.get('FAKE_SILENT'): out(os.path.join(o, 'cbom.cdx.json'))\n"
        "sys.exit(int(os.environ.get('FAKE_RC', '0')))\n"
    )
    monkeypatch.setattr(xb, "PYTHON", _fake(tmp_path, body))
    monkeypatch.setattr(xb, "BIN_DIR", "/opt/xbom/bin")
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "NO_PROXY"):
        monkeypatch.setenv(key, "set-on-the-host")
    out_dir, home, trace = tmp_path / "work" / "out", tmp_path / "work" / "home", Trace()
    out_dir.mkdir()
    home.mkdir()
    assert xb.run_xbom(repo, out_dir, home, trace, timeout=30) == out_dir / "cbom.cdx.json"
    seen = json.loads((out_dir / "seen.json").read_text())
    assert seen["args"] == [str(xb.LAUNCHER), "scan", str(repo), "--bom-types", "cbom", "-o", str(out_dir)]
    assert xb.LAUNCHER.name == "xbom_offline.py" and xb.LAUNCHER.exists()
    env = seen["env"]
    assert env["HOME"] == str(home) and env["PATH"].startswith("/opt/xbom/bin:")  # xbom finds semgrep on PATH only
    assert env["HTTPS_PROXY"] == env["http_proxy"] == env["ALL_PROXY"] == "http://127.0.0.1:9"  # no registry fetch
    assert env["NO_PROXY"] is None and env["OPENAI_API_KEY"] is None and env["ANTHROPIC_API_KEY"] is None
    assert env["SEMGREP_SEND_METRICS"] == "off" and env["SEMGREP_ENABLE_VERSION_CHECK"] == "0"
    assert any("offline; frozen registry rules" in n for n in trace._items)
    monkeypatch.setenv("FAKE_RC", "1")
    trace = Trace()
    xb.run_xbom(repo, out_dir, home, trace, timeout=30)
    assert any(n.startswith("xbom exit code 1 (output written)") for n in trace._items)
    (out_dir / "cbom.cdx.json").unlink()
    monkeypatch.setenv("FAKE_SILENT", "1")
    with pytest.raises(RuntimeError, match="xbom_no_output rc=1"):
        xb.run_xbom(repo, out_dir, home, Trace(), timeout=30)
    (out_dir / "cbom.cdx.json").write_text("")  # an empty file is no output either
    with pytest.raises(RuntimeError, match="xbom_no_output rc=1"):
        xb.run_xbom(repo, out_dir, home, Trace(), timeout=30)


def test_xgrep_writes_the_cbom_without_telemetry_and_records_when_it_limits_its_analysis(tmp_path, repo, monkeypatch):
    xg = _worker("xgrep")
    body = (
        "open(os.path.join(os.environ['HOME'], 'seen.json'), 'w').write(json.dumps(\n"
        "    {'args': args, 'check': os.environ.get('XGREP_UPDATE_CHECK'), 'cwd': os.getcwd()}))\n"
        "sys.stderr.write('warning: codebase is very large; skipping cross-file analysis\\n' * 2)\n"
        "sys.stderr.write('scanned 3 files\\n')\n"
        "out(args[args.index('-o') + 1])\n"
    )
    monkeypatch.setattr(xg, "BINARY", _fake(tmp_path, body))
    home, out, trace = tmp_path / "work" / "home", tmp_path / "work" / "cbom.json", Trace()
    home.mkdir()
    xg.run_xgrep(repo, out, home, trace, timeout=30)
    assert json.loads(out.read_text()) == CBOM
    seen = json.loads((home / "seen.json").read_text())
    assert seen["args"] == ["sbom", "--no-telemetry", "--include", "cbom", "-o", str(out), str(repo)]
    assert seen["check"] == "0" and Path(seen["cwd"]).resolve() == repo.resolve()
    warnings = [n for n in trace._items if n.startswith("tool warning:")]
    assert warnings == ["tool warning: warning: codebase is very large; skipping cross-file analysis"]  # once
    out.unlink()
    monkeypatch.setattr(xg, "BINARY", _fake(tmp_path, "sys.stderr.write('license check failed\\n'); sys.exit(1)"))
    with pytest.raises(RuntimeError, match="xgrep_no_output rc=1: license check failed"):
        xg.run_xgrep(repo, out, home, Trace(), timeout=30)
    monkeypatch.setattr(xg, "BINARY", _fake(tmp_path, "import time; time.sleep(30)"))
    with pytest.raises(TimeoutError, match="xgrep_timeout"):
        xg.run_xgrep(repo, out, home, Trace(), timeout=0.5)


def test_pqcheck_policy_findings_are_no_error_and_no_llm_key_reaches_it(tmp_path, repo, monkeypatch):
    pq = _worker("pqcheck")
    body = (
        "assert not any(k in os.environ for k in ('ANTHROPIC_API_KEY', 'OPENAI_API_KEY'))\n"
        "out(args[args.index('-o') + 1]); sys.exit(1)\n"  # 1 = the policy flags findings
    )
    monkeypatch.setattr(pq, "BINARY", _fake(tmp_path, body))
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    trace, out = Trace(), tmp_path / "work" / "cbom.json"
    pq.run_pqcheck(repo, out, trace, timeout=30)
    assert json.loads(out.read_text()) == CBOM
    binary, *args = _cmd(trace, "pqcheck cmd: ")
    assert args == ["scan", str(repo), "--policy", "cryptoct-advisory", "--format", "cbom", "-o", str(out)]
    assert any(n.startswith("pqcheck exit code 1 (output written)") for n in trace._items)
    out.unlink()
    monkeypatch.setattr(pq, "BINARY", _fake(tmp_path, "sys.stderr.write('unknown policy\\n'); sys.exit(2)"))
    with pytest.raises(RuntimeError, match="pqcheck_no_output rc=2: unknown policy"):
        pq.run_pqcheck(repo, out, Trace(), timeout=30)


@pytest.mark.parametrize("name, function", [("qdarpan", "qdarpan_version"), ("xgrep", "xgrep_version"),
                                            ("pqcheck", "pqcheck_version")])  # fmt: skip
def test_the_version_is_read_from_the_tools_own_words(tmp_path, monkeypatch, name, function):
    worker = _worker(name)
    monkeypatch.setattr(worker, "BINARY", _fake(tmp_path, f"print('{name} version 1.4.2 (build abc)')"))
    assert getattr(worker, function)() == "1.4.2"
    monkeypatch.setattr(worker, "BINARY", _fake(tmp_path, "print('nightly')"))
    assert getattr(worker, function)() == "nightly"
    monkeypatch.setattr(worker, "BINARY", str(tmp_path / "not-installed"))
    assert getattr(worker, function)() is None
