# Findings

The reviews of the paper's experiments: what was scanned, what failed, and what the experiments showed about the tools
as shipped and about our own setup. The paper reports three experiments, each run once, on the tool versions of the
cutoff date, 30 October 2026 ([`tool-versions.md`](tool-versions.md)).

| Experiment | Run on | Review |
|---|---|---|
| `bar-micro`, the bar exam | 2026-12-05 | [Bar exam](#bar-exam-bar-micro) |
| `corpus-main`, the corpus experiment | 2026-12-05, on the corpus of 2026-11-18 | [Corpus experiment](#corpus-experiment-corpus-main) |
| `mutation-main`, the mutation experiment | 2026-12-05 to 2026-12-06, on the 30 repositories per language with the smallest checkout on which every tool completed | [Mutation experiment](#mutation-experiment-mutation-main) |

All three ran one after the other on the same build of BF-CBOM, `f09021d5273e`. Every summary names it, next to the
commit of the analysis that wrote the tables. The exports reviewed here are published as a dataset,
[10.5281/zenodo.25012934](https://doi.org/10.5281/zenodo.25012934).

Two more sets of scans are on that build, and neither is one of the paper's three experiments. `corpus-pyca` scans Python's host
sample and is part of selecting the mutation experiment's hosts ([Corpus experiment](#corpus-experiment-corpus-main)).
`stability-pilot` scans a small set of repositories three times and backs the paper's statement that these repeated
scans gave the same findings ([Repeated scans](#repeated-scans-stability-pilot)).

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
- **A failed scan keeps a repository out of the mutation experiment** for every tool: `mutation-main` takes per language
  the 30 repositories with the smallest checkout among those on which every tool completed, Java's and Go's from the
  corpus (`corpus-main`) and Python's from the host sample (`corpus-pyca`).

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
  ground truth counts only the function's own lines, so these places are false ones. In the mutation experiment the same
  behavior shows as changes off the edit, at the callers of a mutant's host function.
- **The later experiments** list ten of the eleven passing tools in their specs. CBOMkit-action is left out, since its
  scores equal the server's, and cdxgen runs in Go only (`tool_languages: {cdxgen: [go]}`).
- **The paper's tables** of the tool selection (`tab_bar_exam_results.tex`, `tab_candidate_tools.tex`,
  `tab_decoy_types.tex`) are this export's files, unchanged.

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
- **The mutation experiment's hosts.** 14 repositories have a failed scan (6 Python, 6 Java, 2 Go), which leaves 48, 48
  and 52 on which every tool completed. Java's and Go's 30 with the smallest checkout are hosts of the mutation
  experiment.
- **Python's hosts come from a separate sample.** 8 of Python's 15 snippets use the `cryptography` package, a snippet
  goes only into a repository that declares its library, and 8 of the corpus's 54 Python repositories declare it, 4 of
  them among the 30 with the smallest checkout on which every tool completed. The host sample is a separate sample of
  the corpus's frame for repositories that declare the package. It is drawn like the corpus (seed, order and checks): 54
  of 858 candidates gone through, 6 per cell, with those 8 among them. Scanned with every eligible tool (`corpus-pyca`,
  44 min), 376 of its 378 scans gave a CBOM, and CBOMkit ended with a parse error on 2 repositories
  (HazyResearch/minions, PancrePal-xiaoyibao/PancrePal-xiaoyibao), which leaves 52 on which every tool completed. The 30
  with the smallest checkout are Python's hosts, 4 of them also in the corpus. The selection of all three languages is
  `experiments/corpus/mutation-main.yaml`.

## Mutation experiment (mutation-main)
- **The experiment.** 90 repositories, 30 per language, each in up to 31 variants: the original, 15 mutants with an
  injected call and 15 with an injected decoy. A decoy kind goes into a host function once, and UlionTse/translators has
  one function that can host, so it takes 8 of its 15 decoys. That is 2'693 mutants, 1'350 calls and 1'343 decoys, from
  the catalog versions `2026-12-03.1` (Java) and `2026-10-29.1` (Python and Go). All of them can be made again,
  identically (`make experiment-verify-mutants NAME=mutation-main`). Of the 27'830 pairs of a tool and a variant, 8'349
  are unsupported and 19'481 are scans. 19'480 scans gave a CBOM and one failed. The experiment took 10 h 28 min and
  56.4 tool-hours, the longest queue being CipherRadar's (10.3 h). The VM peaked at 33.1 of 121.5 GiB.
- **CBOMkit's server ran out of heap once.** One server process takes CBOMkit's 2'783 scans ([How the tools are
  run](#how-the-tools-are-run)). Scan 611 in the order they started, a decoy mutant of the Python host
  Ciiceronee/Ciiceronee, failed: the server ended with an OutOfMemoryError at its 16 GiB heap (`backend_oom`). The
  container had stood at 16 GiB or more since scan 225. Over the 21 variants of that repository before the failed one, a
  scan's time rose from 16 s to 142 s and its CPU use from 7 to 34 busy cores, and the failed scan ended after 159 s.
  With the new server the repository's last 9 variants took 14 to 24 s at a working set of 3.6 to 5.2 GiB, and the 2'172
  scans after the failure stayed between 3.6 and 10.8 GiB. So the memory a CBOMkit scan needs depends on the scans its
  server took before. What the server keeps is not established: no heap profile was taken. The scan stays failed and
  changes no score, since 442 of CBOMkit's 443 Python decoys are judged. A new server for every repository would avoid
  the failure, hide this behavior and change CBOMkit's scan times.
- **Memory.** No scan was OOM-killed. 19 scans count events at their limit and finished. CBOMkit's 5 are on
  CloudNetService/CloudNet, with a working set of 17.9 of 20 GiB. cdxgen's 14 are on two Go repositories
  (googleapis/gapic-showcase, turbot/steampipe), with a working set of 7.2 to 12.0 of 24 GiB.
  The limit also counts the container's file cache, which the kernel reclaims first, so cdxgen's events are cache
  reclaim.
- **The detection rule.** An injected call counts as detected when the tool reports its algorithm on one of the inserted
  lines, imports excluded, which is the bar exam's rule. Decoys are judged on the same lines. A stricter reading, the
  line naming the algorithm ±2, stays a column (`found_site`, `recall_site`). In Go it loses the tools that put the
  record on another statement of the snippet (`cipher.NewGCM` four lines below `aes.NewCipher`): xgrep 0.70 against
  0.94, CBOMkit 0.63 against 0.83, CipherRadar 0.63 against 0.72, pqcheck 0.65 against 0.72, every other Go tool within
  0.03. In Java and Python both readings give the same recall.
- **Scores.** F1 ranges from 0.46 (CBOMkit in Python) to 0.99 (xgrep in Java and Python, SCANOSS in Go): xgrep 0.97
  to 0.99, CBOMkit 0.95 (Java) and 0.91 (Go). Precision is 1.00 for every tool but two. CipherRadar (0.75 to 0.78)
  reports the algorithms named in comments and log messages, 110 to 112 of the 111 to 114 such decoys per language,
  and no other decoy kind. CryptobomForge (0.98) has four hits in Python, and none is a report on the decoy: its
  records carry CodeQL's context window, the finding ±2 lines, and a decoy inserted next to a call lies in that
  call's window.
- **Changes off the edit.** Only two tools report anything new outside the inserted lines. xgrep does in 0.02 (Java),
  0.08 (Python) and 0.11 (Go) of its mutants: the injected algorithm again at the callers of the host function
  ("resolved via wrapper"), at up to 114 sites in one mutant, as on the micro projects. One host is the exception. In 13
  mutants of William-Lu-stack/Flawless, 8 of them decoys, xgrep reports 25 SHA-256 sites that it does not report on the
  original, all in `backend/app/application.py`, a file of more than 20'000 lines (7 calls of `hashlib.sha256` and 18
  callers of functions that hold one). A decoy adds no such call, and of the two CRC32, hex-constant and log-message
  decoys of that host one carries the 25 sites and the other does not. These 13 of xgrep's 74 Python mutants with such
  changes are therefore attributed to variation between its scans of that file and not to the edit. The cause of the
  variation is not established. Q-DARPAN does in 0.04 of its Go mutants: it reports the added import on the `import (`
  line, a few lines above the inserted one.
- **Python's snippets.** 8 of Python's 15 snippets use the `cryptography` package and 7 the standard library (hashlib,
  hmac, PBKDF2, ssl). Every Python host declares `cryptography`, so each of the 15 snippets is injected into each of the
  30 hosts.
- **CBOMkit in Python follows the project layout.** Its recall is 0.30. It finds none of the 210 calls of the seven
  standard-library snippets, since it covers the pyca library only, and none of the 30 RSA-OAEP calls. Of the 210 calls
  of the other seven pyca snippets it finds 135: all 126 in a file below a directory with a `pyproject.toml`, `setup.py`
  or `setup.cfg`, and 9 of the 84 elsewhere (7 in a file at the root of spyboy-productions/CloakQuest3r, 2 in
  thewhiteh4t/FinalRecon). In 10 of the 30 hosts it finds no call at all. This reading comes from the hosts' file trees
  at their pinned commits and CBOMkit's results. Neither CBOMkit's source nor a diagnostic rerun confirms it. The worker
  scans the repository root, as for every tool.
- **Shared misses.** 12 of the 1'350 calls are found by no tool of their language: in Python 5 of the 8 indirect Ed25519
  signatures and 1 of the 10 direct RSA-OAEP calls, in Go 6 of the 9 indirect 3DES-CBC calls. The indirect Ed25519
  signature is missed by xgrep, CipherRadar and securin-xbom in all 8 repositories that have it (22 of 30 each). 41
  pairs of a tool and a snippet differ by 0.5 or more in recall between two styles.
- **Intervals of zero width.** CipherRadar and securin-xbom find the same number of Java calls in every repository (13
  and 8 of the 15), and CryptoScan the same number of Python calls (12), so their interval over repositories has zero
  width. CryptoScan comes close in Java: it misses the same three snippets everywhere and one TLS call in one
  repository. The snippets are a fixed set and not a sample: the interval measures the effect of the host code, which is
  all but none for these.
- **Insertion styles and snippets.** Each call gets its style from a seeded schedule, so a tool that never finds a
  snippet has a lower recall in the style that snippet landed in more often. CryptoScan's Java recall is 0.74 direct,
  0.81 in a wrapper and 0.85 indirect, and 0.99 to 1.00 in all three without the snippets it never finds.
- **CBOMkit's low repositories in Java.** It finds 0 of 15 calls in google/copybara (a Bazel project) and in
  jakgor471/BSPEntSpy and 8 in heroku/webapp-runner: it indexes a directory as a module only with a build file and a
  `src/` directory ([How the tools are run](#how-the-tools-are-run)).
- **cdxgen in Go.** 35 of the 450 injected Go calls sit in modules it does not analyze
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
  paper's languages. The paper's three experiments each ran once. None of the 78 pairs shows a difference, which does
  not rule out variation elsewhere: one host of the mutation experiment shows variation between xgrep's scans
  ([Changes off the edit](#mutation-experiment-mutation-main)).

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
- **In the mutation experiment.** 35 of the 450 injected Go calls sit in modules cdxgen does not analyze: 20 in nested
  modules below a root module (imulab/go-scim 14, reugn/go-streams 5, go-gorm/gen 1) and the 15 of sigstore/scaffolding.
  cdxgen finds none of them, while the other seven Go tools find 66 to 97 % of them. Of the other 415 calls it finds
  317, a recall of 0.76 against 0.70 over all 450. Its remaining misses follow the snippet: it never reports the
  3DES-CBC and the RSA-OAEP call (0 of 28 each).
