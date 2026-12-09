"""The paper's LaTeX tables (analysis/latex.py): rendered from the CSVs only, booktabs, and every layout inside the
single-column text width of svjour3 smallextended at \\small (338 pt), checked with the measured glyph widths."""

import re
from pathlib import Path

import yaml

from analysis import latex
from analysis.tables import TOOLS_COLUMNS, write_csv
from common.tools_registry import load_tools

LONGEST = max((t.get("name") or k for k, t in load_tools().items()), key=latex._glyphs)  # the widest tool name


def _names(n: int = 11) -> dict[str, str]:
    """`n` tools, every one as wide as the widest registered name, so a layout is checked at its worst."""
    return {f"t{i:02d}": LONGEST for i in range(n)}


def _rows(text: str) -> list[str]:
    """The rendered lines without the paper's layout: the indent and the padding that aligns the columns."""
    return [re.sub(r" +(&|\\\\)", r" \1", line.strip()) for line in text.splitlines()]


def _fits(table: latex.Table) -> None:
    assert table.width() <= latex.TEXTWIDTH_PT, (table.name, round(table.width(), 1))
    assert not latex.too_wide([table])


def test_glyph_widths_are_the_measured_ones():
    assert latex._glyphs("0.38") == 14.0 and latex._glyphs("1,210") == 18.0  # measured in svjour3 at \small
    assert 54.8 <= latex._glyphs("CryptobomForge") <= 56.0  # measured 54.85 pt, kerning only narrows
    assert latex._glyphs("%") > latex._glyphs("a")


def test_a_table_renders_booktabs_at_textwidth_with_groups_and_escapes():
    table = latex.Table(
        "rq9_demo",
        ["demo-run1.csv"],
        "lrr",
        ["Tool", "a_b", latex.Tex(r"50\,\%", "50 %")],
        [["x&y", latex._count(1210), latex.DASH], latex.MIDRULE, latex.Sub("group"), ["z", "1", "2"]],
        [(2, 3, "Both")],
    )
    text = table.render("exp")
    lines = _rows(text)
    assert lines[0].startswith("% tab_rq9_demo.tex from exp (demo-run1.csv)") and "do not edit" in lines[0]
    assert lines[2] == r"\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}lrr@{}}" and lines[-1] == r"\end{tabular*}"
    assert lines[3] == r"\toprule" and lines[-2] == r"\bottomrule" and "|" not in lines[2]  # no vertical lines
    assert r"\textbf{Tool} & \textbf{a\_b} & \textbf{50\,\%} \\" in lines  # headers in bold
    raw = text.splitlines()
    assert raw[3] == "\t\\toprule" and raw[8].startswith("\tx\\&y          & \\num{1210}")  # indented, aligned
    assert r"\arraystretch" not in text  # no badge, no stretch
    assert r"& \multicolumn{2}{c}{\textbf{Both}} \\" in lines and r"\cmidrule(l){2-3}" in lines  # trimmed inside only
    assert r"x\&y & \num{1210} & -- \\" in lines
    assert r"\multicolumn{3}{@{}l}{\emph{group}} \\" in lines and lines.count(r"\midrule") == 2
    too = latex.Table("x", [], "l", ["a"], [["w" * 99]])
    assert latex.too_wide([too]) and "WIDER THAN THE TEXT" in too.render("e")
    wide = latex.Table("x", [], "lX", ["a", "b"], [["1", "text " * 99]])
    assert r"\begin{tabularx}{\linewidth}{@{}l>{\raggedright\arraybackslash}X@{}}" in wide.render("e")
    assert wide.width() < 100  # an X column wraps: it counts with its minimum


def test_a_group_label_wider_than_its_columns_widens_the_table():
    narrow = latex.Table("x", [], "lrr", ["a", "1", "2"], [])
    grouped = latex.Table("x", [], "lrr", ["a", "1", "2"], [], [(2, 3, "A rather long group label")])
    assert grouped.width() > narrow.width() + 50


def test_the_bar_table_gives_the_verdicts_passed_tools_first():
    def r(tool, lang, verdict, lenient=0, repo=0, decoys="", tailored=""):
        return {"tool": tool, "language": lang, "verdict": verdict, "lenient": lenient, "repo": repo,
                "decoys_hit": decoys, "tailored": tailored, "n_items": 14, "bar_items": 7}  # fmt: skip

    micro = [
        r("cdxgen", "java", "fail", 0, 6), r("cdxgen", "go", "pass", 9, 13), r("cdxgen", "python", "unsupported"),
        r("qscan", "java", "fail", 5, 5), r("qscan", "python", "fail", 5, 5), r("qscan", "go", "fail", 5, 5),
        r("tuned", "java", "pass", 14, 14, "comment;log-message", "True"),
    ]  # fmt: skip
    names = {"cdxgen": "cdxgen", "qscan": "qScan", "tuned": "Tuned"}
    trace = [{"tool": "cdxgen", "asset_type": "algorithm", "records": 10, "located_line": 10},
             {"tool": "cdxgen", "asset_type": "algorithm", "records": 4, "located_line": 0},
             {"tool": "cdxgen", "asset_type": "related-crypto-material", "records": 3, "located_line": 3},
             {"tool": "qscan", "asset_type": "algorithm", "records": 24, "located_line": 24}]  # fmt: skip
    table = latex.bar(micro, trace, names)
    lines = _rows(table.render("bar-micro"))
    assert (
        r"\textbf{Tool} & \textbf{Java} & \textbf{Python} & \textbf{Go} & \textbf{all} & \textbf{located} & "
        r"\textbf{Bar exam verdict} \\" in lines
    )
    assert r"\tool{Tuned}$\ast$ & 14 & -- & -- & 0 & -- & passed \\" in lines
    assert r"\tool{cdxgen} & 0 & -- & 9 & 14 & 0.71 & passed in Go only \\" in lines  # algorithm records only
    assert r"\tool{qScan} & 5 & 5 & 5 & 24 & 1.00 & failed \\" in lines
    begin = lines.index(r"\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}lrrrrcl@{}}")
    assert lines[begin - 1] == r"\renewcommand{\arraystretch}{1.12}"  # badges in the rows: the paper's looser rows
    body = lines[lines.index(r"\midrule") + 1 :]
    assert body.index(r"\midrule") == 2 and body[3].startswith(r"\tool{qScan}")  # passed first, then the others
    assert latex.bar([], trace, names) is None


def test_the_candidate_table_fills_the_check_where_a_tool_takes_part_in_the_corpus_experiment():
    tools = [{"tool": "a", "name": "A", "languages": "java;python;go"}, {"tool": "b", "name": "B", "languages": "go"},
             {"tool": "c", "name": "C", "languages": "java;go"}]  # fmt: skip
    record = {"tools": ["a", "b"], "tool_languages": {"a": ["go"]}}  # a runs in Go only there, c is not in it
    assert latex.taking_part(record, tools) == {"a": {"go"}, "b": {"go"}}
    table = latex.candidates(tools, record)
    assert [[str(c) for c in row[3:]] for row in table.rows] == [
        [r"\yes", r"\yes", r"\yesin"], [r"\no", r"\no", r"\yesin"], [r"\yes", r"\no", r"\yes"]]  # fmt: skip
    assert table.sources == ["tools.csv", "corpus-main/_experiment.yaml"]
    plain = latex.candidates(tools)  # without the record a declared language keeps the plain check
    assert plain.sources == ["tools.csv"] and r"\yesin" not in plain.render("e")


def test_every_layout_fits_the_text_width_at_its_worst():
    """Eleven tools named like the widest, and the largest values a cell of the paper's experiments can hold: records
    up to 999'999 (corpus-main's largest is 347'678), a median scan up to 999 s (its largest 31.6 s), a p90 up to the
    hour, a timeout on every repository."""
    names = _names()
    tools = list(names)
    langs = ["Java", "Python", "Go"]
    micro = [{"tool": t, "language": lg.lower(), "verdict": "pass", "lenient": 14, "repo": 14, "n_items": 14,
              "bar_items": 7, "decoys_hit": "comment;log-message;crc32;base64", "tailored": "True"}
             for t in tools for lg in langs]  # fmt: skip
    trace = [{"tool": t, "asset_type": "algorithm", "records": 3, "located_line": 1, "strong": 1, "source": "git"}
             for t in tools]  # fmt: skip
    _fits(latex.bar(micro, trace, names))
    repos = [{"full_name": f"o/r{i}", "language": lg, "stars": 250_000, "checkout_bytes": 1536 * 1024**2,
              "source_bytes": 999 * 1024**2} for i, lg in enumerate(langs * 99)]  # fmt: skip
    _fits(latex.corpus({"repos": repos}))
    units = [{"tool": t, "packaging": "per algorithm", "records": 999_999, "items": 99_999, "loc_line": 1,
              "loc_none": 0, "outside_code": 1} for t in tools]  # fmt: skip
    # The overview's ten columns at the default separation are a little wider than the text: the paper scales it.
    scans = [{"tool": t, "run": 1, "variant": "original", "status": "ok", "crypto_assets": 99_999,
              "algorithm_assets": 9_999, "certificate_assets": 9_999, "protocol_assets": 9_999,
              "material_assets": 9_999} for t in tools]  # fmt: skip
    overview = latex.overview(scans, [{**u, "items": 9_999} for u in units], names)
    assert overview.scaled and overview.width() > latex.TEXTWIDTH_PT and not latex.too_wide([overview])
    assert r"\tabcolsep" not in overview.render("x") and "algorithm" in _rows(overview.render("x"))[-3]
    runtime = [{"tool": t, "language": lg, "median_sec": 999.0, "p90_sec": 3600.0, "timeouts": 162,
                "peak_median_mb": 24 * 1024, "peak_max_mb": 99 * 1024, "cores_median": 64.0}
               for t in tools for lg in ["all", *langs]]  # fmt: skip
    _fits(latex.cost(runtime, names))
    # The checks table is wider than the text under its full words: the paper scales it.
    schema = [{"tool": t, "bom_format": "CycloneDX", "spec_version": "1.7", "schema": "1.7", "valid": "True"}
              for t in tools]  # fmt: skip
    sources = [{"tool": t, "dimension": d, "kind": k, "share": v} for t in tools for d in ("family", "primitive")
               for k, v in (("field", 0.2), ("occurrence", 0.78))]  # fmt: skip
    checks = latex.checks(schema, sources, units, trace, names)
    assert checks.scaled and checks.width() > latex.TEXTWIDTH_PT and not latex.too_wide([checks])
    assert "for the paper to scale" in checks.render("x") and "occurrence 0.78" in checks.render("x")
    levels = [{"dimension": "algorithm", "tool": t, "level": lv, "items": 99_999, "share": 1.0}
              for t in [*tools, "all"] for lv in latex.LEVEL_ORDER]  # fmt: skip
    _fits(latex.ladder(levels, names))
    registry = [{"kind": "addition", "gap": gap, "name": "Hybrid-KEM", "count": 99_999, "repos": 9_999,
                 "tools": ";".join(tools)} for gap in latex.GAP_LABELS]  # fmt: skip
    registry += [{"kind": "addition", "gap": "missing-family", "name": "NTRU-Prime", "count": 0, "repos": 0},
                 {"kind": "unknown", "name": "MGF1", "count": 1}]  # fmt: skip
    items = [{"tool": t, "repo": f"o/r{i}", "unit": "MGF1" if i else "AES", "registry": "false" if i else "true"}
             for t in tools for i in range(2)]  # fmt: skip
    compact = latex.registry(registry, items)
    _fits(compact)
    kinds = [row.split(" & ")[0] for row in _rows(compact.render("x")) if " & " in row]
    assert kinds == [
        "\\textbf{Kind of addition}",
        "none (in the registry)",
        *latex.GAP_LABELS.values(),
        "no family",
        "all",
    ]
    assert "NTRU-Prime" not in compact.render("x")  # no item of the experiment rests on it
    vocab = [{"tool": t, "status": "mapped", "mapped": "algorithm=AES", "raw": raw} for t in tools for raw in "ab"]
    per_tool = latex.normalization_tools(vocab, items, names)
    _fits(per_tool)
    assert _rows(per_tool.render("x"))[-3] == r"all & 1 & 2 & 2.00 & 22 & 0.50 \\"
    match = [{"matcher": "exact", "level": lv, "items": 999_999, "k1": 1, "k2": 1, "k3": 1, "k4plus": 1,
              **{f"{d}_groups": 99_999 for d in latex.MATCH_DIMS}, **{f"{d}_agree": 1.0 for d in latex.MATCH_DIMS}}
             for lv in latex.LEVEL_ORDER]  # fmt: skip
    raqun = [{**r, "matcher": "raqun"} for r in match]  # RaQuN's rows are in a file of their own (`--raqun`)
    for table in (latex.dimensions(match), latex.kdist_raqun(match, raqun),
                  latex.dimensions_raqun(match, raqun)):  # fmt: skip
        _fits(table)
    assert latex.kdist_raqun(match, []) is None and latex.dimensions_raqun(match, []) is None  # only with RaQuN
    scores = [{"dimension": "key_size", "tool": t, "repos": 9_999, "items": 99_999, "rate": 0.5, "ci_low": 0.25,
               "ci_high": 0.75, "exclusivity": 0.5, "coverage": 0.5} for t in tools]  # fmt: skip
    for table in latex.rates(scores, names):
        _fits(table)
    mscores = [{"tool": t, "language": lg, "style": st, "calls": 9_999, "decoys": 9_999, "recall": 0.5,
                "recall_low": 0.25, "recall_high": 0.75, "precision": 0.5, "f1": 0.5, "f1_low": 0.25, "f1_high": 0.75,
                "offedit_mutants": 9_999, "offedit_share": 0.5, "extra_units_median": 999.5,
                "extra_sites_median": 999.5}
               for t in tools for lg in langs for st in ("all", *latex.STYLES)]  # fmt: skip
    for build in (latex.detection, latex.styles, latex.offedit):
        _fits(build(mscores, names))


def test_write_names_each_table_by_its_part_and_replaces_old_ones(tmp_path: Path):
    exp = tmp_path / "corpus-x"
    out = exp / "_ANALYSIS"
    out.mkdir(parents=True)
    repo = {"full_name": "o/a", "language": "Go", "stars": 120, "checkout_bytes": 4 * 1024**2, "source_bytes": 1024**2}
    (exp / "_experiment.yaml").write_text(yaml.safe_dump({"name": "corpus-x", "repos": [repo]}))
    write_csv(out / "tools.csv", [{"tool": "cbomkit", "name": "CBOMkit"}], TOOLS_COLUMNS)
    runtime = [{"tool": "cbomkit", "language": lg, "median_sec": 12.5, "p90_sec": 20} for lg in ("all", "Go")]
    write_csv(out / "runtime.csv", runtime, ["tool", "language", "median_sec", "p90_sec"])
    (out / "latex").mkdir()
    (out / "latex" / "tab_rq9_gone.tex").write_text("old")
    written = latex.write(out)
    folder = out / latex.LATEX_DIR
    assert sorted(p.name for p in folder.iterdir()) == ["tab_candidate_tools.tex", "tab_content_cost.tex",
                                                        "tab_decoy_types.tex", "tab_design_corpus.tex"]  # fmt: skip
    assert [t.name for t in written] == ["candidate_tools", "decoy_types", "design_corpus", "content_cost"]
    assert not latex.too_wide(written)
    cost = (folder / "tab_content_cost.tex").read_text()
    assert "from corpus-x (runtime.csv)" in cost
    assert r"\tool{CBOMkit} & 12.5 & 20.0 & 0 & -- & -- \\" in _rows(cost)
    assert "pt wide, spread to the 338 pt text width." in cost
    corpus = _rows((folder / "tab_design_corpus.tex").read_text())
    assert r"Go & 1 & 120 & 4.0 & 1.0 & 0.25 & 0 \\" in corpus and r"\cmidrule(lr){4-5}\cmidrule(l){6-7}" in corpus


def test_every_registered_tool_has_a_name_for_the_tables():
    assert all(t.get("name") for t in load_tools().values())


def test_the_key_numbers_are_macros_named_by_the_experiments_kind():
    from analysis import latex_values as lv

    assert [lv.kind(n) for n in ("bar-micro", "corpus-main", "mutation-main")] == ["Bar", "Corpus", "Mutation"]
    assert lv.file_name("corpus-main") == "val_corpus_main.tex"

    def run(repo, lang, tool, status):
        return {"repo": repo, "language": lang, "tool": tool, "status": status}

    runs = [run("a/j", "java", "t1", "ok"), run("a/j", "java", "t2", "unsupported"), run("a/g", "Go", "t1", "ok"),
            run("a/g", "Go", "t2", "timeout")]  # fmt: skip
    design = {v.what: v.value for v in lv.design(runs)}
    assert (design["Repos"], design["ReposJava"], design["ReposGo"], design["ReposPerLanguage"]) == ("2", "1", "1", "1")
    assert (design["Tools"], design["ToolsJava"], design["ToolsGo"], design["Pairs"]) == ("2", "1", "2", "3")
    assert (design["Scans"], design["ScansOk"], design["ScansFailed"]) == ("3", "2", "1")
    assert design["ReposClean"] == "1"  # a/g has a scan without a CBOM
    assert "ReposPython" not in design  # a value only when its data is there

    def cell(tool, verdict, lenient):
        return {"tool": tool, "verdict": verdict, "lenient": lenient, "n_items": "14", "bar_items": "7", "decoys": "8"}

    micro = [cell("t1", "pass", "8"), cell("t1", "fail", "0"), cell("t2", "fail", "5"), cell("t3", "pass", "14"),
             cell("t3", "unsupported", "")]  # fmt: skip
    exam = {v.what: v.value for v in lv.bar(micro)}
    assert (exam["Passed"], exam["PassedEverywhere"], exam["Failed"]) == ("2", "1", "1")
    assert (exam["KnownCalls"], exam["Threshold"], exam["LowestPass"], exam["HighestFail"]) == ("14", "7", "8", "5")

    text = lv.render("corpus-main", lv.design(runs) + lv.bar(micro))
    # a block per number, parted by an empty line: its source, the printed macro, the bare twin with the same value
    block = (
        r"\n\n% \S+: .+\n\\newcommand\{\\([A-Za-z]+)\}\{\\num\{([0-9.]+)\}\\xspace\}\n\\newcommand\{\\(\1Raw)\}\{\2\}\n"
    )
    numbers = re.findall(block, text)
    assert all(line.startswith(("%", "\\newcommand{")) or not line for line in text.splitlines())  # one macro per line
    assert len(numbers) == len(design) + len(exam) == len({name for name, _, _ in numbers})  # each name once
    assert ("CorpusScans", "3", "CorpusScansRaw") in numbers and all(n.startswith("Corpus") for n, _, _ in numbers)
    # a small count also comes spelled out, as plain text and under names of its own: nothing wraps a macro
    assert r"\newcommand{\CorpusKnownCallsWord}{fourteen\xspace}" in text
    assert r"\newcommand{\CorpusKnownCallsWordCap}{Fourteen\xspace}" in text and "numword" not in text.lower()
    spelled = [lv.spelled(v) for v in ("0", "7", "13", "20", "21", "99", "100", "1134", "0.64", "-3")]
    assert spelled == ["zero", "seven", "thirteen", "twenty", "twenty-one", "ninety-nine", None, None, None, None]
    share = lv.render(
        "corpus-main", [lv.Value("Share", "0.64", "x.csv", "a share"), lv.Value("Many", "162", "x.csv", "n")]
    )
    assert "Word" not in share  # no word macro for a share or a number of three digits


def test_a_ladder_cell_and_its_macro_print_the_same_share():
    """Rounded once from the full-precision CSV value: the table's cell and the macro agree (141/241 = 0.585 prints
    0.59 in both; a CSV share rounded to 0.585 first would print 0.58)."""
    from analysis import latex_values as lv

    def level(lv_name, confirmed, items):
        return {"dimension": "algorithm", "level": lv_name, "tool": "all", "voter_group": "all", "items": str(items),
                "confirmed": str(confirmed), "share": str(confirmed / items)}  # fmt: skip

    levels = [level("L0", 100, 241), level("L4", 141, 241)]
    cells = [latex._tex(c) for c in latex.ladder(levels, {}).rows[-1]]
    macros = {v.what: v.value for v in lv.findings(levels, [], [])}
    assert cells[-3:] == ["0.41", "0.59", "+0.17"] and macros["ConfirmedAfter"] == "0.59"


def test_the_shared_items_macros_read_the_top_level():
    from analysis import latex_values as lv

    def level(name, k1, k4plus):
        return {"level": name, "items": "1173", "k1": str(k1), "k4plus": str(k4plus)}

    macros = {v.what: v.value for v in lv.agreement([level("L0", 577, 274), level("L4", 361, 446)])}
    assert macros == {"DistinctItems": "1173", "SharedItems": "0.69", "WidelySharedItems": "0.38"}
    assert lv.agreement([]) == []  # no table, no macro


def test_the_record_gives_the_macros_their_prefix_the_draw_and_the_design_of_the_mutants():
    """An experiment whose name starts like another's names its prefix in the spec; the draw's candidates and the
    variants of a repository are the record's, so a repository with fewer mutants does not drop the design's count."""
    from analysis import latex_values as lv

    spec = {"repos": [{"full_name": f"o/r{i}"} for i in range(54)],
            "corpus_draw": {"stats": {"searched": 53694, "requests": 0, "excluded": 4, "no_crypto": 481,
                                      "clone_failed": 0, "unresolved": 4, "no_libraries": 315}}}  # fmt: skip
    (candidates,) = lv.draw(spec)
    assert (candidates.what, candidates.value) == ("Candidates", "858")
    assert lv.draw({"repos": spec["repos"]}) == [] and lv.draw({}) == []  # a hand-made corpus has no draw
    text = lv.render("corpus-pyca", lv.draw(spec), "HostSample")
    assert r"\newcommand{\HostSampleCandidates}{\num{858}\xspace}" in text and "\\Corpus" not in text
    assert r"\newcommand{\CorpusCandidates}" in lv.render("corpus-pyca", lv.draw(spec))

    mutants = [{"repo": "o/a", "kind": k} for k in ("call", "call", "decoy")] + [{"repo": "o/b", "kind": "call"}]
    design = {"mutation": {"per_repo": 15, "decoys": "equal"}}
    values = {v.what: v.value for v in lv.detection(mutants, [], design)}
    assert (values["Mutants"], values["InjectedCalls"], values["InjectedDecoys"]) == ("4", "3", "1")
    assert values["VariantsPerRepo"] == "31"  # by design, although the two repositories have 3 and 1 mutants
    assert {v.what: v.value for v in lv.detection(mutants, [], {"mutation": {"per_repo": 10, "decoys": 4}})}[
        "VariantsPerRepo"
    ] == "15"
    assert "VariantsPerRepo" not in {v.what for v in lv.detection(mutants, [], {})}


def test_the_repository_list_is_rows_only_by_language_and_name():
    def repo(name, lang, **more):
        return {"full_name": name, "language": lang, "commit": "a" * 40, **more}

    unlisted = [repo("bfcbom/micro-go", "Go", path="/app/micro/go"), {"full_name": "d/d", "language": "Go"}]
    spec = {"repos": [repo("b/y_z", "Go"), repo("B/a", "Java"), repo("a/x", "java"), repo("c/c", "Java"), *unlisted]}
    lines = _rows(latex.repositories(spec).render("e"))
    assert lines[0].startswith("% tab_design_repositories.tex from e (_experiment.yaml)") and "Java | Go" in lines[1]
    cell = r"\corpusrepo{%s}{%s}{" + "a" * 40 + "}"
    assert lines[2:] == [cell % ("a", "x") + " & " + cell % ("b", "y_z") + r" \\", cell % ("B", "a") + r" & \\",
                         cell % ("c", "c") + r" & \\"]  # fmt: skip
    assert latex.repositories({"repos": unlisted}) is None  # a fixture and a repository without a commit


def test_the_ladder_chart_stacks_each_levels_gain_and_ends_at_the_last_share():
    shares = {"a": [0.25, 0.25, 0.5, 0.75, 1.0], "all": [0.5, 0.6, 0.7, 0.8, 0.9]}
    levels = [{"dimension": "algorithm", "tool": t, "level": lv, "share": v, "items": 12}
              for t, vs in shares.items() for lv, v in zip(latex.LEVEL_ORDER, vs, strict=True)]  # fmt: skip
    chart = latex.ladder_chart(levels, {"a": "Tool A"})
    text = chart.render("e")
    assert text.startswith("% fig_normalization_ladder.tex from e (levels-run<i>.csv)")
    assert rf"\useasboundingbox (0,0) rectangle (338,{latex._pt(chart.height)});" in text
    start = r"\filldraw[fill=bar"
    bars = [line[len(start)] for line in chart.lines if line.startswith(start)][5:]  # after the legend's five
    assert bars[:4] == ["0", "2", "3", "4"]  # the first tool gains nothing at L1
    assert r"{\tool{Tool A}}" in text and r"{\textbf{all tools}}" in text and "{1.00}" in text and "{0.90}" in text
    assert "{(12)}" in text and "{0.1}" in text and "{L0: identical names}" in text  # the base in parentheses
    assert latex.ladder_chart(levels[:3], {"a": "Tool A"}) is None  # not every level


def test_the_support_chart_and_table_split_a_languages_algorithms_by_their_tools():
    def group(snapshot, lang, unit, tools):
        return {"scope": "repo", "language": lang, "snapshot": snapshot, "variant": "original", "key": unit,
                "units": unit, "voter_groups": tools, "member_voter_groups": tools}  # fmt: skip

    groups = [group("a", "Java", "AES", 1), group("a", "Java", "RSA", 2), group("b", "Go", "AES", 5),
              group("b", "Go", "MD5", 3)]  # fmt: skip
    runs = [{"run": 1, "variant": "original", "language": lang, "tool": tool, "status": status}
            for lang, tool, status in (("Java", "x", "ok"), ("Java", "y", "error"), ("Java", "z", "unsupported"),
                                       ("Go", "x", "ok"))]  # fmt: skip
    table = _rows(latex.support(groups, runs).render("e"))
    java, go = r"Java & 2 & 2 & 0.50 & 0.50 & 0.00 & 0.00 \\", r"Go & 1 & 2 & 0.00 & 0.00 & 0.50 & 0.50 \\"
    assert table[-6:-1] == [java, go, r"\midrule", r"all & 2 & 4 & 0.25 & 0.25 & 0.25 & 0.25 \\", r"\bottomrule"]
    chart = latex.support_chart(groups, runs).render("e")
    assert "{Java (2 tools)}" in chart and "{Go (1 tool)}" in chart and r"{\textbf{all}}" in chart
    assert "{(4)}" in chart and "{4 or more tools}" in chart and "fill=white" not in chart  # nothing behind a bar
    assert latex.support_chart([], runs) is None and latex.support([], runs) is None
    # The details chart: a bar per parameter with compared algorithms, no legend, on the support chart's axis.
    match = [{"level": "L4", "key_size_groups": 1234, "key_size_agree": 0.5, "mode_groups": 0, "mode_agree": "",
              "location_groups": 8, "location_agree": 0.25}]  # fmt: skip
    details = latex.details_chart(match, groups, runs).render("e")
    assert r"{key size}" in details and r"{(\num{1234})}" in details and "{mode}" not in details
    assert "dash pattern" not in details and "{call site}" not in details and "{4 or more tools}" not in details
    beside = latex.support_chart(groups, runs, match).render("e")
    ticks = [line for line in details.splitlines() if line.endswith(("{0.0};", "{1.0};"))]
    assert len(ticks) == 2 and all(tick in beside for tick in ticks)  # both axes start and end at the same place
    assert latex.details_chart([], groups, runs) is None
    # The full support chart: a segment per number of tools on a ramp, the scale as its legend, bars as high.
    full = latex.support_full_chart(groups, runs, match)
    text = full.render("e")
    assert full.name == "agreement_support_full" and "{Number of tools that report the algorithm}" in text
    assert text.count(r"\definecolor") == 5 and "{4 or more tools}" not in text  # Go's algorithm of five tools
    assert "{0.50}" not in text and "text=white] " in text and all(tick in text for tick in ticks)
    assert latex._ramp(8) == latex.SUPPORT_RAMP and latex._ramp(3)[::2] == latex.SUPPORT_RAMP[::7]
    assert latex.support_full_chart([], runs) is None
