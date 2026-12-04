"""Corpus builder exclusions, first-party grep scope and pruning (common/corpus.py)."""

import json
import re
import subprocess
import zipfile
from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml

from common import corpus
from common.utils import commit_as_of

CORPUS_DIR = Path(__file__).resolve().parents[1] / "experiments" / "corpus"


def test_reviewed_exclusions_have_reasons():
    ex = corpus.load_exclusions()
    assert ex["repos"] and all(reason for reason in ex["repos"].values())
    assert "seg-unibe/bf-cbom" in ex["repos"] and ex["patterns"]


def test_pilot_sets_are_excluded_by_their_files(tmp_path):
    """Every repository a pilot run scanned is excluded, read from the pilot's own corpus file; a reviewed entry
    keeps its reason."""
    (tmp_path / "pilot.yaml").write_text(yaml.safe_dump({"repos": [{"full_name": "Acme/App"}, {"full_name": "o/gen"}]}))
    path = tmp_path / "exclusions.yaml"
    path.write_text(
        yaml.safe_dump({"repos": [{"full_name": "o/gen", "reason": "generator"}], "pilot_sets": ["pilot.yaml"]})
    )
    ex = corpus.load_exclusions(path)
    assert ex["repos"] == {"o/gen": "generator", "acme/app": "pilot set (pilot.yaml)"}
    assert corpus.exclusion_reason("acme/APP", patterns=[], exclusions=ex) == "pilot set (pilot.yaml)"
    # the paper's corpus: the three pilot files, so none of their repositories can be drawn
    shipped = corpus.load_exclusions()["repos"]
    for name in ("pilot-2026-10-08-all.yaml", "pilot-2026-10-22.yaml", "icpc-2026.yaml"):
        repos = yaml.safe_load((CORPUS_DIR / name).read_text(encoding="utf-8"))["repos"]
        assert repos and all(r["full_name"].lower() in shipped for r in repos), name


def test_exclusion_reason_in_order_of_precedence():
    ex = {"repos": {"ibm/cbomkit": "generator"}, "patterns": [("benchmark", "benchmarks of any kind")]}
    tailored = {"tuned": frozenset({"apache/kafka"})}

    def reason(name):
        return corpus.exclusion_reason(name, patterns=["cbom"], exclusions=ex, tailored=tailored)

    assert reason("apache/kafka") == "tailored_on of tuned (tools.yaml)"
    assert reason("IBM/cbomkit") == "generator"
    assert reason("acme/crypto-benchmark") == "benchmarks of any kind (benchmark)"
    assert reason("acme/my-cbom-tool") == "name pattern" and reason("acme/webapp") is None


def test_grep_pathspecs_cover_first_party_source_only():
    specs = corpus.grep_pathspecs("Java")
    assert specs[0] == "*.java" and ":(exclude,glob,icase)**/test/**" in specs
    assert ":(exclude,glob,icase)**/vendor/**" in specs
    py = corpus.grep_pathspecs("Python")
    assert py[0] == "*.py" and ":(exclude,glob,icase)**/test_*.py" in py and ":(exclude,glob,icase)**/conftest.py" in py
    go = corpus.grep_pathspecs("Go")
    assert go[0] == "*.go" and ":(exclude,glob,icase)**/*_test.go" in go and ":(exclude,glob,icase)**/testdata/**" in go


def test_git_grep_reads_the_pathspecs_as_meant(tmp_path):
    """A real `git grep` with the pathspecs: test modules and non-first-party directories (any letter case) stay out."""
    files = ["pkg/core.py", "pkg/test_core.py", "pkg/core_test.py", "conftest.py", "Tests/helpers.py", "Docs/x.py",
             "vendor/lib.py", "src/app.py"]  # fmt: skip
    for f in files:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("import hashlib\n", encoding="utf-8")
    env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "PATH": "/usr/bin:/bin:/usr/local/bin"}
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, env=env)
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True, env=env)
    grep = subprocess.run(
        ["git", "-C", str(tmp_path), "grep", "-l", "-E", "hashlib", "--", *corpus.grep_pathspecs("Python")],
        capture_output=True, text=True, env=env, check=False,
    )  # fmt: skip
    assert sorted(grep.stdout.split()) == ["pkg/core.py", "src/app.py"]


def test_go_crypto_pattern_matches_crypto_imports_not_rand_alone():
    pattern = re.compile(corpus.CRYPTO_PATTERNS["go"])
    assert pattern.search('\t"crypto/aes"') and pattern.search('import "crypto/tls"')
    assert pattern.search('\tcrand "crypto/rand"\n\t"golang.org/x/crypto/pbkdf2"')
    assert not pattern.search('\t"crypto/rand"') and not pattern.search('"github.com/acme/crypto/aes"')
    assert corpus.CorpusParams().languages == ["Java", "Python", "Go"]


def test_prune_corpus_drops_repos_with_timeouts(tmp_path):
    exp = tmp_path / "e0"
    exp.mkdir()
    record = {"name": "e0", "tools": ["t1", "t2", "t3"],
              "repos": [{"full_name": n, "commit": "0" * 40} for n in ("a/x", "b/y", "c/z")]}  # fmt: skip
    (exp / "_experiment.yaml").write_text(yaml.safe_dump(record), encoding="utf-8")
    runs = [
        ("a__x@000000000000", "original", "t1", {"status": "timeout"}),
        ("a__x@000000000000", "original", "t2", {"status": "ok"}),
        ("b__y@000000000000", "original", "t1", {"status": "ok"}),
        ("b__y@000000000000", "ins-x-direct-abcdef", "t2", {"status": "timeout"}),  # a mutant: not the repo's
        ("b__y@000000000000", "original", "gone", {"status": "timeout"}),  # a tool the record no longer names
        ("c__z@000000000000", "original", "t3", {"status": "error"}),
        ("c__z@000000000000", "original", "t2", {"status": "ok", "oom_kills": 1}),  # read as `oom`
    ]
    for repo, variant, tool, meta in runs:
        d = exp / repo / variant / tool
        d.mkdir(parents=True)
        (d / "run1.meta.json").write_text(json.dumps({**meta, "worker": tool}))
    corpus_in = {"repos": [{"full_name": "a/x"}, {"full_name": "b/y"}, {"full_name": "c/z"}]}
    out = corpus.prune_corpus(corpus_in, exp)
    assert [r["full_name"] for r in out["repos"]] == ["b/y", "c/z"]
    assert out["pruned"] == [{"full_name": "a/x", "reason": "timed out in e0", "runs": ["t1:timeout"]}]
    assert out["pruned_from"] == "e0"
    both = corpus.prune_corpus(corpus_in, exp, statuses=("timeout", "error"))
    assert [r["full_name"] for r in both["repos"]] == ["b/y"]
    oom = corpus.prune_corpus(corpus_in, exp, statuses=("oom",))
    assert oom["pruned"] == [{"full_name": "c/z", "reason": "timed out in e0", "runs": ["t2:oom"]}]


def test_repo_size_cap_is_fixed_unless_set():
    assert corpus.repo_size_cap_mb({}) == corpus.DEFAULT_MAX_REPO_SIZE_MB == 1536
    assert corpus.repo_size_cap_mb({"GITSERVER_MEMORY": "4g"}) == 1536  # the git server's memory does not move it
    assert corpus.repo_size_cap_mb({"CORPUS_MAX_REPO_SIZE_MB": "300"}) == 300
    assert corpus.repo_size_cap_mb({"CORPUS_MAX_REPO_SIZE_MB": "0"}) is None


def test_size_cells_are_clamped_to_the_cap():
    bins = [(300, 3000), (3000, 30000), (30000, 300000)]
    assert corpus.clamp_size_bins(bins, None) == bins
    assert corpus.clamp_size_bins(bins, 1024) == bins  # the top cell ends at 293 MB, below the cap
    assert corpus.clamp_size_bins(bins, 200) == [(300, 3000), (3000, 30000), (30000, 204800)]
    assert corpus.clamp_size_bins(bins, 20) == [(300, 3000), (3000, 20480)]


def _params(**kw) -> corpus.CorpusParams:
    base = dict(languages=["Java"], per_cell=2, star_bins=[(1, None)], size_bins_kb=[(300, None)], crypto_filter=False,
                max_repo_size_mb=1024)  # fmt: skip
    return corpus.CorpusParams(**{**base, **kw})


def _build(monkeypatch, params, population, **kw):
    monkeypatch.setattr(corpus, "search_cell", lambda *a, **k: (list(population), len(population), 1))
    monkeypatch.setattr(corpus, "resolve_remote_commit", lambda url, branch: "f" * 40)
    monkeypatch.setattr(corpus.time, "sleep", lambda s: None)
    return corpus.build_corpus(
        params, None, log=lambda m: None, exclusions={"repos": {}, "patterns": []}, tailored={}, **kw
    )


def test_a_candidate_whose_commit_does_not_resolve_is_listed_as_excluded(monkeypatch):
    lost = {"full_name": "lost/repo", "git_url": "lost", "branch": "main", "size_kb": 500, "stars": 1}
    kept = {"full_name": "kept/repo", "git_url": "kept", "branch": "main", "size_kb": 500, "stars": 1}
    monkeypatch.setattr(corpus, "search_cell", lambda *a, **k: ([lost, kept], 2, 1))
    monkeypatch.setattr(corpus, "resolve_remote_commit", lambda url, branch: None if url == "lost" else "f" * 40)
    monkeypatch.setattr(corpus.time, "sleep", lambda s: None)
    out = corpus.build_corpus(
        _params(), None, log=lambda m: None, exclusions={"repos": {}, "patterns": []}, tailored={}
    )
    assert [r["full_name"] for r in out["repos"]] == ["kept/repo"]
    assert out["excluded"] == [{"full_name": "lost/repo", "reason": "commit not resolved"}]
    assert out["stats"]["unresolved"] == 1


def test_a_clone_or_grep_past_its_time_counts_as_a_failed_clone(monkeypatch):
    monkeypatch.setattr(corpus, "grep_reads_patterns", lambda: True)

    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs.get("timeout"))

    monkeypatch.setattr(corpus.subprocess, "run", slow)
    assert corpus.check_candidate("u", "main", "Python") is None


def test_a_frame_is_written_whole_or_not_at_all(tmp_path, monkeypatch):
    path = tmp_path / "corpus-frame.yaml"
    corpus.write_frame({"cells": [1]}, path)

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(corpus.yaml, "dump", interrupted)
    with pytest.raises(KeyboardInterrupt):
        corpus.write_frame({"cells": [2]}, path)
    assert corpus.read_frame(path) == {"cells": [1]}  # the earlier frame stands


def test_build_corpus_excludes_repos_above_the_cap(monkeypatch):
    big = {"full_name": "big/repo", "git_url": "u", "branch": "main", "size_kb": 2 * 1024 * 1024, "stars": 1}
    small = {"full_name": "small/repo", "git_url": "u", "branch": "main", "size_kb": 500, "stars": 1}
    out = _build(monkeypatch, _params(size_bins_kb=[(300, 3_000_000)]), [big, small])
    assert [r["full_name"] for r in out["repos"]] == ["small/repo"]
    assert out["excluded"][0]["reason"] == "repo size 2048 MB > cap 1024 MB"
    assert out["params"]["max_repo_size_mb"] == 1024 and out["params"]["size_bins_kb"] == [[300, 1024 * 1024]]


def test_a_repo_exactly_at_the_cap_is_sampled(monkeypatch):
    at = {"full_name": "at/cap", "git_url": "u", "branch": "main", "size_kb": 1024 * 1024, "stars": 1}
    over = {"full_name": "over/cap", "git_url": "u", "branch": "main", "size_kb": 1024 * 1024 + 1, "stars": 1}
    unknown = {"full_name": "no/size", "git_url": "u", "branch": "main", "size_kb": None, "stars": 1}
    out = _build(monkeypatch, _params(per_cell=3, size_bins_kb=[(300, 3_000_000)]), [at, over, unknown])
    assert sorted(r["full_name"] for r in out["repos"]) == ["at/cap", "no/size"]
    assert [e["full_name"] for e in out["excluded"]] == ["over/cap"]


def test_the_builders_defaults_are_the_parameters_of_the_papers_draw():
    """`make corpus --per-cell 6` with nothing else gives the paper's corpus: seed, bins, size cap, name patterns and
    the push window are the builder's defaults, as the committed corpus records them."""
    recorded = yaml.safe_load((CORPUS_DIR / "corpus-pc6.yaml").read_text(encoding="utf-8"))["params"]
    params = corpus.CorpusParams(per_cell=recorded["per_cell"], max_repo_size_mb=corpus.DEFAULT_MAX_REPO_SIZE_MB)
    assert params.seed == recorded["seed"] == 20261015 and params.languages == recorded["languages"]
    assert [list(b) for b in params.star_bins] == recorded["star_bins"]
    clamped = corpus.clamp_size_bins(params.size_bins_kb, params.max_repo_size_mb)
    assert [list(b) for b in clamped] == recorded["size_bins_kb"] and params.per_language == recorded["per_language"]
    assert params.exclude_patterns == recorded["exclude_patterns"] and params.crypto_filter is recorded["crypto_filter"]
    assert params.max_repo_size_mb == recorded["max_repo_size_mb"] and params.only is None
    assert params.snippet_libraries is False and "snippet_libraries" not in recorded
    window = date.fromisoformat(recorded["search_date"]) - date.fromisoformat(recorded["pushed_since"])
    assert window == timedelta(days=params.pushed_within_days) == timedelta(days=365)


def test_bins_are_half_open_configurable_and_the_quota_is_per_cell():
    assert corpus.parse_bins("50-300,300-2000,2000-") == [(50, 300), (300, 2000), (2000, None)]
    assert corpus.bin_query(50, 300) == "50..299" and corpus.bin_query(2000, None) == ">=2000"
    assert corpus.cell_query("Java", (50, 300), (300, None), "2025-10-29") == (
        "language:Java stars:50..299 size:>=300 pushed:>=2025-10-29 archived:false fork:false"
    )
    for bad in ("", "50-300,400-", "50-300,300-2000,2000"):
        with pytest.raises(ValueError):
            corpus.parse_bins(bad)
    p = corpus.CorpusParams(max_repo_size_mb=None)
    assert (p.cells_per_language, p.per_cell, p.per_language) == (9, 2, 18)  # 3 x 3 cells x 2 = 18 per language
    assert corpus.CorpusParams(per_cell=3, max_repo_size_mb=None).per_language == 27
    assert corpus.clamp_size_bins([(300, 3000), (3000, None)], 20) == [
        (300, 3000),
        (3000, 20480),
    ]  # the open bin ends at the cap


class _FakeGitHub:
    """A search API over a fixed population: `created:A..B` and `page` are honored, at most 1000 results per query."""

    def __init__(self, n: int, start=date(2015, 1, 1), per_day=1):
        self.repos = [
            {"full_name": f"o/r{i}", "clone_url": f"u{i}", "default_branch": "main", "language": "Java",
             "stargazers_count": 10, "size_kb": 500, "size": 500, "pushed_at": "2026-01-01T00:00:00Z",
             "created_at": (start + timedelta(days=i // per_day)).isoformat(), "topics": ["crypto", "a"]}
            for i in range(n)
        ]  # fmt: skip
        self.calls: list[tuple[str, int, int]] = []

    def __call__(self, q, token, *, page=1, per_page=100):
        self.calls.append((q, page, per_page))
        m = re.search(r"created:(\S+)\.\.(\S+)", q)
        pool = self.repos
        if m:
            lo, hi = m.group(1), m.group(2)
            pool = [r for r in pool if lo <= r["created_at"][:10] <= hi]
        start = (page - 1) * per_page
        return pool[start : min(start + per_page, corpus.SEARCH_LIMIT)], len(pool)


def test_search_cell_enumerates_the_whole_population_by_pages_and_date_splits(monkeypatch):
    gh = _FakeGitHub(2_500, per_day=4)  # 625 days, 2500 repos: above the API's 1000, so the dates are split
    monkeypatch.setattr(corpus, "_search", gh)
    monkeypatch.setattr(corpus.time, "sleep", lambda s: None)
    repos, total, n_requests = corpus.search_cell("Java", (1, None), (300, None), "2025-01-01", None, pause=0)
    assert total == 2_500 and len(repos) == 2_500 and len({r["full_name"] for r in repos}) == 2_500
    assert repos[0]["topics"] == ["a", "crypto"] and repos[0]["created_at"].startswith("2015-")
    assert n_requests == len(gh.calls) and all(
        len(gh(q, None, page=p, per_page=pp)[0]) <= 100 for q, p, pp in gh.calls[:3]
    )
    assert max(p for _, p, _ in gh.calls) <= 10  # never past the limit of 1000 per query
    small = _FakeGitHub(150)
    monkeypatch.setattr(corpus, "_search", small)
    repos, total, n_requests = corpus.search_cell("Java", (1, None), (300, None), "2025-01-01", None, pause=0)
    assert (total, len(repos), n_requests) == (150, 150, 3)  # two pages plus the count query


def test_the_draw_is_uniform_over_the_cell_reproducible_and_recorded(monkeypatch):
    population = [
        {"full_name": f"o/r{i}", "git_url": "u", "branch": "main", "size_kb": 500, "stars": 5, "topics": ["x"]}
        for i in range(40)
    ]
    out = _build(monkeypatch, _params(per_cell=3, seed=7), population)
    again = _build(monkeypatch, _params(per_cell=3, seed=7), list(reversed(population)))  # the API's order varies
    other = _build(monkeypatch, _params(per_cell=3, seed=8), population)
    names = [r["full_name"] for r in out["repos"]]
    assert len(names) == 3 and names == [r["full_name"] for r in again["repos"]]
    assert names != [r["full_name"] for r in other["repos"]]
    (cell,) = out["cells"]
    assert cell == {"language": "Java", "stars": [1, None], "size_kb": [300, 1024 * 1024], "population": 40,
                    "enumerated": 40, "tried": 3, "sampled": 3, "quota": 3}  # fmt: skip
    assert out["params"]["per_cell"] == 3 and out["params"]["per_language"] == 3 and out["params"]["search_date"]
    assert out["repos"][0]["stratum"] == {"stars": [1, None], "size_kb": [300, 1024 * 1024]}
    assert out["repos"][0]["topics"] == ["x"] and "crypto_apis" not in out["repos"][0]  # no crypto filter here
    assert out["stats"]["requests"] == 1


def test_the_crypto_prefilter_records_the_api_families_as_a_covariate(monkeypatch):
    population = [{"full_name": "o/a", "git_url": "ua", "branch": "main", "size_kb": 500, "stars": 5},
                  {"full_name": "o/b", "git_url": "ub", "branch": "main", "size_kb": 500, "stars": 5}]  # fmt: skip
    families = {"ua": ["JCA", "BouncyCastle"], "ub": []}  # o/a matches two families, o/b none

    def fake_check(git_url, branch, language, commit=None, libraries=False):
        return {"apis": families[git_url]}

    monkeypatch.setattr(corpus, "check_candidate", fake_check)
    out = _build(monkeypatch, _params(per_cell=2, crypto_filter=True), population)
    assert [r["full_name"] for r in out["repos"]] == ["o/a"] and out["repos"][0]["crypto_apis"] == [
        "JCA",
        "BouncyCastle",
    ]
    assert out["excluded"] == [{"full_name": "o/b", "reason": "no first-party crypto usage"}]
    assert set(corpus.CRYPTO_APIS) == {"java", "python", "go"} and "pyca" in corpus.CRYPTO_APIS["python"]
    assert re.search(corpus.CRYPTO_APIS["python"]["pyca"], "from cryptography.hazmat import x", flags=re.M)
    assert not re.search(corpus.CRYPTO_APIS["python"]["pyca"], "import cryptography_tools", flags=re.M)


def test_the_crypto_check_refuses_a_git_that_cannot_read_its_patterns(monkeypatch):
    """Apple's git reads neither `\\s` nor `\\b` in `grep -E`: the Python patterns would match nothing and every
    Python repository would be dropped as free of cryptography. The check says so instead of answering."""
    assert corpus.grep_reads_patterns() in (True, False)  # True in the runner and in CI (Linux), False on a Mac host
    monkeypatch.setattr(corpus, "grep_reads_patterns", lambda: False)
    assert corpus.check_candidate("u", "main", "C") == {"apis": ["unchecked"]}  # no patterns, nothing to read
    with pytest.raises(RuntimeError, match="in the runner"):
        corpus.check_candidate("u", "main", "Python")


def test_corpus_covariates_reach_the_experiment_record():
    from common.experiment import RepoSpec, _as_repo_spec, spec_to_dict

    item = {"full_name": "o/a", "git_url": "u", "branch": "main", "commit": "f" * 40, "language": "Java", "stars": 5,
            "size_kb": 500, "stratum": {"stars": [50, 300], "size_kb": [300, 3000]}, "crypto_apis": ["JCA"],
            "topics": ["crypto"], "created_at": "2020-01-01T00:00:00Z"}  # fmt: skip
    spec = _as_repo_spec(item)
    assert isinstance(spec, RepoSpec) and spec.stratum == {"stars": [50, 300], "size_kb": [300, 3000]}
    assert spec.crypto_apis == ["JCA"] and spec.topics == ["crypto"]
    assert _as_repo_spec({"full_name": "o/b"}).stratum is None and _as_repo_spec({"full_name": "o/b"}).topics is None
    from common.experiment import ExperimentSpec

    d = spec_to_dict(ExperimentSpec(name="x", repos=[spec], tools=["t"]))
    assert d["repos"][0]["stratum"] == item["stratum"] and d["repos"][0]["topics"] == ["crypto"]


def test_github_check_reports_the_quota_and_names_a_rejected_token(monkeypatch):
    class Resp:
        def __init__(self, code, data=None):
            self.status_code, self._data, self.text = code, data or {}, "Bad credentials"

        def json(self):
            return self._data

    quota = {"resources": {"search": {"remaining": 30, "limit": 30}, "core": {"remaining": 4999, "limit": 5000}}}
    monkeypatch.setattr(corpus.requests, "get", lambda *a, **k: Resp(200, quota))
    line = corpus.github_check("t0ken")
    assert "authenticated" in line and "search 30 of 30" in line and "t0ken" not in line
    monkeypatch.setattr(corpus.requests, "get", lambda *a, **k: Resp(401))
    with pytest.raises(RuntimeError, match="rejected the token"):
        corpus.github_check("t0ken")


def test_a_frame_is_reused_without_searching_nests_the_draws_and_caches_crypto_checks(monkeypatch):
    population = [{"full_name": f"o/r{i:02d}", "git_url": f"u{i}", "branch": "main", "size_kb": 500, "stars": 60}
                  for i in range(20)]  # fmt: skip
    clones: list[str] = []
    monkeypatch.setattr(
        corpus, "check_candidate", lambda url, branch, lang, **k: clones.append(url) or {"apis": ["JCA"]}
    )
    frame: dict = {}
    small = _build(monkeypatch, _params(per_cell=1, crypto_filter=True), population, frame=frame)
    cell = frame["cells"][0]
    assert cell["population"] == 20 and [r["full_name"] for r in cell["repos"]] == sorted(
        r["full_name"] for r in population
    )
    assert "commit" not in cell["repos"][0] and len(frame["crypto_checks"]) == len(clones) == 1
    monkeypatch.setattr(corpus, "search_cell", lambda *a, **k: pytest.fail("a reused frame must not search"))
    big = corpus.build_corpus(_params(per_cell=3, crypto_filter=True), None, log=lambda m: None,
                              exclusions={"repos": {}, "patterns": []}, tailored={}, frame=frame)  # fmt: skip
    names = [r["full_name"] for r in big["repos"]]
    assert len(names) == 3 and names[0] == small["repos"][0]["full_name"]  # the small draw sits inside the big one
    assert len(clones) == 3 and big["params"]["search_date"] == frame["search_date"]  # the first check was reused
    old = {**frame, "search_date": "2020-01-01", "cells": frame["cells"]}
    with pytest.raises(RuntimeError, match="has no cell"):
        corpus.build_corpus(_params(star_bins=[(1, 50), (50, None)]), None, log=lambda m: None,
                            exclusions={"repos": {}, "patterns": []}, tailored={}, frame=old)  # fmt: skip


def test_a_frame_survives_writing_and_reading(tmp_path):
    frame = {"search_date": "2026-10-30", "pushed_since": "2025-10-30",
             "cells": [{"language": "Go", "stars": [50, 300], "size_kb": [300, 3000], "query": "q", "population": 1,
                        "repos": [{"full_name": "a/b", "pushed_at": "2026-05-01T12:00:00Z", "topics": ["x"]}]}],
             "crypto_checks": {"a/b": {"commit": "0" * 40, "apis": ["stdlib"]}}}  # fmt: skip
    path = tmp_path / "corpus" / "c-frame.yaml"
    corpus.write_frame(frame, path)
    assert corpus.read_frame(path) == frame
    zipped = path.with_name("c-frame.yaml.zip")  # as the repository keeps the paper's frame
    with zipfile.ZipFile(zipped, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(path, arcname=path.name)
    assert corpus.read_frame(zipped) == frame


def test_a_frozen_redraw_repeats_the_draw_and_replaces_only_what_is_excluded(monkeypatch):
    """`as_of` makes the frame the record of a draw: the same exclusions give the same repositories at the same
    commits without one request, and a repository excluded afterwards gives way to the next candidate of its cell,
    which is pinned and checked as of that moment; every other repository stays."""
    population = [{"full_name": f"o/r{i:02d}", "git_url": f"u{i}", "branch": "main", "size_kb": 500, "stars": 60}
                  for i in range(20)]  # fmt: skip
    heads = iter(f"{i:040x}" for i in range(1, 100))  # every repo at a commit of its own, as on the day of the draw
    monkeypatch.setattr(corpus, "check_candidate", lambda url, branch, lang, **k: {"apis": ["JCA"]})
    frame: dict = {}
    params = _params(per_cell=3, crypto_filter=True)
    first = _build(monkeypatch, params, population, frame=frame)
    monkeypatch.setattr(corpus, "resolve_remote_commit", lambda url, branch: next(heads))
    first = corpus.build_corpus(params, None, log=lambda m: None, exclusions={"repos": {}, "patterns": []},
                                tailored={}, frame=frame)  # fmt: skip
    drawn = [(r["full_name"], r["commit"]) for r in first["repos"]]
    assert len({c for _, c in drawn}) == 3 and "as_of" not in first["params"]

    for name in ("search_cell", "resolve_remote_commit", "check_candidate", "commit_as_of"):
        monkeypatch.setattr(corpus, name, lambda *a, _name=name, **k: pytest.fail(f"a frozen redraw called {_name}"))
    when = "2026-10-30T15:05:23Z"
    again = corpus.build_corpus(params, None, log=lambda m: None, exclusions={"repos": {}, "patterns": []},
                                tailored={}, frame=frame, as_of=when)  # fmt: skip
    assert [(r["full_name"], r["commit"]) for r in again["repos"]] == drawn and again["params"]["as_of"] == when

    asked: list[tuple] = []
    monkeypatch.setattr(corpus, "commit_as_of", lambda url, branch, at: asked.append((url, branch, at)) or "a" * 40)
    monkeypatch.setattr(corpus, "check_candidate",
                        lambda url, branch, lang, commit=None, libraries=False:
                        asked.append((url, commit)) or {"apis": ["JSSE"]})  # fmt: skip
    gone = drawn[1][0]
    without = {"repos": {gone.lower(): "pilot set (p.yaml)"}, "patterns": []}
    redrawn = corpus.build_corpus(params, None, log=lambda m: None, tailored={}, frame=frame, as_of=when,
                                  exclusions=without)  # fmt: skip
    new = [(r["full_name"], r["commit"]) for r in redrawn["repos"]]
    assert new[:2] == [drawn[0], drawn[2]] and new[2][0] not in {n for n, _ in drawn} and new[2][1] == "a" * 40
    url = next(c["git_url"] for c in population if c["full_name"] == new[2][0])
    assert asked == [(url, "main", when), (url, "a" * 40)]  # pinned as of the moment, checked at that commit
    assert redrawn["repos"][2]["crypto_apis"] == ["JSSE"] and frame["crypto_checks"][new[2][0]]["commit"] == "a" * 40
    assert {"full_name": gone, "reason": "pilot set (p.yaml)"} in redrawn["excluded"]
    with pytest.raises(RuntimeError, match="redraws from a frame"):
        corpus.build_corpus(params, None, log=lambda m: None, frame={}, as_of=when)

    # a candidate without a commit at that moment (gone, rewritten, its branch renamed) is recorded as unresolved:
    # the next redraw lists it again without asking
    also_gone = {"repos": {n.lower(): "reviewed" for n, _ in new[:2]}, "patterns": []}
    asked.clear()
    monkeypatch.setattr(corpus, "commit_as_of", lambda url, branch, at: asked.append(url) or None)
    monkeypatch.setattr(corpus, "check_candidate", lambda *a, **k: pytest.fail("no commit, nothing to check"))
    short = corpus.build_corpus(params, None, log=lambda m: None, tailored={}, frame=frame, as_of=when,
                                exclusions=also_gone)  # fmt: skip
    lost = [e["full_name"] for e in short["excluded"] if e["reason"] == "commit not resolved"]
    assert lost and len(asked) == len(lost) and all(frame["crypto_checks"][n] == {"commit": None} for n in lost)
    monkeypatch.setattr(corpus, "commit_as_of", lambda *a, **k: pytest.fail("an unresolved candidate was asked again"))
    again = corpus.build_corpus(params, None, log=lambda m: None, tailored={}, frame=frame, as_of=when,
                                exclusions=also_gone)  # fmt: skip
    assert again["repos"] == short["repos"] and again["excluded"] == short["excluded"]
    assert again["stats"]["unresolved"] == len(lost)


def test_commit_as_of_is_the_branch_at_that_moment(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args: str, when: str | None = None) -> str:
        ident = {f"GIT_{who}_{what}": "t@t" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}
        dates = {"GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when} if when else {}
        env = {**ident, **dates, "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(tmp_path)}
        return subprocess.run(
            ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env
        ).stdout

    git("init", "-q", "-b", "main")
    shas = []
    for day in ("2026-10-29T10:00:00Z", "2026-10-30T10:00:00Z", "2026-10-31T10:00:00Z"):
        (repo / "f.txt").write_text(day)
        git("add", "f.txt")
        git("commit", "-q", "-m", day, when=day)
        shas.append(git("rev-parse", "HEAD").strip())
    assert commit_as_of(str(repo), "main", "2026-10-30T15:05:23Z") == shas[1]  # the later commit is not seen
    assert commit_as_of(str(repo), "main", "2026-11-18T00:00:00Z") == shas[2]
    assert commit_as_of(str(repo), "main", "2026-10-01T00:00:00Z") is None  # no commit yet at that moment
    assert commit_as_of(str(repo), "no-such-branch", "2026-10-30T15:05:23Z") is None


@pytest.mark.parametrize("name", ["corpus-pc6", "corpus-pc6-pyca"])
def test_the_committed_corpus_is_the_frozen_draw_from_its_frame(monkeypatch, name):
    """The paper's corpus and the second draw of Python's hosts can be repeated from what the repository holds,
    without one request: the frame, the seed and the exclusions give the committed file, and none of its repositories
    is in a pilot set."""
    committed = yaml.safe_load((CORPUS_DIR / f"{name}.yaml").read_text(encoding="utf-8"))
    p = committed["params"]
    for called in ("search_cell", "resolve_remote_commit", "check_candidate", "commit_as_of"):
        monkeypatch.setattr(corpus, called, lambda *a, _n=called, **k: pytest.fail(f"the replay called {_n}"))
    params = corpus.CorpusParams(
        languages=p["languages"], per_cell=p["per_cell"], star_bins=[tuple(b) for b in p["star_bins"]],
        size_bins_kb=[tuple(b) for b in p["size_bins_kb"]], exclude_patterns=p["exclude_patterns"], seed=p["seed"],
        max_repo_size_mb=p["max_repo_size_mb"], crypto_filter=p["crypto_filter"], only=p.get("only"),
        snippet_libraries=p.get("snippet_libraries", False),
    )  # fmt: skip
    frame = corpus.read_frame(CORPUS_DIR / f"{name}-frame.yaml.zip")
    replay = corpus.build_corpus(params, None, log=lambda m: None, frame=frame, as_of=p["as_of"])
    assert replay["repos"] == committed["repos"] and replay["excluded"] == committed["excluded"]
    assert replay["cells"] == committed["cells"] and replay["stats"] == committed["stats"]
    pilots = {n for n, reason in corpus.load_exclusions()["repos"].items() if reason.startswith("pilot set")}
    assert pilots and not [r["full_name"] for r in committed["repos"] if r["full_name"].lower() in pilots]


def test_the_second_draw_is_the_first_one_with_one_more_criterion():
    """Python's hosts: the parameters of the paper's corpus, one language, and only repositories that declare the
    snippets' libraries. The Python repositories of the corpus that declare them are in it, at the same commits."""
    first = yaml.safe_load((CORPUS_DIR / "corpus-pc6.yaml").read_text(encoding="utf-8"))
    second = yaml.safe_load((CORPUS_DIR / "corpus-pc6-pyca.yaml").read_text(encoding="utf-8"))
    extra = {"only": ["Python"], "snippet_libraries": True}
    assert {k: v for k, v in second["params"].items() if k not in extra} == first["params"]
    assert {k: second["params"][k] for k in extra} == extra
    assert len(second["repos"]) == 54 and {r["language"] for r in second["repos"]} == {"Python"}
    assert all(c["sampled"] == c["quota"] == 6 for c in second["cells"]) and len(second["cells"]) == 9
    pinned = {r["full_name"]: r["commit"] for r in second["repos"]}
    shared = [r for r in first["repos"] if r["full_name"] in pinned]
    assert len(shared) == 8 and all(pinned[r["full_name"]] == r["commit"] for r in shared)
    reasons = {e["reason"] for e in second["excluded"]}
    assert "does not declare the snippets' libraries" in reasons and second["stats"]["no_libraries"] == 315


# ----- a second draw from the same frame: one language, one more criterion -----


def test_a_draw_of_one_language_goes_through_its_cells_in_the_order_of_the_full_draw(monkeypatch):
    """`only` passes over the other languages' cells but shuffles them, so the one language's candidates come in the
    order they had in the full draw: a longer draw of it starts with the full draw's repositories."""
    population = [{"full_name": f"o/r{i:02d}", "git_url": f"u{i}", "branch": "main", "size_kb": 500, "stars": 60}
                  for i in range(30)]  # fmt: skip
    frame: dict = {}
    full = _build(monkeypatch, _params(languages=["Java", "Python"], per_cell=3), population, frame=frame)
    python = [r["full_name"] for r in full["repos"][3:]]  # Java's three come first
    monkeypatch.setattr(corpus, "search_cell", lambda *a, **k: pytest.fail("a reused frame must not search"))
    quiet = dict(log=lambda m: None, exclusions={"repos": {}, "patterns": []}, tailored={})
    alone = corpus.build_corpus(
        _params(languages=["Java", "Python"], per_cell=5, only=["Python"]), None, frame=frame, **quiet
    )
    names = [r["full_name"] for r in alone["repos"]]
    assert len(names) == 5 and names[:3] == python
    assert alone["params"]["only"] == ["Python"] and alone["params"]["languages"] == ["Java", "Python"]
    assert [c["language"] for c in alone["cells"]] == ["Python"] and alone["stats"]["searched"] == 30
    python_frame = {**frame, "cells": [c for c in frame["cells"] if c["language"] == "Python"]}
    reseeded = corpus.build_corpus(_params(languages=["Python"], per_cell=5), None, frame=python_frame, **quiet)
    assert [r["full_name"] for r in reseeded["repos"]] != names  # Python alone starts the seed anew: another order
    with pytest.raises(RuntimeError, match="not among the languages"):
        corpus.build_corpus(_params(only=["Go"]), None, frame=frame, **quiet)


def test_the_library_criterion_keeps_repositories_that_declare_the_snippets_libraries(monkeypatch):
    """`snippet_libraries` is one more check on the same clone: a repository that does not declare the libraries is
    listed as excluded and the next candidate moves up. The answer is kept in the frame; a check of an earlier draw
    without it is read again for a repository that passed the crypto pre-filter, never for one that did not."""
    population = [{"full_name": f"o/r{i:02d}", "git_url": f"u{i}", "branch": "main", "size_kb": 500, "stars": 60}
                  for i in range(12)]  # fmt: skip
    asked: list[str] = []

    def check(url, branch, lang, commit=None, libraries=False):
        asked.append(url)
        n = int(url[1:])
        found = {"apis": [] if n % 4 == 0 else ["hashlib"]}  # every fourth uses no cryptography
        return {**found, "libraries": n % 3 == 0} if libraries else found  # every third declares the library

    monkeypatch.setattr(corpus, "check_candidate", check)
    frame: dict = {}
    first = _build(monkeypatch, _params(languages=["Python"], per_cell=2, crypto_filter=True), population, frame=frame)
    assert "no_libraries" not in first["stats"] and "snippet_libraries" not in first["params"]
    earlier = {f"u{int(name[3:])}": dict(c) for name, c in frame["crypto_checks"].items()}
    assert earlier and not [c for c in earlier.values() if "libraries" in c]

    asked.clear()
    params = _params(languages=["Python"], per_cell=2, crypto_filter=True, snippet_libraries=True)
    second = _build(monkeypatch, params, population, frame=frame)
    picked = [int(r["git_url"][1:]) for r in second["repos"]]
    assert len(picked) == 2 and all(n % 3 == 0 and n % 4 for n in picked)  # uses cryptography and declares the library
    assert second["params"]["snippet_libraries"] is True
    reasons = [e["reason"] for e in second["excluded"]]
    assert set(reasons) == {"no first-party crypto usage", "does not declare the snippets' libraries"}
    assert second["stats"]["no_libraries"] == reasons.count("does not declare the snippets' libraries") > 0
    for url, earlier_check in earlier.items():  # read again exactly where the earlier draw had sampled
        assert (url in asked) == bool(earlier_check["apis"])
    asked.clear()
    again = _build(monkeypatch, params, population, frame=frame)
    assert again["repos"] == second["repos"] and asked == []  # every answer is in the frame now

    with pytest.raises(RuntimeError, match="no snippet catalog"):
        _build(monkeypatch, _params(languages=["C"], snippet_libraries=True), population)


def test_a_checkout_declares_the_snippets_libraries_as_the_mutation_harness_reads_them(tmp_path):
    def checkout(name: str, files: dict[str, str]) -> str:
        repo = tmp_path / name
        for path, text in files.items():
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text(text, encoding="utf-8")
        ident = {f"GIT_{who}_{what}": "t@t" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}
        path = "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"
        env = {**ident, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(tmp_path)}
        env["PATH"] = path
        for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "c"]):
            subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)
        return str(repo)

    code = {"app/main.py": "import hashlib\n"}
    assert corpus.declares_snippet_libraries(
        checkout("a", {**code, "requirements.txt": "cryptography>=41\n"}), "Python"
    )
    assert not corpus.declares_snippet_libraries(checkout("b", {**code, "requirements.txt": "requests\n"}), "Python")
    assert not corpus.declares_snippet_libraries(checkout("c", code), "Python")
    # declared for the tests alone: no first-party file lies in that project
    only_tests = {**code, "pyproject.toml": "[project]\n", "tests/requirements.txt": "cryptography\n",
                  "tests/test_x.py": "x = 1\n"}  # fmt: skip
    assert not corpus.declares_snippet_libraries(checkout("d", only_tests), "Python")
    # one project of several declares it: its files can take every snippet
    declaring = '[project]\ndependencies = ["cryptography"]\n'
    mono = {**code, "pyproject.toml": "[project]\n", "svc/pyproject.toml": declaring, "svc/api.py": "x = 1\n"}
    assert corpus.declares_snippet_libraries(checkout("e", mono), "Python")
    assert corpus.declares_snippet_libraries(checkout("f", {"src/A.java": "class A {}\n"}), "Java")  # JCA needs nothing
    assert not corpus.declares_snippet_libraries(checkout("g", {"README.md": "x\n"}), "Java")  # no source file at all
