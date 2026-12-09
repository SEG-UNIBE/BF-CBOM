r"""LaTeX tables for the paper, rendered only from what `analysis report` writes (the CSV tables and the record), like
`_SUMMARY.md`: `_ANALYSIS/latex/tab_<part>_<what>.tex`, one file per table, each written when its data is there. The
part is where the paper uses it: the three tables of the subject selection carry the paper's own file names
(`candidate_tools`, `decoy_types`, `bar_exam_results`), then `design_corpus` and the questions by their titles
(analysis/rqs.py `slug`: `content_`, `normalization_`, `agreement_` and `detection_`), so a renumbering renames no
file. A table that includes RaQuN
ends in `_raqun` and is written only when the report ran it (`--raqun`); every other table is the exact matcher's.

A file holds the table's content only, written as the paper's `assets/tab_*.tex` are, so it is copied there as it is: a
`tabular*` (numbers) or `tabularx` (with a column of text) of exactly `\linewidth`, booktabs rules, no vertical lines,
the rows indented by a tab with their columns aligned, every tool name in the paper's `\tool{}` badge (with the looser
`\arraystretch` the badges need, scoped to the table). The `table` environment, its caption and its label stay in the
paper. The layouts are made for Springer's svjour3 in its single-column `smallextended` format at `\small`, which the
paper's table environments set: 338 pt of text width. `Table.width` estimates a table's natural width from glyph widths
measured in that class, and a test keeps every layout inside it. The one exception is a table marked `scaled`: its
columns under full words at the default column separation are wider than the text, and the paper scales it to the
text width. Tools appear under their names (`name` in tools.csv) in one order, alphabetical, the same in every table.
The paper's preamble needs booktabs, tabularx, makecell, siunitx (`\num{}` for every number of four digits or more, so
the thousands separator is set once there) and the `\tool`, `\yes`, `\yesin` and `\no` macros.

    python -m analysis.latex <exp>/_ANALYSIS [run]    # rebuild from an exported folder
"""

from __future__ import annotations

import re
import statistics
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from common.experiment import spec_path
from common.jobs import tool_supports
from mutation.catalog import load_catalog

from . import latex_values
from .rqs import AGREEMENT, CONTENT, DETECTION, NORMALIZATION
from .summary import PAPER_LANGUAGES, SMALL_SOURCE_SHARE, _source_share
from .summary_blocks import LEVEL_ORDER, _false, _float, _int, _true, fixed, read_csv, signed
from .summary_rqs import (
    GAP_TEXT,
    MATCH_DIMS,
    spellings_by_tool,
    support_by_language,
    support_by_tools,
    support_counts,
)
from .tables import LOCATION_KINDS

LATEX_DIR = "latex"

# svjour3 `smallextended` at \small, measured with pdflatex and mathptmx: the text width, LaTeX's column
# padding, and what an X column needs at least (a few words per line).
TEXTWIDTH_PT = 338.0
TABCOLSEP_PT = 6.0
X_MIN_PT = 60.0
BADGE_PT = 3.7  # what the paper's \tool{} badge adds around a name: inner xsep, line and outer sep, both sides
STRETCH = "1.12"  # the paper's \arraystretch for rows of badges, so they do not touch
CITE_PT = 18.0  # a numeric citation after a name, ` [12]`

STYLES = {"direct": "dir.", "wrapper": "wrap.", "indirect": "ind."}  # the insertion styles, as column heads


# Glyph widths in pt of Times (mathptmx, T1) at the paper's \small in svjour3 smallextended, measured with pdflatex;
# kerning only narrows a word, and a glyph not listed counts as wide as a capital A.
_GLYPH_PT = {
    1.6: "|", 2.0: " ,.", 2.22: "/:;ijlt", 2.66: "!'()-I[]`fr", 3.11: "Js", 3.26: '"', 3.55: "?acez",
    4.0: "*0123456789bdghknopquvxy–", 4.45: "FPS", 4.51: "+<=>", 4.89: "ELTZ", 5.34: "BCR",
    5.78: "ADGHKNOQUVXYw", 6.22: "m", 6.66: "%", 7.11: "M", 7.37: "@", 7.55: "W",
}  # fmt: skip
GLYPH_MARGIN = 1.035  # the estimate rounds up: measured tables came out up to 3 % wider than summed (bold headers)
_GLYPHS = {ch: pt for pt, chars in _GLYPH_PT.items() for ch in chars}


def _glyphs(text: str) -> float:
    """The width of `text` in pt at the paper's \\small."""
    return sum(_GLYPHS.get(ch, 5.78) for ch in text)


class Tex(str):
    """A cell already in LaTeX; `plain` is what it prints (a newline starts a line), `pt` its measured width where
    it is set in math, which the glyph table does not cover."""

    plain: str
    pt: float | None

    def __new__(cls, tex: str, plain: str | None = None, pt: float | None = None) -> Tex:
        cell = super().__new__(cls, tex)
        cell.plain, cell.pt = (tex if plain is None else plain), pt
        return cell


@dataclass
class Sub:
    """A row across the whole table, the heading of the rows below it."""

    text: str


DASH = Tex("--", "–")  # nothing to show: not run, not applicable, or no value
MIDRULE = Tex(r"\midrule")
SPACE = Tex(r"\addlinespace")
_SPECIAL = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{",
            "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}  # fmt: skip


def _tex(cell) -> str:
    return str(cell) if isinstance(cell, Tex) else "".join(_SPECIAL.get(ch, ch) for ch in str(cell))


def _plain(cell) -> str:
    return cell.plain if isinstance(cell, Tex) else str(cell)


def _width(cell) -> float:
    if isinstance(cell, Tex) and cell.pt is not None:
        return cell.pt
    return max(_glyphs(line) for line in _plain(cell).split("\n"))


def _badge(name: str, mark: str = "") -> Tex:
    """A tool's name in the paper's `\\tool{}` badge, `mark` set after it in math (`*`: tailored)."""
    tex = r"\tool{" + _tex(name) + "}" + (r"$\ast$" if mark == "*" else "")
    return Tex(tex, name + mark, _glyphs(name + mark) + BADGE_PT)


YES = Tex(r"\yes", "✓", 7.0)  # the paper's macros: a green check, a red cross (pifont)
NO = Tex(r"\no", "✗", 7.0)
YES_IN = Tex(r"\yesin", "✓", 8.0)  # the paper's filled check: a white check on a green disc


def _bold(cell) -> str:
    """A header cell in bold, unless it is empty or sets its own font."""
    tex = _tex(cell)
    return tex if not tex or r"\textbf" in tex else r"\textbf{" + tex + "}"


def _head(*lines: str, align: str = "r") -> Tex:
    """A header cell on several lines, bottom-aligned (makecell), its lines aligned like its column (`align`: `l`, `c`
    or `r`)."""
    return Tex(r"\makecell[b" + align + "]{" + r"\\".join(_tex(x) for x in lines) + "}", "\n".join(lines))


def _num(text: str) -> Tex:
    """A number as the paper writes it: four digits or more in siunitx's `\\num{}`, which sets the thousands
    separator once in the preamble (`\\num{1210}` prints 1,210), fewer digits as they are."""
    sign, digits = ("-", text[1:]) if text.startswith("-") else ("", text)
    whole, _, fraction = digits.partition(".")
    plain = sign + f"{int(whole):,}" + ("." + fraction if fraction else "")
    return Tex(r"\num{" + text + "}" if len(whole) >= 4 else text, plain)


def _count(v) -> Tex:
    """A whole number, `\\num{1210}` from four digits (prints 1,210)."""
    return _num(str(_int(v)))


def _number(v, digits: int = 1) -> Tex:
    f = _float(v)
    return DASH if f is None else _num(fixed(f, digits))


def _seconds(column: list) -> list[Tex]:
    """A column of seconds with one decimal while every value stays below 100, else whole (106, \\num{3600}), the same
    decimals down the column so it lines up: a tenth says nothing about a long scan."""
    largest = max((f for v in column if (f := _float(v)) is not None), default=0.0)
    return [_number(v, 1 if largest < 100 else 0) for v in column]


def _share(v) -> Tex | str:
    """A share as a fraction with two decimals, rounded once (`fixed`), as everywhere in the summary."""
    f = _float(v)
    return DASH if f is None else fixed(f, 2)


def _ratio(part, whole) -> Tex | str:
    return _share(_int(part) / _int(whole)) if _int(whole) else DASH


def _interval(v, low, high) -> Tex | str:
    """`0.78 [0.74, 0.82]`, the value alone without an interval."""
    f, lo, hi = _float(v), _float(low), _float(high)
    if f is None:
        return DASH
    return f"{fixed(f, 2)} [{fixed(lo, 2)}, {fixed(hi, 2)}]" if lo is not None and hi is not None else fixed(f, 2)


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


_LANGUAGES = {lang.lower(): lang for lang in PAPER_LANGUAGES}


def _language(lang: str) -> str:
    """A language as the paper writes it (the micro projects' `java` is Java)."""
    return _LANGUAGES.get((lang or "").lower(), lang or "")


def _paper_languages(values) -> list[str]:
    """The paper's languages among `values`, in its order (Java, Python, Go); no other language is analyzed."""
    present = {_language(v) for v in values}
    return [lang for lang in PAPER_LANGUAGES if lang in present]


def _aligned(body: list) -> list[str]:
    """The rows (lists of LaTeX cells) joined with `&` and ended with `\\\\`, every column padded to its widest cell,
    as the paper's hand-kept tables are aligned; the strings between them stay as they are."""
    rows = [row for row in body if isinstance(row, list)]
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))] if rows else []

    def line(row) -> str:
        if not isinstance(row, list):
            return row
        return " & ".join(c.ljust(w) for c, w in zip(row, widths, strict=True)) + r" \\"

    return [line(row) for row in body]


@dataclass
class Table:
    """One table: its name (the file is `tab_<name>.tex`), the files it reads, one letter per column (`l`, `r`, `c`,
    `X`), the header row, the rows (lists of cells, `MIDRULE`, `SPACE` or a `Sub`) and the column groups above the
    header, each `(first, last, label)` counted from 1. Titles are in sentence case: a column's title and a group's
    label start with a capital, and a column under a group is lowercase, since it continues the group's label. Proper
    names and symbols keep their form, and an abbreviation ends with a period.

    What a column holds decides its alignment, the same in every table: text is set flush left (a tool, a label, a
    name, a verdict), a count or another number whose length differs from row to row flush right, so the digits line
    up (items, repositories, seconds, GiB, also where a dash stands for a missing one), and a cell of one length
    centered (a share or a rate, a rate with its interval, a mark). A title is aligned like its column and a group's
    label is centered over its columns. The columns stand at the default separation, spread evenly where the table is
    narrower than the text, with `@{}` at the two outer edges only."""

    name: str
    sources: list[str]
    columns: str
    header: list
    rows: list
    groups: list[tuple[int, int, str]] = field(default_factory=list)
    specs: dict[int, str] = field(default_factory=dict)  # a column's full spec where the letter is not enough (0-based)
    scaled: bool = False  # wider than the text under full words: the paper scales it to the text width

    def width(self) -> float:
        """The natural width in pt: the widest cell of each column, `X_MIN_PT` for an X column (its text wraps), the
        padding between the columns (none at the outer edges, `@{}`) and what a group's label adds above its
        columns."""
        widths = [0.0] * len(self.columns)
        for row in [self.header, *self.rows]:
            if isinstance(row, list):
                for i, cell in enumerate(row):
                    widths[i] = max(widths[i], _width(cell))
        widths = [X_MIN_PT if c == "X" else w for c, w in zip(self.columns, widths, strict=True)]  # X wraps
        total = sum(widths) + 2 * TABCOLSEP_PT * (len(widths) - 1)
        for first, last, label in self.groups:  # a group's label wider than its columns widens them
            under = sum(widths[first - 1 : last]) + 2 * TABCOLSEP_PT * (last - first)
            total += max(_glyphs(label) - under, 0.0)
        return total * GLYPH_MARGIN

    def render(self, experiment: str) -> str:
        n = len(self.columns)
        if "X" in self.columns:
            default = {"X": r">{\raggedright\arraybackslash}X"}
            spec = "".join(self.specs.get(i, default.get(c, c)) for i, c in enumerate(self.columns))
            begin, end = r"\begin{tabularx}{\linewidth}{@{}" + spec + "@{}}", r"\end{tabularx}"
        else:
            begin = r"\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}" + self.columns + "@{}}"
            end = r"\end{tabular*}"
        body: list = [r"\toprule"]  # a list is a row of cells, aligned below; a string a line as it is
        if self.groups:
            starts = {g[0]: g for g in self.groups}
            cells, rules, i = [], [], 1
            while i <= n:
                if i in starts:
                    first, last, label = starts[i]
                    cells.append(rf"\multicolumn{{{last - first + 1}}}{{c}}{{{_bold(label)}}}")
                    trim = ("" if first == 1 else "l") + ("" if last == n else "r")
                    rules.append(rf"\cmidrule({trim}){{{first}-{last}}}")
                    i = last + 1
                else:
                    cells.append("")
                    i += 1
            body += [" & ".join(cells) + r" \\", "".join(rules)]
        body += [[_bold(c) for c in self.header], r"\midrule"]
        for row in self.rows:
            if isinstance(row, Sub):
                body.append(rf"\multicolumn{{{n}}}{{@{{}}l}}{{\emph{{{_tex(row.text)}}}}} \\")
            elif isinstance(row, Tex):
                body.append(str(row))
            else:
                body.append([_tex(c) for c in row])
        body.append(r"\bottomrule")
        lines = [begin, *("\t" + line for line in _aligned(body)), end]
        if any(r"\tool{" in line for line in lines):
            lines = [
                "% Rows a little looser than the default, so the tool badges do not touch (scoped to the table).",
                r"\renewcommand{\arraystretch}{" + STRETCH + "}",
                *lines,
            ]
        width = self.width()
        if self.scaled and width > TEXTWIDTH_PT:
            fit = f"About {width:.0f} pt wide, for the paper to scale to the {TEXTWIDTH_PT:.0f} pt text width."
        elif width > TEXTWIDTH_PT:
            fit = f"WIDER THAN THE TEXT: about {width:.0f} pt of {TEXTWIDTH_PT:.0f} pt."
        elif "X" in self.columns:
            fit = "It fills the text width, its text column wraps."
        else:
            fit = f"About {width:.0f} pt wide, spread to the {TEXTWIDTH_PT:.0f} pt text width."
        comment = [
            f"% tab_{self.name}.tex from {experiment} ({', '.join(self.sources)}), written by `analysis report`: "
            "do not edit, rerun it.",
            "% Table content only: the table environment, its caption and its label sit in the paper (svjour3 "
            f"smallextended, \\small). {fit}",
        ]
        return "\n".join(comment + lines) + "\n"


def _names(tools: list[dict]) -> dict[str, str]:
    return {r["tool"]: r.get("name") or r["tool"] for r in tools}


def _order(tools, names: dict[str, str]) -> list[str]:
    """The tools in the one order of every table: by name, alphabetical."""
    return sorted(set(tools), key=lambda t: (names.get(t, t).casefold(), t))


# ----- the subject selection: the candidates, the decoys, the bar exam; then the corpus -----


# The paper's corpus experiment: its record says which candidates take part in it, and in which languages.
CORPUS_EXPERIMENT = "corpus-main"


def taking_part(spec: dict, tools: list[dict]) -> dict[str, set[str]]:
    """Per tool of an experiment's record the paper languages it runs in there, in lowercase: the record's `tools`,
    each with the languages it declares (tools.csv) and the record's `tool_languages` narrowing them, as the planning
    of the jobs decides it (`tool_supports`). Empty without a record."""
    declared = {t["tool"]: {"languages": [x.strip() for x in (t.get("languages") or "").split(";") if x.strip()]}
                for t in tools}  # fmt: skip
    narrowed = spec.get("tool_languages") or {}
    return {tool: {lg.lower() for lg in PAPER_LANGUAGES if tool_supports(tool, lg, declared, only=narrowed.get(tool))}
            for tool in spec.get("tools") or []}  # fmt: skip


def candidates(tools: list[dict], corpus_spec: dict | None = None) -> Table | None:
    """The candidate tools (tools.csv, from the registry): each with its citation (`cite`, the paper's bibliography
    key), how it ships, its version at the cutoff date (a bare commit prefixed `commit`) and each paper language.
    A language the tool declares (`languages`) has the paper's `\\yes`, or its filled `\\yesin` where the tool takes
    part in the corpus experiment in that language (`corpus_spec`, that experiment's record: `taking_part`). The
    others have `\\no`. Without the record every declared language has the plain `\\yes`."""
    named = [t for t in tools if t.get("name")]
    if not named:
        return None
    part = taking_part(corpus_spec or {}, tools)

    def version(v: str):
        if not v:
            return DASH
        return f"commit {v}" if re.fullmatch(r"[0-9a-f]{7,}", v) and not v.isdigit() else v

    def mark(tool: str, declared: set[str], language: str):
        if language not in declared:
            return NO
        return YES_IN if language in part.get(tool, ()) else YES

    def row(t: dict) -> list:
        name = _badge(t["name"])
        if cite := t.get("cite"):
            # a tie, not a space: the paper keeps a citation on the line of the word it follows
            name = Tex(str(name) + rf"~\citep{{{cite}}}", name.plain + " [0]", (name.pt or 0.0) + CITE_PT)
        langs = {x.strip().lower() for x in (t.get("languages") or "").split(";") if x.strip()}
        marks = [mark(t["tool"], langs, lg.lower()) for lg in PAPER_LANGUAGES]
        return [name, t.get("shipped") or "", version(t.get("version") or ""), *marks]

    rows = [row(t) for t in sorted(named, key=lambda t: (t["name"].casefold(), t["tool"]))]
    header = ["Tool", "Shipped as", "Version", *PAPER_LANGUAGES]
    sources = ["tools.csv", *([f"{CORPUS_EXPERIMENT}/_experiment.yaml"] if corpus_spec else [])]
    return Table("candidate_tools", sources, "lXl" + "c" * len(PAPER_LANGUAGES), header, rows)


# The decoy kinds as the paper presents them, in its order: the catalog id, the label, what the decoy mimics and the
# Java example, the catalog's body shortened to its telling line. The catalog (`mutation/catalog/java.yaml`) stays the
# one definition; a kind it has and this list lacks is rendered from the catalog's own words.
DECOY_ROWS = [
    ("comment", "Comment", "algorithm name in prose", "// replace MD5 and DES with SHA-256 and AES"),
    ("log-message", "Log message", "algorithm name in a string", 'println("RSA and ECDSA keys are rotated nightly")'),
    ("identifier", "Variable name", "algorithm name in identifier", 'String sha256Tag = "checksum-" + n;'),
    ("url", "URL", "algorithm name as file suffix", '"https://x.org/app.tar.gz.sha256"'),
    ("crc32", "CRC32 checksum", "non-cryptographic hash API", "new CRC32().update(data)"),
    ("base64", "Base64 encoding", "encoding taken for encryption", "Base64.getEncoder().encodeToStr(data)"),  # cut
    ("hex-constant", "Hex constant", "key or digest value",
     Tex(r'"9f86d081884c7d65\ldots" (64 hex digits)', '"9f86d081884c7d65..." (64 hex digits)')),
    ("cert-path", "Certificate path", "key or certificate file", '"config/certs/ca_ecdsa.pem"'),
]  # fmt: skip


def decoys(catalog_decoys) -> Table | None:
    """The decoy kinds of the micro projects and the mutants (the Java catalog): what each mimics and a Java example,
    the example column in typewriter type. The rows follow `DECOY_ROWS`, limited to the kinds the catalog has."""
    by_id = {d.id: d for d in catalog_decoys}
    if not by_id:
        return None
    rows = [[label, mimics, example] for did, label, mimics, example in DECOY_ROWS if did in by_id]
    for did, d in by_id.items():  # a kind the paper's list does not know yet: the catalog's own words
        if did not in {r[0] for r in DECOY_ROWS}:
            lines = [ln.strip().replace("$", "") for ln in d.forms[0].templates["direct"].splitlines() if ln.strip()]
            rows.append([did, d.what, lines[0] if lines else ""])
    header = ["Decoy", "Mimics", Tex(r"\multicolumn{1}{l@{}}{\textbf{Java example}}", "Java example")]
    specs = {1: r">{\hsize=0.77\hsize\raggedright\arraybackslash}X",
             2: r">{\hsize=1.23\hsize\ttfamily\raggedright\arraybackslash}X"}  # fmt: skip
    return Table("decoy_types", ["mutation/catalog/java.yaml"], "lXX", header, rows, specs=specs)


def bar(micro: list[dict], trace: list[dict], names: dict[str, str]) -> Table | None:
    """The bar exam (micro-run<i>.csv, traceability-run<i>.csv): per tool and language the calls found in their
    functions, leniently (the bar's count; the calls found anywhere in the project and the decoy hits stay in the
    summary), then what the tool reported on the micro projects, its algorithm records and the share of them with a
    file and a line (a tool without locations reports, but cannot pass), and, last, the bar exam's verdict (`passed`,
    `failed`, `passed in Go only`). Two column groups name the calls out of how many with the bar (`n_items`,
    `bar_items`) and the records. The tools that passed first, then the others, each by name."""
    if not micro:
        return None
    langs = _paper_languages(r["language"] for r in micro)
    cells = {(r["tool"], _language(r["language"])): r for r in micro}
    tailored = {r["tool"] for r in micro if _true(r.get("tailored"))}
    records: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # per tool: algorithm records, those with a line
    for r in trace:
        if (r.get("asset_type") or "") == "algorithm":
            records[r["tool"]][0] += _int(r["records"])
            records[r["tool"]][1] += _int(r["located_line"])

    def verdict(tool: str) -> str:
        done = [lg for lg in langs if (r := cells.get((tool, lg))) and r["verdict"] in ("pass", "fail")]
        passed = [lg for lg in done if cells[(tool, lg)]["verdict"] == "pass"]
        if not done:
            return "not judged"
        if passed == done:
            return "passed"
        return f"passed in {', '.join(passed)} only" if passed else "failed"

    def cell(r: dict | None):
        if r is None or r["verdict"] == "unsupported":
            return DASH
        if r["verdict"] in ("pass", "fail"):
            return _count(r["lenient"])
        return "not run" if r["verdict"] == "missing" else r["verdict"]

    def row(tool: str) -> list:
        name = _badge(names.get(tool, tool), "*" if tool in tailored else "")
        n, located = records.get(tool, [0, 0])
        return [name, *[cell(cells.get((tool, lg))) for lg in langs], _count(n), _ratio(located, n), verdict(tool)]

    tools = _order({r["tool"] for r in micro}, names)
    passed = [t for t in tools if verdict(t).startswith("passed")]
    rest = [t for t in tools if t not in passed]
    rows = [row(t) for t in passed] + ([MIDRULE] if passed and rest else []) + [row(t) for t in rest]
    header = ["Tool", *langs, "all", "located", "Bar exam verdict"]
    scored = [r for r in micro if r["verdict"] in ("pass", "fail")]
    calls = max((_int(r["n_items"]) for r in scored), default=0)
    bar_items = max((_int(r["bar_items"]) for r in scored), default=0)
    groups = [(2, 1 + len(langs), f"Calls found of {calls}, bar {bar_items}"),
              (2 + len(langs), 3 + len(langs), "Algorithm records")]  # fmt: skip
    return Table("bar_exam_results", ["micro-run<i>.csv", "traceability-run<i>.csv"], "l" + "r" * len(langs) + "rcl",
                 header, rows, groups)  # fmt: skip


def corpus(spec: dict) -> Table | None:
    """The repositories per language (the record, `_experiment.yaml`): how many, their median stars, the median size of
    their checkout and of its source files at the pinned commit, the median source share and how many are mostly
    something else (below `SMALL_SOURCE_SHARE`)."""
    repos = [r for r in spec.get("repos") or [] if r.get("full_name")]
    if not repos:
        return None
    by_lang: dict[str, list[dict]] = defaultdict(list)
    for r in repos:
        by_lang[_language(r.get("language") or "unknown")].append(r)
    order = {lang: i for i, lang in enumerate(PAPER_LANGUAGES)}
    langs = sorted(by_lang, key=lambda lang: (order.get(lang, len(order)), lang))

    def row(label: str, group: list[dict]) -> list:
        stars = _median([_int(r["stars"]) for r in group if r.get("stars") not in (None, "")])
        sized = [(r, s) for r in group if (s := _source_share(r)) is not None]  # with both sizes, and the share
        shares = [s for _, s in sized]

        def mib(key: str):
            m = _median([_int(r[key]) for r, _ in sized])
            return DASH if m is None else _number(m / 1024**2)

        return [label, _count(len(group)), DASH if stars is None else _count(round(stars)),
                mib("checkout_bytes"), mib("source_bytes"), _share(_median(shares)),
                _count(sum(s < SMALL_SOURCE_SHARE for s in shares)) if sized else DASH]  # fmt: skip

    rows = [row(lang, by_lang[lang]) for lang in langs]
    if len(langs) > 1:
        rows += [MIDRULE, row("all", repos)]
    below = round(SMALL_SOURCE_SHARE * 100)
    header = ["Language", "Repositories", _head("Median", "stars"), "checkout", "source", "median",
              Tex(rf"$<$\,{below}\,\%", f"< {below} %")]  # fmt: skip
    return Table("design_corpus", ["_experiment.yaml"], "lrrrrcr", header, rows,
                 [(4, 5, "Median MiB"), (6, 7, "Source share")])  # fmt: skip


@dataclass
class Listing:
    """The rows of a table the paper sets itself, a `longtable` over several pages (the file is `tab_<name>.tex`): no
    environment, no header and no rules, only the rows, with what the paper has to know about them in `note`."""

    name: str
    sources: list[str]
    note: str
    rows: list[list[str]]

    def render(self, experiment: str) -> str:
        comment = [
            f"% tab_{self.name}.tex from {experiment} ({', '.join(self.sources)}), written by `analysis report`: "
            "do not edit, rerun it.",
            f"% {self.note}",
        ]
        return "\n".join(comment + _aligned(self.rows)) + "\n"


def repositories(spec: dict) -> Listing | None:
    """The repositories of the experiment by name (the record, `_experiment.yaml`), one column per paper language,
    each sorted by name without regard to case as in the summary. A cell is `\\corpusrepo{owner}{name}{commit}`, which
    the paper defines as the name linked to the repository at its pinned commit. Owner and name stand as GitHub
    writes them, unescaped. Only repositories on GitHub with a pinned commit are listed."""
    by_lang: dict[str, list[str]] = defaultdict(list)
    for r in sorted(spec.get("repos") or [], key=lambda r: (r.get("full_name") or "").lower()):
        name, commit = r.get("full_name") or "", r.get("commit") or ""
        url = r.get("git_url") or f"https://github.com/{name}"
        if name.count("/") != 1 or not commit or r.get("path") or not url.startswith("https://github.com/"):
            continue
        owner, repo = name.split("/")
        by_lang[_language(r.get("language") or "")].append(rf"\corpusrepo{{{owner}}}{{{repo}}}{{{commit}}}")
    langs = [lang for lang in PAPER_LANGUAGES if lang in by_lang]
    if not langs:
        return None
    longest = max(len(by_lang[lang]) for lang in langs)
    rows = [[(by_lang[lang][i] if i < len(by_lang[lang]) else "") for lang in langs] for i in range(longest)]
    note = (f"The rows of a longtable with {len(langs)} column{'s' if len(langs) > 1 else ''} ({' | '.join(langs)}): "
            "its environment, header, caption and label sit in the paper, which defines "
            r"\corpusrepo{owner}{name}{commit} (owner and name are not escaped).")  # fmt: skip
    return Listing("design_repositories", ["_experiment.yaml"], note, rows)


# ----- Content -----


ASSET_KINDS = ["algorithm_assets", "certificate_assets", "protocol_assets", "material_assets"]


def _scans(runs: list[dict], run: int) -> dict[str, list[dict]]:
    """Each tool's scans of one repetition on the original variants (runs.csv without the unsupported pairs), empty
    when no scan gave a CBOM."""
    rows = [r for r in runs if _int(r.get("run")) == run and (r.get("variant") or "original") == "original"]
    if not any(r.get("status") == "ok" for r in rows):
        return {}
    by_tool: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r.get("status") != "unsupported":
            by_tool[r["tool"]].append(r)
    return by_tool


def _outcomes(scans: list[dict]) -> list[Tex]:
    """A tool's scans as two cells: with a CBOM and, of those, the ones with no cryptographic asset."""
    ok = [r for r in scans if r["status"] == "ok"]
    return [_count(len(ok)), _count(sum(_int(r.get("crypto_assets")) == 0 for r in ok))]


def _asset_counts(scans: list[dict]) -> list[Tex]:
    """The cryptographic assets of a tool's CBOMs by the CycloneDX asset type they declare."""
    return [_count(sum(_int(r.get(k)) for r in scans if r["status"] == "ok")) for k in ASSET_KINDS]


def overview(runs: list[dict], units: list[dict], names: dict[str, str], run: int = 1) -> Table | None:
    """What the tools report, in one table (runs.csv, units-run<i>.csv): each tool's scans with a CBOM and, of those,
    the ones with no cryptographic asset; what one cryptographic asset of its CBOMs stands for (the packaging: an
    algorithm, a hit, a family) and the assets by type (algorithms, certificates, protocols, key material); and its
    algorithm findings as records and items. Asset counts follow each tool's packaging, so they compare output
    formats, and the records and items count the findings. Ten columns: the asset types carry short heads, and the
    table is still a little wider than the text, so the paper scales it (`scaled`)."""
    by_tool = _scans(runs, run)
    if not by_tool or not units:
        return None
    unit = {u["tool"]: u for u in units}
    rows = []
    for tool in _order(by_tool, names):
        u = unit.get(tool) or {}
        counts = [_count(u["records"]), _count(u["items"])] if u else [DASH, DASH]
        packaging = (u.get("packaging") or "unknown").removeprefix("per ")
        rows.append([_badge(names.get(tool, tool)), *_outcomes(by_tool[tool]), packaging,
                     *_asset_counts(by_tool[tool]), *counts])  # fmt: skip
    header = ["Tool", "ok", "empty", "Packaging", "alg.", "cert.", "prot.", "keym.", "records", "items"]
    groups = [(2, 3, "Scans"), (5, 8, "Assets"), (9, 10, "Algorithms")]
    return Table(f"{CONTENT.slug}_overview", ["runs.csv", "units-run<i>.csv"], "lrrlrrrrrr", header, rows, groups,
                 scaled=True)  # fmt: skip


DECLARED_FORMATS = {("CBOM", "1.4-cbom-1.0"): "IBM draft"}  # a declared format that is not a CycloneDX release


def _declared(schema: list[dict]) -> str:
    """The formats a tool's CBOMs declare, short: a CycloneDX release by its number (1.6)."""
    declared = sorted({(r.get("bom_format") or "", r.get("spec_version") or "") for r in schema})
    return ", ".join(
        DECLARED_FORMATS.get(d) or (d[1] if d[0] == "CycloneDX" else " ".join(d).strip()) for d in declared
    )


def _algorithm_trace(trace: list[dict]) -> dict[str, list[dict]]:
    """Each tool's traceability rows of the asset type `algorithm`."""
    traced: dict[str, list[dict]] = defaultdict(list)
    for r in trace:
        if (r.get("asset_type") or "") == "algorithm":
            traced[r["tool"]].append(r)
    return traced


def _placed(sources: list[dict]) -> dict[tuple[str, str], dict[str, float]]:
    """Per tool and dimension, the share of the tool's algorithm assets that carry the value in each kind of place
    (sources-run<i>.csv)."""
    placed: dict[tuple[str, str], dict[str, float]] = defaultdict(dict)
    for r in sources:
        placed[(r["tool"], r["dimension"])][r["kind"]] = _float(r["share"]) or 0.0
    return placed


def checks(schema: list[dict], sources: list[dict], units: list[dict], trace: list[dict],
           names: dict[str, str]) -> Table | None:  # fmt: skip
    """The checks of a tool's CBOMs, in one table (schema-run<i>.csv, sources-run<i>.csv, units-run<i>.csv,
    traceability-run<i>.csv). Schema: the format the CBOMs declare and the share valid against that version's
    official schema. Field coverage: the share of the algorithm assets with the primitive in the standard's field.
    Algorithm family: the share with the family in the standard's field and, when another kind of place carries it
    for a larger share, that kind and its share. Traceability: the share of the algorithm records with a file and a
    line, of those the share whose lines hold a cryptographic word (strong), and the share of the located records
    outside the repository's source files. Nine columns under full words are wider than the text, so the paper
    scales the table (`scaled`)."""
    by_schema: dict[str, list[dict]] = defaultdict(list)
    for r in schema:
        by_schema[r["tool"]].append(r)
    if not by_schema:
        return None
    placed, traced, unit = _placed(sources), _algorithm_trace(trace), {u["tool"]: u for u in units}

    def field(tool: str, dim: str) -> Tex | str:
        kinds = placed.get((tool, dim))
        return _share(kinds.get("field", 0.0)) if kinds else DASH

    def elsewhere(tool: str, dim: str) -> Tex | str:
        kinds = placed.get((tool, dim), {})
        others = [(share, kind) for kind, share in kinds.items() if kind != "field"]
        share, kind = max(others, default=(0.0, ""))
        return f"{kind} {_share(share)}" if share > kinds.get("field", 0.0) else DASH

    rows = []
    for tool in _order(by_schema, names):
        checked = [r for r in by_schema[tool] if r.get("schema")]
        u, rs = unit.get(tool) or {}, traced.get(tool, [])
        read = [r for r in rs if r.get("source")]  # the lines are read where the repository's source was
        located = sum(_int(u.get(f"loc_{k}")) for k in LOCATION_KINDS if k != "none")  # records with a place
        rows.append([
            _badge(names.get(tool, tool)),
            _declared(by_schema[tool]),
            _ratio(sum(_true(r["valid"]) for r in checked), len(checked)),
            field(tool, "primitive"),
            field(tool, "family"),
            elsewhere(tool, "family"),
            _ratio(sum(_int(r["located_line"]) for r in rs), sum(_int(r["records"]) for r in rs)),
            _ratio(sum(_int(r["strong"]) for r in read), sum(_int(r["located_line"]) for r in read)),
            _ratio(u.get("outside_code"), located) if "outside_code" in u else DASH,
        ])  # fmt: skip
    header = ["Tool", "version", "valid", "primitive", "in field", "elsewhere", "located", "strong", "outside code"]
    groups = [(2, 3, "Schema"), (4, 4, "Field coverage"), (5, 6, "Algorithm family"), (7, 9, "Traceability")]
    sources_read = ["schema-run<i>.csv", "sources-run<i>.csv", "units-run<i>.csv", "traceability-run<i>.csv"]
    return Table(f"{CONTENT.slug}_checks", sources_read, "llccclccc", header, rows, groups, scaled=True)


def cost(runtime: list[dict], names: dict[str, str]) -> Table | None:
    """What a scan costs (runtime.csv): the median wall time per language, then over every repository the p90 time,
    the timeouts and the median and largest peak memory."""
    every = {r["tool"]: r for r in runtime if r["language"] == "all"}  # a tool without an ok run keeps its time-outs
    if not every:
        return None
    by = {(r["tool"], _language(r["language"])): r for r in runtime}
    langs = _paper_languages(r["language"] for r in runtime if r["language"] != "all")

    def gib(mb):
        f = _float(mb)
        return DASH if f is None else _number(f / 1024)

    tools = _order(every, names)
    cols = langs or ["all"]  # the median time per paper language, else over every repository
    times = [_seconds([(c.get("median_sec") if (c := by.get((t, lang))) else None) for t in tools]) for lang in cols]
    p90 = _seconds([every[t].get("p90_sec") for t in tools])
    rows = []
    for i, tool in enumerate(tools):
        r = every[tool]
        peaks = [gib(r.get("peak_median_mb")), gib(r.get("peak_max_mb"))]
        rows.append([_badge(names.get(tool, tool)), *(col[i] for col in times), p90[i], _count(r.get("timeouts")),
                     *peaks])  # fmt: skip
    k = len(cols)
    header = ["Tool", *cols, "p90 (s)", _head("Time-", "outs"), "median", "max"]
    groups = [(2, 1 + k, "Median time (s)"), (4 + k, 5 + k, "Peak memory (GiB)")]
    return Table(f"{CONTENT.slug}_cost", ["runtime.csv"], "l" + "r" * (len(header) - 1), header, rows, groups)


# ----- Normalization -----


def _code(text: str) -> str:
    """Code in typewriter that may break after a dot and inside a camelCase name, where a column is narrow."""
    out = []
    for i, ch in enumerate(text):
        if i and ch.isupper() and text[i - 1].islower():
            out.append(r"\allowbreak{}")
        out.append(_tex(ch))
        if ch == ".":
            out.append(r"\allowbreak{}")
    return r"\texttt{" + "".join(out) + "}"


def _prose(text: str) -> Tex:
    """Text whose backticked spans are code, as the vocabulary writes its reasons: those in typewriter."""
    parts = text.split("`")
    return Tex("".join(_code(x) if i % 2 else _tex(x) for i, x in enumerate(parts)), text.replace("`", ""))


# The kinds of addition (registry-run<i>.csv `gap`) in the paper's words.
GAP_LABELS = {"missing-family": "missing family", "scheme-less": "scheme-less key type",
              "generic-marker": "generic marker", "non-crypto": "non-cryptographic"}  # fmt: skip


def _behind(items: list[dict]) -> list[Tex]:
    """Items as three cells: how many, and the repositories and tools behind them."""
    return [_count(len(items)), _count(len({r["repo"] for r in items})), _count(len({r["tool"] for r in items}))]


def registry(rows_in: list[dict], items: list[dict]) -> Table | None:
    """The algorithm items by where their family comes from (items-run<i>.csv, registry-run<i>.csv), each row with
    the items, repositories and tools behind it: first the families of the CycloneDX registry taken together, then
    every family added to it that the experiment's items rest on, under its kind of addition (named once, at the first
    family of the kind), then the identities under no family, and all items."""
    additions = [r for r in rows_in if r["kind"] == "addition" and _int(r["count"])]
    if not additions or not items:
        return None
    rows: list = [["none (in the registry)", "all registry families",
                   *_behind([r for r in items if not _false(r.get("registry"))])]]  # fmt: skip
    present = {r["gap"] or "" for r in additions}
    for gap in [g for g in GAP_TEXT if g in present] + sorted(present - set(GAP_TEXT)):
        group = sorted((r for r in additions if (r["gap"] or "") == gap), key=lambda r: (-_int(r["count"]), r["name"]))
        for i, r in enumerate(group):
            tools = [t for t in (r.get("tools") or "").split(";") if t]
            rows.append(["" if i else GAP_LABELS.get(gap, gap) or "other", r["name"], _count(r["count"]),
                         _count(r["repos"]), _count(len(tools))])  # fmt: skip
    unknown = [r["name"] for r in rows_in if r["kind"] == "unknown" and _int(r["count"])]
    if unknown:
        rows.append(["no family", ", ".join(unknown),
                     *_behind([r for r in items if _false(r.get("registry")) and r["unit"] in unknown])])  # fmt: skip
    rows += [MIDRULE, ["all", "", *_behind(items)]]
    return Table(f"{NORMALIZATION.slug}_registry", ["items-run<i>.csv", "registry-run<i>.csv"], "llrrr",
                 ["Kind of addition", "Family", "Items", "Repositories", "Tools"], rows)  # fmt: skip


def normalization_tools(vocab: list[dict], items: list[dict], names: dict[str, str]) -> Table | None:
    """What normalization meets per tool (vocab.csv, items-run<i>.csv): the distinct identities its mapped names
    stand for, the distinct spellings behind them and their ratio, then its items and the share of them that rest on
    a family added to the registry. The last row counts over all tools: an identity once, and a spelling once per
    identity."""
    spelled = spellings_by_tool(vocab)
    if not spelled or not items:
        return None
    by_tool: dict[str, list[dict]] = defaultdict(list)
    for r in items:
        by_tool[r["tool"]].append(r)

    def row(label, idents: dict[str, set[str]], rs: list[dict]) -> list:
        spellings = sum(len(raws) for raws in idents.values())
        off = sum(_false(r.get("registry")) for r in rs)
        return [label, _count(len(idents)) if idents else DASH, _count(spellings) if idents else DASH,
                _number(spellings / len(idents), 2) if idents else DASH,
                _count(len(rs)) if rs else DASH, _ratio(off, len(rs))]  # fmt: skip

    rows: list = [row(_badge(names.get(t, t)), spelled.get(t, {}), by_tool.get(t, []))
                  for t in _order(set(spelled) | set(by_tool), names)]  # fmt: skip
    across: dict[str, set[str]] = defaultdict(set)
    for idents in spelled.values():
        for ident, raws in idents.items():
            across[ident] |= raws
    rows += [MIDRULE, row("all", across, items)]
    return Table(f"{NORMALIZATION.slug}_tools", ["vocab.csv", "items-run<i>.csv"], "lrrrrc",
                 ["Tool", "Identities", "Spellings", "Per identity", "Items", "Off registry"], rows)  # fmt: skip


# ----- Normalization: the ladder as a chart -----

# The levels in the paper's words, as the legend names them.
LADDER_LEGEND = {"L0": "identical names", "L1": "case and separators", "L2": "standard names and aliases",
                 "L3": "composite names", "L4": "tool-specific readers"}  # fmt: skip
# One fill per level, as HTML colors: what is there verbatim in a light gray, what each further level adds in the
# colors of the rainbow, in its order (red, yellow, green, blue). The red is darker and the green lighter than their
# neighbors in the rainbow, so that the two also differ for a reader with a red-green deficiency: every pair of the
# five is 9 or more apart in OKLab under the common color-vision deficiencies and 18 or more with full color vision.
# In grayscale print every pair is 12 or more L* apart.
LADDER_FILLS = ["EDEDED", "DC5460", "F6C445", "62BE8E", "2E5A9E"]
# A chart's text: the paper's own font at the size of its tables and captions.
CHART_FONT = r"\small"
CHART_TICKS = tuple(i / 10 for i in range(11))  # labeled, each with a grid line
CHART_MINOR_TICKS = tuple(i / 20 for i in range(1, 20, 2))  # short marks halfway between them
LADDER_AXIS = "Share of confirmed items"


@dataclass
class Figure:
    """A chart as a TikZ picture of exactly the text width (the file is `fig_<name>.tex`), drawn in pt: `lines` are
    the picture's commands, `height` its height in pt."""

    name: str
    sources: list[str]
    height: float
    lines: list[str]
    font: str = ""  # the font of every text in the picture, the surroundings' when empty

    def render(self, experiment: str) -> str:
        comment = [
            f"% fig_{self.name}.tex from {experiment} ({', '.join(self.sources)}), written by `analysis report`: "
            "do not edit, rerun it.",
            f"% A TikZ picture of {TEXTWIDTH_PT:.0f} pt by {self.height:.0f} pt, to be input unscaled: the figure "
            "environment, its caption and its label sit in the paper (svjour3 smallextended, \\small). It needs tikz, "
            "siunitx and the paper's \\tool macro.",
        ]
        picture = [
            r"\begin{tikzpicture}[x=1pt,y=1pt,inner sep=0pt,outer sep=0pt,line cap=butt,line join=miter,"
            rf"every node/.style={{font={self.font}}}]",
            rf"	\useasboundingbox (0,0) rectangle ({TEXTWIDTH_PT:.0f},{_pt(self.height)});",
            *("\t" + line for line in self.lines),
            r"\end{tikzpicture}",
        ]
        return "\n".join(comment + picture) + "\n"


def _pt(v: float) -> str:
    """A length in pt with two decimals at most, without trailing zeros."""
    return f"{v:.2f}".rstrip("0").rstrip(".")


@dataclass
class Bar:
    """One bar of a chart: its label left of the axis, where each of its segments ends on the axis (one end per fill,
    never decreasing: a segment without width is not drawn), the cell of the column at the right edge, what is
    printed behind the bar (nothing when empty), and whether a dashed line sets it off from the bars above (the
    summary bar, or a bar of another kind). The cell at the right edge is the bar's base, a count in parentheses.
    `inside`: one text per segment, printed in the segment where it fits (an empty one is not printed)."""

    label: str
    ends: list[float]
    count: str
    behind: str = ""
    summary: bool = False
    inside: tuple[str, ...] = ()


def _ink(fill: str) -> str:
    """The text color that reads on a fill (an HTML color): white or black, whichever has the higher contrast."""
    channels = [int(fill[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return "white" if 1.05 / (luminance + 0.05) > (luminance + 0.05) / 0.05 else "black"


def _bar_chart(name: str, sources: list[str], bars: list[Bar], legend: list[str], fills: list[str],
               axis: str, beside: list[Bar] = (), legend_title: str = "") -> Figure:  # fmt: skip
    """Horizontal stacked bars on an axis from 0 to 1, the look of every chart: a legend centered above the bars with
    a swatch per fill (no legend without entries), every segment and swatch with a black edge, a left and a lower
    axis line and a light grid behind the bars, with a labeled tick at every tenth and a short one halfway, so that a
    segment's ends can be read off the axis. Each bar's count stands at the right edge, without a title. The text is
    set in the paper's font at the size of its tables. `beside`: the bars of a chart the paper sets above or below
    this one, whose labels and counts make room here too, so the axes of the two start and end at the same place.
    With a `legend_title` the legend is one strip instead: the title, then the swatches side by side in the order of
    the fills, each with its entry inside it, as a scale of an ordered quantity is read. Bars with a text inside
    their segments (`Bar.inside`) are higher, so that a line of text fits, and each text takes the color that reads
    on its fill."""
    bar_h, pitch, gap_all, swatch_w, swatch_h, edge = 5.8, 9.6, 5.0, 10.0, 5.4, 0.5
    if any(bar.inside for bar in bars):
        bar_h, pitch = 8.2, 11.6

    def ink(i: int) -> str:
        """The option that sets a text on fill `i` in white, nothing where black reads better."""
        return ",text=white" if _ink(fills[i]) == "white" else ""

    label_w = max(_width(bar.label) for bar in [*bars, *beside])
    x0 = label_w + 7.0  # the left axis line, where the bars start
    column_w = max(_width(bar.count) for bar in [*bars, *beside])  # the counts at the right edge
    behind = _glyphs("0.00") + 5.0 if any(bar.behind for bar in bars) else 0.0  # room for the print behind a bar
    x1 = TEXTWIDTH_PT - column_w - 6.0 - behind  # where a share of 1 ends
    scale = x1 - x0
    # The legend, centered above the bars with its entries in columns: as many columns as fit the width.
    widths = [swatch_w + 3.5 + _glyphs(text) * GLYPH_MARGIN for text in legend]
    columns, columns_w = 0, []
    for columns in range(len(legend), 0, -1):
        columns_w = [max(widths[c::columns]) for c in range(columns)]
        if sum(columns_w) + 14.0 * (columns - 1) <= TEXTWIDTH_PT:
            break
    left = (TEXTWIDTH_PT - sum(columns_w) - 14.0 * (columns - 1)) / 2
    starts = [left + sum(columns_w[:c]) + 14.0 * c for c in range(columns)]
    entries = [(starts[i % columns], i // columns, i, text) for i, text in enumerate(legend)]
    legend_h = (entries[-1][1] + 1) * 9.6 + 3.0 if entries else 0.0  # with the space below it
    cell_w, cell_h = 11.0, 8.2  # a swatch of the strip, as high as a bar with text inside
    if legend_title:
        entries, legend_h = [], 1.8 + cell_h + 5.4
    axis_h = 20.5  # the ticks, their labels and the axis label below the bars
    plot_h = len(bars) * pitch + (gap_all if any(bar.summary for bar in bars) else 0.0) + 3.0
    height = legend_h + plot_h + axis_h
    top, floor = height - legend_h, axis_h  # the upper edge of the plot and its lower axis line

    def box(i: int, xa: float, ya: float, xb: float, yb: float) -> str:
        """A filled rectangle with a black edge, the look of every bar segment and legend swatch."""
        return (rf"\filldraw[fill=bar{i},draw=black,line width={edge}pt] ({_pt(xa)},{_pt(ya)}) rectangle "
                rf"({_pt(xb)},{_pt(yb)});")  # fmt: skip

    out = [rf"\definecolor{{bar{i}}}{{HTML}}{{{fill}}}" for i, fill in enumerate(fills)]
    for x, r, i, text in entries:
        y = height - r * 9.6 - 7.0  # the baseline of the row
        out.append(box(i, x, y - 0.2, x + swatch_w, y - 0.2 + swatch_h))
        out.append(rf"\node[anchor=base west] at ({_pt(x + swatch_w + 3.5)},{_pt(y)}) {{{_tex(text)}}};")
    if legend_title:
        title_w = _glyphs(legend_title) * GLYPH_MARGIN
        x = (TEXTWIDTH_PT - title_w - 6.0 - cell_w * len(legend)) / 2
        y = height - 1.8 - cell_h / 2 - 2.6  # the baseline that centers a line of text on the strip
        out.append(rf"\node[anchor=base west] at ({_pt(x)},{_pt(y)}) {{{_tex(legend_title)}}};")
        for i, text in enumerate(legend):
            xa = x + title_w + 6.0 + i * cell_w
            out.append(box(i, xa, y + 2.6 - cell_h / 2, xa + cell_w, y + 2.6 + cell_h / 2))
            out.append(rf"\node[anchor=base{ink(i)}] at ({_pt(xa + cell_w / 2)},{_pt(y)}) {{{_tex(text)}}};")
    for tick in CHART_TICKS:  # the grid behind the bars, the ticks and their labels below them
        x = x0 + tick * scale
        if tick:
            out.append(rf"\draw[black!13,line width=0.5pt] ({_pt(x)},{_pt(floor)}) -- ({_pt(x)},{_pt(top)});")
        out.append(rf"\draw[line width=0.5pt] ({_pt(x)},{_pt(floor)}) -- ({_pt(x)},{_pt(floor - 2.5)});")
        out.append(rf"\node[anchor=base] at ({_pt(x)},{_pt(floor - 9.8)}) {{{fixed(tick, 1)}}};")
    for tick in CHART_MINOR_TICKS:
        x = x0 + tick * scale
        out.append(rf"\draw[line width=0.4pt] ({_pt(x)},{_pt(floor)}) -- ({_pt(x)},{_pt(floor - 1.5)});")
    out.append(rf"\node[anchor=base] at ({_pt(x0 + scale / 2)},2.0) {{{_tex(axis)}}};")
    y = top - 1.5
    for bar in bars:
        if bar.summary:  # a little space and a dashed line set the summary bar off
            start = x0 - 5.5 - _width(bar.label)  # from where its label begins to the counts at the right edge
            out.append(rf"\draw[line width=0.4pt,dash pattern=on 2pt off 1.5pt] ({_pt(start)},{_pt(y - gap_all / 2)}) "
                       rf"-- ({_pt(TEXTWIDTH_PT)},{_pt(y - gap_all / 2)});")  # fmt: skip
            y -= gap_all
        low, high, mid = y - (pitch + bar_h) / 2, y - (pitch - bar_h) / 2, y - pitch / 2
        base = mid - 2.6  # the baseline that centers a line of text on the bar
        out.append(rf"\draw[line width=0.5pt] ({_pt(x0)},{_pt(mid)}) -- ({_pt(x0 - 2.5)},{_pt(mid)});")
        gap = 4.0 if r"\tool{" in bar.label else 5.5  # a badge has its own margin
        out.append(rf"\node[anchor=base east] at ({_pt(x0 - gap)},{_pt(base)}) {{{_tex(bar.label)}}};")
        reached = 0.0
        for i, end in enumerate(bar.ends):
            if end > reached:
                out.append(box(i, x0 + reached * scale, low, x0 + end * scale, high))
                text = bar.inside[i] if i < len(bar.inside) else ""
                if text and (end - reached) * scale >= _glyphs(text) + 3.0:  # with 1.5 pt of the fill on each side
                    out.append(rf"\node[anchor=base{ink(i)}] at ({_pt(x0 + (reached + end) / 2 * scale)},{_pt(base)}) "
                               rf"{{{_tex(text)}}};")  # fmt: skip
                reached = end
        out.append(rf"\node[anchor=base east] at ({_pt(TEXTWIDTH_PT)},{_pt(base)}) {{{_tex(bar.count)}}};")
        if bar.behind:  # on white where it stands on a grid line
            out.append(rf"\node[anchor=base west,fill=white,inner xsep=1.5pt,inner ysep=0.6pt] at "
                       rf"({_pt(x0 + reached * scale + 2.0)},{_pt(base)}) {{{_tex(bar.behind)}}};")  # fmt: skip
        y -= pitch
    corner = f"({_pt(x0)},{_pt(floor)})"  # the two axis lines, over the bars' edges
    out.append(rf"\draw[line width=0.6pt] ({_pt(x0)},{_pt(top)}) -- {corner} -- ({_pt(x1)},{_pt(floor)});")
    return Figure(name, sources, height, out, CHART_FONT)


def _in_parentheses(count) -> Tex:
    """A bar's base at the right edge of a chart: the count in parentheses."""
    cell = _count(count)
    return Tex(f"({cell})", f"({cell.plain})")


def _summary_label(text: str) -> Tex:
    """The label of a chart's summary bar, in bold."""
    return Tex(r"\textbf{" + _tex(text) + "}", text, _glyphs(text) * 1.08)


def ladder_chart(levels: list[dict], names: dict[str, str]) -> Figure | None:
    """The agreement ladder as a chart (levels-run<i>.csv, algorithm), the numbers of the ladder table: one bar per
    tool in the order of the tables, under its name in the paper's badge, and one for all tools. A bar's first
    segment is the share of the tool's items that another voter group also reports at the first level, each further
    segment what the next level adds (a level only adds matches), so the bar ends at the share of the last level,
    which is printed behind it. The count in parentheses at the right gives the items the shares are of."""
    rows_in = [r for r in levels if r.get("dimension", "algorithm") == "algorithm"]
    by = {(r["tool"], r["level"]): _float(r.get("share")) for r in rows_in}
    counted = {(r["tool"], r["level"]): r.get("items") for r in rows_in}
    lvls = [lv for lv in LEVEL_ORDER if any(level == lv for _, level in by)]
    tools = [t for t in _order({r["tool"] for r in rows_in if r["tool"] != "all"}, names)
             if all(by.get((t, lv)) is not None for lv in lvls)]  # fmt: skip
    if not tools or len(lvls) != len(LADDER_FILLS):
        return None

    def bar(label: str, tool: str, summary: bool = False) -> Bar:
        ends, reached = [], 0.0
        for lv in lvls:
            reached = max(by[(tool, lv)], reached)
            ends.append(reached)
        return Bar(label, ends, _in_parentheses(counted.get((tool, lvls[0]))), _share(by[(tool, lvls[-1])]), summary)

    bars = [bar(_badge(names.get(t, t)), t) for t in tools]
    if all(by.get(("all", lv)) is not None for lv in lvls):
        bars.append(bar(_summary_label("all tools"), "all", summary=True))
    legend = [f"{lv}: {LADDER_LEGEND[lv]}" for lv in lvls]
    return _bar_chart(f"{NORMALIZATION.slug}_ladder", ["levels-run<i>.csv"], bars, legend, LADDER_FILLS, LADDER_AXIS)


# ----- Agreement -----


def ladder(levels: list[dict], names: dict[str, str]) -> Table | None:
    """The agreement ladder (levels-run<i>.csv, algorithm): per tool its items and the share another voter group also
    reports at each level, the gain from the first level to the last, and all voters pooled."""
    rows_in = [r for r in levels if r.get("dimension", "algorithm") == "algorithm"]
    if not rows_in:
        return None
    order = {lv: i for i, lv in enumerate(LEVEL_ORDER)}
    lvls = sorted({r["level"] for r in rows_in}, key=lambda lv: (order.get(lv, len(order)), lv))
    by = {(r["tool"], r["level"]): r for r in rows_in}

    def row(label, tool: str) -> list:
        shares = [_float(by.get((tool, lv), {}).get("share")) for lv in lvls]
        gain = signed(shares[-1] - shares[0], 2) if shares[0] is not None and shares[-1] is not None else DASH
        return [label, _count(by.get((tool, lvls[0]), {}).get("items")), *(_share(s) for s in shares), gain]

    tools = _order({r["tool"] for r in rows_in if r["tool"] != "all"}, names)
    rows = [row(_badge(names.get(t, t)), t) for t in tools]
    if any(r["tool"] == "all" for r in rows_in):
        rows += [MIDRULE, row("all tools", "all")]
    gain = Tex(rf"{lvls[0]}$\to${lvls[-1]}", pt=_glyphs(lvls[0] + lvls[-1]) + 8.0)  # the arrow is 8 pt
    header = ["Tool", "Items", *lvls, gain]
    return Table(f"{AGREEMENT.slug}_ladder", ["levels-run<i>.csv"], "lr" + "c" * (len(header) - 2), header, rows)


# matchlevels-run<i>.csv holds the exact matcher's rows, the only matcher of the paper's tables;
# the `_raqun` tables put RaQuN's rows (matchlevels-raqun-run<i>.csv, `--raqun`) next to them, as the cross-check.
MATCHERS = {"exact": "exact", "raqun": "RaQuN"}  # matchlevels `matcher`, as the `_raqun` tables name them
K_HEADER = [*(Tex(f"$k={i}$", pt=18.0) for i in (1, 2, 3)), Tex(r"$k\geq 4$", pt=18.0)]  # math: $k\geq 4$ is 17.5 pt


def _by_level(match: list[dict]) -> list[dict]:
    """A matcher's matchlevels rows in the order of the levels."""
    order = {lv: i for i, lv in enumerate(LEVEL_ORDER)}
    return sorted(match, key=lambda r: order.get(r["level"], len(order)))


# An algorithm by the number of tools that report it (summary_rqs.SUPPORT_BUCKETS), as the legend and the table name it.
SUPPORT_LEGEND = ["1 tool", "2 tools", "3 tools", "4 or more tools"]
# The algorithms only one tool reports in the ladder chart's light gray, the others in three of its colors.
SUPPORT_FILLS = [LADDER_FILLS[0], *LADDER_FILLS[2:]]
# The bars count algorithms, and the axis names the one CycloneDX asset type they come from.
SUPPORT_AXIS = "Share of algorithms (cryptographic asset type ``algorithm'')"


def _ran(runs: list[dict], run: int) -> dict[str, set[str]]:
    """Per language the tools that ran on its repositories (runs.csv): every tool with a scan there that is not
    recorded as unsupported, whatever the scan's outcome."""
    ran: dict[str, set[str]] = defaultdict(set)
    for r in runs:
        if _int(r.get("run")) == run and (r.get("variant") or "original") == "original":
            if r.get("status") != "unsupported":
                ran[_language(r.get("language") or "")].add(r["tool"])
    return ran


def _support(groups: list[dict], runs: list[dict], run: int) -> list[tuple[str, int, int, list[int]]]:
    """Per paper language and then for all of them (`all`): the tools that ran on its repositories, its algorithms at
    the scoring level and how many of them 1, 2, 3 and 4 or more tools report (groups-exact-run<i>.csv, runs.csv)."""
    ran = _ran(runs, run)
    by_lang = {label: support_counts(rows) for label, rows in support_by_language(groups)}
    langs = _paper_languages(label for label in by_lang if label != "all")
    out = [(lang, len(ran.get(lang, ())), *by_lang[lang.lower()][:2]) for lang in langs]
    if "all" in by_lang and by_lang["all"][0]:
        out.append(("all", len(set().union(*ran.values())) if ran else 0, *by_lang["all"][:2]))
    return [row for row in out if row[2]]


def _support_bars(groups: list[dict], runs: list[dict], run: int) -> list[Bar]:
    bars = []
    for label, tools, n, counts in _support(groups, runs, run):
        ends = [sum(counts[: i + 1]) / n for i in range(len(counts))]
        text = _summary_label(label) if label == "all" else f"{label} ({tools} tool{'s' if tools != 1 else ''})"
        bars.append(Bar(text, ends, _in_parentheses(n), summary=label == "all"))
    return bars


def support_chart(groups: list[dict], runs: list[dict], match: list[dict] = (), run: int = 1) -> Figure | None:
    """The algorithms by the number of tools that report them, as a chart (groups-exact-run<i>.csv at the scoring
    level, runs.csv): one bar per paper language, labeled with the tools that ran on it, and one for all languages.
    A bar is all of the language's algorithms, split into those 1, 2, 3 and 4 or more tools report. The count in
    parentheses at the right gives the algorithms. Its axis starts and ends where the details chart's does (`match`,
    matchlevels-run<i>.csv), since the paper sets the two one above the other."""
    bars = _support_bars(groups, runs, run)
    if not bars:
        return None
    return _bar_chart(f"{AGREEMENT.slug}_support", ["groups-exact-run<i>.csv", "runs.csv"], bars, SUPPORT_LEGEND,
                      SUPPORT_FILLS, SUPPORT_AXIS, _details_bars(match))  # fmt: skip


# The fills of the full support chart, one per number of tools: one blue from light to dark, 10 L* apart from step
# to step (93 for one tool, 22 for eight), so that the order also reads in grayscale print.
SUPPORT_RAMP = ["E0ECFC", "B4D1F6", "8EB5E8", "6A9AD7", "497FC3", "2C65AA", "184C89", "0B3564"]
SUPPORT_SCALE = "Number of tools that report the algorithm"


def _ramp(steps: int) -> list[str]:
    """`steps` fills from the lightest to the darkest of `SUPPORT_RAMP`: the ramp itself when it has as many, else
    colors mixed between its neighbors at even distances."""
    if steps == len(SUPPORT_RAMP):
        return list(SUPPORT_RAMP)
    rgb = [[int(c[i : i + 2], 16) for i in (0, 2, 4)] for c in SUPPORT_RAMP]
    fills = []
    for step in range(steps):
        at = step * (len(rgb) - 1) / max(steps - 1, 1)
        k = min(int(at), len(rgb) - 2)
        fills.append("".join(f"{round(a + (b - a) * (at - k)):02X}" for a, b in zip(rgb[k], rgb[k + 1], strict=True)))
    return fills


def support_full_chart(groups: list[dict], runs: list[dict], match: list[dict] = (), run: int = 1) -> Figure | None:
    """The support chart with one segment per number of tools (groups-exact-run<i>.csv at the scoring level,
    runs.csv): the same bars, labels and counts, each bar split into the algorithms exactly 1, 2, 3 ... tools report,
    up to the tools that ran on the language. The fill gets darker with the number of tools and means the same in
    every bar, so a language's bar ends at the shade of its number of tools. A segment's share is printed inside it
    where it fits. The legend is the scale of the fills. Its axis starts and ends where the details chart's does."""
    ran = _ran(runs, run)
    by_lang = dict(support_by_language(groups))
    labels = [label for label, *_ in _support(groups, runs, run)]  # the languages, then `all`
    rows = [(bar, support_by_tools(by_lang.get(label.lower(), [])))
            for bar, label in zip(_support_bars(groups, runs, run), labels, strict=True)]  # fmt: skip
    if not rows:
        return None
    steps = max([len(tools) for tools in ran.values()] + [k for _, by in rows for k in by])
    bars = []
    for bar, by in rows:
        n = sum(by.values())
        ends = [sum(c for k, c in by.items() if k <= step) / n for step in range(1, steps + 1)]
        shares = tuple(fixed(by[step] / n, 2) if by.get(step) else "" for step in range(1, steps + 1))
        bars.append(Bar(bar.label, ends, bar.count, summary=bar.summary, inside=shares))
    return _bar_chart(f"{AGREEMENT.slug}_support_full", ["groups-exact-run<i>.csv", "runs.csv"], bars,
                      [str(step) for step in range(1, steps + 1)], _ramp(steps), SUPPORT_AXIS, _details_bars(match),
                      SUPPORT_SCALE)  # fmt: skip


def support(groups: list[dict], runs: list[dict], run: int = 1) -> Table | None:
    """The numbers of the support chart (groups-exact-run<i>.csv at the scoring level, runs.csv): per paper language
    and for all of them the tools that ran, the algorithms, and the shares of them that 1, 2, 3 and 4 or more tools
    report."""
    rows_in = _support(groups, runs, run)
    if not rows_in:
        return None
    rows: list = []
    for label, tools, n, counts in rows_in:
        if label == "all" and rows:
            rows.append(MIDRULE)
        rows.append([label, _count(tools), _count(n), *(_ratio(c, n) for c in counts)])
    header = ["Language", "Tools", "Algorithms", "1 tool", "2 tools", "3 tools", "4 or more"]
    return Table(f"{AGREEMENT.slug}_support", ["groups-exact-run<i>.csv", "runs.csv"], "lrrcccc", header, rows)


CONFIRMED = Tex(r"confirmed [95\,\% CI]", "confirmed [95 % CI]")  # a rate with its bootstrap interval, under a group


def agreement_tools(scores: list[dict], names: dict[str, str]) -> Table | None:
    """Agreement per tool, in one table (score-run<i>.csv): the repositories in which it reports algorithms, its
    algorithm items with the confirmation rate and the majority coverage, and its call sites with their confirmation
    rate. Each rate is the mean of the per-repository rates, with its bootstrap interval. The repositories are those
    of the algorithm items: a tool can report an algorithm without a call site, so its call sites may come from fewer
    (the rates table of the call sites has their number). In the one order of every table: the paper makes no
    ranking claim from them. The rates and the coverage are centered, since their cells have one length, and the
    counts are set flush right."""
    by = {(r["dimension"], r["tool"]): r for r in scores}
    tools = _order({tool for dim, tool in by if dim == "algorithm"}, names)
    if not tools:
        return None

    def cells(row: dict | None, *columns: str) -> list:
        if not row:
            return [DASH] * (2 + len(columns))
        return [_count(row["items"]), _interval(row.get("rate"), row.get("ci_low"), row.get("ci_high")),
                *(_share(row.get(c)) for c in columns)]  # fmt: skip

    rows = [[_badge(names.get(t, t)), _count(by[("algorithm", t)].get("repos")),
             *cells(by[("algorithm", t)], "coverage"), *cells(by.get(("location", t)))] for t in tools]  # fmt: skip
    header = ["Tool", "Repos.", "count", CONFIRMED, "coverage", "count", CONFIRMED]
    return Table(f"{AGREEMENT.slug}_tools", ["score-run<i>.csv"], "lrrccrc", header, rows,
                 [(3, 5, "Algorithm items"), (6, 7, "Call sites")], scaled=True)  # fmt: skip


def _k_cells(r: dict) -> list:
    return [r["level"], _count(r["items"]), *(_ratio(r[c], r["items"]) for c in ("k1", "k2", "k3", "k4plus"))]


def kdist_raqun(match: list[dict], raqun: list[dict]) -> Table | None:
    """Items by the number of voter groups that report them, per level, with RaQuN's rows below the exact matcher's
    (matchlevels-run<i>.csv, matchlevels-raqun-run<i>.csv)."""
    if not match or not raqun:
        return None
    rows: list = []
    for matcher, rs in (("exact", match), ("raqun", raqun)):
        if rows:
            rows.append(MIDRULE)
        rows += [[MATCHERS[matcher] if i == 0 else "", *_k_cells(r)] for i, r in enumerate(_by_level(rs))]
    return Table(f"{AGREEMENT.slug}_k_raqun", ["matchlevels-run<i>.csv", "matchlevels-raqun-run<i>.csv"], "llrcccc",
                 ["Matcher", "Level", "Items", *K_HEADER], rows)  # fmt: skip


def _top(match: list[dict]) -> dict | None:
    """A matcher's row at the top level."""
    return next((r for r in match if r["level"] == LEVEL_ORDER[-1]), None)


def _dimension_label(d: str) -> str:
    """A dimension as the paper names it: the location is the call site."""
    return "call site" if d == "location" else d.replace("_", " ")


def _dimension_cells(row: dict, d: str) -> list:
    groups = _int(row.get(f"{d}_groups"))
    return [_count(groups), _share(row.get(f"{d}_agree"))] if groups else [DASH, DASH]


def dimensions(match: list[dict]) -> Table | None:
    """Agreement per dimension at the top level (matchlevels-run<i>.csv): the groups where at least two voter groups
    give the value, and the share where all of them give the same (for the location: all point at one call site)."""
    row = _top(match)
    if row is None:
        return None
    rows = [[_dimension_label(d), *_dimension_cells(row, d)] for d in MATCH_DIMS]
    return Table(f"{AGREEMENT.slug}_dimensions", ["matchlevels-run<i>.csv"], "lrc", ["Dimension", "Groups", "Agree"],
                 rows)  # fmt: skip


# One fill for every bar: a medium gray that is in no other chart, since a bar here is no class of theirs. In
# grayscale it lies between the two darkest fills of the support chart, which the paper sets above this one.
DETAILS_FILLS = ["808080"]
DETAILS_AXIS = "Share of algorithms on which the tools agree"


def _details_bars(match: list[dict]) -> list[Bar]:
    """One bar per dimension with compared groups, in the order of `MATCH_DIMS`: the share where all tools agree. The
    call site is set off from the dimensions of an algorithm's parameters."""
    row = _top(match)
    if row is None:
        return []
    bars = []
    for d in MATCH_DIMS:
        if groups := _int(row.get(f"{d}_groups")):
            share = _float(row.get(f"{d}_agree")) or 0.0
            bars.append(
                Bar(_dimension_label(d), [share], _in_parentheses(groups), summary=bool(bars) and d == "location")
            )
    return bars


def details_chart(match: list[dict], groups: list[dict] = (), runs: list[dict] = (), run: int = 1) -> Figure | None:
    """The numbers of `dimensions` as a chart (matchlevels-run<i>.csv at the top level): one bar per dimension, as long
    as the share of the algorithms on which all tools that give the value agree, and the call site below a dashed
    line. The count in parentheses at the right gives the algorithms compared, those where at least two tools give
    the value. Without a legend, since every bar shows the same share. Its axis starts and ends where the support
    chart's does (`groups`, `runs`), since the paper sets the two one above the other."""
    bars = _details_bars(match)
    if not bars:
        return None
    return _bar_chart(f"{AGREEMENT.slug}_details", ["matchlevels-run<i>.csv"], bars, [], DETAILS_FILLS, DETAILS_AXIS,
                      _support_bars(groups, runs, run))  # fmt: skip


def dimensions_raqun(match: list[dict], raqun: list[dict]) -> Table | None:
    """The same with RaQuN's groups next to the exact matcher's (matchlevels-raqun-run<i>.csv)."""
    tops = [_top(match), _top(raqun)]
    if None in tops:
        return None
    rows = [[_dimension_label(d), *(c for row in tops for c in _dimension_cells(row, d))] for d in MATCH_DIMS]
    groups = [(2 + 2 * i, 3 + 2 * i, name[:1].upper() + name[1:]) for i, name in enumerate(MATCHERS.values())]
    return Table(f"{AGREEMENT.slug}_dimensions_raqun", ["matchlevels-run<i>.csv", "matchlevels-raqun-run<i>.csv"],
                 "lrcrc", ["Dimension", *["groups", "agree"] * 2], rows, groups)  # fmt: skip


def rates(scores: list[dict], names: dict[str, str]) -> list[Table]:
    """The per-tool rates (score-run<i>.csv), one table per dimension: the repositories and items, the confirmation
    rate (the mean of the per-repository rates) with its bootstrap interval, exclusivity (the mean of the
    per-repository shares too) and majority coverage. In the one order of every table: the paper makes no ranking
    claim from them."""
    tables = []
    for dim in dict.fromkeys(r["dimension"] for r in scores):
        by = {r["tool"]: r for r in scores if r["dimension"] == dim}
        rows = [[_badge(names.get(t, t)), _count(by[t].get("repos")), _count(by[t]["items"]),
                 _interval(by[t].get("rate"), by[t].get("ci_low"), by[t].get("ci_high")),
                 _share(by[t].get("exclusivity")), _share(by[t].get("coverage"))]
                for t in _order(by, names)]  # fmt: skip
        header = ["Tool", "Repositories", "Items", Tex(r"Confirmation [95\,\% CI]", "Confirmation [95 % CI]"),
                  "Exclusivity", "Coverage"]  # fmt: skip
        if all(row[-1] == DASH for row in rows):  # no majority coverage in this dimension (the call sites)
            header, rows = header[:-1], [row[:-1] for row in rows]
        tables.append(Table(f"{AGREEMENT.slug}_rates_{dim}", ["score-run<i>.csv"], "lrrccc"[: len(header)], header,
                            rows))  # fmt: skip
    return tables


# ----- Detection -----


def _by_tool_language(scores: list[dict], names: dict[str, str], cells) -> list:
    """Rows per tool and language, the tool named on its first row, a little space between the tools."""
    langs = _paper_languages(s["language"] for s in scores)
    by = {(s["tool"], _language(s["language"])): s for s in scores}
    rows: list = []
    for tool in _order({s["tool"] for s in scores}, names):
        mine = [lang for lang in langs if (tool, lang) in by]
        if rows and mine:
            rows.append(SPACE)
        rows += [[_badge(names.get(tool, tool)) if i == 0 else "", lang, *cells(by[(tool, lang)])] for i, lang in
                 enumerate(mine)]  # fmt: skip
    return rows


def detection(scores: list[dict], names: dict[str, str]) -> Table | None:
    """Recall, precision and F1 on the injected items (mutation-scores.csv, all styles), per tool and language: the
    judged calls, recall on the inserted lines and F1 with their bootstrap intervals over repositories, precision over
    the injected calls and decoys."""
    rows_in = [s for s in scores if s.get("style") == "all"]
    if not rows_in:
        return None

    def cells(s: dict) -> list:
        return [_count(s.get("calls")), _interval(s.get("recall"), s.get("recall_low"), s.get("recall_high")),
                _share(s.get("precision")), _interval(s.get("f1"), s.get("f1_low"), s.get("f1_high"))]  # fmt: skip

    header = ["Tool", "Language", "Calls", Tex(r"Recall [95\,\% CI]", "Recall [95 % CI]"), "Precision",
              Tex(r"F1 [95\,\% CI]", "F1 [95 % CI]")]  # fmt: skip
    return Table(f"{DETECTION.slug}_scores", ["mutation-scores.csv"], "llrccc", header,
                 _by_tool_language(rows_in, names, cells))  # fmt: skip


def styles(scores: list[dict], names: dict[str, str]) -> Table | None:
    """Recall on the inserted lines per insertion style (mutation-scores.csv), per tool, the languages side by
    side."""
    rows_in = [s for s in scores if s.get("style") in STYLES]
    if not rows_in:
        return None
    langs = _paper_languages(s["language"] for s in rows_in)
    shown = [st for st in STYLES if any(s["style"] == st for s in rows_in)]
    by = {(s["tool"], _language(s["language"]), s["style"]): s for s in rows_in}
    rows = [[_badge(names.get(t, t)), *(_share(by[(t, lang, st)].get("recall")) if (t, lang, st) in by else DASH
                                for lang in langs for st in shown)]
            for t in _order({s["tool"] for s in rows_in}, names)]  # fmt: skip
    header = ["Tool", *[STYLES[st] for _ in langs for st in shown]]
    groups = [(2 + i * len(shown), 1 + (i + 1) * len(shown), lang) for i, lang in enumerate(langs)]
    return Table(f"{DETECTION.slug}_styles", ["mutation-scores.csv"], "l" + "c" * (len(header) - 1), header, rows,
                 groups)  # fmt: skip


def offedit(scores: list[dict], names: dict[str, str]) -> Table | None:
    """Changes off the edit (mutation-scores.csv, all styles), per tool and language: the judged mutants, those whose
    report has something new outside the inserted lines and their share, and the median new identities and sites
    among them."""
    rows_in = [s for s in scores if s.get("style") == "all" and s.get("offedit_share") not in (None, "")]
    if not rows_in:
        return None

    def cells(s: dict) -> list:
        return [_count(_int(s.get("calls")) + _int(s.get("decoys"))), _count(s.get("offedit_mutants")),
                _share(s.get("offedit_share")), _number(s.get("extra_units_median")),
                _number(s.get("extra_sites_median"))]  # fmt: skip

    header = ["Tool", "Language", "Mutants", _head("With", "changes"), "Share", _head("Extra", "identities"),
              _head("Extra", "sites")]  # fmt: skip
    return Table(f"{DETECTION.slug}_offedit", ["mutation-scores.csv"], "llrrcrr", header,
                 _by_tool_language(rows_in, names, cells))  # fmt: skip


# ----- all of them -----


def _spec(analysis_dir: Path) -> dict:
    """The experiment's record next to the analysis folder (`_experiment.yaml`), empty without one."""
    spec_file = spec_path(analysis_dir.parent)
    return (yaml.safe_load(spec_file.read_text(encoding="utf-8")) if spec_file.exists() else None) or {}


def build(analysis_dir: Path, *, run: int = 1) -> list[Table]:
    """Every table the folder's CSVs and its experiment's record have data for, in the paper's order."""
    analysis_dir = Path(analysis_dir)

    def rows(name: str) -> list[dict]:
        return read_csv(analysis_dir / name.format(i=run))

    names = _names(rows("tools.csv"))
    match, raqun = rows("matchlevels-run{i}.csv"), rows("matchlevels-raqun-run{i}.csv")
    mscores = rows("mutation-scores.csv")
    tables = [
        candidates(rows("tools.csv"), _spec(analysis_dir.parent.parent / CORPUS_EXPERIMENT / analysis_dir.name)),
        decoys(load_catalog("java").decoys),
        bar(rows("micro-run{i}.csv"), rows("traceability-run{i}.csv"), names),
        corpus(_spec(analysis_dir)),
        overview(rows("runs.csv"), rows("units-run{i}.csv"), names, run),
        cost(rows("runtime.csv"), names),
        checks(
            rows("schema-run{i}.csv"),
            rows("sources-run{i}.csv"),
            rows("units-run{i}.csv"),
            rows("traceability-run{i}.csv"),
            names,
        ),
        registry(rows("registry-run{i}.csv"), rows("items-run{i}.csv")),
        normalization_tools(rows("vocab.csv"), rows("items-run{i}.csv"), names),
        ladder(rows("levels-run{i}.csv"), names),
        kdist_raqun(match, raqun),
        dimensions(match),
        dimensions_raqun(match, raqun),
        agreement_tools(rows("score-run{i}.csv"), names),
        support(rows("groups-exact-run{i}.csv"), rows("runs.csv"), run),
        *rates(rows("score-run{i}.csv"), names),
        detection(mscores, names),
        styles(mscores, names),
        offedit(mscores, names),
    ]
    for t in tables:
        if t is not None:
            t.sources = [s.replace("<i>", str(run)) for s in t.sources]
    return [t for t in tables if t is not None]


def charts(analysis_dir: Path, *, run: int = 1) -> list[Figure]:
    """Every chart the folder's CSVs have data for."""

    def rows(name: str) -> list[dict]:
        return read_csv(Path(analysis_dir) / name.format(i=run))

    groups, runs, match = rows("groups-exact-run{i}.csv"), rows("runs.csv"), rows("matchlevels-run{i}.csv")
    figures = [
        ladder_chart(rows("levels-run{i}.csv"), _names(rows("tools.csv"))),
        support_chart(groups, runs, match, run),
        support_full_chart(groups, runs, match, run),
        details_chart(match, groups, runs, run),
    ]
    for f in figures:
        if f is not None:
            f.sources = [s.replace("<i>", str(run)) for s in f.sources]
    return [f for f in figures if f is not None]


def write(analysis_dir: Path, *, run: int = 1) -> list[Table]:
    """Write every table and the list of repositories into `<analysis_dir>/latex/`, replacing the files written
    before; returns the tables, so a caller can warn about one wider than the text (`Table.width`)."""
    analysis_dir = Path(analysis_dir)
    out = analysis_dir / LATEX_DIR
    out.mkdir(exist_ok=True)
    for old in [*out.glob("tab_*.tex"), *out.glob("fig_*.tex")]:
        old.unlink()
    spec = _spec(analysis_dir)
    experiment = spec.get("name") or analysis_dir.parent.name
    tables = build(analysis_dir, run=run)
    for item in [*tables, repositories(spec)]:
        if item is not None:
            (out / f"tab_{item.name}.tex").write_text(item.render(experiment), encoding="utf-8")
    for chart in charts(analysis_dir, run=run):
        (out / f"fig_{chart.name}.tex").write_text(chart.render(experiment), encoding="utf-8")
    latex_values.write(analysis_dir, out, run=run)  # the key numbers as macros, next to the tables
    return tables


def too_wide(tables: list[Table]) -> list[str]:
    """A warning for each table whose estimated width is above the text width, unless the paper scales it."""
    return [f"tab_{t.name}.tex is about {w:.0f} pt wide, above the {TEXTWIDTH_PT:.0f} pt text width"
            for t in tables if not t.scaled and (w := t.width()) > TEXTWIDTH_PT]  # fmt: skip


if __name__ == "__main__":  # rebuild from an exported folder: python -m analysis.latex <exp>/_ANALYSIS [run]
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("_ANALYSIS")
    written = write(target, run=int(sys.argv[2]) if len(sys.argv) > 2 else 1)
    macros = sorted((target / LATEX_DIR).glob(f"{latex_values.FILE_PREFIX}*.tex"))
    print(f"{len(written)} tables in {target / LATEX_DIR}")
    for macro_file in macros:
        print(f"the key numbers as macros: {macro_file.name}")
    for warning in too_wide(written):
        print(f"warning: {warning}", file=sys.stderr)
