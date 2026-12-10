"""The L0-L4 normalization ladder (analysis/levels.py) on tiny hand-written CBOMs."""

from analysis import levels as lv
from analysis.levels import (
    LEVELS,
    PARAMETER_LEVELS,
    algorithms_at,
    clusters_at,
    identity,
    item_rows,
    ladder,
    level_matches,
)
from analysis.normalize import load_adapter, normalize_cbom
from analysis.normalize.specs import spec_files
from analysis.normalize.vocab import load_vocabulary


def _records(tool: str, *names: str, family_field: str | None = None, version: str = "1.6"):
    comps = []
    for n in names:
        cp = {"assetType": "algorithm"}
        if family_field:
            cp["algorithmProperties"] = {"algorithmFamily": family_field}
        comps.append({"type": "cryptographic-asset", "name": n, "cryptoProperties": cp})
    return normalize_cbom({"bomFormat": "CycloneDX", "specVersion": version, "components": comps}, tool).records


def test_identity_per_level():
    (rec,) = _records("t", "AES-256-GCM")
    assert [identity(rec, lv) for lv in LEVELS] == ["AES-256-GCM", "aes256gcm", "aes256gcm", "AES", "AES"]
    (des,) = _records("t", "DESede")
    assert identity(des, "L1") == "desede" and identity(des, "L2") == "3DES"
    (cr,) = _records("t", "RSA-ECB/OAEPWithSHA-256AndMGF1Padding", family_field="RSASSA-PKCS1", version="1.7")
    assert identity(cr, "L2") == "RSASSA-PKCS1"  # 1.7 algorithmFamily is standard vocabulary


def test_ladder_counts_confirmations_by_other_voter_groups():
    records = {
        ("s", "a"): _records("a", "SHA-256", "AES-256-GCM"),
        ("s", "b"): _records("b", "sha256", "AES"),
        ("s", "c"): _records("c", "SHA-256", "AES-256-GCM"),  # same voter group as a: never confirms a
    }
    rows = {(r.level, r.tool): r for r in ladder(records, {"a": "g1", "b": "g2", "c": "g1"}, dims=("algorithm",))}
    assert [(rows[(lv, "a")].confirmed, rows[(lv, "a")].items) for lv in LEVELS] == [
        (0, 2), (1, 2), (1, 2), (2, 2), (2, 2)]  # fmt: skip
    assert rows[("L3", "all")].share == 1.0


def test_ladder_counts_its_items_under_stricter_thresholds():
    records = {
        ("s", "a"): _records("a", "SHA-256", "AES"),
        ("s", "b"): _records("b", "sha256", "AES"),
        ("s", "c"): _records("c", "SHA256", "AES"),
        ("s", "d"): _records("d", "MD5"),
        ("s", "e"): _records("e"),  # a CBOM without an algorithm: the tool ran, so it counts for the half
    }
    voters = {t: f"g{t}" for t in "abcde"}
    rows = {(r.level, r.tool): r for r in ladder(records, voters, dims=("algorithm",))}

    def counts(level: str, tool: str) -> tuple:
        r = rows[(level, tool)]
        return r.confirmed, r.confirmed_2, r.confirmed_3, r.confirmed_half

    assert counts("L0", "a") == (1, 1, 0, 1)  # AES by two others: three of the five tools, SHA-256 alone
    assert counts("L1", "a") == (2, 2, 0, 2)  # the three spellings of SHA-256 fold into one
    assert counts("L4", "d") == (0, 0, 0, 0)  # MD5: one tool of five
    assert counts("L4", "all") == (6, 6, 0, 6) and rows[("L4", "all")].items == 7
    by_dim = {(r.dimension, r.level, r.tool): r for r in ladder(records, voters)}
    assert by_dim[("key_size", "L2", "all")].confirmed_half is None  # the thresholds are the algorithm ladder's


def test_ladder_excludes_tailored_pairs_on_both_sides():
    records = {
        ("s", "a"): _records("a", "SHA-256"),
        ("s", "b"): _records("b", "SHA-256"),
    }
    voters = {"a": "g1", "b": "g2"}
    rows = {(r.level, r.tool): r for r in ladder(records, voters, exclude={("s", "b")}, dims=("algorithm",))}
    assert ("L3", "b") not in rows  # b was tuned on s: not scored there ...
    assert (rows[("L3", "a")].items, rows[("L3", "a")].confirmed) == (1, 0)  # ... and it confirms nobody


def test_tool_labels_resolve_at_l4_and_no_spec_makes_judgments(tmp_path):
    (tmp_path / "t.yaml").write_text(
        "spec: t\ninherits: _cyclonedx\nsources: [base]\n"
        "dictionary:\n  name:\n    Cert Check: {protocol: TLS, interpretive: true}\n    weird-rand: {family: PRNG}\n",
        encoding="utf-8",
    )
    spec = load_adapter("t", str(tmp_path))
    bom = {"bomFormat": "CycloneDX", "specVersion": "1.6", "components": [
        {"type": "cryptographic-asset", "name": "weird-rand", "cryptoProperties": {"assetType": "algorithm"}},
        {"type": "cryptographic-asset", "name": "Cert Check", "cryptoProperties": {"assetType": "algorithm"}},
    ]}  # fmt: skip
    rand, cert = normalize_cbom(bom, "t", spec=spec).records
    # a tool's own label is tool-specific: unknown at L2/L3, resolved at L4
    assert rand.via["family"] == "dictionary"
    assert [identity(rand, lv) for lv in ("L2", "L3", "L4")] == ["weirdrand", "weirdrand", "PRNG"]
    # the engine tags a judgment entry (`interpretive`), but no shipped spec may contain one (analysis/README.md):
    # what a tool reports is the finding, not what we think it meant
    assert cert.via["protocol"] == "interpretive" and identity(cert, "L4") is None
    import yaml

    for path in spec_files():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for dim, table in (data.get("dictionary") or {}).items():
            for key, entry in (table or {}).items():
                assert not (isinstance(entry, dict) and entry.get("interpretive")), f"{path.name}: {dim}/{key}"


def test_parameter_ladder_admits_values_by_source():
    standard = _records("a", "AES", family_field="AES")  # no parameters in standard fields
    (parsed,) = _records("b", "AES-256-GCM")
    (also,) = _records("c", "AES-256-GCM")
    records = {("s", "a"): standard, ("s", "b"): [parsed], ("s", "c"): [also]}
    rows = {(r.dimension, r.level, r.tool): r for r in ladder(records, {"a": "g1", "b": "g2", "c": "g3"})}
    assert ("key_size", "L0", "b") not in rows and ("key_size", "L2", "b") in rows
    l2 = rows[("key_size", "L2", "b")]
    assert (l2.items, l2.confirmed) == (1, 0)  # the pair exists (fixed unit), parsed values are not admitted
    assert (rows[("key_size", "L3", "b")].items, rows[("key_size", "L3", "b")].confirmed) == (1, 1)
    assert (rows[("mode", "L4", "all")].items, rows[("mode", "L4", "all")].confirmed) == (2, 2)
    assert set(PARAMETER_LEVELS) == {r.level for r in rows.values() if r.dimension != "algorithm"}


def test_closure_adds_implied_algorithms_without_pooling():
    (hmac,) = _records("a", "HmacSHA256")
    vocab = load_vocabulary()
    assert vocab.implied(hmac.values) == ["SHA-256"]
    assert set(algorithms_at([hmac], "L3", vocab)) == {"HMAC"}
    assert set(algorithms_at([hmac], "L3", vocab, closure=True)) == {"HMAC", "SHA-256"}
    assert set(algorithms_at([hmac], "L2", vocab, closure=True)) == {"hmacsha256"}  # nothing parsed at L2
    rows = item_rows({("s", "original", "a"): [hmac]}, {"a": "a"}, run=1, closure=True)
    assert {(r["unit"], r["implied"]) for r in rows} == {("HMAC", False), ("SHA-256", True)}
    assert all(r["k_L0"] == 1 and r["k_L4"] == 1 for r in rows)
    (pbkdf,) = _records("a", "PBKDF2WithHmacSHA1")
    assert vocab.implied(pbkdf.values) == ["SHA-1", "HMAC"]


def test_ladder_is_cumulative_on_the_fixed_l4_unit():
    """The unit is the L4 identity; the relation is cumulative: a match at a lower level is never lost."""
    # a: two spellings of one algorithm; b: one. The unit stays one item, confirmed from L1 on (aes = AES)
    records = {("s", "a"): _records("a", "AES-256-GCM", "aes"), ("s", "b"): _records("b", "AES")}
    rows = {(r.level, r.tool): r for r in ladder(records, {"a": "g1", "b": "g2"}, dims=("algorithm",))}
    assert [(rows[(lv, "a")].items, rows[(lv, "a")].confirmed) for lv in LEVELS] == [(1, 0)] + [(1, 1)] * 4
    # the same raw string, resolved differently: a's "foo" has algorithmFamily AES, b's RSA
    records = {
        ("s", "a"): _records("a", "foo", family_field="AES"),
        ("s", "b"): _records("b", "foo", family_field="RSA"),
    }
    assert [identity(r, "L4") for r in records[("s", "a")] + records[("s", "b")]] == ["AES", "RSA"]
    rows = {(r.level, r.tool): r for r in ladder(records, {"a": "g1", "b": "g2"}, dims=("algorithm",))}
    assert all(rows[(lv, t)].share == 1.0 for lv in LEVELS for t in ("a", "b"))  # verbatim equal: agree everywhere
    assert all(rows[(lv, "all")].multi_unit_clusters == 1 for lv in LEVELS)  # the `foo` cluster spans AES and RSA
    items = level_matches(records[("s", "a")] + records[("s", "b")])
    assert set(items) == {"AES", "RSA"} and items["AES"].k_at("L0", {"a": "a", "b": "b"}) == 2
    # a name nobody understands has no unit: it is no item and matches nothing
    records = {("s", "a"): _records("a", "AES", "parseCsvMap"), ("s", "b"): _records("b", "parseCsvMap")}
    rows = {(r.level, r.tool): r for r in ladder(records, {"a": "g1", "b": "g2"}, dims=("algorithm",))}
    assert (rows[("L4", "a")].items, rows[("L4", "a")].confirmed) == (1, 0) and rows[("L4", "b")].items == 0


def test_generic_reports_attach_without_merging_and_bridges_do_not_merge():
    """SHA-2 (generic) next to SHA-256 and SHA-512: the generic record confirms both and is confirmed, but SHA-256 and
    SHA-512 stay two clusters; a record with different identities per level sits in two clusters that never merge."""
    records = {
        ("s", "a"): _records("a", "SHA-256"),
        ("s", "b"): _records("b", "SHA-512"),
        ("s", "c"): _records("c", "SHA-2"),
    }
    voters = {"a": "a", "b": "b", "c": "c"}
    items = level_matches(records[("s", "a")] + records[("s", "b")] + records[("s", "c")])
    assert set(items) == {"SHA-256", "SHA-512", "SHA-2"}
    l4 = {c.key: c for c in clusters_at(items, "L4")}
    assert set(l4) == {"SHA-256", "SHA-512", "SHA-2"}
    assert [r.tool for r in l4["SHA-256"].members] == ["a"] and [r.tool for r in l4["SHA-256"].attached] == ["c"]
    assert [r.tool for r in l4["SHA-512"].attached] == ["c"] and l4["SHA-512"].reason == {"c:0:0": "generic"}
    assert l4["SHA-2"].attached == [] and all(len(c.units(load_vocabulary())) == 1 for c in l4.values())
    assert items["SHA-256"].confirmed_at("L4", "a", voters) and items["SHA-2"].confirmed_at("L4", "c", voters)
    assert not items["SHA-256"].confirmed_strictly_at("L4", "a", voters)  # only through the attached generic report
    assert not items["SHA-256"].confirmed_at("L1", "a", voters)  # generic knowledge exists from L2 on
    rows = {(r.level, r.tool): r for r in ladder(records, voters, dims=("algorithm",))}
    assert (rows[("L4", "all")].confirmed, rows[("L4", "all")].confirmed_strict) == (3, 0)
    assert rows[("L4", "all")].multi_unit_clusters == 0
    # a component named `hmac.new` with SHA-2 in its family field: the raw name at L0/L1, the field's SHA-2 at L2, the
    # parsed HMAC at L3, the field's SHA-2 at L4: the record sits in the HMAC and the SHA-2 cluster, which never merge
    comp = {
        "type": "cryptographic-asset",
        "name": "hmac.new",
        "cryptoProperties": {"assetType": "algorithm", "algorithmProperties": {"algorithmFamily": "SHA-2"}},
    }
    (rec,) = normalize_cbom(
        {"bomFormat": "CycloneDX", "specVersion": "1.7", "components": [comp]}, "cipherradar"
    ).records
    assert rec.name_kind is None
    assert [identity(rec, lv) for lv in LEVELS] == ["hmac.new", "hmacnew", "SHA-2", "HMAC", "SHA-2"]


def test_xdh_attaches_to_x25519_and_x448_without_merging_them():
    # Java's `XDH` (5 voter groups write it on corpus-pilot-medium) is X25519 or X448
    items = level_matches(_records("a", "X25519") + _records("b", "XDH") + _records("c", "X448"))
    l4 = {c.key: c for c in clusters_at(items, "L4")}
    assert set(l4) == {"X25519", "XDH", "X448"}
    assert [r.tool for r in l4["X25519"].attached] == ["b"] and l4["X448"].reason == {"b:0:0": "generic"}
    assert l4["XDH"].attached == [] and [r.tool for r in l4["X25519"].members] == ["a"]
    voters = {"a": "a", "b": "b", "c": "c"}
    assert items["X25519"].confirmed_at("L4", "a", voters) and items["X448"].confirmed_at("L4", "c", voters)
    assert not items["X25519"].confirmed_strictly_at("L4", "a", voters)


def test_items_record_whether_their_family_is_the_registrys_and_the_delta_table_is_complete():
    """Normalization: `registry` on every item (its family is a CycloneDX registry entry, not an addition of
    algorithms.yaml), and registry-run<i>.csv lists every addition once with the items behind it, the units under no
    family and the identifier layer's sizes."""
    from analysis.normalize.vocab import load_vocabulary

    vocab = load_vocabulary()
    assert lv.unit_in_registry("AES", vocab) and lv.unit_in_registry("SHA-256", vocab)  # SHA-256 -> SHA-2
    assert not lv.unit_in_registry("RSA", vocab) and not lv.unit_in_registry("SHA1PRNG", vocab)  # -> CSPRNG
    items = [
        {"unit": "RSA", "repo": "a/x", "tool": "t1"},
        {"unit": "RSA", "repo": "a/y", "tool": "t2"},
        {"unit": "SHA1PRNG", "repo": "a/x", "tool": "t1"},
        {"unit": "AES", "repo": "a/x", "tool": "t1"},
        {"unit": "WeirdThing", "repo": "a/y", "tool": "t2"},
    ]
    rows = lv.registry_rows(items, vocab)
    additions = {r["name"]: r for r in rows if r["kind"] == "addition"}
    assert set(additions) == {n for n, f in vocab.families.items() if not f.registry} and len(additions) == 11
    rsa = additions["RSA"]
    assert (rsa["gap"], rsa["count"], rsa["repos"], rsa["tools"]) == ("scheme-less", 2, 2, "t1;t2")
    assert (additions["CSPRNG"]["count"], additions["CSPRNG"]["gap"]) == (1, "missing-family")
    assert additions["FN-DSA"]["count"] == 0 and additions["FN-DSA"]["note"]  # the delta is complete
    assert all(r["gap"] for r in additions.values()) and {r["gap"] for r in additions.values()} == {
        "missing-family", "scheme-less", "generic-marker", "non-crypto"}  # fmt: skip
    (unknown,) = [r for r in rows if r["kind"] == "unknown"]
    assert (unknown["name"], unknown["count"], unknown["tools"]) == ("WeirdThing", 1, "t2")
    layers = {r["name"]: r["count"] for r in rows if r["kind"] == "layer"}
    assert set(layers) == set(lv.LAYERS) and layers["algorithms"] == len(vocab.algorithms) and layers["apis"] > 50
    assert [r["kind"] for r in rows] == ["addition"] * 11 + ["unknown"] + ["layer"] * len(lv.LAYERS)
    assert set(lv.REGISTRY_COLUMNS) == set(rows[0])


def test_a_parameter_counts_from_the_level_that_admits_its_source():
    """L2 admits a value from a standard CycloneDX field, L3 also one parsed from the name, L4 any source. Below L2
    there is no normalized value, and a custom property is no standard field whatever its path looks like."""
    from analysis.levels import parameter_at
    from analysis.normalize import NormRecord

    def rec(via, src):
        return NormRecord("t:0:0", "t", 0, 0, name="AES-256", values={"key_size": 256}, via={"key_size": via},
                          src={"key_size": src})  # fmt: skip

    standard = "cryptoProperties.algorithmProperties.parameterSetIdentifier"
    cases = {
        ("field", standard): ["L2", "L3", "L4"],
        ("parse", "name"): ["L3", "L4"],
        ("field", "properties[qdarpan:key_size]"): ["L4"],  # a field, but not a standard one
        ("parse", "properties[detail]"): ["L4"],  # parsed, but not from the name
        ("derived", standard): ["L4"],  # read off a standard path's neighbor by us, not the field's own value
        ("derived", "derived:family"): ["L4"],
        ("derived", "derived:curve"): [],  # the curve restated as a key size: no report of the tool at any level
        ("api", "name"): ["L4"],  # the name is an API, not an algorithm spelling
    }
    for (via, src), admitted in cases.items():
        got = [lv for lv in LEVELS if parameter_at(rec(via, src), lv, "key_size") == 256]
        assert got == admitted, (via, src)
    assert all(parameter_at(rec("field", standard), lv, "mode") is None for lv in LEVELS)  # no value, no level
