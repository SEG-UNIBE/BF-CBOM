"""Detection (analysis/mutation.py) on synthetic records, the rates, and the report on a micro-java mutant."""

import copy
import csv
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from analysis import mutation as mu, summary_blocks as sb, summary_rqs as sr
from analysis.normalize.record import NormRecord
from analysis.normalize.vocab import load_vocabulary
from analysis.score import spearman
from common.experiment import MutationSpec, RepoSpec, ensure_mirror, publish_fixture, repo_dir_name, save_mutants
from mutation.mutants import ensure_mutants

FIXTURES = Path(__file__).parent / "fixtures" / "pilot"
MICRO_JAVA = Path(__file__).resolve().parents[1] / "experiments" / "corpus" / "micro" / "java"

MUTANT = {
    "id": "ins-sha-256-direct-abcdef",
    "snippet": "sha-256",
    "style": "direct",
    "file": "a/App.java",
    "call_line": 20,
    "spans": [{"kind": "snippet", "start": 18, "end": 24}],
    "shifts": [[17, 7]],
    "expected": {"unit": "SHA-256", "family": "SHA-2"},
    "also": [],
}


def _rec(unit: str, file: str | None, line: int | None, tool: str = "t", **values) -> NormRecord:
    fam = {"SHA-256": "SHA-2", "SHA-2": "SHA-2", "MD5": "MD5", "RC4": "RC4", "AES": "AES", "HMAC": "HMAC"}
    group = {"SHA-2": "SHA-2", "MD5": "MD5", "RC4": "CIPHER-other", "AES": "AES", "HMAC": "HMAC"}
    family = fam.get(unit, unit)
    vals = {"family": family, **({"algorithm": unit} if unit != family else {}), **values}
    return NormRecord(record_id=f"{tool}:{unit}:{line}", tool=tool, component_index=0, occurrence_index=0,
                      name=unit, group=group.get(family), values=vals, file=file, line=line)  # fmt: skip


ORIGINAL = [_rec("SHA-256", "a/App.java", 30), _rec("MD5", "b/B.java", 5)]


def test_a_new_record_at_the_call_line_is_detected_and_a_moved_one_is_not():
    moved = _rec("SHA-256", "a/App.java", 37)  # the original's line 30, after the 7 inserted lines
    out = mu.evaluate(MUTANT, {1: [moved, _rec("SHA-256", "a/App.java", 20), ORIGINAL[1]]}, {1: ORIGINAL})
    assert out["found_lines"] and out["found_site"] and out["found_file"] and out["found_group"]
    assert out["masked"] and out["found_repo"] is None  # the original has SHA-256 already: repo level undecided
    assert (out["extra_units"], out["lost_units"], out["extra_sites"], out["lost_sites"]) == ([], [], 0, 0)
    assert out["new_records"] == 1
    missed = mu.evaluate(MUTANT, {1: [moved, ORIGINAL[1]]}, {1: ORIGINAL})
    assert missed["found_lines"] is False and missed["found_site"] is False and missed["found_file"] is False


def test_a_record_without_identity_is_matched_by_name_so_a_moved_marker_is_not_new():
    # CipherRadar's library-import markers carry no algorithm; jjwt has 1'700 of them, none new on a mutant
    def marker(line):
        return NormRecord(record_id=f"t:lib:{line}", tool="t", component_index=0, occurrence_index=0, name="jca-import",
                          values={"asset_type": "library"}, file="a/App.java", line=line)  # fmt: skip

    original = [*ORIGINAL, marker(3)]
    moved = [_rec("SHA-256", "a/App.java", 37), ORIGINAL[1], marker(3)]  # line 3 is above the insertion: unmoved
    out = mu.evaluate(MUTANT, {1: [*moved, _rec("SHA-256", "a/App.java", 20)]}, {1: original})
    assert out["new_records"] == 1  # the injected call only; the marker is the original's
    appeared = mu.evaluate(MUTANT, {1: [*moved, marker(31)]}, {1: original})
    assert appeared["new_records"] == 1 and appeared["found_site"] is False  # a new marker counts, finds nothing


def test_lines_site_and_group_are_told_apart():
    # the record on another statement of the snippet, four lines below the one naming the algorithm (Go's NewGCM)
    on_lines = mu.evaluate(MUTANT, {1: [_rec("SHA-256", "a/App.java", 24)]}, {1: [ORIGINAL[1]]})
    assert on_lines["found_lines"] and not on_lines["found_site"] and on_lines["found_repo"]  # new to the repository
    beside = mu.evaluate(MUTANT, {1: [_rec("SHA-256", "a/App.java", 25)]}, {1: [ORIGINAL[1]]})
    assert beside["found_file"] and not beside["found_lines"]  # the inserted lines exactly, the bar's rule: no window
    imports = {**MUTANT, "spans": [{"kind": "import", "start": 3, "end": 3}, *MUTANT["spans"]]}
    at_import = mu.evaluate(imports, {1: [_rec("SHA-256", "a/App.java", 3)]}, {1: [ORIGINAL[1]]})
    assert at_import["found_file"] and not at_import["found_lines"]  # an import is not the call
    generic = mu.evaluate(MUTANT, {1: [_rec("SHA-2", "a/App.java", 24)]}, {1: [ORIGINAL[1]]})
    assert not generic["found_lines"] and generic["found_group"] and not generic["found_repo"]
    elsewhere = mu.evaluate(MUTANT, {1: [_rec("SHA-256", "c/C.java", 20)]}, {1: [ORIGINAL[1]]})
    assert elsewhere["found_repo"] and not elsewhere["found_file"]
    unlocated = mu.evaluate(MUTANT, {1: [_rec("SHA-256", None, None)]}, {1: [ORIGINAL[1]]})
    assert unlocated["found_repo"] and not unlocated["found_site"]  # a location-less tool: judged at repo level


DECOY = {
    "id": "ins-comment-direct-abcdef",
    "snippet": "comment",
    "style": "direct",
    "file": "a/App.java",
    "call_line": 20,
    "spans": [{"kind": "snippet", "start": 20, "end": 22}],
    "shifts": [[19, 3]],
    "expected": {},
    "also": [],
    "decoy": True,
}


def test_a_decoy_is_a_false_positive_only_when_a_new_crypto_record_lands_on_it():
    moved = _rec("SHA-256", "a/App.java", 33)  # the original's line 30 after the three inserted lines
    quiet = mu.evaluate(DECOY, {1: [moved]}, {1: [_rec("SHA-256", "a/App.java", 30)]})
    assert quiet["false_positive"] is False and quiet["found_site"] is None and quiet["unit"] is None
    assert quiet["found_repo"] is None and quiet["key_size"] is None and not quiet["masked"]
    hit = mu.evaluate(DECOY, {1: [_rec("MD5", "a/App.java", 21)]}, {1: []})
    assert hit["false_positive"] is True and hit["extra_units"] == []  # on the edit: precision's, not a change off it
    assert (
        mu.evaluate(DECOY, {1: [_rec("MD5", "a/App.java", 21, asset_type="library")]}, {1: []})["false_positive"]
        is False
    )
    assert mu.evaluate(DECOY, {1: [_rec("MD5", "a/App.java", 40)]}, {1: []})["false_positive"] is False  # elsewhere
    assert mu.evaluate(DECOY, {1: [_rec("MD5", "a/App.java", 23)]}, {1: []})["false_positive"] is False  # beside it
    assert mu.evaluate(MUTANT, {1: []}, {1: []})["false_positive"] is None  # an injected call is never one


def test_scores_pool_calls_and_decoys_and_the_bridge_correlates_them_with_confirmation():
    def row(repo, kind, style, tool, **v):
        return {"repo": repo, "language": "java", "tool": tool, "voter_group": tool,
                "status": "ok", "kind": kind, "style": style, **v}  # fmt: skip

    rows = []
    for tool, found, hits in (("good", (1, 1, 1, 1), (0, 0, 0, 0)), ("noisy", (1, 1, 1, 0), (1, 1, 0, 0)),
                              ("blind", (0, 0, 0, 0), (0, 0, 0, 0))):  # fmt: skip
        for i, f in enumerate(found):
            style = "direct" if i % 2 else "indirect"
            strict = bool(f) and not (tool == "good" and i == 0)  # once on the lines, not at the named line
            rows.append(row(f"r{i}", "call", style, tool, found_lines=bool(f), found_site=strict, found_group=bool(f)))
        for i, h in enumerate(hits):
            rows.append(row(f"r{i}", "decoy", "direct", tool, false_positive=bool(h)))
    scores = {(s["tool"], s["style"]): s for s in mu.score_rows(rows, samples=20)}
    good, noisy, blind = scores[("good", "all")], scores[("noisy", "all")], scores[("blind", "all")]
    assert (good["calls"], good["found_lines"], good["found_site"]) == (4, 4, 3)
    assert (good["decoys"], good["decoys_hit"]) == (4, 0)
    assert (good["recall"], good["recall_site"], good["precision"], good["f1"]) == (1.0, 0.75, 1.0, 1.0)  # the lines
    assert (noisy["recall"], noisy["precision"]) == (0.75, 0.6)
    assert noisy["f1"] == pytest.approx(2 * 0.6 * 0.75 / 1.35, abs=1e-4)
    assert blind["recall"] == 0.0 and blind["precision"] is None and blind["f1"] == 0.0
    assert scores[("good", "direct")]["decoys"] == 4  # the decoys are style-less: they count for every style
    assert not good["supported"] and good["f1_low"] is None  # 4 repositories, 4 calls: below the support rule
    without = mu.score_rows([r for r in rows if r["kind"] == "call"], samples=20)
    assert all(s["precision"] is None and s["f1"] is None for s in without)  # no decoys: recall only
    bridge = mu.bridge_rows(
        {("good", "java"): 0.9, ("noisy", "java"): 0.7, ("blind", "java"): 0.2}, list(scores.values())
    )
    summary = {r["language"]: r for r in bridge if r["tool"] == "all"}
    assert (summary["java"]["n"], summary["java"]["spearman"], summary["java"]["kendall_tau"]) == (3, 1.0, 1.0)
    assert summary["all"]["n"] == 3 and len([r for r in bridge if r["tool"] != "all"]) == 6
    assert spearman({"a": 1, "b": 2, "c": 3}, {"a": 3, "b": 2, "c": 1}) == -1.0
    table = "\n".join(sr._mutation_scores(list(scores.values())))
    assert "| java | good |" in table and "| java | noisy |" in table and "`*`" not in table
    assert spearman({"a": 1, "b": 1, "c": 3}, {"a": 1, "b": 2, "c": 3}) == pytest.approx(0.866, abs=1e-3)  # a tie
    assert spearman({"a": 1, "b": 2}, {"a": 1, "b": 2}) is None


def test_parameters_are_judged_on_the_inserted_lines():
    mutant = {**MUTANT, "expected": {"unit": "AES", "family": "AES", "key_size": 256, "mode": "GCM"}}
    out = mu.evaluate(mutant, {1: [_rec("AES", "a/App.java", 22, key_size=128, mode="GCM")]}, {1: []})
    assert out["found_lines"] and out["key_size"] is False and out["mode"] is True and out["padding"] is None
    bare = mu.evaluate(mutant, {1: [_rec("AES", "a/App.java", 22)]}, {1: []})
    assert bare["key_size"] is None  # no value reported: not judged


def test_majority_over_runs_and_other_changes():
    hit = _rec("SHA-256", "a/App.java", 20)
    runs = {1: [hit], 2: [], 3: []}
    assert mu.evaluate(MUTANT, runs, {1: []})["found_lines"] is False  # 1 of 3 runs
    runs = {1: [hit], 2: [hit], 3: [_rec("RC4", "d/D.java", 3)]}
    out = mu.evaluate(MUTANT, runs, {1: [ORIGINAL[1]], 2: [ORIGINAL[1]]})
    assert out["found_lines"] is True  # 2 of 3
    assert out["lost_units"] == ["MD5"] and out["extra_units"] == []  # RC4 in one run of three is noise
    noisy = mu.evaluate(MUTANT, {1: [hit, _rec("RC4", "d/D.java", 3)]}, {1: [ORIGINAL[1]]})
    assert noisy["extra_units"] == ["RC4"] and noisy["extra_sites"] == 1 and noisy["lost_units"] == ["MD5"]
    hmac = {**MUTANT, "expected": {"unit": "HMAC", "family": "HMAC", "digest": "SHA-256"}}
    implied = mu.evaluate(hmac, {1: [_rec("HMAC", "a/App.java", 20), _rec("SHA-256", "a/App.java", 20)]}, {1: []})
    assert implied["extra_units"] == []  # HMAC-SHA256 implies SHA-256


def test_only_what_appears_off_the_inserted_lines_is_a_change_off_the_edit():
    hit = _rec("SHA-256", "a/App.java", 20)
    on_edit = mu.evaluate(MUTANT, {1: [hit, _rec("RC4", "a/App.java", 22)]}, {1: []})
    assert on_edit["extra_units"] == [] and on_edit["extra_sites"] == 0  # RC4 sits on the injected code
    elsewhere = mu.evaluate(MUTANT, {1: [hit, _rec("RC4", "a/App.java", 22), _rec("RC4", "a/App.java", 60)]}, {1: []})
    assert elsewhere["extra_units"] == ["RC4"] and elsewhere["extra_sites"] == 1  # once off the edit, it counts
    unlocated = mu.evaluate(MUTANT, {1: [hit, _rec("RC4", None, None)]}, {1: []})
    assert unlocated["extra_units"] == ["RC4"] and unlocated["extra_sites"] == 0  # nothing places it on the edit
    callers = mu.evaluate(MUTANT, {1: [hit, _rec("SHA-256", "c/C.java", 9)]}, {1: []})
    assert callers["extra_units"] == [] and callers["extra_sites"] == 1  # the injected unit elsewhere: a site only


def test_rates_are_means_of_per_repository_rates():
    rows = [
        {"repo": "a/x", "tool": "t", "voter_group": "t", "language": "Java", "style": "direct",
         "status": "ok", "found_site": True},
        {"repo": "a/x", "tool": "t", "voter_group": "t", "language": "Java", "style": "wrapper",
         "status": "ok", "found_site": False},
        {"repo": "b/y", "tool": "t", "voter_group": "t", "language": "Java", "style": "direct",
         "status": "ok", "found_site": True},
        {"repo": "b/y", "tool": "t", "voter_group": "t", "language": "Java", "style": "direct",
         "status": "error"},
    ]  # fmt: skip
    rates = {(r["style"], r["dimension"]): r for r in mu.rate_rows(rows)}
    allr = rates[("all", "found_site")]
    assert (allr["repos"], allr["mutants"], allr["detected"]) == (2, 3, 2)
    assert allr["rate"] == 0.75 and allr["pooled"] == pytest.approx(2 / 3) and allr["supported"] is False
    assert allr["ci_low"] is None and rates[("direct", "found_site")]["rate"] == 1.0


def _shifted(cbom: dict, path: str, shifts: list) -> dict:
    out = copy.deepcopy(cbom)
    for c in out.get("components") or []:
        for occ in (c.get("evidence") or {}).get("occurrences") or []:
            if occ.get("location") == path and occ.get("line"):
                occ["line"] += sum(n for after, n in shifts if occ["line"] > after)
    return out


def test_report_judges_mutants_and_keeps_them_out_of_the_agreement_tables(tmp_path, monkeypatch):
    from misc.cli import analysis_cmd

    mirror = tmp_path / "mirror"
    repo = RepoSpec(full_name="bfcbom/micro-java", path=str(MICRO_JAVA), language="Java")
    commit = publish_fixture(repo, mirror_dir=mirror)
    ensure_mirror(repo, commit, mirror_dir=mirror)
    params = MutationSpec(per_repo=1, styles=["direct"], snippets=["sha-1"])
    manifest: dict = {}
    mid, did = ensure_mutants(repo, commit, params, manifest, mirror_dir=mirror, log=lambda m: None)
    m, md = manifest["repos"][repo.full_name]["mutants"]  # the injected call, then the injected decoy
    assert not m["decoy"] and md["decoy"] and md["expected"] == {}
    exp = tmp_path / "e4"
    exp.mkdir()
    (exp / "_experiment.yaml").write_text(
        "name: e4\ntools: [cbomkit, cbomkit-jar]\nrepos:\n  - full_name: bfcbom/micro-java\n    language: Java\n"
        "mutation: {per_repo: 1, styles: [direct], snippets: [sha-1]}\n"
    )
    save_mutants(exp, manifest)
    original = json.loads((FIXTURES / "cbomkit_micro-java.json").read_text())
    shifted = _shifted(original, m["file"], m["shifts"])
    found = copy.deepcopy(shifted)
    found["components"].append({
        "type": "cryptographic-asset", "bom-ref": "sha1-new", "name": "SHA-1",
        "evidence": {"occurrences": [{"location": m["file"], "line": m["call_line"], "offset": 30}]},
        "cryptoProperties": {"assetType": "algorithm", "algorithmProperties": {"primitive": "hash"}},
    })  # fmt: skip
    quiet = _shifted(original, md["file"], md["shifts"])  # the decoy mutant: the original's findings, moved
    fooled = copy.deepcopy(quiet)
    fooled["components"].append({
        "type": "cryptographic-asset", "bom-ref": "md5-decoy", "name": "MD5",
        "evidence": {"occurrences": [{"location": md["file"], "line": md["call_line"], "offset": 3}]},
        "cryptoProperties": {"assetType": "algorithm", "algorithmProperties": {"primitive": "hash"}},
    })  # fmt: skip
    cboms = {
        ("original", "cbomkit"): original, (mid, "cbomkit"): found, (did, "cbomkit"): quiet,
        ("original", "cbomkit-jar"): original, (mid, "cbomkit-jar"): shifted, (did, "cbomkit-jar"): fooled,
    }  # fmt: skip
    commits = {mid: m["commit"], did: md["commit"]}
    snapshot = repo_dir_name(repo.full_name, commit)
    for (variant, tool), cbom in cboms.items():
        d = exp / snapshot / variant / tool
        d.mkdir(parents=True)
        (d / "run1.json").write_text(json.dumps(cbom))
        meta = {"worker": tool, "run_index": 1, "variant": variant, "status": "ok", "base_commit": commit,
                "variant_commit": commits.get(variant, commit), "duration_sec": 1.0}  # fmt: skip
        (d / "run1.meta.json").write_text(json.dumps(meta))
    monkeypatch.setattr(analysis_cmd, "experiment_dir", lambda name: tmp_path / name)
    result = CliRunner().invoke(analysis_cmd.analysis_app, ["report", "e4"])
    assert result.exit_code == 0, result.output
    out = exp / "_ANALYSIS"

    def rows(name):
        with (out / name).open(encoding="utf-8", newline="") as fh:
            return list(csv.DictReader(fh))

    judged = {r["tool"]: r for r in rows("mutation.csv") if r["variant"] == mid}
    assert judged["cbomkit"]["found_lines"] == "true" and judged["cbomkit"]["found_repo"] == "true"
    assert judged["cbomkit-jar"]["found_lines"] == "false" and judged["cbomkit-jar"]["found_repo"] == "false"
    assert judged["cbomkit"]["extra_units"] == "" and judged["cbomkit"]["lost_sites"] == "0"
    assert judged["cbomkit"]["kind"] == "call" and judged["cbomkit"]["false_positive"] == ""
    decoy = {r["tool"]: r for r in rows("mutation.csv") if r["variant"] == did}
    assert decoy["cbomkit"]["kind"] == "decoy" and decoy["cbomkit"]["false_positive"] == "false"
    assert decoy["cbomkit-jar"]["false_positive"] == "true" and decoy["cbomkit-jar"]["found_lines"] == ""
    scores = {r["tool"]: r for r in rows("mutation-scores.csv") if r["style"] == "all"}
    cbomkit = scores["cbomkit"]
    assert (cbomkit["calls"], cbomkit["found_lines"], cbomkit["decoys"]) == ("1", "1", "1")
    assert (scores["cbomkit"]["precision"], scores["cbomkit"]["f1"]) == ("1.0", "1.0")
    assert (scores["cbomkit-jar"]["decoys_hit"], scores["cbomkit-jar"]["precision"], scores["cbomkit-jar"]["f1"]) == (
        "1",
        "0.0",
        "0.0",
    )
    bridge = {(r["language"], r["tool"]): r for r in rows("bridge-run1.csv")}
    assert ("Java", "cbomkit") in bridge and bridge[("Java", "all")]["n"] == "2"  # two cells: no coefficient
    assert {r["variant"] for r in rows("records-run1.csv")} == {"original"}  # the agreement tables: originals only
    assert {r["variant"] for r in rows("items-run1.csv")} == {"original"}
    assert [(r["variant"], r["kind"]) for r in rows("mutants.csv")] == [(mid, "call"), (did, "decoy")]
    assert len({r["variant"] for r in rows("runs.csv")}) == 3  # runs.csv lists every stored run
    assert (exp / snapshot / mid / "cbomkit" / "run1.norm.json").exists()  # mutants are normalized too
    summary = (out / "_SUMMARY.md").read_text()
    assert sb.style_issues(summary) == []  # the Detection sections keep the layout too
    assert "\n## Detection\n" in summary and "RQ4" not in summary  # a section of its own, no numbered question
    assert summary.index("\n## RQ3 Agreement\n") < summary.index("\n## Detection\n") < summary.index("\n## Files\n")
    assert "```diff" in summary and f"`{mid}`" in summary
    assert "### Recall, precision and F1 on the injected items" in summary and "the bridge to RQ3" in summary
    assert "### Changes off the edit" in summary
    tex = {p.name for p in (out / "latex").iterdir()}
    assert {"tab_detection_scores.tex", "tab_detection_styles.tex", "tab_detection_offedit.tex"} <= tex
    detection = (out / "latex" / "tab_detection_scores.tex").read_text()
    assert "& Java " in detection and r"\begin{tabular*}{\linewidth}" in detection


def test_not_judged_counts_the_injected_calls_by_status():
    mutant = {"repo": "o/a", "language": "java", "kind": "call", "style": "direct", "variant": "m-1", "file": "A.java",
              "snippet": "sha-256", "call_line": 3, "host": "run", "patch": ""}  # fmt: skip
    statuses = (("a", "ok"), ("b", "unsupported"), ("c", "unsupported"), ("d", "original error"))
    rows = [{"tool": t, "language": "java", "kind": "call", "style": "direct", "status": st, "repo": "o/a",
             "variant": "m-1", "snippet": "sha-256"} for t, st in statuses]  # fmt: skip
    text = "\n".join(sr._mutation([mutant], rows, []))
    assert f"{sb.CAVEAT} Not judged: 3 injected call × tool, by the status of the run on the mutant" in text
    assert "2 unsupported (a language the tool does not support), 1 original error." in text


def test_changes_off_the_edit_are_counted_apart_from_detection_and_read_against_the_baseline():
    """Detection's side finding: mutants with any new unit or located site outside the inserted lines, their share and
    the medians, never folded into recall or F1; the noise floor joins from a stability table (`--baseline`)."""

    def row(repo, kind, tool, extra_units, extra_sites, **v):
        return {"repo": repo, "language": "java", "tool": tool, "voter_group": tool,
                "status": "ok", "kind": kind, "style": "direct", "extra_units": extra_units,
                "extra_sites": extra_sites, **v}  # fmt: skip

    rows = [
        row("r1", "call", "t", [], 0, found_lines=True, found_site=True, found_group=True),
        row("r2", "call", "t", ["RC4"], 2, found_lines=True, found_site=True, found_group=True),
        row("r1", "decoy", "t", [], 1, false_positive=False),
        row("r2", "decoy", "t", [], 0, false_positive=False),
        row("r1", "call", "quiet", [], 0, found_lines=False, found_site=False, found_group=False),
        {
            **row("r2", "call", "quiet", [], 0, found_lines=True, found_site=True, found_group=True),
            "status": "original error",
        },
    ]
    baseline = {"t": {"flux": 0.1, "changed": 0.25}}
    scores = {(s["tool"], s["style"]): s for s in mu.score_rows(rows, samples=0, baseline=baseline)}
    t, quiet = scores[("t", "all")], scores[("quiet", "all")]
    assert (t["offedit_mutants"], t["offedit_share"]) == (2, 0.5)  # 4 judged mutants, calls and decoys together
    assert (t["extra_units_median"], t["extra_sites_median"]) == (0.5, 1.5)  # over the 2 mutants with changes
    assert (t["baseline_flux"], t["baseline_changed"]) == (0.1, 0.25)
    assert (t["recall"], t["precision"], t["f1"]) == (1.0, 1.0, 1.0)  # the off-edit changes do not touch them
    assert (quiet["offedit_mutants"], quiet["offedit_share"], quiet["baseline_flux"]) == (0, 0.0, None)
    assert scores[("t", "direct")]["offedit_mutants"] == 2  # style-less, like the decoys
    text = "\n".join(sr._offedit(list(scores.values())))
    assert "### Changes off the edit" in text and "| java | t | 4 | 2 | 0.50 | 0.5 | 1.5 | 0.25 (0.10) |" in text
    assert "| java | quiet | 1 | 0 | 0.00 |  |  |  |" in text
    # read back from mutation.csv, the lists are text as the CSV writes them
    from analysis.tables import _cell

    csv_rows = [{**r, "extra_units": _cell(r["extra_units"]), "extra_sites": _cell(r["extra_sites"])} for r in rows]
    again = {(s["tool"], s["style"]): s for s in mu.score_rows(csv_rows, samples=0)}
    assert again[("t", "all")]["offedit_mutants"] == 2


def test_no_resamples_means_no_interval_not_a_crash():
    """`--samples 0` ("none"): a supported cell gets no interval instead of an IndexError or a [0, 0] interval."""
    rows = [
        {"repo": f"r{i}", "language": "Java", "tool": "t", "voter_group": "t", "status": "ok", "style": "direct",
         "kind": "call", "found_lines": True, "found_site": True, "found_group": True}
        for i in range(3)
        for _ in range(4)
    ]  # fmt: skip
    (rate,) = [r for r in mu.rate_rows(rows, samples=0) if r["style"] == "all" and r["dimension"] == "found_lines"]
    assert rate["supported"] and (rate["ci_low"], rate["ci_high"]) == (None, None)
    (score,) = [s for s in mu.score_rows(rows, samples=0) if s["style"] == "all"]
    assert score["supported"] and (score["recall_low"], score["recall_high"]) == (None, None)


def test_the_summary_says_whether_every_snippet_is_injected_about_equally_often():
    """A snippet goes only where its library is declared, so few declaring repositories give few of its calls and a
    pooled recall weighs the other snippets more. The summary says so under the detection table."""

    def calls(language, counts):
        return [{"language": language, "snippet": s, "kind": "call"} for s, n in counts.items() for _ in range(n)]

    even = calls("Java", {"rsa-2048-keygen": 30, "sha-256": 30}) + calls("Go", {"rsa-2048-keygen": 28, "sha-256": 32})
    said = f"{sb.OK} Every snippet is injected about equally often: calls per snippet Java 30, Go 28 to 32."
    assert sr._snippet_balance(even) == [said, ""]
    uneven = even + calls("Python", {"aes-128-gcm": 4, "rsa-2048-keygen": 4, "sha-256": 61, "sha-1": 62})
    first, *more, blank = sr._snippet_balance(uneven)
    assert first == (f"{sb.CAVEAT} The snippets are not injected equally often: calls per snippet in Python from 4 "
                     "(`aes-128-gcm`) to 62 (`sha-1`).")  # fmt: skip
    assert len(more) == 2 and blank == "" and "Java" not in first
    half = calls("Python", {"md5": 10, "sha-1": 20})  # exactly the share of SNIPPET_BALANCE still counts as even
    assert sr._snippet_balance(half)[0].startswith(sb.OK) and sr.SNIPPET_BALANCE == 0.5
    assert sr._snippet_balance(calls("Python", {"md5": 9, "sha-1": 20}))[0].startswith(sb.CAVEAT)
    assert sr._snippet_balance([]) == []
    mutant = {"repo": "o/r", "language": "Java", "variant": "ins-x", "snippet": "sha-256", "style": "direct",
              "kind": "call", "file": "A.java", "call_line": 3, "host": "f", "patch": ""}  # fmt: skip
    text = "\n".join(sr._mutation([mutant, {**mutant, "kind": "decoy", "snippet": "comment"}], [], []))
    assert f"{sb.OK} Every snippet is injected about equally often: calls per snippet Java 1." in text  # decoys apart


def _judged(found: dict[str, list[int]], hits: dict[str, list[int]] | None = None, tool: str = "t") -> list[dict]:
    """Judged rows of one tool: per repository the injected calls (1 = found on the lines) and decoys (1 = hit)."""
    base = {"language": "java", "tool": tool, "voter_group": tool, "status": "ok", "style": "direct"}
    rows = []
    for repo, fs in found.items():
        for f in fs:
            on = {dim: bool(f) for dim in mu.DETECTIONS}
            rows.append({**base, "repo": repo, "kind": "call", **on})
    rows += [{**base, "repo": repo, "kind": "decoy", "false_positive": bool(h)}
             for repo, hs in (hits or {}).items() for h in hs]  # fmt: skip
    return rows


def test_the_intervals_of_detection_resample_repositories_and_need_the_support_rule():
    """The interval of a recall or an F1 is a bootstrap over repositories: a whole repository is drawn or not, never
    a single call. With the same number found in every repository the interval has width 0, which is what the
    paper's table shows for the tools that find the same snippets everywhere."""
    all_or_nothing = {"a": [1] * 5, "b": [1] * 5, "c": [0] * 5, "d": [0] * 5}
    (score,) = [s for s in mu.score_rows(_judged(all_or_nothing), samples=200) if s["style"] == "all"]
    assert score["supported"] and (score["repos"], score["calls"], score["recall"]) == (4, 20, 0.5)
    # four repositories of five calls, each all found or none: a resample's recall is a multiple of 1/4
    assert {score["recall_low"], score["recall_high"]} <= {0.0, 0.25, 0.5, 0.75, 1.0}
    assert score["recall_low"] < 0.5 < score["recall_high"]
    assert score["precision"] is None and score["f1"] is None and score["f1_low"] is None  # no decoys, no F1

    same = {r: [1, 1, 1, 0, 0] for r in "abcd"}  # three of five in every repository
    (score,) = [s for s in mu.score_rows(_judged(same), samples=200) if s["style"] == "all"]
    assert score["recall"] == score["recall_low"] == score["recall_high"] == 0.6

    hits = {"a": [0] * 5, "b": [0] * 5, "c": [1] * 5, "d": [0] * 5}
    rows = _judged(all_or_nothing, hits)
    (score,) = [s for s in mu.score_rows(rows, samples=200) if s["style"] == "all"]
    assert score["precision"] == pytest.approx(10 / 15) and score["f1"] == pytest.approx(
        2 * (2 / 3) * 0.5 / (2 / 3 + 0.5)
    )
    assert 0.0 <= score["f1_low"] <= score["f1"] <= score["f1_high"] <= 1.0 and score["f1_low"] < score["f1_high"]
    assert mu.score_rows(rows, samples=200) == mu.score_rows(rows, samples=200)  # the seed is fixed
    other = [s for s in mu.score_rows(rows, samples=200, seed=1) if s["style"] == "all"][0]
    assert (other["recall"], other["f1"]) == (score["recall"], score["f1"])  # the seed moves the interval alone
    (plain,) = [s for s in mu.score_rows(rows, samples=0) if s["style"] == "all"]
    assert plain["recall"] == 0.5 and plain["recall_low"] is None and plain["f1_low"] is None  # --samples 0

    # the support rule (score.py): at least 3 repositories and 10 calls, else no interval
    for found in ({"a": [1] * 10, "b": [0] * 10}, {"a": [1, 1, 1], "b": [1, 0, 0], "c": [0, 0, 0]}):
        (score,) = [s for s in mu.score_rows(_judged(found), samples=200) if s["style"] == "all"]
        assert not score["supported"] and score["recall_low"] is None and score["recall_high"] is None


def test_a_detection_rate_is_the_mean_over_repositories_and_its_interval_resamples_them():
    uneven = {"a": [1] * 10, "b": [0], "c": [0]}  # one large repository where everything is found
    rates = {(r["style"], r["dimension"]): r for r in mu.rate_rows(_judged(uneven), samples=200)}
    rate = rates[("all", "found_lines")]
    assert rate["supported"] and (rate["repos"], rate["mutants"], rate["detected"]) == (3, 12, 10)
    assert rate["rate"] == pytest.approx(1 / 3) and rate["pooled"] == pytest.approx(10 / 12)
    thirds = [pytest.approx(k / 3) for k in range(4)]  # a resample of three repositories with rates 1, 0 and 0
    assert rate["ci_low"] in thirds and rate["ci_high"] in thirds and rate["ci_low"] < rate["ci_high"]
    assert rate["ci_low"] <= rate["rate"] <= rate["ci_high"]
    assert mu.rate_rows(_judged(uneven), samples=0)[0]["ci_low"] is None
    few = mu.rate_rows(_judged({"a": [1] * 6, "b": [0] * 6}), samples=200)
    assert not few[0]["supported"] and few[0]["ci_low"] is None


def test_over_repeated_runs_a_tie_is_no_majority():
    """With repeated runs a mutant counts as detected when most runs detect it: more than half, so a tie does not."""
    assert mu._vote([True, True, False]) is True and mu._vote([True, False, False]) is False
    assert mu._vote([True, False]) is False and mu._vote([True, False, True, False]) is False
    assert mu._vote([True, None]) is True and mu._vote([None, False]) is False  # a run that did not judge has no vote
    assert mu._vote([None, None]) is None and mu._vote([]) is None
    assert mu._majority([{"a", "b"}, {"a"}, {"c"}]) == {"a"}
    assert mu._majority([{"a"}, {"b"}]) == set() and mu._majority([{"a"}, {"a", "b"}]) == {"a"}
    assert mu._majority([{"a", "b"}, {"a"}, {"b"}, set()]) == set()  # two of four


def test_a_record_has_a_place_only_with_file_and_line_and_keeps_its_name_without_a_unit():
    vocab = load_vocabulary()
    assert mu._place(_rec("AES", "a/A.java", 7), vocab) == ("AES", "a/A.java", 7)
    assert mu._place(_rec("AES", "a/A.java", None), vocab) is None and mu._place(_rec("AES", None, 7), vocab) is None
    marker = NormRecord(record_id="t:m", tool="t", component_index=0, occurrence_index=0, name="javax.crypto",
                        group=None, values={}, file="a/A.java", line=3)  # fmt: skip
    assert mu._place(marker, vocab) == ("name:javax.crypto", "a/A.java", 3)  # no unit: the raw name stands in
    # the original's records of the edited file move with the inserted lines, those of other files stay
    shifts = [(5, 4)]  # four lines inserted after line 5
    assert mu._place(_rec("AES", "a/A.java", 7), vocab, shifts, "a/A.java") == ("AES", "a/A.java", 11)
    assert mu._place(_rec("AES", "a/A.java", 5), vocab, shifts, "a/A.java") == ("AES", "a/A.java", 5)
    assert mu._place(_rec("AES", "b/B.java", 7), vocab, shifts, "a/A.java") == ("AES", "b/B.java", 7)


def test_the_units_a_mutant_may_add_are_the_expected_one_its_also_and_what_they_imply():
    vocab = load_vocabulary()
    rsa = {"expected": {"unit": "RSA", "family": "RSA"}, "also": ["CSPRNG"]}
    assert mu._allowed_units(rsa, vocab) >= {"RSA", "CSPRNG"}
    assert "CSPRNG" not in mu._allowed_units({"expected": {"unit": "RSA", "family": "RSA"}}, vocab)
    assert "AES" not in mu._allowed_units(rsa, vocab)


def _scan_row(repo, variant, snippet, style, tool, found, *, language="Python", kind="call", **more):
    return {"repo": repo, "variant": variant, "snippet": snippet, "style": style, "tool": tool, "language": language,
            "kind": kind, "status": "ok", "found_lines": found, **more}  # fmt: skip


def test_calls_found_per_snippet_with_blind_hosts_shared_misses_and_styles():
    """The table per snippet, the repositories in which a tool finds nothing, the calls no tool of the language
    finds, and the snippets a tool finds in some styles only."""
    mutants = [{"language": "Python", "snippet": s, "catalog_version": "none"} for s in ("md5", "md5", "sha-1")]
    rows = [
        _scan_row("o/a", "m1", "md5", "direct", "t1", True),
        _scan_row("o/b", "m2", "md5", "indirect", "t1", False),
        _scan_row("o/a", "m3", "sha-1", "direct", "t1", True),
        _scan_row("o/a", "m1", "md5", "direct", "t2", True),
        _scan_row("o/b", "m2", "md5", "indirect", "t2", False),
        {**_scan_row("o/a", "m3", "sha-1", "direct", "t2", False), "status": "error"},  # not judged
    ]
    text = "\n".join(sr._snippets(mutants, rows, ["direct", "indirect"]))
    assert "| language | snippet | library | calls | t1 | t2 |" in text
    assert "| Python | md5 |  | 2 | 1 | 1 |" in text  # no catalog of that version: no library named
    assert "| Python | sha-1 |  | 1 | 1 | – |" in text  # t2 has no judged call of the snippet
    assert f"{sb.CAVEAT} Repositories in which a tool finds none of its injected calls: `t1` in Python 1 of 2, " in text
    assert f"{sb.CAVEAT} 1 of the 3 injected calls are found by no tool of their language: Python `md5` indirect 1 "\
           "of 1." in text  # fmt: skip
    assert "Snippets a tool finds in some styles only (2)" in text and "| Python | t1 | md5 | 1/1 | 0/1 |" in text
    found = [{**r, "found_lines": True} for r in rows]
    assert f"{sb.OK} Every tool finds an injected call in every repository." in "\n".join(
        sr._snippets(mutants, found, ["direct", "indirect"])
    )
    assert sr._snippets(mutants, [], ["direct"]) == []


def test_the_library_of_a_snippet_is_read_from_the_catalog_of_the_mutants_version():
    from mutation.catalog import load_catalog

    version = load_catalog("python").version
    calls = [{"language": "Python", "snippet": "md5", "catalog_version": version}]
    libraries = sr._snippet_libraries(calls)
    assert libraries[("Python", "md5")] == "standard library" and libraries[("Python", "aes-256-gcm")] == "cryptography"
    assert sr._snippet_libraries([{**calls[0], "catalog_version": "1999-01-01.1"}]) == {}
    go = sr._snippet_libraries([{"language": "Go", "snippet": "md5", "catalog_version": load_catalog("go").version}])
    assert go[("Go", "pbkdf2-hmac-sha256")] == "standard library, golang.org/x/crypto"  # Go 1.24 has it itself


def test_decoys_hit_are_listed_by_kind_for_the_tools_with_a_hit():
    rows = [
        _scan_row("o/a", "d1", "comment", "direct", "loud", None, kind="decoy", false_positive=True),
        _scan_row("o/a", "d2", "comment", "direct", "loud", None, kind="decoy", false_positive=False),
        _scan_row("o/a", "d3", "url", "direct", "loud", None, kind="decoy", false_positive=False),
        _scan_row("o/a", "d1", "comment", "direct", "quiet", None, kind="decoy", false_positive=False),
    ]
    text = "\n".join(sr._decoys_hit(rows))
    assert "| language | tool | decoys | hit | comment |" in text and "| Python | loud | 3 | 1 | 1/2 |" in text
    assert "quiet" not in text
    assert sr._decoys_hit([r for r in rows if r["tool"] == "quiet"]) == []
