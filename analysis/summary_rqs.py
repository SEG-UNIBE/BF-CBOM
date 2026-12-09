"""The sections of _SUMMARY.md that answer the research questions (analysis/rqs.py), Content to Detection, then
run-to-run stability, LLM usage and RaQuN's cross-check, rendered from the CSVs `analysis report` writes. summary.py
puts them in order, the blocks they are built from are in summary_blocks.py. A question is named through
analysis/rqs.py (`AGREEMENT.id`), never by a number written here.
"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable

from .rqs import AGREEMENT, CONTENT, DETECTION, NORMALIZATION, RAQUN, RAQUN_NOTE, STABILITY, STABILITY_NOTE
from .score import BOOTSTRAP_SAMPLES
from .summary_blocks import (
    CAVEAT,
    LEVEL_ORDER,
    LIST,
    OK,
    _background,
    _bullets,
    _check,
    _columns,
    _cores,
    _count,
    _details,
    _example,
    _false,
    _float,
    _gib,
    _int,
    _lang_key,
    _link,
    _n,
    _num,
    _pct,
    _text,
    _true,
    fixed,
    md_table,
    signed,
)
from .tables import LOCATION_KINDS, RUNTIME_BOOTSTRAP, RUNTIME_MIN_REPOS

RESOLUTION_SHOWN = ["mapped", "ambiguous", "api", "non-crypto", "undefined"]  # analysis/normalize/engine.RESOLUTIONS


COVERAGE_SHOWN = ["key_size", "mode", "padding", "curve", "digest"]


# ----- Content -----


ASSET_TYPES = ("algorithm", "certificate", "protocol", "related-crypto-material")  # CycloneDX assetType, its order


ASSET_KINDS = [  # runs.csv column -> table header, in the order of the Content table
    ("algorithm_assets", "algorithm"),
    ("certificate_assets", "certificate"),
    ("protocol_assets", "protocol"),
    ("material_assets", "related-crypto-material"),
    ("other_assets", "other"),
]


def _asset_types(values: Iterable[str]) -> list[str]:
    """The asset types among `values`: CycloneDX's four in the standard's order, then any other value."""
    present = set(values)
    return [t for t in ASSET_TYPES if t in present] + sorted(present - set(ASSET_TYPES))


def _asset_type_heading(at: str) -> list[str]:
    note = "" if at in ASSET_TYPES else " (none of CycloneDX's four)"
    return [f"#### Asset type `{at}`{note}", ""]


def _reported(rows: list[dict], run: int) -> list[str]:
    """Content before any normalization: what each tool wrote into its CBOMs (one repetition, original variants), and
    the crypto asset count of every (repo, tool) pair."""
    rows = [r for r in rows if _int(r.get("run")) == run and (r.get("variant") or "original") == "original"]
    if not rows:
        return []
    ok = [r for r in rows if r["status"] == "ok" and r.get("crypto_assets") not in (None, "")]
    tools = sorted({r["tool"] for r in rows})
    table = []
    for tool in tools:
        rs = [r for r in ok if r["tool"] == tool]
        failed = sum(r["tool"] == tool and r["status"] not in ("ok", "unsupported") for r in rows)
        if not rs:
            table.append([tool, 0, "", failed] + [""] * (len(ASSET_KINDS) + 5))
            continue
        crypto = sum(_int(r["crypto_assets"]) for r in rs)
        with_file = sum(_int(r.get("located_file_assets")) for r in rs)
        with_line = sum(_int(r.get("located_line_assets")) for r in rs)
        counts = [_int(r["crypto_assets"]) for r in rs]
        table.append(
            [tool, len(rs), sum(c == 0 for c in counts), failed, sum(_int(r.get("components")) for r in rs), crypto]
            + [sum(_int(r.get(col)) for r in rs) for col, _ in ASSET_KINDS]
            + [f"{fixed(statistics.median(counts), 0)}"]
            + [_pct(with_file / crypto) if crypto else "", _pct(with_line / crypto) if crypto else ""]
        )
    lines = ["### What the tools report, as written", ""]
    lines += _text(
        "What each tool wrote into its CBOMs, counted as written, before any normalization (original variants, ok "
        "runs only).",
        "One row per tool, summed over the repositories.",
        f"Asset counts follow each tool's packaging, so they compare output formats, not findings, which "
        f"{_link('Units per tool')} counts in items.",
    )
    header = ["tool", "repos ok", "empty", "failed", "components", "crypto assets", *[h for _, h in ASSET_KINDS],
              "median", "file", "file+line"]  # fmt: skip
    lines += md_table(header, table, "l" + "r" * (len(header) - 1)) + [""]
    lines += _columns(
        [
            ("repos ok", "repositories with an ok run."),
            ("empty", "the ok runs among them with 0 `crypto assets`."),
            ("failed", "repositories whose run failed (error, timeout, oom), listed under "
             f"{_link('Runs')}.", "So `repos ok` + `failed` are the repositories the tool ran on."),
            ("components", "every component of the CBOMs, the dependency listings of inventory tools included."),
            ("crypto assets", "the components typed as cryptographic assets."),
            ("algorithm … other", "the `crypto assets` by the CycloneDX `assetType` they declare (`algorithm`, "
             "`certificate`, `protocol`, `related-crypto-material`), `other` a value outside these four.",
             f"The `algorithm` column is what {_link('Units per tool')} counts as `algorithm assets`."),
            ("median", "`crypto assets` per repository, over the ok runs."),
            ("file", "the share of the `crypto assets` that name a file."),
            ("file+line", "the share that name a file and a line (`evidence.occurrences`, or `detectionContext` in "
             "IBM's draft)."),
        ]
    )  # fmt: skip
    lines += _background("Why three units: the same findings as CycloneDX JSON, packaged three ways", UNITS_EXAMPLE)

    repos = sorted({(r["repo"], (r.get("language") or ""), r.get("expect_crypto") or "") for r in rows},
                   key=lambda x: (_lang_key(x[1].lower() or "?"), x[0]))  # fmt: skip
    expect = any(x[2] for x in repos)
    by_pair = {(r["repo"], r["tool"]): r for r in rows}

    def cell(repo: str, tool: str) -> str:
        r = by_pair.get((repo, tool))
        if r is None:
            return ""
        if r["status"] == "ok":
            return str(_int(r["crypto_assets"])) if r.get("crypto_assets") not in (None, "") else "?"
        return "–" if r["status"] == "unsupported" else "×"

    matrix = []
    for repo, language, exp in repos:
        matrix.append([repo, language.lower()] + ([exp] if expect else []) + [cell(repo, t) for t in tools])
    totals = ["all", ""] + ([""] if expect else [])
    for tool in tools:
        rs = [r for r in ok if r["tool"] == tool]
        totals.append(sum(_int(r["crypto_assets"]) for r in rs) if rs else "")
    matrix.append(totals)
    body = _text(
        "`crypto assets` per repository (rows) and tool (columns), as written, from the ok runs.",
        "`all` sums each column, `–` is a language the tool does not support (not run) and `×` a failed or timed-out "
        "run.",
        "`expect` is `expect_crypto` from the corpus: `low` marks a negative case where little crypto is expected, so "
        "reports there are a false-positive proxy."
        if expect
        else "",
    )
    body += md_table(["repo", "language"] + (["expect"] if expect else []) + tools, matrix,
                     "ll" + ("l" if expect else "") + "r" * len(tools))  # fmt: skip
    return lines + _details(f"{LIST} Crypto assets per repository ({_n(len(repos))})", body)


def _content(
    reported: list[str],
    units: list[dict],
    cov: list[dict],
    unit_repos: list[dict],
    trace: list[dict],
    runtime: list[dict] | None = None,
    conformance: list[str] | None = None,
) -> list[str]:
    """Content: what the tools wrote (as written), how each packages its findings (units-run<i>.csv, per repository
    units-repo-run<i>.csv), what its assets' names are and which values they carry (coverage-run<i>.csv) and what a
    scan costs (runtime.csv: every run of every variant). Then the question's two checks: (a) whether its locations
    lead to real code (traceability-run<i>.csv) and (b) whether its documents conform to the standard they declare
    (`conformance`, the blocks of `_conformance`). One run of the original variants throughout, the costs aside."""
    conformance = conformance or []
    if not reported and not units and not cov and not trace and not runtime and not conformance:
        return []
    traceable = _traceability(trace)
    intro = [
        CONTENT.question,
        "First what the tools wrote, as written, then the units after normalization, the names and values their "
        "assets carry and what a scan costs.",
    ]
    if traceable:
        intro.append(f"{CONTENT.part('a')}, traceability: whether a reported location leads to real code, in "
                     f"{_link(TRACEABILITY)}.")  # fmt: skip
    checks = [_link(line[4:]) for line in conformance if line.startswith("### ")]
    if checks:
        intro.append(f"{CONTENT.part('b')}, conformance: whether the documents keep to the standard they declare, "
                     f"in {' and '.join(filter(None, [', '.join(checks[:-1]), checks[-1]]))}.")  # fmt: skip
    lines = [CONTENT.heading(), "", *_text(*intro)]
    lines += reported
    if units:
        table = [
            [
                u["tool"],
                u.get("packaging") or "unknown",
                u["cboms"],
                u["assets"],
                u["records"],
                u["items"],
                f"{_num(u.get('records_per_asset_median'))} / {_n(u.get('records_per_asset_max'))}",
                _pct(u.get("multi_occurrence_share")),
                _num(u.get("assets_per_item")),
                _pct(u.get("unlocated_share")),
            ]
            for u in units
        ]
        lines += ["### Units per tool", ""]
        lines += _text(
            "How each tool packages its findings, one row per tool (`units-run<i>.csv`), summed over the repositories.",
        )
        header = ["tool", "packaging", "CBOMs", "algorithm assets", "records", "items",
                  "records per asset (median / max)", "several places", "assets per item", "no location"]  # fmt: skip
        lines += md_table(header, table, "ll" + "r" * (len(header) - 2)) + [""]
        lines += _columns(
            [
                ("packaging", "what one component of the tool is, a hand label read from its CBOMs "
                 "(`common/tools.yaml`), never derived from the numbers.",
                 "The numbers are its signature, as the background below shows."),
                ("CBOMs", "the ok runs read."),
                ("algorithm assets", "its components of asset type `algorithm`, the `algorithm` column of "
                 f"{_link('What the tools report, as written')}.",
                 "Certificates, protocols and key material are no algorithms and never become items, so this number "
                 "is below `crypto assets` wherever a tool reports those."),
                ("records", "their places, one per place a component lists.",
                 "A place listed under several components counts once for each."),
                ("items", "the distinct algorithms its records name in each repository, summed over the "
                 "repositories."),
                ("records per asset (median / max)", "the median and the maximum places per component."),
                ("several places", "the share of components listed at more than one place."),
                ("assets per item", "components per algorithm.",
                 "About 1: the tool lists each algorithm once with all its places.",
                 "Much more: it writes one component per finding, so its asset count says little about what it "
                 "found.",
                 "Below 1: a component whose places carry different algorithms counts as an item for each, since the "
                 "evidence at a place outranks the component's name."),
                ("no location", "the share of components without a file."),
            ]
        )  # fmt: skip
        used = {u.get("packaging") or "unknown" for u in units}
        terms = md_table(
            ["packaging", "one component is", "signature in this table"],
            [[t, what, sign] for t, what, sign in PACKAGING_TERMS if t in used],
            "lll",
        )
        lines += _background(
            "The packagings and their signatures",
            _text("The labels, finest to coarsest, and the signature each leaves in this table.") + terms,
        )
        lines += _background("Four packagings as the tools write them (trimmed components from the Java micro "
                             "project)", PACKAGING_EXAMPLE)  # fmt: skip
        lines += _units_per_repo(unit_repos)
        lines += _places(units, snapshots=any(r.get("file_exists") not in (None, "") for r in trace))
    if cov:
        by_tool: dict[str, dict[str, dict]] = defaultdict(dict)
        for r in cov:
            by_tool[r["tool"]][r["dimension"]] = r
        table = []
        for tool in sorted(by_tool):
            dims = by_tool[tool]
            first = next(iter(dims.values()))
            assets = _int(first["assets"])
            table.append(
                [tool, assets]
                + [_pct(_int(first[k]) / assets if assets else None) for k in RESOLUTION_SHOWN]
                + [_pct(dims.get(d, {}).get("reported_share")) for d in COVERAGE_SHOWN]
            )
        lines += ["### Names and values", ""]
        lines += _text(
            "What the tools' algorithm assets are named and which values they carry, one row per tool "
            "(`coverage-run<i>.csv`).",
            "Every share is of its `algorithm assets`, as a reader of its CBOM finds them, so a tool that writes one "
            "component per finding weighs an often-found algorithm more.",
            "The ladder and the scores compare per item instead.",
        )
        header = ["tool", "algorithm assets", *RESOLUTION_SHOWN, *[d.replace("_", " ") for d in COVERAGE_SHOWN]]
        lines += md_table(header, table, "lr" + "r" * (len(RESOLUTION_SHOWN) + len(COVERAGE_SHOWN))) + [""]
        lines += _columns(
            [
                ("algorithm assets", "the tool's components of asset type `algorithm`."),
                ("mapped", "the share whose name is an algorithm.", "Only these become items."),
                ("ambiguous", "the name is a list of candidates."),
                ("api", "the name is a code identifier, such as `Cipher.getInstance`."),
                ("non-crypto", "the name is a rule outside cryptography."),
                ("undefined", "a name nobody understands, never guessed."),
                ("key size … digest", "the share with that value given by the tool, in any field, property, name or "
                 "code context.", "Values we derive are not counted."),
            ]
        )  # fmt: skip
    return lines + _runtime(runtime or []) + traceable + conformance


def _places(units: list[dict], *, snapshots: bool = True) -> list[str]:
    """What kind of place each tool's algorithm records name (units-run<i>.csv `loc_<kind>`); `snapshots`: whether the
    report could read the snapshot files (traceability-run<i>.csv has `file_exists`), which says why records are
    `unread`."""
    if not units or f"loc_{LOCATION_KINDS[0]}" not in units[0]:
        return []
    table = []
    for u in units:
        total = sum(_int(u.get(f"loc_{k}")) for k in LOCATION_KINDS)
        shares = [_pct(_int(u.get(f"loc_{k}")) / total if total else None) for k in LOCATION_KINDS]
        located = total - _int(u.get("loc_none"))
        outside = _pct(_int(u.get("outside_code")) / located) if located and "outside_code" in u else ""
        table.append([u["tool"], total, *shares, outside])
    unread = sum(_int(u.get("loc_unread")) for u in units)
    lines = ["#### Places per tool", ""]
    lines += _text(
        "Where a tool's algorithm records point, as shares of its `records`, one row per tool.",
        "A tool that points at the import or a window places the same use elsewhere than a tool that points at the "
        "call, and the call-site matching window (±2 lines) absorbs only part of that.",
    )
    lines += md_table(["tool", "records", *LOCATION_KINDS, "outside code"], table) + [""]
    unread_are = f"{_count(unread, 'record')} {'is' if unread == 1 else 'are'} `unread`"
    if unread and snapshots:
        lines += _check(CAVEAT, f"{unread_are}: their file is not in the snapshot or has no such line (`file_exists`, "
                                "`line_in_range` in `traceability-run<i>.csv`).")  # fmt: skip
    elif unread:
        lines += _check(
            CAVEAT,
            f"{unread_are}: the snapshot files are on the VM's git mirror.",
            "Run `analysis report` there, or with `--fetch` for a copied export.",
        )
    lines += _columns(
        [
            ("line", "one line of code that is not an import, in practice the call or the declaration."),
            ("window", "a span of several lines, such as CryptobomForge's 5-9-line windows."),
            ("import", "one line holding an import statement."),
            ("file", "a file without a line."),
            ("none", "no location."),
            ("unread", "one line the snapshot does not show, so its kind is unknown.",
             "Its file is not in the snapshot (a place inside an archive, `x.jar!/...`), the line lies past the "
             "file's end, or the snapshot files are not available here."),
            ("outside code", "of the records with a file, the share whose file is not a source file of the "
             "repository's language (`.java`, `.kt`, `.scala`, `.groovy`, `.py`, `.go`).",
             "These are fixtures, test vectors, configuration, documentation and other languages.",
             "The agreement analyses count these places like any other, since the tools are benchmarked on the "
             "repositories as they are.", "The share says how much of a tool's places the discussion must read in "
             "that light."),
        ]
    )  # fmt: skip
    return lines


def _units_per_repo(unit_repos: list[dict]) -> list[str]:
    """Each tool's assets / records / items per repository (units-repo-run<i>.csv), with the sums of the units table."""
    if not unit_repos:
        return []
    tools = sorted({r["tool"] for r in unit_repos})
    repos = sorted({(r["repo"], (r.get("language") or "").lower()) for r in unit_repos},
                   key=lambda x: (_lang_key(x[1] or "?"), x[0]))  # fmt: skip
    counts = ("assets", "records", "items")
    by_pair = {(r["repo"], r["tool"]): r for r in unit_repos}

    def cell(r: dict | None) -> str:
        return " / ".join(_n(_int(r[k])) for k in counts) if r else ""

    matrix = [[repo, language] + [cell(by_pair.get((repo, t))) for t in tools] for repo, language in repos]
    totals = {t: {k: sum(_int(r[k]) for r in unit_repos if r["tool"] == t) for k in counts} for t in tools}
    matrix.append(["all", ""] + [cell(totals[t]) for t in tools])
    body = _text(
        "`algorithm assets / records / items` of each tool's CBOM per repository (`units-repo-run<i>.csv`), one row "
        "per repository, one column per tool.",
        f"Empty: no ok run, which {_link('What the tools report, as written')} explains, and `all` sums each column.",
        "The matchers, the ladder and the scores compare the items one repository at a time.",
    )
    body += md_table(["repo", "language", *tools], matrix, "ll" + "r" * len(tools)) + [""]
    eg = next(((repo, t, by_pair[(repo, t)]) for repo, _ in repos for t in tools
               if (repo, t) in by_pair and _int(by_pair[(repo, t)]["records"]) > _int(by_pair[(repo, t)]["items"])),
              None)  # fmt: skip
    if eg:
        repo, t, r = eg
        body += _text(
            f"For example, `{cell(r)}` for `{t}` on `{repo}`: its CBOM has {_n(_int(r['assets']))} algorithm "
            f"components, listed at {_n(_int(r['records']))} places in all, which name {_n(_int(r['items']))} "
            "distinct algorithms."
        )
    return _details(f"{LIST} Units per repository ({_n(len(repos))})", body)


# Content's first background, under "What the tools report": the same findings as CycloneDX JSON, packaged three ways.
UNITS_EXAMPLE = [
    "A CycloneDX CBOM is a document with a `components` list, and every entry of that list is a **component**.",
    "The ones typed `cryptographic-asset` are the **crypto assets**.",
    "A tool that also inventories libraries writes `library` components next to them, counted under `components` only.",
    "Each asset says what it is in `cryptoProperties` (`assetType`, then `algorithmProperties` and the like) and "
    "where it was seen in `evidence.occurrences`, one entry per place.",
    "A **record** is one asset at one occurrence, and an asset without occurrences is one record without a location.",
    "An **item** is one algorithm in one repository after normalization, however many assets and records carry it.",
    "",
    "Say a repository uses AES-256-GCM at two lines of `src/Crypto.java` and SHA-256 at a third.",
    "Tool A lists each algorithm once with its occurrences, CBOMkit's packaging:",
    "",
    "```json",
    '{ "bomFormat": "CycloneDX", "specVersion": "1.6",',
    '  "components": [',
    '    { "type": "cryptographic-asset", "name": "AES-256-GCM",',
    '      "cryptoProperties": { "assetType": "algorithm",',
    '        "algorithmProperties": { "primitive": "ae", "mode": "gcm", "parameterSetIdentifier": "256" } },',
    '      "evidence": { "occurrences": [ { "location": "src/Crypto.java", "line": 42 },',
    '                                     { "location": "src/Crypto.java", "line": 87 } ] } },',
    '    { "type": "cryptographic-asset", "name": "SHA-256",',
    '      "cryptoProperties": { "assetType": "algorithm", "algorithmProperties": { "primitive": "hash" } },',
    '      "evidence": { "occurrences": [ { "location": "src/Crypto.java", "line": 120 } ] } } ] }',
    "```",
    "",
    "Tool B writes one component per finding, CipherRadar's packaging: three `cryptographic-asset` components, "
    "`AES-256-GCM` twice with one occurrence each and `SHA-256` once.",
    "Tool C writes the two algorithms without any `evidence`, as a location-free tool does.",
    "The three documents describe the same code:",
    "",
    "| tool | components | crypto assets | records | items | file+line |",
    "|---|---:|---:|---:|---:|---:|",
    "| A, one component per algorithm | 2 | 2 | 3 | 2 | 1.00 |",
    "| B, one component per finding | 3 | 3 | 3 | 2 | 1.00 |",
    "| C, no occurrences | 2 | 2 | 2 | 2 | 0.00 |",
    "",
    "Asset and record counts differ by packaging alone, so they describe the output format, as this table does.",
    "Items are the same for all three, so every comparison of what the tools found counts items: (item, value) pairs "
    "for parameters and (item, file:line) pairs for call sites.",
]


# The packaging terms (common/tools.yaml `packaging`, hand labels; `common/tools_registry.py:PACKAGINGS`), finest to
# coarsest, with the signature each leaves in the "Units per tool" table.
PACKAGING_TERMS = [
    ("per hit", "one place", "`records` = `algorithm assets`, `several places` 0.00, `assets per item` far above 1"),
    ("per rule", "one rule match on one API, with its places",
     "places aggregated (`several places` well above 0), yet several components per algorithm"),
    ("per algorithm", "one algorithm as the tool spells it, parameters included, with all its places",
     "`assets per item` a little above 1 (1.2-2: variants such as AES-128-CBC count apart), `several places` "
     "about 0.5"),
    ("per family", "one coarse family, the specific algorithm only at the place",
     "`assets per item` below 1, many places per component"),
    ("no places", "an algorithm without any evidence", "`no location` 1.00"),
    ("unknown", "the tool's output is not classified", ""),
]  # fmt: skip


# Content's second background, under "Units per tool": real components, trimmed, from the Java micro project's CBOMs
# (bar-micro), one per packaging, and how the columns of that table count each.
PACKAGING_EXAMPLE = [
    "Real components from the Java micro project's CBOMs, trimmed to the keys that matter here.",
    "The same source file, four ways to package it, and what each row of the table makes of them.",
    "",
    "**per algorithm**, one component per algorithm with every place as an occurrence (CBOMkit, also xgrep, SCANOSS "
    "and Q-DARPAN):",
    "",
    "```json",
    '{ "type": "cryptographic-asset", "name": "SHA-256",',
    '  "cryptoProperties": { "assetType": "algorithm", "oid": "2.16.840.1.101.3.4.2.1",',
    '    "algorithmProperties": { "primitive": "hash", "parameterSetIdentifier": "256",',
    '                             "cryptoFunctions": ["digest"] } },',
    '  "evidence": { "occurrences": [',
    '    { "location": "src/main/java/app/CryptoDemo.java", "line": 45,',
    '      "additionalContext": "java.security.Signature#getInstance(...)" },',
    '    { "location": "src/main/java/app/CryptoDemo.java", "line": 108,',
    '      "additionalContext": "javax.crypto.Cipher#getInstance(...)" },',
    '    "... 4 more" ] } }',
    "```",
    "",
    "One `algorithm` asset, six `records`, one item.",
    "So `records per asset` is 6, the asset counts under `several places`, and `assets per item` is about 1.",
    "",
    "**per hit**, one component per finding with its one occurrence (CipherRadar, also pqcheck and securin-xbom):",
    "",
    "```json",
    '{ "type": "cryptographic-asset", "name": "RSA-2048", "bom-ref": "FIND-1",',
    '  "cryptoProperties": { "assetType": "algorithm",',
    '    "algorithmProperties": { "algorithmFamily": "RSASSA-PKCS1", "primitive": "pke",',
    '                             "parameterSetIdentifier": "2048" } },',
    '  "evidence": { "occurrences": [ { "location": "src/main/java/app/CryptoDemo.java", "line": 21 } ] },',
    '  "properties": [ { "name": "ruleId", "value": "cbom-java-jca-keypairgen-rsa" } ] }',
    "```",
    "",
    "The CBOM holds six such components for RSA (`RSA` four times, `RSA-2048` twice, at four lines).",
    "That is six assets, six `records` and one item, since their `algorithmFamily` field names the same algorithm.",
    "So `records per asset` is 1 / 1, `several places` 0.00 and `assets per item` far above 1: the asset count counts "
    "rule hits, not algorithms.",
    "",
    "**per family**, one component per coarse family with the detail at the place (CryptoScan):",
    "",
    "```json",
    '{ "type": "cryptographic-asset", "name": "ECC", "bom-ref": "crypto-ecc-3",',
    '  "cryptoProperties": { "assetType": "algorithm", "algorithmProperties": { "primitive": "other" } },',
    '  "evidence": { "occurrences": [',
    '    { "location": "src/main/java/app/CryptoDemo.java", "line": 28, "symbol": "secp256r1" },',
    '    { "location": "src/main/java/app/CryptoDemo.java", "line": 44, "symbol": "secp256r1" },',
    '    { "location": "src/main/java/app/CryptoDemo.java", "line": 52, "symbol": "Ed25519" },',
    '    { "location": "src/main/java/app/CryptoDemo.java", "line": 53, "symbol": "Ed25519" } ] } }',
    "```",
    "",
    "One asset, four `records`, two items (EC P-256 and Ed25519).",
    "The `symbol` at the place outranks the component's name, so `assets per item` falls below 1.",
    "",
    "**no places** (Cryptarium):",
    "",
    "```json",
    '{ "type": "cryptographic-asset", "name": "UNKNOWN", "bom-ref": "crypto/algorithm/8a22896e949a3c61",',
    '  "cryptoProperties": { "assetType": "algorithm",',
    '    "algorithmProperties": { "primitive": "other", "cryptoFunctions": ["keygen"] } } }',
    "```",
    "",
    "One asset, one record without a location, counted under `no location`.",
    "It is no item either, since `UNKNOWN` names no algorithm (`resolution`: undefined).",
]


TRACEABILITY = "Traceability"  # the heading of the question's part (a)


def _traceability(trace: list[dict]) -> list[str]:
    """Content, part (a): can a reader follow a record to the code it describes? (traceability-run<i>.csv)"""
    if not trace:
        return []
    lines: list[str] = []
    with_source = [r for r in trace if r.get("source")]
    types = _asset_types(r.get("asset_type") or "unknown" for r in trace)
    lines += [f"### {TRACEABILITY}", ""]
    lines += _text(
        "Can a reader follow a record to the code it describes?",
        "One table per CycloneDX asset type, one row per tool, with keys and secrets in configuration files "
        "(`related-crypto-material`) apart so they do not dilute the algorithms, and library records left out.",
    )
    for at in types:
        rs_type = [r for r in trace if (r.get("asset_type") or "unknown") == at]
        by_tool_t: dict[str, list[dict]] = defaultdict(list)
        for r in rs_type:
            by_tool_t[r["tool"]].append(r)
        table = []
        for tool in sorted(by_tool_t):
            rs = by_tool_t[tool]
            records = sum(_int(r["records"]) for r in rs)
            with_file = sum(_int(r["located_file"]) for r in rs)
            with_line = sum(_int(r["located_line"]) for r in rs)
            checked = [r for r in rs if r.get("source")]
            line_checked = sum(_int(r["located_line"]) for r in checked)
            weak = sum(_int(r["line_in_range"]) for r in checked)
            strong = sum(_int(r["strong"]) for r in checked)
            table.append(
                [
                    tool,
                    records,
                    _pct(with_file / records) if records else "",
                    _pct(with_line / records) if records else "",
                    _pct(weak / line_checked) if line_checked else "",
                    _pct(strong / line_checked) if line_checked else "",
                ]
            )
        header = ["tool", "records", "file", "file+line", "weak", "strong"]
        lines += _asset_type_heading(at) + md_table(header, table) + [""]
    if not with_source:
        lines += _check(CAVEAT, "No snapshot files were available, so `weak` and `strong` are empty.",
                        "Run the report on the VM, or `analysis report --fetch` on the laptop to fetch each pinned "
                        "commit into `~/.cache/bf-cbom/snapshots`.")  # fmt: skip
    lines += _columns(
        [
            ("records", "the tool's records of that type."),
            ("file", "the share that names a file."),
            ("file+line", "the share that names a file and a line."),
            ("weak", "of the records with a file and a line, the share whose file exists at the pinned commit and "
             "has that line.", "Empty where the snapshot files were not available."),
            ("strong", "of the same records, the share where the line or one of the two lines above or below it "
             "holds a cryptographic word: an algorithm, family, curve, identifier or API spelling of the "
             "vocabulary."),
        ]
    )  # fmt: skip
    return lines


def _runtime(rows: list[dict]) -> list[str]:
    """What a scan costs (runtime.csv): time, memory and CPU per tool in one table, slowest first (the order is the
    finding), then the remaining time columns and the median per language. The limits are not reported here: they
    are ours, not the tools' (`_memory_limits`)."""
    every = sorted((r for r in rows if r["language"] == "all" and r.get("median_sec")),
                   key=lambda r: (-(_float(r["median_sec"]) or 0), r["tool"]))  # fmt: skip
    if not every:
        return []

    def ci(r: dict, low: str, high: str, fmt) -> str:
        lo, hi = _float(r.get(low)), _float(r.get(high))
        return "" if lo is None or hi is None else f"{fmt(lo)} - {fmt(hi)}"

    # the memory and CPU columns always show; `–` where runs.csv has no value
    header = ["tool", "repos", "median s", "95 % CI s", "p90 s", "timeouts", "median GiB", "95 % CI GiB", "p90 GiB",
              "max GiB", "median CPU s", "95 % CI CPU s", "median cores", "max cores"]  # fmt: skip
    table = []
    for r in every:
        row = [r["tool"], r["repos"], _num(r["median_sec"]), ci(r, "median_ci_low", "median_ci_high", _num),
               _num(r.get("p90_sec")), r.get("timeouts") or "0"]  # fmt: skip
        if r.get("peak_max_mb") not in (None, ""):
            row += [_gib(r.get("peak_median_mb")), ci(r, "peak_ci_low", "peak_ci_high", _gib),
                    _gib(r.get("peak_p90_mb")), _gib(r.get("peak_max_mb"))]  # fmt: skip
        else:
            row += ["–"] * 4
        if r.get("cpu_sec_median") not in (None, ""):
            row += [_num(r.get("cpu_sec_median")), ci(r, "cpu_sec_ci_low", "cpu_sec_ci_high", _num),
                    _cores(r.get("cores_median")), _cores(r.get("cores_max"))]  # fmt: skip
        else:
            row += ["–"] * 4
        table.append(row)
    unmeasured = [r["tool"] for r in every if r.get("cpu_sec_median") in (None, "")]
    lines = ["### Run time, memory and CPU", ""]
    lines += _text(
        "What a scan costs, one row per tool over every run it made, all variants and repetitions, slowest first "
        "(`runtime.csv`).",
        "The unit is the repository, so a mutated or repeated repository counts once: its time and its CPU load are "
        "the median of its ok runs, its peak memory the largest of its runs.",
    )
    lines += md_table(header, table) + [""]
    if unmeasured:
        who = "any tool" if len(unmeasured) == len(every) else ", ".join(f"`{t}`" for t in unmeasured)
        lines += _check(CAVEAT, f"CPU is not recorded for {who} here (`–`).")
    lines += _columns(
        [
            ("repos", "repositories with an ok run."),
            ("median s", "the median over them of the worker's wall time for the job, the clone from the local git "
             "server included."),
            ("95 % CI s", f"a bootstrap interval of that median over the repositories, resampled {RUNTIME_BOOTSTRAP} "
             f"times, only with {RUNTIME_MIN_REPOS} or more."),
            ("p90 s", "the value 90 % of the repositories stay under."),
            ("timeouts", f"the runs that hit the time limit, as in {_link('Runs')}.",
             "They have no time of their own, so the median, its CI and p90 leave them out and understate the tool "
             "on the repositories it timed out on.", "`hours` below counts them at about the limit."),
            ("median GiB … max GiB", "the peak memory with the same statistics, `max` a single run."),
            ("median CPU s … max cores", "the CPU seconds and the cores with the same statistics."),
            ("–", "not recorded in `runs.csv` (`peak_memory_mb`, `cpu_seconds`): the worker's image predates that "
             "measurement."),
        ]
    )  # fmt: skip
    lines += _background(
        "How to read memory and CPU",
        _bullets(
            [
                ("Memory (GiB)", "the peak working set of the tool's container during one job, memory in use less "
                 "inactive file cache, as `docker stats` shows it, sampled every second.",
                 "It covers the tool, any server it starts (CBOMkit's backend and Postgres) and our worker.",
                 "`runs.csv` stores it per run in MiB (`peak_memory_mb`), and a repository's peak is the largest of "
                 "its runs."),
                ("Provisioning", "read it as the RAM to provision: the median for a typical repository, p90 for nine "
                 "in ten, max for the worst seen.", "A spike shorter than a second can be missed.",
                 "A Java tool fills the heap it is given, so its peak partly reflects the heap configured for it "
                 "(`JAVA_OPTS` in `docker-compose.yml`).",
                 f"Whether a limit came near is checked in {_link('Memory limits')}."),
                ("Wall time and CPU", "`s` is wall time, the job's duration on the clock.",
                 "`CPU s` is the container's CPU time during the job, summed over its cores: the work done, waiting "
                 "not counted.", "`cores` is CPU s over wall time, the mean number of cores busy: 600 s at 2.5 "
                 "cores is 1'500 CPU s."),
                ("Cores", "about 1: effectively single-threaded, so more cores do not help but replicas do.",
                 "Clearly above 1: it parallelizes.", "Below 1: it waits for the clone, a server's start or I/O."),
                ("Shared host", "no CPU limits are set and the tools run side by side, so cores are what a tool got "
                 "on a shared host, not what it could use alone.",
                 "CPU seconds, the work done, are less affected and compare tools better."),
                ("More in runtime.csv", "the spread across repositories (`spread_cv`, `peak_spread_cv`: sd / mean, "
                 "around 0 the tool needs about as much everywhere, above 1 the repository decides), the p90 and max "
                 "of CPU s, the CI and p90 of cores."),
            ],
            code=False,
        ),
    )  # fmt: skip

    more = [
        [r["tool"], _num(r.get("max_sec")), _pct(r.get("rerun_cv")), _num(r.get("hours")),
         _num(r.get("sec_per_1k_source_files")), _pct(r.get("size_rho"))]
        for r in every
    ]  # fmt: skip
    sized = any(r.get("size_rho") or r.get("sec_per_1k_source_files") for r in every)
    lines += ["#### More on time", ""]
    lines += _text("The slowest run, the run-to-run noise, the hours and how the time scales with size, per tool.")
    lines += md_table(["tool", "max s", "rerun", "hours", "s / 1k files", "ρ size"], more) + [""]
    if not sized:
        lines += _check(CAVEAT, f"The size columns are empty: they need {RUNTIME_MIN_REPOS} or more repositories "
                                "whose sizes are known and differ.", "Sizes come from the record, else from the "
                                "snapshot files (`--fetch`).")  # fmt: skip
    lines += _columns(
        [
            ("max s", "the slowest single ok run."),
            ("rerun", "the median coefficient of variation between repeated runs of one snapshot, the run-to-run "
             "noise.", "Empty without repetitions."),
            ("hours", "the summed wall time of every run, failed ones included."),
            ("s / 1k files", "the median over repositories of seconds per thousand source files of the repository's "
             f"language, only with {RUNTIME_MIN_REPOS} or more repositories whose sizes differ."),
            ("ρ size", "Spearman between a repository's time and its source files.",
             "Near 1: the time grows with the code.",
             "Near 0: something else, such as start-up or dependency resolution, dominates."),
        ]
    )  # fmt: skip
    languages = sorted({r["language"] for r in rows if r["language"] != "all"}, key=_lang_key)
    if len(languages) > 1:
        by = {(r["tool"], r["language"]): r for r in rows}
        table = [
            [r["tool"]] + [
                f"{_num(c['median_sec'])} ({c['repos']})" if (c := by.get((r["tool"], lang))) and c.get("median_sec")
                else ""
                for lang in languages
            ]
            for r in every
        ]  # fmt: skip
        lines += ["#### Per language", ""]
        lines += _text("The median seconds per tool and language, with the repositories in brackets.")
        lines += md_table(["tool", *languages], table) + [""]
    return lines


# ----- Content, part (b): conformance -----


def _conformance(schema: list[dict], meaningful: list[dict], conf: list[dict], sources: list[dict]) -> list[str]:
    """Content, part (b), the last blocks of its section (`_content` names them in its intro): whether the CBOMs
    follow the standard (conformance), whether their standard-field values are ones the declared version allows
    (spec issues) and whether they fill the standard's fields (meaningful, analysis/schema.py), then where the
    information lives (sources-run<i>.csv)."""
    lines: list[str] = []
    if schema:
        by_tool: dict[str, list[dict]] = defaultdict(list)
        for r in schema:
            by_tool[r["tool"]].append(r)
        table = []
        for tool in sorted(by_tool):
            rs = by_tool[tool]
            by = rs[0].get("cbom_by")
            checked = [r for r in rs if r.get("schema")]
            valid = sum(_true(r["valid"]) for r in checked)
            kinds: Counter = Counter()
            for r in checked:
                for item in (r.get("error_kinds") or "").split(";"):
                    if "=" in item:
                        k, n = item.rsplit("=", 1)
                        kinds[k] += _int(n)
            top = ", ".join(f"{k} ({_n(n)})" for k, n in kinds.most_common(3))
            versions = ", ".join(sorted({f"{r.get('bom_format')} {r.get('spec_version')}" for r in rs}))
            table.append(
                [
                    tool,
                    {"tool": "tool", "bf-cbom": "BF-CBOM"}.get(by or "", "?"),
                    len(rs),
                    versions,
                    len(checked) or "",
                    valid if checked else "",
                    (len(checked) - valid) or "" if checked else "",
                    len(rs) - len(checked) or "",
                    top,
                ]
            )
        # a CBOM our worker assembled is among them, as the LLM workers' are: only then the table has that value
        assembled = any(r.get("cbom_by") == "bf-cbom" for r in schema)
        lines += ["### Conformance", ""]
        lines += _text(
            "Every CBOM validated as a whole document against the official CycloneDX JSON schema of the version it "
            "declares (1.6 and 1.7 are vendored), one row per tool.",
        )
        header = ["tool", "CBOM by", "CBOMs", "declares", "checked", "valid", "invalid", "no schema", "top error kinds"]
        lines += md_table(header, table, "lllrrrrrl") + [""]
        lines += _columns(
            [
                ("CBOM by", "`tool`: the tool writes the document.",
                 "`BF-CBOM`: our worker assembles it (the LLM workers), so validity there measures BF-CBOM, not the "
                 "tool." if assembled else ""),
                ("CBOMs", "its stored CBOMs."),
                ("declares", "the format and versions they declare."),
                ("checked", "the CBOMs validated."),
                ("valid", "how many passed."),
                ("invalid", "how many failed."),
                ("no schema", "another dialect or version, not validated (IBM's draft, 1.5 and older)."),
                ("top error kinds", "the most frequent schema errors, as `rule:JSON path (count)`."),
            ]
        )  # fmt: skip
        lines += _spec_issues(conf, sorted(by_tool))
    if meaningful:
        lines += ["### Meaningful", ""]
        lines += _text(
            "CycloneDX defines fields of its own for each asset type, such as `primitive`, `parameterSetIdentifier`, "
            "`mode` and `padding` for an algorithm.",
            "How often does a tool fill them, and how often does it give the same information somewhere else?",
            "One table per asset type, one row per tool, one column per field.",
        )
        example = ""
        for at in _asset_types(r["asset_type"] for r in meaningful):
            rs = [r for r in meaningful if r["asset_type"] == at]
            dims = list(dict.fromkeys(r["dimension"] for r in rs))
            by = {(r["tool"], r["dimension"]): r for r in rs}
            tools = sorted({r["tool"] for r in rs})
            table = []
            for t in tools:
                cells = []
                for d in dims:
                    r = by.get((t, d))
                    if r is None:
                        cells.append("")
                    elif r.get("any") in (None, ""):
                        cells.append(_pct(r["standard_share"]))
                    else:
                        cells.append(f"{_pct(r['standard_share'])} / {_pct(r['any_share'])}")
                        if not example:
                            standard, anywhere = _pct(r["standard_share"]), _pct(r["any_share"])
                            if standard != anywhere:
                                gap = (_float(r["any_share"]) or 0) - (_float(r["standard_share"]) or 0)
                                example = (
                                    f"`{cells[-1]}` for `{t}` under `{d.replace('_', ' ')}` ({at}): a share of "
                                    f"{standard} of its {_n(r['assets'])} {at} assets carry the value in the "
                                    f"standard's field, and {anywhere} carry it somewhere.",
                                    f"So {_pct(gap)} give it only outside the field.",
                                )
                table.append([t, by[(t, dims[0])]["assets"], *cells])
            header = ["tool", "assets", *[d.replace("_", " ") for d in dims]]
            lines += _asset_type_heading(at) + md_table(header, table) + [""]
        lines += _columns(
            [
                ("assets", "the tool's `crypto assets` of that type."),
                ("A / B", "A is the share of those assets with the value in the standard's own field, B the share with "
                 "the value anywhere.", "Anywhere means that field, or the name (also what it implies: AES is a block "
                 "cipher), a property or a code symbol the normalizer reads it from.",
                 "B − A is what the tool reports only outside the standard's field."),
                ("a single number", "the normalizer reads that value nowhere else, so only the standard's field "
                 "counts."),
                ("parameter", "`parameterSetIdentifier` or a curve field: the key length of AES or RSA, the output "
                 "length of SHA-256, a curve or a named parameter set."),
            ]
        )  # fmt: skip
        if example:
            lines += _example(*example)
    lines += _sources(sources)
    return lines


def _spec_issues(conf: list[dict], tools: list[str]) -> list[str]:
    """Standard-field values the declared CycloneDX version does not allow (conformance-run<i>.csv); `none` for a
    tool without any is a finding too, so the table always shows every tool."""
    if not tools and not conf:
        return []
    issues: dict[str, list[str]] = defaultdict(list)
    for r in conf:
        unit = " CBOMs" if r["scope"] == "document" else ""
        issues[r["tool"]].append(f"{r['kind']} {_n(r['count'])}{unit}")
    lines = ["### Spec issues", ""]
    lines += _text(
        "A finer view than whole-document validity: the standard-field values that the CycloneDX version a CBOM "
        "declares does not allow, one row per tool.",
    )
    table = [[tool, ", ".join(issues.get(tool, [])) or "none"] for tool in sorted(set(tools) | set(issues))]
    lines += md_table(["tool", "spec issues"], table, "ll") + [""]
    lines += _columns(
        [
            ("spec issues", "the issues by kind, `none` when every standard-field value is allowed.",
             "`field`, `enum`, `type` and `deprecated` count assets, `dialect` and `version` count CBOMs."),
        ]
    )  # fmt: skip
    return lines


SOURCE_DIMS = (
    "family",
    "primitive",
    "mode",
    "padding",
    "curve",
    "key_size",
)  # the dimensions the standard has a field for


SOURCE_KIND_TEXT = {
    "field": "a standard CycloneDX field",
    "property": "a property the tool defines",
    "name": "the component's name, parsed",
    "occurrence": "an occurrence's evidence",
    "context": "an API identifier",
    "ref": "a referenced component",
    "dependency": "a dependency",
    "derived": "implied by another value",
}


def _sources(rows: list[dict]) -> list[str]:
    """Content, part (b): where each tool puts each kind of information (sources-run<i>.csv): the share of its
    algorithm assets that carry the dimension in a standard field, and the other kind of place when that carries
    more."""
    if not rows:
        return []
    by: dict[tuple[str, str], dict[str, dict]] = defaultdict(dict)
    assets: dict[str, int] = {}
    for r in rows:
        by[(r["tool"], r["dimension"])][r["kind"]] = r
        assets[r["tool"]] = _int(r["assets"])
    tools = sorted(assets)
    table, example = [], ""
    for tool in tools:
        cells = []
        for d in SOURCE_DIMS:
            kinds = by.get((tool, d), {})
            if not kinds:
                cells.append("")
                continue
            field = _float(kinds["field"]["share"]) if "field" in kinds else 0.0
            others = [(k, _float(r["share"]) or 0.0) for k, r in kinds.items() if k != "field"]
            top = max(others, key=lambda kv: kv[1], default=None)
            cell = _pct(field)
            if top and top[1] > field:
                cell += f" ({top[0]} {_pct(top[1])})"
                if not example:
                    example = (
                        f"`{cell}` for `{tool}` under `{d.replace('_', ' ')}`: a share of {_pct(field)} of its "
                        f"{_n(assets[tool])} algorithm assets carry the {d.replace('_', ' ')} in a standard field.",
                        f"A share of {_pct(top[1])} carry it in {SOURCE_KIND_TEXT.get(top[0], top[0])}, which no "
                        "consumer of the standard reads as that value.",
                    )
            cells.append(cell)
        table.append([tool, assets[tool], *cells])
    lines = ["### Where the information lives", ""]
    lines += _text(
        "The same information can sit in the standard's own field, in a property the tool defines, in the "
        "component's name or only in a code identifier the normalizer recognizes.",
        "One row per tool, one column per dimension (`sources-run<i>.csv`).",
        "A value in a property or a name is information the tool has but a consumer of the standard does not read, "
        f"and it is what {NORMALIZATION.id}'s normalization has to recover.",
    )
    lines += md_table(["tool", "assets", *[d.replace("_", " ") for d in SOURCE_DIMS]], table) + [""]
    lines += _columns(
        [
            ("assets", "the tool's algorithm assets."),
            ("family … key size", "the share of those assets that carry the value in a standard field.",
             "When another kind of place carries it for a larger share, that kind and its share follow in brackets.",
             "Only dimensions with a field of their own have a column: the algorithm's name is the component's name "
             "by design, and the standard has no field for the digest of a composite (both are in "
             "`sources-run<i>.csv`).",
             "`family` is `algorithmFamily`, which exists from CycloneDX 1.7 on, so a 1.6 document cannot carry it."),
            *((k, v + ".") for k, v in SOURCE_KIND_TEXT.items()),
        ]
    )  # fmt: skip
    if example:
        lines += _example(*example)
    return lines


# ----- Normalization -----


def _normalization(items: list[dict], registry: list[dict], vocab: list[dict]) -> list[str]:
    """Normalization: the registry and what it lacks (items-run<i>.csv `registry`, registry-run<i>.csv) and the
    spellings per identity (vocab.csv). How much agreement each step creates is Agreement's part (a), `_ladder`."""
    body = _registry(items, registry) + _spellings(vocab)
    if not body:
        return []
    intro = _text(
        NORMALIZATION.question,
        "First the CycloneDX registry as the base vocabulary and the families that had to be added to it, then the "
        "spellings the vocabulary folds.",
        f"How many of a tool's names resolve to an algorithm at all is {CONTENT.id}'s {_link('Names and values')}.",
        f"How much agreement each step of normalization creates is {AGREEMENT.part('a')}, in {_link(LADDER)}.",
    )
    return [NORMALIZATION.heading(), "", *intro] + body


GAP_TEXT = {
    "missing-family": "a scheme the registry has no entry for",
    "scheme-less": "a key type or use without a scheme, which the registry names only as schemes",
    "generic-marker": "a name that covers several registry entries and attaches to them without merging them",
    "non-crypto": "a non-cryptographic thing tools report as crypto",
}


def _registry(items: list[dict], registry: list[dict]) -> list[str]:
    """Normalization: the share of items that rest on a family the CycloneDX registry lacks (`registry` in
    items-run<i>.csv) and the complete delta (registry-run<i>.csv): every addition with its gap kind and the items
    behind it, the identities no vocabulary names, and the size of the identifier layer."""
    if not items and not registry:
        return []
    lines = ["### The registry and what it lacks", ""]
    lines += _text(
        "The vocabulary's canonical names are the families of the CycloneDX 1.7 cryptography registry "
        "(`algorithmFamily`).",
        "Real CBOMs name things the registry has no entry for, so `algorithms.yaml` adds those families (`additions:`, "
        "each with the kind of gap and its reason).",
        "L2 of the ladder maps a whole name to a registry family or to an added one alike.",
        "Every item records whether its family is the registry's (`registry` in `items-run<i>.csv`), one row per tool.",
    )
    if items:
        by_tool: dict[str, list[dict]] = defaultdict(list)
        for r in items:
            by_tool[r["tool"]].append(r)
        table = []
        for tool in [*sorted(by_tool), "all"]:
            rs = items if tool == "all" else by_tool[tool]
            off = [r for r in rs if _false(r.get("registry"))]
            top = Counter(r["unit"] for r in off).most_common(3)
            table.append(
                [
                    tool,
                    len(rs),
                    len(off),
                    _pct(len(off) / len(rs)) if rs else "",
                    ", ".join(f"{u} ({_n(n)})" for u, n in top),
                ]
            )
        lines += md_table(["tool", "items", "on additions", "share", "most used additions (items)"], table, "lrrrl")
        lines += [""] + _columns(
            [
                ("items", "the tool's items."),
                ("on additions", "how many rest on a family `algorithms.yaml` adds."),
                ("share", "their share of the items."),
                ("most used additions (items)", "the additions they rest on the most."),
            ]
        )
        all_row = table[-1]
        lines += _example(
            f"`{all_row[3]}` for `all`: of the {_n(all_row[1])} items the tools report, {_n(all_row[2])} rest on a "
            "family the registry does not name.",
            "A normalization on the registry alone would leave them without an identity.",
        )
    additions = [r for r in registry if r["kind"] == "addition"]
    if additions:
        lines += ["#### The delta", ""]
        lines += _text(
            "Every family added to the registry's (`registry-run<i>.csv`), grouped by the kind of gap, with the items, "
            "repositories and tools of this experiment that rest on it and the reason it is an addition.",
        )
        table = []
        for r in additions:
            reason = (r.get("note") or "").replace("; ", ", ")  # the vocabulary's own text, as one phrase
            table.append([r["gap"] or "", r["name"], r["primitive"] or "", _int(r["count"]), _int(r["repos"]),
                          (r.get("tools") or "").replace(";", ", "), reason])  # fmt: skip
        lines += md_table(["gap", "family", "primitive", "items", "repos", "tools", "reason"], table, "lllrrll")
        lines += [""] + _columns(
            [
                ("gap", "the kind of gap.",
                 *(f"- `{k}`: {v}." for k, v in GAP_TEXT.items() if any(r["gap"] == k for r in additions))),
                ("items", "the items of this experiment that rest on it.",
                 "0: needed by another experiment or by the micro projects."),
                ("repos", "the repositories behind them."),
                ("tools", "the tools behind them."),
                ("reason", "why it is an addition."),
            ]
        )  # fmt: skip
    unknown = [r for r in registry if r["kind"] == "unknown"]
    layers = [r for r in registry if r["kind"] == "layer"]
    beyond = []
    if unknown:
        shown = ", ".join(f"`{r['name']}` ({_n(_int(r['count']))}, {r['tools'].replace(';', ', ')})" for r in unknown)
        beyond += _text(
            f"Identities under no family at all: {shown}.",
            "Each is a tool's field value taken as written, never checked or dropped, or an algorithm the vocabulary "
            "lists under no family.",
        )
    if layers:
        sizes = ", ".join(f"{r['name']} {_n(_int(r['count']))}" for r in layers)
        beyond += _text(
            "Below the families the registry has no identifier layer at all.",
            "The spellings, whole names (JOSE, SSH, JCA), API identifiers and OIDs that L2-L4 read come from the "
            f"vocabulary's own tables: {sizes} entries (`analysis/data/algorithms.yaml`).",
        )
    lines += _background("Beyond the families", beyond)
    return lines


def _identity_of(mapped: str) -> str | None:
    """The L4 identity a vocab row maps to: its `algorithm=`, else its `family=` (none for a functions-only row)."""
    parts = dict(p.split("=", 1) for p in (mapped or "").split(";") if "=" in p)
    return parts.get("algorithm") or parts.get("family") or None


def spellings_by_tool(vocab: list[dict]) -> dict[str, dict[str, set[str]]]:
    """Per tool and identity, the distinct raw values the tool wrote for it (vocab.csv): the mapped values of
    algorithm assets and of records without an asset type."""
    by_tool: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for r in vocab:
        if r.get("status") != "mapped" or (r.get("asset_type") or "algorithm") != "algorithm":
            continue  # a certificate or key named after its file is a spelling of the file, not of the algorithm
        ident = _identity_of(r.get("mapped") or "")
        if ident:
            by_tool[r["tool"]][ident].add(r["raw"])
    return by_tool


def _spellings(vocab: list[dict]) -> list[str]:
    """Normalization: how many distinct spellings each tool uses per identity (vocab.csv), and the identities spelled
    the most ways across tools: the representational heterogeneity in names that L1-L4 of the ladder fold."""
    by_tool = spellings_by_tool(vocab)
    if not by_tool:
        return []
    lines = ["### Spellings per identity", ""]
    lines += _text(
        "The same algorithm written in different ways, one row per tool (`vocab.csv`: every raw value a tool wrote, "
        "with the identity it mapped to).",
        "Only algorithm assets count, or records without an asset type: a certificate or key named after its file "
        "(`CA_ecdsa.pem`) is a spelling of the file, not of ECDSA (`asset_type` in `vocab.csv`).",
    )
    table = []
    for tool in sorted(by_tool):
        idents = by_tool[tool]
        spellings = sum(len(s) for s in idents.values())
        ident, raws = max(idents.items(), key=lambda kv: (len(kv[1]), kv[0]))
        shown = ", ".join(f"`{r}`" for r in sorted(raws)[:4]) + ("…" if len(raws) > 4 else "")  # as the tool wrote
        table.append(
            [tool, len(idents), spellings, f"{fixed(spellings / len(idents), 2)}", f"{ident} ({len(raws)}: {shown})"]
        )
    header = ["tool", "identities", "spellings", "per identity", "most spelled identity (spellings)"]
    lines += md_table(header, table, "lrrrl") + [""]
    across: dict[str, set[str]] = defaultdict(set)
    tools_of: dict[str, set[str]] = defaultdict(set)
    for tool, idents in by_tool.items():
        for ident, raws in idents.items():
            across[ident] |= raws
            tools_of[ident].add(tool)
    top = sorted(across.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:5]
    most = ", ".join(f"`{i}` {_count(len(s), 'spelling')} by {_count(len(tools_of[i]), 'tool')}" for i, s in top)
    lines += _text(f"Across tools, the identities spelled the most ways: {most}.")
    lines += _columns(
        [
            ("identities", "the distinct algorithms or families its mapped values name."),
            ("spellings", "the distinct raw values behind them."),
            ("per identity", "their ratio, 1.00 is one spelling per algorithm."),
            ("most spelled identity (spellings)", "the identity it spells the most ways, with the spellings."),
        ]
    )
    first = table[0]
    lines += _example(
        f"{first[4]} for `{first[0]}`: among its {first[1]} identities, `{first[4].split(' (')[0]}` is the one it "
        "writes in the most ways.",
        "Every such spelling is one name the ladder has to fold before two reports count as the same algorithm.",
    )
    return lines


# ----- Agreement -----


def _agreement(info: dict, levels: list[dict], matchlevels: list[dict], groups: list[dict], scores: list[dict],
               loo: list[dict], grouping: list[dict], *, tailored: bool = False, ran: set[str] | None = None,
               llm: bool = False) -> list[str]:  # fmt: skip
    """Agreement: which tools count as one, part (a) the agreement per level (the ladder per tool, the items by
    number of tools), part (b) the agreement at the top level and the per-tool rates. The exact matcher throughout.
    `tailored`: the experiment has (tool, repository) pairs a tool was tuned on, which are left out, so the tables
    say so. `ran`: the tools that ran, `llm`: an LLM worker is among them (`llm_ran`)."""
    ladder, items = _ladder(levels, tailored), _level_items(matchlevels, tailored)
    if items and not ladder:
        ladder = [f"### {LADDER}", ""]
    top = _at_top(matchlevels, groups)
    rates = _scores(scores, loo, grouping, tailored, llm=llm)
    body = _voters(info, ran, llm=llm, sensitivity=f"#### {SENSITIVITY}" in rates) + ladder + items + top + rates
    if not body:
        return []
    intro = [
        AGREEMENT.question,
        "The exact matcher puts the records of different tools that describe the same algorithm in one repository "
        "into one group, and how many tools end up together says how much they agree.",
    ]
    if ladder:
        intro.append(f"{AGREEMENT.part('a')}, as normalization proceeds: the same items at every level, in "
                     f"{_link(LADDER)}.")  # fmt: skip
    after = [_link(line[4:]) for line in top[:1] + rates[:1]]
    if after:
        intro.append(f"{AGREEMENT.part('b')}, once it is complete: in {' and '.join(after)}.")
    return [AGREEMENT.heading(), "", *_text(*intro)] + body


INDEPENDENT = "Independent tools"  # the heading of the rule on who confirms whom
SENSITIVITY = "Sensitivity to merged tools"  # the heading of the check of that rule, after the per-tool rates
COUNTS_AS = "counts as"  # the column that names a tool's group (`voter_group` in the CSVs), and its note
COUNTS_AS_COLUMN = (
    COUNTS_AS,
    f"the tool it counts as, which is itself unless it shares its detection logic with others ({_link(INDEPENDENT)}).",
)


def _voters(info: dict, ran: set[str] | None = None, *, llm: bool = False, sensitivity: bool = False) -> list[str]:
    """Who confirms whom: the rule, and as a table the tools that count as one, when two or more of a group ran
    (tables-run<i>.json `voters`, each tool of the spec with its group after --merge-llm; `ran`: the tools that ran,
    default all of them). `llm`: an LLM worker ran, `sensitivity`: the summary holds the check of the rule."""
    voters = info.get("voters") or {}
    if not voters:
        return []
    groups: dict[str, list[str]] = defaultdict(list)
    for tool, v in voters.items():
        if ran is None or tool in ran:
            groups[v.get("voter_group") or tool].append(tool)
    shared = {g: ts for g, ts in sorted(groups.items()) if len(ts) > 1}
    lines = [f"### {INDEPENDENT}", ""]
    lines += _text(
        "Who confirms whom in every table below: a tool's finding counts as confirmed only when another tool reports "
        "it too.",
        "Tools that share their detection logic count as one tool, since they cannot confirm each other "
        "(`voter_group` in `common/tools.yaml`).",
        "One row per group of such tools in this experiment, and every other tool counts on its own."
        if shared
        else "No two tools of this experiment share their detection logic, so every tool counts on its own.",
    )
    if shared:
        table = [
            [g, ", ".join(sorted(ts)), ", ".join(sorted({voters[t].get("engine") or "?" for t in ts}))]
            for g, ts in shared.items()
        ]
        lines += md_table([COUNTS_AS, "tools", "engine"], table, "lll") + [""]
    if llm and (info.get("settings") or {}).get("merge_llm"):
        lines += _check(CAVEAT, "`--merge-llm`: the LLM workers count as one tool (`merge_group: llm`), the "
                                "sensitivity check.")  # fmt: skip
    lines += _background("Which tools count as one", _text(
        "Tools that share only a pattern engine but run independently written rules count apart: their rule sets were "
        "checked and share no rule.",
        "The decision is BF-CBOM's, recorded per tool in `common/tools.yaml`, with the evidence in "
        "`analysis/README.md`.",
        f"{_link(SENSITIVITY)} ranks the tools again under other groupings." if sensitivity else "",
    ))  # fmt: skip
    return lines


LADDER = "Agreement per level (the ladder)"  # the heading of the question's part (a)


def _ladder(all_rows: list[dict], tailored: bool = False) -> list[str]:
    """Agreement, part (a): per tool the share of its items another tool also reports at each level, and the same
    for the parameters (levels-run<i>.csv)."""
    rows = [r for r in all_rows if r.get("dimension", "algorithm") == "algorithm"]
    if not rows:
        return []
    levels = list(dict.fromkeys(r["level"] for r in rows))
    by = {(r["tool"], r["level"]): r for r in rows}
    tools = [t for t in dict.fromkeys(r["tool"] for r in rows) if t != "all"] + ["all"]
    table = []
    for t in tools:
        first = by.get((t, levels[0]), {})
        table.append(
            [t, first.get("voter_group", "")]
            + [_pct(by.get((t, lv), {}).get("share")) for lv in levels]
            + [first.get("items", "")]
        )
    lines = [f"### {LADDER}", ""]
    lines += _text(
        "How much of the tools' agreement is created by normalization?",
        "One row per tool: of its `items` (algorithms per repository, location ignored), the share another tool also "
        f"reports when names count as the same at that level (see {_link('How to read this summary')}).",
        "The L0 to L4 gap is the agreement normalization creates.",
    )
    lines += md_table(["tool", COUNTS_AS, *levels, "items"], table, "ll" + "r" * (len(levels) + 1)) + [""]
    if tailored:
        lines += _check(CAVEAT, "Pairs a tool was tuned on are left out.")
    alls = {r["level"]: r for r in rows if r["tool"] == "all"}
    lines += _columns(
        [
            COUNTS_AS_COLUMN,
            (f"{levels[0]} … {levels[-1]}", "the share of its items another tool also reports at that level.",
             "The items are the same at every level, so the shares are comparable: they only grow from left to right, "
             "and each step's gain is what one normalization step adds.",
             "The tool specs behind L4 hold the tools' own spellings and labels, never our judgments."),
            ("items", "the tool's items, and for `all` the tools' items pooled."),
        ]
    )  # fmt: skip
    eg = next((row for row in table if row[0] != "all" and row[2] and row[2] != row[1 + len(levels)]), None)
    if eg:
        lines += _example(
            f"`{eg[0]}` reports {_n(eg[-1])} items.",
            f"Another tool reports a share of {eg[2]} of them under the identical name ({levels[0]}) and "
            f"{eg[1 + len(levels)]} once every normalization step counts ({levels[-1]}).",
        )
    if alls and any(r.get("multi_unit_clusters") not in (None, "") for r in alls.values()):
        strict = ", ".join(
            f"{lv} {_pct(_int(r.get('confirmed_strict')) / _int(r['items']))}" if _int(r.get("items")) else lv
            for lv, r in alls.items()
        )
        multi = ", ".join(f"{lv} {_n(_int(r.get('multi_unit_clusters')))}" for lv, r in alls.items())
        lines += _background("How much rests on vocabulary knowledge", _text(
            "A generic report (`EC`, `SHA-2`) confirms the specific algorithms it may mean.",
            f"Confirmed without such generic reports, all tools: {strict}.",
            f"Groups whose records name several algorithms (what a level declares the same), per level: {multi}.",
            "Records whose name is no algorithm (`undefined`, `api`, `non-crypto`, `ambiguous`) are no items.",
        ))  # fmt: skip
    if alls and all(r.get("confirmed_half") not in (None, "") for r in alls.values()):
        thresholds = [("1 other tool", "confirmed"), ("2 other tools", "confirmed_2"),
                      ("3 other tools", "confirmed_3"), ("half of the tools", "confirmed_half")]  # fmt: skip
        ttable = [[label, *[_pct(_int(alls[lv].get(col)) / _int(alls[lv]["items"])) if _int(alls[lv]["items"]) else ""
                            for lv in levels]] for label, col in thresholds]  # fmt: skip
        lines += ["#### A stricter threshold", ""]
        lines += _text(
            "Does the gain from normalization depend on asking for one other tool only?",
            "The row `all` of the ladder again, one row per threshold: the share of the tools' items that at least "
            "that many other tools also report at the level.",
        )
        lines += md_table(["confirmed by at least", *levels], ttable, "l" + "r" * len(levels)) + [""]
        lines += _columns(
            [
                ("1 other tool", "the ladder's own threshold, its row `all`."),
                ("2 other tools, 3 other tools", "at least that many other tools report the item in one group."),
                ("half of the tools", "the tools in that group, the tool itself included, are at least half of the "
                 "tools with a CBOM for the repository."),
            ]
        )  # fmt: skip
    params = [r for r in all_rows if r.get("dimension", "algorithm") != "algorithm" and r["tool"] == "all"]
    if params:
        dims = list(dict.fromkeys(r["dimension"] for r in params))
        plevels = list(dict.fromkeys(r["level"] for r in params))
        by_dim = {(r["dimension"], r["level"]): r for r in params}
        ptable = []
        for d in dims:
            cells = [_pct(by_dim[(d, lv)]["share"]) if (d, lv) in by_dim else "n/a" for lv in plevels]
            ptable.append([d, *cells, by_dim.get((d, plevels[-1]), {}).get("items", "")])
        lines += ["#### Parameters", ""]
        lines += _text(
            "The same ladder for the parameters, pooled over the tools, one row per parameter.",
            "A pair is an item with one value of it, such as AES with key size 256.",
        )
        lines += md_table(["parameter", *plevels, f"pairs {plevels[-1]}"], ptable) + [""]
        lines += _columns(
            [
                (f"{plevels[0]} … {plevels[-1]}", "the share of the tools' pairs for which another tool reports "
                 "the same value for that item.",
                 "A value counts at L2 when it sits in a standard field, from L3 also when parsed from the name, at L4 "
                 "from any source (per-tool rows in `levels-run<i>.csv`).",
                 "`n/a`: the standard has no field for that value (CycloneDX carries no digest of a composite such as "
                 "HMAC-SHA256), so the row starts where a name can be parsed."),
                (f"pairs {plevels[-1]}", "the pairs counted."),
            ]
        )  # fmt: skip
    return lines


MATCH_DIMS = ("key_size", "mode", "padding", "curve", "digest", "location")
LEVEL_ITEMS = "Items by number of tools"


def _level_table(levels: list[dict], *, matcher: bool = False) -> tuple[list[str], list[list]]:
    """matchlevels rows as a table: per level the items by the number of tools and the agreement per dimension.
    With `matcher` a first column names each row's matcher (RaQuN's cross-check)."""
    header = ["level", "items", "k=1", "k=2", "k=3", "k≥4", "key size", "mode", "padding", "curve", "digest",
              "location"]  # fmt: skip
    table = []
    for r in levels:
        items = _int(r["items"])
        shares = [
            f"{_n(_int(r[c]))} ({_pct(_int(r[c]) / items)})" if items else "" for c in ("k1", "k2", "k3", "k4plus")
        ]
        cells = [r["level"], items, *shares]
        for d in MATCH_DIMS:
            n = _int(r.get(f"{d}_groups"))
            cells.append(f"{_pct(r.get(f'{d}_agree'))} ({_n(n)})" if n else "")
        table.append([r["matcher"], *cells] if matcher else cells)
    return (["matcher", *header] if matcher else header), table


def _level_columns(*, raqun: bool = False) -> list[str]:
    """The columns of a per-level table (`_level_table`), with RaQuN's notes when it is one of the matchers."""
    return _columns(
        [
            ("items", "the algorithms per repository that some tool reports, the same items "
             + ("for both matchers and " if raqun else "") + "at every level."),
            ("k=1 … k≥4", "the items by the number of tools in their largest group, as a count and a share of "
             "`items`.", "`k=1`: one tool only, unconfirmed.", "`k≥4`: four or more agree."),
            ("key size … digest", "among the groups where at least two tools give that parameter, the share where "
             "all of them give the same value, with the number of such groups in brackets.",
             "Parameters count from L2 on."),
            ("location", "among the groups where at least two tools give a location, the share where all of them "
             "point at one call site (the same file, each line within ±2 of the next).",
             "Empty for `raqun`, which has no call sites." if raqun else ""),
        ]
    )  # fmt: skip


def _level_items(levels: list[dict], tailored: bool = False) -> list[str]:
    """Agreement, part (a): the items by the number of tools that agree and the agreement per dimension, per level
    (matchlevels-run<i>.csv)."""
    if not levels:
        return []
    lines = [f"#### {LEVEL_ITEMS}", ""]
    lines += _text("The same items at every level, by the number of tools that agree, and the agreement per "
                   "dimension, one row per level.")  # fmt: skip
    header, table = _level_table(levels)
    lines += md_table(header, table, "l" + "r" * (len(header) - 1)) + [""]
    if tailored:
        lines += _check(CAVEAT, "Pairs a tool was tuned on are left out, as in the ladder and the scores.")
    lines += _level_columns()
    eg = next((c for c in table if c[0] == LEVEL_ORDER[-1]), table[-1])
    if eg[1]:
        agree = next(((d, c) for d, c in zip(MATCH_DIMS, eg[6:], strict=True) if c and d != "location"), None)
        sentences = [
            f"`{eg[2]}` under `k=1` at {eg[0]}: {eg[2].split(' ')[0]} of the {_n(eg[1])} items are reported by a "
            "single tool.",
            f"`{eg[5]}` under `k≥4` says four or more tools agree on {eg[5].split(' ')[0]}.",
        ]
        if agree:
            share, n_groups = agree[1].split(" (")
            sentences.append(
                f"`{agree[1]}` under `{agree[0].replace('_', ' ')}`: in {n_groups.rstrip(')')} groups at least two "
                f"tools give a {agree[0].replace('_', ' ')}, and in {share} of them all give the same."
            )
        lines += _example(*sentences)
    return lines


def _confirmed(levels: list[dict]) -> tuple[float, int] | None:
    """The share of the top level's items that at least two tools agree on, and those items."""
    top = next((r for r in levels if r["level"] == LEVEL_ORDER[-1] and _int(r["items"])), None)
    return (1 - _int(top["k1"]) / _int(top["items"]), _int(top["items"])) if top else None


def _at_top(levels: list[dict], groups: list[dict]) -> list[str]:
    """Agreement, part (b): the headline, the share of items at least two tools agree on at the top level
    (matchlevels-run<i>.csv), and the distribution per language at the scoring level (groups-exact-run<i>.csv)."""
    headline, overlap = _confirmed(levels), _overlap(groups)
    if not headline and not overlap:
        return []
    top = LEVEL_ORDER[-1]
    lines = [f"### Agreement at {top}", ""]
    sentences = ["The agreement once normalization is complete, the level the per-tool rates are built on."]
    if headline:
        sentences += [
            f"**Headline at {top}**: of the {_n(headline[1])} items, another tool reports the same algorithm for a "
            f"share of {_pct(headline[0])}.",
            f"The agreement per dimension is the {top} row of {_link(LEVEL_ITEMS)}.",
        ]
    return lines + _text(*sentences) + overlap


SUPPORT_BUCKETS = ["1", "2", "3", "4+"]  # an item by the number of tools that report it, as they count


def _support_tools(rows: list[dict]) -> tuple[dict[tuple, int], list[dict]]:
    """The items of the exact matcher's repository-scope groups (groups-exact-run<i>.csv), each with the number of
    tools that report it, and the groups that count. An item is an L4 identity in a repository, counted with the
    tools of its largest group. A group without a member record of its own is no item, however many generic records
    hang on it (the rule of tables.matchlevel_row, so all languages together equal the per-level table)."""
    rows = [g for g in rows if _int(g.get("member_voter_groups"))]
    best: dict[tuple, int] = {}  # (snapshot, variant, unit) -> the tools of its largest group, as they count
    for g in rows:
        for unit in (g.get("units") or g["key"]).split(";"):  # the L4 identities inside the group
            key = (g["snapshot"], g.get("variant"), unit)
            best[key] = max(best.get(key, 0), _int(g["voter_groups"]))
    return best, rows


def support_counts(rows: list[dict]) -> tuple[int, list[int], list[dict]]:
    """The items of `_support_tools` and how many of them each number of tools reports (`SUPPORT_BUCKETS`), with the
    groups that count."""
    best, rows = _support_tools(rows)
    c = Counter(SUPPORT_BUCKETS[min(v, 4) - 1] for v in best.values())
    return len(best), [c.get(b, 0) for b in SUPPORT_BUCKETS], rows


def support_by_tools(rows: list[dict]) -> dict[int, int]:
    """The same items by the exact number of tools that report them, {tools: items}, without a last class."""
    return dict(Counter(_support_tools(rows)[0].values()))


def support_by_language(groups: list[dict]) -> list[tuple[str, list[dict]]]:
    """The repository-scope groups of all languages together (`all`) and then per language, in the paper's order."""
    repo = [g for g in groups if g.get("scope") == "repo"]
    langs = sorted({(g.get("language") or "?").lower() for g in repo}, key=_lang_key)
    return [("all", repo), *((lg, [g for g in repo if (g.get("language") or "?").lower() == lg]) for lg in langs)]


def _overlap(groups: list[dict]) -> list[str]:
    repo = [g for g in groups if g.get("scope") == "repo"]
    if not repo:
        return []
    level = repo[0].get("level") or "?"
    buckets = SUPPORT_BUCKETS

    def line(label: str, rows: list[dict]) -> list:
        n, counts, rows = support_counts(rows)
        sites = sum(_int(g.get("n_sites")) for g in rows)
        coloc = sum(_int(g.get("colocated_voters")) >= 2 for g in rows)
        shares = [f"{_n(c)} ({_pct(c / n)})" if n else "" for c in counts]
        return [label, n, *shares, sites, coloc]

    table = [line(label, rows) for label, rows in support_by_language(groups)]
    lines = ["#### Per language", ""]
    lines += _text(f"The exact matcher at the scoring level ({level}), one row per language, `all` first.")
    lines += md_table(["language", "items", *[f"k={b}" if b != "4+" else "k≥4" for b in buckets], "sites",
                       "co-located"], table)  # fmt: skip
    lines += [""] + _columns(
        [
            ("items", f"as in {_link(LEVEL_ITEMS)}."),
            ("k=1 … k≥4", "as in that table."),
            ("sites", "the call sites inside those groups: records in the same file with lines within ±2 form one "
             "site."),
            ("co-located", "groups where at least two tools point at the same call site."),
        ]
    )  # fmt: skip
    return lines


def _scores(rows: list[dict], loo: list[dict], grouping: list[dict] | None = None,
            tailored: bool = False, *, llm: bool = False) -> list[str]:  # fmt: skip
    """Agreement, part (b): the per-tool rates per dimension (analysis/score.py); the orders are sensitivity
    rows. `llm`: an LLM worker ran (`_groupings`)."""
    if not rows:
        return []
    level = rows[0].get("level") or "?"
    dims = list(dict.fromkeys(r["dimension"] for r in rows))
    # the checks of the order, after the tables: each is there only with its data
    checks = {
        "leave one tool out": _leave_one_out(loo, dims),
        "the sensitivity to merged tools": _groupings(grouping or [], llm=llm),
    }
    named = [name for name, block in checks.items() if block]
    lines = ["### Per-tool rates", ""]
    lines += _text(
        "Without a reference CBOM, a tool is scored by how much of what it reports other, independent tools report "
        f"too (the exact matcher's groups at {level}).",
        "One table per dimension (`algorithm`, then the parameters and `location`), one row per tool, in the order of "
        "its rate.",
        f"The check{'s' if len(named) > 1 else ''} after the tables ({', '.join(named)}) "
        f"ask{'' if len(named) > 1 else 's'} whether the order itself is stable."
        if named
        else "",
    )
    example: tuple = ()  # one worked reading, from the first table with an interval
    for dim in dims:
        rs = sorted(
            (r for r in rows if r["dimension"] == dim),
            key=lambda r: (_int(r.get("rank")) or 999, -(_float(r.get("rate")) or 0.0), r["tool"]),
        )
        table = []
        for r in rs:
            ci = f" [{_pct(r['ci_low'])}, {_pct(r['ci_high'])}]" if r.get("ci_low") not in (None, "") else ""
            row = [
                r.get("rank") or "–",
                r["tool"],
                r["voter_group"],
                r.get("repos", ""),
                r["items"],
                f"{_pct(r['rate'])}{ci}",
                _pct(r["rate_pooled"]),
                _pct(r["exclusivity"]),
                _pct(r["exclusivity_pooled"]),
                _pct(r["coverage"]) if r.get("coverage") not in (None, "") else "",
            ]
            if dim == "algorithm":
                row += [_pct(r["ds_support"]), f"{_pct(r['ds_sensitivity'])} / {_pct(r['ds_specificity'])}"]
            table.append(row)
            if not example and ci and _pct(r["ci_low"]) != _pct(r["ci_high"]):  # an interval with a width
                example = (
                    f"`{row[5]}` for `{r['tool']}` ({dim}): in the average repository a share of {_pct(r['rate'])} of "
                    "its items are reported by another tool too.",
                    f"Resampling the repositories puts that average between {_pct(r['ci_low'])} and "
                    f"{_pct(r['ci_high'])}.",
                    f"Over all its {_n(r['items'])} items at once the share is {_pct(r['rate_pooled'])}, and no other "
                    f"tool reports {_pct(r['exclusivity_pooled'])} of them at all.",
                )
        header = ["rank", "tool", COUNTS_AS, "repos", "items", "rate [95 % CI]", "pooled", "exclusivity",
                  "exclusivity pooled", "coverage"]  # fmt: skip
        if dim == "algorithm":
            header += ["DS support", "DS sens. / spec."]
        lines += [f"#### {dim}", ""] + md_table(header, table, "rllrrrrrrr" + "rr" * (dim == "algorithm")) + [""]
    lines += _check(CAVEAT, "The order is no ranking claim: a tool that reports little and only the obvious has a "
                            "high rate, so `coverage` stands next to it.",
                            f"The ranking by F1 is {DETECTION.id}'s.")  # fmt: skip
    if tailored:
        lines += _check(CAVEAT, "Pairs a tool was tuned on are left out, and tools that count as one never confirm "
                                "each other.")  # fmt: skip
    else:
        lines += _check(CAVEAT, "Tools that count as one never confirm each other.")
    lines += _columns(
        [
            ("rank", "the position in that order, only for tools with items in at least 3 repositories and at least "
             "10 items in total.", "`–`: too little, and then no interval either."),
            COUNTS_AS_COLUMN,
            ("repos", "where the tool reports."),
            ("items", "what it reports.",
             "For `algorithm` an item is an algorithm in a repository, for a parameter (algorithm, value) such as "
             "(AES, key size 256), for `location` (algorithm, call site)."),
            ("rate [95 % CI]", "the share of the tool's items that another tool reports too, for a parameter the "
             "same value, for `location` the same call site.",
             "It is computed per repository and then averaged over the repositories, so one large repository does "
             "not decide it.",
             f"The brackets are a 95 % bootstrap confidence interval: the repositories resampled {BOOTSTRAP_SAMPLES} "
             "times, the range that holds the middle 95 % of the averages.",
             "A wide range means few repositories or very different ones."),
            ("pooled", "the same share over all the tool's items at once, so large repositories weigh more."),
            ("exclusivity", "the share of its items no other tool reports at all.",
             "Like `rate` it is computed per repository and then averaged over the repositories.",
             f"Agreement cannot tell whether these are findings the others miss or false positives, {DETECTION.id} "
             "can."),
            ("exclusivity pooled", "the same share over all the tool's items at once."),
            ("coverage", "of the repository's majority items (those at least half of the tools that ran there "
             "report), the share the tool reports, averaged over the repositories.",
             "A recall proxy next to `rate`'s precision proxy.",
             "Empty for `location`, where call sites are compared by window, not by equality."),
            ("DS support", "Dawid-Skene's likelihood that an item is real, averaged over the tool's items "
             "(algorithm only)."),
            ("DS sens. / spec.", "Dawid-Skene's estimate of how often the tool reports an item that is there "
             "(sensitivity) and stays silent on one that is not (specificity)."),
        ]
    )  # fmt: skip
    if example:
        lines += _example(*example)
    lines += _background("Dawid-Skene", _text(
        "Dawid-Skene is a second model of the same agreement.",
        "From the pattern of who reports what, it estimates for each tool how often it reports an item that is there "
        "and stays silent on one that is not, and for each item how likely it is real.",
    ))  # fmt: skip
    return lines + [line for block in checks.values() for line in block]


def _leave_one_out(loo: list[dict], dims: list[str]) -> list[str]:
    """The ranking without each tool in turn (loo-run<i>.csv), one row per dimension of `dims`."""
    by_dim: dict[str, list[dict]] = defaultdict(list)
    for r in loo:
        by_dim[r["dimension"]].append(r)
    table = []
    for dim in dims:
        taus = [
            (_float(r["kendall_tau"]), r["left_out"])
            for r in by_dim.get(dim, [])
            if _float(r["kendall_tau"]) is not None
        ]
        if taus:
            lo = min(taus)
            moved = [(_float(r.get("rate_change")), r.get("rate_change_tool"), r["left_out"])
                     for r in by_dim.get(dim, []) if _float(r.get("rate_change")) is not None]  # fmt: skip
            most = max(moved, key=lambda m: abs(m[0])) if moved else None
            table.append([dim, f"{fixed(lo[0], 2)} (without {lo[1]})", fixed(statistics.mean(t for t, _ in taus), 2),
                          f"{signed(most[0], 2)} ({most[1]}, without {most[2]})" if most and most[1] else
                          fixed(0.0, 2) if most else ""])  # fmt: skip
    if not table:
        return []
    lines = ["#### Leave one tool out", ""]
    lines += _text(
        "Do the rates depend on one tool?",
        "Each tool is left out in turn and the others scored and ranked again, one row per dimension.",
    )
    lines += md_table(["dimension", "lowest tau", "mean tau", "largest rate change"], table, "llll") + [""]
    lines += _columns(
        [
            ("lowest tau", "Kendall's tau between that ranking and the full one, with the tool whose removal changes "
             "the order most.", "1 is the same order, 0 unrelated, -1 reversed."),
            ("mean tau", "the mean over all removals."),
            ("largest rate change", "the largest change of a remaining tool's confirmation rate over all removals, "
             "with that tool and the removal that causes it.",
             "The rate is the mean of the tool's per-repository rates, as in the tables above."),
        ]
    )  # fmt: skip
    return lines


def _groupings(rows: list[dict], *, llm: bool = False) -> list[str]:
    """The ranking under other groupings of the tools (grouping-run<i>.csv): the sensitivity check of which tools
    count as one. Left out when the table holds the declared grouping alone, and the grouping that merges the LLM
    workers shows only where one ran (`llm`)."""
    others = [r for r in rows if r["grouping"] != "declared" and (llm or r["grouping"] != "llm-merged")]
    if not others:
        return []
    names = list(dict.fromkeys(r["grouping"] for r in others))
    by = {(r["dimension"], r["grouping"]): r for r in rows}
    table = []
    for dim in dict.fromkeys(r["dimension"] for r in rows):
        cells = [dim]
        for g in names:
            r = by.get((dim, g))
            tau = _float(r.get("kendall_tau")) if r else None
            cells.append(f"{fixed(tau, 2)} ({r['voter_groups']} tools)" if tau is not None else "")
        table.append(cells)
    algo = by.get(("algorithm", "per-tool"))
    lines = [f"#### {SENSITIVITY}", ""]
    lines += _text(
        "Does the ranking depend on which tools count as one?",
        "One row per dimension, one column per alternative grouping (`grouping-run<i>.csv`).",
        "The matcher's groups stay the same, so a change is the grouping's effect alone.",
    )
    lines += md_table(["dimension", *names], table, "l" + "l" * len(names)) + [""]
    moved = []
    for dim in dict.fromkeys(r["dimension"] for r in rows):
        cells = []
        for g in names:
            r = by.get((dim, g)) or {}
            change = _float(r.get("rate_change"))
            tool = r.get("rate_change_tool")
            cells.append("" if change is None else f"{signed(change, 2)} ({tool})" if tool else fixed(0.0, 2))
        if any(cells):
            moved.append([dim, *cells])
    if moved:
        lines += _text(
            "The largest change of a tool's confirmation rate under each grouping against the declared one, with "
            "that tool (the mean of its per-repository rates, as in the tables above).",
        )
        lines += md_table(["dimension", *names], moved, "l" + "l" * len(names)) + [""]
    if algo and algo.get("ranking"):
        lines += _text(f"Algorithm ranking with every tool on its own: {algo['ranking'].replace(';', ', ')}.")
    labels = {
        "per-tool": "every tool on its own, so tools sharing their detection logic then confirm each other.",
        "llm-merged": "the LLM workers as one tool.",
        "engine-merged": "the tools of one pattern engine family as one tool (semgrep and its fork opengrep), "
                         "whatever their rules.",
    }  # fmt: skip
    cell = ("Kendall's tau between the ranking under the declared grouping and under that one (1 is the same order), "
            "with the number of tools that grouping counts.")  # fmt: skip
    if len(names) == 1:  # one column: what the grouping is, then what its cells hold
        return lines + _columns([(names[0], labels.get(names[0], ""), "A cell is " + cell)])
    return lines + _columns([(f"{names[0]} … {names[-1]}", cell), *((g, labels[g]) for g in names if g in labels)])


# ----- Detection -----


MUTANT_PATCHES = 12  # patches shown in the summary (all are in mutants.csv and mutants.json)


def _mutation(
    mutants: list[dict], rows: list[dict], rates: list[dict], scores: list[dict] | None = None,
    bridge: list[dict] | None = None,
) -> list[str]:  # fmt: skip
    if not mutants:
        return []
    calls = [m for m in mutants if m.get("kind") != "decoy"]
    decoys = [m for m in mutants if m.get("kind") == "decoy"]
    decoy_rows = [r for r in rows if r.get("kind") == "decoy"]
    rows = [r for r in rows if r.get("kind") != "decoy"]  # the detection table judges the injected calls
    styles = list(dict.fromkeys(m["style"] for m in calls))
    by_lang: dict[str, int] = defaultdict(int)
    for m in mutants:
        by_lang[m["language"]] += 1
    per_lang = ", ".join(
        f"{lang} {_n(n)}" for lang, n in sorted(by_lang.items(), key=lambda kv: _lang_key(kv[0] or ""))
    )
    lines = [DETECTION.heading(), ""]
    lines += _text(
        DETECTION.question,
        "A mutant is a copy of a repository with one known piece of code inserted, so here there is ground truth.",
        f"{_count(len(mutants), 'mutant')} in "
        f"{_count(len({m['repo'] for m in mutants}), 'repository', 'repositories')} "
        f"(mutants per language: {per_lang}): {_count(len(calls), 'injected call')} and "
        f"{_count(len(decoys), 'injected decoy')} (`mutants.csv`).",
    )
    lines += _background("What is injected", _bullets(
        [
            ("Injected call", "one snippet of the catalog (`mutation/catalog/`), inserted into a first-party function "
             "that has a caller, in one style.",
             "`direct` names the algorithm in the call, `indirect` passes its name through a variable, `wrapper` "
             "puts the call into a helper."),
            ("Injected decoy", "code that names or resembles cryptography without using it.",
             "A comment or a log message naming algorithms, a CRC32 checksum, a Base64 encoding, a variable named "
             "after an algorithm, a hex constant that looks like a key, a URL ending in `.sha256` or a path naming a "
             "certificate file."),
            ("New records only", "only records that the tool's run on the original does not have count."),
        ],
        code=False,
    ))  # fmt: skip
    lines += ["### Injected calls found", ""]
    lines += _text("Does the tool report the inserted call?", "One row per language and tool.")
    cell = {(r["tool"], r["language"], r["style"], r["dimension"]): r for r in rates}
    pairs = sorted({(r["tool"], r["language"]) for r in rows}, key=lambda tl: (_lang_key(tl[1] or ""), tl[0]))
    table = []
    for tool, lang in pairs:

        def show(style: str, dim: str, tool: str = tool, lang: str = lang) -> str:
            r = cell.get((tool, lang, style, dim))
            return f"{_pct(r['rate'])} ({_n(r['detected'])}/{_n(r['mutants'])})" if r else ""

        ok = [r for r in rows if (r["tool"], r["language"]) == (tool, lang) and r.get("status") == "ok"]
        masked = sum(_true(r.get("masked")) for r in ok)
        table.append(
            [lang, tool]
            + [show(st, "found_lines") for st in [*styles, "all"]]
            + [show("all", "found_site"), show("all", "found_repo"), masked, len(ok)]
        )
    header = ["language", "tool", *styles, "all", "call line ±2, all", "repository, all", "masked", "judged"]
    lines += md_table(header, table, "ll" + "r" * (len(header) - 2)) + [""]
    lines += _snippet_balance(calls)
    failed = Counter(r.get("status") or "missing" for r in rows if r.get("status") != "ok")
    if failed:
        why = ", ".join(
            f"{_n(n)} {'unsupported (a language the tool does not support)' if st == 'unsupported' else st}"
            for st, n in sorted(failed.items(), key=lambda kv: (-kv[1], kv[0]))
        )
        lines += _check(CAVEAT, f"Not judged: {_n(sum(failed.values()))} injected call × tool, by the status of the "
                                f"run on the mutant: {why}.", "`original <status>` is the original's, and `status` "
                                "in `mutation.csv` has each.")  # fmt: skip
    series = f"{styles[0]} … {styles[-1]}" if len(styles) > 1 else styles[0] if styles else "style"
    lines += _columns(
        [
            (series, "mutants of that style where a new record of the expected algorithm appears on one of the "
             "inserted lines, imports excluded.", "That is the bar exam's rule: an item counts as found on its own "
             "lines."),
            ("all", "the same over all styles together, as the mean of the per-repository rates (the scores below "
             "pool the calls instead, so the two differ where repositories have different numbers of judged calls)."),
            ("call line ±2, all", "stricter: within two lines of the line naming the algorithm.",
             "A snippet of several statements loses the tools that put the record on another one, such as Go's "
             "`cipher.NewGCM` four lines below `aes.NewCipher`."),
            ("repository, all", "the algorithm appears in the tool's results for the mutant and was not in them for "
             "the original, wherever it is.", "Empty when every mutant is `masked`."),
            ("masked", "mutants whose original already has the algorithm, so the repository level cannot tell."),
            ("judged", "mutants with an ok run on both the mutant and the original."),
            ("rate (detected/judged)", "a cell: the rate is the mean of the per-repository rates "
             "(`mutation-rates.csv`), so with several repositories it can differ from detected/judged.",
             "With repeated runs a mutant counts as detected when most runs detect it.",
             "Per mutant and tool: `mutation.csv`."),
        ]
    )  # fmt: skip
    eg = next(((row, st, c) for row in table for st, c in zip(styles, row[2:], strict=False) if c), None)
    if eg:
        row, st, c = eg
        detected, judged = c.split("(")[1].rstrip(")").split("/")
        lines += _example(
            f"`{c}` under `{st}` for `{row[1]}` in {row[0]}: `{row[1]}` reported the inserted algorithm on the "
            f"inserted lines in {detected} of the {judged} judged {st} mutant(s)."
        )
    lines += _snippets(calls, rows, styles)
    lines += _mutation_scores(scores or [])
    lines += _decoys_hit(decoy_rows)
    lines += _offedit(scores or [])
    lines += _bridge(bridge or [])
    patches: list[str] = []
    for m in mutants[:MUTANT_PATCHES]:
        patches += [f"`{m['variant']}` in `{m['repo']}`, `{m['file']}:{m['call_line']}` ({m['host']}):", ""]
        patches += ["```diff", m.get("patch") or "", "```", ""]
    shown = min(MUTANT_PATCHES, len(mutants))
    lines += _details(f"{LIST} Mutant patches (the first {shown} of {_n(len(mutants))})", patches)
    return lines


SNIPPET_BALANCE = 0.5  # a language's least injected snippet has at least this share of the most injected one's calls


def _snippet_balance(calls: list[dict]) -> list[str]:
    """The check under the detection table: whether every snippet of a language is injected about equally often
    (`SNIPPET_BALANCE`). A snippet goes only where its library is declared, so a corpus where few repositories declare
    one gets few of its calls, and a pooled recall then weighs the other snippets more."""
    per_lang: dict[str, Counter] = defaultdict(Counter)
    for m in calls:
        per_lang[m["language"]][m["snippet"]] += 1
    spans, uneven = [], []
    for lang, counts in sorted(per_lang.items(), key=lambda kv: _lang_key(kv[0] or "")):
        (least, lo), (most, hi) = (
            min(counts.items(), key=lambda kv: (kv[1], kv[0])),
            max(counts.items(), key=lambda kv: (kv[1], kv[0])),
        )
        spans.append(f"{lang} {_n(lo)}" if lo == hi else f"{lang} {_n(lo)} to {_n(hi)}")
        if lo < SNIPPET_BALANCE * hi:
            uneven.append(f"{lang} from {_n(lo)} (`{least}`) to {_n(hi)} (`{most}`)")
    if not spans:
        return []
    if uneven:
        return _check(
            CAVEAT,
            f"The snippets are not injected equally often: calls per snippet in {', in '.join(uneven)}.",
            "A snippet goes only into a repository that declares its library.",
            "The pooled recall below weighs the frequent snippets more.",
        )
    return _check(OK, f"Every snippet is injected about equally often: calls per snippet {', '.join(spans)}.")


STYLE_GAP = 0.5  # a tool finds a snippet "in some styles only" when its recall differs this much between two styles


def _snippet_libraries(calls: list[dict]) -> dict[tuple[str, str], str]:
    """Per (language, snippet) the library its call comes from, as the catalog names it (`requires`): a package the
    host has to declare, else the standard library. Read from the catalog only when it is the mutants' version."""
    from mutation.catalog import CatalogError, load_catalog  # the catalog is data: no harness runs here

    out: dict[tuple[str, str], str] = {}
    for lang, version in sorted({(m["language"], m.get("catalog_version") or "") for m in calls}):
        try:
            catalog = load_catalog(lang)
        except (CatalogError, OSError):
            continue
        if catalog.version != version:
            continue
        for s in catalog.snippets:
            packages = sorted({k for form in s.forms for k in form.requires if k != catalog.language})
            standard = any(not set(form.requires) - {catalog.language} for form in s.forms)
            out[(lang, s.id)] = ", ".join((["standard library"] if standard else []) + packages)
    return out


def _snippets(calls: list[dict], rows: list[dict], styles: list[str]) -> list[str]:
    """Injected calls found per snippet (mutation.csv, the judged calls): one row per language and snippet with the
    library of its call and one column per tool, then the hosts in which a tool finds nothing, the calls no tool of
    their language finds, and the snippets a tool finds in some styles only (`STYLE_GAP`)."""
    judged = [r for r in rows if r.get("status") == "ok"]
    if not judged:
        return []
    tools = sorted({r["tool"] for r in judged})
    injected = Counter((m["language"], m["snippet"]) for m in calls)
    library = _snippet_libraries(calls)
    found: dict[tuple, list[int]] = defaultdict(lambda: [0, 0])  # (language, snippet, tool) -> [found, judged]
    by_style: dict[tuple, dict[str, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    host: dict[tuple, int] = defaultdict(int)  # (language, tool, repo) -> calls found
    by_call: dict[tuple, bool] = defaultdict(bool)  # (language, snippet, style, repo, variant) -> found by a tool
    for r in judged:
        hit = _true(r.get("found_lines"))
        for cell in (found[(r["language"], r["snippet"], r["tool"])], by_style[(r["language"], r["tool"],
                     r["snippet"])][r["style"]]):  # fmt: skip
            cell[0] += hit
            cell[1] += 1
        host[(r["language"], r["tool"], r["repo"])] += hit
        by_call[(r["language"], r["snippet"], r["style"], r["repo"], r["variant"])] |= hit

    def cell(lang: str, snippet: str, tool: str) -> str:
        hit, n = found.get((lang, snippet, tool), (0, 0))
        return "–" if not n else _n(hit) if n == injected[(lang, snippet)] else f"{_n(hit)}/{_n(n)}"

    order = sorted(injected, key=lambda ls: (_lang_key(ls[0] or ""), ls[1]))
    table = [[lang, snippet, library.get((lang, snippet), ""), injected[(lang, snippet)],
              *(cell(lang, snippet, t) for t in tools)] for lang, snippet in order]  # fmt: skip
    lines = ["### Injected calls found per snippet", ""]
    lines += _text("Which snippets does a tool find?", "One row per language and snippet, one column per tool.")
    lines += md_table(["language", "snippet", "library", "calls", *tools], table, "lll" + "r" * (1 + len(tools))) + [""]
    hosts = Counter((lang, tool) for (lang, tool, _), n in host.items())
    blind = Counter((lang, tool) for (lang, tool, _), n in host.items() if not n)
    if blind:
        listed = ", ".join(f"`{tool}` in {lang} {_n(n)} of {_n(hosts[(lang, tool)])}" for (lang, tool), n in sorted(
            blind.items(), key=lambda kv: (_lang_key(kv[0][0] or ""), kv[0][1])))  # fmt: skip
        lines += _check(CAVEAT, f"Repositories in which a tool finds none of its injected calls: {listed}.")
    else:
        lines += _check(OK, "Every tool finds an injected call in every repository.")
    missed = Counter(key[:3] for key, hit in by_call.items() if not hit)
    per_style = Counter(key[:3] for key in by_call)
    if missed:
        ordered = sorted(missed.items(), key=lambda kv: (_lang_key(kv[0][0] or ""), kv[0][1], kv[0][2]))
        listed = ", ".join(f"{lang} `{snippet}` {style} {_n(n)} of {_n(per_style[(lang, snippet, style)])}"
                           for (lang, snippet, style), n in ordered)  # fmt: skip
        lines += _check(CAVEAT, f"{_n(sum(missed.values()))} of the {_n(len(by_call))} injected calls are found by "
                                f"no tool of their language: {listed}.")  # fmt: skip
    else:
        lines += _check(OK, "Every injected call is found by a tool of its language.")
    lines += _columns(
        [
            (
                "library",
                "where the snippet's call comes from, as the catalog names it (`requires`).",
                "A snippet with a package goes only into a repository that declares the package.",
            ),
            ("calls", "the injected calls of the snippet in the language."),
            (
                f"{tools[0]} … {tools[-1]}" if len(tools) > 1 else tools[0],
                "the calls the tool finds on the inserted lines, imports excluded.",
                "`found/judged` where the tool has fewer judged calls than were injected.",
                "`–`: the tool does not run in the language.",
            ),
        ]
    )
    uneven = []
    for (lang, tool, snippet), per in sorted(by_style.items(), key=lambda kv: (_lang_key(kv[0][0] or ""), kv[0][1:])):
        rates = [hit / n for hit, n in per.values() if n]
        if rates and max(rates) - min(rates) >= STYLE_GAP:
            uneven.append([lang, tool, snippet, *(f"{_n(per[st][0])}/{_n(per[st][1])}" if per[st][1] else ""
                                                  for st in styles)])  # fmt: skip
    if uneven:
        body = _text(f"A tool and a snippet whose recall differs by {STYLE_GAP} or more between two styles, as "
                     "`found/judged` per style.")  # fmt: skip
        body += md_table(["language", "tool", "snippet", *styles], uneven, "lll" + "r" * len(styles))
        lines += _details(f"{LIST} Snippets a tool finds in some styles only ({_n(len(uneven))})", body)
    return lines


def _decoys_hit(rows: list[dict]) -> list[str]:
    """The decoys a tool reports, by decoy kind (mutation.csv, the judged decoys): one row per language and tool with
    a hit, one column per kind."""
    judged = [r for r in rows if r.get("status") == "ok"]
    hit: dict[tuple, Counter] = defaultdict(Counter)
    seen: dict[tuple, Counter] = defaultdict(Counter)
    for r in judged:
        seen[(r["language"], r["tool"])][r["snippet"]] += 1
        hit[(r["language"], r["tool"])][r["snippet"]] += _true(r.get("false_positive"))
    pairs = sorted((k for k, c in hit.items() if sum(c.values())), key=lambda k: (_lang_key(k[0] or ""), k[1]))
    if not pairs:
        return []
    kinds = sorted({kind for k in pairs for kind, n in hit[k].items() if n})
    table = [[lang, tool, sum(seen[(lang, tool)].values()), sum(hit[(lang, tool)].values()),
              *(f"{_n(hit[(lang, tool)][kind])}/{_n(seen[(lang, tool)][kind])}" if hit[(lang, tool)][kind] else ""
                for kind in kinds)] for lang, tool in pairs]  # fmt: skip
    lines = ["### Decoys hit, by kind", ""]
    lines += _text("Which decoys does a tool report?", "One row per language and tool with a hit.")
    lines += md_table(["language", "tool", "decoys", "hit", *kinds], table, "ll" + "r" * (2 + len(kinds))) + [""]
    lines += _columns(
        [
            ("decoys", "the judged injected decoys of the tool in the language."),
            ("hit", "those with a new crypto record on their inserted lines, imports excluded."),
            (
                f"{kinds[0]} … {kinds[-1]}" if len(kinds) > 1 else kinds[0],
                "the hits of that decoy kind as `hit/judged`, empty without a hit.",
                "A hit says that a record lies on the decoy's lines: `mutation.csv` and the tool's CBOM show whether "
                "it reports the decoy or a call next to it.",
            ),
        ]
    )
    return lines


def _mutation_scores(scores: list[dict]) -> list[str]:
    """Recall, precision and F1 on the injected items (mutation-scores.csv), style `all`."""
    rows = [s for s in scores if s.get("style") == "all"]
    if not rows:
        return []
    lines = ["### Recall, precision and F1 on the injected items", ""]
    lines += _text(
        "The injected calls are the positives, the injected decoys the negatives, both known exactly, so recall, "
        "precision and F1 are real here.",
        "One row per language and tool, pooled over its judged mutants (`mutation-scores.csv`).",
    )
    no_decoys = not any(_int(s.get("decoys")) for s in rows)

    def ci(v, lo, hi) -> str:
        """A value with its interval, `0.78 [0.74, 0.82]`, the value alone without one."""
        text = _pct(v)
        return f"{text} [{_pct(lo)}, {_pct(hi)}]" if text and _pct(lo) and _pct(hi) else text

    f1 = ci

    table = []
    for s in sorted(rows, key=lambda s: (_lang_key(s["language"] or ""), s["tool"])):
        table.append(
            [
                s["language"],
                s["tool"],
                s["calls"],
                ci(_float(s["recall"]), _float(s.get("recall_low")), _float(s.get("recall_high"))),
                _pct(s["recall_group"]),
                s["decoys"],
                s["decoys_hit"],
                _pct(s["precision"]) if s.get("precision") not in (None, "") else "",
                f1(s.get("f1"), s.get("f1_low"), s.get("f1_high")),
            ]
        )
    header = ["language", "tool", "calls", "recall [95 % CI]", "recall group", "decoys", "hit", "precision",
              "F1 [95 % CI]"]  # fmt: skip
    lines += md_table(header, table, "ll" + "r" * (len(header) - 2)) + [""]
    if no_decoys:
        lines += _check(CAVEAT, "No decoys were injected in this experiment (`decoys: 0`), so precision and F1 "
                                "are empty: recall only.")  # fmt: skip
    lines += _check(CAVEAT, "The injected calls are plain uses of the catalog's APIs, and the negatives are the eight "
                            "decoy kinds.")  # fmt: skip
    lines += _columns(
        [
            ("calls", "judged injected calls, with an ok run on the mutant and on the original."),
            ("recall [95 % CI]", "the share of the calls with a new record of the expected algorithm on one of the "
             "inserted lines, imports excluded, all styles together, with the 95 % bootstrap interval over "
             "repositories.", "An interval only where the support rule of the scores holds (3 repositories, 10 "
             "calls)."),
            ("recall group", "the same leniently: a record of the algorithm's group."),
            ("decoys", "judged injected decoys."),
            ("hit", "decoys with any new crypto record on their inserted lines, imports excluded."),
            ("precision", "calls found / (calls found + decoys hit).", "Empty when no decoys were injected."),
            ("F1 [95 % CI]", "the harmonic mean of recall and precision, with its interval.",
             "Empty when no decoys were injected."),
        ]
    )  # fmt: skip
    eg = next((row for row in table if row[8]), None) or next((row for row in table if row[3]), None)
    if eg:
        if eg[8]:
            lines += _example(
                f"F1 `{eg[8]}` for `{eg[1]}` in {eg[0]}: it found a share of {eg[3].split(' ')[0]} of its {eg[2]} "
                f"injected calls on the inserted lines and reported {eg[6]} of the {eg[5]} injected decoys.",
                f"So its precision over the injected items is {eg[7] or 'undefined'}.",
            )
        else:
            lines += _example(f"`{eg[1]}` found a share of {eg[3].split(' ')[0]} of its {eg[2]} injected calls in "
                              f"{eg[0]} on the inserted lines.")  # fmt: skip
    return lines


def _offedit(scores: list[dict]) -> list[str]:
    """Detection's side finding: the changes a tool reports outside the inserted lines (mutation-scores.csv, style
    `all`), read against its run-to-run noise floor from a stability experiment (`--baseline`)."""
    rows = [s for s in scores if s.get("style") == "all" and s.get("offedit_share") not in (None, "")]
    if not rows:
        return []
    lines = ["### Changes off the edit", ""]
    lines += _text(
        "A mutant differs from its original by one inserted piece of code, so everything else a tool reports should "
        "stay the same.",
        "It does not always: one row per language and tool over its judged mutants, calls and decoys together "
        "(`mutation-scores.csv`).",
    )
    table = []
    for s in sorted(rows, key=lambda s: (_lang_key(s["language"] or ""), s["tool"])):
        judged = _int(s.get("calls")) + _int(s.get("decoys"))
        floor = ""
        if s.get("baseline_changed") not in (None, ""):
            floor = f"{_pct(s['baseline_changed'])} ({_pct(s.get('baseline_flux'))})"
        table.append(
            [
                s["language"],
                s["tool"],
                judged,
                s["offedit_mutants"],
                _pct(s["offedit_share"]),
                _num(s.get("extra_units_median")),
                _num(s.get("extra_sites_median")),
                floor,
            ]
        )
    header = ["language", "tool", "mutants", "with changes", "share", "extra identities", "extra sites", "noise floor"]
    lines += md_table(header, table, "ll" + "r" * 6) + [""]
    lines += _check(CAVEAT, "This is a finding about the tools, never folded into recall, precision or F1.")
    lines += _columns(
        [
            ("mutants", "the judged mutants, calls and decoys."),
            ("with changes", "mutants where the tool's report of the mutant has something new outside the inserted "
             "lines: an algorithm (`extra_units`, besides the injected one and what it implies) or a located finding "
             "(`extra_sites`).", "An algorithm without a location counts too, since nothing places it on the edit.",
             "What a tool reports on the inserted lines belongs to the injected code, and a decoy hit there counts "
             "under precision instead.", "The original's findings moved by the insertion are not new.",
             "Lost findings are in `mutation.csv` (`lost_units`, `lost_sites`)."),
            ("share", "their share of the judged mutants."),
            ("extra identities", "the median over the mutants with changes, so how much changes when something does.",
             "Empty without any.", "The files call an item's identity `unit` (`extra_units`, `lost_units`)."),
            ("extra sites", "the same for located findings.", "A tool without locations has no sites, so it counts "
             "identities only."),
            ("noise floor", "the same tool on unchanged code in a stability experiment (`--baseline`): the share of "
             "repositories whose repeated runs differ at all.",
             "In brackets the mean share of its items that come and go between runs (`flux` in that experiment's "
             "`stability.csv`).", "Empty without a baseline."),
        ]
    )  # fmt: skip
    eg = next((row for row in table if _int(row[3])), None) or table[0]
    lines += _example(
        f"`{eg[4]}` for `{eg[1]}` in {eg[0]}: of its {_n(eg[2])} judged mutants, {_n(eg[3])} came back with something "
        "new outside the inserted lines.",
        f"On unchanged code a share of {eg[7].split(' ')[0]} of its repositories vary between runs." if eg[7] else "",
    )
    lines += _background("Reading it against the noise floor", _text(
        "A share of changes near the floor is the tool's own non-determinism.",
        "One far above it is an effect of the edit on untouched code: a changed analysis, a different ranking of "
        "files, a time limit hit elsewhere.",
    ))  # fmt: skip
    return lines


def _bridge(bridge: list[dict]) -> list[str]:
    """Detection against Agreement (bridge-run<i>.csv): confirmation rate against F1, per language and over all
    cells."""
    summary = [r for r in bridge if r.get("tool") == "all"]
    if not summary:
        return []
    lines = [f"### Does agreement predict detection? (the bridge to {AGREEMENT.id})", ""]
    lines += _text(
        "Per language, each tool's confirmation rate on this experiment's original repositories is set against its F1 "
        "on the injected items (`bridge-run<i>.csv`, one cell per tool and language).",
        f"The confirmation rate is {AGREEMENT.id}'s: the share of its algorithm items at L4 that another tool "
        "confirms.",
    )

    def coef(v) -> str:
        return fixed(v, 2)  # two decimals, as every other τ in this summary

    table = [[r["language"], r["n"], coef(r.get("spearman")), coef(r.get("kendall_tau"))] for r in summary]
    lines += md_table(["language", "cells", "Spearman", "Kendall τ"], table, "lrrr") + [""]
    lines += _columns(
        [
            ("language", "`all` pools the cells of every language."),
            ("cells", "the tool and language cells compared."),
            ("Spearman", "the rank correlation over the cells."),
            ("Kendall τ", "between the two rankings, 1 the same order, 0 unrelated, −1 reversed.",
             "Empty with fewer than three cells."),
        ]
    )  # fmt: skip
    eg = next((row for row in table if row[2]), None)
    if eg:
        lines += _example(
            f"Spearman `{eg[2]}` for {eg[0]}: over its {eg[1]} cells (tool and language), the order by confirmation "
            "rate and the order by "
            "F1 agree to that degree, where 1 would be the same ranking and -1 the reverse one."
        )
    return lines


# ----- stability and LLM usage -----


def _stability(rows: list[dict], repetitions: int | None = None) -> list[str]:
    """Run-to-run stability per tool (stability.csv: a row per tool and repository with at least two runs to
    compare). `repetitions`: how often the experiment ran each pair, to name the pairs that lost a run."""
    if not rows:
        return []
    by_tool: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_tool[r["tool"]].append(r)
    table = []
    for tool in sorted(by_tool):
        rs = by_tool[tool]
        table.append(
            [
                tool,
                len(rs),
                f"{fixed(statistics.mean(_float(r['jaccard_mean']) or 0 for r in rs), 2)}",
                f"{fixed(min(_float(r['jaccard_min']) or 0 for r in rs), 2)}",
                f"{fixed(statistics.mean(_float(r['records_cv']) or 0 for r in rs), 2)}",
                sum(len((r.get("unstable") or "").split(";")) if r.get("unstable") else 0 for r in rs),
                _pct(statistics.mean(_float(r.get("flux")) or 0 for r in rs)),
                _pct(sum(1 for r in rs if (_float(r.get("flux")) or 0) > 0) / len(rs)),
            ]
        )
    lines = [f"## {STABILITY}", ""]
    lines += _text(
        *STABILITY_NOTE,
        "Does a tool report the same when it runs again on the same code?",
        "One row per tool, over the repositories it ran on more than once (`stability.csv`).",
    )
    lines += md_table(
        ["tool", "repos", "Jaccard mean", "Jaccard min", "records CV", "unstable items", "flux", "repos changed"], table
    )
    lines += [""] + _check(CAVEAT, "Where runs were repeated, the scores use each tool's consensus: the items present "
                                   "in more than half of its runs.")  # fmt: skip
    # a repetition without a result leaves fewer runs to compare: the table then speaks of the completed ones only
    most = repetitions or max(_int(r.get("runs")) for r in rows)
    fewer = sorted((r["tool"], r["repo"], _int(r.get("runs"))) for r in rows if _int(r.get("runs")) < most)
    if fewer:
        pairs = ", ".join(f"`{tool}` on `{repo}` ({n} of {most})" for tool, repo, n in fewer)
        lines += _check(
            CAVEAT,
            f"Fewer than {most} runs compared, since a repetition gave no result: {pairs}.",
            f"The numbers there hold for the runs that completed, and {_link('Runs')} lists the others.",
        )
    lines += _columns(
        [
            ("Jaccard mean", "for each pair of runs on a repository, the items both report divided by the items either "
             "reports (1.00 = identical), averaged per repository, then over the repositories."),
            ("Jaccard min", "the lowest pair of runs anywhere."),
            ("records CV", "how much the number of records varies between runs (standard deviation / mean, 0 = always "
             "the same count)."),
            ("unstable items", "items that appear in some runs but not in most."),
            ("flux", "the mean share of a tool's items on a repository that are not in every run (0.00 = every run "
             "reports the same items).",
             f"With `repos changed` it is the noise floor {DETECTION.id} reads its changes off the edit against "
             "(`report "
             "--baseline <this experiment>`)."),
            ("repos changed", "the share of its repositories where the runs differ at all."),
        ]
    )  # fmt: skip
    return lines


def llm_ran(runs: list[dict]) -> bool:
    """Whether an LLM worker ran in the experiment: a stored run recorded LLM requests (runs.csv `requests`). The
    summary of an experiment without one says nothing of LLM workers, their tokens and costs or `--merge-llm`."""
    return any(r.get("requests") for r in runs)


def _llm(rows: list[dict], scores: list[dict] | None = None) -> list[str]:
    if not llm_ran(rows):
        return []
    usage: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r.get("requests"):
            usage[r["tool"]].append(r)
    found = {r["tool"]: r for r in scores or [] if r.get("dimension") == "algorithm"}
    table, cost_table = [], []
    versions = set()
    for tool in sorted(usage):
        rs = usage[tool]
        inputs = [_int(r.get("input_tokens")) for r in rs]
        outputs = [_int(r.get("output_tokens")) for r in rs]
        models = sorted({m for r in rs for m in (r.get("models_answered") or "").split(";") if m})
        chunks_total = sum(_int(r.get("chunks_total")) for r in rs)
        skipped = sum(_int(r.get("chunks_skipped")) for r in rs)
        capped = sum(1 for r in rs if _int(r.get("chunks_skipped")) > 0)
        table.append(
            [
                tool,
                len(rs),
                sum(_int(r.get("requests")) for r in rs),
                sum(_int(r.get("requests_failed")) for r in rs) or "",
                chunks_total,
                f"{_n(skipped)} ({_n(capped)} runs)" if skipped else "",
                sum(inputs),
                sum(_int(r.get("cached_input_tokens")) for r in rs),
                sum(outputs),
                sum(_int(r.get("reasoning_tokens")) for r in rs) or "",
                f"{fixed(statistics.median(inputs), 0)}",
                f"{fixed(statistics.median(outputs), 0)}",
                ", ".join(models),
            ]
        )
        costs = [c for r in rs if (c := _float(r.get("cost_usd"))) is not None]
        if costs:
            versions |= {r.get("price_table_version") for r in rs if r.get("price_table_version")}
            total = sum(costs)
            items = _int(found.get(tool, {}).get("items"))
            confirmed = _int(found.get(tool, {}).get("confirmed"))
            cost_table.append(
                [
                    tool,
                    len(costs),
                    f"{fixed(total, 2)}",
                    f"{fixed(statistics.median(costs), 3)}",
                    f"{fixed(total / items, 4)}" if items else "",
                    f"{fixed(total / confirmed, 4)}" if confirmed else "",
                    ", ".join(sorted({r.get("priced_model") or "" for r in rs if r.get("priced_model")})),
                ]
            )
    lines = ["## LLM usage", ""]
    lines += _text("What the LLM providers reported, summed over all runs with requests (failed runs included), one "
                   "row per LLM worker.")  # fmt: skip
    header = [
        "tool", "runs", "requests", "failed", "chunks", "skipped", "input tokens", "cached", "output tokens",
        "reasoning", "median input", "median output", "models answered",
    ]  # fmt: skip
    lines += md_table(header, table, "l" + "r" * (len(header) - 2) + "l") + [""]
    lines += _columns(
        [
            ("requests", "the requests sent."),
            ("failed", "those that failed after the provider's retries."),
            ("chunks", "the pieces the selected source files were cut into, one request each."),
            ("skipped", "chunks over `LLM_MAX_CHUNKS` that were never sent, with the runs affected.",
             "The model saw only part of those repositories."),
            ("input tokens", "the input tokens billed."),
            ("cached", "input served from the provider's prompt cache, priced lower."),
            ("output tokens", "the output tokens billed."),
            ("reasoning", "the model's hidden thinking, part of the output."),
            ("median input", "input tokens per run."),
            ("median output", "output tokens per run."),
            ("models answered", "the model ids the provider answered with."),
        ]
    )  # fmt: skip
    if cost_table:
        lines += ["### Costs", ""]
        lines += _text(
            "The costs in USD, computed from the stored token counts with the price table "
            f"{', '.join(sorted(versions))} (`analysis/data/llm_prices.yaml`).",
        )
        header = ["tool", "priced runs", "total", "median per repo", "per item", "per confirmed item", "priced as"]
        lines += md_table(header, cost_table, "lrrrrrl") + [""]
        lines += _columns(
            [
                ("priced runs", "runs with a price."),
                ("total", "their sum."),
                ("median per repo", "the median of one run."),
                ("per item", "the total divided by the algorithms the tool reports (from the scores' algorithm "
                 "table)."),
                ("per confirmed item", "the total divided by those another tool reports too."),
                ("priced as", "the price entry used."),
            ]
        )  # fmt: skip
    return lines


# ----- RaQuN cross-check -----


def _raqun(levels: list[dict], raqun_levels: list[dict], matchers: list[dict]) -> list[str]:
    """RaQuN next to the exact matcher, only when the report ran it (`--raqun`): both matchers per level
    (matchlevels-run<i>.csv, matchlevels-raqun-run<i>.csv), the cross-check of the headline, what each matching
    costs and how far the two groupings coincide (matchers-raqun-run<i>.csv)."""
    if not raqun_levels:
        return []
    both = [*levels, *raqun_levels]
    lines = [f"## {RAQUN}", ""]
    lines += _text(*RAQUN_NOTE, f"The exact matcher's rows are those of {_link(LEVEL_ITEMS)}.")
    lines += ["### Both matchers per level", ""]
    lines += _text("Items by the number of tools that agree, and the agreement per dimension, one row per matcher "
                   "and level.")  # fmt: skip
    header, table = _level_table(both, matcher=True)
    lines += md_table(header, table, "ll" + "r" * (len(header) - 2)) + [""]
    lines += _text(*_crosscheck(levels, raqun_levels))
    lines += _level_columns(raqun=True)
    lines += _background("The two matchers", _text(
        "`exact` groups the records whose names count as the same algorithm at the level, the ladder's relation.",
        "`raqun` is RaQuN, a published n-way matcher under its paper's configuration: it groups records whose sets "
        "of values are similar enough (Jaccard >= 0.75).",
        "It holds at most one value set per tool in a group, so a terse report stands alone next to a detailed "
        "one.",
        "Only its algorithm identity varies with the level, the other values are the full normalized ones "
        "throughout, and each level is matched on its own, so its counts need not grow with the level.",
    ))  # fmt: skip
    return lines + _timing(both) + _matchers(matchers)


def _crosscheck(levels: list[dict], raqun_levels: list[dict]) -> list[str]:
    """RaQuN's share on whole findings next to the exact matcher's headline on the algorithm, at the top level."""
    ex, rq = _confirmed(levels), _confirmed(raqun_levels)
    if not ex or not rq:
        return []
    sentences = [
        f"Cross-check at {LEVEL_ORDER[-1]}: another tool reports the same algorithm for a share of {_pct(ex[0])} of "
        f"the items (the exact matcher), and RaQuN confirms {_pct(rq[0])} when a group must be the same finding with "
        "the same details."
    ]
    if ex[0] > rq[0]:
        sentences.append(f"The {_pct(ex[0] - rq[0])} in between is agreement that breaks on the details.")
    return sentences


def _timing(levels: list[dict]) -> list[str]:
    """The matchers' wall time per level, summed over the repositories (`seconds` in matchlevels-run<i>.csv and
    matchlevels-raqun-run<i>.csv)."""
    by = {(r["matcher"], r["level"]): _float(r.get("seconds")) for r in levels}
    names = {"exact": "exact matcher", "raqun": "RaQuN"}
    matchers = [m for m in names if any(by.get((m, lv)) is not None for lv in LEVEL_ORDER)]
    if not matchers:
        return []
    table = [
        [names[m], *(f"{fixed(by[(m, lv)], 2)}" if by.get((m, lv)) is not None else "" for lv in LEVEL_ORDER)]
        for m in matchers
    ]
    lines = ["### Matching time", ""]
    lines += _text(
        f"Seconds per matcher and level, summed over the {_n(_int(levels[0]['repos']))} repositories.",
        "A level is one clustering for the exact matcher and one n-way matching for RaQuN.",
    )
    lines += md_table(["matcher", *LEVEL_ORDER], table, "l" + "r" * len(LEVEL_ORDER)) + [""]
    lines += _background("How the time is measured", _text(
        "The report measures around each matcher's call alone.",
        "The vocabulary load and PyQuN's imports are outside the clock, and the process pool does not change the sum.",
    ))  # fmt: skip
    return lines


def _matchers(rows: list[dict]) -> list[str]:
    """How far the two matchers' groupings coincide, per level (matchers-raqun-run<i>.csv)."""
    if not rows:
        return []
    levels = [lv for lv in LEVEL_ORDER if any(r.get("level") == lv for r in rows)] or [""]
    table = []
    for lv in levels:
        rs = [r for r in rows if (r.get("level") or "") == lv]
        common = sum(_int(r["records_common"]) for r in rs)
        pairs_a, pairs_b, both = (sum(_int(r[c]) for r in rs) for c in ("pairs_a", "pairs_b", "pairs_both"))
        union = pairs_a + pairs_b - both
        a_in = [v for r in rs if (v := _float(r["a_in_one_b"])) is not None]
        b_in = [v for r in rs if (v := _float(r["b_in_one_a"])) is not None]
        table.append(
            [
                lv,
                len(rs),
                common,
                sum(_int(r["groups_a"]) for r in rs),
                sum(_int(r["groups_b"]) for r in rs),
                _pct(both / union) if union else "",
                _pct(statistics.mean(a_in)) if a_in else "",
                _pct(statistics.mean(b_in)) if b_in else "",
            ]
        )
    a, b = rows[0]["matcher_a"], rows[0]["matcher_b"]
    lines = [f"### {a} vs {b}, per level", ""]
    lines += _text("Do the two matchers put the same records together?",
                   "One row per level, over the records both matchers grouped.")  # fmt: skip
    header = ["level", "repos", "records", f"groups {a}", f"groups {b}", "pair Jaccard", f"{a} in one {b}",
              f"{b} in one {a}"]  # fmt: skip
    lines += md_table(header, table, "lrrrrrrr") + [""]
    lines += _columns(
        [
            ("repos", "the repositories compared."),
            ("records", "the records compared."),
            (f"groups {a}", f"how many groups {a} made of them, `groups {b}` the same for {b}."),
            ("pair Jaccard", "of all record pairs that at least one matcher puts in one group, the share both do.",
             "1.00 is the same grouping."),
            (f"{a} in one {b}", f"the share of {a}'s groups whose records all sit in a single group of {b}, the mean "
             f"over the repositories, and `{b} in one {a}` the reverse.",
             "Below 1.00: the second matcher splits those groups.",
             f"{b} holds at most one value set per tool in a group, so it splits a tool's reports of one algorithm "
             "with different values."),
        ]
    )  # fmt: skip
    return lines
