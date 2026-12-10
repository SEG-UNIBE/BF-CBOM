"""Tests for the analysis package: micro ground truth, CSV tables, the report and the summary.

The CBOM fixtures under tests/fixtures/pilot/ are real tool outputs from the pilot of 2026-10-08
on the micro projects (CBOMkit action jar, pqcheck 0.1.0, CipherRadar efa5d9d).
"""

import json
import re
from pathlib import Path

import pytest

from analysis.groundtruth import load_ground_truth, project_for_repo
from analysis.summary_blocks import CAVEAT, COLUMNS, FAIL, LIST, OK

FIXTURES = Path(__file__).parent / "fixtures" / "pilot"


OLD_TRUTH = FIXTURES / "ground_truth-2026-10-08.yaml"  # the micro projects the pilot CBOMs above were made on


def _cbom(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture
def old_truth(monkeypatch):
    """The CLI's default ground truth replaced by the frozen one of 2026-10-08, for the pilot CBOMs."""
    import analysis.groundtruth as gt

    monkeypatch.setattr(gt, "DEFAULT_TRUTH", OLD_TRUTH)
    gt.load_ground_truth.cache_clear()
    yield
    gt.load_ground_truth.cache_clear()


# ----- ground truth -----


def test_ground_truth_loads_and_maps_repo_names():
    truth = load_ground_truth()
    assert set(truth) == {"micro-java", "micro-python", "micro-go"}
    for p in truth.values():
        assert len(p.assets) == 14 and len(p.decoys) == 8
    assert project_for_repo("bfcbom/micro-java").file == "src/main/java/app/CryptoDemo.java"
    assert project_for_repo("x/other") is None


@pytest.mark.parametrize(
    "fixture, tool, project, strict, lenient, repo",
    [
        ("cbomkit_micro-java", "cbomkit", "micro-java", 11, 11, 11),
        ("cbomkit_micro-python", "cbomkit", "micro-python", 6, 6, 9),  # misses MD5 and HMAC anywhere
        ("pqcheck_micro-python", "pqcheck", "micro-python", 8, 8, 11),
        ("cipherradar_micro-java", "cipherradar", "micro-java", 11, 11, 11),
        ("cbomkit_micro-go", "cbomkit", "micro-go", 8, 8, 11),
    ],
)
def test_score_records_matches_call_sites_and_adds_repo_level(fixture, tool, project, strict, lenient, repo):
    """Call-site numbers as the pilot found them (CBOMkit micro-python 6/11: its EC key record at the EC key
    generation counts, the keygen rule) plus the repo level, which is at least the call-site level (assets sharing a
    family are found together)."""
    from analysis.groundtruth import score_records
    from analysis.normalize import normalize_cbom

    truth = load_ground_truth(OLD_TRUTH)[project]
    score = score_records(normalize_cbom(_cbom(fixture), tool, language=truth.language).records, truth, tool)
    assert (len(score.hits_strict), len(score.hits_lenient), len(score.hits_repo)) == (strict, lenient, repo)
    assert score.false_sites == [] and score.precision == 1.0 and score.repo_extra == []
    assert set(score.hits_lenient) <= set(score.hits_repo)


def test_score_records_windows_location_free_records_and_extra_families():
    from analysis.groundtruth import score_records
    from analysis.normalize import NormRecord

    truth = load_ground_truth()["micro-python"]
    rsa_line = next(a for a in truth.assets if a.id == "rsa-2048-keygen").lines[0]

    def rec(i, group, *, file=truth.file, line=None, line_end=None, name="x"):
        values = {"asset_type": "algorithm"}
        return NormRecord(f"t:{i}:0", "t", i, 0, name=name, group=group, values=values, file=file, line=line,
                          line_end=line_end)  # fmt: skip

    records = [
        rec(0, "RSA", line=rsa_line - 2, line_end=rsa_line + 2),  # a 5-line window around the call
        rec(1, "MD5", file=None),  # no location: repository level only
        rec(2, "SHA-2", file=None),  # SHA-256 asset, but not HMAC-SHA512 (its own family is HMAC)
        rec(3, "ChaCha", file=None),  # not in the project
    ]
    score = score_records(records, truth, "t")
    assert score.hits_strict == ["rsa-2048-keygen"] and score.sites == 1 and score.precision == 1.0
    assert set(score.hits_repo) == {"rsa-2048-keygen", "rsa-oaep-sha256", "md5", "sha-256"}
    assert score.repo_extra == ["ChaCha"] and "hmac-sha256" in score.repo_missed


def test_the_bar_exam_counts_a_report_only_on_the_lines_of_an_item_with_a_fitting_or_unknown_family():
    """The rules of the bar exam on a hand-made ground truth. An item is found strictly by a record of its family on
    its own lines, leniently also by a record of unknown family there. A reported place is correct on an item's line
    with a fitting or unknown family, on a related line and on an accepted line; one line off, or another family on
    an item's line, is a false place. A key generation is also found by a key record of its family on its lines."""
    from analysis.groundtruth import KEY_TYPE, TruthAsset, TruthProject, score_records
    from analysis.normalize import NormRecord

    md5 = TruthAsset("md5", "MD5", frozenset({"MD5"}), (10,), {})
    rsa = TruthAsset("rsa-keygen", "RSA", frozenset({"RSA"}), (20, 21), {}, keygen=True)
    aes = TruthAsset("aes", "AES", frozenset({"AES"}), (25,), {})
    project = TruthProject("p", "python", "app.py", (md5, rsa, aes), related={30: "the constant naming the hash"},
                           accepted={40: frozenset({"SHA-2"})})  # fmt: skip

    def rec(i, group, line, *, line_end=None, asset_type="algorithm", file="app.py"):
        return NormRecord(f"t:{i}:0", "t", i, 0, name=f"n{i}", group=group, values={"asset_type": asset_type},
                          file=file, line=line, line_end=line_end)  # fmt: skip

    assert project.correct_at(10, frozenset({"MD5"})) and project.correct_at(10, frozenset())  # fitting, unknown
    assert not project.correct_at(10, frozenset({"AES"})) and not project.correct_at(11, frozenset())
    assert project.correct_at(30, frozenset({"AES"})) and project.correct_at(40, frozenset({"SHA-2"}))
    assert not project.correct_at(40, frozenset({"MD5"}))

    records = [
        rec(0, "MD5", 10),  # the item's line and family: found strictly
        rec(1, None, 21),  # unknown family on the key generation's line: found leniently
        rec(2, "MD5", 8, line_end=9),  # a window ending one line above the item: a false place
        rec(3, None, 11),  # unknown family where no item is: a false place
        rec(4, "RSA", 25),  # another family on the AES item's line: a false place, and AES is not found
        rec(5, "AES", 30),  # a related line: a correct place, whatever the family
        rec(6, "SHA-2", 40),  # an accepted line with the accepted family
        rec(7, "RSA", 50, asset_type=KEY_TYPE),  # a key record of the family, but not on the key generation's lines
        rec(8, "AES", 25, file="other.py"),  # the item's line number in another file
    ]
    score = score_records(records, project, "t")
    assert score.hits_strict == ["md5"] and score.hits_lenient == ["md5", "rsa-keygen"]
    assert (score.sites, score.sites_in_file, score.sites_correct) == (8, 7, 4)
    assert [f["line"] for f in score.false_sites] == [8, 11, 25] and score.false_sites[0]["line_end"] == 9
    assert score.precision == 4 / 7 and score.recall_strict == 1 / 3 and score.recall_lenient == 2 / 3
    assert score.f1 == pytest.approx(2 * (4 / 7) * (2 / 3) / (4 / 7 + 2 / 3))
    assert set(score.hits_repo) == {"md5", "rsa-keygen", "aes"} and score.recall_repo == 1.0  # location ignored

    on_lines = score_records([rec(0, "RSA", 20, asset_type=KEY_TYPE)], project, "t")
    assert on_lines.hits_strict == ["rsa-keygen"]  # the key record on the key generation's lines counts
    wrong_key = score_records(
        [rec(0, "AES", 20, asset_type=KEY_TYPE), rec(1, "AES", 25, asset_type=KEY_TYPE)], project, "t"
    )
    assert wrong_key.hits_strict == [] and wrong_key.hits_lenient == []  # another family's key, and no key generation
    nothing = score_records([], project, "t")
    assert nothing.precision is None and nothing.f1 == 0.0 and nothing.recall_repo == 0.0
    assert score_records(records, project, "other-tool").sites == 0  # another tool's records are not this tool's


# ----- CSV tables -----

SNAPSHOT = "bfcbom__micro-java@0123456789ab"


PYTHON_SNAPSHOT = "bfcbom__micro-python@0123456789ac"


def _fake_experiment(root: Path, *, python: bool = False) -> Path:
    """Tiny stored experiment: two ok runs on micro-java plus one unsupported run without a CBOM; with `python` also
    micro-python (cbomkit and pqcheck ok, cipherradar unsupported), so the matchers have two repositories."""
    exp = root / "exp-tables"
    exp.mkdir()
    (exp / "_experiment.yaml").write_text(
        "name: exp-tables\ntools: [cbomkit, cipherradar, pqcheck]\nrepos:\n"
        "  - full_name: bfcbom/micro-java\n    language: Java\n    files: 3\n    source_files: 2\n"
        "    checkout_bytes: 3145728\n    source_bytes: 1048576\n"
        + ("  - full_name: bfcbom/micro-python\n    language: Python\n" if python else ""),
        encoding="utf-8",
    )
    snapshots = {SNAPSHOT: ("java", "pqcheck", "0123456789ab")}
    if python:
        snapshots[PYTHON_SNAPSHOT] = ("python", "cipherradar", "0123456789ac")
    for snapshot, (language, unsupported, sha12) in snapshots.items():
        for tool in ("cbomkit", "cipherradar", "pqcheck"):
            d = exp / snapshot / "original" / tool
            d.mkdir(parents=True)
            meta = {"worker": tool, "run_index": 1, "variant": "original", "base_commit": sha12 + "0" * 28}
            if tool == unsupported:
                meta.update(status="unsupported", language=language.capitalize())
            else:
                meta.update(status="ok", duration_sec=1.5, tool_version="1.0")
                (d / "run1.json").write_text(json.dumps(_cbom(f"{tool}_micro-{language}")), encoding="utf-8")
            (d / "run1.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return exp


def _read_csv(path: Path) -> list[dict]:
    import csv

    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_run_rows_counts_and_unsupported(tmp_path):
    from analysis.tables import run_rows

    rows = {r["tool"]: r for r in run_rows(_fake_experiment(tmp_path))}
    assert set(rows) == {"cbomkit", "cipherradar", "pqcheck"}
    assert rows["pqcheck"]["status"] == "unsupported" and "components" not in rows["pqcheck"]
    cbom = _cbom("cbomkit_micro-java")
    assert rows["cbomkit"]["components"] == len(cbom["components"])
    assert rows["cbomkit"]["repo"] == "bfcbom/micro-java" and rows["cbomkit"]["snapshot"] == SNAPSHOT
    assert 0 < rows["cbomkit"]["algorithm_assets"] <= rows["cbomkit"]["crypto_assets"]
    kinds = ("algorithm_assets", "certificate_assets", "protocol_assets", "material_assets", "other_assets")
    assert sum(rows["cbomkit"][k] for k in kinds) == rows["cbomkit"]["crypto_assets"]
    assert 0 < rows["cbomkit"]["located_line_assets"] <= rows["cbomkit"]["located_file_assets"]
    assert rows["cbomkit"]["located_file_assets"] <= rows["cbomkit"]["crypto_assets"]
    rows = {r["tool"]: r for r in run_rows(tmp_path / "exp-tables", expects={"bfcbom/micro-java": "low"})}
    assert rows["cbomkit"]["expect_crypto"] == "low" and rows["pqcheck"]["expect_crypto"] == "low"


def test_write_csv_round_trip_and_empty_header(tmp_path):
    from analysis.tables import RUNS_COLUMNS, write_csv

    assert write_csv(tmp_path / "empty.csv", [], RUNS_COLUMNS) == 0
    assert (tmp_path / "empty.csv").read_text(encoding="utf-8") == ",".join(RUNS_COLUMNS) + "\n"
    write_csv(tmp_path / "x.csv", [{"a": ["x", "y"], "b": None, "c": True}], ["a", "b", "c"])
    assert _read_csv(tmp_path / "x.csv") == [{"a": "x;y", "b": "", "c": "true"}]


def test_tables_command_writes_joinable_tables(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from analysis import tables as tbl
    from misc.cli import analysis_cmd

    exp = _fake_experiment(tmp_path)
    monkeypatch.setattr(analysis_cmd, "experiment_dir", lambda name: tmp_path / name)
    result = CliRunner().invoke(analysis_cmd.analysis_app, ["tables", "exp-tables"])
    assert result.exit_code == 0, result.output
    out = exp / "_ANALYSIS"
    expected = ["runs.csv", "records-run1.csv", "groups-exact-run1.csv", "members-exact-run1.csv"]
    assert all(
        (out / f).exists() for f in expected + ["agreement-exact-run1.csv", "micro-run1.csv", "tables-run1.json"]
    )

    records = _read_csv(out / "records-run1.csv")
    groups = _read_csv(out / "groups-exact-run1.csv")
    members = _read_csv(out / "members-exact-run1.csv")
    agreement = _read_csv(out / "agreement-exact-run1.csv")
    assert list(groups[0]) == tbl.EXACT_GROUP_COLUMNS and list(members[0]) == tbl.MEMBERS_COLUMNS
    assert list(agreement[0]) == tbl.AGREEMENT_COLUMNS
    record_ids = {r["record_id"] for r in records}
    assert {m["record_id"] for m in members} <= record_ids
    group_ids = {g["group_id"] for g in groups}
    assert {m["group_id"] for m in members} == group_ids == {a["group_id"] for a in agreement}
    repo = [g for g in groups if g["scope"] == "repo"]
    sites = [g for g in groups if g["scope"] == "site"]
    assert all(g["level"] == "L4" and g["parent"] == "" for g in repo) and all(g["parent"] in group_ids for g in sites)
    for g in groups:
        assert int(g["n_records"]) == sum(m["group_id"] == g["group_id"] for m in members)
    # CBOMkit and CipherRadar agree on micro-java: most repo groups have both voters, most sites too
    assert sum(g["n_tools"] == "2" for g in repo) >= 8 and sum(g["n_tools"] == "2" for g in sites) >= 10
    dims = {a["dimension"] for a in agreement}
    assert dims == {"key_size", "mode", "padding", "curve", "digest", "location"}
    info = json.loads((out / "tables-run1.json").read_text())
    assert info["settings"]["level"] == "L4" and info["settings"]["window"] == 2


def test_report_command_writes_every_table_and_the_summary(tmp_path, monkeypatch, old_truth):
    from typer.testing import CliRunner

    from analysis import levels as lv
    from analysis.normalize import CONFORMANCE_COLUMNS, COVERAGE_COLUMNS
    from analysis.normalize.report import SOURCE_KINDS
    from misc.cli import analysis_cmd

    exp = _fake_experiment(tmp_path)
    monkeypatch.setattr(analysis_cmd, "experiment_dir", lambda name: tmp_path / name)
    monkeypatch.setenv("BF_CBOM_COMMIT", "0123456789ab-dirty")  # as make stamps it into the runner's image
    result = CliRunner().invoke(analysis_cmd.analysis_app, ["report", "exp-tables"])
    assert result.exit_code == 0, result.output
    out = exp / "_ANALYSIS"
    for f in ("normalize.json", "vocab.csv", "levels-run1.csv", "records-run1.csv", "micro-run1.csv"):
        assert (out / f).exists(), f
    for f in ("schema-run1.csv", "meaningful-run1.csv", "traceability-run1.csv", "score-run1.csv", "loo-run1.csv"):
        assert (out / f).exists(), f
    # one run each: nothing to compare, so no stability table, and the report says so
    assert not (out / "stability.csv").exists() and "no repeated runs in this experiment" in result.output
    scores = {(r["dimension"], r["tool"]): r for r in _read_csv(out / "score-run1.csv")}
    assert int(scores[("algorithm", "cbomkit")]["items"]) >= 11 and scores[("algorithm", "cipherradar")]["items"]
    assert float(scores[("algorithm", "cbomkit")]["rate_pooled"]) >= 0.8  # CBOMkit and CipherRadar agree on micro-java
    assert scores[("algorithm", "cbomkit")]["ds_support"] and scores[("location", "cbomkit")]["items"]
    grouping = {(r["dimension"], r["grouping"]): r for r in _read_csv(out / "grouping-run1.csv")}
    assert grouping[("algorithm", "declared")]["kendall_tau"] in ("", "1.0")  # one ranked tool or the same order
    assert {g for _, g in grouping} == {"declared"}  # no other grouping puts cbomkit and cipherradar differently
    assert list(_read_csv(out / "coverage-run1.csv")[0]) == COVERAGE_COLUMNS
    assert (out / "conformance-run1.csv").read_text(encoding="utf-8").startswith(",".join(CONFORMANCE_COLUMNS))
    units = {u["tool"]: u for u in _read_csv(out / "units-run1.csv")}
    assert units["cbomkit"]["assets"] == _read_csv(out / "coverage-run1.csv")[0]["assets"]  # the same CBOMs
    assert units["cbomkit"]["outside_code"] == "0"  # micro-java: every place is in a .java file
    groups = _read_csv(out / "groups-exact-run1.csv")
    assert all(int(g["member_voter_groups"]) <= int(g["voter_groups"]) for g in groups)
    per_repo = _read_csv(out / "units-repo-run1.csv")
    assert sum(int(r["items"]) for r in per_repo if r["tool"] == "cbomkit") == int(units["cbomkit"]["items"])
    algos = _read_csv(out / "items-run1.csv")
    assert list(algos[0]) == lv.ITEM_COLUMNS and all(int(a["k_L0"]) <= int(a["k_L4"]) for a in algos)
    exact = _read_csv(out / "matchlevels-run1.csv")
    assert [(r["matcher"], r["level"]) for r in exact] == [("exact", level) for level in lv.LEVELS]
    assert int(exact[0]["items"]) == int(exact[-1]["items"])  # the unit is fixed across levels
    k2plus = [int(r["k2"]) + int(r["k3"]) + int(r["k4plus"]) for r in exact]
    assert k2plus == sorted(k2plus)  # cumulative: agreement never drops at a higher level
    assert all(float(r["seconds"]) >= 0 for r in exact)  # the matcher's time per level
    assert not [p.name for p in out.rglob("*") if "raqun" in p.name]  # RaQuN is opt-in: no file of it
    assert {a["tool"] for a in algos} == {"cbomkit", "cipherradar"} and algos[0]["language"] == "Java"
    info = json.loads((out / "tables-run1.json").read_text())
    assert info["rows"]["items-run1.csv"] == len(algos) and info["vocabulary"]["algorithms"]
    summary = (out / "_SUMMARY.md").read_text(encoding="utf-8")
    assert summary.startswith("# Analysis Summary of Experiment `exp-tables`\n")
    # the report names the code that wrote it, which a re-export changes while the runs keep their build
    assert info["analysis_commit"] == "0123456789ab-dirty"
    assert (
        "| analysis commit | `0123456789ab-dirty`, the code that wrote the tables and this summary (`-dirty`" in summary
    )
    from analysis.summary_blocks import style_issues

    assert style_issues(summary) == []  # one sentence per line, no semicolons, every collapsible captioned
    assert "RaQuN" not in summary and summary.count("raqun") == 1  # nor a line of it, but the setting `raqun=False`
    assert "RQ4" not in summary and "mutant" not in summary.lower()  # nor of Detection: no mutants here
    tex = {p.name for p in (out / "latex").iterdir()}  # the paper's tables, from the same CSVs, named by question
    assert {"tab_bar_exam_results.tex", "tab_content_overview.tex", "tab_agreement_ladder.tex",
            "tab_agreement_tools.tex", "fig_normalization_ladder.tex"} <= tex  # fmt: skip
    assert r"\toprule" in (out / "latex" / "tab_bar_exam_results.tex").read_text(encoding="utf-8")
    macros = (out / "latex" / "val_exp_tables.tex").read_text(encoding="utf-8")  # the key numbers, next to the tables
    stored = _read_csv(out / "runs.csv")
    assert f"\\newcommand{{\\ExpToolsRaw}}{{{len({r['tool'] for r in stored})}}}" in macros
    assert f"\\newcommand{{\\ExpScansRaw}}{{{sum(r['status'] != 'unsupported' for r in stored)}}}" in macros
    toc = summary[summary.index("## Contents") : summary.index("## Preamble")]
    links = re.findall(r"^ *- \[(.+)\]\(#(.+)\)$", toc, flags=re.M)  # every entry links to a heading below
    headings = re.findall(r"^#{2,3} (.+)$", summary[len(toc) :], flags=re.M)
    assert [title for title, _ in links] == headings
    assert links[0] == ("Preamble", "preamble") and ("How to read this summary", "how-to-read-this-summary") in links
    assert ("Agreement per level (the ladder)", "agreement-per-level-the-ladder") in links
    assert info["voters"]["cipherradar"] == {"voter_group": "cipherradar", "engine": "opengrep-rules"}
    sections = ("## Preamble", "### How to read this summary", "### Research questions", "### Runs",
                "### Repositories", "## Bar exam", "## RQ1 Content", "### What the tools report, as written",
                "### Units per tool", "### Traceability", "### Conformance", "### Spec issues", "### Meaningful",
                "### Where the information lives", "## RQ2 Normalization", "### The registry and what it lacks",
                "### Spellings per identity", "## RQ3 Agreement", "### Independent tools",
                "### Agreement per level (the ladder)", "#### Items by number of tools", "### Agreement at L4",
                "### Per-tool rates")  # fmt: skip
    for section in (*sections, "## Files"):
        assert section in summary, section
    positions = [summary.index(s) for s in sections]
    assert positions == sorted(positions)  # the sections come in the order of the questions
    assert f"| cbomkit | {OK} 11 |" in summary and "| pqcheck | – |" in summary
    assert "| tool | records | line | window | import | file | none | unread | outside code |" in summary
    assert "| tool | packaging | CBOMs | algorithm assets | records | items |" in summary  # algorithm components
    assert "| packaging | one component is | signature in this table |" in summary
    # the question's intro names its parts and links them, and "Per language" counts the items of the level table
    assert "RQ1a, traceability: whether a reported location leads to real code, in [Traceability]" in summary
    assert "RQ1b, conformance: " in summary and "in [Conformance](#conformance), [Spec issues]" in summary
    assert "RQ3a, as normalization proceeds: the same items at every level, in [Agreement per level" in summary
    assert "RQ3b, once it is complete: in [Agreement at L4](#agreement-at-l4) and [Per-tool rates]" in summary
    start = summary.index("#### Per language", summary.index("### Agreement at L4"))
    per_language = summary[start : summary.index("\n###", start + 1)]
    assert re.search(r"^\| all \| ([\d']+) \|", per_language, flags=re.M).group(1) == exact[-1]["items"]
    # the record carries the repository's size, so the Repositories table is flat (no commit in it: no /tree link)
    assert "| [bfcbom/micro-java](https://github.com/bfcbom/micro-java) | Java | 3 | 2 | 3.0 | 1.0 |" in summary
    assert f"<summary>{LIST} Units per repository (1)</summary>" in summary
    meaningful = summary.index("### Meaningful")
    assert meaningful < summary.index("#### Asset type `algorithm`", meaningful) < summary.index("### Where the info")
    assert "#### RQ3 Agreement" in summary[summary.index("## Files") :]  # files by question
    sources = _read_csv(out / "sources-run1.csv")
    assert sources and {r["kind"] for r in sources} <= set(SOURCE_KINDS) and all(r["dimension"] for r in sources)
    registry = _read_csv(out / "registry-run1.csv")
    additions = {r["name"]: r for r in registry if r["kind"] == "addition"}
    assert {"RSA", "EC", "PRNG", "SHA"} <= set(additions) and additions["RSA"]["gap"] == "scheme-less"
    assert {r["name"] for r in registry if r["kind"] == "layer"} == set(lv.LAYERS)
    assert all(r["registry"] in ("true", "false") for r in algos)
    assert "| cbomkit | 11 / 11 · 11 |" in summary
    assert "tuned on" not in summary  # no tool of this experiment was tuned on its repository
    assert f"{CAVEAT} Tools that count as one never confirm each other." in summary
    # the report says tools, and names the rule once: no two of these share their detection logic
    assert "No two tools of this experiment share their detection logic, so every tool counts on its own." in summary
    assert "voter" not in summary.replace("`voter_group` in `common/tools.yaml`", "", 1).replace("member_voter_", "")
    assert "#### Sensitivity to merged tools" not in summary  # only the declared grouping: nothing to compare
    # nor a word about what did not take part: LLM workers, repeated runs
    assert "LLM" not in summary and "merge_llm" not in summary and "stability.csv" not in info["rows"]


def test_report_writes_the_stability_table_only_with_repeated_runs(tmp_path, monkeypatch, old_truth):
    """Stability compares a tool's runs on one snapshot. With a second repetition the report writes stability.csv and
    the summary's section; with one run each (the test above) it writes neither, and such an experiment is no
    `--baseline`."""
    import shutil

    from typer.testing import CliRunner

    from misc.cli import analysis_cmd

    exp = _fake_experiment(tmp_path)
    out = exp / "_ANALYSIS"
    monkeypatch.setattr(analysis_cmd, "experiment_dir", lambda name: tmp_path / name)

    def report(*args: str):
        return CliRunner().invoke(analysis_cmd.analysis_app, ["report", "exp-tables", *args])

    assert report().exit_code == 0 and not (out / "stability.csv").exists()
    result = report("--baseline", "exp-tables")  # fails before anything runs: the report above stands
    assert result.exit_code == 1 and "--baseline exp-tables: no stability.csv in its _ANALYSIS" in result.output
    assert "## Run-to-run stability" not in (out / "_SUMMARY.md").read_text(encoding="utf-8")

    record = exp / "_experiment.yaml"
    record.write_text(record.read_text(encoding="utf-8") + "repetitions: 2\n", encoding="utf-8")
    for tool in ("cbomkit", "cipherradar"):
        runs = exp / SNAPSHOT / "original" / tool
        meta = json.loads((runs / "run1.meta.json").read_text(encoding="utf-8")) | {"run_index": 2}
        (runs / "run2.meta.json").write_text(json.dumps(meta), encoding="utf-8")
        shutil.copy(runs / "run1.json", runs / "run2.json")
    result = report()
    assert result.exit_code == 0 and "stability table skipped" not in result.output, result.output
    stable = {(r["tool"], r["runs"], r["jaccard_min"]) for r in _read_csv(out / "stability.csv")}
    assert stable == {("cbomkit", "2", "1.0"), ("cipherradar", "2", "1.0")}  # the same CBOM twice
    summary = (out / "_SUMMARY.md").read_text(encoding="utf-8")
    assert "## Run-to-run stability" in summary and "- `stability.csv` (2 rows): " in summary


def test_summary_says_that_tuned_on_pairs_are_left_out_only_when_there_are_any(tmp_path, monkeypatch, old_truth):
    from typer.testing import CliRunner

    from misc.cli import analysis_cmd

    exp = _fake_experiment(tmp_path)
    monkeypatch.setattr(analysis_cmd, "experiment_dir", lambda name: tmp_path / name)
    monkeypatch.setattr(analysis_cmd, "tailored_map", lambda: {"cipherradar": frozenset({"bfcbom/micro-java"})})
    result = CliRunner().invoke(analysis_cmd.analysis_app, ["report", "exp-tables"])
    assert result.exit_code == 0, result.output
    summary = (exp / "_ANALYSIS" / "_SUMMARY.md").read_text(encoding="utf-8")
    assert f"{CAVEAT} Pairs a tool was tuned on are left out." in summary


def test_an_oom_killed_run_is_listed_but_its_cbom_is_not_read(tmp_path, monkeypatch, old_truth):
    from typer.testing import CliRunner

    from misc.cli import analysis_cmd

    exp = _fake_experiment(tmp_path)
    meta_path = exp / SNAPSHOT / "original" / "cipherradar" / "run1.meta.json"
    meta = json.loads(meta_path.read_text())
    meta.update(oom_kills=1, peak_memory_mb=4096.0, memory_limit_mb=4096.0)
    meta_path.write_text(json.dumps(meta))  # stored ok, yet the container was OOM-killed meanwhile
    monkeypatch.setattr(analysis_cmd, "experiment_dir", lambda name: tmp_path / name)
    result = CliRunner().invoke(analysis_cmd.analysis_app, ["report", "exp-tables"])
    assert result.exit_code == 0, result.output
    out = exp / "_ANALYSIS"
    runs = {r["tool"]: r for r in _read_csv(out / "runs.csv")}
    assert runs["cipherradar"]["status"] == "oom" and runs["cbomkit"]["status"] == "ok"
    assert (runs["cbomkit"]["repo_files"], runs["cbomkit"]["repo_source_files"]) == ("3", "2")  # from the record
    assert (runs["cbomkit"]["repo_bytes"], runs["cbomkit"]["repo_source_bytes"]) == ("3145728", "1048576")
    assert {u["tool"] for u in _read_csv(out / "units-run1.csv")} == {"cbomkit"}  # its CBOM was not normalized
    summary = (out / "_SUMMARY.md").read_text(encoding="utf-8")
    assert "| cipherradar |  |  |  | 1 |  |" in summary and runs["cipherradar"]["memory_failure"] == "oom kill"
    assert f"{FAIL} 1 run may have failed for memory." in summary
    assert f"<summary>{LIST} Runs that may have failed for memory (1)</summary>" in summary
    assert "`cipherradar` on `bfcbom/micro-java` (original, run 1): oom, oom kill, peak 4.0 of 4.0 GiB" in summary
    assert f"{FAIL} 1 run without a result." in summary  # an oom run gives the analysis no CBOM either


@pytest.mark.parametrize("body", ["[]", "null", None])  # valid JSON but no document, or no CBOM at all
def test_an_ok_run_without_a_readable_cbom_is_unreadable_never_ok_and_empty(tmp_path, monkeypatch, old_truth, body):
    from typer.testing import CliRunner

    from misc.cli import analysis_cmd

    exp = _fake_experiment(tmp_path)
    cbom_path = exp / SNAPSHOT / "original" / "cipherradar" / "run1.json"
    if body is None:
        cbom_path.unlink()
    else:
        cbom_path.write_text(body, encoding="utf-8")
    monkeypatch.setattr(analysis_cmd, "experiment_dir", lambda name: tmp_path / name)
    result = CliRunner().invoke(analysis_cmd.analysis_app, ["report", "exp-tables"])
    assert result.exit_code == 0, result.output
    out = exp / "_ANALYSIS"
    runs = {r["tool"]: r for r in _read_csv(out / "runs.csv")}
    assert runs["cipherradar"]["status"] == "unreadable" and runs["cbomkit"]["status"] == "ok"
    assert {u["tool"] for u in _read_csv(out / "units-run1.csv")} == {"cbomkit"}
    overview = (out / "latex" / "tab_content_overview.tex").read_text(encoding="utf-8")
    radar = next(line for line in overview.splitlines() if "CipherRadar" in line)
    assert [c.strip() for c in radar.split("&")[1:3]] == ["0", "0"]  # no scan with a CBOM, so none of them empty


def test_a_failed_report_keeps_the_earlier_one_and_bad_options_stop_before_anything_moves(
    tmp_path, monkeypatch, old_truth
):
    from typer.testing import CliRunner

    from misc.cli import analysis_cmd

    exp = _fake_experiment(tmp_path)
    monkeypatch.setattr(analysis_cmd, "experiment_dir", lambda name: tmp_path / name)
    runner = CliRunner()
    assert runner.invoke(analysis_cmd.analysis_app, ["report", "exp-tables"]).exit_code == 0
    out = exp / "_ANALYSIS"
    before = sorted(p.relative_to(out) for p in out.rglob("*"))
    for args in (["--level", "l4"], ["--run", "2"], ["--jobs", "-1"]):
        result = runner.invoke(analysis_cmd.analysis_app, ["report", "exp-tables", *args])
        assert result.exit_code != 0 and sorted(p.relative_to(out) for p in out.rglob("*")) == before, args

    def broken(*args, **kwargs):
        raise RuntimeError("a step failed")

    monkeypatch.setattr(analysis_cmd, "_score_step", broken)
    result = runner.invoke(analysis_cmd.analysis_app, ["report", "exp-tables"])
    assert result.exit_code != 0
    assert sorted(p.relative_to(out) for p in out.rglob("*")) == before and not (exp / "_ANALYSIS.tmp").exists()


def test_report_with_raqun_adds_its_own_files_section_and_tables(tmp_path, monkeypatch, old_truth):
    """`--raqun` adds RaQuN's files, each with `raqun` in its name, a section of the summary and two LaTeX tables,
    and changes no table of the plain report (the exact matcher's seconds aside)."""
    from typer.testing import CliRunner

    from analysis import levels as lv
    from analysis.matchers import raqun
    from analysis.rqs import RAQUN, RAQUN_TABLES
    from analysis.summary_blocks import style_issues
    from misc.cli import analysis_cmd

    if not raqun.available():
        pytest.skip("needs the `raqun` extra (CI and the runner image have it)")
    exp = _fake_experiment(tmp_path)
    out = exp / "_ANALYSIS"
    monkeypatch.setattr(analysis_cmd, "experiment_dir", lambda name: tmp_path / name)

    def report(*args: str) -> tuple[dict[str, list[dict]], set[str]]:
        result = CliRunner().invoke(analysis_cmd.analysis_app, ["report", "exp-tables", *args])
        assert result.exit_code == 0, result.output
        tables = {p.name: _read_csv(p) for p in out.glob("*.csv")}
        for row in tables["matchlevels-run1.csv"]:
            row.pop("seconds")
        return tables, {p.name for p in (out / "latex").iterdir()}

    plain, plain_tex = report()
    tables, tex = report("--raqun")
    assert set(tables) - set(plain) == {name.format(i=1) for name in RAQUN_TABLES}
    assert all(tables[name] == rows for name, rows in plain.items())
    assert tex - plain_tex == {"tab_agreement_k_raqun.tex", "tab_agreement_dimensions_raqun.tex"}
    levels = tables["matchlevels-raqun-run1.csv"]  # RaQuN at every level, next to exact
    assert [(r["matcher"], r["level"]) for r in levels] == [("raqun", level) for level in lv.LEVELS]
    matchers = tables["matchers-raqun-run1.csv"]
    assert {r["level"] for r in matchers} == set(lv.LEVELS)
    assert all(float(r["exact_seconds"]) >= 0 and float(r["raqun_seconds"]) >= 0 for r in matchers)
    assert tables["groups-raqun-run1.csv"]
    for level in lv.LEVELS:
        inspection = tables[f"raqun-{level}-run1.csv"]
        assert inspection and {r["level"] for r in inspection} == {level}
        assert all("cbomkit" in r and "cipherradar" in r for r in inspection)
        assert all(sum(bool(r[t]) for t in ("cbomkit", "cipherradar")) == int(r["n_tools"]) for r in inspection)
        assert any("algorithm=" in r["cbomkit"] for r in inspection)
    summary = (out / "_SUMMARY.md").read_text(encoding="utf-8")
    assert style_issues(summary) == []
    sections = ("## RQ3 Agreement", f"## {RAQUN}", "### Both matchers per level", "### Matching time",
                "### exact vs raqun, per level", "## Files", f"#### {RAQUN}")  # fmt: skip
    positions = [summary.index(s) for s in sections]
    assert positions == sorted(positions)  # a section of its own, after the questions
    assert "RaQuN" not in summary[: summary.index(f"## {RAQUN}")].replace("- [RaQuN cross-check]", "")
    k_raqun = (out / "latex" / "tab_agreement_k_raqun.tex").read_text(encoding="utf-8")
    assert "RaQuN" in k_raqun
    assert not any("RaQuN" in (out / "latex" / name).read_text(encoding="utf-8") for name in plain_tex)


def test_raqun_is_refused_before_anything_runs_when_pyqun_is_missing(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from misc.cli import analysis_cmd

    exp = _fake_experiment(tmp_path)
    monkeypatch.setattr(analysis_cmd, "experiment_dir", lambda name: tmp_path / name)
    monkeypatch.setattr(analysis_cmd.rq, "available", lambda: False)
    result = CliRunner().invoke(analysis_cmd.analysis_app, ["report", "exp-tables", "--raqun"])
    assert result.exit_code == 1 and "uv sync --extra raqun" in result.output
    assert not (exp / "_ANALYSIS").exists()  # an explicit request is never skipped silently


def test_report_is_identical_sequential_and_parallel(tmp_path, monkeypatch, old_truth):
    """The process pool (misc/cli/parallel.py) changes nothing in any table, the summary or the normalized CBOMs:
    every file written with --jobs 1 and with two spawned workers is the same byte for byte (the timestamps and the
    matchers' timings aside), RaQuN's files included where the `raqun` extra is installed."""
    from typer.testing import CliRunner

    from analysis.matchers import raqun
    from misc.cli import analysis_cmd

    with_raqun = ["--raqun"] if raqun.available() else []

    exp = _fake_experiment(tmp_path, python=True)
    monkeypatch.setattr(analysis_cmd, "experiment_dir", lambda name: tmp_path / name)

    def files() -> dict[str, bytes]:
        out = {
            p.relative_to(exp).as_posix(): p.read_bytes()
            for p in exp.rglob("*")
            if p.is_file() and (p.parent.name == "_ANALYSIS" or p.name == "run1.norm.json")
        }
        summary = out["_ANALYSIS/_SUMMARY.md"].split(b"\n")
        timing_rows = (b"| exact matcher |", b"| RaQuN |")  # the "Matching time" table
        out["_ANALYSIS/_SUMMARY.md"] = b"\n".join(
            line for line in summary if b"summary generated" not in line and not line.startswith(timing_rows)
        )
        timing = {"matchlevels-run1.csv": {"seconds"}, "matchlevels-raqun-run1.csv": {"seconds"},
                  "matchers-raqun-run1.csv": {"exact_seconds", "raqun_seconds"}}  # fmt: skip
        for name, columns in timing.items():
            if f"_ANALYSIS/{name}" in out:
                rows = [{k: v for k, v in r.items() if k not in columns} for r in _read_csv(exp / "_ANALYSIS" / name)]
                out[f"_ANALYSIS/{name}"] = json.dumps(rows).encode()
        info = json.loads(out["_ANALYSIS/tables-run1.json"])
        info.pop("generated_at", None)
        out["_ANALYSIS/tables-run1.json"] = json.dumps(info).encode()
        return out

    runner = CliRunner()
    result = runner.invoke(analysis_cmd.analysis_app, ["report", "exp-tables", "--jobs", "1", *with_raqun])
    assert result.exit_code == 0, result.output
    sequential = files()
    result = runner.invoke(analysis_cmd.analysis_app, ["report", "exp-tables", "--jobs", "2", *with_raqun])
    assert result.exit_code == 0, result.output
    parallel = files()
    assert len(sequential) > 20 and sequential.keys() == parallel.keys()
    assert [name for name in sequential if sequential[name] != parallel[name]] == []
    # two repositories went through the match step, four CBOMs through normalization and validation
    groups = _read_csv(exp / "_ANALYSIS" / "groups-exact-run1.csv")
    assert {r["snapshot"] for r in groups} == {SNAPSHOT, PYTHON_SNAPSHOT}
    assert len(_read_csv(exp / "_ANALYSIS" / "schema-run1.csv")) == 4


def test_repositories_section_links_pinned_commits_folds_by_language_or_lists_sizes():
    from analysis.summary import _repositories

    sha = "868cf4ab2ca5a0a39da40e5a14dd740b203662b2"
    repos = [
        {"full_name": "jpadilla/pyjwt", "language": "Python", "commit": sha},
        {"full_name": "bfcbom/micro-go", "language": "Go", "commit": "74aa", "path": "/app/experiments/corpus/micro"},
        {"full_name": "jwtk/jjwt", "language": "Java", "commit": "0df9"},
        {"full_name": "golang-jwt/jwt", "language": "Go", "commit": "d4bd"},
        {"full_name": "example/rusty", "language": "Rust", "git_url": "https://gitlab.com/example/rusty.git"},
    ]
    lines = _repositories({"repos": repos})
    assert lines[0] == "### Repositories" and "The 5 repositories the stored runs cover" in lines[2]
    header = next(line for line in lines if line.startswith("| Java"))
    assert header == "| Java (1) | Python (1) | Go (2) | Rust (1) |"  # paper languages first, then the rest
    rows = [line for line in lines if line.startswith("| ") and not line.startswith(("| Java", "| ---"))]
    assert rows[0] == (
        "| [jwtk/jjwt](https://github.com/jwtk/jjwt/tree/0df9) "
        f"| [jpadilla/pyjwt](https://github.com/jpadilla/pyjwt/tree/{sha}) "
        "| bfcbom/micro-go (fixture) | example/rusty |"
    )
    assert rows[1] == "|  |  | [golang-jwt/jwt](https://github.com/golang-jwt/jwt/tree/d4bd) |  |"  # sorted by name
    sized = _repositories({"repos": [{**repos[0], "size_kb": 2048}, {**repos[2], "size_kb": 512}, repos[1]]})
    assert "| repository | language | size MiB |" in sized
    assert "| [jwtk/jjwt](https://github.com/jwtk/jjwt/tree/0df9) | Java | 0.5 |" in sized
    assert f"| [jpadilla/pyjwt](https://github.com/jpadilla/pyjwt/tree/{sha}) | Python | 2.0 |" in sized
    assert "| bfcbom/micro-go (fixture) | Go |  |" in sized
    counted = _repositories({"repos": [
        {**repos[2], "files": 1200, "source_files": 980, "checkout_bytes": 7 * 1024**2, "source_bytes": 3 * 1024**2},
        {**repos[0], "size_kb": 2048},
    ]})  # fmt: skip
    assert "| repository | language | files | source files | MiB | source MiB | source share |" in counted
    assert "| [jwtk/jjwt](https://github.com/jwtk/jjwt/tree/0df9) | Java | 1'200 | 980 | 7.0 | 3.0 | 0.43 |" in counted
    assert f"| [jpadilla/pyjwt](https://github.com/jpadilla/pyjwt/tree/{sha}) | Python |  |  |  |  |  |" in counted
    assert _repositories({}) == [] and _repositories({"repos": []}) == []


def test_spellings_per_identity_count_distinct_raw_values_per_tool():
    from analysis.summary_rqs import _spellings

    def row(tool, raw, mapped, status="mapped", asset_type="algorithm"):
        return {"tool": tool, "raw": raw, "mapped": mapped, "status": status, "asset_type": asset_type}

    rows = [
        row("a", "sha256", "algorithm=SHA-256;family=SHA-2"),
        row("a", "SHA-256", "algorithm=SHA-256;family=SHA-2"),
        row("a", "RSA", "family=RSA"),
        row("b", "SHA256", "algorithm=SHA-256;family=SHA-2"),
        row("b", "foo", "", status="unmapped"),
        row("b", "['digest']", "functions=digest"),  # no identity: not a spelling of an algorithm
        row("b", "CA_ecdsa.pem", "algorithm=ECDSA;family=ECDSA", asset_type="certificate"),  # a file's name
        row("b", "ecdsa", "algorithm=ECDSA;family=ECDSA", asset_type=""),  # no asset type: counts
    ]
    text = "\n".join(_spellings(rows))
    assert "| a | 2 | 3 | 1.50 | SHA-256 (2: `SHA-256`, `sha256`) |" in text  # as written: code
    assert "| b | 2 | 2 | 1.00 | SHA-256 (1: `SHA256`) |" in text  # `ecdsa` counted, the certificate's file name not
    assert "`SHA-256` 3 spellings by 2 tools" in text and _spellings([]) == []


def test_export_runs_the_report_and_zips_the_summary(tmp_path, monkeypatch):
    import zipfile

    from typer.testing import CliRunner

    from misc.cli import analysis_cmd, experiment_cmd

    exp = _fake_experiment(tmp_path)
    monkeypatch.setattr(analysis_cmd, "experiment_dir", lambda name: tmp_path / name)
    monkeypatch.setattr(experiment_cmd, "experiment_dir", lambda name: tmp_path / name)
    dest = tmp_path / "out"
    result = CliRunner().invoke(experiment_cmd.experiment_app, ["export", "exp-tables", "--dest", str(dest)])
    assert result.exit_code == 0, result.output
    # off a terminal, every step prints one line when it ends (misc/cli/progress.py)
    assert "normalize CBOMs: " in result.output and "zip: " in result.output
    names = zipfile.ZipFile(dest / "exp-tables.zip").namelist()
    assert "exp-tables/_ANALYSIS/_SUMMARY.md" in names and "exp-tables/_ANALYSIS/micro-run1.csv" in names
    assert (exp / "_ANALYSIS" / "_SUMMARY.md").exists()

    (exp / "_ANALYSIS" / "_SUMMARY.md").unlink()
    result = CliRunner().invoke(
        experiment_cmd.experiment_app, ["export", "exp-tables", "--dest", str(dest), "--no-report"]
    )
    assert result.exit_code == 0 and not (exp / "_ANALYSIS" / "_SUMMARY.md").exists()


def test_summary_markdown_from_csv_rows():
    from analysis import summary as sm, summary_blocks as sb, summary_rqs as sr

    assert sb.md_table(["a", "b"], [["x|y", 1]]) == ["| a | b |", "| --- | ---: |", "| x\\|y | 1 |"]
    # numbers get ' between thousands, in cells and through `_n`; other text stays as it is
    assert sb.md_table(["n", "x"], [[13043, "1234.5"]])[2] == "| 13'043 | 1'234.5 |"
    values = (999, "-1000", "1.4.0", "2026-10-21", None)
    assert [sb._n(v) for v in values] == ["999", "-1'000", "1.4.0", "2026-10-21", ""]
    # a negative fraction keeps its sign, also as a table cell (a correlation of -0.3 is not 0.3)
    assert [sb._n(v) for v in ("-0.3", -0.54, "-1234.5")] == ["-0.3", "-0.54", "-1'234.5"]
    assert sb._num(-0.273) == "-0.3" and sb.md_table(["a", "b"], [["x", "-0.81"]])[2] == "| x | -0.81 |"
    # CycloneDX's asset types in the standard's order, then a value outside them
    types = ["unknown", "related-crypto-material", "algorithm", "certificate"]
    assert sr._asset_types(types) == ["algorithm", "certificate", "related-crypto-material", "unknown"]
    base = {"n_items": "11"}
    weak = {**base, "tool": "weak", "bar_verdict": "bar failed"}
    good = {**base, "tool": "good", "bar_verdict": "bar passed"}
    rows = [
        {**weak, "language": "java", "verdict": "fail", "strict": "0", "lenient": "2", "repo": "7",
         "recall_lenient": "0.182", "precision": "0.5", "f1": "0.267"},
        {**weak, "language": "go", "verdict": "error"},
        {**good, "language": "java", "verdict": "pass", "strict": "9", "lenient": "11", "repo": "11",
         "recall_lenient": "1.0", "precision": "1.0", "f1": "1.0"},
        {**good, "language": "go", "verdict": "unsupported"},
    ]  # fmt: skip
    lines = sm._micro(rows, [])
    assert sb.style_issues("\n".join(lines)) == []
    assert "| tool | java | go | bar exam |" in lines  # paper languages first, then the tool's verdict
    passed, failed = f"| good | {OK} 11 | – | {OK} passed |", f"| weak | {FAIL} 2 | error | {FAIL} failed |"
    assert lines.index(passed) < lines.index(failed)
    verdicts = lines[lines.index("### Verdicts") :]  # the hand-over into the later specs
    assert verdicts[2] == "1 of 2 tools passes the bar, 1 failed it (weak)."
    assert verdicts[3].startswith("Every passed tool ") and "no `tool_languages:` entry follows" in verdicts[3]
    assert "tools: [good]" in lines
    assert "tool_languages:" not in lines
    assert "| weak | 0 / 2 · 7 |  |" in lines
    assert "| weak | 0.18 / 0.50 / 0.27 |  |" in lines and "| good | 1.00 / 1.00 / 1.00 | – |" in lines


def test_reported_section_shows_raw_counts_and_the_repo_matrix():
    from analysis import summary_rqs as sr

    def row(repo, tool, status, lang="Java", expect="", **counts):
        r = {"repo": repo, "language": lang, "expect_crypto": expect, "tool": tool, "run": "1", "variant": "original",
             "status": status}  # fmt: skip
        if status == "ok":
            r.update(
                {
                    k: "0"
                    for k in (
                        "components",
                        "crypto_assets",
                        "located_file_assets",
                        "located_line_assets",
                        "algorithm_assets",
                        "certificate_assets",
                        "protocol_assets",
                        "material_assets",
                        "other_assets",
                    )
                }
            )
            r.update({k: str(v) for k, v in counts.items()})
        return r

    rows = [
        row(
            "o/a",
            "t1",
            "ok",
            components=40,
            crypto_assets=10,
            algorithm_assets=8,
            certificate_assets=2,
            located_file_assets=6,
            located_line_assets=5,
        ),
        row("o/b", "t1", "ok", lang="Python", expect="low", components=3, crypto_assets=0),
        row("o/a", "t2", "unsupported"),
        row("o/b", "t2", "timeout", lang="Python", expect="low"),
        row("o/a", "t1", "ok", components=99, crypto_assets=99),  # a second repetition is not counted
    ]
    rows[-1]["run"] = "2"
    lines = sr._reported(rows, 1)
    assert "| t1 | 2 | 1 | 0 | 43 | 10 | 8 | 2 | 0 | 0 | 0 | 5 | 0.60 | 0.50 |" in lines
    assert "| t2 | 0 |  | 1 |  |  |  |  |  |  |  |  |  |  |" in lines  # its one run timed out: failed
    assert "| repo | language | expect | t1 | t2 |" in lines
    assert "| o/a | java |  | 10 | – |" in lines and "| o/b | python | low | 0 | × |" in lines
    assert "| all |  |  | 10 |  |" in lines
    assert "expect" not in "\n".join(sr._reported([r for r in rows if r["repo"] == "o/a"], 1))


def test_summary_starts_with_when_how_long_and_how_much_ram(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from misc.cli import analysis_cmd

    exp = _fake_experiment(tmp_path)
    for tool, peak in (("cbomkit", 3000.0), ("cipherradar", 900.0)):
        meta_path = exp / SNAPSHOT / "original" / tool / "run1.meta.json"
        meta = json.loads(meta_path.read_text())
        meta.update(
            peak_memory_mb=peak,
            memory_limit_mb=4096.0,
            oom_kills=0,
            received_at="2026-10-18T10:00:00Z",
            enqueued_at="2026-10-18T09:58:00Z",
            started_at="2026-10-18T09:59:30Z",
            finished_at="2026-10-18T10:00:00Z",
            bfcbom_commit="abc123def456",
        )
        meta_path.write_text(json.dumps(meta))
    session = {
        "session": "s1",
        "command": "run",
        "status": "completed",
        "started_at": "2026-10-18T08:00:00Z",
        "finished_at": "2026-10-18T10:30:00Z",
        "runner_commit": "abc123def456-dirty",
        "images": {"cbomkit": "sha256:" + "0" * 64},
        "host": {"cpus": 10, "ram_total_mb": 20480.0},
        "memory_budget_gb": 14,
        "waves": [["cbomkit"], ["cipherradar"]],
        "ram_peak_used_mb": 15360.0,
    }
    (exp / "_run-log.json").write_text(json.dumps([session]))
    monkeypatch.setattr(analysis_cmd, "experiment_dir", lambda name: tmp_path / name)
    result = CliRunner().invoke(analysis_cmd.analysis_app, ["report", "exp-tables"])
    assert result.exit_code == 0, result.output
    summary = (exp / "_ANALYSIS" / "_SUMMARY.md").read_text(encoding="utf-8")
    assert summary.index("| repositories |") < summary.index("## Contents") < summary.index("### Runs")
    assert "| ran | 2026-10-18 08:00 UTC to 2026-10-18 10:30 UTC |" in summary
    assert "| duration | 2 h 30 min in 1 runner session (1 completed) |" in summary
    assert "| sessions |" not in summary
    assert "| host | 20.0 GiB RAM, 10 CPUs (Docker VM) |" in summary
    assert "| memory budget | 14 GiB -> 2 wave(s) (last session) |" in summary
    assert "| peak RAM in use | 15.0 GiB of 20.0 GiB (0.75) on the VM" in summary
    assert "| peak RAM of a job | 2.9 GiB: `cbomkit` on `bfcbom/micro-java`" in summary
    assert "| queue wait |" not in summary  # a batch enqueues everything at once: the wait is only the position
    # the workers' images and the runner were built from different commits: which is which, and the mark
    assert (
        f"| BF-CBOM commit | workers `abc123def456` (2 runs), runner `abc123def456-dirty` {FAIL} the workers ran "
        "another build than the runner (`make up-prod` rebuilds them, the board shows each) (`-dirty`: built from "
        "uncommitted changes) |" in summary
    )
    from analysis.summary import _commits

    same = _commits([{"bfcbom_commit": "c1"}] * 3, [{"runner_commit": "c1"}])
    assert same == [["BF-CBOM commit", "`c1` (workers and runner)"]]
    assert _commits([{"bfcbom_commit": "c1"}], []) == [["BF-CBOM commit", "workers `c1` (1 run)"]]
    assert "| worker image ids | 1 recorded in `_run-log.json` (by content, per session) |" in summary
    header = "| tool | ok | error | timeout | oom | unsupported | median s | tool version |"
    assert header in summary and "| cbomkit | 1 |  |  |  |  | 1.5 |" in summary
    limits = summary[summary.index("### Memory limits") :]
    assert (
        "| tool | limit GiB | max peak GiB | of limit | p90 peak GiB | at limit | OOM kills | failed for memory |"
        in limits
    )
    assert limits.index("| cbomkit | 4.0 | 2.9 | 0.73 | 2.9 |  | 0 | 0 |") < limits.index("| cipherradar |")
    assert "Empty: no run of this experiment recorded it." in limits
    assert f"{OK} No run failed for memory." in limits
    runs = {r["tool"]: r for r in _read_csv(exp / "_ANALYSIS" / "runs.csv")}
    assert runs["cbomkit"]["queue_sec"] == "90.0" and runs["cbomkit"]["bfcbom_commit"] == "abc123def456"


def test_run_rows_carry_usage_and_tailored(tmp_path):
    from analysis.tables import run_rows

    exp = _fake_experiment(tmp_path)
    meta_path = exp / SNAPSHOT / "original" / "cbomkit" / "run1.meta.json"
    meta = json.loads(meta_path.read_text())
    meta["usage"] = {
        "requests": 4,
        "requests_failed": 1,
        "input_tokens": 1000,
        "cached_input_tokens": 300,
        "cache_write_tokens": 0,
        "output_tokens": 50,
        "reasoning_tokens": 7,
        "models": {"m-2026": 3},
    }
    meta_path.write_text(json.dumps(meta))
    rows = {r["tool"]: r for r in run_rows(exp, tailored={"cbomkit": frozenset({"bfcbom/micro-java"})})}
    assert rows["cbomkit"]["tailored"] is True and rows["cipherradar"]["tailored"] is False
    assert (rows["cbomkit"]["requests"], rows["cbomkit"]["cached_input_tokens"]) == (4, 300)
    assert rows["cbomkit"]["models_answered"] == "m-2026" and "models_answered" not in rows["cipherradar"]


def test_error_line_skips_the_echoed_command():
    from analysis.tables import error_line

    text = (
        "cdxgen cmd: cdxgen -o /tmp/x/bom.json /tmp/x/repo\ncdxgen_failed rc=-9: Downloading gradle\n"
        'Traceback (most recent call last):\n  File "/app/w.py", line 1, in f\n    raise RuntimeError(msg)\n'
        "RuntimeError: cdxgen_failed rc=-9: Downloading gradle\n  BUILD FAILED\n"
    )
    assert error_line(text) == "RuntimeError: cdxgen_failed rc=-9: Downloading gradle"
    assert error_line("cdxgen cmd: cdxgen x\ncdxgen timeout during run") == "cdxgen timeout during run"
    assert error_line("cradar cmd: cradar scan x") is None and error_line(None) is None


def test_workaround_line_collects_the_recorded_setup_workarounds():
    from analysis.tables import workaround_line

    notes = (
        "cradar: 1 Java file with the known crash trigger added to .cradarignore\n"
        "cradar cmd: cradar --verbose scan /tmp/r\n"
        "workaround: .cradarignore a/B.java (files CipherRadar crashes on)\n"
    )
    expected = ".cradarignore a/B.java (files CipherRadar crashes on)"
    assert workaround_line(notes) == expected
    assert workaround_line("cradar cmd: cradar scan\n") is None and workaround_line(None) is None


def test_xgreps_own_words_on_limiting_its_analysis_become_the_runs_tool_warning():
    from analysis.tables import tool_warning_line
    from workers.xgrep.main import limits

    stderr = (
        "scanning 3'201 files\n"
        "codebase is very large; skipping cross-file analysis (graph build + interfile passes) to keep scan "
        "time/memory bounded \n"
        " reporting intra-file findings only (set XGREP_MAX_GRAPH_FILES=0 to force it, or raise the budget)\n"
        " reporting intra-file findings only (set XGREP_MAX_GRAPH_FILES=0 to force it, or raise the budget)\n"
        "done: 146 components\n"
    )
    found = limits(stderr)
    assert len(found) == 2 and found[0].startswith("codebase is very large") and found[1].startswith("reporting")
    assert limits("scanning 12 files\ndone\n") == []
    notes = "xgrep cmd: xgrep sbom x\n" + "".join(f"tool warning: {line}\n" for line in found)
    assert tool_warning_line(notes) == ";".join(found) and tool_warning_line("xgrep cmd: x") is None


def test_every_integrated_tool_declares_its_packaging():
    """analysis/README.md "Packaging per tool" has a row for every integrated tool (compare by items)."""
    import re

    from common.tools_registry import load_tools

    readme = (Path(__file__).resolve().parents[1] / "analysis" / "README.md").read_text(encoding="utf-8")
    section = readme.split("### Packaging per tool", 1)[1].split("\n## ", 1)[0]
    rows = [line.split("|")[1] for line in section.splitlines() if line.startswith("| ") and "---" not in line][1:]
    declared = {re.sub(r"[^a-z0-9]", "", name.lower()) for row in rows for name in row.split(",")}
    integrated = {t for t, info in load_tools().items() if info.get("status") == "integrated"}
    assert {t for t in integrated if re.sub(r"[^a-z0-9]", "", t) not in declared} == set()


def _run(tool, snapshot, seconds, *, status="ok", variant="original", run=1, language="Java", source=None):
    return {"tool": tool, "snapshot": snapshot, "variant": variant, "run": run, "language": language,
            "status": status, "duration_sec": seconds, "repo_source_files": source}  # fmt: skip


def test_runtime_rows_count_each_repository_once_with_spread_ci_and_size():
    from analysis.tables import runtime_rows

    runs = [
        # slow: four Java repos whose time grows with their size; repo a ran twice and has a mutant
        _run("slow", "a", 100.0, source=100), _run("slow", "a", 120.0, run=2, source=100),
        _run("slow", "a", 1000.0, variant="m-1", source=100),  # a's median is 120: the mutant does not dominate
        _run("slow", "b", 200.0, source=200), _run("slow", "c", 400.0, source=400),
        _run("slow", "d", 900.0, status="timeout", source=800),  # ran, no ok time: counts in hours and timeouts only
        _run("slow", "e", 800.0, language="Python", source=800),
        _run("slow", "f", None, status="unsupported", language="Go"),  # never ran
        # fast: about the same everywhere
        _run("fast", "a", 10.0), _run("fast", "b", 11.0), _run("fast", "c", 10.0),
    ]  # fmt: skip
    rows = {(r["tool"], r["language"]): r for r in runtime_rows(runs)}
    assert set(rows) == {("fast", "all"), ("fast", "Java"), ("slow", "all"), ("slow", "Java"), ("slow", "Python")}
    slow = rows[("slow", "all")]
    assert (slow["repos"], slow["runs"], slow["timeouts"]) == (4, 7, 1)  # a, b, c, e; the unsupported run is out
    assert slow["median_sec"] == 300.0  # median of 120, 200, 400, 800
    assert slow["max_sec"] == 1000.0  # the slowest single ok run
    assert slow["median_ci_low"] <= 300.0 <= slow["median_ci_high"]
    assert slow["timeout_share"] == 1 / 7
    assert slow["hours"] == (100 + 120 + 1000 + 200 + 400 + 900 + 800) / 3600
    assert slow["rerun_cv"] == pytest.approx(10 / 110) and slow["rerun_pairs"] == 1  # a/original: 100 and 120
    assert slow["size_rho"] == 1.0 and slow["sec_per_1k_source_files"] == 1000.0
    fast = rows[("fast", "all")]
    assert fast["spread_cv"] < 0.1 < slow["spread_cv"]
    assert "size_rho" not in fast and "rerun_cv" not in fast  # no sizes, no repetitions
    assert "median_ci_low" not in rows[("slow", "Python")]  # one repository: no interval
    assert runtime_rows(runs) == runtime_rows(runs)  # the bootstrap is seeded
    micro = [_run("one", r, t, source=1) for r, t in (("a", 1.0), ("b", 2.0), ("c", 3.0))]  # one file each
    one = next(r for r in runtime_rows(micro) if r["language"] == "all")
    assert "size_rho" not in one and "sec_per_1k_source_files" not in one  # one size: nothing to scale by


def test_runtime_rows_report_peak_memory_and_cpu_per_repository_and_the_limits_apart():
    from analysis.summary import _memory_limits
    from analysis.summary_rqs import _runtime
    from analysis.tables import RUNTIME_COLUMNS, memory_failure, runtime_rows

    def mem(snapshot, peak, *, cores=1.0, hits=0, oom=0, status="ok", error=None):
        meta = {"limit_hits": hits, "oom_kills": oom, "error": error}
        return {**_run("t", snapshot, 10.0, status=status), "peak_memory_mb": peak, "memory_limit_mb": 4096.0,
                "cpu_seconds": 10.0 * cores, "cpu_cores": cores, **meta,
                "memory_failure": memory_failure(status, meta)}  # fmt: skip

    runs = [mem("a", 1000.0, cores=2.0), mem("a", 3000.0, cores=4.0), mem("b", 2000.0, cores=1.0)]
    runs += [mem("c", 4096.0, hits=5, oom=1, status="oom"), mem("d", 900.0, status="error", error="parse error")]
    row = next(r for r in runtime_rows(runs) if r["language"] == "all")
    # a repository's peak is its largest run: a 3000, b 2000, c 4096, d 900
    assert (row["peak_median_mb"], row["peak_max_mb"], row["limit_mb"]) == (2500.0, 4096.0, 4096.0)
    assert (row["at_limit"], row["oom"], row["memory_failures"]) == (1, 1, 1)
    # CPU over the ok runs, a repository's value the median of its runs: cores a 3.0, b 1.0; CPU s a 30, b 10
    assert (row["cores_median"], row["cores_max"]) == (2.0, 4.0) and "cores_ci_low" not in row  # two repositories
    assert (row["cpu_sec_median"], row["cpu_sec_p90"], row["cpu_sec_max"]) == (20.0, 28.0, 40.0)
    older = [{k: v for k, v in r.items() if k not in ("limit_hits", "cpu_seconds", "cpu_cores")} for r in runs]
    old = next(r for r in runtime_rows(older) if r["language"] == "all")  # workers that did not record them
    assert "at_limit" not in old and "cores_median" not in old and "cpu_sec_median" not in old
    assert row["peak_ci_low"] <= 2500.0 <= row["peak_ci_high"] and row["peak_spread_cv"] > 0  # as for time
    csv_row = {c: ("" if row.get(c) is None else str(row[c])) for c in RUNTIME_COLUMNS}
    text = "\n".join(_runtime([csv_row]))
    assert "| tool | repos | median s | 95 % CI s |" in text and "| median GiB | 95 % CI GiB |" in text  # one table
    assert "| p90 s | timeouts | median GiB |" in text and "| max GiB | median CPU s |" in text  # no spread printed
    assert "| median CPU s | 95 % CI CPU s | median cores | max cores |" in text
    assert "limit GiB" not in text
    line = next(x for x in text.splitlines() if x.startswith("| t |"))
    assert "| 10.0 | 0 | 2.4 | " in line  # p90 s, timeouts as a count (as in "Runs"), median GiB
    assert line.endswith("| 20.0 |  | 2.0 | 4.0 |")  # CPU s, cores: one decimal each
    assert f"| {row['peak_ci_low'] / 1024:.1f} - {row['peak_ci_high'] / 1024:.1f} |" in line
    csv_runs = [{"repo": r["snapshot"], **{k: ("" if v is None else str(v)) for k, v in r.items()}} for r in runs]
    limits = "\n".join(_memory_limits(csv_runs, [csv_row]))
    assert "| t | 4.0 | 4.0 | 1.00 | 3.7 | 1 | 1 | 1 |" in limits  # at limit, OOM kills, failed for memory
    assert f"{FAIL} 1 run may have failed for memory." in limits and "`t` on `c`" in limits and "`d`" not in limits
    assert "reached the limit and still finished" not in limits  # c is listed as a failure, not twice
    # an ok run at the limit is listed apart: only a peak at the limit itself may be too low
    capped = {**csv_runs[2], "repo": "e", "limit_hits": "3", "peak_memory_mb": "4096.0"}
    ok = "\n".join(_memory_limits([*csv_runs[:3], capped], [csv_row]))
    assert f"{CAVEAT} 1 run reached the limit and still finished." in ok
    assert f"<summary>{LIST} Runs at the limit that finished (1)</summary>" in ok
    assert "- `t` on `e` (original, run 1): ok, peak 4.0 of 4.0 GiB, 3 limit hits" in ok
    assert ok.index("still finished") < ok.index(f"{OK} No run failed for memory.")


def test_runs_without_a_result_are_listed_by_tool_then_repository():
    from analysis.summary import _runs

    def row(tool, repo, status="error"):
        return {"tool": tool, "repo": repo, "variant": "original", "run": "1", "status": status, "duration_sec": "1",
                "tool_version": "", "error": "boom"}  # fmt: skip

    lines = _runs([row("zeta", "o/a"), row("alpha", "o/b"), row("alpha", "o/a", "timeout"), row("alpha", "o/c", "ok")])
    assert [x for x in lines if " on `o/" in x] == [
        "- `alpha` on `o/a` (original, run 1): timeout, `boom`",
        "- `alpha` on `o/b` (original, run 1): error, `boom`",
        "- `zeta` on `o/a` (original, run 1): error, `boom`",
    ]
    assert "1 of the 3 repositories have a result from every run on them." in lines  # o/c


def test_the_repositories_section_states_the_draw_of_a_drawn_corpus():
    from analysis.summary import _draw, _repositories

    stats = {"searched": 53694, "requests": 0, "excluded": 4, "no_crypto": 481, "clone_failed": 0, "unresolved": 4,
             "no_libraries": 315}  # fmt: skip
    lines = _draw({"corpus_draw": {"stats": stats}}, 54)
    assert lines[0] == "The draw of the corpus file went through 858 candidates and sampled 54 of them."
    passed_over = ("It passed over 804: 481 without cryptography in the pre-filter, 315 that do not declare the "
                   "snippets' libraries, 4 excluded by name, 4 without a commit at the draw's moment.")  # fmt: skip
    assert lines[1] == passed_over
    assert _draw({}, 54) == []  # a hand-made corpus
    repos = [{"full_name": "o/a", "language": "Go", "commit": "ab" * 20}]
    assert lines[0].replace("54", "1").replace("858", "805") in _repositories(
        {"repos": repos, "corpus_draw": {"stats": stats}}
    )


def test_memory_failure_names_why_a_failed_run_may_have_failed_for_memory():
    from analysis.tables import memory_failure

    assert memory_failure("oom", {"oom_kills": 1, "limit_hits": 3}) == "oom kill"
    assert memory_failure("error", {"error": "RuntimeError: backend_oom"}) == "out of memory"
    assert memory_failure("error", {"error": "java.lang.OutOfMemoryError: Java heap space"}) == "out of memory"
    assert memory_failure("timeout", {"limit_hits": 2}) == "at limit"
    assert memory_failure("error", {"error": "parse error", "limit_hits": 0}) is None
    assert memory_failure("ok", {"oom_kills": 0, "limit_hits": 7}) is None  # an ok run did not fail


def test_independent_tools_section_shows_a_table_only_when_two_tools_that_count_as_one_ran():
    """Tools that share their detection logic count as one. The section states that rule, and it lists such tools
    only when two of them ran in the experiment: in every other experiment each tool counts on its own."""
    from analysis.summary_blocks import style_issues
    from analysis.summary_rqs import _voters

    sonar = {"voter_group": "cbomkit", "engine": "sonar-cryptography"}
    info = {"voters": {"cbomkit": sonar, "cbomkit-jar": sonar, "xgrep": {"voter_group": "xgrep", "engine": "xgrep"}}}
    rule = "Tools that share their detection logic count as one tool, since they cannot confirm each other"
    both = "\n".join(_voters(info, {"cbomkit", "cbomkit-jar", "xgrep"}))
    assert both.startswith("### Independent tools\n") and rule in both
    assert "| counts as | tools | engine |\n" in both
    assert "| cbomkit | cbomkit, cbomkit-jar | sonar-cryptography |" in both
    one = "\n".join(_voters(info, {"cbomkit", "xgrep"}))  # cbomkit-jar is in the spec, but it did not run
    assert rule in one and "|" not in one
    assert "No two tools of this experiment share their detection logic, so every tool counts on its own." in one
    assert style_issues(both) == style_issues(one) == []
    assert _voters({}, {"cbomkit"}) == []  # tables written without the voter map: no section


def test_summary_names_the_llm_workers_only_where_one_ran():
    """An experiment without an LLM worker reads nothing of them: not in a column's note, not as a grouping, not in
    the list of files and settings. With one, each of those passages is there."""
    from analysis import summary as sm
    from analysis.summary_rqs import _conformance, _groupings, llm_ran

    assert not llm_ran([{"tool": "cbomkit", "requests": ""}, {"tool": "xgrep"}])
    assert llm_ran([{"tool": "cbomkit", "requests": ""}, {"tool": "claude", "requests": "12"}])

    def text(lines: list[str]) -> str:
        return "\n".join(lines)

    def grouping(name: str, groups: int) -> dict:
        return {"dimension": "algorithm", "level": "L4", "grouping": name, "voter_groups": str(groups),
                "ranked": "3", "kendall_tau": "1.0", "ranking": "a;b;c"}  # fmt: skip

    rows = [grouping("declared", 4), grouping("llm-merged", 3), grouping("engine-merged", 3)]
    assert "| dimension | engine-merged |" in text(_groupings(rows)) and "llm" not in text(_groupings(rows)).lower()
    with_llm = text(_groupings(rows, llm=True))
    assert "| dimension | llm-merged | engine-merged |" in with_llm and "the LLM workers as one tool." in with_llm
    assert _groupings(rows[:2]) == [] == _groupings(rows[:1], llm=True)  # the declared grouping alone: no section

    def cbom(tool: str, by: str) -> dict:
        return {"tool": tool, "cbom_by": by, "schema": "1.7", "valid": "true", "bom_format": "CycloneDX",
                "spec_version": "1.7", "error_kinds": ""}  # fmt: skip

    assert "LLM" not in text(_conformance([cbom("cbomkit", "tool")], [], [], []))
    assert "(the LLM workers)" in text(_conformance([cbom("cbomkit", "tool"), cbom("claude", "bf-cbom")], [], [], []))

    info = {"rows": {"runs.csv": 3, "grouping-run1.csv": 7}, "settings": {"level": "L4", "merge_llm": False}}
    plain, llm = text(sm._files(info, 1)), text(sm._files(info, 1, llm=True))
    assert "llm" not in plain.lower() and "`level=L4`" in plain
    assert "LLM tokens and costs" in llm and "the LLM workers as one" in llm and "`merge_llm=False`" in llm
    assert "`merge_llm=True`" in text(sm._files({"settings": {"merge_llm": True}}, 1))  # a setting that was set


def test_stability_section_names_the_pairs_that_lost_a_repetition():
    """A repetition without a result leaves fewer runs to compare, so "identical" then holds for the completed runs
    only: the section says which tool and repository that is."""
    from analysis.summary_blocks import style_issues
    from analysis.summary_rqs import _stability

    def row(tool: str, repo: str, runs: int) -> dict:
        return {"tool": tool, "repo": repo, "runs": str(runs), "jaccard_mean": "1.0", "jaccard_min": "1.0",
                "records_cv": "0.0", "flux": "0.0", "unstable": ""}  # fmt: skip

    full = [row("cbomkit", "curl/curl", 3), row("xgrep", "curl/curl", 3)]
    assert "Fewer runs" not in "\n".join(_stability(full, 3))
    text = "\n".join(_stability([*full, row("cryptobomforge", "curl/curl", 2)], 3))
    assert f"{CAVEAT} Fewer than 3 runs compared, since a repetition gave no result: " in text
    assert "`cryptobomforge` on `curl/curl` (2 of 3)." in text and "[Runs](#runs)" in text
    assert "(2 of 3)" in "\n".join(_stability([row("cbomkit", "o/a", 2)], 3))  # every pair lost one: still said
    assert style_issues(text) == []


def test_runtime_section_lists_the_slowest_tool_first_with_its_languages():
    from analysis.summary_rqs import _content
    from analysis.tables import RUNTIME_COLUMNS, runtime_rows

    runs = [_run("fast", s, 10.0, source=50) for s in "abc"] + [_run("slow", s, 600.0, source=50) for s in "abc"]
    runs += [_run("slow", "p", 60.0, language="Python", source=50)]
    rows = [{c: ("" if r.get(c) is None else str(r[c])) for c in RUNTIME_COLUMNS} for r in runtime_rows(runs)]
    text = "\n".join(_content([], [], [], [], [], rows))
    assert "### Run time" in text
    assert text.index("| slow |") < text.index("| fast |")
    assert "| tool | Java | Python |" in text and "| slow | 600.0 (3) | 60.0 (1) |" in text


def test_repositories_section_counts_by_language_and_size_stratum():
    from analysis.summary import _repositories, _size_strata

    repos = [
        {
            "full_name": "bfcbom/micro-java",
            "language": "Java",
            "commit": "aa",
            "path": "/x",
            "checkout_bytes": 6777,
            "files": 2,
        },
        {
            "full_name": "apache/kafka",
            "language": "Java",
            "commit": "bb",
            "checkout_bytes": 66_498_015,
            "stars": 31_000,
        },
        {
            "full_name": "jpadilla/pyjwt",
            "language": "Python",
            "commit": "cc",
            "checkout_bytes": 2_621_440,
            "stars": 1_500,
        },
        {"full_name": "golang-jwt/jwt", "language": "Go", "commit": "dd", "checkout_bytes": 5 * 1024**2, "stars": 120},
    ]
    lines = _size_strata(repos)
    text = "\n".join(lines)  # the table first, the strata explained in its collapsed columns
    assert lines[0].startswith("| language |") and f"<summary>{COLUMNS} Columns</summary>" in text
    assert "the checkout at the pinned commit (`checkout_bytes`" in text
    assert "--size-bins 300-3000,3000-30000,30000-" in text and "--star-bins 50-300,300-2000,2000-" in text
    # the count, the sizes, then the stars; the micro project has no star count
    assert ("| language | all | < 300 KiB | 300-3000 KiB | 3000-30000 KiB | >= 30000 KiB | < 50 stars | 50-300 stars "
            "| 300-2000 stars | >= 2000 stars | stars unknown |") in lines  # fmt: skip
    assert "| Java | 2 | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 1 | 1 |" in lines
    assert "| Python | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 0 |" in lines
    assert "| Go | 1 | 0 | 0 | 1 | 0 | 0 | 1 | 0 | 0 | 0 |" in lines
    assert next(x for x in lines if x.startswith("| all")) == "| all | 4 | 1 | 1 | 1 | 1 | 0 | 1 | 1 | 1 | 1 |"
    # GitHub's size when every repository has one (a corpus-built spec), else the checkout; an unknown size has a column
    github = _size_strata([{**r, "size_kb": 40_000} for r in repos])
    assert "GitHub's repository size" in "\n".join(github)
    assert "| all | 4 | 0 | 0 | 0 | 4 | 0 | 1 | 1 | 1 | 1 |" in github
    starred = _size_strata([{**r, "stars": 10} for r in repos])  # every star count known: no unknown column
    assert "| all | 4 | 1 | 1 | 1 | 1 | 4 | 0 | 0 | 0 |" in starred
    mixed = _size_strata([repos[0], {**repos[1], "checkout_bytes": None}])
    assert (
        "| language | all | < 300 KiB | 300-3000 KiB | 3000-30000 KiB | >= 30000 KiB | size unknown | < 50 stars |"
        in mixed[0]
    )
    assert "| Java | 2 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 1 | 1 |" in mixed
    # the table sits between the intro and the detailed list; no size at all, no table
    section = _repositories({"repos": repos})
    assert section.index(next(x for x in section if x.startswith("| language | all |"))) < section.index(
        "| repository | language | files | source files | MiB | source MiB | source share |"
    )
    # with the source sizes, a third group: the medians, the median source share and the repositories below 10 %
    shares = {"apache/kafka": 0.05, "jpadilla/pyjwt": 0.5, "golang-jwt/jwt": 0.4}
    measured = _size_strata([{**r, "source_bytes": round(r["checkout_bytes"] * shares.get(r["full_name"], 0.5))}
                             for r in repos])  # fmt: skip
    assert measured[0].endswith("| stars unknown | median MiB | median source MiB | median source share | below 10 % |")
    assert "| Java | 2 | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 1 | 1 | 31.7 | 1.6 | 0.27 | 1 |" in measured
    assert "| Go | 1 | 0 | 0 | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 5.0 | 2.0 | 0.40 | 0 |" in measured
    assert "| all | 4 | 1 | 1 | 1 | 1 | 0 | 1 | 1 | 1 | 1 | 3.8 | 1.6 | 0.45 | 1 |" in measured
    assert "`median source share`" in "\n".join(measured)
    assert _size_strata([{"full_name": "a/b", "language": "Go", "commit": "ee"}]) == []


def test_tools_section_links_each_tool_and_names_vendor_shipping_and_engine():
    from analysis.summary import _tools
    from analysis.tables import tool_rows
    from common.tools_registry import load_tools

    registry = {"cryptobomforge": {"vendor": "Santander Security Research", "url": "https://github.com/x/forge",
                                   "shipped": "CLI (Python package) over the CodeQL CLI",
                                   "approach": "CodeQL: data flow"}}  # fmt: skip
    rows = tool_rows(["cryptobomforge", "testing", "cryptobomforge"], registry)
    assert [r["tool"] for r in rows] == ["cryptobomforge", "testing"] and rows[1]["vendor"] == ""
    lines = _tools(rows)
    assert lines[0] == "### Tools"
    assert ("| [cryptobomforge](https://github.com/x/forge) | Santander Security Research | CLI (Python package) over "
            "the CodeQL CLI | CodeQL: data flow |") in lines  # fmt: skip
    assert "| testing |  |  |  |" in lines and _tools([]) == []
    shipped = tool_rows(load_tools())  # every registered tool says who ships it and how
    assert all(r["vendor"] and r["shipped"] and r["approach"] for r in shipped), [r["tool"] for r in shipped]


def test_tool_versions_section_lists_what_ran_and_flags_mixed_versions():
    from analysis.summary import _versions

    rows = [
        {"tool": "xgrep", "tool_version": "xgrep 0.101.0", "image_ref": "bf-cbom/worker-xgrep:1.0.4",
         "bfcbom_commit": "abc123"},
        {"tool": "xgrep", "tool_version": "xgrep 0.101.0", "image_ref": "bf-cbom/worker-xgrep:1.0.4",
         "bfcbom_commit": "abc123"},
        {"tool": "pqcheck", "tool_version": "pqcheck 0.1.0 (c0ccf5be)", "image_ref": "bf-cbom/worker-pqcheck:1.0.4",
         "bfcbom_commit": "abc123"},
        {"tool": "pqcheck", "tool_version": "pqcheck 0.1.0 (3e99c742)", "image_ref": "bf-cbom/worker-pqcheck:1.0.3",
         "bfcbom_commit": "abc123"},
        {"tool": "cdxgen", "tool_version": "", "image_ref": "", "bfcbom_commit": ""},  # unsupported: nothing ran
    ]  # fmt: skip
    tools = [{"tool": "xgrep", "version": "0.101.0", "version_url": "https://example.org/xgrep/0.101.0"},
             {"tool": "pqcheck", "version": "c0ccf5b", "version_url": ""}]  # fmt: skip
    lines = _versions(rows, tools)
    assert lines[0] == "### Tool versions" and "30 October 2026" in "\n".join(lines)  # in its collapsed rule
    assert ("| xgrep | [0.101.0](https://example.org/xgrep/0.101.0) | `xgrep 0.101.0` | `bf-cbom/worker-xgrep:1.0.4` "
            "| `abc123` | 2 |") in lines  # fmt: skip
    assert not any(line.startswith("| cdxgen") for line in lines)
    assert any(FAIL in line and "disagree" in line and "`pqcheck`" in line and "xgrep" not in line for line in lines)
    # one pqcheck run recorded another commit than tools.yaml names
    assert any(FAIL in line and "did not record" in line and "`pqcheck`" in line for line in lines)
    assert f"{OK} Every run recorded the `version` `common/tools.yaml` names." in _versions(rows[:2], tools)
    assert not any(OK in line or "did not record" in line for line in _versions(rows))  # no versions named
    assert _versions([]) == []


def test_a_runs_version_string_names_the_version_as_a_token_or_a_commits_start():
    from analysis.summary import ran_version

    assert ran_version("cbomkit 2.3.0 (sonar-cryptography 1.7.0)", "2.3.0")
    assert ran_version("cbomkit-action v2.3.0 (sonar-cryptography 1.7.0)", "2.3.0")
    assert ran_version("cryptobom-forge 1.1.0; codeql 2.27.3", "1.1.0")
    assert not ran_version("cdxgen 12.3.0", "2.3.0") and not ran_version("x 2.3.01", "2.3.0")
    assert not ran_version("x 2.3.0.1", "2.3.0")
    assert ran_version("cradar efa5d9de322c9120b15acc2e958dc6c1c4e609e1 opengrep 1.33.1", "efa5d9d")
    assert not ran_version("cradar 0efa5d9de322 opengrep", "efa5d9d") and not ran_version("", "efa5d9d")


def test_every_integrated_tool_names_the_version_its_dockerfile_pins():
    """`version` in common/tools.yaml is what the paper reports; it must be the version the worker's Dockerfile pins,
    with the page that shows it."""
    from common.tools_registry import load_tools

    root = Path(__file__).resolve().parents[1]
    checked = 0
    for name, entry in load_tools(root / "common" / "tools.yaml").items():
        if entry.get("status") not in ("integrated", "parked") or entry.get("cbom_by") != "tool":
            continue  # the LLM workers report their model, which every run records
        version, url = entry.get("version"), entry.get("version_url")
        assert version and str(url or "").startswith("https://"), f"{name}: version and version_url"
        dockerfile = (root / "docker" / f"Dockerfile.worker-{name}").read_text(encoding="utf-8")
        assert str(version) in dockerfile, f"{name}: {version} is not what docker/Dockerfile.worker-{name} pins"
        checked += 1
    assert checked >= 12
