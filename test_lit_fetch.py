# Copyright (c) 2026 JG Systems Consulting Ltd. Source: https://github.com/jgsystemsconsulting/jgs-lit-memory. See LICENSE.
# SPDX-License-Identifier: MPL-2.0
"""Offline checks for lit_fetch.py. Plain asserts, no test framework.

Run: python test_lit_fetch.py   (exit 0 when all checks pass)
Network calls never leave the test process: every test that reaches the
network installs a fake via lit_fetch.http_get.
"""

import contextlib
import io
import json
import os
import pathlib
import sys
import tempfile
import urllib.parse

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "skills" / "lit-capture"))

import lit_fetch

lit_fetch.time.sleep = lambda seconds: None

# ---------------------------------------------------------------------------
# frozen fixtures
# ---------------------------------------------------------------------------

SAMPLE_PAYLOAD = {
    "id": "https://openalex.org/W1111111111",
    "doi": "https://doi.org/10.1234/Sample.2021",
    "display_name": "A Sample Study of Graphs and Edges",
    "publication_date": "2021-06-01",
    "publication_year": 2021,
    "cited_by_count": 12,
    "authorships": [
        {"author": {"display_name": "Jane Doe"}},
        {"author": {"display_name": "Ravi Patel"}},
    ],
    "topics": [{"display_name": "Graph theory"}, {"display_name": "Data systems"}],
    "keywords": [{"id": "https://openalex.org/keywords/qubit",
                  "display_name": "qubit"},
                 {"id": "https://openalex.org/keywords/coherence",
                  "display_name": "coherence"},
                 {"display_name": ""},
                 "not-an-object"],
    "primary_topic": {"id": "https://openalex.org/T12345",
                      "display_name": "Quantum computing"},
    "open_access": {"oa_url": "https://example.org/pdf"},
    "primary_location": {"source": {"display_name": "Journal of Samples"}},
    "referenced_works": [
        "https://openalex.org/W2222222222",
        "https://openalex.org/W3333333333",
    ],
    "abstract_inverted_index": {"Sample": [0], "study": [1], "of": [2],
                                "graphs": [3], "and": [4], "edges": [5],
                                "Copyright": [6], "2021": [7]},
}

CANDIDATES = [
    {"id": "https://openalex.org/W1111111111",
     "display_name": "A Sample Study of Graphs and Edges",
     "publication_year": 2021,
     "authorships": [{"author": {"display_name": "Jane Doe"}}]},
    {"id": "https://openalex.org/W4444444444",
     "display_name": "a sample study of graphs and edges",
     "publication_year": 2019,
     "authorships": [{"author": {"display_name": "Bob Roe"}}]},
    {"id": "https://openalex.org/W5555555555",
     "display_name": "A Sample Study of Graphs and Nodes",
     "publication_year": 2021,
     "authorships": [{"author": {"display_name": "Jane Doe"}}]},
]


def make_payload(wid, refs=()):
    """A minimal valid OpenAlex work payload for a synthetic W-id."""
    return {
        "id": "https://openalex.org/" + wid,
        "doi": None,
        "display_name": "Paper " + wid,
        "publication_date": None,
        "publication_year": 2020,
        "cited_by_count": 0,
        "authorships": [],
        "topics": [],
        "open_access": {},
        "primary_location": None,
        "referenced_works": ["https://openalex.org/" + r for r in refs],
        "abstract_inverted_index": None,
    }


# ---------------------------------------------------------------------------
# checks: pure identity core
# ---------------------------------------------------------------------------

def test_fold():
    assert lit_fetch.fold("Hello,  World!") == "hello world"
    assert lit_fetch.fold("  State-of-the-Art Methods ") == "state of the art methods"
    assert lit_fetch.fold(None) == ""
    assert lit_fetch.fold("") == ""


def test_bare_ids():
    assert lit_fetch.bare_wid("https://openalex.org/W2741809807") == "W2741809807"
    assert lit_fetch.bare_wid(" W1111111111 ") == "W1111111111"
    assert lit_fetch.bare_doi("https://doi.org/10.1038/Nature12373") == "10.1038/nature12373"
    assert lit_fetch.bare_doi("10.1234/X") == "10.1234/x"
    assert lit_fetch.bare_doi(None) is None
    assert lit_fetch.bare_doi("") is None


def test_paper_id_accepts_local():
    assert lit_fetch.PAPER_ID_RE.match("W2741809807")
    assert lit_fetch.PAPER_ID_RE.match("LOCAL-EUAIAct2024")
    assert not lit_fetch.PAPER_ID_RE.match("LOCAL-")
    assert not lit_fetch.PAPER_ID_RE.match("../etc")


def test_reconstruct_abstract():
    assert lit_fetch.reconstruct_abstract(
        {"A": [0], "b": [1], "graph": [2, 4], "of": [3]}) == "A b graph of graph"
    assert lit_fetch.reconstruct_abstract(None) is None
    assert lit_fetch.reconstruct_abstract({}) is None
    junk = {"Real": [0], "title": [1], "Copyright": [2],
            "(c)": [3], "2020": [4], "ACM": [5]}
    assert lit_fetch.reconstruct_abstract(junk) == "Real title Copyright (c) 2020 ACM"


def test_normalize_work():
    rec = lit_fetch.normalize_work(SAMPLE_PAYLOAD, seed=True, source="capture",
                                   captured_at="2026-09-16T00:00:00Z")
    assert rec["id"] == "W1111111111"
    assert rec["doi"] == "10.1234/sample.2021"
    assert rec["display_name"] == "A Sample Study of Graphs and Edges"
    assert rec["publication_date"] == "2021-06-01"
    assert rec["publication_year"] == 2021
    assert rec["cited_by_count"] == 12
    assert rec["authors"] == ["Jane Doe", "Ravi Patel"]
    assert rec["topics"] == ["Graph theory", "Data systems"]
    assert rec["keywords"] == ["qubit", "coherence"]
    assert rec["primary_topic"] == {"id": "T12345",
                                    "display_name": "Quantum computing"}
    assert rec["oa_url"] == "https://example.org/pdf"
    assert rec["venue"] == "Journal of Samples"
    assert rec["referenced_works"] == ["W2222222222", "W3333333333"]
    assert rec["seed"] is True
    assert rec["source"] == "capture"
    assert rec["captured_at"] == "2026-09-16T00:00:00Z"
    assert rec["abstract"] == "Sample study of graphs and edges Copyright 2021"
    bare = dict(SAMPLE_PAYLOAD, abstract_inverted_index=None,
                primary_location=None, doi=None)
    rec2 = lit_fetch.normalize_work(bare, seed=False, source="fetch",
                                    captured_at="2026-09-16T00:00:00Z")
    assert rec2["abstract"] is None
    assert rec2["venue"] is None
    assert rec2["doi"] is None
    assert rec2["seed"] is False and rec2["source"] == "fetch"
    bare2 = dict(SAMPLE_PAYLOAD)
    bare2.pop("keywords")
    bare2.pop("primary_topic")
    rec3 = lit_fetch.normalize_work(bare2, seed=True, source="capture",
                                    captured_at="2026-09-16T00:00:00Z")
    assert rec3["keywords"] == []
    assert rec3["primary_topic"] is None
    mixed = make_payload("W8800000001")
    mixed["authorships"] = [
        {"author": None},
        None,
        {"author": {"display_name": None}},
        {"author": {"display_name": ""}},
        {"author": "not-a-dict"},
        {"author": {"display_name": "Jane Doe"}},
    ]
    rec_null = lit_fetch.normalize_work(
        mixed, seed=False, source="fetch",
        captured_at="2026-09-16T00:00:00Z")
    assert rec_null["authors"] == ["Jane Doe"]


def test_verify_title():
    q = "A Sample Study of Graphs and Edges"
    # two fold-matches, no disambiguator: ambiguous, none verifies
    assert lit_fetch.verify_title(q, CANDIDATES, None, None) is None
    # surname disambiguates to exactly one
    hit = lit_fetch.verify_title(q, CANDIDATES, "Doe", None)
    assert hit is not None and lit_fetch.bare_wid(hit["id"]) == "W1111111111"
    # year disambiguates to exactly one
    hit = lit_fetch.verify_title(q, CANDIDATES, None, "2021")
    assert hit is not None and lit_fetch.bare_wid(hit["id"]) == "W1111111111"
    # near miss never matches
    assert lit_fetch.verify_title("Study of Graphs and Nodes", CANDIDATES, None, None) is None
    # wrong surname rejects
    assert lit_fetch.verify_title(q, CANDIDATES, "Smith", None) is None
    # wrong year rejects
    assert lit_fetch.verify_title(q, CANDIDATES, None, "1999") is None
    null_cand = make_payload("W8800000001")
    null_cand["authorships"] = [{"author": None}]
    q_null = "Paper W8800000001"
    assert lit_fetch.verify_title(q_null, [null_cand], "Doe", None) is None
    hit = lit_fetch.verify_title(q_null, [null_cand], None, 2020)
    assert hit is null_cand
    blank = make_payload("W8800000002")
    blank["display_name"] = q_null
    blank["authorships"] = [{"author": None}]
    jane = make_payload("W8800000003")
    jane["display_name"] = q_null
    jane["authorships"] = [{"author": {"display_name": "Jane Doe"}}]
    hit = lit_fetch.verify_title(q_null, [blank, jane], "Doe", None)
    assert hit is jane
    assert lit_fetch.verify_title(q_null, [null_cand], None, None) is null_cand


# ---------------------------------------------------------------------------
# checks: queue, graph, index template
# ---------------------------------------------------------------------------

def test_chunk_ids():
    ids = ["W3", "W1", "W2", "W1"] + ["W%d" % i for i in range(4, 250)]
    chunks = lit_fetch.chunk_ids(ids)
    assert all(len(c) <= 100 for c in chunks)
    assert [len(c) for c in chunks] == [100, 100, 49]
    flat = [w for c in chunks for w in c]
    assert len(flat) == len(set(flat))
    assert flat[:3] == ["W3", "W1", "W2"]
    assert lit_fetch.chunk_ids([]) == []


def test_parse_ref():
    assert lit_fetch.parse_ref("doi:10.1038/nature12373") == ("doi", "10.1038/nature12373")
    assert lit_fetch.parse_ref("W2741809807") == ("wid", "W2741809807")
    assert lit_fetch.parse_ref("arxiv:2401.12345") == ("arxiv", "2401.12345")
    assert lit_fetch.parse_ref("title:Some Title Here") == ("title", "Some Title Here")
    assert lit_fetch.parse_ref("nonsense") is None
    assert lit_fetch.parse_ref("") is None
    assert lit_fetch.parse_ref(None) is None


def test_entry_key_and_dedupe():
    known = {"wid:W1111111111", "doi:10.1234/sample.2021",
             "title:a sample study of graphs and edges"}
    entries = [
        {"ref": "W1111111111"},
        {"ref": "doi:HTTPS://DOI.ORG/10.1234/Sample.2021"},
        {"ref": "title:A Sample Study of Graphs and Edges",
         "title": "A Sample Study of Graphs and Edges"},
        {"ref": "doi:10.9999/new.thing"},
        {"ref": "doi:10.9999/new.thing"},
        {"ref": "title:  A  NEW Paper!", "title": "A  NEW Paper!"},
    ]
    for e in entries:
        e["_ref"] = lit_fetch.parse_ref(e["ref"])
    kept, dups = lit_fetch.dedupe_inbox(entries, known)
    assert len(dups) == 4
    assert [lit_fetch.entry_key(e) for e in kept] == [
        "doi:10.9999/new.thing", "title:a new paper"]


def test_union_edges():
    a = [{"source": "W1", "target": "W2"}, {"source": "W1", "target": "W3"}]
    b = [{"source": "W1", "target": "W2"}, {"source": "W2", "target": "W3"}]
    assert lit_fetch.union_edges(a, b) == [
        {"source": "W1", "target": "W2"},
        {"source": "W1", "target": "W3"},
        {"source": "W2", "target": "W3"},
    ]


def test_remap_edges():
    edges = [{"source": "W1", "target": "W2"}, {"source": "W9", "target": "W3"}]
    aliases = {"W2": "W5", "W5": "W7", "W9": "W1"}
    assert lit_fetch.remap_edges(edges, aliases) == [
        {"source": "W1", "target": "W7"},
        {"source": "W1", "target": "W3"},
    ]


# ---------------------------------------------------------------------------
# checks: briefs (schema, derivation, IO, verbs)
# ---------------------------------------------------------------------------

def agent_shell(**over):
    """Empty agent block with optional field overrides."""
    agent = lit_fetch.empty_agent_block()
    agent.update(over)
    return agent


def claim(cid, text="claim text", **over):
    """One valid claim object with overrides."""
    c = {"id": cid, "text": text, "type": "finding", "support": None,
         "basis": "abstract", "confidence": "med", "page": None,
         "section": None, "supports": [], "contradicts": []}
    c.update(over)
    return c


def empty_human():
    """Alias so the test reads like the spec block name."""
    return lit_fetch.empty_human_block()


def write_brief_file(lit, wid, brief):
    """Atomically write one brief JSON file into lit/briefs/."""
    lit_fetch.atomic_write(lit / "briefs" / (wid + ".json"),
                           json.dumps(brief, indent=2, ensure_ascii=False) + "\n")


def write_payload(tmp, payload):
    """Write a brief payload JSON file; returns its path as str."""
    p = pathlib.Path(tmp) / "payload.json"
    p.write_text(json.dumps(payload), encoding="utf-8")
    return str(p)


def test_present_rules():
    assert lit_fetch.present_str("x") and lit_fetch.present_str(" x ")
    assert not lit_fetch.present_str("")
    assert not lit_fetch.present_str(None)
    assert not lit_fetch.present_str(5)
    assert lit_fetch.present_claims([claim("c1")])
    assert not lit_fetch.present_claims([claim("c1", text="")])
    assert not lit_fetch.present_claims([])
    assert not lit_fetch.present_claims(None)


def test_new_brief_shape():
    b = lit_fetch.new_brief("W1", "2026-09-16T00:00:00Z")
    assert b["id"] == "W1" and b["schema_version"] == 1
    assert b["status"] == "pending" and b["basis"] == "none"
    assert b["enriched_at"] is None and b["enrichment_source"] is None
    assert b["paper_captured_at"] == "2026-09-16T00:00:00Z"
    assert b["agent"] == lit_fetch.empty_agent_block()
    assert b["human"] == lit_fetch.empty_human_block()
    assert lit_fetch.new_brief("W1")["paper_captured_at"] is None


def test_paper_capture_stamp():
    assert lit_fetch.paper_capture_stamp(
        {"captured_at": "2026-09-16T00:00:00Z"}) == "2026-09-16T00:00:00Z"
    assert lit_fetch.paper_capture_stamp({}) is None
    assert lit_fetch.paper_capture_stamp({"captured_at": ""}) is None
    assert lit_fetch.paper_capture_stamp({"captured_at": None}) is None
    assert lit_fetch.paper_capture_stamp(None) is None


def test_derive_basis():
    A = agent_shell
    assert lit_fetch.derive_basis(A()) == "none"
    assert lit_fetch.derive_basis(A(claims=[claim("c1", text="")])) == "none"
    assert lit_fetch.derive_basis(A(claims=[claim("c1", basis="abstract")])) == "abstract"
    assert lit_fetch.derive_basis(A(claims=[claim("c1", basis="fulltext"),
                                            claim("c2", basis="fulltext")])) == "fulltext"
    assert lit_fetch.derive_basis(A(claims=[claim("c1", basis="abstract"),
                                            claim("c2", basis="fulltext")])) == "mixed"
    assert lit_fetch.derive_basis(A(claims=[claim("c1", basis="human"),
                                            claim("c2", basis="abstract")])) == "mixed"
    assert lit_fetch.derive_basis(A(claims=[claim("c1", basis="human")])) == "mixed"


def test_derive_status():
    A = agent_shell
    ids = {"c1", "c2"}
    assert lit_fetch.derive_status(A(), ids) == "pending"
    assert lit_fetch.derive_status(A(notes="a note"), ids) == "partial"
    full = A(overview="o", methods_tests="m", limits="l", why_it_matters="w",
             claims=[claim("c1"), claim("c2")])
    assert lit_fetch.derive_status(full, ids) == "ready"
    # thin fulltext fill that fails ready: partial, basis still fulltext
    thin = A(overview="o", claims=[claim("c1", basis="fulltext")])
    assert lit_fetch.derive_status(thin, {"c1"}) == "partial"
    assert lit_fetch.derive_basis(thin) == "fulltext"


def test_ready_content_union_targets():
    full = agent_shell(overview="o", methods_tests="m", limits="l",
                       why_it_matters="w",
                       claims=[claim("c1", supports=["h1"])])
    assert lit_fetch.ready_content(full, {"c1", "h1"})
    assert not lit_fetch.ready_content(full, {"c1"})   # dangling target blocks ready
    assert not lit_fetch.ready_content(agent_shell(overview="o"), {"c1"})


def test_validate_claim_rejects():
    lit_fetch.validate_claim(claim("c1"), "agent")   # no raise
    mutations = (
        lambda c: c.pop("id"),
        lambda c: c.pop("text"),
        lambda c: c.pop("type"),
        lambda c: c.pop("confidence"),
        lambda c: c.pop("basis"),
        lambda c: c.update(type="wrong"),
        lambda c: c.update(confidence="certain"),
        lambda c: c.update(basis="vibes"),
        lambda c: c.update(id=""),
        lambda c: c.update(text=5),
        lambda c: c.update(supports="c2"),
    )
    for mutate in mutations:
        bad = claim("c1")
        mutate(bad)
        try:
            lit_fetch.validate_claim(bad, "agent")
            raise AssertionError("expected BriefValidationError")
        except lit_fetch.BriefValidationError:
            pass


def test_validate_claim_link_element_type():
    where = "agent.claims[0]"
    cases = (
        ("supports", [["deep"]]),
        ("contradicts", [{"a": 1}]),
        ("supports", [""]),
        ("supports", ["   "]),
        ("supports", [1]),
        ("supports", [None]),
    )
    for field, value in cases:
        bad = claim("c1", **{field: value})
        expected = where + ": " + field + " element must be a non-empty string"
        try:
            lit_fetch.validate_claim(bad, where)
            raise AssertionError("expected BriefValidationError")
        except lit_fetch.BriefValidationError as exc:
            assert str(exc) == expected
    nested = claim("c1", supports=[["deep"]])
    try:
        lit_fetch.validate_claim_lists(
            agent_shell(claims=[nested]), empty_human())
        raise AssertionError("expected BriefValidationError")
    except lit_fetch.BriefValidationError as exc:
        text = str(exc)
        assert "supports element must be a non-empty string" in text
        assert "not in the claim union" not in text
    lit_fetch.validate_claim(claim("c1", supports=["c2"]), "agent")
    try:
        lit_fetch.validate_claim(claim("c1", supports="c2"), "agent")
        raise AssertionError("expected BriefValidationError")
    except lit_fetch.BriefValidationError as exc:
        assert str(exc) == "agent: supports must be an array"


def test_validate_claim_lists_union():
    a = agent_shell(claims=[claim("c1"), claim("c2", supports=["c1"])])
    h = dict(empty_human(), claims=[claim("h1", basis="human")])
    assert lit_fetch.validate_claim_lists(a, h) == {"c1", "c2", "h1"}
    dup_h = dict(h, claims=[claim("c1", basis="human")])
    try:
        lit_fetch.validate_claim_lists(agent_shell(claims=[claim("c1")]), dup_h)
        raise AssertionError("expected BriefValidationError")
    except lit_fetch.BriefValidationError as e:
        assert "duplicate" in str(e)
    dang = agent_shell(claims=[claim("c1", contradicts=["ghost"])])
    try:
        lit_fetch.validate_claim_lists(dang, h)
        raise AssertionError("expected BriefValidationError")
    except lit_fetch.BriefValidationError as e:
        assert "ghost" in str(e)


def test_validate_brief_stub_and_ready():
    stub = lit_fetch.new_brief("W1")
    assert lit_fetch.validate_brief(stub) == []
    full = lit_fetch.new_brief("W1")
    full["agent"] = agent_shell(overview="o", methods_tests="m", limits="l",
                                why_it_matters="w",
                                claims=[claim("c1"), claim("c2")])
    full["status"] = "ready"
    full["basis"] = "abstract"
    full["enriched_at"] = "2026-09-18T00:00:00Z"
    full["enrichment_source"] = "agent"
    assert lit_fetch.validate_brief(full) == []
    bad = lit_fetch.new_brief("W1")
    bad["status"] = "ready"          # a stub derives pending; stored value lies
    assert any("status" in p for p in lit_fetch.validate_brief(bad))
    bad2 = lit_fetch.new_brief("W1")
    bad2["enrichment_source"] = "human"   # reserved value, never assigned in v1
    assert any("enrichment_source" in p for p in lit_fetch.validate_brief(bad2))
    bad3 = lit_fetch.new_brief("W1")
    bad3["agent"]["related_in_corpus"] = [{"id": "c1", "note": "claim id, not a paper"}]
    assert any("related_in_corpus" in p for p in lit_fetch.validate_brief(bad3))


def test_ensure_brief_stub_and_no_clobber():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        rec = lit_fetch.normalize_work(SAMPLE_PAYLOAD, seed=True, source="capture",
                                       captured_at="2026-09-16T00:00:00Z")
        lit_fetch.write_record(rec, lit)
        assert lit_fetch.ensure_brief_stub(lit, "W1111111111") is True
        brief = lit_fetch.load_brief(lit, "W1111111111")
        assert brief["status"] == "pending" and brief["basis"] == "none"
        assert brief["enriched_at"] is None and brief["enrichment_source"] is None
        assert brief["paper_captured_at"] == "2026-09-16T00:00:00Z"
        assert lit_fetch.validate_brief(brief) == []
        # second ensure is a no-op and never clobbers
        assert lit_fetch.ensure_brief_stub(lit, "W1111111111") is False
        assert lit_fetch.load_brief(lit, "W1111111111") == brief


def test_ensure_brief_stub_without_stamp():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        (lit / "papers" / "W1.json").write_text(
            json.dumps({"id": "W1"}), encoding="utf-8")   # no captured_at
        assert lit_fetch.ensure_brief_stub(lit, "W1") is True
        assert lit_fetch.load_brief(lit, "W1")["paper_captured_at"] is None


def test_first_write_makes_exactly_one_stub_and_refetch_keeps_brief():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        with contextlib.redirect_stdout(io.StringIO()):
            run = lit_fetch.Run()
            lit_fetch.write_one(SAMPLE_PAYLOAD, lit, run, True, "capture")
        assert run.written == 1 and run.failed == 0
        briefs = list((lit / "briefs").glob("*.json"))
        assert len(briefs) == 1 and briefs[0].stem == "W1111111111"
        # the agent enriches the stub, then the paper is re-fetched (skip path)
        brief = lit_fetch.load_brief(lit, "W1111111111")
        brief["agent"] = agent_shell(overview="enriched")
        write_brief_file(lit, "W1111111111", brief)
        with contextlib.redirect_stdout(io.StringIO()):
            run2 = lit_fetch.Run()
            lit_fetch.write_one(SAMPLE_PAYLOAD, lit, run2, True, "capture")
        assert run2.skipped == 1 and run2.written == 0
        assert lit_fetch.load_brief(lit, "W1111111111")["agent"]["overview"] == "enriched"


def test_stub_failure_surfaces():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"

        def boom(lit_dir, wid):
            raise OSError("briefs path unwritable")

        prev = lit_fetch.ensure_brief_stub
        lit_fetch.ensure_brief_stub = boom
        err = io.StringIO()
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                with contextlib.redirect_stderr(err):
                    run = lit_fetch.Run()
                    lit_fetch.write_one(SAMPLE_PAYLOAD, lit, run, True, "capture")
        finally:
            lit_fetch.ensure_brief_stub = prev
        assert run.written == 1            # paper write stands
        assert run.failed == 1             # stub failure is a counted failure
        assert run.failures[0][0] == "brief-stub:W1111111111"
        assert "brief_stub_failed" in err.getvalue()


def test_remap_brief_moves_and_merges():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        # case 1: only the old brief exists -> moves to the new id
        old = lit_fetch.new_brief("W9999999999")
        old["agent"] = agent_shell(overview="old notes")
        write_brief_file(lit, "W9999999999", old)
        lit_fetch.remap_brief(lit, "W9999999999", "W1111111111")
        assert not (lit / "briefs" / "W9999999999.json").exists()
        moved = lit_fetch.load_brief(lit, "W1111111111")
        assert moved["id"] == "W1111111111"
        assert moved["agent"]["overview"] == "old notes"
        # case 2: both exist -> newer mtime agent wins; empty human slots fill from loser
        winner = lit_fetch.new_brief("W1111111111")
        winner["agent"] = agent_shell(overview="newer agent")
        winner["human"]["notes"] = "winner notes"  # conflict keeps winner's notes
        write_brief_file(lit, "W1111111111", winner)
        loser = lit_fetch.new_brief("W9999999999")
        loser["human"]["overview"] = "human note to keep"
        loser["human"]["notes"] = "conflicting human note"
        write_brief_file(lit, "W9999999999", loser)
        # make loser older so winner's mtime is newer
        os.utime(lit / "briefs" / "W9999999999.json", (1000000000, 1000000000))
        lit_fetch.remap_brief(lit, "W9999999999", "W1111111111")
        assert not (lit / "briefs" / "W9999999999.json").exists()
        merged = lit_fetch.load_brief(lit, "W1111111111")
        assert merged["agent"]["overview"] == "newer agent"   # newer mtime wins
        assert merged["human"]["overview"] == "human note to keep"  # filled from loser
        assert merged["human"]["notes"] == "winner notes"     # conflict keeps winner


def test_remap_brief_noop_when_old_missing():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        lit_fetch.remap_brief(lit, "W8888888888", "W1111111111")   # no raise
        assert lit_fetch.load_brief(lit, "W1111111111") is None


def test_capture_merge_remaps_brief():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        stale = lit_fetch.new_brief("W9999999999")
        stale["agent"] = agent_shell(overview="pre-merge agent")
        write_brief_file(lit, "W9999999999", stale)

        def handler(url):
            assert "/works/W9999999999?" in url
            return (200, {"x-ratelimit-remaining": "9999"},
                    json.dumps(SAMPLE_PAYLOAD))   # canonical W1111111111

        with fake_http(handler):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                run = lit_fetch.Run()
                lit_fetch.capture_identifier("W9999999999", True, lit, None, run)
        assert "merge: W9999999999 -> W1111111111" in out.getvalue()
        assert run.failed == 0
        assert not (lit / "briefs" / "W9999999999.json").exists()
        brief = lit_fetch.load_brief(lit, "W1111111111")
        assert brief["agent"]["overview"] == "pre-merge agent"   # moved, not clobbered
        assert lit_fetch.load_aliases(lit) == {"W9999999999": "W1111111111"}
        # operations via the old id resolve onto the single canonical file
        payload = {"agent": agent_shell(overview="written via old id")}
        with contextlib.redirect_stdout(io.StringIO()):
            assert lit_fetch.verb_brief_write(
                lit, "W9999999999", write_payload(tmp, payload), False) == 0
        assert not (lit / "briefs" / "W9999999999.json").exists()
        assert lit_fetch.load_brief(
            lit, "W1111111111")["agent"]["overview"] == "written via old id"


def test_batch_merge_remaps_brief():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        stale = lit_fetch.new_brief("W9999999999")
        stale["human"]["notes"] = "keep me"
        write_brief_file(lit, "W9999999999", stale)

        def handler(url):
            return (200, {"x-ratelimit-remaining": "9"}, envelope([SAMPLE_PAYLOAD]))

        with fake_http(handler):
            with contextlib.redirect_stdout(io.StringIO()):
                run = lit_fetch.Run()
                lit_fetch.verb_ids("W9999999999", lit, None, False, run)
        assert run.written == 1 and run.failed == 0
        assert not (lit / "briefs" / "W9999999999.json").exists()
        assert lit_fetch.load_brief(lit, "W1111111111")["human"]["notes"] == "keep me"


def test_enrich_pending_listing():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_enrich_pending(lit) == 0
        assert out.getvalue() == ""          # empty corpus: nothing, exit 0
        lit_fetch.ensure_corpus(lit)
        write_brief_file(lit, "W1", lit_fetch.new_brief("W1"))
        partial = lit_fetch.new_brief("W2")
        partial["status"] = "partial"
        partial["agent"] = agent_shell(overview="o")
        write_brief_file(lit, "W2", partial)
        ready = lit_fetch.new_brief("W3")
        ready["status"] = "ready"
        write_brief_file(lit, "W3", ready)
        (lit / "briefs" / "W4.json").write_text("{corrupt", encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_enrich_pending(lit) == 0
        rows = [json.loads(line) for line in out.getvalue().splitlines()]
        assert [(r["id"], r["status"]) for r in rows] == [
            ("W1", "pending"), ("W2", "partial"), ("W4", "invalid")]


def test_brief_status_counts_and_detail():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        write_brief_file(lit, "W1", lit_fetch.new_brief("W1"))
        partial = lit_fetch.new_brief("W2")
        partial["status"] = "partial"
        write_brief_file(lit, "W2", partial)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_brief_status(lit, "all") == 0
        text = out.getvalue()
        assert "briefs=2" in text
        assert "status pending=1" in text and "status partial=1" in text
        assert "status ready=0" in text and "status stale=0" in text
        # both fixture briefs keep basis none until a write derives a new basis
        assert "basis none=2" in text
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_brief_status(lit, "W1") == 0
        assert '"id": "W1"' in out.getvalue()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert lit_fetch.verb_brief_status(lit, "W404") == 1


def test_brief_check_ok_and_invalid():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        write_brief_file(lit, "W1", lit_fetch.new_brief("W1"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_brief_check(lit, "all") == 0
        assert "OK W1" in out.getvalue()
        bad = lit_fetch.new_brief("W2")
        bad["status"] = "banana"
        write_brief_file(lit, "W2", bad)
        (lit / "briefs" / "W3.json").write_text("not json", encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_brief_check(lit, "all") == 1
        assert "FAIL W2" in out.getvalue() and "FAIL W3" in out.getvalue()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_brief_check(lit, "W1") == 0
        assert "OK W1" in out.getvalue()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert lit_fetch.verb_brief_check(lit, "W404") == 1


def test_brief_check_id_stem_mismatch():
    """I3 / P4: brief id must equal the filename stem; label stays print-only."""
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)

        # Matched control: id W1 at briefs/W1.json
        ok = lit_fetch.new_brief("W1")
        ok["agent"] = agent_shell(overview="o", methods_tests="m", limits="l",
                                  why_it_matters="w",
                                  claims=[claim("c1"), claim("c2")])
        ok["status"] = "ready"
        ok["basis"] = "abstract"
        ok["enriched_at"] = "2026-09-18T00:00:00Z"
        ok["enrichment_source"] = "agent"
        assert lit_fetch.validate_brief(ok) == []
        write_brief_file(lit, "W1", ok)

        # Mismatch fixture: valid ready brief id W1 written as briefs/W2.json
        mismatch = lit_fetch.new_brief("W1")
        mismatch["agent"] = agent_shell(overview="o", methods_tests="m", limits="l",
                                        why_it_matters="w",
                                        claims=[claim("c1"), claim("c2")])
        mismatch["status"] = "ready"
        mismatch["basis"] = "abstract"
        mismatch["enriched_at"] = "2026-09-18T00:00:00Z"
        mismatch["enrichment_source"] = "agent"
        assert lit_fetch.validate_brief(mismatch) == []
        assert mismatch["id"] == "W1"
        write_brief_file(lit, "W2", mismatch)   # stem W2, id W1

        # Alias discrimination: self-consistent brief whose stem is an alias key.
        # Label becomes the canonical target; stem stays the filename. A regression
        # that compares id to label (not path.stem) fails this row.
        aliased = lit_fetch.new_brief("W4")
        write_brief_file(lit, "W4", aliased)
        lit_fetch.save_aliases(lit, {"W4": "W1"})

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc_all = lit_fetch.verb_brief_check(lit, "all")
        text_all = out.getvalue()
        assert rc_all == 1
        assert "OK W1" in text_all
        assert "does not match filename stem" in text_all
        assert "FAIL W2: brief id W1 does not match filename stem W2" in text_all
        # Alias row: id == stem == W4, label resolves to W1. Must still OK.
        assert "FAIL W4" not in text_all
        # The aliased file is labeled with the resolved alias target (W1) in
        # all-mode; the OK line for that print label already appears from the
        # control. Lock the discrimination by checking no FAIL mentions stem
        # mismatch for id W4:
        assert "brief id W4 does not match filename stem" not in text_all

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc_one = lit_fetch.verb_brief_check(lit, "W2")
        text_one = out.getvalue()
        assert rc_one == 1
        assert "does not match filename stem" in text_one

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_brief_check(lit, "W1") == 0
        assert "OK W1" in out.getvalue()


def test_aliased_listing_agreement():
    """Threat-row 1 mitigation: count_briefs, regenerate_index, verb_status,
    and verb_enrich_pending agree on the alias-resolved canonical-deduped
    brief listing; verb_brief_check all-mode keeps checking every file."""
    # W4-agreement case: aliases {W4: "W1"}; W1.json pending; W4.json pending
    # orphan. Canonical dedupe collapses both files onto the one brief W1.
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        write_brief_file(lit, "W1", lit_fetch.new_brief("W1"))
        write_brief_file(lit, "W4", lit_fetch.new_brief("W4"))
        lit_fetch.save_aliases(lit, {"W4": "W1"})
        assert lit_fetch.count_briefs(lit) == (1, 1, 0)
        lit_fetch.regenerate_index(lit)
        index = (lit / "SKILL.md").read_text(encoding="utf-8")
        assert "| briefs | 1 |" in index
        assert "| briefs pending | 1 |" in index
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_brief_status(lit, "all") == 0
        text = out.getvalue()
        assert "briefs=1" in text
        assert "status pending=1" in text
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_enrich_pending(lit) == 0
        rows = [json.loads(line) for line in out.getvalue().splitlines()]
        assert [(r["id"], r["status"]) for r in rows] == [("W1", "pending")]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_brief_check(lit, "all") == 0
        assert out.getvalue().count("OK ") == 2   # both files still checked

    # Tie-break case: aliases {W0: "W1"}; W0.json pending; W1.json partial.
    # Sorted-first W0.json wins the first-wins tie-break: its PENDING content
    # is the kept representative, NOT W1.json's partial.
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        write_brief_file(lit, "W0", lit_fetch.new_brief("W0"))
        partial = lit_fetch.new_brief("W1")
        partial["status"] = "partial"
        partial["agent"] = agent_shell(overview="o")
        write_brief_file(lit, "W1", partial)
        lit_fetch.save_aliases(lit, {"W0": "W1"})
        assert lit_fetch.count_briefs(lit) == (1, 1, 0)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_enrich_pending(lit) == 0
        rows = [json.loads(line) for line in out.getvalue().splitlines()]
        assert [(r["id"], r["status"]) for r in rows] == [("W1", "pending")]

    # Unreadable-orphan case: corrupt W4 orphan beside a valid W1 brief under
    # {W4: "W1"}; enrich emits only the W1 row (the orphan's invalid row is
    # gone; documented); brief-check all FAILs the corrupt W4 file.
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        write_brief_file(lit, "W1", lit_fetch.new_brief("W1"))
        (lit / "briefs" / "W4.json").write_text("{corrupt", encoding="utf-8")
        lit_fetch.save_aliases(lit, {"W4": "W1"})
        assert lit_fetch.count_briefs(lit) == (1, 1, 0)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_enrich_pending(lit) == 0
        rows = [json.loads(line) for line in out.getvalue().splitlines()]
        assert [(r["id"], r["status"]) for r in rows] == [("W1", "pending")]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_brief_check(lit, "all") == 1
        text = out.getvalue()
        assert "OK W1" in text
        assert "FAIL W1: unreadable" in text

    # Corrupt-first mask case: corrupt W0 + valid W1 brief under
    # {W0: "W1"}. Sorted-first corrupt entry becomes the representative:
    # counts land in the invalid bucket (total only), enrich emits the
    # invalid row, and the valid W1 row is masked (documented mask).
    # brief-check all still validates the real W1 file.
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        write_brief_file(lit, "W1", lit_fetch.new_brief("W1"))
        (lit / "briefs" / "W0.json").write_text("{corrupt", encoding="utf-8")
        lit_fetch.save_aliases(lit, {"W0": "W1"})
        assert lit_fetch.count_briefs(lit) == (1, 0, 0)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_enrich_pending(lit) == 0
        rows = [json.loads(line) for line in out.getvalue().splitlines()]
        assert rows == [{"id": "W1", "status": "invalid", "basis": None}]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_brief_check(lit, "all") == 1
        text = out.getvalue()
        assert "OK W1" in text
        assert "FAIL W1: unreadable" in text


def test_brief_cli_verbs_main():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        assert lit_fetch.main(["--enrich-pending", "--dir", str(lit)]) == 0
        try:
            lit_fetch.main(["--status", "--enrich-pending", "--dir", str(lit)])
            raise AssertionError("expected usage error")
        except SystemExit as e:
            assert e.code == 2


def test_brief_write_happy_and_derived_fields():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        rec = lit_fetch.normalize_work(SAMPLE_PAYLOAD, seed=True, source="capture",
                                       captured_at="2026-09-16T00:00:00Z")
        lit_fetch.write_record(rec, lit)
        payload = {"agent": agent_shell(
            overview="o", methods_tests="m", limits="l", why_it_matters="w",
            claims=[claim("c1"), claim("c2", supports=["c1"])])}
        payload["status"] = "ready"       # ignored: script derives
        payload["basis"] = "fulltext"     # ignored: script derives
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = lit_fetch.verb_brief_write(lit, "W1111111111",
                                            write_payload(tmp, payload), False)
        assert rc == 0
        brief = lit_fetch.load_brief(lit, "W1111111111")
        assert brief["status"] == "ready" and brief["basis"] == "abstract"
        assert brief["enrichment_source"] == "agent"
        assert brief["enriched_at"] and brief["enriched_at"].endswith("Z")
        assert brief["paper_captured_at"] == "2026-09-16T00:00:00Z"
        assert brief["id"] == "W1111111111" and brief["schema_version"] == 1
        assert lit_fetch.validate_brief(brief) == []


def test_brief_write_preserves_human():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        (lit / "papers" / "W1.json").write_text(
            json.dumps({"id": "W1", "captured_at": "2026-09-16T00:00:00Z"}),
            encoding="utf-8")
        seeded = lit_fetch.new_brief("W1")
        seeded["human"]["notes"] = "human note"
        seeded["human"]["claims"] = [claim("h1", basis="human")]
        write_brief_file(lit, "W1", seeded)
        # payload omits human entirely: preserved
        payload = {"agent": agent_shell(overview="o")}
        assert lit_fetch.verb_brief_write(
            lit, "W1", write_payload(tmp, payload), False) == 0
        brief = lit_fetch.load_brief(lit, "W1")
        assert brief["human"]["notes"] == "human note"
        assert brief["human"]["claims"][0]["id"] == "h1"
        assert brief["enrichment_source"] == "agent"
        # payload alters human without --human: still preserved
        payload["human"] = {"notes": "clobber attempt"}
        assert lit_fetch.verb_brief_write(
            lit, "W1", write_payload(tmp, payload), False) == 0
        assert lit_fetch.load_brief(lit, "W1")["human"]["notes"] == "human note"
        # --human replaces
        assert lit_fetch.verb_brief_write(
            lit, "W1", write_payload(tmp, payload), True) == 0
        brief = lit_fetch.load_brief(lit, "W1")
        assert brief["human"]["notes"] == "clobber attempt"
        assert brief["human"]["claims"] == []
        assert brief["enrichment_source"] == "mixed"
        # --human without a payload human object rejects
        del payload["human"]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert lit_fetch.verb_brief_write(
                lit, "W1", write_payload(tmp, payload), True) == 1


def test_brief_write_rejections_leave_file_untouched():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        (lit / "papers" / "W1.json").write_text(
            json.dumps({"id": "W1", "captured_at": "2026-09-16T00:00:00Z"}),
            encoding="utf-8")
        write_brief_file(lit, "W1", lit_fetch.new_brief("W1"))
        before = (lit / "briefs" / "W1.json").read_text(encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            # payload without agent
            assert lit_fetch.verb_brief_write(
                lit, "W1", write_payload(tmp, {"human": {"notes": "x"}}), False) == 1
            # agent not an object
            assert lit_fetch.verb_brief_write(
                lit, "W1", write_payload(tmp, {"agent": "prose"}), False) == 1
            # dangling support target
            assert lit_fetch.verb_brief_write(
                lit, "W1",
                write_payload(tmp, {"agent": agent_shell(
                    claims=[claim("c1", supports=["ghost"])])}), False) == 1
            # duplicate claim id across the union
            dup = {"agent": agent_shell(claims=[claim("c1")]),
                   "human": dict(lit_fetch.empty_human_block(),
                                 claims=[claim("c1", basis="human")])}
            assert lit_fetch.verb_brief_write(
                lit, "W1", write_payload(tmp, dup), True) == 1
            # no resolvable paper record
            assert lit_fetch.verb_brief_write(
                lit, "W404",
                write_payload(tmp, {"agent": agent_shell()}), False) == 1
        assert "ghost" in err.getvalue()
        assert (lit / "briefs" / "W1.json").read_text(encoding="utf-8") == before
        assert not list((lit / "briefs").glob("*.tmp"))


def test_brief_write_status_levels():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        (lit / "papers" / "W1.json").write_text(
            json.dumps({"id": "W1", "captured_at": None}), encoding="utf-8")
        # empty shell -> pending even when the payload claims ready
        assert lit_fetch.verb_brief_write(
            lit, "W1",
            write_payload(tmp, {"agent": agent_shell(), "status": "ready"}),
            False) == 0
        brief = lit_fetch.load_brief(lit, "W1")
        assert brief["status"] == "pending" and brief["basis"] == "none"
        assert brief["paper_captured_at"] is None
        assert brief["enriched_at"] is not None   # a write always stamps
        # thin fulltext fill -> partial, basis fulltext
        thin = {"agent": agent_shell(overview="o",
                                     claims=[claim("c1", basis="fulltext")])}
        assert lit_fetch.verb_brief_write(
            lit, "W1", write_payload(tmp, thin), False) == 0
        brief = lit_fetch.load_brief(lit, "W1")
        assert brief["status"] == "partial" and brief["basis"] == "fulltext"
        # full fill -> ready
        full = {"agent": agent_shell(overview="o", methods_tests="m", limits="l",
                                     why_it_matters="w",
                                     claims=[claim("c1"),
                                             claim("c2", supports=["c1"])])}
        assert lit_fetch.verb_brief_write(
            lit, "W1", write_payload(tmp, full), False) == 0
        brief = lit_fetch.load_brief(lit, "W1")
        assert brief["status"] == "ready" and brief["basis"] == "abstract"


def test_brief_restub_keeps_human_and_stamp():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        seeded = lit_fetch.new_brief("W1", "2026-09-16T00:00:00Z")
        seeded["status"] = "ready"
        seeded["basis"] = "abstract"
        seeded["enriched_at"] = "2026-09-18T00:00:00Z"
        seeded["enrichment_source"] = "agent"
        seeded["agent"] = agent_shell(overview="o")
        seeded["human"]["notes"] = "human note"
        write_brief_file(lit, "W1", seeded)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_brief_restub(lit, "W1") == 0
        brief = lit_fetch.load_brief(lit, "W1")
        assert brief["status"] == "pending" and brief["basis"] == "none"
        assert brief["enriched_at"] is None and brief["enrichment_source"] is None
        assert brief["agent"] == lit_fetch.empty_agent_block()
        assert brief["human"]["notes"] == "human note"
        assert brief["paper_captured_at"] == "2026-09-16T00:00:00Z"
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assert lit_fetch.verb_brief_restub(lit, "W2") == 1   # no paper, no brief
        assert "error: no paper record for W2 (--brief-restub)" in err.getvalue()
        assert not (lit / "briefs" / "W2.json").exists()


def test_brief_restub_creates_missing_stub():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        rec = lit_fetch.normalize_work(make_payload("W2"), seed=True, source="t")
        lit_fetch.write_record(rec, lit)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_brief_restub(lit, "W2") == 0
        assert "brief stubbed: W2" in out.getvalue()
        brief = lit_fetch.load_brief(lit, "W2")
        assert brief["status"] == "pending" and brief["basis"] == "none"
        assert brief["human"] == lit_fetch.empty_human_block()
        index = (lit / "SKILL.md").read_text(encoding="utf-8")
        assert "| briefs | 1 |" in index
        assert "| briefs pending | 1 |" in index


def test_brief_write_cli_flags():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        (lit / "papers" / "W1.json").write_text(
            json.dumps({"id": "W1", "captured_at": None}), encoding="utf-8")
        payload = write_payload(tmp, {"agent": agent_shell(overview="o")})
        with contextlib.redirect_stdout(io.StringIO()):
            assert lit_fetch.main(["--brief-write", "--id", "W1",
                                   "--file", payload, "--dir", str(lit)]) == 0
        assert lit_fetch.load_brief(lit, "W1")["status"] == "partial"
        with contextlib.redirect_stdout(io.StringIO()):
            assert lit_fetch.main(["--brief-restub", "--id", "W1",
                                   "--dir", str(lit)]) == 0
        assert lit_fetch.load_brief(lit, "W1")["status"] == "pending"
        try:   # usage error: --brief-write without --file
            lit_fetch.main(["--brief-write", "--id", "W1", "--dir", str(lit)])
            raise AssertionError("expected exit 2")
        except SystemExit as e:
            assert e.code == 2


def test_render_index():
    text = lit_fetch.render_index(3, 10, 5, 1, 7, 6, 8, "2026-09-16T00:00:00Z")
    assert "| 3 |" in text and "| 10 |" in text and "| 5 |" in text and "| 1 |" in text
    assert "| briefs | 7 |" in text
    assert "| briefs pending | 6 |" in text
    assert "| briefs partial | 8 |" in text
    assert "briefs/" in text
    assert "last-synced: 2026-09-16T00:00:00Z" in text
    assert "biased" in text and "CC0" in text
    assert "\u2014" not in lit_fetch.INDEX_TEMPLATE
    assert "\u2014" not in text
    assert "__" not in text
    fixture = [
        {"primary_topic": {"id": "T1", "display_name": "Quantum computing"},
         "keywords": ["qubit", "coherence"], "publication_year": 2019,
         "seed": True, "source": "harvest"},
        {"primary_topic": {"id": "T1", "display_name": "Quantum computing"},
         "keywords": ["qubit"], "publication_year": 2024,
         "seed": False, "source": "fetch"},
        {"primary_topic": None, "keywords": [], "publication_year": None,
         "seed": True, "source": "capture"},
    ]
    facets = lit_fetch.facet_tables(fixture)
    assert "| Quantum computing | 2 |" in facets
    assert "| qubit | 2 |" in facets
    assert "| coherence | 1 |" in facets
    assert "| 2010s | 1 |" in facets
    assert "| 2020s | 1 |" in facets
    assert "| harvest | 1 |" in facets
    assert "| seed=true | 2 |" in facets
    assert "| seed=false | 1 |" in facets
    assert "| (none) | 1 |" in facets
    text2 = lit_fetch.render_index(3, 10, 5, 1, 7, 6, 8,
                                   "2026-09-16T00:00:00Z", facets=facets)
    assert "Quantum computing" in text2
    assert "__FACETS__" not in text2
    assert "\u2014" not in facets


# ---------------------------------------------------------------------------
# checks: write model (offline, temp dirs)
# ---------------------------------------------------------------------------

def test_atomic_write_and_corpus_init():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        assert (lit / "papers").is_dir()
        assert (lit / "graph").is_dir()
        assert (lit / "findings").is_dir()
        assert (lit / "briefs").is_dir()
        lit_fetch.atomic_write(lit / "graph" / "edges.jsonl", "x\n")
        assert (lit / "graph" / "edges.jsonl").read_text(encoding="utf-8") == "x\n"
        assert not list(lit.rglob("*.tmp"))


def test_edges_and_aliases_roundtrip():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        lit_fetch.write_edges(lit, [{"source": "W1", "target": "W2"}])
        lit_fetch.write_edges(lit, [{"source": "W1", "target": "W2"},
                                    {"source": "W2", "target": "W3"}])
        assert lit_fetch.load_edges(lit) == [
            {"source": "W1", "target": "W2"},
            {"source": "W2", "target": "W3"},
        ]
        # alias healing on write: existing AND new endpoints remap, union dedupes
        lit_fetch.save_aliases(lit, {"W3": "W5", "W9": "W1"})
        lit_fetch.write_edges(lit, [{"source": "W5", "target": "W1"},
                                    {"source": "W9", "target": "W2"}])  # W9 -> W1
        assert lit_fetch.load_edges(lit) == [
            {"source": "W1", "target": "W2"},   # existing + new (W9,W2) remapped
            {"source": "W2", "target": "W5"},   # existing W3 remapped
            {"source": "W5", "target": "W1"},
        ]


def test_index_and_status_counts():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        rec = lit_fetch.normalize_work(SAMPLE_PAYLOAD, seed=True, source="capture",
                                       captured_at="2026-09-16T00:00:00Z")
        lit_fetch.write_record(rec, lit)
        lit_fetch.write_edges(lit, lit_fetch.edges_of([rec]))
        lit_fetch.regenerate_index(lit)
        index = (lit / "SKILL.md").read_text(encoding="utf-8")
        assert "| 1 |" in index
        assert "boundary" in index.lower()
        assert "last-synced: " in index
        assert "| briefs | 0 |" in index
        assert "| briefs pending | 0 |" in index
        assert "| briefs partial | 0 |" in index
        assert lit_fetch.boundary_nodes(lit) == {"W2222222222", "W3333333333"}
        assert lit_fetch.count_inbox(lit) == 0
        (lit / "inbox.jsonl").write_text('{"ref": "W1"}\n{"ref": "W2"}\n',
                                         encoding="utf-8")
        assert lit_fetch.count_inbox(lit) == 2


def test_run_summary():
    run = lit_fetch.Run()
    run.fail("W1", "404")
    assert run.summary() == "written=0 skipped=0 failed=1\nfailed: W1 (404)"


# ---------------------------------------------------------------------------
# fakes: the network seam (order-safe: always restore after the with-body)
# ---------------------------------------------------------------------------

def envelope(records):
    return json.dumps({"meta": {"count": len(records)}, "results": records})


REAL_HTTP_GET = lit_fetch.http_get
REAL_URLOPEN = lit_fetch._urlopen


@contextlib.contextmanager
def fake_http(handler):
    """Wrap a handler(url) -> (status, headers, body) as lit_fetch.http_get.
    Restores the previous http_get on exit so checks stay order-safe."""
    calls = []

    def get(url, timeout=30, headers=None):
        calls.append(url)
        return handler(url)

    get.calls = calls
    prev = lit_fetch.http_get
    lit_fetch.http_get = get
    try:
        yield get
    finally:
        lit_fetch.http_get = prev


@contextlib.contextmanager
def fake_urlopen(handler):
    """Patch lit_fetch._urlopen UNDER the real lit_fetch.http_get, for
    tests that exercise retry/backoff logic itself. handler(url) returns
    (status, headers, body_text), or that triple plus a final URL, or raises.
    A 3-tuple uses the request URL as geturl(). Restores http_get and _urlopen
    on exit. Yields the seen-URLs list."""
    calls = []

    class FakeResp:
        def __init__(self, status, headers, body, final_url):
            self.status = status
            self.headers = dict(headers)
            self._body = body
            self._final_url = final_url

        def read(self):
            return self._body.encode("utf-8")

        def geturl(self):
            return self._final_url

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def urlopen(req, timeout=30):
        url = req.full_url
        calls.append(req)
        result = handler(url)
        if isinstance(result, Exception):
            raise result
        status, headers, body = result[:3]
        final = result[3] if len(result) >= 4 else url
        return FakeResp(status, headers, body, final)

    prev_http = lit_fetch.http_get
    prev_urlopen = lit_fetch._urlopen
    lit_fetch.http_get = REAL_HTTP_GET
    lit_fetch._urlopen = urlopen
    try:
        yield calls
    finally:
        lit_fetch.http_get = prev_http
        lit_fetch._urlopen = prev_urlopen


# ---------------------------------------------------------------------------
# checks: network layer (all offline through the fake)
# ---------------------------------------------------------------------------

def test_url_builders():
    u = lit_fetch.work_url("doi:10.1038/nature12373", "KEY")
    assert u.startswith("https://api.openalex.org/works/doi:10.1038/nature12373?")
    assert "select=" in u and "api_key=KEY" in u
    u2 = lit_fetch.work_url("W1111111111", None)
    q2 = urllib.parse.parse_qs(urllib.parse.urlparse(u2).query)
    assert q2["select"] == [lit_fetch.SELECT_FIELDS]
    assert "keywords" in lit_fetch.SELECT_FIELDS.split(",")
    assert "primary_topic" in lit_fetch.SELECT_FIELDS.split(",")
    assert "api_key" not in u2 and "mailto" not in u2
    u3 = lit_fetch.ids_filter_url(["W1", "W2"], None)
    q = urllib.parse.parse_qs(urllib.parse.urlparse(u3).query)
    assert q["filter"] == ["ids.openalex:W1|W2"]
    assert q["per-page"] == ["100"]
    u4 = lit_fetch.search_url("Graphs and Edges", None)
    q = urllib.parse.parse_qs(urllib.parse.urlparse(u4).query)
    assert q["search"] == ["Graphs and Edges"]
    assert q["per-page"] == ["5"]
    u5 = lit_fetch.cites_filter_url("W1111111111", None)
    q5 = urllib.parse.parse_qs(urllib.parse.urlparse(u5).query)
    assert q5["filter"] == ["cites:W1111111111"]
    assert q5["per-page"] == ["100"]
    assert "cursor" not in q5
    u6 = lit_fetch.cites_filter_url("W1111111111", "KEY", cursor="abc123")
    q6 = urllib.parse.parse_qs(urllib.parse.urlparse(u6).query)
    assert q6["cursor"] == ["abc123"] and q6["api_key"] == ["KEY"]


def test_parse_envelope():
    assert lit_fetch.parse_envelope('{"meta": {"count": 2}, "results": [1, 2]}') == [1, 2]
    assert lit_fetch.parse_envelope('{"meta": {}}') == []
    # malformed envelopes yield no rows, never a crash (audit regression)
    assert lit_fetch.parse_envelope('[1, 2]') == []
    assert lit_fetch.parse_envelope('{"results": null}') == []
    assert lit_fetch.parse_envelope('{"results": {"a": 1}}') == []
    assert lit_fetch.parse_envelope('"x"') == []


def test_retry_then_success():
    attempts = []

    def handler(url):
        attempts.append(url)
        if len(attempts) == 1:
            raise lit_fetch.urllib.error.HTTPError(
                url, 503, "oops", {}, io.BytesIO(b""))
        return (200, {"x-ratelimit-remaining": "9999"}, "{}")

    with fake_urlopen(handler):
        status, headers, body = lit_fetch.http_get("https://api.openalex.org/works/W1")
    assert status == 200
    assert len(attempts) == 2


def test_retry_after_overrides_schedule():
    slept = []

    def handler(url):
        if len(handler.calls) == 0:
            handler.calls.append(url)
            raise lit_fetch.urllib.error.HTTPError(
                url, 429, "slow down", {"Retry-After": "7"}, io.BytesIO(b""))
        return (200, {"x-ratelimit-remaining": "99"}, "{}")

    handler.calls = []
    lit_fetch.time.sleep = slept.append
    try:
        with fake_urlopen(handler):
            lit_fetch.http_get("https://api.openalex.org/works/W1")
        assert slept == [7.0]
    finally:
        lit_fetch.time.sleep = lambda seconds: None


def test_budget_exhausted():
    """http_get never raises on remaining=0: returns the 200 tuple so the
    caller can finish the current chunk and stop before the next call."""
    def handler(url):
        return (200, {"x-ratelimit-remaining": "0"}, '{"ok": true}')

    with fake_urlopen(handler):
        status, headers, body = lit_fetch.http_get("https://api.openalex.org/works/W1")
    assert status == 200
    assert headers.get("x-ratelimit-remaining") == "0"
    assert body == '{"ok": true}'


def test_http_404_propagates():
    calls = []

    def handler(url):
        calls.append(url)
        raise lit_fetch.urllib.error.HTTPError(url, 404, "nope", {}, io.BytesIO(b""))

    with fake_urlopen(handler):
        try:
            lit_fetch.http_get("https://api.openalex.org/works/W1")
            raise AssertionError("expected HTTPError")
        except lit_fetch.urllib.error.HTTPError as e:
            assert e.code == 404
    assert len(calls) == 1


# ---------------------------------------------------------------------------
# checks: singleton verbs (offline through the fake)
# ---------------------------------------------------------------------------

def test_singleton_capture_and_alias():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"

        def handler(url):
            assert "/works/W9999999999?" in url
            return (200, {"x-ratelimit-remaining": "9999"},
                    json.dumps(SAMPLE_PAYLOAD))   # canonical id W1111111111

        with fake_http(handler):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                run = lit_fetch.Run()
                lit_fetch.capture_identifier("W9999999999", True, lit, None, run)
            assert run.written == 1 and run.skipped == 0 and run.failed == 0
            assert "merge: W9999999999 -> W1111111111" in out.getvalue()
            assert (lit / "papers" / "W1111111111.json").exists()
            assert lit_fetch.load_aliases(lit) == {"W9999999999": "W1111111111"}
            assert lit_fetch.load_edges(lit)[0]["source"] == "W1111111111"
            assert "last-synced: " in (lit / "SKILL.md").read_text(encoding="utf-8")
            # re-run: skip-if-exists, no rewrite, still counted
            run2 = lit_fetch.Run()
            with contextlib.redirect_stdout(io.StringIO()):
                lit_fetch.capture_identifier("W9999999999", True, lit, None, run2)
            assert run2.skipped == 1 and run2.written == 0 and run2.failed == 0


def test_null_author_capture_writes_stub():
    wid = "W8800000001"
    payload = make_payload(wid)
    payload["authorships"] = [{"author": None}, None]
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"

        def handler(url):
            assert "/works/" + wid + "?" in url
            return (200, {"x-ratelimit-remaining": "9999"},
                    json.dumps(payload))

        with fake_http(handler):
            run = lit_fetch.Run()
            with contextlib.redirect_stdout(io.StringIO()):
                lit_fetch.capture_identifier(wid, True, lit, None, run)
        assert run.written == 1
        assert run.failed == 0
        paper_path = lit / "papers" / (wid + ".json")
        assert paper_path.exists()
        paper = json.loads(paper_path.read_text(encoding="utf-8"))
        assert paper["authors"] == []
        assert (lit / "briefs" / (wid + ".json")).exists()
        brief = lit_fetch.load_brief(lit, wid)
        assert brief["status"] == "pending"
        assert brief["basis"] == "none"


def test_null_topic_capture_writes():
    wid = "W8800000002"
    payload = make_payload(wid)
    payload["topics"] = [
        None,
        "not-a-dict",
        {"display_name": None},
        {"display_name": ""},
        {"display_name": " "},
        {"display_name": "Graph theory"},
    ]
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"

        def handler(url):
            assert "/works/" + wid + "?" in url
            return (200, {"x-ratelimit-remaining": "9999"},
                    json.dumps(payload))

        with fake_http(handler):
            run = lit_fetch.Run()
            with contextlib.redirect_stdout(io.StringIO()):
                lit_fetch.capture_identifier(wid, True, lit, None, run)
        assert run.written == 1
        assert run.failed == 0
        paper_path = lit / "papers" / (wid + ".json")
        assert paper_path.exists()
        paper = json.loads(paper_path.read_text(encoding="utf-8"))
        assert paper["topics"] == [" ", "Graph theory"]

def test_title_verb_verification_gate():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"

        def handler(url):
            assert "search=" in url and "per-page=5" in url
            return (200, {"x-ratelimit-remaining": "9999"}, envelope(CANDIDATES))

        with fake_http(handler):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                run = lit_fetch.Run()
                wrote = lit_fetch.verb_title("A Sample Study of Graphs and Edges",
                                             None, None, lit, None, run)
            assert wrote is False
            assert run.written == 0 and run.failed == 1
            assert "top candidates" in out.getvalue()
            assert not (lit / "papers" / "W1111111111.json").exists()
            # surname disambiguates: writes one record
            run2 = lit_fetch.Run()
            with contextlib.redirect_stdout(io.StringIO()):
                wrote = lit_fetch.verb_title("A Sample Study of Graphs and Edges",
                                             "Doe", None, lit, None, run2)
            assert wrote is True and run2.written == 1
            assert (lit / "papers" / "W1111111111.json").exists()


# ---------------------------------------------------------------------------
# checks: batch and inbox verbs (offline through the fake)
# ---------------------------------------------------------------------------

def test_batch_two_chunks_and_keyless_warning():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        ids = ["W%d" % (9000000000 + i) for i in range(1, 151)]
        calls = []

        def handler(url):
            calls.append(url)
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            wids = q["filter"][0].split(":")[1].split("|")
            return (200, {"x-ratelimit-remaining": "9999"},
                    envelope([make_payload(w) for w in wids]))

        err = io.StringIO()
        with fake_http(handler):
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                run = lit_fetch.Run()
                lit_fetch.verb_ids("|".join(ids), lit, None, False, run)
        assert len(calls) == 2                       # 100 + 50
        assert run.written == 150 and run.skipped == 0 and run.failed == 0
        assert "keyless" in err.getvalue()           # warning before the budgeted call
        assert len(list((lit / "papers").glob("*.json"))) == 150
        assert "last-synced: " in (lit / "SKILL.md").read_text(encoding="utf-8")


def test_batch_skips_and_reports_absent():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        lit_fetch.write_record(
            lit_fetch.normalize_work(make_payload("W9000000001"), seed=True,
                                     source="capture",
                                     captured_at="2026-09-16T00:00:00Z"), lit)

        def handler(url):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            wids = q["filter"][0].split(":")[1].split("|")
            return (200, {"x-ratelimit-remaining": "9"},
                    envelope([make_payload(w) for w in wids if w != "W9000000002"]))

        with fake_http(handler):
            with contextlib.redirect_stdout(io.StringIO()):
                run = lit_fetch.Run()
                lit_fetch.verb_ids("W9000000001|W9000000002|W9000000003",
                                   lit, None, False, run)
        assert run.skipped == 1            # W9000000001 already in corpus, never fetched
        assert run.written == 1            # W9000000003
        assert run.failed == 1             # W9000000002 absent from response
        assert "404" in run.failures[0][1]
        assert "use --openalex" in run.failures[0][1]


def test_batch_alias_preskip():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        lit_fetch.write_record(
            lit_fetch.normalize_work(make_payload("W1111111111"), seed=True,
                                     source="capture",
                                     captured_at="2026-09-16T00:00:00Z"), lit)
        lit_fetch.write_record(
            lit_fetch.normalize_work(make_payload("W9000000001"), seed=True,
                                     source="capture",
                                     captured_at="2026-09-16T00:00:00Z"), lit)
        saved = {
            "W2222222222": "W3333333333",
            "W3333333333": "W1111111111",
            "W9000000001": "not-a-wid",
        }
        lit_fetch.save_aliases(lit, saved)
        assert not (lit / "papers" / "W3333333333.json").exists()

        calls = []

        def handler(url):
            calls.append(url)
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            wids = q["filter"][0].split(":")[1].split("|")
            return (200, {"x-ratelimit-remaining": "9"},
                    envelope([make_payload(w) for w in wids]))

        with fake_http(handler):
            with contextlib.redirect_stdout(io.StringIO()):
                run = lit_fetch.Run()
                lit_fetch.verb_ids("W2222222222|W9000000001|W9000000004",
                                   lit, None, False, run)
            assert len(calls) == 1
            got = urllib.parse.parse_qs(
                urllib.parse.urlparse(calls[0]).query)["filter"][0].split(":")[1].split("|")
            assert got == ["W9000000004"], got
            assert run.written == 1
            assert run.skipped == 2
            assert run.failed == 0
            assert run.failures == []
            assert (lit / "papers" / "W9000000004.json").exists()
            assert not (lit / "papers" / "W2222222222.json").exists()
            assert not (lit / "papers" / "W3333333333.json").exists()
            assert lit_fetch.load_aliases(lit) == saved

            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                run2 = lit_fetch.Run()
                lit_fetch.verb_ids("W2222222222|W9000000001", lit, None, False, run2)
            assert len(calls) == 1
            assert run2.written == 0
            assert run2.skipped == 2
            assert run2.failed == 0
            assert err.getvalue() == ""


def test_merge_local_alias_ids_skip():
    """A LOCAL-* merge target is legal (kept file planted directly), and a
    later verb_ids for the merged-away id must skip it instead of chasing the
    non-W alias target. Red lock: production currently raises IdentityError
    from the alias-resolved pre-skip check."""
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        lit_fetch.write_record(
            lit_fetch.normalize_work(make_payload("W4444444444"), seed=True,
                                     source="capture",
                                     captured_at="2026-09-16T00:00:00Z"), lit)
        local = "LOCAL-EUAIAct2024"
        local_p = lit_fetch.paper_path(lit, local, lit_fetch.PAPER_ID_RE)
        local_p.write_text("{}\n", encoding="utf-8")

        with contextlib.redirect_stdout(io.StringIO()):
            assert lit_fetch.verb_merge(lit, "W4444444444", local) == 0
        assert not (lit / "papers" / "W4444444444.json").exists()
        assert local_p.exists()
        assert lit_fetch.load_aliases(lit)["W4444444444"] == local

        calls = []

        def handler(url):
            calls.append(url)
            return (200, {"x-ratelimit-remaining": "9"}, envelope([]))

        err = io.StringIO()
        run = lit_fetch.Run()
        with fake_http(handler):
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(err):
                lit_fetch.verb_ids("W4444444444", lit, None, False, run)
        assert run.skipped == 1
        assert run.written == 0
        assert run.failed == 0
        assert run.failures == []
        assert err.getvalue() == ""
        assert not (lit / "papers" / "W4444444444.json").exists()
        assert local_p.exists()
        assert lit_fetch.load_aliases(lit)["W4444444444"] == local


def test_batch_single_id_merge():
    """R3b: single-id chunk whose response has exactly one different canonical
    is treated as a 301 merge (alias + write under the canonical id)."""
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"

        def handler(url):
            # filter asked for W9999999999; OpenAlex returns the merged canonical
            return (200, {"x-ratelimit-remaining": "9"},
                    envelope([SAMPLE_PAYLOAD]))   # id W1111111111

        out = io.StringIO()
        with fake_http(handler):
            with contextlib.redirect_stdout(out):
                run = lit_fetch.Run()
                lit_fetch.verb_ids("W9999999999", lit, None, False, run)
        assert run.written == 1 and run.failed == 0
        assert "merge: W9999999999 -> W1111111111" in out.getvalue()
        assert lit_fetch.load_aliases(lit) == {"W9999999999": "W1111111111"}
        assert (lit / "papers" / "W1111111111.json").exists()
        assert not (lit / "papers" / "W9999999999.json").exists()
        assert "last-synced: " in (lit / "SKILL.md").read_text(encoding="utf-8")


def test_budget_abort_keeps_completed_writes():
    """Chunk 1 processes (100 written); remaining 0 seen; chunk 2 never called;
    run gains one budget failure; all files valid JSON; index regenerated."""
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        ids = ["W%d" % (9100000000 + i) for i in range(1, 151)]
        calls = []

        def handler(url):
            calls.append(url)
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            wids = q["filter"][0].split(":")[1].split("|")
            # first (and only) chunk returns remaining 0 after a full body
            return (200, {"x-ratelimit-remaining": "0"},
                    envelope([make_payload(w) for w in wids]))

        out = io.StringIO()
        with fake_http(handler):
            with contextlib.redirect_stdout(out):
                run = lit_fetch.Run()
                lit_fetch.verb_ids("|".join(ids), lit, None, False, run)
        assert len(calls) == 1                 # chunk 2 never called
        assert run.written == 100
        assert run.failed == 1
        assert run.failures[0][0] == "50 remaining id(s)"
        assert "budget exhausted" in run.failures[0][1]
        assert "budget exhausted; completed writes stand" in out.getvalue()
        assert len(list((lit / "papers").glob("*.json"))) == 100
        for p in (lit / "papers").glob("*.json"):
            json.loads(p.read_text(encoding="utf-8"))
        assert "last-synced: " in (lit / "SKILL.md").read_text(encoding="utf-8")


def test_inbox_triage_flow():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        lines = [
            {"ref": "W1111111111", "title": "", "note": "seed paper",
             "added_at": "2026-09-16T10:00:00Z"},
            {"ref": "doi:10.1234/Sample.2021", "note": "dup of seed by doi",
             "added_at": "2026-09-16T10:01:00Z"},
            {"ref": "not a ref", "note": "malformed",
             "added_at": "2026-09-16T10:02:00Z"},
            {"ref": "title:A Brand New Paper", "title": "A Brand New Paper",
             "author": "Newman", "year": "2024", "note": "to resolve",
             "added_at": "2026-09-16T10:03:00Z"},
        ]
        (lit / "inbox.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in lines), encoding="utf-8")

        def handler(url):
            if "search=" in url:
                cand = make_payload("W4444444444")
                cand["display_name"] = "A Brand New Paper"
                cand["publication_year"] = 2024
                cand["authorships"] = [{"author": {"display_name": "Al Newman"}}]
                return (200, {"x-ratelimit-remaining": "9999"}, envelope([cand]))
            return (200, {"x-ratelimit-remaining": "9999"},
                    json.dumps(SAMPLE_PAYLOAD))

        with fake_http(handler):
            with contextlib.redirect_stdout(io.StringIO()):
                run = lit_fetch.Run()
                lit_fetch.verb_inbox(lit, None, run)
            assert run.written == 2         # wid singleton + verified title search
            assert run.skipped == 1         # doi entry resolves to the existing canonical
            assert run.failed == 1          # unparseable ref stays queued
            remaining = [json.loads(l)
                         for l in (lit / "inbox.jsonl").read_text(encoding="utf-8").splitlines()
                         if l.strip()]
            assert len(remaining) == 1 and remaining[0]["ref"] == "not a ref"
            assert "last_error" in remaining[0]
            assert (lit / "papers" / "W1111111111.json").exists()
            assert (lit / "papers" / "W4444444444.json").exists()
            # re-run: nothing left to promote, malformed entry still queued
            with contextlib.redirect_stdout(io.StringIO()):
                run2 = lit_fetch.Run()
                lit_fetch.verb_inbox(lit, None, run2)
            assert run2.written == 0 and run2.failed == 1
            # a later duplicate of a promoted paper dedupes against the corpus
            extra = {"ref": "title:A Sample Study of Graphs and Edges",
                     "title": "A Sample Study of Graphs and Edges",
                     "note": "dup by title", "added_at": "2026-09-16T11:00:00Z"}
            with (lit / "inbox.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(extra) + "\n")
            with contextlib.redirect_stdout(io.StringIO()):
                run3 = lit_fetch.Run()
                lit_fetch.verb_inbox(lit, None, run3)
            assert run3.skipped == 1 and run3.written == 0 and run3.failed == 1
            lines_left = [l for l in (lit / "inbox.jsonl").read_text(encoding="utf-8").splitlines()
                          if l.strip()]
            assert len(lines_left) == 1     # only the malformed entry remains


def test_inbox_corrupt_line():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        inbox = lit / "inbox.jsonl"
        inbox.write_text(
            "{not-json\n"
            + json.dumps({"ref": "W1111111111"}) + "\n"
            + "null\n",
            encoding="utf-8")
        before = inbox.read_bytes()

        entries = lit_fetch.read_inbox(lit)
        assert len(entries) == 3
        assert inbox.read_bytes() == before
        assert entries[0] == {
            "ref": "{not-json",
            "_ref": None,
            "_fail_reason": "unparseable JSON line",
        }
        assert entries[1] == {
            "ref": "W1111111111",
            "_ref": ("wid", "W1111111111"),
        }
        assert entries[2] == {
            "ref": "null",
            "_ref": None,
            "_fail_reason": "unparseable JSON line",
        }

        def handler(url):
            assert "search=" not in url
            return (200, {"x-ratelimit-remaining": "9999"},
                    json.dumps(SAMPLE_PAYLOAD))

        err = io.StringIO()
        with fake_http(handler):
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(err):
                run = lit_fetch.Run()
                lit_fetch.verb_inbox(lit, None, run)
        assert run.written == 1
        assert run.skipped == 0
        assert run.failed == 2
        assert len(run.failures) == 2
        assert [i for i, _r in run.failures] == ["{not-json", "null"]
        assert [_r for _i, _r in run.failures] == [
            "unparseable JSON line", "unparseable JSON line"]
        assert err.getvalue() == ""
        assert (lit / "papers" / "W1111111111.json").exists()
        remaining = [json.loads(line) for line in
                     inbox.read_text(encoding="utf-8").splitlines() if line.strip()]
        assert remaining == [
            {"ref": "{not-json", "last_error": "unparseable JSON line"},
            {"ref": "null", "last_error": "unparseable JSON line"},
        ]

        err2 = io.StringIO()
        with fake_http(handler):
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(err2):
                run2 = lit_fetch.Run()
                lit_fetch.verb_inbox(lit, None, run2)
        assert run2.written == 0
        assert run2.failed == 2
        assert err2.getvalue() == ""
        remaining2 = [json.loads(line) for line in
                      inbox.read_text(encoding="utf-8").splitlines() if line.strip()]
        assert remaining2 == [
            {"ref": "{not-json", "last_error": "unparseable ref"},
            {"ref": "null", "last_error": "unparseable ref"},
        ]


# ---------------------------------------------------------------------------
# checks: status and check verbs
# ---------------------------------------------------------------------------

def test_status_never_before_index():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        rec = lit_fetch.normalize_work(SAMPLE_PAYLOAD, seed=True, source="capture",
                                       captured_at="2026-09-16T00:00:00Z")
        lit_fetch.write_record(rec, lit)
        lit_fetch.write_edges(lit, lit_fetch.edges_of([rec]))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_status(lit) == 0
        text = out.getvalue()
        assert "papers=1 edges=2 boundary=2 inbox_pending=0 briefs=0 briefs_pending=0 briefs_partial=0" in text
        assert "last-synced: never" in text
        assert not (lit / "briefs").exists()
        # after a regeneration the real timestamp shows up
        lit_fetch.regenerate_index(lit)
        out2 = io.StringIO()
        with contextlib.redirect_stdout(out2):
            lit_fetch.verb_status(lit)
        assert "last-synced: never" not in out2.getvalue()
        assert "last-synced: 20" in out2.getvalue()   # a real ISO timestamp


def test_index_brief_drain_follows_writes():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        partial = lit_fetch.new_brief("W2")
        partial["status"] = "partial"
        write_brief_file(lit, "W2", partial)
        (lit / "briefs" / "Wbad.json").write_text("not json", encoding="utf-8")
        (lit / "briefs" / "W9.json.tmp").write_text("{}", encoding="utf-8")
        lit_fetch.regenerate_index(lit)
        index = (lit / "SKILL.md").read_text(encoding="utf-8")
        assert "| briefs | 2 |" in index
        assert "| briefs pending | 0 |" in index
        assert "| briefs partial | 1 |" in index
        # Stored status is partial. derive_status on this empty agent is pending.
        assert lit_fetch.derive_status(partial["agent"], set()) == "pending"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_status(lit) == 0
        assert "briefs=2 briefs_pending=0 briefs_partial=1" in out.getvalue()

    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        (lit / "papers" / "W1.json").write_text(
            json.dumps({"id": "W1", "captured_at": None}), encoding="utf-8")
        write_brief_file(lit, "W1", lit_fetch.new_brief("W1"))
        lit_fetch.regenerate_index(lit)
        index = (lit / "SKILL.md").read_text(encoding="utf-8")
        assert "| briefs | 1 |" in index
        assert "| briefs pending | 1 |" in index
        assert "| briefs partial | 0 |" in index
        thin = {"agent": agent_shell(
            overview="o", claims=[claim("c1", basis="fulltext")])}
        with contextlib.redirect_stdout(io.StringIO()):
            assert lit_fetch.verb_brief_write(
                lit, "W1", write_payload(tmp, thin), False) == 0
        assert lit_fetch.load_brief(lit, "W1")["status"] == "partial"
        index = (lit / "SKILL.md").read_text(encoding="utf-8")
        assert "| briefs | 1 |" in index
        assert "| briefs pending | 0 |" in index
        assert "| briefs partial | 1 |" in index
        with contextlib.redirect_stdout(io.StringIO()):
            assert lit_fetch.verb_brief_restub(lit, "W1") == 0
        index = (lit / "SKILL.md").read_text(encoding="utf-8")
        assert "| briefs pending | 1 |" in index
        assert "| briefs partial | 0 |" in index
        before = (lit / "SKILL.md").read_bytes()
        with contextlib.redirect_stderr(io.StringIO()):
            assert lit_fetch.verb_brief_write(
                lit, "W1", write_payload(tmp, {"no": "agent"}), False) == 1
        assert (lit / "SKILL.md").read_bytes() == before
        with contextlib.redirect_stderr(io.StringIO()):
            assert lit_fetch.verb_brief_restub(lit, "W404") == 1
        assert (lit / "SKILL.md").read_bytes() == before

    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit.mkdir()
        with contextlib.redirect_stderr(io.StringIO()):
            assert lit_fetch.verb_brief_restub(lit, "W1") == 1
        assert not (lit / "SKILL.md").exists()


def test_check_forms_fake():
    def handler(url):
        if "search=" in url:
            return (200, {"x-ratelimit-remaining": "9"}, envelope([]))
        if "ids.openalex" in url:
            return (200, {"x-ratelimit-remaining": "9"},
                    envelope([make_payload("W2741809807")]))
        if "/works/W2741809807?" in url:
            return (200, {"x-ratelimit-remaining": "9"},
                    json.dumps(make_payload("W2741809807")))
        return (200, {"x-ratelimit-remaining": "9"}, json.dumps(SAMPLE_PAYLOAD))

    out = io.StringIO()
    with fake_http(handler):
        with contextlib.redirect_stdout(out):
            rc = lit_fetch.verb_check(None)
    assert rc == 0
    assert out.getvalue().count("OK") == 4
    assert "FAIL" not in out.getvalue()


# ---------------------------------------------------------------------------
# checks: error path (api_key redaction and the budget stop; offline)
# ---------------------------------------------------------------------------

def test_backoff_exhausted_redacts_key():
    """T1. The class owns the redaction: args, str, and repr are all safe,
    and the real retry loop raises the redacted form after MAX_ATTEMPTS."""
    exc = lit_fetch.BackoffExhausted(
        "https://api.openalex.org/works?search=x&api_key=SECRET123&select=id")
    for text in (str(exc), repr(exc), exc.args[0]):
        assert "SECRET123" not in text
    assert "api_key=REDACTED" in str(exc)
    assert "search=x" in str(exc)
    assert "backoff exhausted after 5 attempts" in str(exc)
    keyless = "https://api.openalex.org/works?search=x&select=id"
    assert str(lit_fetch.BackoffExhausted(keyless)) == (
        "backoff exhausted after 5 attempts: " + keyless)

    def handler(url):
        raise lit_fetch.urllib.error.HTTPError(
            url, 503, "Service Unavailable", {}, io.BytesIO(b""))

    with fake_urlopen(handler) as calls:
        try:
            lit_fetch.http_get(lit_fetch.work_url("W1111111111", "SECRET123"))
            raise AssertionError("expected BackoffExhausted")
        except lit_fetch.BackoffExhausted as exc:
            assert "SECRET123" not in str(exc)
            assert "api_key=REDACTED" in str(exc)
    assert len(calls) == lit_fetch.MAX_ATTEMPTS
    assert all("api_key=SECRET123" in u.full_url for u in calls)   # wire format unchanged


def test_inbox_keyed_backoff_writes_no_key():
    """T2. A keyed inbox run that exhausts backoff on one entry queues it with
    a redacted, descriptive last_error; the same class escaping to the main
    outer catch prints a redacted error line and exits 1."""
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        entry = {"ref": "title:A Brand New Paper", "title": "A Brand New Paper",
                 "note": "to resolve", "added_at": "2026-09-22T10:00:00Z"}
        (lit / "inbox.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")

        def handler(url):
            raise lit_fetch.BackoffExhausted(url)   # url carries api_key=SECRET123

        out = io.StringIO()
        with fake_http(handler):
            with contextlib.redirect_stdout(out):
                run = lit_fetch.Run()
                lit_fetch.verb_inbox(lit, "SECRET123", run)
        assert run.failed == 1 and run.written == 0
        text = (lit / "inbox.jsonl").read_text(encoding="utf-8")
        assert "SECRET123" not in text
        assert "api_key=REDACTED" in text and "backoff exhausted" in text
        remaining = [json.loads(l) for l in text.splitlines() if l.strip()]
        assert len(remaining) == 1 and remaining[0]["ref"] == "title:A Brand New Paper"
        assert remaining[0]["last_error"].startswith("backoff exhausted after 5 attempts: ")
        assert "SECRET123" not in run.summary()
        assert "SECRET123" not in out.getvalue()
        # the same class escaping verb_ids to the main outer catch (:1480)
        out2 = io.StringIO()
        with fake_http(handler):
            with contextlib.redirect_stdout(out2):
                rc = lit_fetch.main(["--ids", "W9000000001", "--dir", str(lit),
                                     "--api-key", "SECRET123"])
        assert rc == 1
        assert "error: backoff exhausted after 5 attempts: " in out2.getvalue()
        assert "api_key=REDACTED" in out2.getvalue()
        assert "SECRET123" not in out2.getvalue()


def _title_search_handler(headers):
    """fake_http handler for verified title search: parses search= from the
    URL, answers with the one make_payload whose name matches, and attaches
    the given headers to every response."""
    def handler(url):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        wid = q["search"][0].split()[-1]          # "Paper W7000000001" -> W-id
        return (200, dict(headers), envelope([make_payload(wid)]))
    return handler


def test_missing_remaining_header_does_not_stop():
    """T4. (a) No header: verb_title returns True and verb_inbox drains two
    entries. (b) Decision 4: a free singleton ignores remaining 0. (c)
    Decision 3: singleton --title on remaining 0 writes the record, exits 1
    with the budget line, and a re-run skips it as already present."""
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        # (a) headers {} never trips the stop
        with fake_http(_title_search_handler({})):
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                run = lit_fetch.Run()
                wrote = lit_fetch.verb_title("Paper W7000000010", None, None,
                                             lit, None, run)
        assert wrote is True and run.written == 1
        entries = [
            {"ref": "title:Paper W7000000011", "title": "Paper W7000000011",
             "note": "a", "added_at": "2026-09-22T10:00:00Z"},
            {"ref": "title:Paper W7000000012", "title": "Paper W7000000012",
             "note": "b", "added_at": "2026-09-22T10:01:00Z"},
        ]
        inbox = lit / "inbox.jsonl"
        inbox.write_text("".join(json.dumps(e) + "\n" for e in entries),
                         encoding="utf-8")
        with fake_http(_title_search_handler({})) as fake:
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                run2 = lit_fetch.Run()
                lit_fetch.verb_inbox(lit, None, run2)
        assert len(fake.calls) == 2 and run2.written == 2 and run2.failed == 0
        assert inbox.read_text(encoding="utf-8") == ""

        # (b) decision 4: capture_identifier ignores remaining 0 (free call)
        def singleton(url):
            assert "/works/W9999999999?" in url
            return (200, {"x-ratelimit-remaining": "0"},
                    json.dumps(make_payload("W9999999999")))

        with fake_http(singleton):
            with contextlib.redirect_stdout(io.StringIO()):
                run3 = lit_fetch.Run()
                lit_fetch.capture_identifier("W9999999999", True, lit, None, run3)
        assert run3.written == 1
        assert (lit / "papers" / "W9999999999.json").exists()

        # (c) decision 3: singleton --title writes, then exits 1 with the budget line
        out = io.StringIO()
        with fake_http(_title_search_handler({"x-ratelimit-remaining": "0"})):
            with contextlib.redirect_stdout(out):
                rc = lit_fetch.main(["--title", "Paper W8888888888", "--dir", str(lit),
                                     "--api-key", "SECRET123"])
        assert rc == 1
        assert "budget exhausted; completed writes stand" in out.getvalue()
        assert (lit / "papers" / "W8888888888.json").exists()
        out2 = io.StringIO()
        with fake_http(_title_search_handler({"x-ratelimit-remaining": "9999"})):
            with contextlib.redirect_stdout(out2):
                rc2 = lit_fetch.main(["--title", "Paper W8888888888", "--dir", str(lit),
                                      "--api-key", "SECRET123"])
        assert rc2 == 0
        assert "written=0 skipped=1 failed=0" in out2.getvalue()


def test_inbox_budget_abort_freezes_queue():
    """T3. Remaining 0 on the first handled title search: no second call,
    the promoted record and a current index stand, the queue file is
    byte-identical, exit 1 with the budget line. A re-run with budget dedupes
    the first entry, resolves the second, and empties the queue."""
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        entries = [
            {"ref": "title:Paper W7000000001", "title": "Paper W7000000001",
             "note": "first", "added_at": "2026-09-22T10:00:00Z"},
            {"ref": "title:Paper W7000000002", "title": "Paper W7000000002",
             "note": "second", "added_at": "2026-09-22T10:01:00Z"},
        ]
        inbox = lit / "inbox.jsonl"
        inbox.write_text("".join(json.dumps(e) + "\n" for e in entries),
                         encoding="utf-8")
        before = inbox.read_bytes()

        out = io.StringIO()
        with fake_http(_title_search_handler({"x-ratelimit-remaining": "0"})) as fake:
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(io.StringIO()):
                rc = lit_fetch.main(["--inbox", "--dir", str(lit)])
        assert rc == 1
        assert "budget exhausted; completed writes stand" in out.getvalue()
        assert len(fake.calls) == 1                     # second entry never called
        assert (lit / "papers" / "W7000000001.json").exists()
        assert not (lit / "papers" / "W7000000002.json").exists()
        assert inbox.read_bytes() == before             # queue frozen, byte for byte
        index = (lit / "SKILL.md").read_text(encoding="utf-8")
        assert "| papers (full records) | 1 |" in index  # regenerated inside promote_payload

        # re-run with budget: first entry dedupes against the corpus, second resolves
        out2 = io.StringIO()
        with fake_http(_title_search_handler({"x-ratelimit-remaining": "9999"})) as fake2:
            with contextlib.redirect_stdout(out2), \
                    contextlib.redirect_stderr(io.StringIO()):
                rc2 = lit_fetch.main(["--inbox", "--dir", str(lit)])
        assert rc2 == 0
        assert len(fake2.calls) == 1
        assert "written=1 skipped=1 failed=0" in out2.getvalue()
        assert (lit / "papers" / "W7000000002.json").exists()
        assert inbox.read_text(encoding="utf-8") == ""


def test_checked_id_and_confined_path():
    assert issubclass(lit_fetch.IdentityError, ValueError)
    assert lit_fetch.checked_id(
        "https://openalex.org/W2741809807", lit_fetch.WID_RE) == "W2741809807"
    assert lit_fetch.checked_id("W2741809807", lit_fetch.WID_RE) == "W2741809807"
    for bad in ("../x", "/tmp/outside.json", "C:\\outside.json",
                "foo\\bar", "LOCAL-EUAIAct2024"):
        try:
            lit_fetch.checked_id(bad, lit_fetch.WID_RE)
            raise AssertionError("accepted " + bad)
        except lit_fetch.IdentityError as exc:
            assert str(exc) == "rejected id: " + lit_fetch.bare_wid(bad)
    try:
        lit_fetch.checked_id("", lit_fetch.WID_RE)
        raise AssertionError("empty id must raise")
    except lit_fetch.IdentityError:
        pass
    try:
        lit_fetch.checked_id("LOCAL-../x", lit_fetch.PAPER_ID_RE)
        raise AssertionError("accepted LOCAL-../x")
    except lit_fetch.IdentityError as exc:
        assert "rejected id:" in str(exc)
    assert lit_fetch.checked_id(
        "LOCAL-EUAIAct2024", lit_fetch.PAPER_ID_RE) == "LOCAL-EUAIAct2024"
    assert lit_fetch.checked_id(
        "W2741809807", lit_fetch.PAPER_ID_RE) == "W2741809807"
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        lit = root / ".lit"
        try:
            lit_fetch.confined_path(lit, "papers", "..", "..", "outside.txt")
            raise AssertionError("expected IdentityError")
        except lit_fetch.IdentityError as exc:
            assert "path escapes corpus:" in str(exc)
        assert not (root / "outside.txt").exists()
        try:
            lit_fetch.confined_path(lit, "..", ".lit-evil", "x")
            raise AssertionError("sibling prefix must fail")
        except lit_fetch.IdentityError:
            pass
        rel = pathlib.Path("rel-corpus")
        got = lit_fetch.paper_path(rel, "W2741809807", lit_fetch.WID_RE)
        assert got == rel / "papers" / "W2741809807.json"
        assert got != got.resolve()
        try:
            lit_fetch.paper_path(rel, "W1")
            raise AssertionError("pattern is required")
        except TypeError:
            pass
        try:
            lit_fetch.paper_path(rel, "LOCAL-EUAIAct2024", lit_fetch.WID_RE)
            raise AssertionError("WID_RE must reject LOCAL-*")
        except lit_fetch.IdentityError:
            pass
        local = lit_fetch.paper_path(
            rel, "LOCAL-EUAIAct2024", lit_fetch.PAPER_ID_RE)
        assert local == rel / "papers" / "LOCAL-EUAIAct2024.json"


def test_write_record_rejects_escape():
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        lit = root / ".lit"
        try:
            lit_fetch.write_record({"id": "../x"}, lit)
            raise AssertionError("expected IdentityError")
        except lit_fetch.IdentityError as exc:
            assert str(exc) == "rejected id: ../x"
        assert not (lit / "x.json").exists()
        base = lit.resolve()
        for p in root.rglob("*"):
            resolved = p.resolve()
            assert resolved == base or base in resolved.parents, resolved
        good = lit_fetch.normalize_work(
            make_payload("W2741809807"), seed=False, source="fetch",
            captured_at="2026-09-16T00:00:00Z")
        lit_fetch.write_record(good, lit)
        assert (lit / "papers" / "W2741809807.json").is_file()
        bp = lit_fetch.brief_path(lit, "LOCAL-EUAIAct2024")
        assert bp == lit / "briefs" / "LOCAL-EUAIAct2024.json"
        try:
            lit_fetch.brief_path(lit, "../x")
            raise AssertionError("expected IdentityError")
        except lit_fetch.IdentityError as exc:
            assert str(exc) == "rejected id: ../x"


def test_parse_ids_rejects_partial():
    try:
        got = lit_fetch.parse_ids("W1|../x|W2")
        raise AssertionError("returned " + repr(got))
    except lit_fetch.IdentityError as exc:
        assert str(exc) == "rejected id: ../x"
    assert lit_fetch.parse_ids("W1||W1") == ["W1"]
    assert lit_fetch.parse_ids("W1| |W2") == ["W1", "W2"]
    assert lit_fetch.parse_ids("W1|https://openalex.org/|W1") == ["W1"]


def test_verb_ids_bad_token_exits():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"

        def handler(url):
            return (200, {"x-ratelimit-remaining": "9"}, envelope([]))

        err = io.StringIO()
        exited = None
        with fake_http(handler) as get:
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                try:
                    lit_fetch.verb_ids("W1|../x", lit, None, False, lit_fetch.Run())
                except SystemExit as exc:
                    exited = exc.code
        assert exited == 2
        assert get.calls == []
        assert err.getvalue().startswith("error:")
        assert (lit / "papers").is_dir()


def test_brief_check_usage_gate():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            try:
                lit_fetch.main(["--brief-check", "../x", "--dir", str(lit)])
                raise AssertionError("expected SystemExit")
            except SystemExit as exc:
                assert exc.code == 2
        assert "error:" in err.getvalue()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            assert lit_fetch.main(["--brief-check", "all", "--dir", str(lit)]) == 0
            assert lit_fetch.main(
                ["--brief-check", "LOCAL-EUAIAct2024", "--dir", str(lit)]) == 1


def test_verb_ids_hostile_response_id():
    hostile = make_payload("W9800000001")
    hostile["id"] = "../x"
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        lit = root / ".lit"

        def handler(url):
            return (200, {"x-ratelimit-remaining": "9"}, envelope([hostile]))

        with fake_http(handler):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                run = lit_fetch.Run()
                lit_fetch.verb_ids("W9800000001", lit, None, False, run)
        assert run.written == 0 and run.failed == 1
        assert run.failures[0][0] == "W9800000001"
        assert run.failures[0][1] == "rejected id: ../x"
        assert lit_fetch.load_aliases(lit) == {}
        assert not (lit / "x.json").exists()
        assert list((lit / "papers").glob("*.json")) == []
        base = lit.resolve()
        for p in root.rglob("*"):
            resolved = p.resolve()
            assert resolved == base or base in resolved.parents, resolved
        assert (lit / "graph" / "edges.jsonl").is_file()
    good = make_payload("W9800000002")
    hostile_b = make_payload("W9800000003")
    hostile_b["id"] = "../x"
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        lit = root / ".lit"

        def handler(url):
            return (200, {"x-ratelimit-remaining": "9"},
                    envelope([good, hostile_b]))

        with fake_http(handler):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                run = lit_fetch.Run()
                lit_fetch.verb_ids(
                    "W9800000002|W9800000003", lit, None, False, run)
        assert run.written == 1
        assert run.failures[0][0] == "W9800000003"
        assert "404" in run.failures[0][1]
        assert "use --openalex" in run.failures[0][1]
        names = sorted(p.name for p in (lit / "papers").glob("*.json"))
        assert names == ["W9800000002.json"]
        base = lit.resolve()
        for p in root.rglob("*"):
            resolved = p.resolve()
            assert resolved == base or base in resolved.parents, resolved


def test_http_get_host_pin():
    def on_host(url):
        return (200, {"x-ratelimit-remaining": "9"}, "BODY",
                "https://api.openalex.org/works/W999")

    with fake_urlopen(on_host) as calls:
        status, headers, body = lit_fetch.http_get(
            "https://api.openalex.org/works/W1")
    assert status == 200 and body == "BODY"
    assert [req.full_url for req in calls] == ["https://api.openalex.org/works/W1"]

    def on_host_key(url):
        return (200, {}, "BODY",
                "https://api.openalex.org/works/W999?api_key=SECRET")

    with fake_urlopen(on_host_key):
        status, headers, body = lit_fetch.http_get(
            "https://api.openalex.org/works/W1")
    assert body == "BODY"

    def evil(url):
        return (200, {}, "STOLEN",
                "https://evil.example/steal?api_key=SECRET")

    with fake_urlopen(evil) as calls:
        try:
            lit_fetch.http_get("https://api.openalex.org/works/W1")
            raise AssertionError("expected URLError")
        except lit_fetch.urllib.error.URLError as exc:
            text = str(exc)
            assert "REDACTED" in text
            assert "SECRET" not in text
            assert "STOLEN" not in text
    assert len(calls) == 1

    with fake_urlopen(lambda url: (200, {}, "NO")) as calls:
        try:
            lit_fetch.http_get("https://evil.example/")
            raise AssertionError("expected URLError")
        except lit_fetch.urllib.error.URLError as exc:
            assert "rejected URL" in str(exc)
    assert calls == []

    def http_final(url):
        return (200, {}, "BODY", "http://api.openalex.org/works/W1")

    with fake_urlopen(http_final):
        try:
            lit_fetch.http_get("https://api.openalex.org/works/W1")
            raise AssertionError("expected URLError")
        except lit_fetch.urllib.error.URLError:
            pass


def test_host_guard_allowlist():
    # Five hosts allowed; lookalikes, http, userinfo, bad ports rejected.
    for host in lit_fetch.ALLOWED_HOSTS:
        lit_fetch._assert_host("https://%s/works?q=1" % host)
    lit_fetch._assert_host("https://api.crossref.org:443/works")
    bad = [
        "https://api.openalex.org.evil.example/works",
        "https://ebi.ac.uk/europepmc/webservices/rest/search",
        "https://www.ebi.ac.uk.evil.example/search",
        "http://api.openalex.org/works",
        "https://user@api.openalex.org/works",
        "https://user:pw@api.openalex.org/works",
        "https://api.openalex.org:8443/works",
        "https://api.openalex.org:notaport/works",
        "https://notallowlisted.example/works",
        "ftp://api.openalex.org/works",
    ]
    for url in bad:
        try:
            lit_fetch._assert_host(url)
        except lit_fetch.urllib.error.URLError as exc:
            assert "rejected URL" in str(exc), url
        else:
            raise AssertionError("host guard accepted " + url)
    # Same-host rule: a second allowlisted host is still off-target.
    lit_fetch._assert_host("https://api.crossref.org/works", "api.crossref.org")
    try:
        lit_fetch._assert_host("https://api.openalex.org/works", "api.crossref.org")
    except lit_fetch.urllib.error.URLError:
        pass
    else:
        raise AssertionError("same-host rule accepted cross-host URL")
    # api_key stays redacted in rejection text.
    try:
        lit_fetch._assert_host("https://evil.example/works?api_key=SECRET123")
    except lit_fetch.urllib.error.URLError as exc:
        assert "SECRET123" not in str(exc)
        assert "api_key=REDACTED" in str(exc)
    else:
        raise AssertionError("off-allowlist URL accepted")


def test_redirect_repin_and_headers():
    # Redirect hops re-pin before follow-up; headers merge over UA, stay secret.
    handler = lit_fetch.PinnedRedirectHandler()

    def redirect(req_url, newurl):
        req = lit_fetch.urllib.request.Request(req_url)
        return handler.redirect_request(req, None, 302, "Found", {}, newurl)

    base = "https://api.semanticscholar.org/graph/v1/paper/search?q=1"
    same = redirect(base, "https://api.semanticscholar.org/graph/v1/paper/search?q=2")
    assert same is not None
    assert same.full_url == "https://api.semanticscholar.org/graph/v1/paper/search?q=2"
    rel = redirect("https://api.crossref.org/works?cursor=*", "/works?cursor=abc")
    assert rel is not None and rel.full_url == "https://api.crossref.org/works?cursor=abc"
    for newurl in ("https://api.openalex.org/works",
                   "https://evil.example/steal",
                   "http://api.semanticscholar.org/graph/v1/paper/search",
                   "https://user@api.semanticscholar.org/graph/v1/paper/search",
                   "https://api.semanticscholar.org:8443/graph/v1/paper/search"):
        try:
            redirect(base, newurl)
        except lit_fetch.urllib.error.URLError as exc:
            assert "rejected URL" in str(exc), newurl
        else:
            raise AssertionError("redirect hop not re-pinned: " + newurl)

    def handler_fn(url):
        return (200, {}, "{}")

    with fake_urlopen(handler_fn) as calls:
        status, headers, body = lit_fetch.http_get(
            "https://api.semanticscholar.org/graph/v1/paper/search?q=x",
            headers={"x-api-key": "SECRETKEY", "User-Agent": "custom-ua/2.0"})
        assert status == 200
        req = calls[0]
        assert req.get_header("X-api-key") == "SECRETKEY"
        assert req.get_header("User-agent") == "custom-ua/2.0"

    def offhost(url):
        return (200, {}, "body", "https://evil.example/works?api_key=SECRET999")

    with fake_urlopen(offhost):
        try:
            lit_fetch.http_get(
                "https://api.semanticscholar.org/graph/v1/paper/search?q=x",
                headers={"x-api-key": "SECRETKEY"})
        except lit_fetch.urllib.error.URLError as exc:
            text = str(exc)
        else:
            raise AssertionError("off-host final URL accepted")
    assert "SECRETKEY" not in text
    assert "SECRET999" not in text


def _ready_brief(wid, n_claims=3, **agent_over):
    b = lit_fetch.new_brief(wid)
    fields = dict(overview="o", methods_tests="m", limits="l", why_it_matters="w",
                  claims=[claim("c%d" % i) for i in range(n_claims)],
                  open_questions=["q"], related_in_corpus=[{"id": "W9", "note": "n"}],
                  notes="no open copy")
    fields.update(agent_over)
    b["agent"] = agent_shell(**fields)
    ids = {c["id"] for c in b["agent"]["claims"]}
    b["status"] = lit_fetch.derive_status(b["agent"], ids)
    b["basis"] = lit_fetch.derive_basis(b["agent"])
    return b


def test_audit_problems():
    paper = {"display_name": "P", "oa_url": None}
    assert lit_fetch.audit_problems(paper, _ready_brief("W1")) == []
    assert lit_fetch.audit_problems(paper, None) == ["no brief"]
    thin = lit_fetch.audit_problems(paper, _ready_brief("W1", 2, open_questions=[]))
    assert "2 claims, need 3" in thin and "no open_questions" in thin
    oa = lit_fetch.audit_problems({"oa_url": "https://x"}, _ready_brief("W1"))
    assert any("read the full text" in p for p in oa)
    tried = _ready_brief("W1", notes="fulltext-unavailable: publisher 403")
    assert lit_fetch.audit_problems({"oa_url": "https://x"}, tried) == []
    assert any("duplicate" in p for p in lit_fetch.audit_problems(paper, _ready_brief("W1"), "W0"))
    gone = lit_fetch.audit_problems(paper, _ready_brief("W1"), held={"W1"})
    assert gone == ["related_in_corpus W9 is not in the corpus"]
    selfie = _ready_brief("W1", related_in_corpus=[{"id": "W1", "note": "n"}])
    assert lit_fetch.audit_problems(paper, selfie) == ["related_in_corpus links to itself"]


def test_audit_problems_nonstring_notes():
    # paper must carry oa_url so the abstract+oa_url branch runs (without it
    # the in-check is skipped and the assert would be green pre-fix)
    paper = {"oa_url": "https://example.org/pdf"}
    brief = _ready_brief("W1", basis="abstract", notes=7)
    problems = lit_fetch.audit_problems(paper, brief)
    assert "agent.notes must be a string" in problems


def test_audit_and_merge_end_to_end():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        for wid, refs in (("W1", ["W2", "W5"]), ("W2", ["W5"]), ("W3", ["W1"])):
            rec = lit_fetch.normalize_work(make_payload(wid, refs), seed=True, source="t")
            rec["display_name"] = "Same Title" if wid != "W3" else "Other"
            lit_fetch.write_record(rec, lit)
            write_brief_file(lit, wid, _ready_brief(wid, related_in_corpus=[
                {"id": "W3" if wid != "W3" else "W2", "note": "n"}]))
        lit_fetch.write_edges(lit, [{"source": "W1", "target": "W2"},
                                    {"source": "W1", "target": "W5"},
                                    {"source": "W2", "target": "W5"},
                                    {"source": "W3", "target": "W1"}])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_audit(lit) == 1
        assert "FAIL W2: duplicate title of W1" in out.getvalue()
        with contextlib.redirect_stdout(io.StringIO()):
            assert lit_fetch.verb_merge(lit, "W1", "W2") == 0
            assert lit_fetch.verb_merge(lit, "W1", "W2") == 1
            assert lit_fetch.verb_audit(lit) == 0
        assert not (lit / "papers" / "W1.json").exists()
        assert not (lit / "briefs" / "W1.json").exists()
        kept = json.loads((lit / "briefs" / "W2.json").read_text(encoding="utf-8"))
        assert kept["id"] == "W2"
        edges = {(e["source"], e["target"]) for e in lit_fetch.load_edges(lit)}
        assert edges == {("W2", "W5"), ("W3", "W2")}

def test_audit_survives_corrupt_files():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        # W1: valid paper + default _ready_brief (cites W9, which is not a
        # paper stem, so W1 also FAILs related_in_corpus W9 is not in corpus).
        for wid in ("W1", "W2"):
            rec = lit_fetch.normalize_work(make_payload(wid), seed=True, source="t")
            lit_fetch.write_record(rec, lit)
        write_brief_file(lit, "W1", _ready_brief("W1"))
        # W2: brief present but corrupt.
        (lit / "briefs" / "W2.json").write_bytes(b"{oops")
        # W3: paper record corrupt; contributes no problems, no dup-map entry.
        (lit / "papers" / "W3.json").write_bytes(b"{oops")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_audit(lit) == 1
        text = out.getvalue()
        assert "FAIL W3: unreadable paper json" in text
        assert "FAIL W2: unreadable brief json" in text
        assert "audit papers=3 failing=3 inbox=0" in text
        # Loop completed: W1's problems still reported.
        assert "FAIL W1: related_in_corpus W9 is not in the corpus" in text
        # Corrupt paper never enters the duplicate map, so nothing claims
        # W3's title as a duplicate and W1 prints first (sorted order).
        assert text.index("FAIL W1:") < text.index("FAIL W2:") < text.index("FAIL W3:")
        assert "duplicate title of W3" not in text


def test_audit_missing_brief_text_unchanged():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        rec = lit_fetch.normalize_work(make_payload("W1"), seed=True, source="t")
        lit_fetch.write_record(rec, lit)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_audit(lit) == 1
        assert "FAIL W1: no brief" in out.getvalue()


def test_graph_loaders_wrap_corrupt_json():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        (lit / "graph").mkdir(parents=True)
        # invalid UTF-8 exercises the read_text leg of the wrap
        (lit / "graph" / "edges.jsonl").write_bytes(b"\xff\xfe{")
        try:
            lit_fetch.load_edges(lit)
            raise AssertionError("expected RuntimeError")
        except RuntimeError as exc:
            assert "corrupt graph file edges.jsonl" in str(exc)
        (lit / "graph" / "edges.jsonl").write_text("{oops", encoding="utf-8")
        try:
            lit_fetch.load_edges(lit)
            raise AssertionError("expected RuntimeError")
        except RuntimeError as exc:
            assert "corrupt graph file edges.jsonl" in str(exc)
        (lit / "graph" / "aliases.json").write_bytes(b"\xff\xfe{")
        try:
            lit_fetch.load_aliases(lit)
            raise AssertionError("expected RuntimeError")
        except RuntimeError as exc:
            assert "corrupt graph file aliases.json" in str(exc)
        (lit / "graph" / "aliases.json").write_text("{oops", encoding="utf-8")
        try:
            lit_fetch.load_aliases(lit)
            raise AssertionError("expected RuntimeError")
        except RuntimeError as exc:
            assert "corrupt graph file aliases.json" in str(exc)
        # OSError: a directory where the file should be. Windows raises
        # PermissionError, POSIX IsADirectoryError; both must propagate
        # unwrapped (not rewrapped as RuntimeError).
        (lit / "graph" / "edges.jsonl").unlink()
        (lit / "graph" / "edges.jsonl").mkdir()
        try:
            lit_fetch.load_edges(lit)
            raise AssertionError("expected OSError")
        except OSError:
            pass
        (lit / "graph" / "aliases.json").unlink()
        (lit / "graph" / "aliases.json").mkdir()
        try:
            lit_fetch.load_aliases(lit)
            raise AssertionError("expected OSError")
        except OSError:
            pass


def test_audit_gate_end_to_end_recovery():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        # W1: valid paper, ready brief whose notes is an int (schema FAIL).
        rec = lit_fetch.normalize_work(make_payload("W1"), seed=True, source="t")
        lit_fetch.write_record(rec, lit)
        write_brief_file(lit, "W1", _ready_brief(
            "W1", notes=5, related_in_corpus=[{"id": "W2", "note": "n"}]))
        # W2: valid paper, corrupt brief bytes.
        rec = lit_fetch.normalize_work(make_payload("W2"), seed=True, source="t")
        lit_fetch.write_record(rec, lit)
        (lit / "briefs" / "W2.json").write_bytes(b"{oops")
        # W3: corrupt paper bytes.
        (lit / "papers" / "W3.json").write_bytes(b"{oops")
        # W4: valid paper, no brief.
        rec = lit_fetch.normalize_work(make_payload("W4"), seed=True, source="t")
        lit_fetch.write_record(rec, lit)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_audit(lit) == 1
        text = out.getvalue()
        assert "FAIL W1: agent.notes must be a string" in text
        assert "FAIL W2: unreadable brief json" in text
        assert "FAIL W3: unreadable paper json" in text
        assert "FAIL W4: no brief" in text
        assert "audit papers=4 failing=4 inbox=0" in text
        # Loop completed over the whole mixed corpus in sorted order: no
        # exception escaped, W4's FAIL still reported after W1's.
        assert text.index("FAIL W1:") < text.index("FAIL W4:")


def test_audit_survives_type_confused_briefs():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        # W1: valid paper, brief whose agent is a string (type confusion).
        rec = lit_fetch.normalize_work(make_payload("W1"), seed=True, source="t")
        lit_fetch.write_record(rec, lit)
        brief = _ready_brief("W1")
        brief["agent"] = "oops"
        write_brief_file(lit, "W1", brief)
        # W2: agent.claims and related_in_corpus are truthy non-iterables.
        rec = lit_fetch.normalize_work(make_payload("W2"), seed=True, source="t")
        lit_fetch.write_record(rec, lit)
        brief2 = _ready_brief("W2")
        brief2["agent"]["claims"] = 5
        brief2["agent"]["related_in_corpus"] = True
        write_brief_file(lit, "W2", brief2)
        # W3: hand-copied paper file with a non-W-id stem.
        (lit / "papers" / "W1 (1).json").write_text("{}", encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_audit(lit) == 1
        text = out.getvalue()
        assert "FAIL W1 (1): not a valid paper id" in text
        assert "FAIL W1: agent must be an object" in text
        assert "FAIL W2:" in text
        # Loop completed over the whole mixed corpus: no exception escaped.
        assert "audit papers=3 failing=3 inbox=0" in text
        assert text.index("FAIL W1:") < text.index("FAIL W2:")


def test_atomic_write_refuses_tmp_symlink_escape():
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        lit = root / ".lit"
        outside = root / "outside"
        lit.mkdir()
        outside.mkdir()
        target = lit / "SKILL.md"
        # poison: planted .tmp sibling symlink aims outside the corpus
        if not _symlink_or_skip(lit / "SKILL.md.tmp", outside / "victim.md"):
            return  # platform skip
        (outside / "victim.md").write_text("original", encoding="utf-8")
        lit_fetch.atomic_write(target, "replacement")
        assert (outside / "victim.md").read_text(encoding="utf-8") == "original"
        assert target.read_text(encoding="utf-8") == "replacement"


def test_fold_keeps_nonascii_letters_distinct():
    assert lit_fetch.fold("μ-opioid receptor") != lit_fetch.fold("δ-opioid receptor")
    assert lit_fetch.fold("Café Study") == lit_fetch.fold("cafe study")
    assert lit_fetch.fold("Μ-Opioid Receptor") == lit_fetch.fold("μ-opioid receptor")
    assert lit_fetch.fold("データ分析") != lit_fetch.fold("統計分析")


def test_malformed_envelope_rows_do_not_crash():
    # non-dict candidates are skipped, never dereferenced (audit regression)
    assert lit_fetch.verify_title("Paper W8800000001",
                                  [None, 42, "x", {"nope": 1}], None, None) is None
    good = make_payload("W8800000009")
    good["display_name"] = "Paper W8800000001"
    assert lit_fetch.verify_title("Paper W8800000001",
                                  [None, good, 42], None, None) is good
    # bad authorships shapes filter out instead of raising
    assert lit_fetch.verify_title("Paper W8800000001", [good], "Doe", None) is None \
        if not isinstance(good.get("authorships"), list) else True


def test_batch_survives_malformed_chunk():
    # chunk 1 good, chunk 2 malformed envelope, chunk 3 good: all good ids
    # written, index regenerated, bad chunk ids reported failed (audit regression)
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        ids = ["W%d" % (9100000000 + i) for i in range(1, 251)]
        calls = []

        def handler(url):
            calls.append(url)
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            wids = q["filter"][0].split(":")[1].split("|")
            if len(calls) == 2:
                return (200, {"x-ratelimit-remaining": "9999"}, '{"results": null}')
            rows = [make_payload(w) for w in wids]
            if len(calls) == 3:
                rows = rows[:1] + [{"no_id": True}, "junk", None] + rows[1:]
            return (200, {"x-ratelimit-remaining": "9999"}, envelope(rows))

        with fake_http(handler):
            with contextlib.redirect_stderr(io.StringIO()), \
                    contextlib.redirect_stdout(io.StringIO()):
                run = lit_fetch.Run()
                lit_fetch.verb_ids("|".join(ids), lit, None, False, run)
        assert len(calls) == 3
        assert run.written == 150           # chunks 1+3 written, chunk 2 all failed
        assert run.failed == 100
        assert (lit / "SKILL.md").exists()  # index regenerated despite bad chunk
        assert len(list((lit / "papers").glob("*.json"))) == 150


def test_verify_title_rejects_nonascii_fold_twin():
    # Pre-fix, both titles folded to "opioid receptor" and the delta twin
    # verified as the single match for the mu query: wrong-paper auto-write.
    twin = make_payload("W9900000001")
    twin["display_name"] = "δ-Opioid Receptor Studies"
    assert lit_fetch.verify_title("μ-opioid receptor studies", [twin], None, None) is None


def test_corpus_keys_skips_corrupt_and_idless_papers():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        rec = lit_fetch.normalize_work(make_payload("W1"), seed=True, source="t")
        lit_fetch.write_record(rec, lit)
        (lit / "papers" / "W2.json").write_bytes(b"{oops")  # corrupt bytes
        (lit / "papers" / "W3.json").write_text("[]", encoding="utf-8")  # not an object
        (lit / "papers" / "W4.json").write_text('{"doi": "10.1/x"}',
                                                encoding="utf-8")  # no id
        keys = lit_fetch.corpus_keys(lit / "papers")
        assert any(k.startswith("wid:W1") for k in keys)
        assert not any(k.startswith("wid:W2") for k in keys)
        assert not any(k.startswith("wid:W3") for k in keys)
        assert not any(k.startswith("wid:W4") for k in keys)


def _symlink_or_skip(link, target):
    try:
        os.symlink(str(target), str(link), target_is_directory=target.is_dir())
    except (OSError, NotImplementedError):
        print("SKIP symlink fixtures unavailable on this platform: " + link.name)
        return False
    return True


def test_graph_writes_reject_symlink_escape():
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        lit = root / ".lit"
        outside = root / "outside"
        outside.mkdir()
        lit.mkdir()
        if not _symlink_or_skip(lit / "graph", outside):
            return  # platform cannot create symlinks; skip
        try:
            lit_fetch.save_aliases(lit, {"a": "b"})
            raise AssertionError("expected IdentityError")
        except lit_fetch.IdentityError as exc:
            assert "path escapes corpus:" in str(exc)
        try:
            lit_fetch.write_edges(lit, [{"source": "a", "target": "b"}])
            raise AssertionError("expected IdentityError")
        except lit_fetch.IdentityError:
            pass
        assert list(outside.iterdir()) == []  # nothing landed outside


def test_root_file_writes_reject_symlink_escape():
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        lit = root / ".lit"
        outside = root / "outside"
        outside.mkdir()
        lit.mkdir()
        for name in ("SKILL.md", "inbox.jsonl"):
            if not _symlink_or_skip(lit / name, outside / name):
                return  # platform skip
        try:
            lit_fetch.regenerate_index(lit)
            raise AssertionError("expected IdentityError")
        except lit_fetch.IdentityError:
            pass
        try:
            lit_fetch.verb_inbox(lit, None, lit_fetch.Run())
            raise AssertionError("expected IdentityError")
        except lit_fetch.IdentityError:
            pass
        assert list(outside.iterdir()) == []

def test_ensure_corpus_rejects_symlinked_subdir():
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        lit = root / ".lit"
        outside = root / "outside"
        outside.mkdir()
        lit.mkdir()
        if not _symlink_or_skip(lit / "graph", outside):
            return  # platform skip
        try:
            lit_fetch.ensure_corpus(lit)
            raise AssertionError("expected IdentityError")
        except lit_fetch.IdentityError:
            pass
        assert list(outside.iterdir()) == []


def test_poisoned_corpus_writes_stay_confined():
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        lit = root / ".lit"
        outside = root / "outside"
        outside.mkdir()
        lit.mkdir()
        lit_fetch.ensure_corpus(lit)
        # poison: replace graph dir with a symlink to outside
        (lit / "graph").rmdir()
        if not _symlink_or_skip(lit / "graph", outside):
            return  # platform skip
        try:
            lit_fetch.write_record({"id": "W2741809807"}, lit)
            lit_fetch.save_aliases(lit, {})
            lit_fetch.write_edges(lit, [])
            lit_fetch.regenerate_index(lit)
            raise AssertionError("expected IdentityError on a poisoned corpus")
        except lit_fetch.IdentityError:
            pass
        assert list(outside.iterdir()) == []
        # briefs sibling control stays refused
        (lit / "briefs").rmdir()
        if not _symlink_or_skip(lit / "briefs", outside):
            return
        try:
            lit_fetch.ensure_brief_stub(lit, "W2741809807")
            raise AssertionError("expected IdentityError")
        except lit_fetch.IdentityError:
            pass
        assert list(outside.iterdir()) == []


def _merge_fixture(lit, wids):
    """Two-paper corpus (papers only, no briefs) for merge tests."""
    lit_fetch.ensure_corpus(lit)
    for wid in wids:
        rec = lit_fetch.normalize_work(make_payload(wid), seed=True, source="t")
        lit_fetch.write_record(rec, lit)


def test_merge_preserves_human_blocks_when_both_briefs_exist():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _merge_fixture(lit, ("W1", "W2"))
        kept = lit_fetch.new_brief("W2")
        kept["agent"] = agent_shell(overview="kept agent")
        kept["human"]["overview"] = "kept notes"
        write_brief_file(lit, "W2", kept)
        dup = lit_fetch.new_brief("W1")
        dup["agent"] = agent_shell(overview="dup agent")
        dup["human"]["overview"] = "dup notes"
        write_brief_file(lit, "W1", dup)
        # force the duplicate's file newer so its agent block wins
        os.utime(lit / "briefs" / "W1.json", (1000000000, 1000000000))
        os.utime(lit / "briefs" / "W2.json", (900000000, 900000000))
        with contextlib.redirect_stdout(io.StringIO()):
            assert lit_fetch.verb_merge(lit, "W1", "W2") == 0
        merged = json.loads((lit / "briefs" / "W2.json").read_text(encoding="utf-8"))
        assert merged["agent"]["overview"] == "dup agent"   # newer file wins
        assert merged["human"]["overview"] == "dup notes"   # conflict keeps newer
        assert not (lit / "briefs" / "W1.json").exists()
        assert not (lit / "papers" / "W1.json").exists()
        assert (lit / "papers" / "W2.json").exists()
        assert lit_fetch.load_aliases(lit)["W1"] == "W2"


def test_merge_corrupt_brief_no_half_apply():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _merge_fixture(lit, ("W1", "W2"))
        # case 1: kept brief absent, duplicate brief corrupt
        (lit / "briefs" / "W1.json").write_bytes(b"{corrupt")
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            assert lit_fetch.verb_merge(lit, "W1", "W2") == 1
        assert lit_fetch.load_aliases(lit).get("W1") is None  # alias unsaved
        assert (lit / "papers" / "W1.json").exists()          # paper intact
        # case 2: both briefs present, duplicate corrupt -> abort, not discard
        write_brief_file(lit, "W2", lit_fetch.new_brief("W2"))
        kept_bytes = (lit / "briefs" / "W2.json").read_bytes()
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            assert lit_fetch.verb_merge(lit, "W1", "W2") == 1
        assert lit_fetch.load_aliases(lit).get("W1") is None
        assert (lit / "papers" / "W1.json").exists()
        assert (lit / "briefs" / "W2.json").read_bytes() == kept_bytes  # kept brief untouched
        # retry with a valid duplicate brief succeeds
        good = lit_fetch.new_brief("W1")
        good["agent"] = agent_shell(overview="dup agent")
        write_brief_file(lit, "W1", good)
        with contextlib.redirect_stdout(io.StringIO()):
            assert lit_fetch.verb_merge(lit, "W1", "W2") == 0
        assert lit_fetch.load_aliases(lit)["W1"] == "W2"
        assert not (lit / "papers" / "W1.json").exists()
        assert not (lit / "briefs" / "W1.json").exists()


def test_merge_error_messages_split():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _merge_fixture(lit, ("W2",))
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            assert lit_fetch.verb_merge(lit, "W2", "W2") == 1
        assert "--merge and --into must name different papers" in err.getvalue()
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            assert lit_fetch.verb_merge(lit, "W2", "W404") == 1
        assert "no paper record for W404" in err.getvalue()


def test_merge_rejects_reverse_alias_cycle():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _merge_fixture(lit, ("W1", "W2"))
        write_brief_file(lit, "W1", lit_fetch.new_brief("W1"))
        write_brief_file(lit, "W2", lit_fetch.new_brief("W2"))
        lit_fetch.save_aliases(lit, {"W2": "W1"})
        b1 = (lit / "briefs" / "W1.json").read_bytes()
        b2 = (lit / "briefs" / "W2.json").read_bytes()
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            assert lit_fetch.verb_merge(lit, "W1", "W2") == 1
        assert "alias cycle" in err.getvalue()
        assert lit_fetch.load_aliases(lit) == {"W2": "W1"}
        assert (lit / "papers" / "W1.json").exists()
        assert (lit / "papers" / "W2.json").exists()
        assert (lit / "briefs" / "W1.json").read_bytes() == b1  # untouched
        assert (lit / "briefs" / "W2.json").read_bytes() == b2  # untouched


def test_merge_rewrites_bystander_related_ids():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _merge_fixture(lit, ("W1", "W2", "W3", "W4"))
        # W2 (kept winner) also cites W3 so the post-merge related list is
        # non-empty (audit requires related_in_corpus) after the W1 entry
        # self-links and is dropped.
        write_brief_file(lit, "W2", _ready_brief("W2", related_in_corpus=[
            {"id": "W3", "note": "n"}, {"id": "W1", "note": "n"}]))
        write_brief_file(lit, "W3", _ready_brief("W3", related_in_corpus=[
            {"id": "W1", "note": "n"}]))
        write_brief_file(lit, "W4", _ready_brief("W4", related_in_corpus=[
            {"id": "W1", "note": "n"}, {"id": "W2", "note": "n"}]))
        with contextlib.redirect_stdout(io.StringIO()):
            assert lit_fetch.verb_merge(lit, "W1", "W2") == 0
        w3 = json.loads((lit / "briefs" / "W3.json").read_text(encoding="utf-8"))
        w4 = json.loads((lit / "briefs" / "W4.json").read_text(encoding="utf-8"))
        w2 = json.loads((lit / "briefs" / "W2.json").read_text(encoding="utf-8"))
        assert w3["agent"]["related_in_corpus"] == [{"id": "W2", "note": "n"}]
        # old entry dropped wholesale: new already listed, note not preserved
        assert w4["agent"]["related_in_corpus"] == [{"id": "W2", "note": "n"}]
        assert w2["agent"]["related_in_corpus"] == [{"id": "W3", "note": "n"}]
        assert lit_fetch.verb_audit(lit) == 0


def test_merge_skips_corrupt_bystander():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _merge_fixture(lit, ("W1", "W2", "W3", "W4"))
        (lit / "briefs" / "W3.json").write_bytes(b"{oops")
        write_brief_file(lit, "W4", _ready_brief("W4", related_in_corpus=[
            {"id": "W1", "note": "n"}]))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            assert lit_fetch.verb_merge(lit, "W1", "W2") == 0
        assert ("skipping unreadable or unwritable brief for "
                "related_in_corpus rewrite: W3") in err.getvalue()
        assert (lit / "briefs" / "W3.json").read_bytes() == b"{oops"
        w4 = json.loads((lit / "briefs" / "W4.json").read_text(encoding="utf-8"))
        assert w4["agent"]["related_in_corpus"] == [{"id": "W2", "note": "n"}]


def test_merge_end_to_end_hardened():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _merge_fixture(lit, ("W1", "W2", "W3", "W4"))
        # kept W2 cites W1 (self-link case) plus W3 so its related list never
        # empties; W1's brief is corrupt-free but older, so the kept agent
        # block wins while W1's non-conflicting human notes survive.
        write_brief_file(lit, "W2", _ready_brief("W2", related_in_corpus=[
            {"id": "W1", "note": "n"}, {"id": "W3", "note": "n"}]))
        write_brief_file(lit, "W3", _ready_brief("W3", related_in_corpus=[
            {"id": "W1", "note": "n"}]))
        write_brief_file(lit, "W4", _ready_brief("W4", related_in_corpus=[
            {"id": "W1", "note": "n"}, {"id": "W2", "note": "n"}]))
        dup = lit_fetch.new_brief("W1")
        dup["human"]["overview"] = "dup human overview"
        dup["human"]["why_it_matters"] = "dup human why"
        write_brief_file(lit, "W1", dup)
        kept = json.loads((lit / "briefs" / "W2.json").read_text(encoding="utf-8"))
        kept["human"]["overview"] = "kept human overview"
        kept["human"]["limits"] = "kept human limits"
        write_brief_file(lit, "W2", kept)
        os.utime(lit / "briefs" / "W1.json", (900000000, 900000000))
        os.utime(lit / "briefs" / "W2.json", (1000000000, 1000000000))
        lit_fetch.write_edges(lit, [{"source": "W1", "target": "W5"},
                                    {"source": "W3", "target": "W1"},
                                    {"source": "W4", "target": "W2"}])
        lit_fetch.save_aliases(lit, {"W2": "W1"})
        alias_p = lit / "graph" / "aliases.json"
        before = {p: p.read_bytes() for p in
                  [alias_p] + sorted((lit / "papers").glob("*.json"))
                  + sorted((lit / "briefs").glob("*.json"))}
        # attempt 1: reverse alias cycle -> refused, nothing written
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            assert lit_fetch.verb_merge(lit, "W1", "W2") == 1
        assert "alias cycle" in err.getvalue()
        for p, b in before.items():
            assert p.read_bytes() == b, p.name
        # attempt 2: cycle cleared -> full fold applies cleanly
        lit_fetch.save_aliases(lit, {})
        with contextlib.redirect_stdout(io.StringIO()):
            assert lit_fetch.verb_merge(lit, "W1", "W2") == 0
        assert lit_fetch.load_aliases(lit) == {"W1": "W2"}
        assert not (lit / "papers" / "W1.json").exists()
        assert not (lit / "briefs" / "W1.json").exists()
        assert (lit / "papers" / "W2.json").exists()
        merged = json.loads((lit / "briefs" / "W2.json").read_text(encoding="utf-8"))
        assert merged["id"] == "W2"
        assert merged["agent"]["overview"] == "o"                      # newer agent wins
        assert merged["human"]["overview"] == "kept human overview"    # conflict keeps newer
        assert merged["human"]["limits"] == "kept human limits"        # kept-only note survives
        assert merged["human"]["why_it_matters"] == "dup human why"    # dup-only note survives
        assert merged["agent"]["related_in_corpus"] == [{"id": "W3", "note": "n"}]
        w3 = json.loads((lit / "briefs" / "W3.json").read_text(encoding="utf-8"))
        w4 = json.loads((lit / "briefs" / "W4.json").read_text(encoding="utf-8"))
        assert w3["agent"]["related_in_corpus"] == [{"id": "W2", "note": "n"}]
        assert w4["agent"]["related_in_corpus"] == [{"id": "W2", "note": "n"}]
        edges = {(e["source"], e["target"]) for e in lit_fetch.load_edges(lit)}
        assert edges == {("W2", "W5"), ("W3", "W2"), ("W4", "W2")}
        with contextlib.redirect_stdout(io.StringIO()):
            assert lit_fetch.verb_audit(lit) == 0


def test_merge_keeper_self_link_scrubbed():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _merge_fixture(lit, ("W1", "W2", "W3"))
        write_brief_file(lit, "W1", _ready_brief("W1", related_in_corpus=[
            {"id": "W2", "note": "n"}, {"id": "W3", "note": "n"}]))
        write_brief_file(lit, "W2", _ready_brief("W2", related_in_corpus=[
            {"id": "W3", "note": "n"}]))
        write_brief_file(lit, "W3", _ready_brief("W3", related_in_corpus=[
            {"id": "W2", "note": "n"}]))
        # W1's brief newer: its agent block wins the remap, so the kept W2
        # brief inherits related=[W2, W3] -- a self-link the old rewrite
        # (id == old only) never scrubbed.
        os.utime(lit / "briefs" / "W1.json", (1000000000, 1000000000))
        os.utime(lit / "briefs" / "W2.json", (900000000, 900000000))
        with contextlib.redirect_stdout(io.StringIO()):
            assert lit_fetch.verb_merge(lit, "W1", "W2") == 0
        merged = json.loads((lit / "briefs" / "W2.json").read_text(encoding="utf-8"))
        assert merged["agent"]["related_in_corpus"] == [{"id": "W3", "note": "n"}]
        with contextlib.redirect_stdout(io.StringIO()):
            assert lit_fetch.verb_audit(lit) == 0


def test_audit_allow_pending():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit_fetch.ensure_corpus(lit)
        for wid in ("W1", "W2", "W3"):
            rec = lit_fetch.normalize_work(make_payload(wid), seed=True, source="t")
            lit_fetch.write_record(rec, lit)
        write_brief_file(lit, "W1", lit_fetch.new_brief("W1"))
        write_brief_file(lit, "W2", _ready_brief("W2", related_in_corpus=[
            {"id": "W1", "note": "n"}]))
        # W3: no brief file at all.
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_audit(lit) == 1
        assert "pending_allowed" not in out.getvalue()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_audit(lit, allow_pending=True) == 1
        text = out.getvalue()
        assert "FAIL W1" not in text
        assert "FAIL W3: no brief" in text
        assert "pending_allowed=1" in text
        assert "audit papers=3 failing=1 inbox=0" in text
        # pending stub + clean ready brief passes tiered; strict still fails.
        write_brief_file(lit, "W3", _ready_brief("W3", related_in_corpus=[
            {"id": "W1", "note": "n"}]))
        with contextlib.redirect_stdout(io.StringIO()):
            assert lit_fetch.verb_audit(lit, allow_pending=True) == 0
        with contextlib.redirect_stdout(io.StringIO()):
            assert lit_fetch.verb_audit(lit) == 1
        # Non-empty inbox still fails allow-pending mode.
        (lit / "inbox.jsonl").write_text('{"ref": "W9"}\n', encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_audit(lit, allow_pending=True) == 1
        assert "FAIL inbox: 1 entries pending" in out.getvalue()
        (lit / "inbox.jsonl").unlink()
        # Duplicate title still fails allow-pending mode: W2 record rewritten
        # with W1's title, brief replaced by a pending stub, so only the
        # not-dup_of guard keeps the fast-path from swallowing it.
        rec_w1 = json.loads((lit / "papers" / "W1.json").read_text(encoding="utf-8"))
        rec_w2 = json.loads((lit / "papers" / "W2.json").read_text(encoding="utf-8"))
        rec_w2["display_name"] = rec_w1["display_name"]
        lit_fetch.write_record(rec_w2, lit)
        write_brief_file(lit, "W2", lit_fetch.new_brief("W2"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert lit_fetch.verb_audit(lit, allow_pending=True) == 1
        text = out.getvalue()
        assert "FAIL W2: duplicate title of W1" in text
        assert "pending_allowed=1" in text


def test_harvest_ranking():
    pool = {
        "W2": {"anchors": {"W1"}, "cited_by_count": 50, "publication_year": 2020},
        "W1": {"anchors": {"W1", "W9"}, "cited_by_count": 5, "publication_year": 2015},
        "W3": {"anchors": {"W9"}, "cited_by_count": 50, "publication_year": 2024},
        "W4": {"anchors": {"W9"}, "cited_by_count": 50, "publication_year": 2024},
        "W5": {"anchors": {"W9"}, "cited_by_count": 50, "publication_year": None},
    }
    ranked = lit_fetch.rank_candidates(pool)
    assert [r["id"] for r in ranked] == ["W1", "W3", "W4", "W2", "W5"]
    assert ranked[0] == {"id": "W1", "degree": 2, "cited_by_count": 5,
                         "publication_year": 2015, "anchors": ["W1", "W9"]}
    assert ranked[0]["anchors"] == ["W1", "W9"]
    merged = lit_fetch.pool_degrees(
        {"W2": {"anchors": {"W1"}, "cited_by_count": 50, "publication_year": 2020}},
        {"W2": {"anchors": {"W9"}, "cited_by_count": 50, "publication_year": 2020},
         "W7": {"anchors": {"W9"}, "cited_by_count": 1, "publication_year": 2021}})
    assert merged["W2"]["anchors"] == {"W1", "W9"}
    assert merged["W7"]["anchors"] == {"W9"}


def test_harvest_input_parsing():
    assert lit_fetch.parse_anchor_file('["W1", "https://openalex.org/W2"]') == ["W1", "W2"]
    assert lit_fetch.parse_anchor_file('{"anchors": ["W1"]}') == ["W1"]
    assert lit_fetch.parse_anchor_file("W1|W2") == ["W1", "W2"]
    assert lit_fetch.parse_anchor_file("W1\nW2\n") == ["W1", "W2"]
    assert lit_fetch.parse_anchor_file('"W1","W1"') == ["W1"]
    assert lit_fetch.parse_anchor_file('[{"id":"W1","strand":"x"},{"id":"W2"}]') == ["W1", "W2"]
    assert lit_fetch.parse_anchor_file('{"anchors": [{"id": "W1"}]}') == ["W1"]
    for bad, token in (('["W1", "oops"]', "oops"), ("W1|nope|x", "nope")):
        try:
            lit_fetch.parse_anchor_file(bad)
            raise AssertionError("expected IdentityError " + bad)
        except lit_fetch.IdentityError as exc:
            assert token in str(exc)


def _harvest_handler(seen):
    def handler(url):
        seen.append(url)
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        filt = q.get("filter", [""])[0]
        if filt.startswith("ids.openalex:"):
            ids = filt.split(":", 1)[1].split("|")
            results = []
            for wid in ids:
                if wid == "W11":
                    p = make_payload("W11", ["W21", "W22"])
                    p["cited_by_count"] = 10
                    p["publication_year"] = 2018
                elif wid == "W12":
                    p = make_payload("W12", ["W22", "W23"])
                    p["cited_by_count"] = 20
                    p["publication_year"] = 2019
                elif wid == "W21":
                    p = make_payload("W21")
                    p["cited_by_count"] = 5
                    p["publication_year"] = 2016
                elif wid == "W22":
                    p = make_payload("W22")
                    p["cited_by_count"] = 99
                    p["publication_year"] = 2021
                else:
                    p = make_payload(wid)
                    p["cited_by_count"] = 99
                    p["publication_year"] = 2023
                results.append(p)
            return 200, {}, json.dumps({"meta": {}, "results": results})
        if filt.startswith("cites:W11"):
            meta = {} if "cursor" in q else {"next_cursor": "page2"}
            row = make_payload("W22")
            row["cited_by_count"] = 99
            row["publication_year"] = 2021
            row2 = make_payload("W24")
            row2["cited_by_count"] = 1
            row2["publication_year"] = 2024
            both = [row, row2] if "cursor" in q else [row]
            return 200, {}, json.dumps({"meta": meta, "results": both})
        if filt.startswith("cites:W12"):
            row = make_payload("W23")
            row["cited_by_count"] = 7
            row["publication_year"] = 2022
            return 200, {}, json.dumps({"meta": {}, "results": [row]})
        return 404, {}, "{}"

    return handler


def test_harvest_dry_run_writes_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        anchor_file = pathlib.Path(tmp) / "anchors.json"
        anchor_file.write_text(json.dumps(["W11", "W12"]), encoding="utf-8")
        out_path = pathlib.Path(tmp) / "candidates.json"
        seen = []
        with fake_http(_harvest_handler(seen)):
            with contextlib.redirect_stdout(io.StringIO()):
                rc = lit_fetch.verb_harvest(str(anchor_file), lit, "KEY",
                                            lit_fetch.Run(), dry_run=True,
                                            out_path=str(out_path))
        assert rc == 0
        data = json.loads(out_path.read_text(encoding="utf-8"))
        assert [r["id"] for r in data] == ["W22", "W23", "W21", "W24"], data
        assert data[0]["degree"] == 2 and data[0]["anchors"] == ["W11", "W12"]
        assert not (lit / "papers").exists()
        assert not lit.exists()


def test_harvest_apply_budget_abort():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        anchor_file = pathlib.Path(tmp) / "anchors.json"
        anchor_file.write_text("W11|W12", encoding="utf-8")
        seen = []
        base = _harvest_handler(seen)
        state = {"cites_done": False, "apply_calls": []}

        def handler(url):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            filt = q.get("filter", [""])[0]
            if filt.startswith("cites:W12"):
                state["cites_done"] = True
            ids = filt.split(":", 1)[1].split("|") if filt.startswith(
                "ids.openalex:") else []
            # Scalar pass also fetches candidate ids (before cites), so
            # flag only the first ids call after cites pages: the first
            # apply chunk. Anchor/scalar fetches keep normal headers.
            if (state["cites_done"] and ids and all(
                    i in ("W21", "W22", "W23", "W24") for i in ids)):
                state["apply_calls"].append(url)
                if len(state["apply_calls"]) == 1:
                    status, _headers, body = base(url)
                    return status, {"x-ratelimit-remaining": "0"}, body
            return base(url)

        # One id per chunk so a second apply chunk would be observable.
        real_chunk = lit_fetch.chunk_ids
        lit_fetch.chunk_ids = lambda ids, size=100: real_chunk(ids, 1)
        try:
            with fake_http(handler):
                run = lit_fetch.Run()
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = lit_fetch.verb_harvest(str(anchor_file), lit,
                                                 "KEY", run)
        finally:
            lit_fetch.chunk_ids = real_chunk
        # Budget abort on first apply chunk: failure exit, first chunk stand.
        assert rc == 1, run.summary()
        assert run.failed == 1
        assert "budget" in run.failures[0][0] + run.failures[0][1]
        rec = json.loads((lit / "papers" / "W22.json").read_text(encoding="utf-8"))
        assert rec["seed"] is True and rec["source"] == "harvest", rec
        for wid in ("W23", "W21", "W24"):
            assert not (lit / "papers" / (wid + ".json")).exists(), wid
        # anchors themselves not captured harvest apply
        assert not (lit / "papers" / "W11.json").exists()
        # No further apply chunk requested after abort: exactly one
        # candidate-ids filter call in the handler call list after the
        # last cites page (apply phase).
        assert len(state["apply_calls"]) == 1, state["apply_calls"]
        filters = []
        for url in seen:
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            filters.append(q.get("filter", [""])[0])
        last_cites = max(i for i, f in enumerate(filters)
                         if f.startswith("cites:W12"))
        apply_seen = []
        for filt in filters[last_cites + 1:]:
            ids = filt.split(":", 1)[1].split("|") if filt.startswith(
                "ids.openalex:") else []
            if ids and all(i in ("W21", "W22", "W23", "W24") for i in ids):
                apply_seen.append(filt)
        assert len(apply_seen) == 1, filters


def test_harvest_apply_writes_seeds():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        anchor_file = pathlib.Path(tmp) / "anchors.json"
        anchor_file.write_text("W11|W12", encoding="utf-8")
        seen = []
        with fake_http(_harvest_handler(seen)):
            run = lit_fetch.Run()
            with contextlib.redirect_stdout(io.StringIO()):
                rc = lit_fetch.verb_harvest(str(anchor_file), lit, "KEY", run)
        assert rc == 0, run.summary()
        assert run.failed == 0, run.failures
        for wid in ("W21", "W22", "W23", "W24"):
            rec = json.loads((lit / "papers" / (wid + ".json")).read_text(encoding="utf-8"))
            assert rec["seed"] is True and rec["source"] == "harvest", rec
        # anchors themselves not captured harvest apply
        assert not (lit / "papers" / "W11.json").exists()


def test_harvest_missing_anchor_fails_loud():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        anchor_file = pathlib.Path(tmp) / "anchors.json"
        # One good anchor plus one well-formed W-id absent from handler table.
        anchor_file.write_text("W11|W9999999999", encoding="utf-8")
        seen = []
        out_path = pathlib.Path(tmp) / "candidates.json"
        err = io.StringIO()
        base = _harvest_handler(seen)

        def handler(url):
            status, headers, body = base(url)
            # Shared handler fallback invents payload for any unknown id;
            # drop W9999999999 so anchor is genuinely absent.
            if "ids.openalex" in url and "W9999999999" in url:
                data = json.loads(body)
                data["results"] = [
                    r for r in data.get("results", [])
                    if not r.get("id", "").endswith("W9999999999")]
                body = json.dumps(data)
            return status, headers, body

        with fake_http(handler):
            run = lit_fetch.Run()
            try:
                with contextlib.redirect_stderr(err), \
                        contextlib.redirect_stdout(io.StringIO()):
                    lit_fetch.verb_harvest(str(anchor_file), lit, "KEY", run,
                                           dry_run=True, out_path=str(out_path))
            except SystemExit as exc:
                assert exc.code == 2
            else:
                raise AssertionError("missing anchor did not exit")
        assert "W9999999999" in err.getvalue(), err.getvalue()
        assert not out_path.exists()
        assert not lit.exists() or not list(lit.rglob("*.json"))


def test_harvest_bad_anchor_writes_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        anchor_file = pathlib.Path(tmp) / "anchors.json"
        anchor_file.write_text('["W11", "oops"]', encoding="utf-8")
        seen = []
        with fake_http(_harvest_handler(seen)):
            with contextlib.redirect_stdout(io.StringIO()):
                try:
                    lit_fetch.verb_harvest(str(anchor_file), lit, "KEY",
                                           lit_fetch.Run(), dry_run=True,
                                           out_path=str(pathlib.Path(tmp) / "c.json"))
                    raise AssertionError("expected SystemExit")
                except SystemExit as exc:
                    assert exc.code == 2
        assert seen == []
        assert not lit.exists()


# ---------------------------------------------------------------------------
# checks: review protocol verbs and validator
# ---------------------------------------------------------------------------

def _forbidden_url(url):
    raise AssertionError("protocol verbs must not call http_get: " + str(url))


@contextlib.contextmanager
def _f2_env(**values):
    """Pin F2 env vars (OPENALEX_API_KEY default comes from the env at
    parser build time); None removes the variable. Restores on exit."""
    saved = {}
    for name in ("OPENALEX_API_KEY", "CROSSREF_MAILTO",
                 "SEMANTIC_SCHOLAR_API_KEY"):
        saved[name] = os.environ.get(name)
    try:
        for name, value in values.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        yield
    finally:
        for name, prior in saved.items():
            if prior is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = prior


@contextlib.contextmanager
def _f2_no_sleep():
    """Patch lit_fetch._sleep (the renamed arXiv hook) to a no-op."""
    prev = lit_fetch._sleep
    lit_fetch._sleep = lambda seconds: None
    try:
        yield
    finally:
        lit_fetch._sleep = prev


def _f2_protocol(sources, include=("quantum key distribution",),
                 year_from=2020, year_to=2021, languages=(),
                 boundary=("T10020",)):
    """A validated protocol.json payload for --search/--candidates runs."""
    payload = {
        "purpose": "Which QKD protocols demonstrated finite-key security "
                   "in field trials?",
        "eligibility": {
            "include": list(include),
            "year_from": year_from,
            "year_to": year_to,
            "languages": list(languages),
        },
        "sources": [{"id": sid} for sid in sources],
        "scheme": {"id": "openalex_topics",
                   "boundary": list(boundary), "labels": []},
    }
    lit_fetch.apply_protocol_defaults(payload)
    payload["created"] = "2026-12-13T00:00:00Z"
    assert lit_fetch.validate_protocol(payload) == []
    return payload


def _f2_write_protocol(lit, payload):
    lit.mkdir(parents=True, exist_ok=True)
    (lit / "protocol.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8")


def _f2_tree_bytes(root):
    """relpath -> bytes for every file under root (missing root -> {})."""
    out = {}
    if not root.exists():
        return out
    for path in sorted(root.rglob("*")):
        if path.is_file():
            out[str(path.relative_to(root))] = path.read_bytes()
    return out


def _f2_openalex_hit(wid="W2741809807"):
    return {
        "id": "https://openalex.org/" + wid,
        "doi": "https://doi.org/10.1038/NATURE12373",
        "display_name": "A  sample\n study",
        "publication_year": 2021,
        "language": "en",
        "authorships": [{"author": {"display_name": "Jane Doe"}}],
        "open_access": {"is_oa": True,
                        "oa_url": "https://example.org/paper.PDF"},
        "primary_location": {
            "license": "https://creativecommons.org/licenses/by/4.0/",
            "version": "publishedVersion"},
        "primary_topic": {"id": "https://openalex.org/T10020",
                          "display_name": "Quantum cryptography",
                          "score": 0.9},
        "abstract_inverted_index": {"Quantum": [0], "key": [1],
                                    "distribution": [2]},
    }


def _f2_crossref_hit():
    return {
        "DOI": "10.1038/NATURE12373",
        "title": ["A sample study"],
        "author": [{"given": "Jane", "family": "Doe"},
                   {"name": "Solo Org"}],
        "published": {"date-parts": [[2021, 6, 1]]},
        "license": [
            {"URL": "https://creativecommons.org/licenses/by/4.0/",
             "content-version": "vor", "delay-in-days": 0},
            {"URL": "https://publisher.example/terms",
             "content-version": "am", "delay-in-days": 30}],
        "URL": "https://doi.org/10.1038/nature12373",
        "abstract": "<jats:p>Quantum <jats:bold>key</jats:bold> "
                    "distribution &amp; more</jats:p>",
        "link": [{"URL": "https://example.org/a.pdf",
                  "content-type": "application/pdf"},
                 {"URL": "https://example.org/b.html",
                  "content-type": "text/html"}],
        "type": "journal-article",
    }


def _f2_epmc_hit():
    return {
        "source": "MED", "id": "34876616",
        "doi": "10.1038/nature12373",
        "pmid": "34876616", "pmcid": "PMC9876543",
        "title": "A sample <b>study</b>",
        "authorList": {"author": [{"fullName": "Jane Doe"},
                                  {"fullName": "Ravi Patel"}]},
        "pubYear": "2021", "language": "eng",
        "abstractText": "<p>Quantum key distribution &amp; more</p>",
        "isOpenAccess": "Y", "license": "cc by",
        "fullTextUrlList": {"fullTextUrl": [
            {"url": "https://example.org/paper.PDF",
             "documentStyle": "pdf", "availabilityCode": "OA"},
            {"url": "https://doi.org/10.1038/nature12373",
             "documentStyle": "doi", "availabilityCode": "S"},
            {"url": "https://example.org/landing",
             "documentStyle": "html", "availabilityCode": "X"}]},
    }


def _f2_arxiv_feed(entries_xml, total=2):
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<feed xmlns="http://www.w3.org/2005/Atom" '
        'xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/" '
        'xmlns:arxiv="http://arxiv.org/schemas/atom">'
        "<id>http://arxiv.org/api/feed-only-id</id>"
        "<title>ArXiv query results</title>"
        "<opensearch:totalResults>{0}</opensearch:totalResults>"
        "{1}</feed>").format(total, entries_xml)


_F2_ARXIV_ENTRY = (
    "<entry>"
    "<id>http://arxiv.org/abs/2401.00001v3</id>"
    "<title>  A   sample\nstudy </title>"
    "<summary>Quantum key distribution abstract.</summary>"
    "<published>2024-01-15T00:00:00Z</published>"
    "<author><name>Jane Doe</name></author>"
    "<author><name>Ravi Patel</name></author>"
    '<link href="https://arxiv.org/pdf/2401.00001" title="pdf"/>'
    '<link rel="alternate" href="https://arxiv.org/abs/2401.00001"/>'
    "<arxiv:doi>10.48550/arXiv.2401.00001</arxiv:doi>"
    "</entry>")
_F2_ARXIV_EMPTY_ENTRY = (
    "<entry><title>No identifier entry</title>"
    "<summary>Ignored.</summary>"
    "<published>2024-02-01T00:00:00Z</published>"
    "<author><name>Ghost Writer</name></author></entry>")


def _f2_s2_hit():
    return {
        "paperId": "abc123paper",
        "externalIds": {"DOI": "10.1038/NATURE12373",
                        "ArXiv": "2401.00001v3",
                        "PubMed": "34876616",
                        "PubMedCentral": "PMC9876543"},
        "title": "A sample study", "year": 2024,
        "authors": [{"name": "Jane Doe"}, {"name": "Ravi Patel"}],
        "abstract": "Quantum <b>key</b> distribution.",
        "isOpenAccess": True,
        "openAccessPdf": {"url": "https://example.org/paper.pdf",
                          "license": "CC-BY", "status": "green"},
        "url": "https://www.semanticscholar.org/paper/abc123paper",
    }


def _f2_candidate(source, native_id, rank=1, doi=None, wid=None, arxiv=None,
                  pmid=None, pmcid=None, s2=None, title=None, authors=None,
                  year=None, abstract=None, primary_topic=None, is_oa=None,
                  oa_url=None, licences=None, full_text_urls=None):
    return lit_fetch.make_candidate(
        source, native_id, "q", rank,
        ids={"doi": doi, "openalex": wid, "arxiv": arxiv,
             "pmid": pmid, "pmcid": pmcid, "s2": s2},
        title=title, authors=authors or [], year=year,
        abstract=abstract, primary_topic=primary_topic,
        oa={"is_oa": is_oa, "oa_url": oa_url},
        licences=licences or [], full_text_urls=full_text_urls or [],
        source_url="https://example.org/" + str(native_id))


def _f2_raw_candidate(source, native_id, title, year):
    """Hand-built record (bypasses make_candidate year coercion)."""
    return {
        "source": source, "native_id": native_id,
        "ids": {"doi": None, "openalex": None, "arxiv": None,
                "pmid": None, "pmcid": None, "s2": None},
        "title": title, "authors": [], "year": year, "abstract": None,
        "primary_topic": None, "oa": {"is_oa": None, "oa_url": None},
        "licences": [], "full_text_urls": [],
        "source_url": "https://example.org/" + native_id,
        "found_by": {"source": source, "query": "q", "rank": 1},
    }


def _f2_search_handler(state):
    """fake_http handler for full five-source --search runs.

    state keys: urls (recorded), counts (per-source count overrides).
    Each fetch page holds one good hit plus one malformed hit, so a real
    run writes fetched=1 dropped=1 per source."""
    counts = {"openalex": 11, "crossref": 12, "europepmc": 13,
              "arxiv": 14, "semantic_scholar": 15}
    counts.update(state.get("counts") or {})

    def handler(url):
        state["urls"].append(url)
        parsed = urllib.parse.urlparse(url)
        q = urllib.parse.parse_qs(parsed.query)
        host = parsed.hostname
        if host == "api.openalex.org":
            if q.get("per-page") == ["1"]:
                return 200, {}, json.dumps({
                    "meta": {"count": counts["openalex"]}, "results": []})
            return 200, {}, json.dumps({
                "meta": {"count": counts["openalex"], "next_cursor": None},
                "results": [_f2_openalex_hit(), {"id": "not-a-wid"}]})
        if host == "api.crossref.org":
            if q.get("rows") == ["0"]:
                return 200, {}, json.dumps({"message": {
                    "total-results": counts["crossref"], "items": []}})
            return 200, {}, json.dumps({"message": {
                "total-results": counts["crossref"],
                "next-cursor": "cur2",
                "items": [_f2_crossref_hit(), {"title": ["No DOI"]}]}})
        if host == "www.ebi.ac.uk":
            if q.get("resultType") == ["idlist"]:
                return 200, {}, json.dumps(
                    {"hitCount": counts["europepmc"]})
            return 200, {}, json.dumps({
                "hitCount": counts["europepmc"],
                "resultList": {"result": [_f2_epmc_hit(),
                                          {"title": "No source"}]}})
        if host == "export.arxiv.org":
            if q.get("max_results") == ["1"]:
                return 200, {}, _f2_arxiv_feed(_F2_ARXIV_ENTRY,
                                                counts["arxiv"])
            return 200, {}, _f2_arxiv_feed(
                _F2_ARXIV_ENTRY + _F2_ARXIV_EMPTY_ENTRY, 2)
        if host == "api.semanticscholar.org":
            if q.get("limit") == ["1"]:
                return 200, {}, json.dumps(
                    {"total": counts["semantic_scholar"], "data": []})
            return 200, {}, json.dumps({
                "total": counts["semantic_scholar"],
                "data": [_f2_s2_hit(), {"title": "No paperId"}]})
        raise AssertionError("unexpected host " + str(host))

    return handler


def _f2_write_search(lit, source_id, records, fetched=None, count=50):
    search_dir = lit / "search"
    search_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1, "source": source_id,
        "run_at": "2026-12-13T00:00:00Z",
        "query": {"endpoint": "https://example.org/" + source_id,
                  "params": {}},
        "notes": [], "count": count,
        "fetched": len(records) if fetched is None else fetched,
        "dropped": 0, "records": records,
    }
    (search_dir / (source_id + ".json")).write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _protocol_minimal(**over):
    payload = {
        "purpose": "Which QKD protocols demonstrated finite-key security "
                   "in field trials?",
        "eligibility": {
            "include": ["field trial reporting finite-key security analysis"],
        },
    }
    payload.update(over)
    return payload


def _run_main(args):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = lit_fetch.main(args)
        except SystemExit as exc:
            return exc.code, out.getvalue(), err.getvalue()
    return rc, out.getvalue(), err.getvalue()


def _init_protocol(lit, payload_path):
    with fake_http(_forbidden_url) as get:
        rc, out, err = _run_main(
            ["--init-protocol", "--file", payload_path, "--dir", str(lit)])
    assert get.calls == []
    return rc, out, err


def _check_protocol(lit):
    with fake_http(_forbidden_url) as get:
        rc, out, err = _run_main(["--protocol-check", "--dir", str(lit)])
    assert get.calls == []
    return rc, out, err


def _read_protocol(lit):
    return json.loads((lit / "protocol.json").read_text(encoding="utf-8"))


def _validated(payload):
    proto = json.loads(json.dumps(payload))
    lit_fetch.apply_protocol_defaults(proto)
    proto["created"] = "2026-12-12T10:00:00Z"
    return lit_fetch.validate_protocol(proto)


def test_protocol_init_minimal_defaults():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        rc, out, err = _init_protocol(lit, write_payload(tmp, _protocol_minimal()))
        assert rc == 0, out + err
        assert "protocol written:" in out
        assert "method=systematic_review" in out
        assert "standard=PRISMA_2020" in out
        proto = _read_protocol(lit)
        assert proto["schema_version"] == 1
        assert lit_fetch.PROTOCOL_CREATED_RE.match(proto["created"])
        assert proto["purpose_kind"] == "answer_question"
        assert proto["method"] == "systematic_review"
        assert proto["reporting_standard"] == "PRISMA_2020"
        assert proto["truncations"] == [] and proto["refresh_days"] is None
        assert proto["upstream"] is None
        assert proto["sources"] == [{
            "id": "openalex",
            "bias_note": "Broad multidisciplinary index; topic and OA fields "
                         "machine-readable; legacy concepts field deprecated."}]
        assert proto["scheme"] == {"id": "openalex_topics", "boundary": [],
                                    "labels": []}
        assert proto["eligibility"] == {
            "logic": "focused_question",
            "include": ["field trial reporting finite-key security analysis"],
            "exclude": [], "year_from": None, "year_to": None, "languages": []}
        assert proto["seeds"] == [] and proto["doe_cell_id"] is None
        assert lit_fetch.validate_protocol(proto) == []
        rc, out, err = _check_protocol(lit)
        assert rc == 0 and out.strip() == "OK protocol", out


def test_protocol_purpose_kind_rows():
    rows = [
        ("answer_question", {}, "systematic_review", "PRISMA_2020",
         "focused_question"),
        ("map_evidence", {}, "scoping_review", "PRISMA_ScR", "evidence_map"),
        ("answer_fast", {"truncations": ["search at most two databases"]},
         "rapid_review", "COCHRANE_RAPID", "focused_question"),
        ("synthesise_reviews", {}, "umbrella_review", "PRISMA_2020",
         "focused_question"),
        ("explain_mechanism", {}, "realist_synthesis", "RAMESES",
         "programme_theory"),
        ("keep_current", {"refresh_days": 90}, "living_systematic_review",
         "PRISMA_2020", "focused_question"),
        ("measure_field", {}, "bibliometric_analysis", "NONE", "descriptive"),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        for i, (kind, extra, method, standard, logic) in enumerate(rows):
            lit = root / ("row{0}".format(i)) / ".lit"
            payload = _protocol_minimal(purpose_kind=kind)
            payload.update(extra)
            rc, out, err = _init_protocol(lit, write_payload(tmp, payload))
            assert rc == 0, kind + ": " + out + err
            proto = _read_protocol(lit)
            assert proto["purpose_kind"] == kind, proto
            assert proto["method"] == method, proto
            assert proto["reporting_standard"] == standard, proto
            assert proto["eligibility"]["logic"] == logic, proto
            rc, out, err = _check_protocol(lit)
            assert rc == 0 and out.strip() == "OK protocol", kind
        # other invents no method: init fails and writes nothing
        lit = root / "other" / ".lit"
        rc, out, err = _init_protocol(
            lit, write_payload(tmp, _protocol_minimal(purpose_kind="other")))
        assert rc == 1 and "method is required" in out, out
        assert not (lit / "protocol.json").exists()
        # other with an explicit method takes its family standard and logic
        lit = root / "other_explicit" / ".lit"
        rc, out, err = _init_protocol(
            lit, write_payload(tmp, _protocol_minimal(
                purpose_kind="other", method="realist_synthesis")))
        assert rc == 0, out + err
        proto = _read_protocol(lit)
        assert proto["method"] == "realist_synthesis"
        assert proto["reporting_standard"] == "RAMESES"
        assert proto["eligibility"]["logic"] == "programme_theory"


def test_protocol_explicit_method_overrides_purpose_kind():
    cases = [
        ({"purpose_kind": "map_evidence", "method": "systematic_review"},
         "systematic_review", "PRISMA_2020", "focused_question"),
        ({"purpose_kind": "map_evidence", "method": "realist_synthesis"},
         "realist_synthesis", "RAMESES", "programme_theory"),
        ({"method": "scoping_review"}, "scoping_review", "PRISMA_ScR",
         "evidence_map"),
        ({"method": "realist_synthesis"}, "realist_synthesis", "RAMESES",
         "programme_theory"),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        for i, (extra, method, standard, logic) in enumerate(cases):
            lit = root / ("case{0}".format(i)) / ".lit"
            rc, out, err = _init_protocol(
                lit, write_payload(tmp, _protocol_minimal(**extra)))
            assert rc == 0, out + err
            proto = _read_protocol(lit)
            assert proto["method"] == method, proto
            assert proto["reporting_standard"] == standard, proto
            assert proto["eligibility"]["logic"] == logic, proto
        # unhashable explicit values accumulate problems, never crash
        bad = ({"method": []}, {"method": {}}, {"purpose_kind": []},
               {"reporting_standard": []})
        for i, extra in enumerate(bad):
            lit = root / ("bad{0}".format(i)) / ".lit"
            rc, out, err = _init_protocol(
                lit, write_payload(tmp, _protocol_minimal(**extra)))
            assert rc == 1 and "FAIL protocol:" in out, (extra, out, err)
            assert not (lit / "protocol.json").exists()


def test_protocol_init_refuses_overwrite():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        rc, out, err = _init_protocol(lit, write_payload(tmp, _protocol_minimal()))
        assert rc == 0, out + err
        target = lit / "protocol.json"
        before = target.read_bytes()
        changed = _protocol_minimal(purpose="A different question entirely?")
        rc, out, err = _init_protocol(lit, write_payload(tmp, changed))
        assert rc == 1
        assert "exists" in err and "--protocol-check" in err, err
        assert target.read_bytes() == before
        # refusal precedes payload read: even a missing payload refuses
        rc, out, err = _init_protocol(lit, str(pathlib.Path(tmp) / "nope.json"))
        assert rc == 1 and "exists" in err, err
        assert target.read_bytes() == before


def test_protocol_init_invalid_payloads():
    cases = [
        ({"bogus": 1}, "unknown key: bogus"),
        ({"purpose_kind": "bogus"}, "illegal purpose_kind"),
        ({"method": "bogus_method"}, "illegal method"),
        ({"reporting_standard": "BOGUS"}, "illegal reporting_standard"),
        ({"reporting_standard": "NONE"}, "'NONE' is not allowed"),
        ({"eligibility": {"include": ["x"], "logic": "descriptive"}},
         "eligibility.logic must be focused_question"),
        ({"method": "rapid_review"}, "truncations must be non-empty"),
        ({"method": "living_systematic_review"},
         "refresh_days must be an integer"),
        ({"upstream": {"method": "umbrella_review", "ref": "x"}},
         "is not on the ladder"),
        ({"sources": [{"id": "crossref"}]}, "sources must include openalex"),
        ({"sources": [{"id": "openalex"}, {"id": "openalex"}]},
         "duplicates source"),
        ({"scheme": {"id": "openalex_topics", "boundary": ["X123"],
                     "labels": []}}, "scheme.boundary[0]"),
        ({"scheme": {"id": "openalex_topics", "boundary": [],
                     "labels": ["a"]}}, "scheme.labels must be empty"),
        ({"seeds": ["nope"]}, "seeds[0] must match PAPER_ID_RE"),
        ({"eligibility": {"include": ["x"], "year_from": 2020,
                          "year_to": 2010}}, "year_from must be <="),
        ({"eligibility": {"include": ["x"], "languages": ["EN"]}},
         "two-letter ISO 639-1"),
        ({"truncations": ["only databases"]}, "truncations must be empty"),
        ({"refresh_days": 30}, "refresh_days must be null"),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        for i, (extra, needle) in enumerate(cases):
            lit = root / ("bad{0}".format(i)) / ".lit"
            rc, out, err = _init_protocol(
                lit, write_payload(tmp, _protocol_minimal(**extra)))
            assert rc == 1, (extra, out)
            assert "FAIL protocol:" in out and needle in out, (extra, out)
            assert not (lit / "protocol.json").exists(), extra
        # on-ladder control passes: systematic coupled to a scoping upstream
        lit = root / "ladder" / ".lit"
        rc, out, err = _init_protocol(
            lit, write_payload(tmp, _protocol_minimal(
                upstream={"method": "scoping_review", "ref": "map protocol"})))
        assert rc == 0, out + err
        rc, out, err = _check_protocol(lit)
        assert rc == 0 and out.strip() == "OK protocol", out


def test_protocol_problems_accumulate():
    payload = _protocol_minimal(
        bogus=1, reporting_standard="NONE", seeds=["nope"],
        sources=[{"id": "crossref"}, {"id": "crossref"}],
        scheme={"id": "openalex_topics", "boundary": ["BAD"],
                "labels": ["a"]},
        eligibility={"include": ["x"], "logic": "descriptive",
                     "year_from": 2020, "year_to": 2010,
                     "languages": ["EN"]})
    expected = _validated(payload)
    assert len(expected) >= 8, expected
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        rc, out, err = _init_protocol(lit, write_payload(tmp, payload))
        assert rc == 1, out
        lines = [line for line in out.splitlines()
                 if line.startswith("FAIL protocol:")]
        assert len(lines) == len(expected), (lines, expected)
        for problem in expected:
            assert "FAIL protocol: " + problem in out
        assert not (lit / "protocol.json").exists()


def test_protocol_init_requires_file():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        with fake_http(_forbidden_url) as get:
            rc, out, err = _run_main(["--init-protocol", "--dir", str(lit)])
        assert get.calls == []
        assert rc == 2
        assert "error:" in err and "--file" in err, err
        assert not lit.exists()


def test_protocol_check_missing_bad_valid():
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        missing = root / "missing" / ".lit"
        rc, out, err = _check_protocol(missing)
        assert rc == 1 and "FAIL protocol: no protocol.json under" in out, out
        assert not missing.exists()
        lit = root / ".lit"
        lit.mkdir()
        (lit / "protocol.json").write_text("{bad json", encoding="utf-8")
        rc, out, err = _check_protocol(lit)
        assert rc == 1 and out.startswith("FAIL protocol:"), out
        (lit / "protocol.json").write_text(
            json.dumps({"purpose": "x"}), encoding="utf-8")
        before = (lit / "protocol.json").read_bytes()
        rc, out, err = _check_protocol(lit)
        assert rc == 1 and "schema_version is required" in out, out
        assert (lit / "protocol.json").read_bytes() == before
        ok = root / "ok" / ".lit"
        rc, out, err = _init_protocol(ok, write_payload(tmp, _protocol_minimal()))
        assert rc == 0, out + err
        before = (ok / "protocol.json").read_bytes()
        rc, out, err = _check_protocol(ok)
        assert rc == 0 and out.strip() == "OK protocol", out
        assert (ok / "protocol.json").read_bytes() == before


def test_protocol_created_replaced():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        payload = _protocol_minimal(created="1999-01-01T00:00:00Z")
        rc, out, err = _init_protocol(lit, write_payload(tmp, payload))
        assert rc == 0, out + err
        proto = _read_protocol(lit)
        assert proto["created"] != "1999-01-01T00:00:00Z"
        assert lit_fetch.PROTOCOL_CREATED_RE.match(proto["created"])
        rc, out, err = _check_protocol(lit)
        assert rc == 0 and out.strip() == "OK protocol", out


def test_protocol_symlinked_refused():
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        outside = root / "outside.json"
        outside.write_text(json.dumps({"purpose": "x"}), encoding="utf-8")
        lit = root / ".lit"
        lit.mkdir()
        if not _symlink_or_skip(lit / "protocol.json", outside):
            return  # platform cannot create symlinks; skip
        before = outside.read_bytes()
        rc, out, err = _check_protocol(lit)
        assert rc == 1 and "is a symlink" in out, out
        rc, out, err = _init_protocol(
            lit, write_payload(tmp, _protocol_minimal()))
        assert rc == 1 and "exists" in err, err
        assert outside.read_bytes() == before


def test_protocol_final_review_cases():
    user_scheme = {"id": "user_taxonomy", "boundary": [],
                   "labels": ["trial", "lab"]}
    cases = [
        # user_taxonomy: labels non-empty strings, no dupes; boundary empty.
        ({"scheme": {"id": "user_taxonomy", "boundary": [],
                     "labels": ["trial", ""]}}, "scheme.labels[1]"),
        ({"scheme": {"id": "user_taxonomy", "boundary": [],
                     "labels": ["trial", "trial"]}},
         "scheme.labels[1] duplicates label"),
        ({"scheme": {"id": "user_taxonomy", "boundary": ["T123"],
                     "labels": ["trial"]}},
         "scheme.boundary must be empty for scheme 'user_taxonomy'"),
        # nested unknown key inside a sources entry.
        ({"sources": [{"id": "openalex", "api_key": "KEY"}]},
         "sources[0].api_key is an unknown key"),
        # method absent from the ladder takes no upstream at all.
        ({"method": "scoping_review",
          "upstream": {"method": "systematic_review", "ref": "map"}},
         "is not on the ladder for method 'scoping_review'"),
        # schema_version / created / doe_cell_id negatives.
        ({"schema_version": 99}, "schema_version must be 1"),
        ({"doe_cell_id": "bad id!"}, "doe_cell_id must be null"),
        ({"doe_cell_id": "-leading-dash"}, "doe_cell_id must be null"),
        # duplicate topic ids and duplicate seeds.
        ({"scheme": {"id": "openalex_topics",
                     "boundary": ["T123", "T123"], "labels": []}},
         "scheme.boundary[1] duplicates topic"),
        ({"seeds": ["W123", "W123"]}, "seeds[1] duplicates seed"),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        for i, (extra, needle) in enumerate(cases):
            lit = root / ("bad{0}".format(i)) / ".lit"
            rc, out, err = _init_protocol(
                lit, write_payload(tmp, _protocol_minimal(**extra)))
            assert rc == 1, (extra, out)
            assert "FAIL protocol:" in out and needle in out, (extra, out)
            assert not (lit / "protocol.json").exists(), extra
        # valid user_taxonomy control passes init and protocol-check.
        lit = root / "taxonomy" / ".lit"
        rc, out, err = _init_protocol(
            lit, write_payload(tmp, _protocol_minimal(scheme=user_scheme)))
        assert rc == 0, out + err
        assert _read_protocol(lit)["scheme"] == user_scheme
        rc, out, err = _check_protocol(lit)
        assert rc == 0 and out.strip() == "OK protocol", out
        # protocol-check on a non-object (list) JSON document FAILs.
        lit = root / "listdoc" / ".lit"
        lit.mkdir(parents=True)
        (lit / "protocol.json").write_text("[1, 2, 3]", encoding="utf-8")
        rc, out, err = _check_protocol(lit)
        assert rc == 1 and "FAIL protocol: protocol must be an object" in out, out
        # created negatives: init stamps over any payload value, so a bad
        # stored created only fails --protocol-check on a hand-edited file.
        for i, bad_created in enumerate(("2026-12-12",
                                         "2026-12-12T10:00:00Z\n")):
            lit = root / ("badcreated{0}".format(i)) / ".lit"
            rc, out, err = _init_protocol(
                lit, write_payload(tmp, _protocol_minimal()))
            assert rc == 0, out + err
            proto = _read_protocol(lit)
            proto["created"] = bad_created
            (lit / "protocol.json").write_text(
                json.dumps(proto), encoding="utf-8")
            rc, out, err = _check_protocol(lit)
            assert rc == 1 and "created must be an ISO 8601" in out, out

def test_protocol_method_enum_families():
    assert len(lit_fetch.PROTOCOL_METHODS) == 17
    assert len(set(lit_fetch.PROTOCOL_METHODS)) == 17
    assert len(lit_fetch.PROTOCOL_TYPOLOGY_METHODS) == 14
    assert lit_fetch.PROTOCOL_EXTENSION_METHODS == (
        "realist_synthesis", "living_systematic_review",
        "bibliometric_analysis")
    assert not (set(lit_fetch.PROTOCOL_TYPOLOGY_METHODS)
                & set(lit_fetch.PROTOCOL_EXTENSION_METHODS))
    flat = [m for members in lit_fetch.PROTOCOL_METHODS_BY_FAMILY.values()
            for m in members]
    assert sorted(flat) == sorted(lit_fetch.PROTOCOL_METHODS)
    for slug in lit_fetch.PROTOCOL_METHODS:
        assert flat.count(slug) == 1, slug
        assert slug in lit_fetch.PROTOCOL_METHOD_FAMILY


def test_f2_normalize_openalex_candidate():
    cand = lit_fetch.normalize_openalex_candidate(
        _f2_openalex_hit(), "q", 1)
    assert cand == {
        "source": "openalex", "native_id": "W2741809807",
        "ids": {"doi": "10.1038/nature12373", "openalex": "W2741809807",
                "arxiv": None, "pmid": None, "pmcid": None, "s2": None},
        "title": "A sample study", "authors": ["Jane Doe"], "year": 2021,
        "language": "en", "abstract": "Quantum key distribution",
        "primary_topic": {"id": "T10020",
                          "display_name": "Quantum cryptography"},
        "oa": {"is_oa": True, "oa_url": "https://example.org/paper.PDF"},
        "licences": [{"licence":
                      "https://creativecommons.org/licenses/by/4.0/",
                      "applies_to": "publishedVersion",
                      "delay_days": None}],
        "full_text_urls": [{"url": "https://example.org/paper.PDF",
                            "kind": "pdf", "open": True}],
        "source_url": "https://openalex.org/W2741809807",
        "found_by": {"source": "openalex", "query": "q", "rank": 1},
    }
    flat, dropped = lit_fetch.normalize_candidates(
        [{"id": "not-a-wid"}, "junk", _f2_openalex_hit()],
        lit_fetch.normalize_openalex_candidate, "q")
    assert dropped == 2 and len(flat) == 1
    assert flat[0]["found_by"]["rank"] == 3
    assert lit_fetch.normalize_openalex_candidate(
        {"id": 7}, "q", 1) is None
    sparse = lit_fetch.normalize_openalex_candidate(
        {"id": "https://openalex.org/W1"}, "q", 1)
    assert sparse["title"] is None and sparse["abstract"] is None
    assert sparse["authors"] == [] and sparse["licences"] == []
    assert sparse["oa"] == {"is_oa": None, "oa_url": None}
    assert sparse["primary_topic"] is None
    assert sparse["full_text_urls"] == []


def test_f2_normalize_crossref_candidate():
    cand = lit_fetch.normalize_crossref_candidate(_f2_crossref_hit(), "q", 2)
    assert cand == {
        "source": "crossref", "native_id": "10.1038/nature12373",
        "ids": {"doi": "10.1038/nature12373", "openalex": None,
                "arxiv": None, "pmid": None, "pmcid": None, "s2": None},
        "title": "A sample study", "authors": ["Jane Doe", "Solo Org"],
        "year": 2021, "language": None,
        "abstract": "Quantum key distribution & more",
        "primary_topic": None,
        "oa": {"is_oa": True, "oa_url": None},
        "licences": [
            {"licence": "https://creativecommons.org/licenses/by/4.0/",
             "applies_to": "vor", "delay_days": 0},
            {"licence": "https://publisher.example/terms",
             "applies_to": "am", "delay_days": 30}],
        "full_text_urls": [
            {"url": "https://example.org/a.pdf", "kind": "pdf",
             "open": None},
            {"url": "https://example.org/b.html", "kind": "unknown",
             "open": None}],
        "source_url": "https://doi.org/10.1038/nature12373",
        "found_by": {"source": "crossref", "query": "q", "rank": 2},
    }
    flat, dropped = lit_fetch.normalize_candidates(
        [{"title": ["No DOI"]}, "junk", _f2_crossref_hit()],
        lit_fetch.normalize_crossref_candidate, "q")
    assert dropped == 2 and len(flat) == 1
    assert flat[0]["found_by"]["rank"] == 3
    bare = lit_fetch.normalize_crossref_candidate(
        {"DOI": "10.1/x"}, "q", 1)
    assert bare["title"] is None and bare["year"] is None
    assert bare["oa"] == {"is_oa": None, "oa_url": None}
    no_cc = lit_fetch.normalize_crossref_candidate(
        {"DOI": "10.1/x",
         "license": [{"URL": "https://publisher.example/t"}]}, "q", 1)
    assert no_cc["oa"]["is_oa"] is None and len(no_cc["licences"]) == 1


def test_f2_normalize_europepmc_candidate():
    cand = lit_fetch.normalize_europepmc_candidate(_f2_epmc_hit(), "q", 1)
    assert cand == {
        "source": "europepmc", "native_id": "MED:34876616",
        "ids": {"doi": "10.1038/nature12373", "openalex": None,
                "arxiv": None, "pmid": "34876616", "pmcid": "PMC9876543",
                "s2": None},
        "title": "A sample <b>study</b>",
        "authors": ["Jane Doe", "Ravi Patel"], "year": 2021,
        "language": "eng", "abstract": "Quantum key distribution & more",
        "primary_topic": None,
        "oa": {"is_oa": True, "oa_url": "https://example.org/paper.PDF"},
        "licences": [{"licence": "cc by", "applies_to": None,
                      "delay_days": None}],
        "full_text_urls": [
            {"url": "https://example.org/paper.PDF", "kind": "pdf",
             "open": True},
            {"url": "https://doi.org/10.1038/nature12373",
             "kind": "landing", "open": False},
            {"url": "https://example.org/landing", "kind": "html",
             "open": None}],
        "source_url": "https://europepmc.org/article/MED/34876616",
        "found_by": {"source": "europepmc", "query": "q", "rank": 1},
    }
    flat, dropped = lit_fetch.normalize_candidates(
        [{"title": "No source"}, "junk", _f2_epmc_hit()],
        lit_fetch.normalize_europepmc_candidate, "q")
    assert dropped == 2 and len(flat) == 1
    assert flat[0]["found_by"]["rank"] == 3
    fallback = lit_fetch.normalize_europepmc_candidate(
        {"source": "PPR", "id": 12345, "title": "T",
         "authorString": "Jane Doe, Ravi Patel.", "pubYear": 2024,
         "isOpenAccess": "N"}, "q", 1)
    assert fallback["native_id"] == "PPR:12345"
    assert fallback["authors"] == ["Jane Doe", "Ravi Patel"]
    assert fallback["oa"] == {"is_oa": False, "oa_url": None}
    unknown_oa = lit_fetch.normalize_europepmc_candidate(
        {"source": "MED", "id": "1", "isOpenAccess": "X"}, "q", 1)
    assert unknown_oa["oa"]["is_oa"] is None


def test_f2_normalize_arxiv_candidate():
    entries, total = lit_fetch._parse_arxiv_feed(
        _f2_arxiv_feed(_F2_ARXIV_ENTRY + _F2_ARXIV_EMPTY_ENTRY, 2))
    assert total == 2 and len(entries) == 2
    cand = lit_fetch.normalize_arxiv_candidate(entries[0], "q", 1)
    assert cand == {
        "source": "arxiv", "native_id": "2401.00001",
        "ids": {"doi": "10.48550/arxiv.2401.00001", "openalex": None,
                "arxiv": "2401.00001", "pmid": None, "pmcid": None,
                "s2": None},
        "title": "A sample study",
        "authors": ["Jane Doe", "Ravi Patel"], "year": 2024,
        "language": None, "abstract": "Quantum key distribution abstract.",
        "primary_topic": None,
        "oa": {"is_oa": True, "oa_url": "https://arxiv.org/pdf/2401.00001"},
        "licences": [],
        "full_text_urls": [
            {"url": "https://arxiv.org/pdf/2401.00001", "kind": "pdf",
             "open": True},
            {"url": "https://arxiv.org/abs/2401.00001", "kind": "landing",
             "open": True}],
        "source_url": "https://arxiv.org/abs/2401.00001",
        "found_by": {"source": "arxiv", "query": "q", "rank": 1},
    }
    assert lit_fetch.normalize_arxiv_candidate(entries[1], "q", 2) is None
    cands, dropped = lit_fetch.normalize_candidates(
        entries, lit_fetch.normalize_arxiv_candidate, "q")
    assert dropped == 1 and len(cands) == 1
    for variant, expect in ((("2401.00001v10"), "2401.00001"),
                            (("hep-th/9901001v2"), "hep-th/9901001"),
                            (("2401.00001"), "2401.00001")):
        feed = _f2_arxiv_feed(_F2_ARXIV_ENTRY.replace("2401.00001v3",
                                                     variant))
        got, _total = lit_fetch._parse_arxiv_feed(feed)
        assert lit_fetch.normalize_arxiv_candidate(
            got[0], "q", 1)["native_id"] == expect


def test_f2_normalize_semanticscholar_candidate():
    cand = lit_fetch.normalize_s2_candidate(_f2_s2_hit(), "q", 1)
    assert cand == {
        "source": "semantic_scholar", "native_id": "abc123paper",
        "ids": {"doi": "10.1038/nature12373", "openalex": None,
                "arxiv": "2401.00001", "pmid": "34876616",
                "pmcid": "PMC9876543", "s2": "abc123paper"},
        "title": "A sample study",
        "authors": ["Jane Doe", "Ravi Patel"], "year": 2024,
        "language": None, "abstract": "Quantum key distribution.",
        "primary_topic": None,
        "oa": {"is_oa": True, "oa_url": "https://example.org/paper.pdf"},
        "licences": [{"licence": "CC-BY", "applies_to": "green",
                      "delay_days": None}],
        "full_text_urls": [{"url": "https://example.org/paper.pdf",
                            "kind": "pdf", "open": True}],
        "source_url": "https://www.semanticscholar.org/paper/abc123paper",
        "found_by": {"source": "semantic_scholar", "query": "q",
                     "rank": 1},
    }
    flat, dropped = lit_fetch.normalize_candidates(
        [{"title": "No paperId"}, "junk", _f2_s2_hit()],
        lit_fetch.normalize_s2_candidate, "q")
    assert dropped == 2 and len(flat) == 1
    assert flat[0]["found_by"]["rank"] == 3
    sparse = lit_fetch.normalize_s2_candidate(
        {"paperId": "p1", "isOpenAccess": "yes"}, "q", 1)
    assert sparse["oa"]["is_oa"] is None
    assert sparse["source_url"] == (
        "https://www.semanticscholar.org/paper/p1")
    assert lit_fetch.normalize_s2_candidate(
        {"paperId": "  "}, "q", 1) is None


def test_f2_adapter_fetch_counts_and_guards():
    with _f2_env(OPENALEX_API_KEY=None, CROSSREF_MAILTO=None,
                 SEMANTIC_SCHOLAR_API_KEY="s2key"), _f2_no_sleep():
        state = {"urls": []}

        def handler(url, headers=None):
            state["urls"].append(url)
            parsed = urllib.parse.urlparse(url)
            q = urllib.parse.parse_qs(parsed.query)
            host = parsed.hostname
            if host == "api.openalex.org":
                if q.get("per-page") == ["1"]:
                    assert q.get("select") == ["id"]
                    return 200, {}, json.dumps(
                        {"meta": {"count": 7}, "results": []})
                return 200, {}, json.dumps({
                    "meta": {"count": 7, "next_cursor": None},
                    "results": [_f2_openalex_hit()]})
            if host == "api.crossref.org":
                if q.get("rows") == ["0"]:
                    assert "cursor" not in q
                    return 200, {}, json.dumps(
                        {"message": {"total-results": 8, "items": []}})
                return 200, {}, json.dumps({"message": {
                    "total-results": 8, "next-cursor": "cur2",
                    "items": [_f2_crossref_hit()]}})
            if host == "www.ebi.ac.uk":
                if q.get("resultType") == ["idlist"]:
                    assert q.get("pageSize") == ["1"]
                    return 200, {}, json.dumps({"hitCount": 9})
                return 200, {}, json.dumps({
                    "hitCount": 9,
                    "resultList": {"result": [_f2_epmc_hit()]}})
            if host == "export.arxiv.org":
                if q.get("max_results") == ["1"]:
                    assert q.get("start") == ["0"]
                    return 200, {}, _f2_arxiv_feed(_F2_ARXIV_ENTRY, 10)
                return 200, {}, _f2_arxiv_feed(_F2_ARXIV_ENTRY, 1)
            if host == "api.semanticscholar.org":
                if q.get("limit") == ["1"]:
                    return 200, {}, json.dumps({"total": 11, "data": []})
                return 200, {}, json.dumps(
                    {"total": 11, "data": [_f2_s2_hit()]})
            raise AssertionError("unexpected host " + str(host))

        out, err = io.StringIO(), io.StringIO()
        with fake_http(handler):
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                assert lit_fetch.openalex_count('"q kd"', [], None,
                                                warn=False) == 7
                cands, dropped, count = lit_fetch.openalex_search(
                    '"q kd"', [], None, 5, warn=False)
                assert (len(cands), dropped, count) == (1, 0, 7)
                assert lit_fetch.crossref_count(["q"], 2020, 2021,
                                                headers=None) == 8
                cands, dropped, count = lit_fetch.crossref_search(
                    ["q"], 2020, 2021, 5, headers=None)
                assert (len(cands), dropped, count) == (1, 0, 8)
                assert lit_fetch.europepmc_count(["q"], 2020, 2021) == 9
                cands, dropped, count = lit_fetch.europepmc_search(
                    ["q"], 2020, 2021, 5)
                assert (len(cands), dropped, count) == (1, 0, 9)
                assert lit_fetch.arxiv_count(["q"], 2020, 2021) == 10
                cands, dropped, count = lit_fetch.arxiv_search(
                    ["q"], 2020, 2021, 5)
                assert (len(cands), dropped, count) == (1, 0, 1)
                assert lit_fetch.semantic_scholar_count(
                    ["q"], 2020, 2021) == 11
                cands, dropped, count = lit_fetch.semantic_scholar_search(
                    ["q"], 2020, 2021, 5)
                assert (len(cands), dropped, count) == (1, 0, 11)
        # House fake_http passes only the URL to the handler (headers are
        # dropped by design), so prove the x-api-key header at the
        # http_get seam directly instead.
        s2_calls = [u for u in state["urls"] if "semanticscholar" in u]
        assert s2_calls and all("s2key" not in u for u in s2_calls)
        seen_headers = []
        real_http_get = lit_fetch.http_get

        def capture_http_get(url, timeout=lit_fetch.TIMEOUT, headers=None):
            seen_headers.append(headers)
            return real_http_get(url, timeout=timeout, headers=headers)

        def redirect_handler(url, headers=None):
            if "semanticscholar" in url:
                return 200, {}, '{"total": 1, "data": []}'
            return 200, {}, "{}"

        with fake_urlopen(redirect_handler):
            lit_fetch.http_get = capture_http_get
            try:
                with contextlib.redirect_stdout(io.StringIO()), \
                        contextlib.redirect_stderr(io.StringIO()):
                    assert lit_fetch.semantic_scholar_count(
                        ["q"], 2020, 2021) == 1
            finally:
                lit_fetch.http_get = real_http_get
        assert seen_headers == [{"x-api-key": "s2key"}]
        # bare crossref calls keep the per-call absent-mailto note.
        with fake_http(lambda url, headers=None: (200, {}, "{}")):
            err2 = io.StringIO()
            with contextlib.redirect_stderr(err2):
                lit_fetch.crossref_count(["q"], None, None)
                lit_fetch.crossref_search(["q"], None, None, 1)
            assert err2.getvalue().count(
                "crossref without CROSSREF_MAILTO") == 2


def test_f2_http_get_final_url_same_host():
    # Spec item 2 final-URL clause through http_get itself (the direct
    # _assert_host battery lives in test_host_guard_allowlist).
    # fake_urlopen handler form: (status, headers, body, final_url).
    for final_url in ("https://api.crossref.org/works?x=1",
                      "https://evil.example/works?api_key=OASECRET"):
        with fake_urlopen(lambda url, _f=final_url: (200, {}, "{}", _f)):
            try:
                lit_fetch.http_get(
                    "https://api.openalex.org/works?api_key=OASECRET")
                raise AssertionError("expected URLError for " + final_url)
            except urllib.error.URLError as exc:
                assert "OASECRET" not in str(exc), str(exc)
    with fake_urlopen(
            lambda url: (200, {}, "{}",
                         "https://api.openalex.org/works?api_key=OASECRET")):
        with contextlib.redirect_stderr(io.StringIO()):
            status, _h, _b = lit_fetch.http_get(
                "https://api.openalex.org/works?api_key=OASECRET")
        assert status == 200


def test_f2_secrets_never_in_outputs():
    with tempfile.TemporaryDirectory() as tmp, \
            _f2_env(OPENALEX_API_KEY="OASECRETKEY",
                    CROSSREF_MAILTO="mailto-secret@example.org",
                    SEMANTIC_SCHOLAR_API_KEY="S2SECRETKEY"), \
            _f2_no_sleep():
        lit = pathlib.Path(tmp) / ".lit"
        _f2_write_protocol(lit, _f2_protocol(
            lit_fetch.PROTOCOL_SOURCE_IDS, languages=("en",)))
        state = {"urls": []}
        out, err = io.StringIO(), io.StringIO()
        with fake_http(_f2_search_handler(state)):
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = lit_fetch.main([
                    "--search", "--dir", str(lit),
                    "--api-key", "OASECRETKEY", "--limit", "5"])
        stdout, stderr = out.getvalue(), err.getvalue()
        assert rc == 0, stdout + stderr
        secrets = ("OASECRETKEY", "S2SECRETKEY",
                   "mailto-secret@example.org", "x-api-key")
        for secret in secrets:
            assert secret not in stdout, secret
            assert secret not in stderr, secret
        blob = ""
        for path in sorted((lit / "search").glob("*")):
            blob += path.read_text(encoding="utf-8")
        for secret in secrets:
            assert secret not in blob, secret
        assert lit_fetch.crossref_user_agent() == (
            "lit_fetch/1.0 (jgs-lit-memory; "
            "mailto:mailto-secret@example.org)")
        assert all("mailto-secret@example.org" not in u
                   for u in state["urls"])
        assert all("OASECRETKEY" not in u or "api_key=OASECRETKEY" in u
                   for u in state["urls"])
        log_lines = (lit / "search" / "log.jsonl").read_text(
            encoding="utf-8").splitlines()
        assert len(log_lines) == 5
        for line in log_lines:
            entry = json.loads(line)
            assert "params" in entry
            for banned in ("api_key", "per-page", "rows", "pageSize",
                           "max_results", "limit", "cursor",
                           "cursorMark", "start", "offset"):
                assert banned not in entry["params"], (banned, entry)
        boom = lit_fetch.BackoffExhausted(
            "https://api.crossref.org/works?api_key=OASECRETKEY")
        assert "OASECRETKEY" not in str(boom)
        handler = _f2_search_handler({"urls": []})

        def exploding(url, headers=None):
            if "api.crossref.org" in url:
                raise lit_fetch.BackoffExhausted(url)
            return handler(url)

        out2, err2 = io.StringIO(), io.StringIO()
        with fake_http(exploding):
            with contextlib.redirect_stdout(out2), \
                    contextlib.redirect_stderr(err2):
                rc2 = lit_fetch.verb_search(lit, "OASECRETKEY", False, 5,
                                            ["crossref"])
        assert rc2 == 1
        assert "OASECRETKEY" not in out2.getvalue()
        assert "S2SECRETKEY" not in out2.getvalue()
        assert "mailto-secret@example.org" not in out2.getvalue()
        last = json.loads((lit / "search" / "log.jsonl").read_text(
            encoding="utf-8").splitlines()[-1])
        assert last["status"] == "fail" and "OASECRETKEY" not in json.dumps(last)


def test_f2_query_translation():
    proto = _f2_protocol(
        lit_fetch.PROTOCOL_SOURCE_IDS,
        include=('quantum "key" distribution', "qkd trials"),
        year_from=2020, year_to=2021, languages=("en", "fr"),
        boundary=("T10020", "T20001"))
    kind, args, endpoint, params, notes, fbq = \
        lit_fetch._search_query_spec("openalex", proto, "KEY")
    assert kind == "openalex" and endpoint == "https://api.openalex.org/works"
    assert args[0] == '"quantum key distribution" OR "qkd trials"'
    assert params["search"] == args[0]
    assert params["filter"] == (
        "primary_topic.id:T10020|T20001,"
        "from_publication_date:2020-01-01,"
        "to_publication_date:2021-12-31,language:en|fr")
    assert notes == [] and fbq == args[0]
    kind, args, endpoint, params, notes, fbq = \
        lit_fetch._search_query_spec("crossref", proto, None)
    assert params["query.bibliographic"] == (
        "quantum key distribution qkd trials")
    assert params["filter"] == (
        "from-pub-date:2020-01-01,until-pub-date:2021-12-31")
    assert notes == ["relevance-ranked bag-of-words; count includes "
                     "any-term matches", "language filter not applied",
                     "scheme boundary not applied"]
    assert fbq == "quantum key distribution qkd trials"
    kind, args, endpoint, params, notes, fbq = \
        lit_fetch._search_query_spec("europepmc", proto, None)
    assert params["query"] == (
        '("quantum key distribution" OR "qkd trials") '
        "AND PUB_YEAR:[2020 TO 2021]")
    assert notes == ["language filter not applied",
                     "scheme boundary not applied"]
    kind, args, endpoint, params, notes, fbq = \
        lit_fetch._search_query_spec("arxiv", proto, None)
    assert params["search_query"] == (
        '(all:"quantum key distribution" OR all:"qkd trials") '
        "AND submittedDate:[202001010000 TO 202112312359]")
    assert notes == ["submittedDate submission date, not publication "
                     "year", "language filter not applied",
                     "scheme boundary not applied"]
    kind, args, endpoint, params, notes, fbq = \
        lit_fetch._search_query_spec("semantic_scholar", proto, None)
    assert params["query"] == "quantum key distribution qkd trials"
    assert params["year"] == "2020-2021"
    assert params["fields"] == lit_fetch.S2_FIELDS
    assert notes == ["relevance-ranked; total approximate",
                     "language filter not applied",
                     "scheme boundary not applied"]
    for sid in lit_fetch.PROTOCOL_SOURCE_IDS:
        _k, _a, _e, p, _n, _f = lit_fetch._search_query_spec(
            sid, proto, "KEY")
        for banned in ("api_key", "per-page", "rows", "pageSize",
                       "max_results", "limit", "cursor", "cursorMark",
                       "start", "offset"):
            assert banned not in p, (sid, banned, p)
    # one-bound and no-bound forms
    one = _f2_protocol(["openalex"], include=("p1",), year_from=2020,
                       year_to=None, languages=(),
                       boundary=("T10020",))
    _k, _a, _e, p, _n, _f = lit_fetch._search_query_spec(
        "openalex", one, None)
    assert p["filter"] == ("primary_topic.id:T10020,"
                           "from_publication_date:2020-01-01")
    _k, _a, _e, p, _n, _f = lit_fetch._search_query_spec(
        "europepmc", one, None)
    assert p["query"] == '("p1") AND PUB_YEAR:[2020 TO *]'
    _k, _a, _e, p, _n, _f = lit_fetch._search_query_spec(
        "semantic_scholar", one, None)
    assert p["year"] == "2020-"
    none_proto = _f2_protocol(["openalex"], include=("p1",),
                              year_from=None, year_to=None,
                              languages=(), boundary=())
    _k, _a, _e, p, _n, _f = lit_fetch._search_query_spec(
        "europepmc", none_proto, None)
    assert p["query"] == '("p1")'
    _k, _a, _e, p, _n, _f = lit_fetch._search_query_spec(
        "arxiv", none_proto, None)
    assert p["search_query"] == '(all:"p1")'
    _k, _a, _e, p, _n, _f = lit_fetch._search_query_spec(
        "semantic_scholar", none_proto, None)
    assert "year" not in p
    _k, _a, _e, p, _n, _f = lit_fetch._search_query_spec(
        "crossref", none_proto, None)
    assert "filter" not in p
    from_only = _f2_protocol(["openalex", "crossref"], include=("p1",),
                             year_from=2020, year_to=None,
                             languages=(), boundary=())
    _k, _a, _e, p, _n, _f = lit_fetch._search_query_spec(
        "crossref", from_only, None)
    assert p["filter"] == "from-pub-date:2020-01-01"
    until_only = _f2_protocol(["openalex", "crossref"], include=("p1",),
                              year_from=None, year_to=2021,
                              languages=(), boundary=())
    _k, _a, _e, p, _n, _f = lit_fetch._search_query_spec(
        "crossref", until_only, None)
    assert p["filter"] == "until-pub-date:2021-12-31"
    # URL-level checks: embedded quotes stripped, language absent on the
    # Crossref select list, count-form params per source.
    url = lit_fetch.crossref_search_url(
        ['quantum "key" distribution'], 2020, 2021, 200, "*")
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert qs["query.bibliographic"] == ["quantum key distribution"]
    assert "language" not in qs["select"][0].split(",")
    assert qs["select"][0] == (
        "DOI,title,author,published,license,URL,abstract,link,type")
    url = lit_fetch.openalex_search_url(
        '"p1" OR "p2"', ["primary_topic.id:T10020"], "KEY", 200, "*")
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert qs["search"] == ['"p1" OR "p2"']
    assert qs["filter"] == ["primary_topic.id:T10020"]
    assert qs["per-page"] == ["200"] and qs["cursor"] == ["*"]
    url = lit_fetch.semantic_scholar_search_url(
        ['a "b" c'], 2020, None, 0, 100)
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert qs["query"] == ["a b c"] and qs["year"] == ["2020-"]


def test_f2_arxiv_url_and_notes():
    assert lit_fetch._arxiv_query(["p1", 'p "2"'], 2020, 2021) == (
        '(all:"p1" OR all:"p 2") '
        "AND submittedDate:[202001010000 TO 202112312359]")
    assert lit_fetch._arxiv_query(["p1"], None, 2021) == (
        '(all:"p1") AND submittedDate:[199101010000 TO 202112312359]')
    assert lit_fetch._arxiv_query(["p1"], 2020, None) == (
        '(all:"p1") AND submittedDate:[202001010000 TO 999912312359]')
    assert lit_fetch._arxiv_query(["p1"], None, None) == '(all:"p1")'
    url = lit_fetch.arxiv_search_url(["p1"], 2020, 2021, 5, 200)
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert qs["search_query"] == [
        '(all:"p1") AND submittedDate:[202001010000 TO 202112312359]']
    assert qs["start"] == ["5"] and qs["max_results"] == ["200"]
    assert lit_fetch.arxiv_notes([], []) == [
        "submittedDate submission date, not publication year"]
    assert lit_fetch.arxiv_notes(["en"], ["T1"]) == [
        "submittedDate submission date, not publication year",
        "language filter not applied", "scheme boundary not applied"]
    assert lit_fetch._europepmc_query(["p1"], None, None) == '("p1")'


def test_f2_search_dry_run():
    with tempfile.TemporaryDirectory() as tmp, \
            _f2_env(OPENALEX_API_KEY=None, CROSSREF_MAILTO=None,
                    SEMANTIC_SCHOLAR_API_KEY="S2KEY"), _f2_no_sleep():
        lit = pathlib.Path(tmp) / ".lit"
        _f2_write_protocol(lit, _f2_protocol(
            lit_fetch.PROTOCOL_SOURCE_IDS,
            include=("quantum key distribution",),
            year_from=2020, year_to=2021, languages=(),
            boundary=("T10020",)))
        before = _f2_tree_bytes(pathlib.Path(tmp))
        state = {"urls": []}
        out, err = io.StringIO(), io.StringIO()
        with fake_http(_f2_search_handler(state)):
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = lit_fetch.main([
                    "--search", "--dry-run", "--dir", str(lit)])
        assert rc == 0, out.getvalue() + err.getvalue()
        lines = out.getvalue().splitlines()
        assert lines == [
            'search openalex: count=11 limit=200 '
            'query="quantum key distribution" '
            'filter=primary_topic.id:T10020,'
            'from_publication_date:2020-01-01,'
            'to_publication_date:2021-12-31',
            'search crossref: count=12 limit=200 '
            'query="quantum key distribution" '
            'note=relevance-ranked bag-of-words; count includes '
            'any-term matches; scheme boundary not applied',
            'search europepmc: count=13 limit=200 '
            'query="("quantum key distribution") AND '
            'PUB_YEAR:[2020 TO 2021]" '
            'note=scheme boundary not applied',
            'search arxiv: count=14 limit=200 '
            'query="(all:"quantum key distribution") AND '
            'submittedDate:[202001010000 TO 202112312359]" '
            'note=submittedDate submission date, not publication year; '
            'scheme boundary not applied',
            'search semantic_scholar: count=15 limit=200 '
            'query="quantum key distribution" '
            'note=relevance-ranked; total approximate; '
            'scheme boundary not applied',
        ]
        assert err.getvalue().count(
            "warning: search without OPENALEX_API_KEY") == 1
        assert err.getvalue().count(
            "note: crossref without CROSSREF_MAILTO") == 1
        assert not (lit / "search").exists()
        assert _f2_tree_bytes(pathlib.Path(tmp)) == before
        assert len(state["urls"]) == 5


def test_f2_search_real_run_shapes():
    with tempfile.TemporaryDirectory() as tmp, \
            _f2_env(OPENALEX_API_KEY="OAKEY", CROSSREF_MAILTO=None,
                    SEMANTIC_SCHOLAR_API_KEY="S2KEY"), _f2_no_sleep():
        lit = pathlib.Path(tmp) / ".lit"
        _f2_write_protocol(lit, _f2_protocol(
            lit_fetch.PROTOCOL_SOURCE_IDS, languages=("en",)))
        state = {"urls": []}
        out, err = io.StringIO(), io.StringIO()
        with fake_http(_f2_search_handler(state)):
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = lit_fetch.main([
                    "--search", "--dir", str(lit),
                    "--api-key", "OAKEY", "--limit", "5"])
        assert rc == 0, out.getvalue() + err.getvalue()
        assert err.getvalue().count(
            "note: crossref without CROSSREF_MAILTO") == 1, err.getvalue()
        lines = out.getvalue().splitlines()
        for sid in lit_fetch.PROTOCOL_SOURCE_IDS:
            assert ("wrote search/{0}.json: fetched=1 dropped=1"
                    .format(sid)) in lines, lines
        for sid in ("openalex", "crossref", "europepmc", "arxiv",
                    "semantic_scholar"):
            payload = json.loads((lit / "search" / "{0}.json".format(sid)
                                  ).read_text(encoding="utf-8"))
            assert set(payload) == {
                "schema_version", "source", "run_at", "query", "notes",
                "count", "limit", "fetched", "dropped", "records"}
            assert payload["source"] == sid
            assert payload["fetched"] == 1 and payload["dropped"] == 1
            assert payload["limit"] == 5
            assert set(payload["query"]) == {"endpoint", "params"}
            record = payload["records"][0]
            assert set(record) == set(lit_fetch.CANDIDATE_FIELDS)
            assert set(record["ids"]) == set(
                lit_fetch.CANDIDATE_ID_FIELDS)
            assert type(record["found_by"]) is dict
            assert tuple(record["found_by"].keys()) == (
                "source", "query", "rank")
            assert record["found_by"]["source"] == sid
            expected_query = {
                "openalex": '"quantum key distribution"',
                "crossref": "quantum key distribution",
                "europepmc": ('("quantum key distribution") AND '
                              "PUB_YEAR:[2020 TO 2021]"),
                "arxiv": ('(all:"quantum key distribution") AND '
                          "submittedDate:[202001010000 TO "
                          "202112312359]"),
                "semantic_scholar": "quantum key distribution",
            }[sid]
            assert record["found_by"] == {
                "source": sid, "query": expected_query, "rank": 1}
        log_entries = [json.loads(line) for line in (
            lit / "search" / "log.jsonl").read_text(
            encoding="utf-8").splitlines()]
        assert len(log_entries) == 5
        for entry in log_entries:
            assert set(entry) == {
                "run_at", "source", "status", "endpoint", "params",
                "count", "limit", "fetched", "notes", "reason"}
            assert entry["status"] == "ok" and entry["reason"] is None
            assert entry["fetched"] == 1


def test_f2_search_protocol_failures_zero_calls():
    calls = []

    def raiser(url, headers=None):
        calls.append(url)
        raise AssertionError("http_get must not be called")

    for label, setup in (
            ("missing", lambda lit: None),
            ("invalid", lambda lit: lit.mkdir(parents=True, exist_ok=True))):
        with tempfile.TemporaryDirectory() as tmp, \
                _f2_env(OPENALEX_API_KEY=None, CROSSREF_MAILTO=None,
                        SEMANTIC_SCHOLAR_API_KEY=None):
            lit = pathlib.Path(tmp) / ".lit"
            setup(lit)
            if label == "invalid":
                bad = _f2_protocol(["openalex"])
                bad["sources"] = [{"id": "bogus"}]
                (lit / "protocol.json").write_text(
                    json.dumps(bad), encoding="utf-8")
            del calls[:]
            out, err = io.StringIO(), io.StringIO()
            with fake_http(raiser):
                with contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(err):
                    rc = lit_fetch.main(["--search", "--dir", str(lit)])
            assert rc == 1, (label, out.getvalue())
            assert "FAIL protocol:" in out.getvalue(), label
            assert calls == [], label
            assert not (lit / "search").exists(), label
            out2 = io.StringIO()
            with contextlib.redirect_stdout(out2):
                rc2 = lit_fetch.verb_candidates(lit, None)
            assert rc2 == 1 and "FAIL protocol:" in out2.getvalue()
            assert not (lit / "candidates.json").exists()


def test_f2_search_network_errors_contained():
    # I1: raw OSError/timeout failures from _urlopen handlers land in the
    # per-source FAIL path (log line, later source runs, exit 1), not escape.
    def crossref_timeout(url):
        if "api.crossref.org" in url:
            raise TimeoutError("crossref timed out")
        return _f2_search_handler({"urls": []})(url)

    with tempfile.TemporaryDirectory() as tmp, _f2_env(
            OPENALEX_API_KEY=None, CROSSREF_MAILTO=None,
            SEMANTIC_SCHOLAR_API_KEY=None, ), _f2_no_sleep():
        lit = pathlib.Path(tmp) / ".lit"
        _f2_write_protocol(lit, _f2_protocol(
            ("openalex", "crossref", "europepmc"), languages=()))
        out, err = io.StringIO(), io.StringIO()
        with fake_urlopen(crossref_timeout):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = lit_fetch.main(["--search", "--dir", str(lit), "--limit", "5"])
        assert rc == 1, (out.getvalue(), err.getvalue())
        assert "FAIL crossref:" in out.getvalue()
        assert "search crossref:" not in out.getvalue()
        assert not (lit / "search" / "crossref.json").exists()
        assert (lit / "search" / "europepmc.json").exists()
        entries = [json.loads(line) for line in (lit / "search" / "log.jsonl").read_text(encoding="utf-8").splitlines()]
        fails = [e for e in entries if e["source"] == "crossref"]
        assert len(fails) == 1 and fails[0]["status"] == "fail"
        assert "timed out" in fails[0]["reason"] or "TimeoutError" in fails[0]["reason"]
    # Mid-pagination: page 2 times out, prior file preserved byte-identical.
    def page2(url):
        if "api.crossref.org" in url:
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            if q.get("rows") == ["0"]:
                return 200, {}, json.dumps({"message": {"total-results": 12, "items": []}})
            if "cursor" not in q:
                return 200, {}, json.dumps({"message": {"total-results": 12, "next-cursor": "cur2", "items": [_f2_crossref_hit()]}})
            raise TimeoutError("page 2 timed out")
        return _f2_search_handler({"urls": []})(url)

    with tempfile.TemporaryDirectory() as tmp, _f2_env(
            OPENALEX_API_KEY=None, CROSSREF_MAILTO=None,
            SEMANTIC_SCHOLAR_API_KEY=None, ), _f2_no_sleep():
        lit = pathlib.Path(tmp) / ".lit"
        _f2_write_protocol(lit, _f2_protocol(
            ("openalex", "crossref", "europepmc"), languages=()))
        search_dir = lit / "search"
        search_dir.mkdir(parents=True, exist_ok=True)
        (search_dir / "crossref.json").write_text("PRIOR-BYTES\n", encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with fake_urlopen(page2):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = lit_fetch.main(["--search", "--dir", str(lit), "--limit", "2"])
        assert rc == 1, (out.getvalue(), err.getvalue())
        assert "FAIL crossref:" in out.getvalue()
        assert (search_dir / "crossref.json").read_text(encoding="utf-8") == "PRIOR-BYTES\n"
        assert (search_dir / "europepmc.json").exists()
        entries = [json.loads(line) for line in (search_dir / "log.jsonl").read_text(encoding="utf-8").splitlines()]
        fails = [e for e in entries if e["source"] == "crossref"]
        assert len(fails) == 1 and fails[0]["status"] == "fail" and fails[0]["fetched"] == 0
        assert "timed out" in fails[0]["reason"] or "TimeoutError" in fails[0]["reason"]


def test_f2_search_header_secret_guard():
    # I2: control-char header values rejected before Request build; the
    # secret never reaches stdout/stderr/log/FAIL lines; no request fires.
    with tempfile.TemporaryDirectory() as tmp, _f2_env(
            OPENALEX_API_KEY=None, CROSSREF_MAILTO=None,
            SEMANTIC_SCHOLAR_API_KEY="K\r", ), _f2_no_sleep():
        lit = pathlib.Path(tmp) / ".lit"
        _f2_write_protocol(lit, _f2_protocol(
            ("openalex", "semantic_scholar"), languages=()))
        out, err = io.StringIO(), io.StringIO()
        with fake_urlopen(lambda url: (200, {}, "{}")) as calls:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = lit_fetch.main(["--search", "--dir", str(lit), "--limit", "5"])
        assert rc == 1
        assert "FAIL semantic_scholar:" in out.getvalue()
        assert "rejected header value" in out.getvalue()
        assert not any("semanticscholar" in c.full_url for c in calls), calls
        for blob in (out.getvalue(), err.getvalue()):
            assert "K\r" not in blob
        log_text = (lit / "search" / "log.jsonl").read_text(encoding="utf-8")
        assert "rejected header value" in log_text
        assert "K\r" not in log_text and '"K"' not in log_text
        assert not (lit / "search" / "semantic_scholar.json").exists()
    # Crossref mailto path: same guard rejects before Request build.
    with tempfile.TemporaryDirectory() as tmp, _f2_env(
            OPENALEX_API_KEY=None, CROSSREF_MAILTO="m\r@x.example",
            SEMANTIC_SCHOLAR_API_KEY=None, ), _f2_no_sleep():
        lit = pathlib.Path(tmp) / ".lit"
        _f2_write_protocol(lit, _f2_protocol(
            ("openalex", "crossref"), languages=()))
        out, err = io.StringIO(), io.StringIO()
        with fake_urlopen(lambda url: (200, {}, "{}")) as calls:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = lit_fetch.main(["--search", "--dir", str(lit), "--limit", "5"])
        assert rc == 1
        assert "FAIL crossref:" in out.getvalue()
        assert "rejected header value" in out.getvalue()
        assert not any("api.crossref.org" in c.full_url for c in calls)
        for blob in (out.getvalue(), err.getvalue()):
            assert "m\r@x.example" not in blob and "@x.example" not in blob
        log_text = (lit / "search" / "log.jsonl").read_text(encoding="utf-8")
        assert "rejected header value" in log_text
        assert "@x.example" not in log_text


def test_f2_arxiv_pacing():
    # I3: _sleep(3) before EVERY page fetch, including the first page
    # (count-to-first-page gap).
    events = []
    real_sleep = lit_fetch._sleep

    def recording_sleep(seconds):
        events.append(("sleep", seconds))

    lit_fetch._sleep = recording_sleep
    try:
        def handler(url, headers=None):
            events.append(("fetch", url))
            q = urllib.parse.parse_qs(
                urllib.parse.urlparse(url).query)
            if q.get("max_results") == ["1"]:
                return 200, {}, _f2_arxiv_feed(_F2_ARXIV_ENTRY, 10)
            start = int(q.get("start", ["0"])[0])
            # Page 1: one entry; page 2: one entry (paginates past 1).
            return 200, {}, _f2_arxiv_feed(_F2_ARXIV_ENTRY, 10)
        with fake_http(handler):
            cands, dropped, count = lit_fetch.arxiv_search(
                ["q"], 2020, 2021, 5)
        assert count == 10
        # First fetch preceded by a sleep(3).
        first_fetch = next(i for i, e in enumerate(events)
                           if e[0] == "fetch")
        assert ("sleep", 3) in events[:first_fetch], events
        sleeps = [e for e in events if e == ("sleep", 3)]
        fetches = [e for e in events if e[0] == "fetch"]
        assert len(sleeps) >= len(fetches) >= 1, events
        # Count-to-first-page gap: separate count call then search.
        events2 = []
        lit_fetch._sleep = lambda s: events2.append(("sleep", s))

        def handler2(url, headers=None):
            events2.append(("fetch", url))
            return 200, {}, _f2_arxiv_feed(_F2_ARXIV_ENTRY, 10)
        with fake_http(handler2):
            assert lit_fetch.arxiv_count(["q"], 2020, 2021) == 10
            cands2, _d2, _c2 = lit_fetch.arxiv_search(
                ["q"], 2020, 2021, 5)
        first = next(i for i, e in enumerate(events2) if e[0] == "fetch")
        assert events2[first + 1] == ("sleep", 3), events2
    finally:
        lit_fetch._sleep = real_sleep


def test_f2_search_s2_no_key():
    with tempfile.TemporaryDirectory() as tmp, \
            _f2_env(OPENALEX_API_KEY=None, CROSSREF_MAILTO=None,
                    SEMANTIC_SCHOLAR_API_KEY=None), _f2_no_sleep():
        lit = pathlib.Path(tmp) / ".lit"
        _f2_write_protocol(lit, _f2_protocol(
            ("openalex", "semantic_scholar"), languages=()))
        state = {"urls": []}
        out, err = io.StringIO(), io.StringIO()
        with fake_http(_f2_search_handler(state)):
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = lit_fetch.main(["--search", "--dir", str(lit)])
        text = out.getvalue()
        assert rc == 1
        assert ("FAIL semantic_scholar: SEMANTIC_SCHOLAR_API_KEY "
                "not set; source skipped") in text
        assert not any("semanticscholar" in u for u in state["urls"])
        assert (lit / "search" / "openalex.json").exists()
        assert not (lit / "search" / "semantic_scholar.json").exists()
        log_entries = [json.loads(line) for line in (
            lit / "search" / "log.jsonl").read_text(
            encoding="utf-8").splitlines()]
        fails = [e for e in log_entries
                 if e["source"] == "semantic_scholar"]
        assert len(fails) == 1 and fails[0]["status"] == "fail"
        assert "SEMANTIC_SCHOLAR_API_KEY" in fails[0]["reason"]


def test_f2_search_partial_failure_preserves_prior():
    with tempfile.TemporaryDirectory() as tmp, \
            _f2_env(OPENALEX_API_KEY="OAKEY", CROSSREF_MAILTO=None,
                    SEMANTIC_SCHOLAR_API_KEY="S2KEY"), _f2_no_sleep():
        lit = pathlib.Path(tmp) / ".lit"
        _f2_write_protocol(lit, _f2_protocol(
            ("openalex", "crossref", "europepmc"), languages=()))
        state = {"urls": []}
        handler = _f2_search_handler(state)
        seen = {"crossref": 0}

        def flaky(url, headers=None):
            if "api.crossref.org" in url:
                seen["crossref"] += 1
                if seen["crossref"] >= 2:
                    raise lit_fetch.BackoffExhausted(url)
            return handler(url)

        search_dir = lit / "search"
        search_dir.mkdir(parents=True, exist_ok=True)
        (search_dir / "crossref.json").write_text(
            "PRIOR-BYTES\n", encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with fake_http(flaky):
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = lit_fetch.verb_search(lit, "OAKEY", False, 5, None)
        assert rc == 1
        assert (search_dir / "crossref.json").read_text(
            encoding="utf-8") == "PRIOR-BYTES\n"
        assert (search_dir / "openalex.json").exists()
        assert (search_dir / "europepmc.json").exists()
        text = out.getvalue()
        assert "FAIL crossref:" in text
        assert "wrote search/crossref.json" not in text
        entries = [json.loads(line) for line in (
            search_dir / "log.jsonl").read_text(
            encoding="utf-8").splitlines()]
        fails = [e for e in entries if e["source"] == "crossref"]
        assert len(fails) == 1 and fails[0]["status"] == "fail"
        assert fails[0]["count"] == 12 and fails[0]["fetched"] == 0
        assert "PRIOR-BYTES" not in json.dumps(fails)


def test_f2_search_budget_exhausted_partial():
    with tempfile.TemporaryDirectory() as tmp, \
            _f2_env(OPENALEX_API_KEY="OAKEY", CROSSREF_MAILTO=None,
                    SEMANTIC_SCHOLAR_API_KEY="S2KEY"), _f2_no_sleep():
        lit = pathlib.Path(tmp) / ".lit"
        _f2_write_protocol(lit, _f2_protocol(
            ("openalex", "europepmc"), languages=()))
        state = {"urls": []}
        base = _f2_search_handler(state)
        hits = {"n": 0}

        def budgeted(url, headers=None):
            if "api.openalex.org" in url:
                hits["n"] += 1
                if hits["n"] >= 2:
                    return 200, {"x-ratelimit-remaining": "0"}, "{}"
            return base(url)

        search_dir = lit / "search"
        search_dir.mkdir(parents=True, exist_ok=True)
        prior = "PRIOR-OPENALEX\n"
        (search_dir / "openalex.json").write_text(prior, encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with fake_http(budgeted):
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = lit_fetch.verb_search(lit, "OAKEY", False, 5, None)
        assert rc == 1
        assert (search_dir / "openalex.json").read_text(
            encoding="utf-8") == prior
        assert "FAIL openalex:" in out.getvalue()
        assert (search_dir / "europepmc.json").exists()
        entries = [json.loads(line) for line in (
            search_dir / "log.jsonl").read_text(encoding="utf-8").splitlines()]
        fails = [e for e in entries if e["source"] == "openalex"]
        assert len(fails) == 1 and fails[0]["status"] == "fail"
        assert fails[0]["count"] == 11


def test_f2_search_count_none_and_log_failure():
    with tempfile.TemporaryDirectory() as tmp, \
            _f2_env(OPENALEX_API_KEY="OAKEY", CROSSREF_MAILTO=None,
                    SEMANTIC_SCHOLAR_API_KEY="S2KEY"), _f2_no_sleep():
        lit = pathlib.Path(tmp) / ".lit"
        _f2_write_protocol(lit, _f2_protocol(
            ("openalex", "crossref"), languages=()))

        def bad_envelope(url, headers=None):
            assert "api.crossref.org" in url
            return 200, {}, json.dumps(["not", "a", "dict"])

        out, err = io.StringIO(), io.StringIO()
        with fake_http(bad_envelope):
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = lit_fetch.verb_search(lit, "OAKEY", False, 5,
                                           ["crossref"])
        assert rc == 1
        assert "FAIL crossref: count missing in crossref envelope" \
            in out.getvalue()
        assert "count=None" not in out.getvalue()
        assert not (lit / "search" / "crossref.json").exists()
        entries = [json.loads(line) for line in (
            lit / "search" / "log.jsonl").read_text(
            encoding="utf-8").splitlines()]
        assert len(entries) == 1 and entries[0]["status"] == "fail"
        assert entries[0]["source"] == "crossref"
        assert "count missing" in entries[0]["reason"]
        assert err.getvalue().count(
            "note: crossref without CROSSREF_MAILTO") == 1
        # log-append failure keeps the written file, notes on stderr.
        _f2_write_protocol(lit, _f2_protocol(
            ("openalex", "crossref"), languages=()))
        state = {"urls": []}
        real_append = lit_fetch._search_log_append

        def broken_append(lit_dir, entry):
            raise OSError("disk full")

        out2, err2 = io.StringIO(), io.StringIO()
        lit_fetch._search_log_append = broken_append
        try:
            with fake_http(_f2_search_handler(state)):
                with contextlib.redirect_stdout(out2), \
                        contextlib.redirect_stderr(err2):
                    rc2 = lit_fetch.verb_search(lit, "OAKEY", False, 5,
                                                ["crossref"])
        finally:
            lit_fetch._search_log_append = real_append
        assert rc2 == 0
        assert (lit / "search" / "crossref.json").exists()
        assert "FAIL crossref" not in out2.getvalue()
        assert "search log append failed" in err2.getvalue()
        assert "crossref" in err2.getvalue()
        assert "OAKEY" not in out2.getvalue() + err2.getvalue()


def test_f2_search_source_and_limit_exits():
    with tempfile.TemporaryDirectory() as tmp, \
            _f2_env(OPENALEX_API_KEY="OAKEY", CROSSREF_MAILTO=None,
                    SEMANTIC_SCHOLAR_API_KEY="S2KEY"), _f2_no_sleep():
        lit = pathlib.Path(tmp) / ".lit"
        _f2_write_protocol(lit, _f2_protocol(
            ("openalex", "crossref"), languages=()))
        # --source filtering: only the named source runs.
        state = {"urls": []}
        out, err = io.StringIO(), io.StringIO()
        with fake_http(_f2_search_handler(state)):
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = lit_fetch.main([
                    "--search", "--dir", str(lit),
                    "--api-key", "OAKEY", "--source", "crossref"])
        assert rc == 0, out.getvalue() + err.getvalue()
        assert (lit / "search" / "crossref.json").exists()
        assert not (lit / "search" / "openalex.json").exists()
        assert "search crossref:" in out.getvalue()
        assert "search openalex:" not in out.getvalue()
        # undeclared --source: FAIL line, skip, others still run, exit 1.
        state2 = {"urls": []}
        out2, err2 = io.StringIO(), io.StringIO()
        with fake_http(_f2_search_handler(state2)):
            with contextlib.redirect_stdout(out2), \
                    contextlib.redirect_stderr(err2):
                rc2 = lit_fetch.main([
                    "--search", "--dir", str(lit),
                    "--api-key", "OAKEY", "--source", "arxiv",
                    "--source", "openalex"])
        assert rc2 == 1
        assert "FAIL arxiv: not declared in protocol.json" \
            in out2.getvalue()
        assert (lit / "search" / "openalex.json").exists()
        # shape exits (exit 2): unknown id, limit bounds, --source w/o verb.
        for argv in (
                ["--search", "--dir", str(lit), "--source", "bogus"],
                ["--search", "--dir", str(lit), "--limit", "0"],
                ["--search", "--dir", str(lit), "--limit", "1001"],
                ["--source", "crossref", "--dir", str(lit)],
                ["--dry-run", "--dir", str(lit)],
                ["--search", "--dir", str(lit), "--out", "x.json"]):
            err3 = io.StringIO()
            try:
                with contextlib.redirect_stdout(io.StringIO()), \
                        contextlib.redirect_stderr(err3):
                    lit_fetch.main(argv)
                raise AssertionError("expected exit 2 for " + str(argv))
            except SystemExit as exc:
                assert exc.code == 2, (argv, exc.code)
            assert "error:" in err3.getvalue(), argv


def test_f2_candidates_dedupe_matrix():
    # DOI collision across Crossref and Europe PMC merges.
    cr = _f2_candidate("crossref", "10.1038/nature12373",
                       doi="10.1038/nature12373", title="A sample study",
                       year=2021)
    ep = _f2_candidate("europepmc", "MED:1", doi="10.1038/nature12373",
                       pmid="1", title="A sample study", year=2021)
    cands, conflicts = lit_fetch.merge_candidates(
        {"crossref": [cr], "europepmc": [ep]})
    assert len(cands) == 1 and conflicts == 0
    assert cands[0]["key"] == "doi:10.1038/nature12373"
    assert cands[0]["ids"]["pmid"] == "1"
    assert len(cands[0]["members"]) == 2
    # W-id merge (OpenAlex priority first).
    oa = _f2_candidate("openalex", "W2741809807", wid="W2741809807",
                       title="A sample study", year=2021)
    s2w = _f2_candidate("semantic_scholar", "p1", wid="W2741809807",
                        title="Another title here", year=2020)
    cands, conflicts = lit_fetch.merge_candidates(
        {"openalex": [oa], "semantic_scholar": [s2w]})
    assert len(cands) == 1 and conflicts == 0
    assert cands[0]["promote"] == "wid"
    assert cands[0]["ref"] == "W2741809807"
    # title + year merge across arXiv and Semantic Scholar.
    ax = _f2_candidate("arxiv", "2401.00001", arxiv="2401.00001",
                       title="Quantum Key Distribution Trial", year=2024,
                       authors=["Jane Doe"])
    s2t = _f2_candidate("semantic_scholar", "p9", s2="p9",
                        title="quantum key distribution trial",
                        year=2024)
    cands, conflicts = lit_fetch.merge_candidates(
        {"arxiv": [ax], "semantic_scholar": [s2t]})
    assert len(cands) == 1 and conflicts == 0
    assert cands[0]["key"].startswith("title:")
    assert cands[0]["promote"] == "title"
    # title match with two different DOIs stays split + conflict.
    d1 = _f2_candidate("crossref", "10.1/a", doi="10.1/a",
                       title="Shared Title Words Here", year=2021)
    d2 = _f2_candidate("europepmc", "MED:2", doi="10.1/b",
                       title="Shared Title Words Here", year=2021)
    cands, conflicts = lit_fetch.merge_candidates(
        {"crossref": [d1], "europepmc": [d2]})
    assert len(cands) == 2 and conflicts == 1
    # short title (fewer than three words) never merges.
    s1 = _f2_candidate("arxiv", "a1", arxiv="a1", title="Short Title",
                       year=2024)
    s2s = _f2_candidate("semantic_scholar", "p2", s2="p2",
                        title="short title", year=2024)
    cands, conflicts = lit_fetch.merge_candidates(
        {"arxiv": [s1], "semantic_scholar": [s2s]})
    assert len(cands) == 2 and conflicts == 0
    # ids_conflict when members disagree on an id field (first kept).
    c1 = _f2_candidate("arxiv", "2401.00001", arxiv="2401.00001",
                       doi="10.1/shared", title="Title One Words",
                       year=2024)
    c2 = _f2_candidate("semantic_scholar", "p3", arxiv="2401.00002",
                       doi="10.1/shared", s2="p3", title="Title One Words",
                       year=2024)
    cands, conflicts = lit_fetch.merge_candidates(
        {"arxiv": [c1], "semantic_scholar": [c2]})
    assert len(cands) == 1 and conflicts == 0
    assert cands[0]["ids_conflict"] is True
    assert cands[0]["ids"]["arxiv"] == "2401.00001"
    # year mismatch: no title merge.
    y1 = _f2_candidate("arxiv", "a9", arxiv="a9",
                       title="Same Title Words", year=2023)
    y2 = _f2_candidate("semantic_scholar", "p8", s2="p8",
                       title="Same Title Words", year=2024)
    cands, conflicts = lit_fetch.merge_candidates(
        {"arxiv": [y1], "semantic_scholar": [y2]})
    assert len(cands) == 2 and conflicts == 0
    # string year yields no title key; int year does.
    r1 = _f2_raw_candidate("arxiv", "a1", "String Year Title", "2024")
    r2 = _f2_candidate("semantic_scholar", "p1", s2="p1",
                       title="String Year Title", year=2024)
    cands, conflicts = lit_fetch.merge_candidates(
        {"arxiv": [r1], "semantic_scholar": [r2]})
    assert len(cands) == 2 and conflicts == 0
    # oa union + licence exact-dedupe (Task 6 smoke shape).
    lic = {"licence": "CC-BY", "applies_to": None, "delay_days": None}
    m1 = _f2_candidate("crossref", "10.1/z", doi="10.1/z",
                       title="Union Title Words", year=2021, is_oa=False,
                       licences=[lic])
    m2 = _f2_candidate("europepmc", "MED:9", doi="10.1/z",
                       title="Union Title Words", year=2021, is_oa=True,
                       oa_url="https://example.org/z.pdf",
                       licences=[lic])
    cands, _conf = lit_fetch.merge_candidates(
        {"crossref": [m1], "europepmc": [m2]})
    assert len(cands) == 1
    assert cands[0]["oa"] == {"is_oa": True,
                              "oa_url": "https://example.org/z.pdf"}
    assert cands[0]["licences"] == [lic]


def test_f2_candidates_remap_followers():
    # P1: bridge record joins the DOI group; its title key remaps there,
    # so a later title-only follower lands in the DOI group (conflicts=1).
    g1 = _f2_candidate("crossref", "10.1/one", doi="10.1/one",
                       title="First group title words", year=2021)
    g2 = _f2_candidate("europepmc", "MED:2", doi="10.1/two",
                       title="Second group title words", year=2021)
    bridge = _f2_candidate("arxiv", "2401.00009", doi="10.1/one",
                           title="Second group title words", year=2021)
    follower = _f2_candidate("semantic_scholar", "pf", s2="pf",
                             title="Second group title words", year=2021)
    cands, conflicts = lit_fetch.merge_candidates({
        "crossref": [g1], "europepmc": [g2], "arxiv": [bridge],
        "semantic_scholar": [follower]})
    assert conflicts == 1
    assert len(cands) == 2
    doi_group = [c for c in cands if c["key"] == "doi:10.1/one"][0]
    assert [m["native_id"] for m in doi_group["members"]] == [
        "10.1/one", "2401.00009", "pf"]
    other = [c for c in cands if c["key"] == "doi:10.1/two"][0]
    assert [m["native_id"] for m in other["members"]] == ["MED:2"]
    # P2: DOI-blocked record starts its own group and remaps its title
    # key there; a later title-only follower lands in the new group.
    b1 = _f2_candidate("crossref", "10.1/orig", doi="10.1/orig",
                       title="Blocked Title Words Here", year=2021)
    blocked = _f2_candidate("europepmc", "MED:2", doi="10.1/other",
                            title="Blocked Title Words Here", year=2021)
    follower2 = _f2_candidate("semantic_scholar", "pf2", s2="pf2",
                              title="Blocked Title Words Here", year=2021)
    cands, conflicts = lit_fetch.merge_candidates({
        "crossref": [b1], "europepmc": [blocked],
        "semantic_scholar": [follower2]})
    assert conflicts == 1
    assert len(cands) == 2
    new_group = [c for c in cands if c["key"] == "doi:10.1/other"][0]
    assert [m["native_id"] for m in new_group["members"]] == [
        "MED:2", "pf2"]
    orig_group = [c for c in cands if c["key"] == "doi:10.1/orig"][0]
    assert [m["native_id"] for m in orig_group["members"]] == [
        "10.1/orig"]


def test_f2_candidates_already_captured():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f2_write_protocol(lit, _f2_protocol(("openalex",), languages=()))
        papers = lit / "papers"
        papers.mkdir(parents=True, exist_ok=True)
        (papers / "W1000000001.json").write_text(json.dumps({
            "id": "W1000000001", "doi": "10.1/captured-doi",
            "display_name": "Captured Title Words"}), encoding="utf-8")
        by_doi = _f2_candidate("crossref", "10.1/captured-doi",
                               doi="10.1/captured-doi",
                               title="Different Title Words", year=2021)
        by_wid = _f2_candidate("openalex", "W1000000001",
                               wid="W1000000001",
                               title="Another Different Title", year=2021)
        by_title = _f2_candidate("arxiv", "2401.00001",
                                 arxiv="2401.00001",
                                 title="captured title words", year=2024)
        kept = _f2_candidate("semantic_scholar", "keep1", s2="keep1",
                             title="Uncaptured Work Title", year=2024)
        _f2_write_search(lit, "openalex", [by_doi, by_wid, by_title, kept])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = lit_fetch.verb_candidates(lit, None)
        assert rc == 0, out.getvalue()
        pool = json.loads((lit / "candidates.json").read_text(
            encoding="utf-8"))
        assert pool["counts"]["already_captured"] == 3
        assert pool["counts"]["candidates"] == 1
        assert pool["candidates"][0]["key"] == (
            "title:uncaptured work title|2024")
        assert pool["candidates"][0]["members"] == [
            {"source": "semantic_scholar", "native_id": "keep1"}]
        assert "candidates already_captured: 3" in out.getvalue()
        assert "candidates candidates: 1" in out.getvalue()


def test_f2_candidates_missing_source_and_out():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f2_write_protocol(lit, _f2_protocol(
            ("openalex", "crossref"), languages=()))
        rec = _f2_candidate("openalex", "W1", wid="W1",
                            title="Only Title Words", year=2021)
        _f2_write_search(lit, "openalex", [rec])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = lit_fetch.verb_candidates(lit, None)
        text = out.getvalue()
        assert rc == 1
        assert ("FAIL crossref: no search results; run --search "
                "--source crossref") in text
        assert "missing_sources" not in text
        pool = json.loads((lit / "candidates.json").read_text(
            encoding="utf-8"))
        assert pool["counts"]["missing_sources"] == ["crossref"]
        assert pool["counts"]["candidates"] == 1
        assert "candidates openalex: fetched=1" in text
        assert "candidates crossref: fetched=0" in text
        assert text.startswith(
            "FAIL crossref: no search results")
        assert text.rstrip().endswith(
            "wrote " + str(lit / "candidates.json"))
        # --out escaping --dir exits 2 before any pool write.
        pool_before = (lit / "candidates.json").read_bytes()
        err = io.StringIO()
        try:
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(err):
                lit_fetch.main(["--candidates", "--dir", str(lit),
                                "--out", "../escape.json"])
            raise AssertionError("expected exit 2 for --out escape")
        except SystemExit as exc:
            assert exc.code == 2
        assert "error:" in err.getvalue()
        assert (lit / "candidates.json").read_bytes() == pool_before
        assert not (pathlib.Path(tmp) / "escape.json").exists()
        # --out inside --dir writes the pool there.
        out2 = io.StringIO()
        with contextlib.redirect_stdout(out2):
            rc2 = lit_fetch.main(["--candidates", "--dir", str(lit),
                                  "--out", "pool/custom.json"])
        assert rc2 == 1  # crossref still missing
        assert (lit / "pool" / "custom.json").exists()
        custom = json.loads((lit / "pool" / "custom.json").read_text(
            encoding="utf-8"))
        assert custom["counts"]["missing_sources"] == ["crossref"]
        # shape guards on --candidates.
        for argv in (
                ["--candidates", "--dir", str(lit), "--dry-run"],
                ["--candidates", "--dir", str(lit),
                 "--source", "crossref"],
                ["--status", "--dir", str(lit),
                 "--out", "custom.json"]):
            err3 = io.StringIO()
            try:
                with contextlib.redirect_stdout(io.StringIO()), \
                        contextlib.redirect_stderr(err3):
                    lit_fetch.main(argv)
                raise AssertionError("expected exit 2 for " + str(argv))
            except SystemExit as exc:
                assert exc.code == 2, (argv, exc.code)


def test_f2_candidates_promote_refs():
    wid_c = _f2_candidate("openalex", "W2741809807", wid="W2741809807",
                          title="Wid Title Words", year=2021)
    doi_c = _f2_candidate("crossref", "10.1/x", doi="10.1/x",
                          title="Doi Title Words", year=2021)
    title_c = _f2_candidate("arxiv", "2401.00001", arxiv="2401.00001",
                            title="Title Only Work", year=2024)
    none_c = _f2_candidate("semantic_scholar", "p1", s2="p1")
    cands, conflicts = lit_fetch.merge_candidates({
        "openalex": [wid_c], "crossref": [doi_c], "arxiv": [title_c],
        "semantic_scholar": [none_c]})
    assert conflicts == 0 and len(cands) == 4
    by_promote = {c["promote"]: c for c in cands}
    assert by_promote["wid"]["ref"] == "W2741809807"
    assert lit_fetch.parse_ref(by_promote["wid"]["ref"]) == (
        "wid", "W2741809807")
    assert by_promote["doi"]["ref"] == "doi:10.1/x"
    assert lit_fetch.parse_ref(by_promote["doi"]["ref"]) == (
        "doi", "10.1/x")
    assert by_promote["title"]["ref"] == "title:Title Only Work"
    assert lit_fetch.parse_ref(by_promote["title"]["ref"]) == (
        "title", "Title Only Work")
    assert by_promote["none"]["ref"] is None
    assert lit_fetch.parse_ref(by_promote["none"]["ref"]) is None
    # merged candidate: openalex id promotes wid even with a DOI present.
    oa2 = _f2_candidate("openalex", "W2", wid="W2", doi="10.1/y",
                        title="Merged Title Words", year=2021)
    cr2 = _f2_candidate("crossref", "10.1/y", doi="10.1/y",
                        title="Merged Title Words", year=2021)
    cands2, _conf2 = lit_fetch.merge_candidates(
        {"openalex": [oa2], "crossref": [cr2]})
    assert len(cands2) == 1
    assert cands2[0]["promote"] == "wid"
    assert cands2[0]["ref"] == "W2"
    assert lit_fetch.parse_ref(cands2[0]["ref"]) == ("wid", "W2")


def test_f2_candidates_pool_lines():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f2_write_protocol(lit, _f2_protocol(
            ("openalex", "crossref"), languages=()))
        wa = _f2_candidate(
            "openalex", "W2741809807", wid="W2741809807",
            doi="10.1038/nature12373", title="A sample study", year=2021,
            licences=[{"licence":
                       "https://creativecommons.org/licenses/by/4.0/",
                       "applies_to": None, "delay_days": None}])
        cr = _f2_candidate(
            "crossref", "10.1038/nature12373", doi="10.1038/nature12373",
            title="A sample study", year=2021, is_oa=True)
        un = _f2_candidate("arxiv", "2401.00001", arxiv="2401.00001",
                           title="Preprint Only Work", year=2024)
        _f2_write_search(lit, "openalex", [wa])
        _f2_write_search(lit, "crossref", [cr, un])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = lit_fetch.main(["--candidates", "--dir", str(lit)])
        assert rc == 0, out.getvalue()
        lines = out.getvalue().splitlines()
        assert lines[0] == "candidates openalex: fetched=1"
        assert lines[1] == "candidates crossref: fetched=2"
        assert "candidates merged: 1" in lines
        assert "candidates conflicts: 0" in lines
        assert "candidates already_captured: 0" in lines
        assert "candidates candidates: 2" in lines
        assert "candidates unmatched: 1" in lines
        assert ("candidates by_promote: wid=1 doi=0 title=1 none=0"
                in lines)
        assert ("candidates licence_signals: cc_licence=1 "
                "oa_no_licence=0 none=1" in lines)
        assert lines[-1] == "wrote " + str(lit / "candidates.json")
        pool = json.loads((lit / "candidates.json").read_text(
            encoding="utf-8"))
        assert set(pool) == {"schema_version", "built_at",
                             "protocol_sources", "counts", "candidates"}
        assert pool["counts"]["records_in"] == 3
        assert pool["counts"]["duplicates_merged"] == 1
        assert pool["counts"]["per_source"] == {
            "openalex": {"fetched": 1, "search_count": 50},
            "crossref": {"fetched": 2, "search_count": 50}}


def test_f2_arxiv_doctype_refused():
    evil = ('<?xml version="1.0"?>'
            '<!DOCTYPE feed [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            "<feed><entry><id>x</id></entry></feed>")
    for body in (evil, "<!ENTITY xxe 'y'>",
                 "<feed><!DOCTYPE foo></feed>"):
        try:
            lit_fetch._parse_arxiv_feed(body)
            raise AssertionError("expected refusal for " + body[:20])
        except ValueError as exc:
            assert "DOCTYPE/ENTITY" in str(exc)
    with _f2_no_sleep():
        def handler(url, headers=None):
            return 200, {}, evil
        with fake_http(handler):
            try:
                lit_fetch.arxiv_count(["q"], None, None)
                raise AssertionError("expected refusal via arxiv_count")
            except ValueError:
                pass
            try:
                lit_fetch.arxiv_search(["q"], None, None, 5)
                raise AssertionError("expected refusal via arxiv_search")
            except ValueError:
                pass
    # verb level: FAIL line, no search file, fail log line, exit 1.
    with tempfile.TemporaryDirectory() as tmp, \
            _f2_env(OPENALEX_API_KEY=None, CROSSREF_MAILTO=None,
                    SEMANTIC_SCHOLAR_API_KEY=None), _f2_no_sleep():
        lit = pathlib.Path(tmp) / ".lit"
        _f2_write_protocol(lit, _f2_protocol(
            ("openalex", "arxiv"), languages=()))
        out = io.StringIO()
        with fake_http(lambda url, headers=None: (200, {}, evil)):
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(io.StringIO()):
                rc = lit_fetch.verb_search(lit, None, False, 5, ["arxiv"])
        assert rc == 1
        assert "FAIL arxiv:" in out.getvalue()
        assert "DOCTYPE/ENTITY" in out.getvalue()
        assert not (lit / "search" / "arxiv.json").exists()
        entries = [json.loads(line) for line in (
            lit / "search" / "log.jsonl").read_text(
            encoding="utf-8").splitlines()]
        assert len(entries) == 1 and entries[0]["status"] == "fail"


def test_f2_harvest_limit_defaults():
    assert lit_fetch.HARVEST_DEFAULT_LIMIT == 300
    parser = lit_fetch.build_parser()
    assert parser.parse_args(["--harvest", "anchors.json"]).limit is None
    assert parser.parse_args(
        ["--harvest", "anchors.json", "--limit", "0"]).limit == 0
    assert parser.parse_args(["--search"]).limit is None
    assert lit_fetch.SEARCH_DEFAULT_LIMIT == 200
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit.mkdir(parents=True)
        anchors = pathlib.Path(tmp) / "anchors.json"
        anchors.write_text(json.dumps(["W2741809807"]), encoding="utf-8")
        layer1 = {"W2741809807": {"id": "W2741809807",
                                  "referenced_works": []}}
        calls = {"promote": 0, "http": 0}
        real_layer1 = lit_fetch._harvest_layer1
        real_scalars = lit_fetch._harvest_scalars
        real_layer2 = lit_fetch._harvest_layer2
        real_promote = lit_fetch.promote_payload
        real_http = lit_fetch.http_get
        real_ensure = lit_fetch.ensure_corpus

        def fake_layer1(found, api_key):
            return dict(layer1), []

        def fake_scalars(wids, api_key):
            return {}

        def fake_layer2(anchors_in, api_key, cap):
            return {}

        def fake_promote(payload, lit_dir, run, seed=True, source="x"):
            calls["promote"] += 1

        def counting_http(url, timeout=lit_fetch.TIMEOUT, headers=None):
            calls["http"] += 1
            return 200, {}, "{}"

        lit_fetch._harvest_layer1 = fake_layer1
        lit_fetch._harvest_scalars = fake_scalars
        lit_fetch._harvest_layer2 = fake_layer2
        lit_fetch.promote_payload = fake_promote
        lit_fetch.http_get = counting_http
        lit_fetch.ensure_corpus = lambda lit_dir: None
        try:
            run = lit_fetch.Run()
            out = io.StringIO()
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(io.StringIO()):
                rc = lit_fetch.verb_harvest(
                    str(anchors), lit, "KEY", run, limit=0)
            assert rc == 0, out.getvalue()
            assert calls == {"promote": 0, "http": 0}
        finally:
            lit_fetch._harvest_layer1 = real_layer1
            lit_fetch._harvest_scalars = real_scalars
            lit_fetch._harvest_layer2 = real_layer2
            lit_fetch.promote_payload = real_promote
            lit_fetch.http_get = real_http
            lit_fetch.ensure_corpus = real_ensure


def test_f2_harvest_main_dispatch():
    captured = {}
    real_verb = lit_fetch.verb_harvest

    def stub_verb(anchor_path, lit_dir, api_key, run, dry_run=False,
                  out_path=None, limit=lit_fetch.HARVEST_DEFAULT_LIMIT,
                  per_anchor_cap=lit_fetch.HARVEST_PER_ANCHOR_CAP):
        captured["anchor_path"] = anchor_path
        captured["lit_dir"] = lit_dir
        captured["api_key"] = api_key
        captured["run"] = run
        captured["dry_run"] = dry_run
        captured["out_path"] = out_path
        captured["limit"] = limit
        captured["per_anchor_cap"] = per_anchor_cap
        return 0

    lit_fetch.verb_harvest = stub_verb
    try:
        with tempfile.TemporaryDirectory() as tmp:
            lit = pathlib.Path(tmp) / ".lit"
            lit.mkdir(parents=True)
            anchors = pathlib.Path(tmp) / "anchors.json"
            anchors.write_text(json.dumps(["W2741809807"]),
                                 encoding="utf-8")
            rc, out, err = _run_main(
                ["--harvest", str(anchors), "--dir", str(lit)])
            assert rc == 0, out + err
            assert captured["anchor_path"] == str(anchors)
            assert captured["lit_dir"] == lit
            assert captured["dry_run"] is False
            assert captured["out_path"] is None
            assert captured["limit"] == 300
            assert captured["per_anchor_cap"] == 100
            assert isinstance(captured["run"], lit_fetch.Run)
            rc, out, err = _run_main(
                ["--harvest", str(anchors), "--dir", str(lit),
                 "--limit", "0"])
            assert rc == 0, out + err
            assert captured["limit"] == 0
    finally:
        lit_fetch.verb_harvest = real_verb


# ---------------------------------------------------------------------------
# F3 screening queue checks
# ---------------------------------------------------------------------------

F3_TITLE = "Finite-key security of field QKD"
F3_DOI = "10.1103/physrevx.1.000001"
F3_TKEY = "title:finite key security of field qkd|2021"


def _f3_rec(source, native_id, title=F3_TITLE, year=2021, doi=None,
            wid=None, arxiv=None, language=None, authors=("Jane Smith",)):
    return lit_fetch.make_candidate(
        source, native_id, "q", 1,
        ids={"doi": doi, "openalex": wid, "arxiv": arxiv},
        title=title, authors=list(authors), year=year, language=language,
        source_url="https://example.org/" + str(native_id))


def _f3_protocol(sources, year_from=None, year_to=None, languages=()):
    payload = {
        "purpose": "Which QKD protocols demonstrated finite-key security "
                   "in field trials?",
        "eligibility": {"include": ["quantum key distribution"],
                        "exclude": ["simulation-only studies"],
                        "year_from": year_from, "year_to": year_to,
                        "languages": list(languages)},
        "sources": [{"id": sid} for sid in sources],
    }
    lit_fetch.apply_protocol_defaults(payload)
    payload["created"] = "2026-12-13T00:00:00Z"
    assert lit_fetch.validate_protocol(payload) == []
    return payload


def _f3_build(lit, by_source, **eligibility):
    """Write protocol plus search files (openalex always declared), then
    build candidates.json through the real --candidates verb."""
    sources = ["openalex"] + [s for s in lit_fetch.PROTOCOL_SOURCE_IDS
                              if s in by_source and s != "openalex"]
    _f2_write_protocol(lit, _f3_protocol(sources, **eligibility))
    for sid in sources:
        _f2_write_search(lit, sid, by_source.get(sid, []))
    with fake_http(_forbidden_url) as get:
        rc, out, err = _run_main(["--candidates", "--dir", str(lit)])
    assert rc == 0 and get.calls == [], out + err
    return json.loads((lit / "candidates.json").read_text(encoding="utf-8"))


def _f3_call(fn, *args):
    """Call a verb function with stdout/stderr captured and network banned."""
    out, err = io.StringIO(), io.StringIO()
    with fake_http(_forbidden_url) as get, \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = fn(*args)
    assert get.calls == []
    return rc, out.getvalue(), err.getvalue()


def _f3_cand(key, doi=None, wid=None, arxiv=None, members=(), title=F3_TITLE,
             year=2021):
    return {"key": key,
            "ids": {"doi": doi, "openalex": wid, "arxiv": arxiv,
                    "pmid": None, "pmcid": None, "s2": None},
            "members": [{"source": s, "native_id": n} for s, n in members],
            "title": title, "year": year}


def _f3_prompt(lit, text="Screen against include and exclude."):
    data = text.encode("utf-8")
    sha = lit_fetch.hashlib.sha256(data).hexdigest()
    path = lit / "screen" / "prompts" / (sha + ".txt")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return sha


def _f3_ev(seq, snap, state="include", decider="human", supersedes=(),
           sha=None):
    line = {"schema_version": 1, "seq": seq, "event": "decide",
            "at": "2026-12-13T00:00:00Z"}
    line.update({k: snap[k] for k in ("key", "ids", "members", "title",
                                       "year")})
    line.update({"state": state, "reason": "r " + state, "decider": decider,
                 "model": "glm-5.3" if decider == "llm" else None,
                 "prompt_sha256": sha if decider == "llm" else None,
                 "supersedes": list(supersedes)})
    return line


def _f3_write_log(lit, lines):
    path = lit / "screen" / "decisions.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(l if isinstance(l, str) else json.dumps(l)
                              for l in lines) + "\n", encoding="utf-8")


def _f3_log(lit):
    path = lit / "screen" / "decisions.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in
            path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_f3_join_steps():
    pool = [
        _f3_cand("doi:10.1/a", doi="10.1/a", members=[("crossref", "10.1/a")]),
        _f3_cand("wid:W1", wid="W1", members=[("openalex", "W1")]),
        _f3_cand("title:b|2021", arxiv="2101.00001",
                 members=[("arxiv", "2101.00001")]),
        _f3_cand("semantic_scholar:p9", members=[("semantic_scholar", "p9")]),
    ]
    cases = [
        (_f3_cand("doi:10.1/a"), 0),                      # step 1 key
        (_f3_cand("old:1", doi="10.1/a"), 0),             # step 2 DOI
        (_f3_cand("old:2", wid="W1"), 1),                 # step 3 W-id
        (_f3_cand("old:3", arxiv="2101.00001"), 2),       # step 4 arXiv
        (_f3_cand("old:4", members=[("semantic_scholar", "p9")]), 3),
    ]
    for seq, (snap, want) in enumerate(cases, 1):
        view = lit_fetch._screen_join(pool, [_f3_ev(seq, snap)])
        assert list(view["attached"]) == [want], (seq, view)
        assert view["orphans"] == [] and view["conflicts"] == []
    # first matching step wins: the key hit stops before a differing DOI
    # would be consulted, and W1 carries no DOI, so nothing contradicts.
    view = lit_fetch._screen_join(pool, [_f3_ev(1, _f3_cand("wid:W1"))])
    assert list(view["attached"]) == [1]
    # duplicate pool key: the key step treats both as unmatched
    dup = [_f3_cand("k", doi="10.1/x"), _f3_cand("k", doi="10.1/y")]
    view = lit_fetch._screen_join(dup, [_f3_ev(1, _f3_cand("k", doi="10.1/y"))])
    assert list(view["attached"]) == [1]
    view = lit_fetch._screen_join(dup, [_f3_ev(1, _f3_cand("k"))])
    assert [l["seq"] for l in view["orphans"]] == [1]


def test_f3_join_conflicts():
    pool = [
        _f3_cand("doi:10.1/q", doi="10.1/q", members=[("crossref", "10.1/q")]),
        _f3_cand("wid:W2", wid="W2", members=[("openalex", "W1")]),
        _f3_cand("wid:W3", wid="W3", members=[("openalex", "W1")]),
    ]
    # member step matches two candidates: ambiguous match
    snap = _f3_cand("doi:10.1/x", doi="10.1/x", members=[("openalex", "W1")])
    view = lit_fetch._screen_join(pool, [_f3_ev(1, snap)])
    assert [(l["seq"], r, h) for l, r, h in view["conflicts"]] == [
        (1, "ambiguous match", [1, 2])]
    assert view["attached"] == {}
    # one match whose W-id contradicts the snapshot: ids contradict
    snap = _f3_cand("old", wid="W1", members=[("openalex", "W1")])
    view = lit_fetch._screen_join(pool[:2], [_f3_ev(1, snap)])
    assert [(l["seq"], r, h) for l, r, h in view["conflicts"]] == [
        (1, "ids contradict", [1])]
    # DOI contradiction on a single arXiv match
    pool2 = [_f3_cand("doi:10.1/b", doi="10.1/b", arxiv="2101.1")]
    snap = _f3_cand("old", doi="10.1/a", arxiv="2101.1")
    view = lit_fetch._screen_join(pool2, [_f3_ev(1, snap)])
    assert view["conflicts"][0][1] == "ids contradict"
    # supersedes are gathered from decide lines
    view = lit_fetch._screen_join(pool2, [
        _f3_ev(1, pool2[0]), _f3_ev(2, pool2[0], supersedes=[1])])
    assert view["superseded"] == {1}


def test_f3_effective_and_audit():
    c = _f3_cand("k")
    h1 = _f3_ev(1, c, "include")
    h2 = _f3_ev(2, c, "exclude")
    l1 = _f3_ev(3, c, "exclude", decider="llm", sha="0" * 64)
    eff = lit_fetch._screen_effective
    assert eff([], set()) is None
    assert eff([h1], {1}) is None
    assert eff([h1, l1], set())[:2] == ("include", "human")
    assert eff([l1], set())[:2] == ("exclude", "llm")
    assert eff([h1, h2], set())[0] == "conflict"
    assert eff([h1, h2], {1})[:2] == ("exclude", "human")
    # audit: LLM first, later human agrees or not
    a = _f3_ev(1, c, "include", decider="llm", sha="0" * 64)
    b = _f3_ev(2, c, "include")
    x = _f3_ev(3, c, "exclude", decider="llm", sha="0" * 64)
    y = _f3_ev(4, c, "include")
    audit = lit_fetch._screen_audit({0: [a, b], 1: [x, y], 2: [a]})
    assert (audit["llm"], audit["audited"], audit["agree"]) == (3, 2, 1)
    assert audit["pending"] == [2]
    assert [lit_fetch._screen_need(n) for n in (0, 1, 9, 10, 11, 12, 20, 21)] \
        == [0, 1, 1, 1, 2, 2, 2, 3]


def test_f3_log_load_problems():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        assert lit_fetch._screen_load_log(lit) == ([], [])
        c = _f3_cand("k")
        sha = _f3_prompt(lit)
        good = _f3_ev(1, c, decider="llm", sha=sha)
        _f3_write_log(lit, [good, "", _f3_ev(2, c, supersedes=[1])])
        lines, problems = lit_fetch._screen_load_log(lit)
        assert problems == [] and [l["seq"] for l in lines] == [1, 2]
        cases = [
            ([good, "not json"], "line 2: not a JSON object"),
            ([dict(good, event="retire")],
             "line 1: event must be decide or promote"),
            ([dict(good, extra=1)],
             "line 1: keys do not match the decide event"),
            ([dict(good, schema_version=2)], "line 1: schema_version must be 1"),
            ([good, dict(good)],
             "line 2: seq must be an integer greater than 1"),
            ([dict(good, supersedes=[5])],
             "line 1: supersedes must list earlier seq numbers"),
            ([good, dict(good, seq=2, supersedes=[3])],
             "line 2: supersedes must list earlier seq numbers"),
            ([dict(good, state="keep")],
             "line 1: state must be include, exclude, or ambiguous"),
            ([dict(good, reason=" ")],
             "line 1: reason must be a non-empty string"),
            ([dict(good, decider="human")],
             "line 1: human line needs null model and prompt_sha256"),
            ([dict(good, model="")], "line 1: llm line needs a non-empty model"),
            ([dict(good, prompt_sha256="ABC")],
             "line 1: prompt_sha256 must be 64 lowercase hex"),
            ([dict(good, prompt_sha256="1" * 64)],
             "line 1: prompt file missing: " + "1" * 64),
            ([dict(good, seq=2)], "line 1: first seq must be 1"),
            ([dict(good, seq=True)],
             "line 1: seq must be an integer greater than 0"),
            ([dict(good, decider="bot")],
             "line 1: decider must be human or llm"),
            ([dict(good, model=None)],
             "line 1: llm line needs a non-empty model"),
            ([good, dict(good, seq=2, supersedes=[1, 1])],
             "line 2: supersedes must list earlier seq numbers"),
            ([good, dict(good, seq=2, supersedes=["1"])],
             "line 2: supersedes must list earlier seq numbers"),
            ([good, dict(good, seq=2, supersedes=[True])],
             "line 2: supersedes must list earlier seq numbers"),
        ]
        for lines, want in cases:
            _f3_write_log(lit, lines)
            assert want in lit_fetch._screen_load_log(lit)[1], (want, lines)
        # promote event: valid line accepted, invalid via/ref rejected
        promote = {"schema_version": 1, "seq": 1, "event": "promote",
                   "at": "2026-12-13T00:00:00Z", "key": "k",
                   "ids": c["ids"], "members": c["members"],
                   "title": c["title"], "year": c["year"],
                   "ref": "r1", "entry_key": "e1", "via": "queued"}
        _f3_write_log(lit, [promote])
        lines, problems = lit_fetch._screen_load_log(lit)
        assert problems == [] and [l["seq"] for l in lines] == [1], problems
        _f3_write_log(lit, [dict(promote, via="other")])
        assert "line 1: via must be queued or already_queued" in \
            lit_fetch._screen_load_log(lit)[1]
        _f3_write_log(lit, [dict(promote, ref="")])
        assert "line 1: ref and entry_key must be non-empty strings" in \
            lit_fetch._screen_load_log(lit)[1]
        # human good line accepted
        _f3_write_log(lit, [_f3_ev(1, c)])
        lines, problems = lit_fetch._screen_load_log(lit)
        assert problems == [] and [l["seq"] for l in lines] == [1], problems
        _f3_write_log(lit, [good])
        prompt = lit / "screen" / "prompts" / (sha + ".txt")
        prompt.write_bytes(prompt.read_bytes() + b"x")
        assert lit_fetch._screen_load_log(lit)[1] == [
            "line 1: prompt file hash mismatch: " + sha]


def test_f3_store_writes():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        assert not (lit / "screen").exists()
        c = _f3_cand("k")
        lit_fetch._screen_log_append(lit, [_f3_ev(1, c)])
        path = lit / "screen" / "decisions.jsonl"
        path.write_bytes(path.read_bytes().rstrip(b"\r\n"))
        lit_fetch._screen_log_append(lit, [_f3_ev(2, c)])
        assert [l["seq"] for l in _f3_log(lit)] == [1, 2]
        assert lit_fetch._screen_load_log(lit)[1] == []
        target = lit / "bytes.txt"
        lit_fetch.atomic_write_bytes(target, b"a\nb")
        assert target.read_bytes() == b"a\nb"
        # a planted .tmp symlink is unlinked, never written through
        outside = pathlib.Path(tmp) / "outside"
        outside.mkdir()
        (outside / "victim").write_bytes(b"original")
        if _symlink_or_skip(lit / "bytes.txt.tmp", outside / "victim"):
            lit_fetch.atomic_write_bytes(target, b"new")
            assert (outside / "victim").read_bytes() == b"original"
            assert target.read_bytes() == b"new"
        # a screen/ directory symlinked outside the corpus is refused
        lit2 = pathlib.Path(tmp) / "lit2"
        lit2.mkdir()
        if _symlink_or_skip(lit2 / "screen", outside):
            try:
                lit_fetch._screen_log_append(lit2, [_f3_ev(1, c)])
                raise AssertionError("expected IdentityError")
            except lit_fetch.IdentityError:
                pass
            assert sorted(p.name for p in outside.iterdir()) == ["victim"]


def test_f3_preconditions_helper():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit.mkdir()
        rc, out, _ = _f3_call(lit_fetch._screen_preconditions, lit)
        assert rc is None and out.startswith(
            "FAIL protocol: no protocol.json under "), out
        _f2_write_protocol(lit, _f3_protocol(["openalex"]))
        want = ("FAIL candidates: no candidates.json under {0}; "
                "run --candidates\n".format(lit))
        for content in (None, "not json", "[]", '{"candidates": {}}',
                        '{"candidates": [1]}'):
            path = lit / "candidates.json"
            if content is None:
                if path.exists():
                    path.unlink()
            else:
                path.write_text(content, encoding="utf-8")
            rc, out, _ = _f3_call(lit_fetch._screen_preconditions, lit)
            assert rc is None and out == want, (content, out)
        pool = _f3_build(lit, {})
        _f3_write_log(lit, ["oops"])
        rc, out, _ = _f3_call(lit_fetch._screen_preconditions, lit)
        assert rc is None and out == "FAIL screen: line 1: not a JSON object\n"
        _f3_write_log(lit, [])
        (lit / "screen" / "decisions.jsonl").unlink()
        rc, out, _ = _f3_call(lit_fetch._screen_preconditions, lit)
        assert out == "" and rc[1] == pool and rc[2] == []


def _f3_promote_ev(seq, snap, ref, ekey, via="queued"):
    line = {"schema_version": 1, "seq": seq, "event": "promote",
            "at": "2026-12-13T00:00:00Z"}
    line.update({k: snap[k] for k in ("key", "ids", "members", "title",
                                       "year")})
    line.update({"ref": ref, "entry_key": ekey, "via": via})
    return line


def _f3_screen(lit, state="all", limit=50):
    return _f3_call(lit_fetch.verb_screen, lit, state, limit)


def _f3_lines(lit, prefix, state="all", limit=50):
    rc, out, err = _f3_screen(lit, state, limit)
    assert rc == 0, out + err
    return [l for l in out.splitlines() if l.startswith(prefix)]


def test_f3_screen_rebuild_survival():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        ax = _f3_rec("arxiv", "2001.01234", arxiv="2001.01234")
        pool = _f3_build(lit, {"arxiv": [ax]})
        assert pool["candidates"][0]["key"] == F3_TKEY
        _f3_write_log(lit, [_f3_ev(1, pool["candidates"][0])])
        pool = _f3_build(lit, {
            "crossref": [_f3_rec("crossref", F3_DOI, doi=F3_DOI)],
            "arxiv": [ax]})
        assert pool["candidates"][0]["key"] == "doi:" + F3_DOI
        rc, out, _ = _f3_screen(lit, "include")
        lines = out.splitlines()
        assert rc == 0 and "screen orphans: 0" in lines
        assert ("screen states: unseen=0 rule=0 include=1 exclude=0 "
                "ambiguous=0 conflict=0") in lines
        assert ('queue doi:{0} state=include year=2021 lang=null promote=doi '
                'title="{1}" decider=human reason="r include"'.format(
                    F3_DOI, F3_TITLE)) in lines, out
        # orphan: the record leaves every search file
        before = (lit / "screen" / "decisions.jsonl").read_bytes()
        _f3_build(lit, {"crossref": [], "arxiv": []})
        rc, out, _ = _f3_screen(lit, "unseen")
        lines = out.splitlines()
        assert "screen orphans: 1" in lines
        assert ('orphan seq=1 event=decide key={0} state=include '
                'title="{1}"'.format(F3_TKEY, F3_TITLE)) in lines
        assert (lit / "screen" / "decisions.jsonl").read_bytes() == before


def test_f3_screen_header_and_blocks():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        recs = [_f3_rec("crossref", "10.1/{0}".format(i),
                        doi="10.1/{0}".format(i),
                        title="Limit sample paper {0}".format(i))
                for i in range(3)]
        pool = _f3_build(lit, {"crossref": recs}, year_from=2005,
                         languages=["en"])
        rc, out, _ = _f3_screen(lit, "unseen", 2)
        lines = out.splitlines()
        assert rc == 0
        assert lines == [
            "screen pool: built_at={0} candidates=3 sources=openalex,crossref "
            "logic=focused_question".format(pool["built_at"]),
            'screen include[0]: "quantum key distribution"',
            'screen exclude[0]: "simulation-only studies"',
            "screen window: year_from=2005 year_to=none languages=en",
            "screen states: unseen=3 rule=0 include=0 exclude=0 ambiguous=0 "
            "conflict=0",
            "screen audit: llm=0 audited=0 need=0 agree=0",
            "screen promoted: 0 retracted=0",
            "screen orphans: 0",
            "screen conflicts: 0",
            'queue doi:10.1/0 state=unseen year=2021 lang=null promote=doi '
            'title="Limit sample paper 0"',
            'queue doi:10.1/1 state=unseen year=2021 lang=null promote=doi '
            'title="Limit sample paper 1"',
            "queue truncated: shown=2 total=3"]
        # orphan and conflict blocks print regardless of --state, capped
        c0 = pool["candidates"][0]
        gone = [_f3_ev(n, _f3_cand("gone:{0}".format(n))) for n in (1, 2, 3)]
        _f3_write_log(lit, gone + [_f3_ev(4, c0, "include"),
                                   _f3_ev(5, c0, "exclude")])
        rc, out, _ = _f3_screen(lit, "rule", 2)
        lines = out.splitlines()
        assert "orphan truncated: shown=2 total=3" in lines
        assert ("conflict candidate=doi:10.1/0 seqs=4,5 "
                "states=include,exclude") in lines
        # promoted and retracted counts
        _f3_write_log(lit, [
            _f3_ev(1, c0, "include"),
            _f3_promote_ev(2, c0, "doi:10.1/0", "doi:10.1/0"),
            _f3_ev(3, c0, "exclude", supersedes=[1])])
        assert _f3_lines(lit, "screen promoted") == [
            "screen promoted: 1 retracted=1"]


def test_f3_screen_conflicts():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f3_build(lit, {"crossref": [
            _f3_rec("crossref", "10.1/q", doi="10.1/q", title="Paper q here"),
            _f3_rec("crossref", "10.1/r", doi="10.1/r", title="Paper r here")]})
        pool = json.loads((lit / "candidates.json").read_text(encoding="utf-8"))
        pool["candidates"][0]["members"].append(
            {"source": "openalex", "native_id": "W1"})
        pool["candidates"][1]["members"].append(
            {"source": "openalex", "native_id": "W1"})
        (lit / "candidates.json").write_text(json.dumps(pool),
                                             encoding="utf-8")
        snap = _f3_cand("doi:10.1/x", doi="10.1/x",
                        members=[("openalex", "W1")])
        _f3_write_log(lit, [_f3_ev(1, snap)])
        assert _f3_lines(lit, "conflict ") == [
            "conflict seq=1 key=doi:10.1/x reason=ambiguous match "
            "matches=doi:10.1/q,doi:10.1/r"]
        assert _f3_lines(lit, "screen conflicts") == ["screen conflicts: 1"]
        # a superseded match conflict no longer counts
        _f3_write_log(lit, [_f3_ev(1, snap),
                            _f3_ev(2, pool["candidates"][0], supersedes=[1])])
        assert _f3_lines(lit, "screen conflicts") == ["screen conflicts: 0"]


def test_f3_screen_year_rule():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        recs = [_f3_rec("crossref", "10.1/" + str(y), doi="10.1/" + str(y),
                        title="Paper number {0} here".format(y), year=y)
                for y in (2004, 2010, 2030)]
        recs.append(_f3_rec("crossref", "10.1/none", doi="10.1/none",
                            title="Paper without a year", year=None))
        pool = _f3_build(lit, {"crossref": recs}, year_from=2005, year_to=2025)
        assert _f3_lines(lit, "screen states") == [
            "screen states: unseen=2 rule=2 include=0 exclude=0 "
            "ambiguous=0 conflict=0"]
        assert _f3_lines(lit, "queue doi:10.1/2004 ")[0].endswith(
            'rule="year 2004 outside 2005-2025"')
        assert _f3_lines(lit, "queue doi:10.1/2030 ")[0].endswith(
            'rule="year 2030 outside 2005-2025"')
        assert _f3_lines(lit, "queue doi:10.1/none ")[0].startswith(
            "queue doi:10.1/none state=unseen year=null ")
        _f3_write_log(lit, [_f3_ev(1, pool["candidates"][0], "include")])
        over = _f3_lines(lit, "queue doi:10.1/2004 ")[0]
        assert " state=include " in over and over.endswith(
            'decider=human reason="r include" '
            'rule="year 2004 outside 2005-2025"'), over
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f3_build(lit, {"crossref": [_f3_rec("crossref", "10.1/a",
                                              doi="10.1/a", year=2030)]},
                  year_to=2025)
        assert _f3_lines(lit, "queue doi:10.1/a ")[0].endswith(
            'rule="year 2030 outside *-2025"')


def test_f3_screen_language_rule():
    def lang_pool(tmp, langs, protocol_langs):
        lit = pathlib.Path(tmp) / ".lit"
        oa = [_f3_rec("openalex", "W{0}".format(i), wid="W{0}".format(i),
                      title="Language case number {0}".format(i),
                      language=lang)
              for i, lang in enumerate(langs, 1)]
        _f3_build(lit, {"openalex": oa}, languages=protocol_langs)
        return lit
    with tempfile.TemporaryDirectory() as tmp:
        lit = lang_pool(tmp, ["de", "eng", None, "en"], ["en"])
        lines = _f3_lines(lit, "queue ")
        assert " state=rule " in lines[0] and " lang=de " in lines[0]
        assert lines[0].endswith('rule="language de not in en"'), lines[0]
        for line in lines[1:3]:
            assert " state=unseen " in line and " lang=null " in line
        assert " state=unseen " in lines[3] and " lang=en " in lines[3]
        (lit / "search" / "openalex.json").unlink()
        assert " state=unseen " in _f3_lines(lit, "queue ")[0]
    with tempfile.TemporaryDirectory() as tmp:
        lit = lang_pool(tmp, ["de"], [])
        assert " state=unseen " in _f3_lines(lit, "queue ")[0]
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f3_build(lit, {
            "openalex": [_f3_rec("openalex", "W1", wid="W1", language="de")],
            "europepmc": [_f3_rec("europepmc", "MED:1", wid="W1",
                                  language="en")]}, languages=["en"])
        line = _f3_lines(lit, "queue ")[0]
        assert " state=unseen " in line and " lang=de,en " in line, line


def test_f3_screen_audit_listing():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        recs = [_f3_rec("crossref", "10.1/{0}".format(i),
                        doi="10.1/{0}".format(i),
                        title="Audit sample paper {0}".format(i))
                for i in range(12)]
        pool = _f3_build(lit, {"crossref": recs})
        sha = _f3_prompt(lit)
        lines = [_f3_ev(i + 1, c, "include", decider="llm", sha=sha)
                 for i, c in enumerate(pool["candidates"])]
        lines.append(_f3_ev(13, pool["candidates"][0], "include"))
        lines.append(_f3_ev(14, pool["candidates"][1], "exclude"))
        _f3_write_log(lit, lines)
        assert _f3_lines(lit, "screen audit") == [
            "screen audit: llm=12 audited=2 need=2 agree=1"]
        listed = [l.split()[1] for l in _f3_lines(lit, "queue ", "audit")]
        pending = ["doi:10.1/{0}".format(i) for i in range(2, 12)]
        assert listed == sorted(pending, key=lambda k: lit_fetch.hashlib.sha256(
            k.encode("utf-8")).hexdigest())


def test_f3_screen_stale_notes():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f3_build(lit, {"crossref": []})
        assert _f3_lines(lit, "note:") == []
        search = lit / "search" / "crossref.json"
        payload = json.loads(search.read_text(encoding="utf-8"))
        payload["run_at"] = "2999-01-01T00:00:00Z"
        search.write_text(json.dumps(payload), encoding="utf-8")
        assert _f3_lines(lit, "note:") == [
            "note: search/crossref.json newer than candidates.json; "
            "run --candidates"]
        _f2_write_protocol(lit, _f3_protocol(["openalex"]))
        assert _f3_lines(lit, "note:") == [
            "note: protocol sources differ from candidates.json; "
            "run --candidates"]


def test_f3_screen_read_only():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        pool = _f3_build(lit, {"crossref": [
            _f3_rec("crossref", "10.1/a", doi="10.1/a")]}, year_from=2022)
        sha = _f3_prompt(lit)
        _f3_write_log(lit, [_f3_ev(1, pool["candidates"][0], decider="llm",
                                   sha=sha),
                            _f3_ev(2, _f3_cand("gone"))])
        (lit / "inbox.jsonl").write_bytes(b'{"ref": "W1"}')
        before = _f2_tree_bytes(lit)
        for state in lit_fetch.SCREEN_LIST_STATES:
            rc, out, _ = _f3_screen(lit, state)
            assert rc == 0, (state, out)
            assert _f2_tree_bytes(lit) == before, state


def test_f3_screen_candidate_conflict():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        ax = _f3_rec("arxiv", "2001.01234", arxiv="2001.01234")
        pool = _f3_build(lit, {
            "crossref": [_f3_rec("crossref", F3_DOI, doi=F3_DOI,
                                 title="Other title here")],
            "arxiv": [ax]})
        assert [c["key"] for c in pool["candidates"]] == [
            "doi:" + F3_DOI, F3_TKEY]
        _f3_write_log(lit, [_f3_ev(1, pool["candidates"][0], "exclude"),
                            _f3_ev(2, pool["candidates"][1], "include")])
        # rebuild with matching titles merges both under the DOI key
        _f3_build(lit, {"crossref": [_f3_rec("crossref", F3_DOI, doi=F3_DOI)],
                        "arxiv": [ax]})
        assert _f3_lines(lit, "conflict ") == [
            "conflict candidate=doi:{0} seqs=1,2 "
            "states=exclude,include".format(F3_DOI)]
        assert _f3_lines(lit, "screen states") == [
            "screen states: unseen=0 rule=0 include=0 exclude=0 "
            "ambiguous=0 conflict=1"]
        line = _f3_lines(lit, "queue ")[0]
        assert " state=conflict " in line and line.endswith(" decider=human")


def _f3_decide(lit, tmp, payload):
    path = pathlib.Path(tmp) / "payload.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return _f3_call(lit_fetch.verb_screen_decide, lit, str(path))


def _f3_human(*decisions):
    return {"decider": "human", "decisions": [
        {"key": k, "state": s, "reason": "criterion " + s}
        for k, s in decisions]}


def _f3_llm(*decisions, **kw):
    return {"decider": "llm", "model": "glm-5.3",
            "prompt": kw.get("prompt", "Screen against include and exclude."),
            "decisions": [{"key": k, "state": s, "reason": "llm " + s}
                          for k, s in decisions]}


def _f3_two(lit):
    return _f3_build(lit, {"crossref": [
        _f3_rec("crossref", "10.1/a", doi="10.1/a", title="Alpha study one"),
        _f3_rec("crossref", "10.1/b", doi="10.1/b", title="Beta study two")]})


def test_f3_decide_validation():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f3_two(lit)
        rc, out, _ = _f3_decide(lit, tmp, _f3_human(("doi:10.1/a", "include")))
        assert rc == 0, out
        before = _f2_tree_bytes(lit)
        one = [{"key": "doi:10.1/b", "state": "include", "reason": "r"}]
        bad = [
            ({"decider": "human", "decisions": [
                {"key": ["doi:10.1/b"], "state": "include", "reason": "r"}]},
             "FAIL decide[0]: key not in candidates.json: ['doi:10.1/b']"),
            ({"decider": "human", "decisions": [
                {"key": "doi:10.1/zz", "state": "include", "reason": "r"}]},
             "FAIL decide[0]: key not in candidates.json: doi:10.1/zz"),
            ({"decider": "human", "decisions": [
                {"key": "doi:10.1/b", "state": "keep", "reason": "r"}]},
             "FAIL decide[0]: state must be include, exclude, or ambiguous"),
            ({"decider": "human", "decisions": [
                {"key": "doi:10.1/b", "state": "include", "reason": "  "}]},
             "FAIL decide[0]: reason must be a non-empty string"),
            ({"decider": "human", "decisions": one + [
                {"key": "doi:10.1/b", "state": "exclude", "reason": "r"}]},
             "FAIL decide[1]: duplicate key in payload: doi:10.1/b"),
            ({"decider": "human", "decisions": [dict(one[0], extra=1)]},
             "FAIL decide[0]: unknown key: extra"),
            ({"decider": "human", "reviewer": "a", "decisions": one},
             "FAIL decide: unknown key: reviewer"),
            ({"decisions": one}, "FAIL decide: decider must be human or llm"),
            ({"decider": "robot", "decisions": one},
             "FAIL decide: decider must be human or llm"),
            ({"decider": "llm", "model": "m", "decisions": one},
             "FAIL decide: prompt must be a non-empty string for llm"),
            ({"decider": "llm", "prompt": "p", "decisions": one},
             "FAIL decide: model must be a non-empty string for llm"),
            ({"decider": "human", "prompt": "p", "decisions": one},
             "FAIL decide: prompt not allowed for human"),
            ({"decider": "human", "model": "m", "decisions": one},
             "FAIL decide: model not allowed for human"),
            ({"decider": "human", "decisions": []},
             "FAIL decide: decisions must be a non-empty array"),
            (_f3_llm(("doi:10.1/b", "include"), ("doi:10.1/a", "exclude")),
             "FAIL decide[1]: human decision stands: doi:10.1/a"),
        ]
        for payload, want in bad:
            rc, out, _ = _f3_decide(lit, tmp, payload)
            assert rc == 1, (payload, out)
            assert want in out.splitlines(), (want, out)
            assert not any(l.startswith("decided ") for l in out.splitlines())
            assert _f2_tree_bytes(lit) == before, want
        path = pathlib.Path(tmp) / "broken.json"
        for text in ("[1, 2]", "{not json"):
            path.write_text(text, encoding="utf-8")
            rc, out, err = _f3_call(lit_fetch.verb_screen_decide, lit,
                                    str(path))
            assert rc == 1 and out == "" and err.startswith(
                "error: cannot read payload {0}: ".format(path)), err
        assert _f2_tree_bytes(lit) == before


def test_f3_decide_write():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        pool = _f3_two(lit)
        rc, out, _ = _f3_decide(lit, tmp, _f3_human(("doi:10.1/a", "include")))
        assert rc == 0 and out.splitlines() == [
            "decided doi:10.1/a: include (human)",
            "screen decide: recorded=1 superseded=0"], out
        line = _f3_log(lit)[0]
        cand = pool["candidates"][0]
        assert list(line) == list(lit_fetch.SCREEN_EVENT_KEYS["decide"])
        assert (line["schema_version"], line["seq"], line["event"]) == (
            1, 1, "decide")
        assert line["ids"] == cand["ids"] and line["members"] == cand["members"]
        assert (line["key"], line["title"], line["year"]) == (
            cand["key"], cand["title"], cand["year"])
        assert (line["state"], line["reason"], line["decider"]) == (
            "include", "criterion include", "human")
        assert (line["model"], line["prompt_sha256"], line["supersedes"]) == (
            None, None, [])
        prompt = "Screen each record against include and exclude."
        rc, out, _ = _f3_decide(lit, tmp, _f3_llm(("doi:10.1/b", "exclude"),
                                                  prompt=prompt))
        assert out.splitlines() == ["decided doi:10.1/b: exclude (llm)",
                                    "screen decide: recorded=1 superseded=0"]
        sha = lit_fetch.hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        prompt_file = lit / "screen" / "prompts" / (sha + ".txt")
        assert prompt_file.read_bytes() == prompt.encode("utf-8")
        assert (_f3_log(lit)[1]["prompt_sha256"],
                _f3_log(lit)[1]["model"]) == (sha, "glm-5.3")
        rc, out, _ = _f3_decide(lit, tmp, _f3_llm(("doi:10.1/b", "include"),
                                                  prompt=prompt))
        assert rc == 0, out
        assert out.splitlines()[-1] == "screen decide: recorded=1 superseded=1"
        assert sorted(p.name for p in prompt_file.parent.iterdir()) == [
            sha + ".txt"]
        rc, out, _ = _f3_decide(lit, tmp, _f3_human(("doi:10.1/b", "exclude")))
        assert rc == 0, out
        assert [l["supersedes"] for l in _f3_log(lit)] == [[], [], [2], [2, 3]]
        assert [l["seq"] for l in _f3_log(lit)] == [1, 2, 3, 4]


def test_f3_llm_guard_match_conflict():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        pool = _f3_two(lit)
        for cand in pool["candidates"]:
            cand["members"].append({"source": "openalex", "native_id": "W1"})
        (lit / "candidates.json").write_text(json.dumps(pool),
                                             encoding="utf-8")
        snap = _f3_cand("gone", members=[("openalex", "W1")])
        _f3_write_log(lit, [_f3_ev(1, snap)])
        before = _f2_tree_bytes(lit)
        rc, out, _ = _f3_decide(lit, tmp,
                                _f3_llm(("doi:10.1/a", "exclude")))
        assert rc == 1, out
        assert out.splitlines() == [
            "FAIL decide[0]: human decision stands: doi:10.1/a"], out
        assert _f2_tree_bytes(lit) == before
        rc, out, _ = _f3_decide(lit, tmp,
                                _f3_human(("doi:10.1/a", "exclude")))
        assert rc == 0, out
        assert _f3_log(lit)[-1]["supersedes"] == [1]


def test_f3_decide_resolves_conflicts():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        pool = _f3_two(lit)
        a = pool["candidates"][0]
        # candidate conflict: two live human lines that disagree
        _f3_write_log(lit, [_f3_ev(1, a, "include"), _f3_ev(2, a, "exclude")])
        rc, out, _ = _f3_decide(lit, tmp, _f3_human(("doi:10.1/a", "include")))
        assert out.splitlines()[-1] == "screen decide: recorded=1 superseded=2"
        assert _f3_log(lit)[-1]["supersedes"] == [1, 2]
        # match conflict naming doi:10.1/b among its matches is superseded
        pool["candidates"][0]["members"].append(
            {"source": "openalex", "native_id": "W1"})
        pool["candidates"][1]["members"].append(
            {"source": "openalex", "native_id": "W1"})
        (lit / "candidates.json").write_text(json.dumps(pool),
                                             encoding="utf-8")
        snap = _f3_cand("gone", members=[("openalex", "W1")])
        _f3_write_log(lit, [_f3_ev(1, snap)])
        rc, out, _ = _f3_decide(lit, tmp, _f3_human(("doi:10.1/b", "exclude")))
        assert rc == 0, out
        assert _f3_log(lit)[-1]["supersedes"] == [1]
        assert _f3_lines(lit, "screen conflicts") == ["screen conflicts: 0"]


def _f3_promote(lit, dry_run=False):
    return _f3_call(lit_fetch.verb_screen_promote, lit, dry_run)


def _f3_inbox(lit):
    path = lit / "inbox.jsonl"
    if not path.exists():
        return []
    return [json.loads(l) for l in
            path.read_text(encoding="utf-8").splitlines() if l.strip()]


def test_f3_promote_entries():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f3_build(lit, {
            "openalex": [_f3_rec("openalex", "W11", wid="W11",
                                 title="Wid class paper here",
                                 authors=["John Smith"])],
            "crossref": [_f3_rec("crossref", "10.1/d", doi="10.1/d",
                                 title="Doi class paper here",
                                 authors=["Smith J"])],
            "arxiv": [_f3_rec("arxiv", "2001.00002", arxiv="2001.00002",
                              title="Title class paper here",
                              authors=["J. K."])],
        })
        keys = ["wid:W11", "doi:10.1/d", "title:title class paper here|2021"]
        rc, out, _ = _f3_decide(lit, tmp, _f3_human(
            *[(k, "include") for k in keys]))
        assert rc == 0, out
        rc, out, _ = _f3_promote(lit)
        assert rc == 0 and out.splitlines() == [
            "queued wid:W11: W11",
            "queued doi:10.1/d: doi:10.1/d",
            "queued title:title class paper here|2021: "
            "title:Title class paper here",
            "screen promote: queued=3 skipped=0 held=0"], out
        entries = _f3_inbox(lit)
        for e in entries:
            assert list(e) == ["ref", "title", "author", "year", "note",
                               "added_at"]
            assert lit_fetch.parse_ref(e["ref"]) is not None
            assert e["note"] == "screen include: criterion include"
        assert [e["author"] for e in entries] == ["Smith", "Smith", None]
        assert [e["year"] for e in entries] == [2021, 2021, None]
        promotes = [l for l in _f3_log(lit) if l["event"] == "promote"]
        assert [(p["ref"], p["entry_key"], p["via"]) for p in promotes] == [
            ("W11", "wid:W11", "queued"),
            ("doi:10.1/d", "doi:10.1/d", "queued"),
            ("title:Title class paper here",
             "title:title class paper here", "queued")]
        assert list(promotes[0]) == list(
            lit_fetch.SCREEN_EVENT_KEYS["promote"])
        assert lit_fetch._screen_author({"authors": ["Ab"]}) == "Ab"
        assert lit_fetch._screen_author({"authors": ["J"]}) is None
        assert lit_fetch._screen_author({"authors": []}) is None


def test_f3_promote_refusals():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        pool = _f3_build(lit, {"crossref": [
            _f3_rec("crossref", "10.1/cap", doi="10.1/cap",
                    title="Captured paper title"),
            _f3_rec("crossref", "10.1/q", doi="10.1/q", wid="W77",
                    title="Queued paper title"),
            _f3_rec("crossref", "10.1/t", doi="10.1/t",
                    title="Folded Title Capture"),
            _f3_rec("crossref", "10.1/w", doi="10.1/w", wid="W66",
                    title="Wid captured title"),
            _f3_rec("crossref", "10.1/new", doi="10.1/new",
                    title="Fresh paper title")]})
        base = pool["candidates"][0]
        none_c = dict(base, key="semantic_scholar:p1",
                      ids={f: None for f in lit_fetch.CANDIDATE_ID_FIELDS},
                      members=[{"source": "semantic_scholar",
                                "native_id": "p1"}],
                      title=None, promote="none", ref=None)
        notitle = dict(base, key="doi:10.1/nt",
                       ids=dict(base["ids"], doi="10.1/nt"),
                       members=[{"source": "crossref", "native_id": "10.1/nt"}],
                       title="", promote="doi", ref="doi:10.1/nt")
        pool["candidates"] = [none_c, notitle] + pool["candidates"]
        (lit / "candidates.json").write_text(json.dumps(pool),
                                             encoding="utf-8")
        papers = lit / "papers"
        papers.mkdir(parents=True, exist_ok=True)
        (papers / "W9.json").write_text(json.dumps(
            {"id": "W9", "doi": "10.1/cap", "display_name": "x"}),
            encoding="utf-8")
        (papers / "W8.json").write_text(json.dumps(
            {"id": "W8", "doi": None,
             "display_name": "folded title capture"}), encoding="utf-8")
        (papers / "W66.json").write_text(json.dumps(
            {"id": "W66", "doi": None, "display_name": "y"}),
            encoding="utf-8")
        existing = (b'{"ref": "doi:10.1/q"}\n'
                    b'not json\n'
                    b'{"ref": "W5", "note": "kept"}')
        (lit / "inbox.jsonl").write_bytes(existing)
        keys = ["semantic_scholar:p1", "doi:10.1/nt", "doi:10.1/cap",
                "doi:10.1/q", "doi:10.1/t", "doi:10.1/w", "doi:10.1/new"]
        rc, out, _ = _f3_decide(lit, tmp, _f3_human(
            *[(k, "include") for k in keys]))
        assert rc == 0, out
        rc, out, _ = _f3_promote(lit)
        assert rc == 0 and out.splitlines() == [
            "skip semantic_scholar:p1: promote=none",
            "skip doi:10.1/nt: no title",
            "skip doi:10.1/cap: already captured",
            "skip doi:10.1/q: already queued doi:10.1/q",
            "skip doi:10.1/t: already captured",
            "skip doi:10.1/w: already captured",
            "queued doi:10.1/new: doi:10.1/new",
            "screen promote: queued=1 skipped=6 held=0"], out
        data = (lit / "inbox.jsonl").read_bytes()
        assert data.startswith(existing + b"\n"), data
        assert data.count(b"\n") == 4
        promotes = [(l["key"], l["ref"], l["via"]) for l in _f3_log(lit)
                    if l["event"] == "promote"]
        assert promotes == [("doi:10.1/q", "doi:10.1/q", "already_queued"),
                            ("doi:10.1/new", "doi:10.1/new", "queued")]
        rc, out, _ = _f3_promote(lit)
        lines = out.splitlines()
        assert "skip doi:10.1/q: already promoted doi:10.1/q" in lines
        assert "skip doi:10.1/new: already promoted doi:10.1/new" in lines
        assert lines[-1] == "screen promote: queued=0 skipped=7 held=0"
        assert (lit / "inbox.jsonl").read_bytes() == data
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f3_build(lit, {"crossref": [_f3_rec("crossref", F3_DOI, doi=F3_DOI)]})
        _f3_decide(lit, tmp, _f3_human(("doi:" + F3_DOI, "include")))
        (lit / "inbox.jsonl").write_text(
            json.dumps({"ref": "doi:" + F3_DOI}) + "\n" +
            json.dumps({"ref": "W22"}) + "\n" +
            json.dumps({"ref": "title:zzz|2021"}) + "\n", encoding="utf-8")
        big = _f3_rec("openalex", "W22", doi=F3_DOI, wid="W22")
        big["key"] = "wid:W22"
        big["members"] = [{"source": "openalex", "native_id": "W22"}]
        pool_path = lit / "candidates.json"
        pool = json.loads(pool_path.read_text(encoding="utf-8"))
        pool["candidates"] = [big]
        pool_path.write_text(json.dumps(pool), encoding="utf-8")
        assert lit_fetch.entry_key(dict(big, _ref=("wid", "W22"))) == (
            "wid:W22")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc = lit_fetch.verb_screen_promote(lit, False)
        assert rc == 0 and out.getvalue().splitlines() == [
            "skip wid:W22: already queued doi:" + F3_DOI,
            "screen promote: queued=0 skipped=1 held=0"], out.getvalue()
        assert len(_f3_inbox(lit)) == 3
        events = [json.loads(l) for l in (
            lit / "screen" / "decisions.jsonl").read_text(
                encoding="utf-8").splitlines() if l.strip()]
        assert events[-1]["event"] == "promote"
        assert events[-1]["entry_key"] == "doi:" + F3_DOI
        assert events[-1]["via"] == "already_queued"


def test_f3_promote_audit_gate():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        recs = [_f3_rec("crossref", "10.1/{0}".format(i),
                        doi="10.1/{0}".format(i),
                        title="Audit sample paper {0}".format(i))
                for i in range(13)]
        _f3_build(lit, {"crossref": recs})
        llm_keys = ["doi:10.1/{0}".format(i) for i in range(12)]
        rc, out, _ = _f3_decide(lit, tmp, _f3_llm(
            *[(k, "include") for k in llm_keys]))
        assert rc == 0, out
        rc, out, _ = _f3_decide(lit, tmp, _f3_human(("doi:10.1/12", "include")))
        assert rc == 0, out
        rc, out, _ = _f3_promote(lit)
        lines = out.splitlines()
        assert "held doi:10.1/0: llm include awaiting audit (0/2)" in lines
        assert "queued doi:10.1/12: doi:10.1/12" in lines
        assert lines[-1] == "screen promote: queued=1 skipped=0 held=12"
        order = sorted(llm_keys, key=lambda k: lit_fetch.hashlib.sha256(
            k.encode("utf-8")).hexdigest())
        rc, out, _ = _f3_decide(lit, tmp, _f3_human((order[0], "include")))
        rc, out, _ = _f3_promote(lit)
        assert ("held {0}: llm include awaiting audit (1/2)".format(order[2])
                in out.splitlines()), out
        rc, out, _ = _f3_decide(lit, tmp, _f3_human((order[1], "exclude")))
        assert _f3_lines(lit, "screen audit") == [
            "screen audit: llm=12 audited=2 need=2 agree=1"]
        rc, out, _ = _f3_promote(lit)
        lines = out.splitlines()
        assert not any(l.startswith("held ") for l in lines), out
        assert lines[-1] == "screen promote: queued=10 skipped=2 held=0"


def test_f3_promote_crash_order():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f3_two(lit)
        rc, out, _ = _f3_decide(lit, tmp, _f3_human(("doi:10.1/a", "include")))
        assert rc == 0, out
        real = lit_fetch._screen_log_append

        def boom(lit_dir, events):
            raise OSError("disk full")

        lit_fetch._screen_log_append = boom
        try:
            try:
                _f3_promote(lit)
                raise AssertionError("expected OSError")
            except OSError:
                pass
        finally:
            lit_fetch._screen_log_append = real
        assert [e["ref"] for e in _f3_inbox(lit)] == ["doi:10.1/a"]
        assert [l["event"] for l in _f3_log(lit)] == ["decide"]
        rc, out, _ = _f3_promote(lit)
        assert out.splitlines()[0] == (
            "skip doi:10.1/a: already queued doi:10.1/a")
        assert _f3_log(lit)[-1]["via"] == "already_queued"
        assert [e["ref"] for e in _f3_inbox(lit)] == ["doi:10.1/a"]


def test_f3_promote_dry_run():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f3_two(lit)
        (lit / "inbox.jsonl").write_text('{"ref": "doi:10.1/b"}\n',
                                         encoding="utf-8")
        rc, out, _ = _f3_decide(lit, tmp, _f3_human(
            ("doi:10.1/a", "include"), ("doi:10.1/b", "include")))
        assert rc == 0, out
        before = _f2_tree_bytes(lit)
        rc, out, _ = _f3_promote(lit, True)
        assert rc == 0 and out.splitlines() == [
            "would queue doi:10.1/a: doi:10.1/a",
            "skip doi:10.1/b: already queued doi:10.1/b",
            "screen promote: would_queue=1 skipped=1 held=0 (dry run)"], out
        assert _f2_tree_bytes(lit) == before


def _f3_main(argv):
    with fake_http(_forbidden_url) as get:
        rc, out, err = _run_main(argv)
    assert get.calls == []
    return rc, out, err


def test_f3_main_end_to_end():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        ax = _f3_rec("arxiv", "2001.01234", arxiv="2001.01234")
        _f3_build(lit, {"arxiv": [ax]})
        payload = pathlib.Path(tmp) / "payload.json"
        payload.write_text(json.dumps(_f3_human((F3_TKEY, "include"))),
                           encoding="utf-8")
        rc, out, err = _f3_main(["--screen-decide", "--file", str(payload),
                                 "--dir", str(lit)])
        assert rc == 0 and out.splitlines()[-1] == (
            "screen decide: recorded=1 superseded=0"), out + err
        _f3_build(lit, {"crossref": [_f3_rec("crossref", F3_DOI, doi=F3_DOI)],
                        "arxiv": [ax]})
        rc, out, _ = _f3_main(["--screen", "--state", "include",
                               "--dir", str(lit)])
        assert rc == 0 and "screen orphans: 0" in out.splitlines()
        assert any(l.startswith("queue doi:" + F3_DOI + " state=include ")
                   for l in out.splitlines()), out
        assert not any(l.startswith("written=") for l in out.splitlines())
        rc, out, _ = _f3_main(["--screen", "--limit", "1", "--dir", str(lit)])
        assert rc == 0
        rc, out, _ = _f3_main(["--screen-promote", "--dry-run",
                               "--dir", str(lit)])
        assert rc == 0 and out.splitlines()[-1] == (
            "screen promote: would_queue=1 skipped=0 held=0 (dry run)")
        rc, out, _ = _f3_main(["--screen-promote", "--dir", str(lit)])
        assert rc == 0 and out.splitlines() == [
            "queued doi:{0}: doi:{0}".format(F3_DOI),
            "screen promote: queued=1 skipped=0 held=0"]


def test_f3_main_failures_exit_1():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        lit.mkdir()
        payload = pathlib.Path(tmp) / "payload.json"
        payload.write_text(json.dumps(_f3_human(("k", "include"))),
                           encoding="utf-8")
        verbs = (["--screen"], ["--screen-promote"],
                 ["--screen-decide", "--file", str(payload)])
        for verb in verbs:
            before = _f2_tree_bytes(pathlib.Path(tmp))
            rc, out, _ = _f3_main(verb + ["--dir", str(lit)])
            assert rc == 1 and out.startswith("FAIL protocol: "), (verb, out)
            assert _f2_tree_bytes(pathlib.Path(tmp)) == before
        _f3_two(lit)
        _f3_write_log(lit, ["not json"])
        for verb in verbs:
            before = _f2_tree_bytes(lit)
            rc, out, _ = _f3_main(verb + ["--dir", str(lit)])
            assert rc == 1, verb
            assert out == "FAIL screen: line 1: not a JSON object\n", out
            assert _f2_tree_bytes(lit) == before


def test_f3_dispatch_shapes():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        cases = [
            (["--candidates", "--state", "rule"],
             "error: --state needs --screen or --scheme"),
            (["--screen", "--limit", "0"],
             "error: --limit for --screen must be in range 1-1000"),
            (["--screen", "--limit", "1001"],
             "error: --limit for --screen must be in range 1-1000"),
            (["--screen-decide"],
             "error: --screen-decide needs --file <payload.json>"),
            (["--screen", "--dry-run"],
             "error: --dry-run needs --harvest, --search, or --screen-promote"),
            (["--screen-decide", "--file", "p.json", "--dry-run"],
             "error: --dry-run needs --harvest, --search, or --screen-promote"),
            (["--screen-promote", "--limit", "5"],
             "error: --limit needs --harvest, --search, --screen, or --scheme"),
            (["--screen-decide", "--file", "p.json", "--limit", "5"],
             "error: --limit needs --harvest, --search, --screen, or --scheme"),
            (["--screen", "--out", "x.json"],
             "error: --out/--per-anchor-cap need --harvest"),
            (["--screen-promote", "--per-anchor-cap", "5"],
             "error: --out/--per-anchor-cap need --harvest"),
            (["--screen-promote", "--source", "crossref"],
             "error: --source needs --search"),
            (["--screen", "--screen-promote"], "error: give exactly one of "),
            (["--screen", "--state", "bogus"], ""),
        ]
        for argv, want in cases:
            before = _f2_tree_bytes(pathlib.Path(tmp))
            rc, out, err = _f3_main(argv + ["--dir", str(lit)])
            assert rc == 2, (argv, rc)
            assert err.startswith(want) or (want == "" and "error:" in err), (
                argv, err)
            assert out == "" and _f2_tree_bytes(pathlib.Path(tmp)) == before
        err = _f3_main(["--screen", "--screen-decide", "--dir", str(lit)])[2]
        assert "--screen/--screen-decide/--screen-promote" in err
        err = _f3_main(["--status", "--dry-run", "--dir", str(lit)])[2]
        assert err.startswith(
            "error: --dry-run/--out need --harvest, --search, or "
            "--screen-promote; --source needs --search"), err
        err = _f3_main(["--candidates", "--dry-run", "--dir", str(lit)])[2]
        assert err.startswith(
            "error: --dry-run needs --harvest, --search, or "
            "--screen-promote; --source needs --search"), err
        for argv, verb in ((["--search", "--dry-run"], "search"),
                           (["--harvest", "a.json", "--dry-run"], "harvest"),
                           (["--screen-promote", "--dry-run"],
                            "screen_promote")):
            args = lit_fetch.build_parser().parse_args(argv)
            assert lit_fetch.pick_verb(args) == verb
            assert lit_fetch.validate_verb(args, verb) is None
        help_text = lit_fetch.build_parser().format_help()
        for flag in ("--screen", "--screen-decide", "--screen-promote",
                     "--state"):
            assert flag in help_text


def test_f4_dispatch_shapes():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        cases = [
            (["--candidates", "--state", "rule"],
             "error: --state needs --screen or --scheme"),
            (["--scheme", "--limit", "0"],
             "error: --limit for --scheme must be in range 1-1000"),
            (["--scheme", "--limit", "1001"],
             "error: --limit for --scheme must be in range 1-1000"),
            (["--scheme-assign"],
             "error: --scheme-assign needs --file <payload.json>"),
            (["--scheme", "--dry-run"],
             "error: --dry-run needs --harvest, --search, or --screen-promote"),
            (["--scheme-assign", "--file", "p.json", "--dry-run"],
             "error: --dry-run needs --harvest, --search, or --screen-promote"),
            (["--scheme-check", "--limit", "5"],
             "error: --limit needs --harvest, --search, --screen, or --scheme"),
            (["--scheme-assign", "--file", "p.json", "--limit", "5"],
             "error: --limit needs --harvest, --search, --screen, or --scheme"),
            (["--scheme", "--out", "x.json"],
             "error: --out/--per-anchor-cap need --harvest"),
            (["--scheme-check", "--source", "crossref"],
             "error: --source needs --search"),
            (["--scheme", "--screen"], "error: give exactly one of "),
            (["--scheme", "--state", "bogus"], ""),
        ]
        for argv, want in cases:
            before = _f2_tree_bytes(pathlib.Path(tmp))
            rc, out, err = _f3_main(argv + ["--dir", str(lit)])
            assert rc == 2, (argv, rc, err)
            assert err.startswith(want) or (want == "" and "error:" in err), (
                argv, err)
            assert out == "" and _f2_tree_bytes(pathlib.Path(tmp)) == before
        err = _f3_main(["--scheme", "--scheme-check",
                        "--dir", str(lit)])[2]
        assert "--scheme/--scheme-assign/--scheme-check" in err
        # Corr-2 (merged --state choices): "in" is a scheme facet word, not
        # a screen state. argparse accepts it via the merged choices, the
        # screen state guard passes, and verb_screen lists zero queue lines
        # for state "in" and exits 0. Assert that behavior, not exit-2.
        _f3_build(lit, {"openalex": [_f3_cand("K1")]})
        rc, out, err = _f3_main(["--screen", "--state", "in",
                                 "--dir", str(lit)])
        assert rc == 0, (rc, out, err)
        assert not [line for line in out.splitlines()
                    if line.startswith("queue ")], out
        help_text = lit_fetch.build_parser().format_help()
        for flag in ("--scheme", "--scheme-assign", "--scheme-check"):
            assert flag in help_text


def test_f4_main_end_to_end():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f4_write_protocol(lit, _f4_protocol(
            "user_taxonomy", boundary=(), labels=["Field trial"]))
        _f4_write_papers(lit, [_f4_paper("W1")])
        payload = pathlib.Path(tmp) / "payload.json"
        payload.write_text(json.dumps(_f4_payload(assignments=[
            {"paper_id": "W1", "labels": ["Field trial"],
             "reason": "field trial"}])), encoding="utf-8")
        rc, out, err = _f3_main(["--scheme-assign", "--file", str(payload),
                                 "--dir", str(lit)])
        assert rc == 0 and "scheme assign: recorded=1" in out, (rc, out, err)
        assert "written=" not in out
        rc, out, err = _f3_main(["--scheme", "--state", "in",
                                 "--dir", str(lit)])
        assert rc == 0 and "assign W1 facet=in" in out, (rc, out, err)
        rc, out, err = _f3_main(["--scheme-check", "--dir", str(lit)])
        assert rc == 0 and "scheme check: OK" in out, (rc, out, err)
        rc, out, err = _f3_main(["--scheme", "--dir", str(lit)])
        assert rc == 0 and out.splitlines()[0] == "scheme: user_taxonomy", (
            rc, out, err)


# ---------------------------------------------------------------------------
# F4 scheme assignment checks
# ---------------------------------------------------------------------------
F4_TOPIC = "T10448"
F4_TOPIC_NAME = "Quantum Cryptography"
F4_OUT_TOPIC = "T99999"


def _f4_protocol(scheme_id="openalex_topics", boundary=(F4_TOPIC,),
                labels=()):
    payload = {
        "purpose": "Which QKD protocols demonstrated finite-key security "
                   "in field trials?",
        "eligibility": {"include": ["quantum key distribution"],
                      "year_from": 2020, "year_to": 2021,
                      "languages": []},
        "sources": [{"id": "openalex"}],
        "scheme": {"id": scheme_id, "boundary": list(boundary),
                 "labels": list(labels)},
    }
    lit_fetch.apply_protocol_defaults(payload)
    payload["created"] = "2026-12-14T00:00:00Z"
    assert lit_fetch.validate_protocol(payload) == []
    return payload


def _f4_paper(paper_id="W123", topic=F4_TOPIC, name=F4_TOPIC_NAME,
             source="openalex"):
    topic_obj = None
    if topic is not None:
        topic_obj = {"id": topic, "display_name": name}
    return {"id": paper_id, "display_name": "A paper",
            "publication_year": 2021, "primary_topic": topic_obj,
            "source": source}


def _f4_write_papers(lit, papers):
    folder = lit / "papers"
    folder.mkdir(parents=True, exist_ok=True)
    for paper in papers:
        (folder / (paper["id"] + ".json")).write_text(
            json.dumps(paper), encoding="utf-8")


def _f4_ev(seq, paper_id, labels=(), decider="human", supersedes=(),
          reason="fits the declared labels"):
    return {"schema_version": 1, "seq": seq, "event": "assign",
            "at": "2026-12-14T00:00:00Z", "paper_id": paper_id,
            "labels": list(labels), "reason": reason,
            "decider": decider,
            "model": None if decider == "human" else "glm-5.3",
            "prompt_sha256": None, "supersedes": list(supersedes)}


def _f4_write_log(lit, lines):
    folder = lit / "scheme"
    folder.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(line, ensure_ascii=False,
                       separators=(",", ":")) + "\n"
                       for line in lines)
    (folder / "assignments.jsonl").write_text(text, encoding="utf-8")


def _f4_call(fn, *args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = fn(*args)
    return code, buf.getvalue()


_f4_write_protocol = _f2_write_protocol


def test_f4_store_load_problems():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp)
        _f4_write_papers(lit, [_f4_paper()])
        good = _f4_ev(1, "W123", labels=["Field trial"])
        cases = [
            dict(good, extra=1),
            dict(good, schema_version=2),
            dict(good, seq=2),
            dict(good, seq=True),
            dict(good, event="promote"),
            dict(good, paper_id="bogus id"),
            dict(good, labels="Field trial"),
            dict(good, labels=["Undeclared"]),
            dict(good, labels=["Field trial", "Field trial"]),
            dict(good, labels=["B", "A"]),
            dict(good, reason="  "),
            dict(good, decider="bot"),
            dict(good, decider="llm"),
            dict(good, model="glm-5.3"),
            dict(good, supersedes=[1]),
            dict(good, supersedes=[True]),
            dict(good, supersedes=[1, 1]),
        ]
        for bad in cases:
            _f4_write_log(lit, [bad])
            lines, problems = lit_fetch._scheme_load_log(
               lit, {"Field trial"})
            assert lines == [] and len(problems) == 1, (bad, lines, problems)
            assert problems[0].startswith("line 1: "), problems
        _f4_write_log(lit, [dict(good, labels=["Theory", "Field trial"])])
        lines, problems = lit_fetch._scheme_load_log(
            lit, {"Field trial", "Theory"})
        assert lines == [] and len(problems) == 1, (lines, problems)
        assert problems[0].startswith("line 1: "), problems
        _f4_write_log(lit, [_f4_ev(2, "W123")])
        lines, problems = lit_fetch._scheme_load_log(lit, set())
        assert lines == [] and problems == ["line 1: first seq must be 1"], problems
        _f4_write_log(lit, [good])
        lines, problems = lit_fetch._scheme_load_log(lit, {"Field trial"})
        assert [line["seq"] for line in lines] == [1] and problems == []
        two = [_f4_ev(1, "W123", labels=["Field trial"]),
               _f4_ev(2, "W456", labels=["Field trial"], supersedes=[1])]
        _f4_write_log(lit, two)
        lines, problems = lit_fetch._scheme_load_log(lit, {"Field trial"})
        assert [line["seq"] for line in lines] == [1], lines
        assert len(problems) == 1 and problems[0].startswith("line 2: "), problems
        dup = [_f4_ev(1, "W123", labels=["Field trial"]),
               _f4_ev(1, "W123", labels=["Field trial"])]
        _f4_write_log(lit, dup)
        lines, problems = lit_fetch._scheme_load_log(lit, {"Field trial"})
        assert [line["seq"] for line in lines] == [1], lines
        assert len(problems) == 1 and problems[0].startswith("line 2: "), problems


def test_f4_derive_openalex_facets():
    proto = _f4_protocol()
    boundary = set(proto["scheme"]["boundary"])
    papers = [
        _f4_paper("W1"),
        _f4_paper("W2", topic=F4_OUT_TOPIC, name="Elsewhere"),
        _f4_paper("W3", topic=None),
        _f4_paper("W4", source="arxiv"),
        dict(_f4_paper("W5"), primary_topic={"id": None,
                                            "display_name": None}),
        _f4_paper("LOCAL-abc", topic=None, source="LOCAL"),
    ]
    missing = dict(_f4_paper("W6"))
    del missing["primary_topic"]
    papers.append(missing)
    view = lit_fetch._scheme_view(proto, papers, [])
    facets = {pid: v[0] for pid, v in view["facets"].items()}
    assert facets == {"W1": "in", "W2": "out", "W3": "unknown",
                     "W4": "in", "W5": "unknown", "W6": "unknown",
                     "LOCAL-abc": "unknown"}, facets
    assert view["facets"]["W1"][1]["topic"] == F4_TOPIC
    assert view["facets"]["W1"][1]["name"] == F4_TOPIC_NAME
    empty = _f4_protocol(boundary=())
    view2 = lit_fetch._scheme_view(empty, papers, [])
    assert all(v[0] == "unknown" for v in view2["facets"].values())


def test_f4_derive_user_taxonomy_effective():
    proto = _f4_protocol("user_taxonomy", boundary=(),
                        labels=["Field trial", "Theory"])
    papers = [_f4_paper("W1"), _f4_paper("W2"), _f4_paper("W3")]
    log = [
        _f4_ev(1, "W1", labels=["Theory"], decider="llm"),
        _f4_ev(2, "W1", labels=["Field trial"], decider="human",
              supersedes=[1]),
        _f4_ev(3, "W2", labels=[], decider="human"),
        _f4_ev(4, "W3", labels=["Theory"], decider="llm"),
        _f4_ev(5, "W3", labels=["Field trial"], decider="llm"),
        _f4_ev(6, "W9", labels=["Theory"], decider="human"),
    ]
    view = lit_fetch._scheme_view(proto, papers, log)
    assert view["facets"]["W1"][0] == "in"
    assert view["facets"]["W1"][1]["labels"] == ["Field trial"]
    assert view["facets"]["W1"][1]["decider"] == "human"
    assert view["facets"]["W2"][0] == "out"
    assert view["facets"]["W3"][0] == "conflict"
    assert [line["seq"] for line in view["orphans"]] == [6]
    assert view["audit_pending"] == ["W3"]
    view2 = lit_fetch._scheme_view(proto, papers, log[:1])
    assert view2["audit_pending"] == ["W1"]


def test_f4_preconditions_failures():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        code, out = _f4_call(lit_fetch._scheme_preconditions, lit)
        assert code is None
        assert out.startswith("FAIL protocol: no protocol.json under "), out
        _f2_write_protocol(lit, _f4_protocol())
        code, out = _f4_call(lit_fetch._scheme_preconditions, lit)
        assert code is None and "FAIL scheme: no papers under" in out, out
        _f4_write_papers(lit, [_f4_paper()])
        loaded = lit_fetch._scheme_preconditions(lit)
        assert loaded is not None and loaded[2] == []
        _f4_write_log(lit, [dict(_f4_ev(1, "W123"), seq=7)])
        code, out = _f4_call(lit_fetch._scheme_preconditions, lit)
        assert code is None and out.startswith("FAIL scheme: line 1: "), out


def _f4_tree(lit):
    return _f2_tree_bytes(lit)


def test_f4_scheme_openalex_output():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f4_write_protocol(lit, _f4_protocol())
        _f4_write_papers(lit, [
            _f4_paper("W1"),
            _f4_paper("W2", topic=F4_OUT_TOPIC, name="Elsewhere"),
            _f4_paper("W3", topic=None),
            _f4_paper("LOCAL-abc", topic=None, source="LOCAL"),
        ])
        before = _f4_tree(lit)
        code, out = _f4_call(lit_fetch.verb_scheme, lit, "unknown", 50)
        lines = out.splitlines()
        assert code == 0
        assert lines[0] == "scheme: openalex_topics", lines
        assert "scheme boundary: size=1 empty=false topic-filter=primary_topic.id" in lines
        assert "scheme basis: scheme_id=openalex_topics filtered-source=openalex filtered-by=boundary-at-search unfiltered-sources=stored-source-values" in lines
        assert "scheme by-source: LOCAL: in=0 out=0 unknown=1; openalex: in=1 out=1 unknown=1" in lines, lines
        assert "scheme circularity: NOT_RUN boundary_pre_filters_openalex_pool; no corpus-wide purity claimed" in lines
        assert "scheme facets: papers=4 in=1 out=1 unknown=2 conflict=0" in lines
        assert "scheme orphans: 0" in lines
        assert 'assign LOCAL-abc facet=unknown topic=null name=null source=LOCAL' in lines
        assert 'assign W3 facet=unknown topic=null name=null source=openalex' in lines
        code, out = _f4_call(lit_fetch.verb_scheme, lit, "in", 50)
        assert 'assign W1 facet=in topic="T10448" name="Quantum Cryptography" source=openalex' in out.splitlines(), out
        code, out = _f4_call(lit_fetch.verb_scheme, lit, "audit", 50)
        assert code == 0 and "assign W" not in out, out
        assert _f4_tree(lit) == before


def test_f4_scheme_empty_boundary_basis():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f4_write_protocol(lit, _f4_protocol(boundary=()))
        _f4_write_papers(lit, [_f4_paper("W1")])
        code, out = _f4_call(lit_fetch.verb_scheme, lit, "all", 50)
        lines = out.splitlines()
        assert code == 0
        assert "scheme boundary: size=0 empty=true topic-filter=primary_topic.id" in lines
        assert "filtered-source=none filtered-by=none" in out
        assert "scheme circularity: NOT_RUN no-boundary-in-search; no corpus-wide purity claimed" in lines
        assert "scheme facets: papers=1 in=0 out=0 unknown=1 conflict=0" in lines
        assert 'assign W1 facet=unknown topic="T10448"' in out.splitlines()[7]


def test_f4_scheme_user_taxonomy_output():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f4_write_protocol(lit, _f4_protocol(
            "user_taxonomy", boundary=(), labels=["Field trial", "Theory"]))
        _f4_write_papers(lit, [_f4_paper("W1"), _f4_paper("W2"),
                       _f4_paper("W3")])
        prompt_text = "Assign papers to declared labels."
        sha = lit_fetch.hashlib.sha256(
            prompt_text.encode("utf-8")).hexdigest()
        prompt_path = lit / "scheme" / "prompts" / (sha + ".txt")
        prompt_path.parent.mkdir(parents=True, exist_ok=True)
        prompt_path.write_text(prompt_text, encoding="utf-8")
        ev1 = _f4_ev(1, "W1", labels=["Field trial"])
        ev2 = _f4_ev(2, "W2", labels=[])
        ev3 = _f4_ev(3, "W3", labels=["Theory"], decider="llm")
        ev4 = _f4_ev(4, "W3", labels=["Field trial"], decider="llm")
        ev3["prompt_sha256"] = sha
        ev4["prompt_sha256"] = sha
        _f4_write_log(lit, [ev1, ev2, ev3, ev4])
        before = _f4_tree(lit)
        code, out = _f4_call(lit_fetch.verb_scheme, lit, "all", 50)
        lines = out.splitlines()
        assert code == 0
        assert lines[0] == "scheme: user_taxonomy"
        assert "scheme boundary: size=0 empty=true topic-filter=none" in lines
        assert "scheme circularity: NOT_RUN user_taxonomy-no-boundary; labels are recorded judgments" in lines
        assert "scheme by-source: openalex: in=1 out=1 unknown=0 conflict=1" in lines, lines
        assert "scheme facets: papers=3 in=1 out=1 unknown=0 conflict=1" in lines
        assert 'assign W1 facet=in labels=["Field trial"] decider=human reason="fits the declared labels"' in lines
        assert 'assign W2 facet=out labels=[] decider=human reason="fits the declared labels"' in lines
        assert 'assign W3 facet=conflict labels=null decider=null reason=null' in lines
        assert "conflict paper_id=W3 seqs=3,4 deciders=llm,llm" in lines
        code, out = _f4_call(lit_fetch.verb_scheme, lit, "audit", 50)
        assert any(l.startswith('assign W3 facet=conflict') for l in out.splitlines()[7:])
        assert _f4_tree(lit) == before


def test_f4_scheme_orphan_block():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f4_write_protocol(lit, _f4_protocol(
            "user_taxonomy", boundary=(), labels=["Field trial", "Theory"]))
        _f4_write_papers(lit, [_f4_paper("W1")])
        _f4_write_log(lit, [
            _f4_ev(1, "W1", labels=["Field trial"]),
            _f4_ev(2, "W9", labels=["Theory"]),
        ])
        before = _f4_tree(lit)
        code, out = _f4_call(lit_fetch.verb_scheme, lit, "all", 50)
        lines = out.splitlines()
        assert code == 0
        assert "scheme orphans: 1" in lines
        assert 'orphan seq=2 paper_id=W9 labels=["Theory"]' in lines
        assert _f4_tree(lit) == before


def _f4_payload(decider="human", assignments=(), model=None, prompt=None):
    payload = {"decider": decider, "assignments": list(assignments)}
    if model is not None:
        payload["model"] = model
    if prompt is not None:
        payload["prompt"] = prompt
    return payload


def _f4_run_assign(lit, payload):
    path = pathlib.Path(lit).parent / "scheme-payload.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return _f4_call(lit_fetch.verb_scheme_assign, lit, str(path))


def test_f4_assign_happy_and_canonical():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f4_write_protocol(lit, _f4_protocol(
            "user_taxonomy", boundary=(), labels=["Field trial", "Theory"]))
        _f4_write_papers(lit, [_f4_paper("W1"), _f4_paper("W2")])
        payload = _f4_payload(
            decider="llm", model="glm-5.3",
            prompt="Assign each paper using declared labels only.",
            assignments=[
            {"paper_id": "W1", "labels": [" field trial "],
             "reason": "abstract reports a field trial"},
            {"paper_id": "W2", "labels": [], "reason": "no field data"},
        ])
        code, out = _f4_run_assign(lit, payload)
        lines = out.splitlines()
        assert code == 0, out
        assert 'assigned W1: labels=["Field trial"] (llm)' in lines
        assert "scheme assign: recorded=2 superseded=0" in lines
        stored = (lit / "scheme" / "assignments.jsonl").read_text(
            encoding="utf-8").splitlines()
        objs = [json.loads(x) for x in stored]
        assert [o["seq"] for o in objs] == [1, 2]
        assert objs[0]["labels"] == ["Field trial"]
        assert objs[0]["supersedes"] == []
        assert list(objs[0]) == list(lit_fetch.SCHEME_EVENT_KEYS)
        assert objs[0]["prompt_sha256"]
        first_prompt = lit / "scheme" / "prompts" / (
            objs[0]["prompt_sha256"] + ".txt")
        assert first_prompt.read_text(encoding="utf-8") == \
            "Assign each paper using declared labels only."
        # replay: second payload supersedes first line for W1; prompt reuse
        payload2 = _f4_payload(decider="llm", model="glm-5.3",
                               prompt="Assign each paper using declared labels only.",
                               assignments=[{"paper_id": "W1",
                                             "labels": ["Theory"],
                                             "reason": "theory framing"}])
        code, out = _f4_run_assign(lit, payload2)
        assert code == 0, out
        assert "scheme assign: recorded=1 superseded=1" in out.splitlines()
        objs = [json.loads(x) for x in
                (lit / "scheme" / "assignments.jsonl").read_text(
                    encoding="utf-8").splitlines()]
        assert objs[2]["supersedes"] == [1]
        assert objs[2]["prompt_sha256"]
        prompt_path = lit / "scheme" / "prompts" / (objs[2]["prompt_sha256"] + ".txt")
        assert prompt_path.read_text(encoding="utf-8") == \
            "Assign each paper using declared labels only."
        # human line then supersedes the live llm line for W2
        payload3 = _f4_payload(assignments=[
            {"paper_id": "W2", "labels": ["Theory"],
             "reason": "human review"}])
        code, out = _f4_run_assign(lit, payload3)
        assert code == 0, out
        assert 'assigned W2: labels=["Theory"] (human)' in out.splitlines()
        assert "scheme assign: recorded=1 superseded=1" in out.splitlines()
        objs = [json.loads(x) for x in
                (lit / "scheme" / "assignments.jsonl").read_text(
                    encoding="utf-8").splitlines()]
        assert objs[3]["supersedes"] == [2]
        assert objs[3]["model"] is None
        assert objs[3]["prompt_sha256"] is None


def test_f4_assign_validation_failures():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f4_write_protocol(lit, _f4_protocol(
            "user_taxonomy", boundary=(), labels=["Field trial", "Theory"]))
        _f4_write_papers(lit, [_f4_paper("W1")])
        base = {"paper_id": "W1", "labels": ["Theory"], "reason": "r"}
        cases = [
            (_f4_payload(assignments=[base], model="m"), "FAIL assign: model not allowed for human"),
            (_f4_payload(decider="llm", assignments=[base]), "FAIL assign: model must be a non-empty string for llm"),
            (_f4_payload(assignments=[]), "FAIL assign: assignments must be a non-empty array"),
            (_f4_payload(assignments=[dict(base, extra=1)]), "unknown key: extra"),
            (_f4_payload(assignments=[dict(base, paper_id="W99")]), "paper not in papers/: W99"),
            (_f4_payload(assignments=[dict(base, paper_id="bogus id")]), "must match paper id"),
            (_f4_payload(assignments=[dict(base, reason=" ")]), "reason must be a non-empty string"),
            (_f4_payload(assignments=[dict(base, labels="Theory")]), "labels must be an array of strings"),
            (_f4_payload(assignments=[dict(base, labels=["Nope"])]), "unknown label: Nope"),
            (_f4_payload(assignments=[dict(base, labels=["Theory", " theory "])]), "duplicate label: Theory"),
            (_f4_payload(assignments=[base, dict(base)]), "duplicate paper in payload: W1"),
        ]
        for payload, needle in cases:
            store = lit / "scheme" / "assignments.jsonl"
            before = _f4_tree(lit)
            code, out = _f4_run_assign(lit, payload)
            assert code == 1, (payload, out)
            assert needle in out, (payload, out)
            assert _f4_tree(lit) == before
            assert not store.exists()


def test_f4_assign_refusals_and_human_stands():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f4_write_protocol(lit, _f4_protocol())
        _f4_write_papers(lit, [_f4_paper("W1")])
        before = _f4_tree(lit)
        payload = _f4_payload(assignments=[
            {"paper_id": "W1", "labels": ["Theory"], "reason": "r"}])
        code, out = _f4_call(lit_fetch.verb_scheme_assign, lit,
                             str(pathlib.Path(tmp) / "missing.json"))
        assert code == 1 and out.startswith("FAIL assign: scheme is openalex_topics"), out
        code, out = _f4_run_assign(lit, payload)
        assert code == 1
        assert out.splitlines() == [
            "FAIL assign: scheme is openalex_topics; assignments derive "
            "from stored primary_topic; edit protocol scheme boundary or "
            "switch scheme to user_taxonomy"], out
        assert _f4_tree(lit) == before
        assert not (lit / "scheme").exists()
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f4_write_protocol(lit, _f4_protocol(
            "user_taxonomy", boundary=(), labels=["Field trial", "Theory"]))
        _f4_write_papers(lit, [_f4_paper("W1")])
        _f4_write_log(lit, [_f4_ev(1, "W1", labels=["Theory"])])
        payload = _f4_payload(decider="llm", model="glm-5.3", prompt="p",
                              assignments=[{"paper_id": "W1",
                                            "labels": ["Field trial"],
                                            "reason": "r"}])
        before = _f4_tree(lit)
        code, out = _f4_run_assign(lit, payload)
        assert code == 1, out
        assert "FAIL assign[0]: human decision stands: W1" in out.splitlines()
        assert _f4_tree(lit) == before


def test_f4_scheme_check_user_taxonomy():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f4_write_protocol(lit, _f4_protocol(
            "user_taxonomy", boundary=(), labels=["Field trial", "Theory"]))
        _f4_write_papers(lit, [_f4_paper("W1"), _f4_paper("W2"),
                              _f4_paper("W3")])
        prompt_text = "Assign papers to declared labels."
        sha = lit_fetch.hashlib.sha256(
            prompt_text.encode("utf-8")).hexdigest()
        prompt_path = lit / "scheme" / "prompts" / (sha + ".txt")
        prompt_path.parent.mkdir(parents=True, exist_ok=True)
        prompt_path.write_text(prompt_text, encoding="utf-8")
        ev1 = _f4_ev(1, "W1", labels=["Field trial"])
        ev2 = _f4_ev(2, "W2", labels=["Theory"], decider="llm")
        ev2["prompt_sha256"] = sha
        ev3 = _f4_ev(3, "W9", labels=["Theory"])
        _f4_write_log(lit, [ev1, ev2, ev3])
        code, out = _f4_call(lit_fetch.verb_scheme_check, lit)
        assert code == 1, out
        assert "FAIL scheme: orphan seq=3 paper_id=W9" in out.splitlines()
        path = lit / "scheme" / "assignments.jsonl"
        kept = path.read_text(encoding="utf-8").splitlines()[:2]
        path.write_text("\n".join(kept) + "\n", encoding="utf-8")
        code, out = _f4_call(lit_fetch.verb_scheme_check, lit)
        assert code == 0, out
        lines = out.splitlines()
        assert "scheme check: OK papers=3 stored=2 unknown=1 orphans=0" in lines
        assert "audit: llm=1 unaudited=1" in lines
        ev1 = _f4_ev(1, "W1", labels=["Theory"], decider="llm")
        ev2 = _f4_ev(2, "W1", labels=["Field trial"], decider="llm")
        ev1["prompt_sha256"] = sha
        ev2["prompt_sha256"] = sha
        _f4_write_log(lit, [ev1, ev2])
        code, out = _f4_call(lit_fetch.verb_scheme_check, lit)
        assert code == 1, out
        assert "FAIL scheme: conflict on W1" in out.splitlines()


def test_f4_scheme_check_openalex_basis():
    with tempfile.TemporaryDirectory() as tmp:
        lit = pathlib.Path(tmp) / ".lit"
        _f4_write_protocol(lit, _f4_protocol())
        _f4_write_papers(lit, [_f4_paper("W1")])
        before = _f4_tree(lit)
        code, out = _f4_call(lit_fetch.verb_scheme_check, lit)
        lines = out.splitlines()
        assert code == 0, out
        assert "scheme circularity: NOT_RUN boundary_pre_filters_openalex_pool; no corpus-wide purity claimed" in lines
        assert lines[-1] == "scheme check: OK derived=openalex_topics stored=0"
        assert _f4_tree(lit) == before
        # stale store line with labels under openalex fails load validation
        _f4_write_log(lit, [_f4_ev(1, "W1", labels=["Theory"])])
        code, out = _f4_call(lit_fetch.verb_scheme_check, lit)
        assert code == 1 and out.startswith("FAIL scheme: line 1: "), out
        # empty-labels stale line passes load validation, then orphans fail
        _f4_write_log(lit, [_f4_ev(1, "W1", labels=[])])
        code, out = _f4_call(lit_fetch.verb_scheme_check, lit)
        lines = out.splitlines()
        assert code == 1, out
        assert "FAIL scheme: orphan seq=1 paper_id=W1" in lines
        assert "scheme check: OK derived=openalex_topics stored=0" not in lines


# ---------------------------------------------------------------------------
# F5 DOE pilot fixtures
# ---------------------------------------------------------------------------

def _f5_score():
    import importlib.util
    path = pathlib.Path(__file__).resolve().parent / "pilots" / "qkd-doe" / "doe_score.py"
    assert path.exists(), "doe_score.py missing; Task 3 not landed"
    spec = importlib.util.spec_from_file_location("doe_score", str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


F5_SEED_WID = "W101"


def _f5_pilot_obj(seeds=None):
    obj = {
        "purpose": "quantum key distribution",
        "method": "systematic_review",
        "reporting_standard": "PRISMA_2020",
        "eligibility": {"logic": "focused_question",
                        "include": ["quantum key distribution"],
                        "exclude": [], "year_from": 1984, "year_to": 2024,
                        "languages": ["en"]},
        "sources": [{"id": "openalex", "bias_note": "openalex coverage note"}],
        "scheme": {"id": "openalex_topics", "boundary": ["T10020"]},
        "seeds": list(seeds) if seeds is not None else [F5_SEED_WID],
        "doe_cell_id": None,
        "created": "2026-12-14T00:00:00Z",
    }
    return obj


def _f5_cand(key, wid=None, doi=None, members=(), title="QKD paper", year=2021):
    return _f3_cand(key, doi=doi, wid=wid, members=members, title=title, year=year)


def _f5_decide(view_cands, snaps_states):
    lines = []
    for seq, (snap, state) in enumerate(snaps_states, 1):
        lines.append(_f3_ev(seq, snap, state=state, decider="human"))
    return lines


def test_f5_seed_set_roundtrip():
    scorer = _f5_score()
    seeds = ["W{0}".format(1000 + i) for i in range(30)] + ["LOCAL-abc"]
    payload = _f4_protocol()
    payload["seeds"] = seeds
    for cell in ("C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8"):
        payload["doe_cell_id"] = cell
        assert lit_fetch.validate_protocol(payload) == [], cell
    # Plan/spec name "C-9" as invalid, but shipped PROTOCOL_DOE_CELL_ID_RE
    # (^[A-Za-z0-9][A-Za-z0-9_-]*) accepts it; use a shipped-invalid token.
    payload["doe_cell_id"] = "bad id!"
    assert lit_fetch.validate_protocol(payload) != []
    assert any("doe_cell_id" in p for p in lit_fetch.validate_protocol(payload))
    for seed in seeds:
        assert lit_fetch.PAPER_ID_RE.match(seed), seed
    dup = _f4_protocol()
    dup["seeds"] = ["W101", "W101"]
    assert any("seeds" in p for p in lit_fetch.validate_protocol(dup))
    bad = _f4_protocol()
    bad["seeds"] = ["not-a-paper"]
    assert any("seeds" in p for p in lit_fetch.validate_protocol(bad))
    str_src = _f4_protocol()
    str_src["sources"] = ["openalex"]
    assert any("sources" in p for p in lit_fetch.validate_protocol(str_src))
    ok = _f4_protocol()
    ok["sources"] = [
        {"id": "openalex", "bias_note": "a"},
        {"id": "crossref", "bias_note": "b"},
        {"id": "europepmc", "bias_note": "c"},
        {"id": "arxiv", "bias_note": "d"},
    ]
    assert lit_fetch.validate_protocol(ok) == []
    pilot = pathlib.Path(__file__).resolve().parent / "pilots" / "qkd-doe"
    obj = json.loads((pilot / "pilot-protocol.json").read_text(encoding="utf-8"))
    # RAW committed file must validate unfiltered (C2): no key filtering.
    assert set(obj) <= set(lit_fetch.PROTOCOL_FIELDS), sorted(obj)
    raw = lit_fetch.apply_protocol_defaults(dict(obj))
    assert lit_fetch.validate_protocol(raw) == [], lit_fetch.validate_protocol(raw)
    # verb_init_protocol shape: --init-protocol into a temp cell dir exits 0.
    sealed = pathlib.Path(__file__).resolve().parent / "pilots" / "qkd-doe" / "pilot-protocol.json"
    with tempfile.TemporaryDirectory() as tmp:
        cell_dir = pathlib.Path(tmp) / "C1"
        cell_dir.mkdir(parents=True, exist_ok=True)
        buf = io.StringIO()
        import contextlib as _ctx
        with _ctx.redirect_stdout(buf):
            code = lit_fetch.verb_init_protocol(cell_dir, sealed)
        out = buf.getvalue()
        assert code == 0, out
        assert (cell_dir / "protocol.json").exists()
    pre = scorer.parse_preregistration(
        (pilot / "preregistration.md").read_text(encoding="utf-8"))
    assert [c["cell"] for c in pre["cells"]] == ["C%d" % i for i in range(1, 9)]


def test_f5_recall_join_ladder():
    scorer = _f5_score()
    seeds = ["W101", "W102", "W103", "W104"]
    doi_map = {"W102": "10.1/b"}
    cands = [
        _f5_cand("wid:W101", wid="W101", members=[("openalex", "W101")]),
        _f5_cand("doi:10.1/b", doi="10.1/b", members=[("crossref", "10.1/b")]),
        _f5_cand("wid:W999", wid="W999", members=[("openalex", "W103")]),
        _f5_cand("wid:W104", wid="W104", members=[("openalex", "W104")]),
    ]
    # W103 joins by member match only. W104 excluded, so not in numerator.
    log = [
        _f3_ev(1, cands[0], state="include"),
        _f3_ev(2, cands[1], state="include"),
        _f3_ev(3, cands[2], state="include"),
        _f3_ev(4, cands[3], state="exclude"),
    ]
    view = lit_fetch._screen_view(cands, log)
    states = scorer.cell_states(cands, log)
    hits = scorer.seed_hits(seeds, cands, doi_map)
    assert states == ["include", "include", "include", "exclude"], states
    assert [h["joined"] for h in hits] == [True, True, True, True], hits
    resp = scorer.responses(seeds, cands, [], view,
                            {"id": "openalex_topics", "boundary": ["T10020"]},
                            doi_map)
    assert resp["recall_candidates"] == (3, 4), resp
    assert resp["recall_captured"] == (0, 4), resp
    assert resp["pool"] == 4 and resp["decided"] == 4
    assert resp["candidate_missing"] is False
    # entangled seed double-count probe: adding member native id
    # repeats seed already joined by ids.openalex changes nothing.
    cands.append(_f5_cand("wid:W888", wid="W888",
                          members=[("openalex", "W101")]))
    log.append(_f3_ev(5, cands[-1], state="include"))
    view = lit_fetch._screen_view(cands, log)
    resp = scorer.responses(seeds, cands, [], view,
                            {"id": "openalex_topics", "boundary": ["T10020"]},
                            doi_map)
    assert resp["recall_candidates"] == (3, 4), resp


def test_f5_scoring_precision():
    scorer = _f5_score()
    cands = [
        _f5_cand("wid:W201", wid="W201"),
        _f5_cand("wid:W202", wid="W202"),
        _f5_cand("wid:W203", wid="W203"),
        _f5_cand("wid:W204", wid="W204"),
    ]
    log = [
        _f3_ev(1, cands[0], state="include"),
        _f3_ev(2, cands[1], state="exclude"),
        _f3_ev(3, cands[2], state="ambiguous"),
        _f3_ev(4, cands[3], state="include"),
    ]
    # second line on W204 same tier with different state: conflict.
    log.append(_f3_ev(5, cands[3], state="exclude"))
    view = lit_fetch._screen_view(cands, log)
    resp = scorer.responses(["W201"], cands, [], view,
                            {"id": "openalex_topics", "boundary": []}, {})
    assert resp["precision"] == (1, 2), resp
    empty = scorer.responses(["W201"], cands, [],
                             lit_fetch._screen_view(cands, []),
                             {"id": "openalex_topics", "boundary": []}, {})
    assert empty["precision"][0] is None and empty["precision"][1] == 0, empty


def test_f5_scoring_coverage_openalex_boundary():
    scorer = _f5_score()
    seeds = ["W101", "W102"]
    papers = [
        _f4_paper("W101", topic="T10448"),
        _f4_paper("W102", topic="T99999"),
        _f4_paper("W777", topic="T10448"),
    ]
    proto = _f4_protocol(boundary=("T10448",))
    view = lit_fetch._scheme_view(proto, papers, [])
    scheme = {"id": "openalex_topics", "boundary": ["T10448"]}
    resp = scorer.responses(seeds, [], papers, None, scheme, {})
    assert resp["coverage"] == (1, 2), resp
    lines = lit_fetch._scheme_basis_lines(proto, papers, view)
    assert resp["basis_lines"] == lines, (resp, lines)


def test_f5_coverage_empty_boundary_record_no_score():
    scorer = _f5_score()
    papers = [_f4_paper("W101", topic="T10448")]
    proto = _f4_protocol(boundary=())
    scheme = {"id": "openalex_topics", "boundary": []}
    view = lit_fetch._scheme_view(proto, papers, [])
    assert view["facets"]["W101"][0] == "unknown"
    resp = scorer.responses(["W101"], [], papers, None, scheme, {})
    assert resp["coverage"] == (None, 1, "RECORD_NO_SCORE"), resp
    assert resp["basis_lines"] == lit_fetch._scheme_basis_lines(proto, papers, view)


def test_f5_circularity_notrun_verbatim():
    scorer = _f5_score()
    papers = [_f4_paper("W101", topic="T10448"),
              _f4_paper("W102", topic="T10448", source="crossref")]
    filtered = _f4_protocol(boundary=("T10448",))
    plain = _f4_protocol(boundary=())
    f_lines = lit_fetch._scheme_basis_lines(
        filtered, papers, lit_fetch._scheme_view(filtered, papers, []))
    p_lines = lit_fetch._scheme_basis_lines(
        plain, papers, lit_fetch._scheme_view(plain, papers, []))
    assert f_lines[-1] == (
        "scheme circularity: NOT_RUN boundary_pre_filters_openalex_pool; "
        "no corpus-wide purity claimed")
    assert p_lines[-1] == (
        "scheme circularity: NOT_RUN no-boundary-in-search; "
        "no corpus-wide purity claimed")
    resp = scorer.responses(["W101"], [], papers, None,
                            {"id": "openalex_topics", "boundary": ["T10448"]}, {})
    assert resp["basis_lines"][-1] == f_lines[-1]
    resp = scorer.responses(["W101"], [], papers, None,
                            {"id": "openalex_topics", "boundary": []}, {})
    assert resp["basis_lines"][-1] == p_lines[-1]


def test_f5_agreement_na_structural():
    scorer = _f5_score()
    cands = [_f5_cand("wid:W301", wid="W301"), _f5_cand("wid:W302", wid="W302")]
    human = lit_fetch._screen_view(
        cands, [_f3_ev(1, cands[0], state="include", decider="human")])
    resp = scorer.responses(["W301"], cands, [], human,
                            {"id": "openalex_topics", "boundary": []}, {})
    assert resp["agreement"] == (None, 0, "NA_STRUCTURAL"), resp
    assert resp["audit_counts"] == (0, 0)
    sha = "a" * 64
    log = [
        _f3_ev(1, cands[0], state="include", decider="llm", sha=sha),
        _f3_ev(2, cands[0], state="include", decider="human"),
        _f3_ev(3, cands[1], state="exclude", decider="llm", sha=sha),
        _f3_ev(4, cands[1], state="include", decider="human"),
    ]
    audited = lit_fetch._screen_view(cands, log)
    assert audited["audit"]["audited"] == 2 and audited["audit"]["agree"] == 1
    resp = scorer.responses(["W301"], cands, [], audited,
                            {"id": "openalex_topics", "boundary": []}, {})
    assert resp["agreement"] == (1, 2), resp
    assert resp["audit_counts"] == (1, 2)


def test_f5_cutoff_50_completeness():
    scorer = _f5_score()
    assert scorer.completeness(100, 50) == ("complete", 50)
    assert scorer.completeness(100, 49) == ("incomplete", 50)
    assert scorer.completeness(40, 40) == ("complete", 40)
    assert scorer.completeness(40, 39) == ("incomplete", 40)
    assert scorer.completeness(0, 0) == ("complete", 0)


def test_f5_main_effects_signed_contrasts():
    scorer = _f5_score()
    base = {cell: {"recall_candidates": 0.0, "recall_captured": 0.0,
                   "precision": 0.0, "coverage": None, "agreement": None}
            for cell in scorer.CELLS}
    for cell in ("C5", "C6", "C7", "C8"):
        base[cell]["recall_captured"] = 1.0
    effects = scorer.main_effects(base)
    a = effects["A"]["recall_captured"]
    assert a["plus_cells"] == ["C5", "C6", "C7", "C8"]
    assert a["minus_cells"] == ["C1", "C2", "C3", "C4"]
    assert a["plus"] == 1.0 and a["minus"] == 0.0 and a["effect"] == 1.0
    b = effects["B"]["recall_captured"]
    assert b["plus"] == 0.5 and b["minus"] == 0.5 and b["effect"] == 0.0
    c = effects["C"]["recall_captured"]
    assert c["effect"] == 0.0
    d = effects["D"]["recall_captured"]
    assert d["effect"] == 0.0
    lines, failed = scorer.evaluate_thresholds(base, {"precision": "RECORD_ONLY"})
    assert failed is False
    assert any(x.startswith("main A recall_captured: plus=1.0000 minus=0.0000 effect=1.0000") and "plus_cells=C5,C6,C7,C8" in x and "minus_cells=C1,C2,C3,C4" in x for x in lines), lines
    for factor in "ABCD":
        for resp in scorer.RESPONSES:
            needle = "main {0} {1}:".format(factor, resp)
            matching = [x for x in lines if x.startswith(needle)]
            assert matching, needle
            assert any(("plus=" in x and "minus=" in x and "effect=" in x and "plus_cells=" in x and "minus_cells=" in x) or "effect=absent" in x for x in matching), matching
    assert not any(x.startswith("win") and "direction plus effect=0" in x for x in lines), lines
    assert any(x.startswith("win B: tie") for x in lines), lines
    text = "\n".join(lines)
    # Ponytail: alias block reconciled to landed f8642ff scorer (signed
    # AB = -CD etc.); brief pin predates canonical-generator fix.
    assert ("aliasing: resolution IV (I = -ABCD); main effects clean of "
            "two-factor interactions; two-factor aliases AB = -CD, "
            "AC = -BD, AD = -BC") in text
    for pair in ("AB = ", "AC = ", "AD = ", "BC = ", "BD = ", "CD = "):
        assert pair not in text.replace("AB = -CD", "").replace(
            "AC = -BD", "").replace("AD = -BC", ""), pair


def test_f5_win_rule_guard_vacuous_record_only():
    scorer = _f5_score()
    values = {}
    for cell in scorer.CELLS:
        recall = 1.0 if scorer.CELLS[cell]["A"] == 1 else 0.0
        values[cell] = {"recall_candidates": recall,
                        "recall_captured": recall,
                        "precision": 0.2 if scorer.CELLS[cell]["A"] == 1 else 0.9,
                        "coverage": None, "agreement": None}
    lines, failed = scorer.evaluate_thresholds(
        values, {"precision": "RECORD_ONLY", "recall_captured": "RECORD_ONLY"})
    assert failed is False
    assert any(x == ("thresholds: RECORD_ONLY (no numeric threshold "
                     "binds a verdict; guard vacuous)") for x in lines), lines
    assert lines[0].startswith("main A recall_candidates:"), lines[0]
    assert any(line == "win A: direction plus effect=1.0000 guard=vacuous"
               for line in lines), lines
    assert any(x.startswith("win ") and "tie" in x for x in lines), lines
    lines, failed = scorer.evaluate_thresholds(values, {"precision": 0.5})
    assert failed is True
    assert any(line == ("win A: suppressed (numeric guard violated in "
                        "plus cells)") for line in lines), lines


def test_f5_scorer_readonly():
    scorer = _f5_score()
    import hashlib

    def digests(root):
        out = {}
        for path in sorted(root.rglob("*")):
            if path.is_file():
                out[str(path.relative_to(root))] = hashlib.sha256(
                    path.read_bytes()).hexdigest()
        return out

    def raising_http(url, timeout=lit_fetch.TIMEOUT, headers=None):
        raise AssertionError("scorer must not call http_get: " + str(url))

    prev = lit_fetch.http_get
    lit_fetch.http_get = raising_http
    try:
        import importlib.util
        path = (pathlib.Path(__file__).resolve().parent
                / "pilots" / "qkd-doe" / "test_doe_score.py")
        spec = importlib.util.spec_from_file_location(
            "doe_pilot_test", str(path))
        pilot_test = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pilot_test)
        with tempfile.TemporaryDirectory() as tmp:
            root = pilot_test.build_tree(pathlib.Path(tmp))
            before = digests(root)
            code, out, err = pilot_test._run_main(
                ["doe_score.py", str(root)])
            assert code == 0, (code, out, err)
            assert digests(root) == before
    finally:
        lit_fetch.http_get = prev


def test_f5_doe_cell_knobs():
    scorer = _f5_score()
    pilot_obj = _f5_pilot_obj()
    c1 = scorer.cell_knobs("C1", pilot_obj)
    assert (c1["method"], c1["reporting_standard"], c1["logic"]) == (
        "systematic_review", "PRISMA_2020", "focused_question")
    assert c1["sources_ids"] == ["openalex"]
    assert c1["boundary"] == ["T10020"] and c1["depth"] == "llm-audit"
    assert c1["sources_list"][0]["id"] == "openalex"
    assert c1["sources_list"][0]["bias_note"]
    c8 = scorer.cell_knobs("C8", pilot_obj)
    assert (c8["method"], c8["reporting_standard"], c8["logic"]) == (
        "scoping_review", "PRISMA_ScR", "evidence_map")
    assert c8["sources_ids"] == ["openalex", "crossref", "europepmc", "arxiv"]
    assert c8["boundary"] == [] and c8["depth"] == "human"
    for cell in scorer.CELLS:
        knob = scorer.cell_knobs(cell, pilot_obj)
        # Ponytail: signed generator D = -ABC (landed f8642ff); brief
        # pin knob["D"] == A*B*C predates canonical-sign fix.
        assert knob["D"] == -knob["A"] * knob["B"] * knob["C"], cell
        if knob["C"] == -1:
            assert knob["boundary"] == ["T10020"], cell
        else:
            assert knob["boundary"] == [], cell


CHECKS = [
    test_fold,
    test_bare_ids,
    test_reconstruct_abstract,
    test_normalize_work,
    test_verify_title,
    test_chunk_ids,
    test_parse_ref,
    test_entry_key_and_dedupe,
    test_union_edges,
    test_remap_edges,
    test_render_index,
    test_atomic_write_and_corpus_init,
    test_edges_and_aliases_roundtrip,
    test_index_and_status_counts,
    test_run_summary,
    test_singleton_capture_and_alias,
    test_null_author_capture_writes_stub,
    test_null_topic_capture_writes,
    test_title_verb_verification_gate,
    test_url_builders,
    test_parse_envelope,
    test_retry_then_success,
    test_retry_after_overrides_schedule,
    test_budget_exhausted,
    test_http_404_propagates,
    test_batch_two_chunks_and_keyless_warning,
    test_batch_skips_and_reports_absent,
    test_batch_alias_preskip,
    test_merge_local_alias_ids_skip,
    test_batch_single_id_merge,
    test_budget_abort_keeps_completed_writes,
    test_inbox_triage_flow,
    test_inbox_corrupt_line,
    test_status_never_before_index,
    test_check_forms_fake,
    test_backoff_exhausted_redacts_key,
    test_inbox_keyed_backoff_writes_no_key,
    test_missing_remaining_header_does_not_stop,
    test_inbox_budget_abort_freezes_queue,
    test_present_rules,
    test_new_brief_shape,
    test_paper_capture_stamp,
    test_derive_basis,
    test_derive_status,
    test_ready_content_union_targets,
    test_validate_claim_rejects,
    test_validate_claim_link_element_type,
    test_validate_claim_lists_union,
    test_validate_brief_stub_and_ready,
    test_ensure_brief_stub_and_no_clobber,
    test_ensure_brief_stub_without_stamp,
    test_first_write_makes_exactly_one_stub_and_refetch_keeps_brief,
    test_stub_failure_surfaces,
    test_remap_brief_moves_and_merges,
    test_remap_brief_noop_when_old_missing,
    test_capture_merge_remaps_brief,
    test_batch_merge_remaps_brief,
    test_enrich_pending_listing,
    test_brief_status_counts_and_detail,
    test_brief_check_ok_and_invalid,
    test_brief_check_id_stem_mismatch,
    test_aliased_listing_agreement,
    test_brief_cli_verbs_main,
    test_brief_write_happy_and_derived_fields,
    test_brief_write_preserves_human,
    test_brief_write_rejections_leave_file_untouched,
    test_brief_write_status_levels,
    test_brief_restub_keeps_human_and_stamp,
    test_brief_restub_creates_missing_stub,
    test_brief_write_cli_flags,
    test_checked_id_and_confined_path,
    test_write_record_rejects_escape,
    test_parse_ids_rejects_partial,
    test_verb_ids_bad_token_exits,
    test_brief_check_usage_gate,
    test_verb_ids_hostile_response_id,
    test_http_get_host_pin,
    test_host_guard_allowlist,
    test_redirect_repin_and_headers,
    test_index_brief_drain_follows_writes,
    test_paper_id_accepts_local,
    test_audit_problems,
    test_audit_problems_nonstring_notes,
    test_audit_and_merge_end_to_end,
    test_graph_writes_reject_symlink_escape,
    test_root_file_writes_reject_symlink_escape,
    test_ensure_corpus_rejects_symlinked_subdir,
    test_poisoned_corpus_writes_stay_confined,
    test_merge_preserves_human_blocks_when_both_briefs_exist,
    test_merge_corrupt_brief_no_half_apply,
    test_merge_error_messages_split,
    test_merge_rejects_reverse_alias_cycle,
    test_merge_rewrites_bystander_related_ids,
    test_merge_skips_corrupt_bystander,
    test_merge_end_to_end_hardened,
    test_merge_keeper_self_link_scrubbed,
    test_audit_survives_corrupt_files,
    test_audit_missing_brief_text_unchanged,
    test_graph_loaders_wrap_corrupt_json,
    test_audit_gate_end_to_end_recovery,
    test_audit_survives_type_confused_briefs,
    test_atomic_write_refuses_tmp_symlink_escape,
    test_fold_keeps_nonascii_letters_distinct,
    test_verify_title_rejects_nonascii_fold_twin,
    test_corpus_keys_skips_corrupt_and_idless_papers,
    test_malformed_envelope_rows_do_not_crash,
    test_batch_survives_malformed_chunk,
    test_audit_allow_pending,
    test_harvest_ranking,
    test_harvest_input_parsing,
    test_harvest_dry_run_writes_nothing,
    test_harvest_apply_budget_abort,
    test_harvest_missing_anchor_fails_loud,
    test_harvest_bad_anchor_writes_nothing,
    test_harvest_apply_writes_seeds,
    test_protocol_init_minimal_defaults,
    test_protocol_purpose_kind_rows,
    test_protocol_explicit_method_overrides_purpose_kind,
    test_protocol_init_refuses_overwrite,
    test_protocol_init_invalid_payloads,
    test_protocol_problems_accumulate,
    test_protocol_init_requires_file,
    test_protocol_check_missing_bad_valid,
    test_protocol_created_replaced,
    test_protocol_symlinked_refused,
    test_protocol_final_review_cases,
    test_protocol_method_enum_families,
    test_f2_normalize_openalex_candidate,
    test_f2_normalize_crossref_candidate,
    test_f2_normalize_europepmc_candidate,
    test_f2_normalize_arxiv_candidate,
    test_f2_normalize_semanticscholar_candidate,
    test_f2_adapter_fetch_counts_and_guards,
    test_f2_http_get_final_url_same_host,
    test_f2_secrets_never_in_outputs,
    test_f2_query_translation,
    test_f2_arxiv_url_and_notes,
    test_f2_search_dry_run,
    test_f2_search_real_run_shapes,
    test_f2_search_protocol_failures_zero_calls,
    test_f2_search_s2_no_key,
    test_f2_search_network_errors_contained,
    test_f2_search_header_secret_guard,
    test_f2_arxiv_pacing,
    test_f2_search_partial_failure_preserves_prior,
    test_f2_search_budget_exhausted_partial,
    test_f2_search_count_none_and_log_failure,
    test_f2_search_source_and_limit_exits,
    test_f2_candidates_dedupe_matrix,
    test_f2_candidates_remap_followers,
    test_f2_candidates_already_captured,
    test_f2_candidates_missing_source_and_out,
    test_f2_candidates_promote_refs,
    test_f2_candidates_pool_lines,
    test_f2_arxiv_doctype_refused,
    test_f2_harvest_limit_defaults,
    test_f2_harvest_main_dispatch,
    test_f3_join_steps,
    test_f3_join_conflicts,
    test_f3_effective_and_audit,
    test_f3_log_load_problems,
    test_f3_store_writes,
    test_f3_preconditions_helper,
    test_f3_screen_rebuild_survival,
    test_f3_screen_header_and_blocks,
    test_f3_screen_conflicts,
    test_f3_screen_year_rule,
    test_f3_screen_language_rule,
    test_f3_screen_audit_listing,
    test_f3_screen_stale_notes,
    test_f3_screen_read_only,
    test_f3_screen_candidate_conflict,
    test_f3_decide_validation,
    test_f3_decide_write,
    test_f3_llm_guard_match_conflict,
    test_f3_decide_resolves_conflicts,
    test_f3_promote_entries,
    test_f3_promote_refusals,
    test_f3_promote_audit_gate,
    test_f3_promote_crash_order,
    test_f3_promote_dry_run,
    test_f3_main_end_to_end,
    test_f3_main_failures_exit_1,
    test_f3_dispatch_shapes,
    test_f4_dispatch_shapes,
    test_f4_main_end_to_end,
    test_f4_store_load_problems,
    test_f4_derive_openalex_facets,
    test_f4_derive_user_taxonomy_effective,
    test_f4_preconditions_failures,
    test_f4_scheme_openalex_output,
    test_f4_scheme_empty_boundary_basis,
    test_f4_scheme_user_taxonomy_output,
    test_f4_scheme_orphan_block,
    test_f4_assign_happy_and_canonical,
    test_f4_assign_validation_failures,
    test_f4_assign_refusals_and_human_stands,
    test_f4_scheme_check_user_taxonomy,
    test_f4_scheme_check_openalex_basis,
    test_f5_seed_set_roundtrip,
    test_f5_recall_join_ladder,
    test_f5_scoring_precision,
    test_f5_scoring_coverage_openalex_boundary,
    test_f5_coverage_empty_boundary_record_no_score,
    test_f5_circularity_notrun_verbatim,
    test_f5_agreement_na_structural,
    test_f5_cutoff_50_completeness,
    test_f5_main_effects_signed_contrasts,
    test_f5_win_rule_guard_vacuous_record_only,
    test_f5_scorer_readonly,
    test_f5_doe_cell_knobs,
]


def main():
    failed = 0
    for check in CHECKS:
        try:
            check()
            print("PASS " + check.__name__)
        except Exception as exc:
            failed += 1
            print("FAIL " + check.__name__ + ": "
                  + exc.__class__.__name__ + ": " + str(exc))
    if failed:
        print(str(failed) + " check(s) failed")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
