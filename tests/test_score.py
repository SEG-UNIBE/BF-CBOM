"""Scoring without ground truth (analysis/score.py) and run-to-run stability (analysis/stability.py)."""

import pytest

from analysis import score as sc
from analysis.matchers import ExactMatcher
from analysis.normalize import NormRecord
from analysis.stability import stability_rows

FAMILIES = {"AES": ("AES", "AES"), "RSA": ("RSA", "RSA"), "SHA-256": ("SHA-2", "SHA-256"), "MD5": ("MD5", "MD5")}


def _rec(i, tool, name, *, file=None, line=None, **values):
    """A normalized record as the normalizer builds it: a known name has its family (so the L4 identity exists),
    parameter values come from the parsed name (admitted from L3 on)."""
    vals = {"asset_type": "algorithm", **values}
    if name in FAMILIES and "family" not in vals:
        vals["family"], vals["algorithm"] = FAMILIES[name]
    via, src = ({k: "parse" for k in values}, {k: "name" for k in values})
    return NormRecord(f"{tool}:{i}:0", tool, i, 0, name=name, values=vals, via=via, src=src, file=file, line=line)


VOTERS = {"a": "ga", "b": "gb", "c": "gc", "a2": "ga"}
LOW = {"min_repos": 1, "min_items": 1}  # two tiny snapshots: rank everything


def _observations(tailored=None):
    """Two snapshots. s1: AES by a, b, c (a and b at the same site), RSA by a alone, SHA-256 by b and c; a2 (same
    voter group as a) reports AES. s2: AES by a and b with different key sizes; MD5 by c alone."""
    snaps = {
        "s1": [
            _rec(0, "a", "AES", file="x.py", line=10, key_size=256),
            _rec(1, "b", "AES", file="x.py", line=11, key_size=256),
            _rec(2, "c", "AES", file="y.py", line=5, key_size=128),
            _rec(3, "a", "RSA", file="x.py", line=20),
            _rec(4, "b", "SHA-256"),
            _rec(5, "c", "SHA-256"),
            _rec(6, "a2", "AES"),
        ],
        "s2": [
            _rec(0, "a", "AES", key_size=256),
            _rec(1, "b", "AES", key_size=128),
            _rec(2, "c", "MD5"),
        ],
    }
    matcher = ExactMatcher(level="L3", voter_of=VOTERS)
    groups = {s: matcher.match(recs) for s, recs in snaps.items()}
    ran = {"s1": {"a", "b", "c", "a2"}, "s2": {"a", "b", "c"}}
    return sc.observe(
        groups, level="L3", voter_of=VOTERS, tools_ran=ran, tailored=tailored, repo_of={"s1": "o/s1", "s2": "o/s2"}
    )


def test_confirmation_exclusivity_and_ranking():
    obs = _observations()
    algo = sc.confirmation(obs, "algorithm")
    assert algo["a"] == (3, 2, 1)  # AES x2 confirmed, RSA exclusive
    assert algo["b"] == (3, 3, 0) and algo["c"] == (3, 2, 1)  # c: AES and SHA-256 confirmed, MD5 alone
    assert algo["a2"] == (1, 1, 0)  # confirmed by b and c, not by a (same voter group)
    rates = sc.repo_rates(obs, "algorithm")
    assert rates["a"] == [0.5, 1.0] and rates["a2"] == [1.0] and sc.macro(rates["a"]) == 0.75
    assert sc.ranking(rates, algo, **LOW)[:2] == ["a2", "b"]  # 100 % each, a2 first by name
    assert sc.ranking(rates, algo) == []  # two snapshots: nobody has the support for a rank (3 repos, 10 items)
    key = sc.confirmation(obs, "key_size")
    assert key["a"] == (2, 1, 0) and key["c"] == (1, 0, 0)  # c's 128 in s1 disagrees but is not exclusive
    loc = sc.confirmation(obs, "location")
    assert loc["a"] == (2, 1, 1) and loc["c"] == (1, 0, 0)  # a+b share x.py:10-11; c's y.py site is alone
    assert loc["b"][1] == 1 and sc.confirmation(obs, "mode") == {t: (0, 0, 0) for t in obs.tools}


def test_generic_reports_confirm_through_attachment_once_per_unit():
    """SHA-2 (generic) next to SHA-256 and SHA-512: each specific item is confirmed once, the generic one too, and no
    item is counted twice although the generic record sits in three clusters."""
    recs = [_rec(0, "a", "SHA-256"), _rec(1, "b", "SHA-512", family="SHA-2", algorithm="SHA-512"),
            _rec(2, "c", "SHA-2", family="SHA-2", algorithm="SHA-2")]  # fmt: skip
    groups = {"s": ExactMatcher(level="L4", voter_of={}).match(recs)}
    obs = sc.observe(groups, level="L4", voter_of={}, tools_ran={"s": {"a", "b", "c"}})
    assert sc.confirmation(obs, "algorithm") == {"a": (1, 1, 0), "b": (1, 1, 0), "c": (1, 1, 0)}


def test_tailored_pairs_neither_count_nor_confirm():
    obs = _observations(tailored={"c": frozenset({"o/s1"})})
    algo = sc.confirmation(obs, "algorithm")
    assert algo["c"] == (1, 0, 1)  # only s2 (MD5, alone) counts for c
    assert algo["b"] == (3, 2, 1)  # SHA-256 in s1 lost its confirmer


def test_kendall_tau_and_leave_one_out():
    assert sc.kendall_tau(["a", "b", "c"], ["a", "b", "c"]) == 1.0
    assert sc.kendall_tau(["a", "b", "c"], ["c", "b", "a"]) == -1.0
    assert sc.kendall_tau(["a", "b", "c", "d"], ["a", "c", "b", "d"]) == pytest.approx(2 / 3)
    assert sc.kendall_tau(["a"], ["a"]) is None
    rows = {r["left_out"]: r for r in sc.leave_one_out(_observations(), "algorithm", **LOW)}
    assert set(rows) == {"ga", "gb", "gc"} and all("a" not in r["ranking"] for r in [rows["ga"]])
    assert all(-1.0 <= r["kendall_tau"] <= 1.0 for r in rows.values())
    # next to the order, the largest change of a remaining tool's rate, with the tool, and none where no rate moves
    assert sc.largest_rate_change({"a": [1.0, 0.5], "b": [0.5], "c": []}, {"a": [0.5, 0.5], "b": [0.75]}) == (
        -0.25,
        "a",
    )
    assert sc.largest_rate_change({"a": [1.0]}, {"a": [1.0]}) == (0.0, None)
    assert sc.largest_rate_change({"a": []}, {"a": [1.0]}) == (None, None)
    assert all({"rate_change", "rate_change_tool"} <= set(r) for r in rows.values())
    # leaving a voter out copies one dimension only, and that copy is what the full one holds for it
    obs = _observations()
    whole, part = obs.without("ga"), obs.without("ga", "key_size")
    assert {dim for _, dim in part.sets} == {"key_size"} < {dim for _, dim in whole.sets}
    assert part.tools == whole.tools == {"b", "c"} and part.ran == whole.ran
    for dim in sc.DIMS:
        one = obs.without("ga", dim)
        assert sc.repo_rates(one, dim) == sc.repo_rates(whole, dim), dim
        assert sc.confirmation(one, dim) == sc.confirmation(whole, dim), dim


def test_bootstrap_ci_brackets_the_point_estimate():
    obs = _observations()
    cis = sc.bootstrap_ci(obs, "algorithm", samples=50)
    point = sc.macro(sc.repo_rates(obs, "algorithm")["a"])
    assert cis["a"][0] <= round(point, 3) <= cis["a"][1] and cis["b"] == (1.0, 1.0)


def test_dawid_skene_recovers_a_reliable_and_an_unreliable_voter():
    """Three voters over 40 items of which 20 are real: `good` reports the real ones and nothing else, `ok` misses a
    few and adds a few, `noisy` reports half of everything at random. EM should rank good > ok > noisy on
    sensitivity+specificity and give the real items higher posteriors."""
    import random

    rng = random.Random(1)
    real = [f"alg{i}" for i in range(20)]  # lists, not sets: set order changes with the hash seed per process
    fake = [f"alg{i}" for i in range(20, 40)]
    reports = {
        "good": set(real),
        "ok": set(real[:16]) | set(fake[:3]),
        "noisy": {k for k in real + fake if rng.random() < 0.5},
    }
    voter_of = {t: t for t in reports}
    obs = sc.Observations(level="L3", voter_of=voter_of)
    obs.snapshots, obs.tools, obs.ran = {"s"}, set(reports), {"s": set(reports)}
    for key in real + fake:  # one cluster per algorithm, holding the voters that report it
        obs.sets[("s", "algorithm")].append({t: {key} for t, keys in reports.items() if key in keys})
    ds = sc.dawid_skene(obs)
    quality = {v: ds["sensitivity"][v] + ds["specificity"][v] for v in reports}
    assert quality["good"] > quality["ok"] > quality["noisy"]
    post_real = sum(ds["posterior"][("s", k)] for k in real) / 20
    post_fake = sum(ds["posterior"].get(("s", k), 0.0) for k in fake) / 20
    assert post_real > 0.9 and post_fake < 0.3 and 0 < ds["iterations"] <= 50


def test_majority_coverage_is_the_share_of_the_majority_items_a_tool_reports():
    voter_of = {"a": "a", "b": "b", "c": "c"}
    obs = sc.Observations(level="L4", voter_of=voter_of)
    obs.snapshots, obs.tools, obs.ran = {"s", "t"}, {"a", "b", "c"}, {"s": {"a", "b", "c"}, "t": {"a", "b"}}
    obs.sets[("s", "algorithm")] = [{"a": {"AES"}, "b": {"AES"}}, {"a": {"RSA"}}, {"b": {"MD5"}, "c": {"MD5"}}]
    obs.sets[("t", "algorithm")] = [{"a": {"AES"}}]  # a majority of the two voters that ran: AES has one of two
    cov = sc.majority_coverage(obs, "algorithm")
    assert cov["a"] == [(1, 2), (1, 1)] and cov["b"] == [(2, 2), (0, 1)] and cov["c"] == [(1, 2)]  # c ran in s only
    assert sc.majority_coverage(obs, "location") == {"a": [], "b": [], "c": []}
    rows, _ = sc.score_rows(obs, samples=0)
    a = next(r for r in rows if r["dimension"] == "algorithm" and r["tool"] == "a")
    assert (a["majority_items"], a["majority_covered"], a["coverage"]) == (3, 2, 0.75)  # mean of 1/2 and 1/1


def test_score_rows_cover_every_dimension_with_items():
    rows, loo = sc.score_rows(_observations(), samples=20)
    dims = {r["dimension"] for r in rows}
    assert dims == {"algorithm", "key_size", "location"} and {r["dimension"] for r in loo} == dims
    a = next(r for r in rows if r["tool"] == "a" and r["dimension"] == "algorithm")
    got = (a["repos"], a["items"], a["rate"], a["rate_pooled"], a["exclusivity"], a["exclusivity_pooled"])
    assert got == pytest.approx((2, 3, 0.75, 2 / 3, 0.25, 1 / 3))  # per repository 1/2 and 0/1 exclusive: mean 0.25
    assert a["rank"] is None and a["ci_low"] is None  # two repositories: below the support for a rank and a CI
    assert a["ds_support"] is not None and a["ds_sensitivity"] is not None
    assert all(r["ds_support"] is None for r in rows if r["dimension"] != "algorithm")
    ranked, _ = sc.score_rows(_observations(), samples=20, **LOW)
    a = next(r for r in ranked if r["tool"] == "a" and r["dimension"] == "algorithm")
    assert a["rank"] >= 1 and a["ci_low"] is not None


def test_consensus_restriction_drops_items_outside_the_set():
    obs = _observations()
    obs.restrict("s1", "a", {"AES"})  # RSA was not in a's consensus over repeated runs
    assert sc.confirmation(obs, "algorithm")["a"] == (2, 2, 0)


def test_stability_jaccard_and_consensus():
    runs = {
        ("s", "original", "t"): {
            1: [_rec(0, "t", "AES", family="AES"), _rec(1, "t", "RSA", family="RSA")],
            2: [
                _rec(0, "t", "AES", family="AES"),
                _rec(1, "t", "RSA", family="RSA"),
                _rec(2, "t", "MD5", family="MD5"),
            ],
            3: [_rec(0, "t", "AES", family="AES")],
        },
        ("s", "original", "once"): {1: [_rec(0, "once", "AES", family="AES")]},
    }
    rows, consensus = stability_rows(runs, level="L3")
    (row,) = rows
    assert row["tool"] == "t" and row["runs"] == 3 and row["records_mean"] == 2.0
    assert row["jaccard_min"] == pytest.approx(1 / 3)
    assert row["consensus"] == ["AES", "RSA"] and row["unstable"] == ["MD5"]
    assert consensus == {("s", "original", "t"): {"AES", "RSA"}}  # a single run has no consensus row; L4 identities


def test_grouping_rows_rank_again_with_every_tool_its_own_voter():
    # a and a2 share a voter group: a2's RSA is confirmed only once they count apart
    recs = [_rec(0, "a", "RSA"), _rec(1, "a2", "RSA"), _rec(2, "b", "AES"), _rec(3, "c", "AES")]
    ran = {"s1": {"a", "a2", "b", "c"}}

    def obs(voters):
        groups = {"s1": ExactMatcher(level="L3", voter_of=voters).match(recs)}
        return sc.observe(groups, level="L3", voter_of=voters, tools_ran=ran, repo_of={"s1": "o/s1"})

    declared, per_tool = obs(VOTERS), obs({t: t for t in VOTERS})
    assert sc.confirmation(declared, "algorithm")["a2"] == (1, 0, 1)
    assert sc.confirmation(per_tool, "algorithm")["a2"] == (1, 1, 0)
    rows = {r["grouping"]: r for r in sc.grouping_rows({"declared": declared, "per-tool": per_tool}, **LOW)}
    assert (rows["declared"]["voter_groups"], rows["per-tool"]["voter_groups"]) == (3, 4)
    assert rows["declared"]["kendall_tau"] == 1.0 and rows["per-tool"]["ranking"][:2] == ["a", "a2"]


def test_a_grouping_is_another_one_only_where_it_groups_the_tools_that_ran_differently():
    """grouping-run<i>.csv holds the declared grouping and each sensitivity grouping that differs from it for the
    experiment's tools (`same_grouping`), whatever the groups are called: the paper's ten tools are each their own
    group, so only the shared pattern engine family changes who confirms whom."""
    from common.tools_registry import voter_groups

    declared = voter_groups()
    others = {
        "per-tool": {t: t for t in declared},
        "llm-merged": voter_groups(merge_llm=True),
        "engine-merged": voter_groups(engine_family=True),
    }

    def kept(tools: list[str]) -> list[str]:
        return [name for name, voters in others.items() if not sc.same_grouping(voters, declared, tools)]

    eligible = ["cbomkit", "cdxgen", "cipherradar", "cryptobomforge", "cryptoscan", "pqcheck", "qdarpan", "scanoss",
                "securin-xbom", "xgrep"]  # fmt: skip
    assert kept(eligible) == ["engine-merged"]
    assert kept([*eligible, "cbomkit-jar"]) == ["per-tool", "engine-merged"]  # CBOMkit twice, as in the bar exam
    assert kept(["cbomkit", "cipherradar"]) == []  # one tool of the engine family: its group under another name
    assert kept(["cbomkit", "deepseek", "claude"]) == ["llm-merged"] and kept(["cbomkit", "claude"]) == []
    assert sc.same_grouping({"a": "x", "b": "x"}, {"a": "y", "b": "y", "c": "y"}, ["a", "b", "outside"])
    assert not sc.same_grouping({"a": "x", "b": "x"}, {"a": "a"}, ["a", "b"])


def test_flux_counts_the_items_not_in_every_run_and_the_baseline_summarizes_it_per_tool():
    """Detection's noise floor: `flux` per (tool, snapshot) is the share of items that come and go between repeated runs
    of unchanged code; `baseline_flux` gives each tool's mean flux and the share of its snapshots whose runs differ."""
    from analysis.stability import baseline_flux

    runs = {
        ("s1", "original", "t"): {
            1: [_rec(0, "t", "AES", family="AES"), _rec(1, "t", "RSA", family="RSA")],
            2: [_rec(0, "t", "AES", family="AES"), _rec(1, "t", "RSA", family="RSA")],
            3: [_rec(0, "t", "AES", family="AES")],
        },
        ("s2", "original", "t"): {1: [_rec(0, "t", "AES", family="AES")], 2: [_rec(0, "t", "AES", family="AES")]},
        ("s1", "original", "steady"): {
            1: [_rec(0, "steady", "AES", family="AES")],
            2: [_rec(0, "steady", "AES", family="AES")],
        },
    }
    rows, _ = stability_rows(runs, level="L4")
    flux = {(r["tool"], r["snapshot"]): r["flux"] for r in rows}
    assert flux == {("t", "s1"): 0.5, ("t", "s2"): 0.0, ("steady", "s1"): 0.0}  # RSA is in 2 of 3 runs: it fluxes
    assert baseline_flux(rows) == {"steady": {"flux": 0.0, "changed": 0.0}, "t": {"flux": 0.25, "changed": 0.5}}
    assert baseline_flux([{"tool": "t", "flux": "0.5"}, {"tool": "t", "flux": ""}]) == {
        "t": {"flux": 0.5, "changed": 1.0}
    }


def test_leaving_a_voter_out_removes_its_tools_from_where_they_ran():
    """Without a voter group, its tools neither report nor count as having run: a snapshot's majority is then taken
    over the voter groups that remain. The observations themselves stay whole."""
    obs = _observations()
    left = obs.without("ga")
    assert left.tools == {"b", "c"} and left.ran == {"s1": {"b", "c"}, "s2": {"b", "c"}}
    assert obs.ran == {"s1": {"a", "b", "c", "a2"}, "s2": {"a", "b", "c"}} and {"a", "a2"} <= obs.tools
    assert not [t for (_, dim), sets in left.sets.items() for aset in sets for t in aset if t in ("a", "a2")]
    assert obs.without("gb").ran == {"s1": {"a", "c", "a2"}, "s2": {"a", "c"}}


def test_the_interval_is_the_2_5_and_97_5_percentile_of_the_resampled_means(monkeypatch):
    """200 resamples whose means are 0/199 ... 199/199: the interval's ends are the values at the positions
    int(0.025 * 199) = 4 and int(0.975 * 199) = 194 of the sorted means."""
    obs = _observations()
    means = iter([k / 199 for k in reversed(range(200))])  # in any order: they are sorted
    monkeypatch.setattr(sc, "repo_rates", lambda obs, dim, drawn: {"t": [next(means)], "idle": []})
    assert sc.bootstrap_ci(obs, "algorithm", samples=200) == {"t": (4 / 199, 194 / 199)}


def test_spearman_gives_tied_values_their_average_rank():
    x = {"a": 1, "b": 1, "c": 1, "d": 5, "e": 7}  # ranks 2, 2, 2, 4, 5
    y = {"a": 1, "b": 2, "c": 3, "d": 4, "e": 5}
    assert sc.spearman(x, y) == pytest.approx(8 / (8 * 10) ** 0.5)
    assert sc.spearman(x, {k: -v for k, v in y.items()}) == pytest.approx(-8 / (8 * 10) ** 0.5)
    late = {"a": 1, "b": 2, "c": 9, "d": 9, "e": 9}  # ranks 1, 2, 4, 4, 4
    assert sc.spearman(late, y) == pytest.approx(8 / (8 * 10) ** 0.5)


def test_with_an_even_number_of_runs_half_of_them_is_no_consensus():
    """The consensus set holds what more than half of the runs report: two of four runs are not enough."""
    aes, rsa, md5 = (lambda i, n=n: _rec(i, "t", n, family=n) for n in ("AES", "RSA", "MD5"))
    runs = {("s", "original", "t"): {1: [aes(0), rsa(1), md5(2)], 2: [aes(0), rsa(1), md5(2)], 3: [aes(0), rsa(1)],
                                     4: [aes(0)]}}  # fmt: skip
    rows, consensus = stability_rows(runs, level="L3")
    assert consensus == {("s", "original", "t"): {"AES", "RSA"}}  # four and three of four; MD5 has two
    assert rows[0]["consensus"] == ["AES", "RSA"] and rows[0]["unstable"] == ["MD5"]
