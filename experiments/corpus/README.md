# Corpus

Repository lists and fixtures for the batch experiments (`experiments/*.yaml`, see
[the experiment guide](../README.md)). This directory is available read-only in the `runner` container at
`/app/experiments/corpus` through the experiments mount.

| path | content |
|---|---|
| `micro/<language>/` | generated micro projects for Java, Python and Go, each with 14 expected crypto calls in separate functions and eight decoys; published to the local git server as fixture repos `bfcbom/micro-<language>` (`path:` in an experiment spec) |
| `micro/ground_truth.yaml` | generated expected items, function-body lines, canonical records, accepted locations and decoys; read by `analysis/groundtruth.py` (`make analysis ARGS="micro <exp>"`) |
| `exclusions.yaml` | the repos and name patterns the corpus builder never samples (the generators' own repos and test suites, CBOM benchmarks, BF-CBOM itself), each with its reason, and `pilot_sets`: the three pilot files below, whose repositories were scanned before the corpus was drawn and are never sampled; `tailored_on` repos of `common/tools.yaml` are excluded as well |
| `pilot-2026-10-08.yaml` | the 12 real projects of the pilot experiment in Java, Python and Go, pinned to the commits scanned then; use with `corpus: corpus/pilot-2026-10-08.yaml` |
| `pilot-2026-10-08-all.yaml` | all 16 pilot projects as scanned then, the four in TypeScript, C and JavaScript included: the record of the pilot, the first of the `pilot_sets` in `exclusions.yaml`; no experiment uses it |
| `pilot-2026-10-22.yaml` | second pilot: 60 manually selected repositories, 20 each in Java, Python and Go, pinned to default-branch HEADs on 2026-10-22; used by `experiments/corpus-pilot-medium.yaml` |
| `icpc-2026.yaml` | the 23 ICPC paper repositories pinned at their HEAD of 2026-10-18; no tool was tuned on them, but their outputs were reviewed and prompted a few vocabulary entries, so they count as a pilot set; six are marked `expect_crypto: low` |
| `corpus-pc1.yaml` ... `corpus-pc6.yaml` | the stratified GitHub corpus built by `make corpus` on 2026-10-30 (seed 20261015, the default bins, size cap 1536 MB): 1 to 6 repos per (language x star bin x size bin) cell, 27 to 162 repos; the draws are nested (pcN is inside pcN+1, every repo at the same commit in each file). Redrawn frozen on 2026-11-18 with the pilot sets excluded (`--as-of 2026-10-30T15:05:23Z`, recorded as `params.as_of`): in pc6, `cisco-ai-defense/skill-scanner` and `dromara/Sa-Token` gave way to the next candidates of their cells, `rust-lang/this-week-in-rust` and `bethington/ghidra-mcp`, and the other 160 repositories are as drawn on 2026-10-30. Each file holds every sampled repo with its commit, `stratum`, `crypto_apis` (the API families the pre-filter matched) and `topics`, the cells with their populations, and every excluded candidate with its reason (`experiments/README.md` "Corpus sampling"). `corpus-main.yaml` runs pc6 |
| `corpus-pc6-frame.yaml.zip` | the frame of that search, zipped (25 MB unzipped): every enumerated repo of every cell, the search date and the crypto checks by commit. The frame ends at the size cap: on the search date, GitHub's search counted 501 repositories above it that meet the other criteria (Java 86, Python 381, Go 34; the cells' query with `stars:>=50 size:>1572864`), a count that no file lists by name; `--frame` reads it zipped and redraws from it without a search request, and with `--as-of` it repeats the draw exactly (`experiments/README.md`, frozen redraw). `make corpus` writes new corpora to `/data/results/corpus/` in the runner, and `make corpus-export` copies them into `experiments/results/`; a corpus is adopted by copying it here |
| `corpus-pc6-pyca.yaml` | Python's host sample for the mutation run: a separate sample from that frame, drawn like `corpus-pc6.yaml` (same seed, order, parameters and checks, `--only Python`) with one more criterion, that the repository declares the libraries the snippets need, pyca `cryptography` (`--snippet-libraries`); 6 per cell, 54 repositories, of 858 candidates gone through. The 8 Python repositories of `corpus-pc6.yaml` that declare the library are in it at the same commits. `corpus-pyca.yaml` runs it |
| `corpus-pc6-pyca-frame.yaml.zip` | the frame of the host sample, zipped: the frame above with the checks of every candidate the host sample reached, each with its answer on the libraries, and the four candidates without a commit at the draw's moment; it repeats the host sample without a request |
| `mutation-main.yaml` | the corpus of the mutation run: per language the 30 repositories with the smallest checkout where every supported tool's run was ok, at their pinned commits, Java's and Go's of `corpus-main` and Python's of `corpus-pyca`; written by `make corpus-smallest` ([how](../README.md#from-the-corpus-run-to-the-mutation-run)) |

`mutation/micro.py` generates both the micro source files and their ground truth from
`mutation/catalog/{java,python,go}.yaml`. Edit the catalogs or generator, then run
`uv run python -m mutation.micro`; do not edit or reformat the generated files, because the ground truth records
their exact lines. Tests check that the checked-in files match the generator.

The bar is at least 7 of 14 calls found in their functions, leniently, in one paper language. The analysis
also reports strict and repository-level recall, precision, F1 and decoy hits. The hit and accepted-location rules
are stated in the ground truth's header. The snippets, the decoys and the ground truth were written with AI
assistance.

**The eight decoys** (`decoys:` in each catalog; one function each in the micro projects, and the mutation harness
injects the same ones as mutants, `decoys` in a spec's `mutation:` block) are known negatives, each aimed at one way a
tool can be fooled:

| decoy | what it is | the trap |
|---|---|---|
| `comment` | a comment naming algorithms (`TODO: replace the MD5 and DES fallbacks with SHA-256 and AES`) above plain arithmetic | a tool that matches algorithm names without reading code reports MD5, DES, SHA-256 and AES |
| `log-message` | a print or log statement whose string names algorithms (`"RSA and ECDSA keys are rotated nightly"`) | the same names inside a string literal, which some pattern tools scan and some skip |
| `crc32` | a CRC32 checksum (`zlib.crc32`, `java.util.zip.CRC32`, `hash/crc32`) | a hash-like API that is no cryptography; a tool that takes every checksum or `hash` package for a crypto asset reports it |
| `base64` | a Base64 encoding (`base64.b64encode`, `java.util.Base64`, `encoding/base64`) | an encoding that sits next to keys and ciphertext in real code but is no cipher; a tool that lists encoders with ciphers reports it |
| `identifier` | a variable named after an algorithm that holds plain text (`sha256Tag = "checksum-" + len`) | an algorithm name inside an identifier; a tool that matches names in code, not only in strings and comments, reports SHA-256 |
| `hex-constant` | a 64-digit hex string constant (`expectedHex = "9f86d081…0a08"`, the length of a SHA-256 digest or an AES-256 key), only its length is used | a value shaped like a key or a digest; a tool that reports key material or secrets by shape lists it |
| `url` | a download URL ending in `.sha256` (`https://example.org/downloads/app-1.0.tar.gz.sha256`) | an algorithm name as a file suffix inside a URL; the string-matching trap in its most common real-world form |
| `cert-path` | a path string naming a certificate file (`config/certs/ca_ecdsa.pem`; no such file exists, only its suffix is checked) | a certificate or key file name carrying an algorithm; a tool that lists certificates by file name reports ECDSA (cdxgen names its certificate assets after their files) |

Any crypto record on a decoy's lines is a false positive with ground truth (the micro check's `decoys` column; a
mutant's `false_positive` in `mutation.csv`). A non-cryptographic PRNG (`math/rand`, `random`) is deliberately not a
decoy: the vocabulary counts PRNGs as findings, so a report there would not be a clean false positive.

The pilot of 2026-10-08 had micro projects of its own, in five languages with 11 items each. Their ground truth,
`tests/fixtures/pilot/ground_truth-2026-10-08.yaml`, serves the tests on the pilot's CBOMs only, and the pilot's
scores are not comparable with those of the projects here.

Fixture commits are deterministic (fixed author and date, `common/experiment.py:publish_fixture`),
so a micro project has the same snapshot SHA on every machine as long as its files are unchanged.
