# Findings

The reviews of the paper's runs: what was run, what failed, and what the runs showed about the tools as shipped and
about our own setup. The paper reports three experiments, each run once, on the tool versions of 30 October 2026
([`tool-versions.md`](tool-versions.md)).

| Experiment | Run on | Review |
|---|---|---|
| `bar-micro`, the bar exam | 2026-12-05 | [Bar exam](#bar-exam-bar-micro) |
| `corpus-main`, the corpus run | 2026-12-05, on the corpus of 2026-11-18 | [Corpus run](#corpus-run-corpus-main) |
| `mutation-main`, the mutation run | 2026-12-05 to 2026-12-06, on the 30 smallest clean repositories per language | [Mutation run](#mutation-run-mutation-main) |

All three ran one after the other on the same build of BF-CBOM, `f09021d5273e`, which also wrote their reports. Two
more runs are on that build and are no result of the paper. `corpus-pyca` scans Python's host sample and is part of
selecting the mutation run's hosts ([Corpus run](#corpus-run-corpus-main)). `stability-pilot` scans a small set three
times and backs the paper's statement that repeated scans give the same output
([Repeated scans](#repeated-scans-stability-pilot)).

Pilot runs on separate sets of repositories served to build the instrument. None of their results is a finding, and
this file does not report them. Those repositories are excluded from the corpus
([The corpus](#the-corpus-drawn-2026-10-30-redrawn-2026-11-18-without-the-pilot-sets)).

## How the runs are made
- **One time limit.** Every tool has one hour per scan (`WORKER_TIMEOUT_SEC=3600`, `docker-compose.yml`), so a
  timeout means the same for every tool and the failure rates compare tools under one budget. No tool came near it
  in the bar exam.
- **As shipped, no interventions.** Each tool runs at its pinned version with its documented invocation, on the
  repository root, and nothing in its input or its output is changed. A crash, like a timeout, is the tool's result,
  and the run fails. CipherRadar's Java pass ends with a nil pointer on `new ECGenParameterSpec(<identifier>)` and
  writes no CBOM. Its own ignore file could leave such files out (`CRADAR_EXCLUDE_CRASHERS` in the worker), and this
  is off in every run.
- **A tool that runs but finds less is never steered.** CBOMkit indexes a directory as a module only when it has a
  build file and a `src/` directory. No empty `src/` is added for it (`CBOMKIT_ENSURE_SRC`, off in every run).
- **Documented options that change results** are set once, for every repository. CryptoScan always gets
  `--include-quantum-safe`, since its CBOM otherwise leaves out AES, SHA-2, HMAC and PBKDF2. cdxgen gets `-t java` or
  `-t go`, since 13.x picks the language from the packages the BOM lists and skips its code analysis when none is
  listed. CipherRadar runs from a working directory outside the clone, so a `.cradar.yml` committed in a scanned
  repository cannot change the scan.
- **CBOMkit runs as its server**, the tool's documented way: one server process takes all of CBOMkit's scans of a
  run, with a Java heap of 16 GiB in a container of 20 GiB. A failed scan (the time limit, an error, a lost
  connection) ends with a new server, so that it cannot go on beside the next scan. Between two scans that gave a
  CBOM the server is never restarted.
- **Memory limits differ per tool** (`memory_gb` in `common/tools.yaml`), each set above the peaks seen before the
  runs. An OOM kill counts as the tool's failure, and each review lists every run that reached its limit.
- **A debug rerun diagnoses and never replaces.** A rerun with debug output explains an empty or a failed result.
  Only an error in our setup leads to a new run of that tool on every repository, recorded as such.
- **A failed run keeps a repository out of the mutation run** for every tool: `mutation-main` takes per language the
  30 repositories with the smallest checkout among those where every supported tool's run was ok, Java's and Go's
  from `corpus-main` and Python's from `corpus-pyca`.

## Bar exam (bar-micro)
- **Run.** 14 workers (13 tools, CBOMkit in both of its distributions) on the three micro projects, build
  `f09021d5273e`, 42 runs in 53 s: 32 ok, 10 unsupported (the language is outside the tool's declared ones), none
  failed. Every run recorded the version the registry names.
- **Verdicts.** The bar is 7 of the 14 known calls in one language, counted leniently. 11 of the 14 pass. Ten pass
  in every language they were scored in. cdxgen passes in Go only: in Java it finds 0 calls, because its Java
  algorithms carry no location (6 of 14 at repository level). Cryptarium fails with 0 everywhere, since its CBOM has
  no locations, qelens with 5 in Python, many of its findings sitting on import lines, and qScan with 5 in every
  language. The lowest passing score is 8 (CBOMkit in Python, where it covers pyca only), the highest failing 5.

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

  Known calls found, of 14. A dash: the tool does not declare the language.
- **Decoys.** Only CipherRadar reports cryptography on a decoy: the comment and the log message that name
  algorithms, in every language (precision 0.92 / 0.89 / 0.86 in Java / Python / Go).
- **xgrep reports each algorithm also where its function is called.** Its precision on the micro projects is 0.79 /
  0.66 / 0.62 (Java / Python / Go) at full recall: its wrapper resolution adds an occurrence at the call of the
  function that holds the cryptography (`step01()` in `main`, context `crypto/rsa (resolved via wrapper step01 at
  main.go:24)`). The ground truth counts only the function's own lines, so these places are false ones. In the
  mutation run the same behavior shows as changes off the edit, at the callers of a mutant's host.
- **The specs after it** list ten of the eleven passing tools. CBOMkit-action is left out, since its scores equal
  the server's, and cdxgen runs in Go only (`tool_languages: {cdxgen: [go]}`).
- **The paper's tables** of the subject selection (`tab_bar_exam_results.tex`, `tab_candidate_tools.tex`,
  `tab_decoy_types.tex`) are this export's files, unchanged.

## The corpus: drawn 2026-10-30, redrawn 2026-11-18 without the pilot sets
- **Why a redraw.** The paper discloses the pilot runs and says the corpus is held out from them. The draw of
  2026-10-30 held two repositories of pilot sets, `cisco-ai-defense/skill-scanner` and `dromara/Sa-Token`, whose
  reviews had prompted vocabulary entries. The builder excluded the generators' own repositories and the first pilot
  set, but not the two later sets.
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

## Corpus run (corpus-main)
- **Run.** The 10 tools on the 162 repositories, 54 per language, in one wave without replicas, in 7 h 25 min. Of
  the 1'620 pairs of a tool and a repository, 486 are unsupported (the language is outside the tool's) and 1'134
  are scans: 6 tools scan Java, 7 Python and 8 Go. 1'119 scans gave a CBOM, 9 ended in an error and 6 at the
  one-hour limit. The scans sum to 17.2 tool-hours, and CBOMkit's queue, 7.4 h, sets the run's length. Every run
  recorded the version the registry names.
- **Failures, all the tools' own.** CBOMkit ends with a parse error on 6 Python repositories (ASPP/pelita,
  Blizaine/Maestro, PancrePal-xiaoyibao/PancrePal-xiaoyibao, QingyangZhang/EMPO, jeshraghian/snntorch,
  real-stanford/universal_manipulation_interface) and reaches the hour on 5 (badvision/lawless-legends,
  OctoGramApp/OctoGram, stanfordnlp/CoreNLP, hashicorp/terraform-provider-azuread, Gaurav-Gosain/tuios).
  CipherRadar's Java pass crashes on 3 (`java.resolveFirstArg`: Tencent/TencentKona-11, google/j2objc,
  yuchuangu85/Android_Framework_Source), and it reaches the hour on OctoGram.
- **CBOMkit's timeouts vary at the margin.** stanfordnlp/CoreNLP reached the hour here. In a run of the same experiment
  on an earlier build (`6f02ae65e08a`, 2026-12-03) CBOMkit finished it after 25 minutes, with one cryptographic asset.
  Every other scan ended with the same status in both runs.
- **Memory.** No run was OOM-killed. One counts events at its limit and finished: CBOMkit on
  ossf/malicious-packages, with a working set of 18.2 of 20 GiB. The other highest peaks are cdxgen's 19.1 of 24 GiB
  (guardian-nexus/AuditKit-Community-Edition), CipherRadar's 11.2 of 16 (OctoGram, the scan that reached the hour) and
  xgrep's 6.8 of 8. The VM peaked at 45.5 of 121.5 GiB.
- **As shipped.** CBOMkit reports no cryptography in 43 of its 48 completed Python scans, since it covers pyca only.
  1'298 of CipherRadar's records name a file that is not in the checkout, and all of them lie inside archives
  (`<archive>!/<path>`, JAR and ZIP files), which a checkout does not unpack. 295'188 of CryptoScan's 410'230 records
  come from ossf/malicious-packages, a repository of OSV data files.
- **cdxgen in Go.** It reports no cryptography in 5 repositories where six or seven other tools do
  ([below](#cdxgen-reads-one-go-module)).
- **The mutation run's selection.** 14 repositories have a failed scan (6 Python, 6 Java, 2 Go), which leaves 48,
  48 and 52 clean ones. Java's and Go's 30 smallest checkouts are hosts of the mutation run.
- **Python's hosts come from a sample of their own.** 8 of Python's 15 snippets call pyca `cryptography`, a snippet
  goes only into a project that declares its library, and 8 of the 54 Python repositories here declare it, 4 of
  them among the 30 smallest clean ones. The host sample is drawn from the same frame in the same way (seed, order
  and checks) and keeps only the repositories that declare it: 54 of 858 candidates gone through, 6 per cell, with
  those 8 among them. Scanned with every tool (`corpus-pyca`, 44 min), 376 of its 378 scans gave a CBOM, and
  CBOMkit ended with a parse error on 2 repositories (HazyResearch/minions,
  PancrePal-xiaoyibao/PancrePal-xiaoyibao), which leaves 52 clean ones. The 30 smallest checkouts are Python's
  hosts, 4 of them also in `corpus-main`. The selection of all three languages is
  `experiments/corpus/mutation-main.yaml`.

## Mutation run (mutation-main)
- **Run.** 90 repositories, 30 per language, each in up to 31 variants: the original, 15 with an injected call and
  15 with an injected decoy. A decoy kind goes into a host function once, and UlionTse/translators has one function
  that can host, so it takes 8 of its 15 decoys. That is 2'693 mutants, 1'350 calls and 1'343 decoys, from the
  catalog versions `2026-12-03.1` (Java) and `2026-10-29.1` (Python and Go). All of them can be made again,
  identically (`make experiment-verify-mutants NAME=mutation-main`).
  Of the 27'830 pairs of a tool and a variant, 8'349 are unsupported and 19'481 are scans. 19'480 scans gave a CBOM
  and one failed. The run took 10 h 28 min and 56.4 tool-hours, the longest queue being CipherRadar's (10.3 h). The
  VM peaked at 33.1 of 121.5 GiB.
- **CBOMkit's server ran out of heap once.** One server process takes CBOMkit's 2'783 scans ([How the runs are
  made](#how-the-runs-are-made)). Scan 611 in the order they started, a decoy variant of the Python host
  Ciiceronee/Ciiceronee, failed: the server ended with an OutOfMemoryError at its 16 GiB heap (`backend_oom`). The
  container had stood at 16 GiB or more since scan 225. Over the 21 variants of that repository before the failed one, a
  scan's time rose from 16 s to 142 s and its CPU use from 7 to 34 busy cores, and the failed scan ended after 159 s.
  With the new server the repository's last 9 variants took 14 to 24 s at a working set of 3.6 to 5.2 GiB, and the 2'172
  scans after the failure stayed between 3.6 and 10.8 GiB. So the memory a CBOMkit scan needs depends on the scans its
  server took before. What the server keeps is not established: no heap profile was taken. The failure follows the order
  of the scans: a run of the same experiment on the build before (`7597450098bf`, 2026-12-04), with the same hosts,
  mutants and order, failed in the same repository four scans later. The scan stays failed and changes no score, since
  442 of CBOMkit's 443 Python decoys are judged. A new server for every repository would avoid the failure, hide this
  behavior and change CBOMkit's scan times.
- **Memory.** No scan was OOM-killed. 19 scans count events at their limit and finished. CBOMkit's 5 are on
  CloudNetService/CloudNet, with a working set of 17.9 of 20 GiB. cdxgen's 14 are on two Go repositories
  (googleapis/gapic-showcase, turbot/steampipe), with a working set of 7.2 to 12.0 of 24 GiB.
  The limit also counts the container's file cache, which the kernel reclaims first, so cdxgen's events are cache
  reclaim.
- **The hit rule.** An injected call counts as detected when the tool reports its algorithm
  on one of the inserted lines, imports excluded, which is the bar exam's rule. Decoys are judged on the same lines.
  A stricter reading, the line naming the algorithm ±2, stays a column (`found_site`, `recall_site`). In Go it
  loses the tools that put the record on another statement of the snippet (`cipher.NewGCM` four lines below
  `aes.NewCipher`): xgrep 0.70 against 0.94, CBOMkit 0.63 against 0.83, CipherRadar 0.63 against 0.72, pqcheck 0.65
  against 0.72, every other Go tool within 0.03. In Java and Python both readings give the same recall.
- **Scores.** F1 ranges from 0.46 (CBOMkit in Python) to 0.99 (xgrep in Java and Python, SCANOSS in Go): xgrep 0.97
  to 0.99, CBOMkit 0.95 (Java) and 0.91 (Go). Precision is 1.00 for every tool but two. CipherRadar (0.75 to 0.78)
  reports the algorithms named in comments and log messages, 110 to 112 of the 111 to 114 such decoys per language,
  and no other decoy kind. CryptobomForge (0.98) has four hits in Python, and none is a report on the decoy: its
  records carry CodeQL's context window, the finding ±2 lines, and a decoy inserted next to a call lies in that
  call's window.
- **Changes off the edit.** Only two tools report anything new outside the inserted lines. xgrep does in 0.02
  (Java), 0.08 (Python) and 0.11 (Go) of its mutants: the injected algorithm again at the callers of the host
  function ("resolved via wrapper"), at up to 114 places in one mutant, as on the micro projects. 13 of its 74
  Python mutants with such changes are no effect of the edit: they are the scans of William-Lu-stack/Flawless in
  which xgrep reports 25 places more ([Repeated scans](#repeated-scans-stability-pilot)). Q-DARPAN does in 0.04 of
  its Go mutants: it reports the added import on the `import (` line, a few lines above the inserted one.
- **Python's snippets.** 8 of Python's 15 snippets call pyca `cryptography` and 7 the standard library (hashlib,
  hmac, PBKDF2, ssl). Every Python host declares `cryptography`, so each of the 15 snippets is injected into each
  of the 30 hosts.
- **CBOMkit in Python follows the project layout.** Its recall is 0.30. It finds none of the 210 calls of the seven
  standard-library snippets, since it covers pyca only, and none of the 30 RSA-OAEP calls. Of the 210 calls of the
  other seven pyca snippets it finds 135: all 126 in a file below a directory with a `pyproject.toml`, `setup.py`
  or `setup.cfg`, and 9 of the 84 elsewhere (7 in a file at the root of spyboy-productions/CloakQuest3r, 2 in
  thewhiteh4t/FinalRecon). In 10 of the 30 hosts it finds no call at all. This reading comes from the hosts' file
  trees at their pinned commits and CBOMkit's results. Neither CBOMkit's source nor a debug scan confirms it. The
  worker scans the repository root, as for every tool.
- **Calls no tool finds.** 12 of the 1'350 calls are found by no tool of their language: in Python 5 of the 8
  indirect Ed25519 signatures and 1 of the 10 direct RSA-OAEP calls, in Go 6 of the 9 indirect 3DES-CBC calls. The
  indirect Ed25519 signature is missed by xgrep, CipherRadar and securin-xbom in all 8 repositories that have it
  (22 of 30 each). 41 pairs of a tool and a snippet differ by 0.5 or more in recall between two styles.
- **Intervals of width 0.** CipherRadar and securin-xbom find the same number of Java calls in every repository (13
  and 8 of the 15), and CryptoScan the same number of Python calls (12), so their interval over repositories
  collapses. CryptoScan comes close in Java: it misses the same three snippets everywhere and one TLS call in one
  repository. The snippets are a fixed set and not a sample: the interval measures the effect of the host code,
  which is all but none for these.
- **Insertion styles and snippets.** Each call gets its style by the draw, so a tool that never finds a snippet has a
  lower recall in the style that snippet landed in more often. CryptoScan's Java recall is 0.74 direct, 0.81 in a
  wrapper and 0.85 indirect, and 0.99 to 1.00 in all three without the snippets it never finds.
- **CBOMkit's low repositories in Java.** It finds 0 of 15 calls in google/copybara (a Bazel project) and in
  jakgor471/BSPEntSpy and 8 in heroku/webapp-runner: it indexes a directory as a module only with a build file and
  a `src/` directory ([How the runs are made](#how-the-runs-are-made)).
- **cdxgen in Go.** 35 of the 450 injected Go calls sit in modules it does not read
  ([below](#cdxgen-reads-one-go-module)).

## Repeated scans (stability-pilot)
- **Run.** The 10 tools, three times each, on 13 repositories: the three micro projects and ten pilot
  repositories (4 Go, 3 Python, 2 Java, 2 C, one TypeScript and one JavaScript). 234 scans, every one with a CBOM,
  in 36 min on build `f09021d5273e`, without replicas.
- **Result.** 78 pairs of a tool and a repository have three scans each. In every pair the three scans report the
  same findings: their records agree in asset type, algorithm, parameters, file and line, record for record. The
  CBOM files themselves are never identical byte for byte. They differ in what a run generates: the order of the
  components, identifiers such as CBOMkit's `salt@<uuid>`, and the temporary path of the clone in a tool's raw
  location strings.
- **Scope.** The check covers 13 repositories and three repetitions, and four of its repositories are outside
  the paper's languages. The paper's three experiments each ran once.
- **Outside this set, a few scans of one input differ.** Two runs of an experiment on different builds scan the
  same commits with the same tool versions, so they show it.
  - The host sample (`corpus-pyca`, also run on build `e31726472267`, 2026-12-04): all 33'704 records are the same.
  - The corpus run (also run on build `6f02ae65e08a`, 2026-12-03): 5 of the 1'119 scans count other numbers of
    cryptographic assets. securin-xbom has one more on three repositories (Blizaine/Maestro, OctoGramApp/OctoGram,
    tinystruct/tinystruct), xgrep four fewer on OctoGramApp/OctoGram and pqcheck one fewer on pdfcpu/pdfcpu.
  - The mutation run (also run on build `7597450098bf`, 2026-12-04): of the 25'129 records on the 90 originals, one of
    securin-xbom differs (tinystruct/tinystruct). xgrep's scans of William-Lu-stack/Flawless come in two versions:
    13 of the 30 mutants, 8 of them decoys, carry 25 SHA-256 places more in `backend/app/application.py`, a file of
    more than 20'000 lines (7 calls of `hashlib.sha256` and 18 callers of functions that hold one), and the
    original and the other 17 mutants do not. Which variants carry them differs between the two runs, in 14 of
    the 30.

## cdxgen reads one Go module
A Go repository can hold several modules, each a folder with its own `go.mod`. cdxgen's dependency inventory covers
all of them. Its crypto inventory, in a repository with a module at the root, covers that module only. Checked on
2026-11-04 with the pinned upstream image (13.5.0), the worker's flags and Go environment, in a throwaway container.
The debug runs diagnose and replace no result.
- **The mechanism.** cdxgen runs `go list -deps` in every module (`--recurse`, on by default, "suitable for
  mono-repos"), then golem once, `golem analyze --dir <scan root>`. Go's `./...` stops at a module boundary.
  - imulab/go-scim has a root module, whose `./...` is the 5 packages under `cmd/`, while its cryptography sits in
    the nested modules `pkg/v2` and `mongo/v2`: 0 crypto assets. The same cdxgen run on `pkg/v2` reports SHA-1 at
    `pkg/v2/service/filter/meta.go:124`, 2 assets in all.
  - sigstore/scaffolding has no root module, only a `go.work` naming 10 of its 12 modules. `go list ./...` fails
    there ("directory prefix . does not contain modules listed in go.work"), golem's output is all but empty, 0
    crypto assets. The same cdxgen run on `tools/tuf` reports 17.
- **As shipped.** No option of cdxgen 13.5.0 runs the crypto analysis per module, and every tool runs on the
  repository root. Scanning each module apart would steer the tool, so the results stay and this is a finding about
  cdxgen: a repository's module layout decides how much of its code cdxgen's CBOM covers.
- **The layout of the corpus** (read from each repository's tree at its pinned commit, the `go.mod` and `go.work`
  paths): of the 54 Go repositories, 27 are one root module, 18 have a root module and nested ones, and 9 have no
  root module. Of those 9, 4 hold one module in a subfolder and 5 hold several, and one has a `go.work` at the root
  (sigstore/scaffolding).
- **In the corpus run.** In the 18 repositories with a root module and nested ones, every algorithm cdxgen locates lies
  in the root module. The other seven Go tools report 2'451 records in Go files of the nested modules, in 10 of the 18
  repositories, which is 6 % of their 42'564 records in the corpus's Go files. Without a root module cdxgen does report
  from the modules below, in riffpad/riffpad from three of them. It reports no cryptography in 5 repositories where six
  or seven other tools report 76 of the corpus's 453 Go items: imulab/go-scim and sigstore/scaffolding (above),
  ovn-kubernetes/ovn-kubernetes (four modules, none at the root), and gardener/gardener and Gaurav-Gosain/tuios, which
  have a root module, nested ones and a `go.work`. The debug runs do not cover the last three.
- **In the mutation run.** 35 of the 450 injected Go calls sit in modules cdxgen does not read: 20 in nested
  modules below a root module (imulab/go-scim 14, reugn/go-streams 5, go-gorm/gen 1) and the 15 of
  sigstore/scaffolding. cdxgen finds none of them, while the other seven Go tools find 66 to 97 % of them. Of the
  other 415 calls it finds 317, a recall of 0.76 against 0.70 over all 450. Its remaining misses follow the
  snippet: it never reports the 3DES-CBC and the RSA-OAEP call (0 of 28 each).
