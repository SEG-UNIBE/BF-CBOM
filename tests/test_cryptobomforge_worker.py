"""cryptobomforge worker: crypto query selection; an empty CodeQL result goes through cryptobom-forge like any other;
the tool's input and output never come from the scanned repository."""

import json
from pathlib import Path

import pytest

from common.models import Trace
from workers.cryptobomforge import main as cw


def test_crypto_queries_only_for_python_and_cpp(monkeypatch):
    monkeypatch.delenv("CRYPTOBOMFORGE_QUERIES_JAVA", raising=False)
    assert cw.crypto_query_for("python").endswith("experimental/cryptography/inventory/new_models")
    assert cw.crypto_query_for("cpp").startswith("codeql/cpp-queries:")
    assert cw.crypto_query_for("java") is None
    monkeypatch.setenv("CRYPTOBOMFORGE_QUERIES_JAVA", "/q/java-allalg")
    assert cw.crypto_query_for("java") == "/q/java-allalg"


def test_an_empty_codeql_result_is_converted_by_cryptobom_forge_not_replaced(tmp_path, monkeypatch):
    """CodeQL found nothing: the worker still runs cryptobom-forge, which writes its own empty draft document, instead
    of returning an empty CycloneDX CBOM of its own (every stored CryptobomForge CBOM is the tool's)."""
    driver = {"name": "CodeQL", "organization": "GitHub", "semanticVersion": "2.23.0"}
    empty_sarif = {"version": "2.1.0", "runs": [{"tool": {"driver": driver}, "results": []}]}
    draft = {"bomFormat": "CBOM", "specVersion": "1.4-cbom-1.0", "metadata": {}}  # the tool's: no components key
    converted = []

    def clone(git_url, branch, target_dir, commit=None):
        repo = Path(target_dir)  # like clone_repo: the target directory is the checkout
        repo.mkdir()
        (repo / "a.py").write_text("import hashlib\n", encoding="utf-8")
        return str(repo)

    def codeql(self, repo_path, lang, work_dir, trace):
        sarif = Path(work_dir, "results.sarif")
        sarif.write_text(json.dumps(empty_sarif), encoding="utf-8")
        return str(sarif)

    def cryptobom(self, sarif_path, output_path, trace):
        converted.append(json.loads(Path(sarif_path).read_text(encoding="utf-8"))["runs"][0]["results"])
        Path(output_path).write_text(json.dumps(draft), encoding="utf-8")
        return True

    monkeypatch.setattr(cw, "clone_repo", clone)
    monkeypatch.setattr(cw.CryptobomForgeClient, "_run_codeql_scan", codeql)
    monkeypatch.setattr(cw.CryptobomForgeClient, "_run_cryptobom", cryptobom)
    trace = Trace()
    out = cw.CryptobomForgeClient(timeout_sec=30).generate_cbom("http://git/x.git", main_language="python", trace=trace)
    assert json.loads(out) == draft and converted == [[]]  # the empty SARIF reached the tool
    assert any("codeql results: 0" in n for n in trace._items)
    assert not hasattr(cw, "_empty_cbom")


def test_files_the_repository_ships_are_never_the_tools_input_or_output(tmp_path, monkeypatch):
    """A repository that commits a `*.sarif` or a `cbom.json` at its root: cryptobom-forge converts CodeQL's own SARIF,
    and when it writes nothing the job fails instead of returning the repository's file (review of 2026-12-03)."""
    driver = {"name": "CodeQL", "organization": "GitHub", "semanticVersion": "2.23.0"}
    sarif_of = {"version": "2.1.0", "runs": [{"tool": {"driver": driver}, "results": []}]}
    inputs = []

    def clone(git_url, branch, target_dir, commit=None):
        repo = Path(target_dir)
        repo.mkdir()
        (repo / "a.py").write_text("import hashlib\n", encoding="utf-8")
        (repo / "committed.sarif").write_text('{"committed": true}', encoding="utf-8")
        (repo / "cbom.json").write_text('{"committed": true}', encoding="utf-8")
        return str(repo)

    def codeql(self, repo_path, lang, work_dir, trace):
        assert not Path(work_dir).resolve().is_relative_to(Path(repo_path).resolve())
        sarif = Path(work_dir, "codeql-python-results.sarif")
        sarif.write_text(json.dumps(sarif_of), encoding="utf-8")
        return str(sarif)

    def cryptobom_writes_nothing(self, sarif_path, output_path, trace):
        inputs.append(json.loads(Path(sarif_path).read_text(encoding="utf-8")))
        return True

    monkeypatch.setattr(cw, "clone_repo", clone)
    monkeypatch.setattr(cw.CryptobomForgeClient, "_run_codeql_scan", codeql)
    monkeypatch.setattr(cw.CryptobomForgeClient, "_run_cryptobom", cryptobom_writes_nothing)
    with pytest.raises(OSError):
        cw.CryptobomForgeClient(timeout_sec=60).generate_cbom("http://git/x.git", main_language="python", trace=Trace())
    assert inputs == [sarif_of]  # CodeQL's SARIF, not the committed one


def test_a_job_out_of_time_is_a_timeout_not_an_error(monkeypatch):
    client = cw.CryptobomForgeClient(timeout_sec=10)  # 10 s minus the 20 s reserve: nothing left
    monkeypatch.setattr(cw.subprocess, "run", lambda *a, **k: pytest.fail("no tool runs without time"))
    with pytest.raises(TimeoutError, match="codeql_create_timeout"):
        client._codeql_create_db("/repo", "/db", "python", Trace())
