# CycloneDX reference files (vendored)

Unmodified copies from the CycloneDX specification repository, pinned to one release so that the
normalizer and the schema validation give the same answer on every machine. The registry has no version of its own
(its `lastUpdated` field did not change between releases), so the release of the specification is its version.

- Source: https://github.com/CycloneDX/specification, directory `schema/`
- Release: 1.7.2 (tag `1.7.2`, commit `349314a9d7671d7d2ca5b711a725f49a73979da6`, published 2026-09-17), the latest
  release at the cutoff date of the tool versions (2026-10-30, `docs/tool-versions.md`)
- License: Apache-2.0 (`LICENSE`, copied from the same tag)

| File | Used for | sha256 |
|---|---|---|
| `cryptography-defs.json` | CycloneDX 1.7 cryptography registry (`lastUpdated` 2026-02-24): algorithm families with name patterns and primitives, elliptic curves with OIDs and aliases. Canonical vocabulary of `analysis/normalize/vocab.py`. | `cc170879…1146` |
| `cryptography-defs.schema.json` | 1.7 enums `algorithmFamiliesEnum` and `ellipticCurvesEnum` (referenced by `bom-1.7.schema.json`) | `027b059a…5b44` |
| `bom-1.6.schema.json`, `bom-1.7.schema.json` | the official JSON schemas; the normalizer checks every value it reads against the version a CBOM declares (`analysis/normalize/conformance.py`) | `18f57f74…5b37d`, `73308ede…76ce` |
| `spdx.schema.json`, `jsf-0.82.schema.json` | referenced by the bom schemas; needed for full validation | `4b345e23…b47b359`, `8bae002c…0aae` |

Crypto fields (`cryptoProperties`, component type `cryptographic-asset`) exist in CycloneDX only since 1.6, so
older schemas are not vendored. IBM's pre-standard `1.4-cbom-1.0` (CryptobomForge) is a separate dialect without
an official schema here.

To bump: download the files of a newer release, update the release and hashes above, rerun the tests and
`make analysis ARGS="normalize <exp>"`.
