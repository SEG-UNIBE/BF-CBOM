# Normalizer fixtures

Small excerpts (a few components each, occurrences trimmed to two or three) of real CBOMs from experiment
`corpus-pilot-small` (16 pinned projects, run on 2026-10-16), and complete CBOMs of the tools that failed the bar on one micro
project each. The micro projects named below are the pilot's, not those in `experiments/corpus/micro`. Each file names
its source snapshots in `metadata.properties` (`bf-cbom:fixture-origin`). They pin the per-tool quirks the adapter
specs in `analysis/adapters/` handle; `tests/test_normalize.py` uses them.

| File | Tool (version) | What it exercises |
|---|---|---|
| `cryptoscan.json` | CryptoScan 1.4.0 | per-occurrence `symbol` (`KeySize = 2048`, `iterations = 5`, `TLSv1.2`, `ed25519`), a multi-algorithm category name, a certificate check |
| `cbomkit-jar.json` | CBOMkit-action v2.3.0 | `dependencies`: RSA-OAEP -> SHA-256 (digest), salt -> HKDF (key family), salt sizes |
| `cipherradar.json` | CipherRadar efa5d9d | `algorithmFamily` contradicting the name (SHA-1 labeled SHA-2), `algorithmRef` / `signatureAlgorithmRef`, a crypto library import |
| `qdarpan.json` | qdarpan 0.1.0 | `qdarpan:family`, crypto library components (`jca`, `crypto/rsa`) |
| `securin-xbom.json` | xbom 0.1.0 | out-of-spec primitive `pk`, related material of type `prng` |
| `scanoss.json` | crypto-finder 0.37.1, open rules (on the Go and C micro projects, 2026-10-17) | registry and API spellings (`HMAC-sha512`, `RSA-OAEP-sha256`, `des_ede3_cbc`, `OpenSSL-RAND`, `PBKDF2---`), AES key length in bytes |
| `qelens.json` | qelens cbom 0.1.2 (on the Python micro project, 2026-10-19; complete) | absolute paths under the clone, category names (`HASHING (see usage)`), a lockfile dependency |
| `cryptarium.json` | cryptarium 0.3.0 (on the C micro project, 2026-10-19; complete) | a CBOM without locations, `UNKNOWN` names, AES with primitive `ae` |
| `qscan.json` | qScan 0.12.0 (on the Python micro project, 2026-10-19; complete) | `location: <file>:<line>`, names `<algorithm> (<primitive>)`, the algorithm in parameterSetIdentifier |
| `deepseek.json` | deepseek-chat (our LLM worker) | `assetType: key`, padding `PSS`, mode `KW`, `bf-cbom:digest` |
| `cryptobomforge-empty.json` | cryptobom-forge 1.1.0 (on a CodeQL SARIF with zero results, 2026-10-20; complete) | the tool's own empty draft document (no `components` key): 0 records, no error, non-CycloneDX in Content's conformance check |

The xgrep test uses hand-written CBOMs in the tool's format.
