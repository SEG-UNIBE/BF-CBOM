"""cryptobomforge worker: crypto query selection; the three commands of a scan; what the worker adds to CodeQL's
SARIF before the tool reads it; an empty CodeQL result goes through cryptobom-forge like any other; the tool's input
and output never come from the scanned repository."""

import json
import subprocess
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
    and when it writes nothing the job fails instead of returning the repository's file."""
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


def _clone_with(files: dict[str, str]):
    def clone(git_url, branch, target_dir, commit=None):
        for path, text in files.items():
            (Path(target_dir) / path).parent.mkdir(parents=True, exist_ok=True)
            (Path(target_dir) / path).write_text(text, encoding="utf-8")
        return str(target_dir)

    return clone


def test_a_scan_is_codeql_create_then_the_crypto_query_then_cryptobom_forge(monkeypatch):
    """The three commands as the worker issues them: the database from the checkout, the crypto query of the language
    with snippets in the SARIF, and cryptobom-forge on that SARIF. C/C++ is extracted without the project's build."""
    sarif_of = {"version": "2.1.0", "runs": [{"results": [{"ruleId": "py/x"}, {"ruleId": "py/y"}]}]}
    calls: list[list[str]] = []

    def run(cmd, **kwargs):
        calls.append(list(cmd))
        assert kwargs["check"] and kwargs["timeout"] > 0
        if cmd[:3] == ["codeql", "database", "create"]:
            Path(cmd[3]).mkdir()
        elif cmd[:3] == ["codeql", "database", "analyze"]:
            Path(cmd[cmd.index("--output") + 1]).write_text(json.dumps(sarif_of), encoding="utf-8")
        elif cmd[:2] == ["cryptobom", "generate"]:
            Path(cmd[cmd.index("--output-file") + 1]).write_text('{"bomFormat": "CBOM"}', encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(cw.subprocess, "run", run)
    monkeypatch.setattr(cw, "clone_repo", _clone_with({"a.py": "import hashlib\n"}))
    monkeypatch.delenv("CODEQL_RAM_MB", raising=False)
    trace = Trace()
    client = cw.CryptobomForgeClient(timeout_sec=600)
    out = client.generate_cbom("http://git/x.git", main_language="Python", trace=trace, commit="a" * 40)
    assert out == '{"bomFormat": "CBOM"}' and any(n == "codeql results: 2" for n in trace._items)
    create, analyze, forge = calls
    work = Path(create[3]).parent
    repo, db, sarif = str(work / "repo"), str(work / "codeql-db-python"), str(work / "codeql-python-results.sarif")
    assert create == ["codeql", "database", "create", db, "--language", "python", "--source-root", repo]
    assert analyze == ["codeql", "database", "analyze", db, cw.CRYPTO_QUERIES["python"], "--format", "sarifv2.1.0",
                       "--sarif-add-snippets", "--output", sarif, "--ram=4096"]  # fmt: skip
    assert forge == ["cryptobom", "generate", sarif, "--output-file", str(work / "cbom.json")]

    calls.clear()
    monkeypatch.setattr(cw, "clone_repo", _clone_with({"src/a.c": "int main(){}\n", "src/b.h": "", "tool.py": ""}))
    monkeypatch.setenv("CODEQL_RAM_MB", "100")  # below the floor
    trace = Trace()
    client.generate_cbom("http://git/x.git", main_language=None, trace=trace)  # no metadata: the files decide
    assert "language metadata=None; detected from files='cpp'" in trace._items
    assert calls[0][-4:] == ["--source-root", calls[0][-3], "--build-mode", "none"] and calls[0][5] == "cpp"
    assert calls[1][4] == cw.CRYPTO_QUERIES["cpp"] and calls[1][-1] == "--ram=512"


def test_a_language_without_a_crypto_query_and_a_failing_codeql_end_the_job(monkeypatch):
    monkeypatch.delenv("CRYPTOBOMFORGE_QUERIES_JAVA", raising=False)
    monkeypatch.setattr(cw.subprocess, "run", lambda *a, **k: pytest.fail("no tool runs for an unsupported language"))
    monkeypatch.setattr(cw, "clone_repo", _clone_with({"A.java": "class A {}\n"}))
    with pytest.raises(RuntimeError, match="unsupported_language: no crypto query for java"):
        cw.CryptobomForgeClient(timeout_sec=600).generate_cbom("http://git/x.git", main_language="Java", trace=Trace())
    monkeypatch.setattr(cw, "clone_repo", _clone_with({"README.md": "x\n"}))
    with pytest.raises(RuntimeError, match="^unsupported_language$"):
        cw.CryptobomForgeClient(timeout_sec=600).generate_cbom("http://git/x.git", trace=Trace())
    monkeypatch.setattr(cw, "clone_repo", lambda *a, **k: None)
    with pytest.raises(RuntimeError, match="git_clone_failed"):
        cw.CryptobomForgeClient(timeout_sec=600).generate_cbom("http://git/x.git", trace=Trace())

    def failing(cmd, **kwargs):
        raise subprocess.CalledProcessError(2, cmd, output=b"", stderr=b"A fatal error occurred: out of disk")

    monkeypatch.setattr(cw.subprocess, "run", failing)
    monkeypatch.setattr(cw, "clone_repo", _clone_with({"a.py": "x = 1\n"}))
    trace = Trace()
    with pytest.raises(RuntimeError, match="codeql_scan_failed"):
        cw.CryptobomForgeClient(timeout_sec=600).generate_cbom("http://git/x.git", main_language="python", trace=trace)
    assert "codeql create failed for python" in trace.text() and "out of disk" in trace.text()


def test_the_language_is_the_one_with_the_most_source_files_outside_dependencies(tmp_path):
    for path in ("a.py", "pkg/b.py", "web/app.ts", "node_modules/x/i.js", "node_modules/x/j.js", "vendor/v.go",
                 "build/gen1.java", "build/gen2.java", "build/gen3.java"):  # fmt: skip
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("")
    assert cw._detect_language(str(tmp_path)) == "python"
    assert cw._detect_language(str(tmp_path / "node_modules")) == "javascript"
    (tmp_path / "docs").mkdir()
    assert cw._detect_language(str(tmp_path / "docs")) is None


def test_the_sarif_handed_to_cryptobom_forge_keeps_every_region_codeql_wrote(tmp_path):
    """Before cryptobom-forge reads CodeQL's SARIF the worker fills in what a location lacks: a `contextRegion` next to
    the region and one inside it, each a copy of the region, and an empty `snippet`. What CodeQL wrote stays: with
    `--sarif-add-snippets` it writes region, context region and both snippets, so only the copy inside the region is
    added and no line of a finding moves. A file that has everything is not rewritten."""
    region = {"startLine": 12, "startColumn": 5, "endColumn": 30, "snippet": {"text": "h = hashlib.sha256()"}}
    context = {"startLine": 10, "endLine": 14, "snippet": {"text": "..."}}
    location = {"physicalLocation": {"artifactLocation": {"uri": "a.py"}, "region": dict(region),
                                     "contextRegion": dict(context)}}  # fmt: skip
    path = tmp_path / "codeql.sarif"
    path.write_text(
        json.dumps({"runs": [{"results": [{"ruleId": "py/x", "locations": [location]}]}]}), encoding="utf-8"
    )
    client = cw.CryptobomForgeClient(timeout_sec=30)
    assert client._ensure_context_region(str(path)) is True
    (result,) = json.loads(path.read_text())["runs"][0]["results"]
    phys = result["locations"][0]["physicalLocation"]
    assert result["ruleId"] == "py/x" and phys["artifactLocation"] == {"uri": "a.py"}
    assert phys["contextRegion"] == context  # CodeQL's context window, as written
    assert phys["region"] == {**region, "contextRegion": region}  # the one addition: the region again, inside itself
    written = path.read_bytes()
    assert client._ensure_context_region(str(path)) is False and path.read_bytes() == written  # nothing left to add

    bare = {"startLine": 7, "startColumn": 1, "endColumn": 9}
    partial = {"runs": [{"results": [
        {"locations": [{"physicalLocation": {"artifactLocation": {"uri": "b.py"}, "region": dict(bare)}}],
         "relatedLocations": [{"physicalLocation": {"region": {"startLine": 3}}}, {"message": {"text": "no place"}}]},
        {"locations": [{"physicalLocation": {"artifactLocation": {"uri": "c.py"}}}]}]}]}  # fmt: skip
    path = tmp_path / "partial.sarif"
    path.write_text(json.dumps(partial), encoding="utf-8")
    assert client._ensure_context_region(str(path)) is True
    first, second = json.loads(path.read_text())["runs"][0]["results"]
    phys = first["locations"][0]["physicalLocation"]
    assert phys["artifactLocation"] == {"uri": "b.py"}
    assert {k: phys["region"][k] for k in bare} == bare and phys["region"]["snippet"] == {"text": ""}
    assert {k: phys["contextRegion"][k] for k in bare} == bare and phys["contextRegion"]["snippet"] == {"text": ""}
    related = first["relatedLocations"][0]["physicalLocation"]
    assert related["region"]["startLine"] == related["contextRegion"]["startLine"] == 3
    assert first["relatedLocations"][1] == {"message": {"text": "no place"}}
    assert second == partial["runs"][0]["results"][1]  # no region: nothing to copy

    broken = tmp_path / "broken.sarif"
    broken.write_text("{not json", encoding="utf-8")
    assert client._ensure_context_region(str(broken)) is False and broken.read_text() == "{not json"
