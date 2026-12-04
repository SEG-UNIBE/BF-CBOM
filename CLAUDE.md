# CLAUDE.md

Guidance for Claude Code in this repository.
BF-CBOM runs CBOM generators (tools that write a Cryptography Bill of Materials) on the same source code and compares
what they report. `README.md` introduces it and links every other document; read the one for your task first:

- `experiments/README.md`: running experiments, specs, corpus sampling, the output files
- `analysis/README.md`: assets, records and items, normalization, the L0-L4 ladder, voter groups
- `docs/findings.md`, `docs/tool-versions.md`: the paper's runs and every tool's pinned version

## Layout

- `coordinator/`: the Streamlit UI; `workers/`: one container per tool; Redis queues the jobs between them
- `common/`: the job protocol, the experiment logic and the tool registry (`tools.yaml`)
- `misc/cli/`: the `bf-cbom` command line, which runs in the `runner` container
- `analysis/`: offline analysis of stored CBOMs; `mutation/`: injects known calls and decoys into real projects

## Commands

- Check every change, as CI does: `uv run ruff check --fix`, `uv run ruff format`, `uv run pytest`.
- Start the stack with `make up-prod`, never with plain `docker compose`: the Makefile sets the image names and versions.
- After a pull, run `make up-prod` again, because the images contain the code.
- Results stay in Docker volumes. `make experiment-export NAME=<exp>` copies them to `experiments/results/`.
- Analyze an unzipped export without Docker:
  `RESULTS_DIR=experiments/results uv run bf-cbom analysis report <exp>`.
- Ask before starting an experiment: the large ones take hours and need a big host.

## Rules for the study

- **Tools run as shipped.** Give each tool its documented best invocation. Fix our setup, never the tool, its input or
  its output. A crash or a timeout is a result.
- **Check a zero before accepting it.** Find out whether the tool or our setup caused it.
- **Never force a tool's output into the "right" class.** The differences between tools are the findings.
- **The vocabulary is frozen.** Any edit to `analysis/data/algorithms.yaml` or `analysis/adapters/*.yaml`, comments
  included, needs a new version and an entry in `analysis/data/CHANGELOG.md`.
- **Versions are pinned** and follow one cutoff date for all tools. Never pin an older dependency to avoid a bug.
- **Results are regenerated, not migrated.** Keep one code path, without support for older result layouts.

## Writing

- Describe what is there. No to-dos, plans or status notes in tracked files.
- Use the paper's terms: *injected* calls and decoys, *known* calls, *conformance*, bar *passed* or *failed*.
- Write American English.
- Name a research question by its title (Agreement), not its number. `analysis/rqs.py` defines them.

## Commits

Claude contributes openly: its commits carry a `Co-Authored-By` line.
Commit finished, tested work on `dev`, and ask before pushing, merging or releasing.
