"""Offline analysis of stored CBOMs: normalize -> match -> score.

Pure Python, no Redis, no UI. Reads the result tree written by the batch runner
(`common/experiment.py`) or any CycloneDX CBOM dict. Contents:

- `normalize`:   CBOM -> normalized records (CBOM^norm), one adapter spec per tool (analysis/adapters/),
                 shared vocabulary (analysis/data/algorithms.yaml + the CycloneDX 1.7 registry), conformance
                 of every value read against the CycloneDX version the CBOM declares
- `levels`:      the L0-L4 normalization ladder (how much agreement normalization creates) and which algorithms
                 each tool reports per repository
- `schema`:      Content: whole-document CycloneDX validation, meaningful shares, traceability (`snapshots` reads the
                 files of a pinned commit from the git mirror or a fetched cache)
- `matchers`:    n-way matchers over the records: `exact` (canonical identity, call-site subgroups) and, as an optional
                 cross-check, `raqun`
- `score`:       the per-tool rates without ground truth (Agreement); `stability`: run-to-run stability
- `mutation`:    Detection: which injected calls and decoys a tool reports
- `groundtruth`: scoring against the micro projects' ground truth (experiments/corpus/micro/ground_truth.yaml)
- `tables`:      flat CSV tables (runs, normalized records, matcher groups/members/agreement, micro scores)
- `summary`:     `_SUMMARY.md` rendered from the CSV tables; `latex`: the paper's tables and key numbers, likewise
- `rqs`:         the research questions; `costs`: LLM costs; `freeze`: the frozen vocabulary and specs
"""
