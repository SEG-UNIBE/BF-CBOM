# Findings

The reviews of the paper's experiments: what was scanned, what failed, and what the experiments showed about the tools
as shipped and about our own setup. The paper reports two experiments, each run once, on the tool versions of the
cutoff date, 30 October 2026 ([`tool-versions.md`](tool-versions.md)).

| Experiment | Run on | Review |
|---|---|---|
| `bar-micro`, the bar exam | 2026-12-05 | [Bar exam](#bar-exam-bar-micro) |
| `corpus-main`, the corpus experiment | 2026-12-05, on the corpus of 2026-11-18 | [Corpus experiment](#corpus-experiment-corpus-main) |

Both ran on the same build of BF-CBOM, `f09021d5273e`. Every summary names it, next to the
commit of the analysis that wrote the tables, which is the release candidate `v2.0.0-rc.5` (`30a61e5641f5`). What a
scan runs is the same in both: between them only the way the CipherRadar worker's image obtains its binary changed
([`tool-versions.md`](tool-versions.md)). The exports reviewed here are published as a dataset,
[10.5281/zenodo.25012934](https://doi.org/10.5281/zenodo.25012934).

One more set of scans is on that build and is not one of the paper's two experiments: `stability-pilot` scans a small
set of repositories three times and backs the paper's statement that these repeated scans gave the same findings
([Repeated scans](#repeated-scans-stability-pilot)). A mutation run on the same build has a review of its own
([`findings-mutation.md`](findings-mutation.md)).

Pilot experiments on separate sets of repositories served to develop the instrument. None of their results is a finding,
and this file does not report them. Those repositories are excluded from the corpus
([The corpus](#the-corpus-drawn-2026-10-30-redrawn-2026-11-18-without-the-pilot-sets)).

## How the tools are run
- **One time limit.** Every tool has one hour per scan (`WORKER_TIMEOUT_SEC=3600`, `docker-compose.yml`), so a
  timeout means the same for every tool and the failure rates compare tools under one budget. No tool came near it
  in the bar exam.
- **As shipped, no interventions.** Each tool runs at its pinned version with its documented invocation, on the
  repository root, and nothing in its input or its output is changed. A crash, like a timeout, is the tool's result, and
  the scan fails. CipherRadar's Java pass ends with a nil pointer on `new ECGenParameterSpec(<identifier>)` and writes
  no CBOM. Its own ignore file could leave such files out (`CRADAR_EXCLUDE_CRASHERS` in the worker), and this is off in
  every experiment.
- **A tool that runs but finds less is never steered.** CBOMkit indexes a directory as a module only when it has a build
  file and a `src/` directory. No empty `src/` is added for it (`CBOMKIT_ENSURE_SRC`, off in every experiment).
- **Documented options that change results** are set once, for every repository. CryptoScan always gets
  `--include-quantum-safe`, since its CBOM otherwise leaves out AES, SHA-2, HMAC and PBKDF2. cdxgen gets `-t java` or
  `-t go`, since 13.x picks the language from the packages the BOM lists and skips its code analysis when none is
  listed. CipherRadar runs from a working directory outside the clone, so a `.cradar.yml` committed in a scanned
  repository cannot change the scan.
- **CBOMkit runs as its server**, the tool's documented way: one server process takes all of CBOMkit's scans of an
  experiment, with a Java heap of 16 GiB in a container of 20 GiB. A failed scan (the time limit, an error, a lost
  connection) ends with a new server, so that it cannot go on beside the next scan. Between two scans that gave a CBOM
  the server is never restarted.
- **Memory limits differ per tool** (`memory_gb` in `common/tools.yaml`), each set above the peaks seen before the
  experiments. An OOM kill counts as the tool's failure, and each review lists every scan that reached its limit.
- **A diagnostic rerun never replaces a result.** A rerun with debug output explains an empty or a failed result. Only
  an error in our setup leads to a repetition of that tool's scans on every repository, recorded as such.

## Bar exam (bar-micro)
- **The experiment.** 14 tools (the 13 generators, CBOMkit in both of its distributions) on the three micro projects,
  build `f09021d5273e`, in 53 s. Of the 42 pairs of a tool and a micro project, 32 are scans and 10 are unsupported (the
  tool does not claim the language). No scan failed. Every scan recorded its tool's pinned version.
- **Verdicts.** The bar is 7 of the 14 known calls in one language, counted leniently. 11 of the 14 tools pass. Ten pass
  in every language they were scored in. cdxgen passes in Go only: in Java it finds 0 calls, because its Java algorithms
  carry no location (6 of 14 counted anywhere in the project). Cryptarium fails with 0 everywhere, since its CBOM has no
  locations, qelens with 5 in Python, many of its findings sitting on import lines, and qScan with 5 in every language.
  The lowest passing score is 8 (CBOMkit in Python, where it covers the pyca library only), the highest failing 5.

  | Tool | Java | Python | Go | Verdict |
  |---|---|---|---|---|
  | CBOMkit | 14 | 8 | 14 | bar passed |
  | CBOMkit-action | 14 | 8 | 14 | bar passed |
  | cdxgen | 0 | – | 9 | bar passed, in Go |
  | CipherRadar | 14 | 14 | 13 | bar passed |
  | CryptobomForge | – | 9 | – | bar passed |
  | CryptoScan | 13 | 12 | 13 | bar passed |
  | pqcheck | – | 14 | 14 | bar passed |
  | Q-DARPAN | 14 | – | 13 | bar passed |
  | SCANOSS | – | – | 14 | bar passed |
  | securin-xbom | 12 | 13 | – | bar passed |
  | xgrep | 14 | 14 | 14 | bar passed |
  | Cryptarium | 0 | 0 | 0 | bar failed |
  | qelens | – | 5 | – | bar failed |
  | qScan | 5 | 5 | 5 | bar failed |

  Known calls found, of 14. A dash: the tool does not claim the language.
- **Decoys.** Only CipherRadar reports cryptography on a decoy: the comment and the log message that name
  algorithms, in every language (precision 0.92 / 0.89 / 0.86 in Java / Python / Go).
- **xgrep reports each algorithm also where its function is called.** Its precision on the micro projects is 0.79 / 0.66
  / 0.62 (Java / Python / Go) at full recall: its wrapper resolution adds an occurrence at the call of the function that
  holds the cryptography (`step01()` in `main`, context `crypto/rsa (resolved via wrapper step01 at main.go:24)`). The
  ground truth counts only the function's own lines, so these places are false ones.
- **The later experiments** list ten of the eleven passing tools in their specs. CBOMkit-action is left out, since its
  scores equal the server's, and cdxgen runs in Go only (`tool_languages: {cdxgen: [go]}`).
- **The paper's tables** of the tool selection (`tab_bar_exam_results.tex`, `tab_candidate_tools.tex`) are this export's
  files, unchanged.

## The corpus: drawn 2026-10-30, redrawn 2026-11-18 without the pilot sets
- **Why a redraw.** The paper discloses the pilot experiments and says the corpus is held out from them. The draw of
  2026-10-30 held two repositories of pilot sets, `cisco-ai-defense/skill-scanner` and `dromara/Sa-Token`, whose reviews
  had prompted vocabulary entries. The builder excluded the generators' own repositories and the first pilot set, but
  not the two later sets.
- **The rule.** `experiments/corpus/exclusions.yaml` names the three pilot files (`pilot_sets`), and no
  repository of them is sampled.
- **The redraw is frozen** (`make corpus ARGS="--frame ... --as-of 2026-10-30T15:05:23Z"`, the first draw's
  `generated_at`): every repository the frame has a check for keeps that commit and result, and a candidate the
  first draw never reached is pinned at its default branch's last commit at or before that moment and checked
  there. Same frame, same seed: the shuffle of every cell is the one of 2026-10-30.
- **Result.** Exactly the two repositories left, and the next candidates of their cells moved up, both in the cell of
  2'000 stars or more and 3'000 to 30'000 KiB: in Java `bethington/ghidra-mcp` (branch `dev`, commit `f86152842c81`,
  6'014 stars, JCA) and in Python `rust-lang/this-week-in-rust` (commit `cc58c5660ecf`, 2'654 stars, pyca and other).
  Both passed the crypto pre-filter at the first try. The other 160 repositories are identical in every field, in the
  same order, 54 per language as before. The nested draws pc1 to pc5 were redrawn the same way and carry pc6's commits.
- **Checked.** With the exclusions of 2026-10-30 the frozen redraw gives the corpus file of that day exactly, without
  a request. A test replays the committed pc6 from the zipped frame, the seed and the exclusions
  (`tests/test_corpus.py`).
- **A finding about our own tooling.** The crypto pre-filter's Python patterns use `\s` and `\b`, which git's
  grep reads on Linux and not on a Mac (Apple's git), where they match nothing: on a Mac host every Python
  repository would have been dropped as free of cryptography. The draw of 2026-10-30 ran in the runner and is not
  affected. The check refuses a git that cannot read its patterns.

## Corpus experiment (corpus-main)
- **The experiment.** The 10 eligible tools on the 162 repositories of the corpus, 54 per language, in one wave without
  replicas, in 7 h 25 min. Of the 1'620 pairs of a tool and a repository, 486 are unsupported (the tool is not eligible
  in the language) and 1'134 are scans: 6 tools scan Java, 7 Python and 8 Go. 1'119 scans gave a CBOM, 9 ended in an
  error and 6 at the one-hour limit. The scans sum to 17.2 tool-hours, and CBOMkit's queue, 7.4 h, sets the experiment's
  length. Every scan recorded its tool's pinned version.
- **Failures, all the tools' own.** CBOMkit ends with a parse error on 6 Python repositories (ASPP/pelita,
  Blizaine/Maestro, PancrePal-xiaoyibao/PancrePal-xiaoyibao, QingyangZhang/EMPO, jeshraghian/snntorch,
  real-stanford/universal_manipulation_interface) and reaches the hour on 5 (badvision/lawless-legends,
  OctoGramApp/OctoGram, stanfordnlp/CoreNLP, hashicorp/terraform-provider-azuread, Gaurav-Gosain/tuios).
  CipherRadar's Java pass crashes on 3 (`java.resolveFirstArg`: Tencent/TencentKona-11, google/j2objc,
  yuchuangu85/Android_Framework_Source), and it reaches the hour on OctoGram.
- **Memory.** No scan was OOM-killed. One counts events at its limit and finished: CBOMkit on ossf/malicious-packages,
  with a working set of 18.2 of 20 GiB. The other highest peaks are cdxgen's 19.1 of 24 GiB
  (guardian-nexus/AuditKit-Community-Edition), CipherRadar's 11.2 of 16 (OctoGram, the scan that reached the hour) and
  xgrep's 6.8 of 8. The VM peaked at 45.5 of 121.5 GiB.
- **As shipped.** CBOMkit reports no cryptography in 43 of its 48 completed Python scans, since it covers the pyca
  library only. 1'298 of CipherRadar's records name a file that is not in the checkout, and all of them lie inside
  archives (`<archive>!/<path>`, JAR and ZIP files), which a checkout does not unpack. 295'188 of CryptoScan's 410'230
  records come from ossf/malicious-packages, a repository of OSV data files.
- **One repository holds most of CryptoScan's records.** ossf/malicious-packages holds
  295'158 of CryptoScan's 346'749 algorithm records (0.85), hash names in OSV data files. It stays in the corpus. It
  holds 21 of the tool's 696 items and is one of the 150 repositories its rates are averaged over. The analysis of
  the export without it (`analysis report` on a copy without that repository's folder and record entry, 161
  repositories) moves no tool's confirmation rate by more than 0.03 in any dimension. The largest moves are
  CryptoScan's, in mode from 0.63 to 0.65 and in curve from 0.47 to 0.50, and every other tool's rate moves by at most
  0.01. The share of groups with every tool at the same call site stays 0.73 (757 groups, without it 751), and the
  shares of the items by their number of tools move by at most 0.01.
- **cdxgen in Go.** It reports no cryptography in 5 repositories where six or seven other tools do
  ([below](#cdxgen-analyzes-one-go-module)).

## Repeated scans (stability-pilot)
- **The scans.** The 10 tools, three times each, on 13 repositories: the three micro projects and ten pilot repositories
  (4 Go, 3 Python, 2 Java, 2 C, one TypeScript and one JavaScript). 234 scans, every one with a CBOM, in 36 min on build
  `f09021d5273e`, without replicas.
- **Result.** 78 pairs of a tool and a repository have three scans each. In every pair the three scans report the same
  findings: their records agree in asset type, algorithm, parameters, file and line, record for record. The CBOM files
  themselves are never identical byte for byte. They differ in what a scan generates: the order of the components,
  identifiers such as CBOMkit's `salt@<uuid>`, and the temporary path of the clone in a tool's raw location strings.
- **Scope.** The check covers 13 repositories and three repetitions, and four of its repositories are outside the
  paper's languages. The paper's two experiments each ran once. None of the 78 pairs shows a difference, which does not
  rule out variation elsewhere: one host of a mutation run shows variation between xgrep's scans
  ([Changes off the edit](findings-mutation.md#mutation-run-mutation-main)).

## cdxgen analyzes one Go module
A Go repository can hold several modules, each a folder with its own `go.mod`. cdxgen's dependency inventory covers all
of them. Its cryptographic analysis, in a repository with a module at the root, covers that module only. Checked on
2026-11-04 with the pinned upstream image (13.5.0), the worker's flags and Go environment, in a throwaway container.
These diagnostic reruns replace no result.
- **The mechanism.** cdxgen runs `go list -deps` in every module (`--recurse`, on by default, "suitable for
  mono-repos"), then golem once, `golem analyze --dir <scan root>`. Go's `./...` stops at a module boundary.
  - imulab/go-scim has a root module, whose `./...` is the 5 packages under `cmd/`, while its cryptography sits in the
    nested modules `pkg/v2` and `mongo/v2`: 0 cryptographic assets. The same invocation on `pkg/v2` reports SHA-1 at
    `pkg/v2/service/filter/meta.go:124`, 2 assets in all.
  - sigstore/scaffolding has no root module, only a `go.work` naming 10 of its 12 modules. `go list ./...` fails there
    ("directory prefix . does not contain modules listed in go.work"), golem's output is all but empty, 0 cryptographic
    assets. The same invocation on `tools/tuf` reports 17.
- **As shipped.** No option of cdxgen 13.5.0 runs the cryptographic analysis per module, and every tool runs on the
  repository root. Scanning each module separately would steer the tool, so the results stay and this is a finding about
  cdxgen: a repository's module layout decides how much of its code cdxgen's CBOM covers.
- **The layout of the corpus** (read from each repository's tree at its pinned commit, the `go.mod` and `go.work`
  paths): of the 54 Go repositories, 27 are one root module, 18 have a root module and nested ones, and 9 have no
  root module. Of those 9, 4 hold one module in a subfolder and 5 hold several, and one has a `go.work` at the root
  (sigstore/scaffolding).
- **In the corpus experiment.** In the 18 repositories with a root module and nested ones, every algorithm cdxgen
  locates lies in the root module. The other seven Go tools report 2'451 records in Go files of the nested modules, in
  10 of the 18 repositories, which is 6 % of their 42'564 records in the corpus's Go files. Without a root module cdxgen
  does report from the modules below, in riffpad/riffpad from three of them. It reports no cryptography in 5
  repositories where six or seven other tools report 76 of the corpus's 453 Go items: imulab/go-scim and
  sigstore/scaffolding (above), ovn-kubernetes/ovn-kubernetes (four modules, none at the root), and gardener/gardener
  and Gaurav-Gosain/tuios, which have a root module, nested ones and a `go.work`. The diagnostic reruns do not cover the
  last three.
