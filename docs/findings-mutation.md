# Findings of the mutation run

The review of `mutation-main`, a mutation run: known cryptographic calls and decoys injected into real repositories, one
per mutant, and scanned by the eligible tools. It ran on 2026-12-05 and 2026-12-06 on the build of the paper's
experiments, `f09021d5273e`, and on their tool versions. It is not one of the paper's experiments, which
[`findings.md`](findings.md) reviews, and its export is not part of the published dataset. How such a run is set up and
what its tables hold is in the experiment guide ([Mutation runs](../experiments/README.md#mutation-runs)).

## The hosts
- **A failed scan keeps a repository out** for every tool: `mutation-main` takes per language the 30 repositories with
  the smallest checkout among those on which every tool completed, Java's and Go's from the corpus (`corpus-main`) and
  Python's from the host sample (`corpus-pyca`).
- **Java's and Go's hosts.** 14 repositories of the corpus experiment have a failed scan (6 Python, 6 Java, 2 Go), which
  leaves 48, 48 and 52 on which every tool completed. Java's and Go's 30 with the smallest checkout are the hosts.
- **Python's hosts come from a separate sample.** 8 of Python's 15 snippets use the `cryptography` package, a snippet
  goes only into a repository that declares its library, and 8 of the corpus's 54 Python repositories declare it, 4 of
  them among the 30 with the smallest checkout on which every tool completed. The host sample is a separate sample of
  the corpus's frame for repositories that declare the package. It is drawn like the corpus (seed, order and checks): 54
  of 858 candidates gone through, 6 per cell, with those 8 among them. Scanned with every eligible tool (`corpus-pyca`,
  44 min), 376 of its 378 scans gave a CBOM, and CBOMkit ended with a parse error on 2 repositories
  (HazyResearch/minions, PancrePal-xiaoyibao/PancrePal-xiaoyibao), which leaves 52 on which every tool completed. The 30
  with the smallest checkout are Python's hosts, 4 of them also in the corpus. The selection of all three languages is
  `experiments/corpus/mutation-main.yaml`.

## Mutation run (mutation-main)
- **The experiment.** 90 repositories, 30 per language, each in up to 31 variants: the original, 15 mutants with an
  injected call and 15 with an injected decoy. A decoy kind goes into a host function once, and UlionTse/translators has
  one function that can host, so it takes 8 of its 15 decoys. That is 2'693 mutants, 1'350 calls and 1'343 decoys, from
  the catalog versions `2026-12-03.1` (Java) and `2026-10-29.1` (Python and Go). All of them can be made again,
  identically (`make experiment-verify-mutants NAME=mutation-main`). Of the 27'830 pairs of a tool and a variant, 8'349
  are unsupported and 19'481 are scans. 19'480 scans gave a CBOM and one failed. The experiment took 10 h 28 min and
  56.4 tool-hours, the longest queue being CipherRadar's (10.3 h). The VM peaked at 33.1 of 121.5 GiB.
- **CBOMkit's server ran out of heap once.** One server process takes CBOMkit's 2'783 scans ([How the tools are
  run](findings.md#how-the-tools-are-run)). Scan 611 in the order they started, a decoy mutant of the Python host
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
  `src/` directory ([How the tools are run](findings.md#how-the-tools-are-run)).
- **cdxgen in Go.** In a repository with a module at the root, cdxgen's cryptographic analysis covers that module only
  ([cdxgen analyzes one Go module](findings.md#cdxgen-analyzes-one-go-module)). 35 of the 450 injected Go calls sit in
  modules it does not analyze: 20 in nested modules below a root module (imulab/go-scim 14, reugn/go-streams 5,
  go-gorm/gen 1) and the 15 of sigstore/scaffolding. cdxgen finds none of them, while the other seven Go tools find 66
  to 97 % of them. Of the other 415 calls it finds 317, a recall of 0.76 against 0.70 over all 450. Its remaining misses
  follow the snippet: it never reports the 3DES-CBC and the RSA-OAEP call (0 of 28 each).
