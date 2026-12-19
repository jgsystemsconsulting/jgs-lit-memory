# Copyright (c) 2026 JG Systems Consulting Ltd. Source: https://github.com/jgsystemsconsulting/jgs-lit-memory. See LICENSE.
# SPDX-License-Identifier: MPL-2.0
"""lit_fetch.py: capture OpenAlex works into a .lit corpus.

Single file, Python 3.9+ standard library only. Part of jgs-lit-memory.
See README.md and skills/lit-capture/SKILL.md.
"""

import argparse
import datetime
import hashlib
import html
import http.client
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree

from pathlib import Path

OA_PREFIX = "https://openalex.org/"
DOI_PREFIX = "https://doi.org/"


# ---------------------------------------------------------------------------
# pure corpus logic: identity and normalization (no network)
# ---------------------------------------------------------------------------

def bare_wid(value):
    """Strip the https://openalex.org/ prefix; return e.g. W2741809809."""
    return str(value).strip().removeprefix(OA_PREFIX)


def bare_doi(value):
    """Lowercase and strip any https://doi.org/ prefix; None stays None."""
    if not value:
        return None
    d = str(value).strip().lower()
    if d.startswith(DOI_PREFIX):
        d = d[len(DOI_PREFIX):]
    return d or None


def fold(title):
    """Case-insensitive comparison key: casefold, strip accents, keep
    Unicode letters and digits, collapse separators to single spaces.

    The old [0-9a-z] filter deleted every non-ASCII character, so distinct
    titles with Greek letters or CJK collided; keeping Unicode alphanumerics
    keeps distinct titles distinct while accented forms still match their
    bare forms ("Café" == "cafe").
    """
    if not title:
        return ""
    text = unicodedata.normalize("NFKD", str(title))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.casefold()
    text = "".join(ch if ch.isalnum() else " " for ch in text)
    return re.sub(r"\s+", " ", text).strip()


def reconstruct_abstract(inv_idx):
    """Rebuild abstract text from an abstract_inverted_index.

    None or empty stays None. Trailing junk in the index is kept verbatim;
    v1 never strips it (spec: joined text kept verbatim).
    """
    if not isinstance(inv_idx, dict) or not inv_idx:
        return None
    positions = {}
    for word, idxs in inv_idx.items():
        if not isinstance(idxs, (list, tuple)):
            continue
        for i in idxs:
            if isinstance(i, int):
                positions[i] = word
    return " ".join(positions[i] for i in sorted(positions))


def author_display_name(authorship):
    """Return display_name, or None when author object or name absent."""
    if not isinstance(authorship, dict):
        return None
    author = authorship.get("author")
    if not isinstance(author, dict):
        return None
    return author.get("display_name") or None


def _dict_or_empty(value):
    return value if isinstance(value, dict) else {}


def _clean_refs(values):
    if not isinstance(values, (list, tuple)):
        return []
    refs = []
    for value in values:
        if not isinstance(value, str):
            continue
        ref = bare_wid(value)
        if WID_RE.match(ref):
            refs.append(ref)
    return refs


def _list_or_empty(values):
    return values if isinstance(values, (list, tuple)) else []


def _keyword_names(values):
    """Keyword display names from an OpenAlex keywords list. Non-dict rows
    and blank names drop out; absent or non-list input yields []."""
    return [k["display_name"] for k in _list_or_empty(values)
            if isinstance(k, dict) and k.get("display_name")]


def _primary_topic(value):
    """Normalize primary_topic to {"id", "display_name"} or None. The id is
    the bare topic id (T12345); a topic with neither id nor name is None."""
    topic = _dict_or_empty(value)
    tid = bare_wid(topic.get("id")) if topic.get("id") else None
    name = topic.get("display_name") or None
    if tid is None and name is None:
        return None
    return {"id": tid, "display_name": name}


def normalize_work(payload, seed, source, captured_at=None):
    """Map a raw OpenAlex work object to the corpus record schema.

    The record id is the bare canonical W-id and always matches the file name
    the caller writes. captured_at defaults to now, ISO 8601 UTC.
    """
    if not isinstance(payload, dict):
        raise IdentityError("rejected payload: not an object")
    if captured_at is None:
        captured_at = now_iso()
    open_access = _dict_or_empty(payload.get("open_access"))
    primary_location = _dict_or_empty(payload.get("primary_location"))
    source_obj = _dict_or_empty(primary_location.get("source"))
    return {
        "id": checked_id(payload.get("id"), WID_RE),
        "doi": bare_doi(payload.get("doi")),
        "display_name": payload.get("display_name"),
        "publication_date": payload.get("publication_date"),
        "publication_year": payload.get("publication_year"),
        "cited_by_count": payload.get("cited_by_count"),
        "authors": [author_display_name(a)
                    for a in _list_or_empty(payload.get("authorships"))
                    if author_display_name(a)],
        "topics": [t["display_name"] for t in _list_or_empty(payload.get("topics"))
                   if isinstance(t, dict) and t.get("display_name")],
        "keywords": _keyword_names(payload.get("keywords")),
        "primary_topic": _primary_topic(payload.get("primary_topic")),
        "oa_url": open_access.get("oa_url"),
        "venue": source_obj.get("display_name"),
        "referenced_works": _clean_refs(payload.get("referenced_works")),
        "seed": seed,
        "captured_at": captured_at,
        "source": source,
        "abstract": reconstruct_abstract(payload.get("abstract_inverted_index")),
    }


def verify_title(query_title, candidates, author_surname=None, year=None):
    """Return the single verified candidate, else None.

    A candidate survives when fold(title) matches the query exactly and, when
    supplied, its authorships contain the surname (case-folded) and
    publication_year matches. Zero survivors, or two or more after the
    supplied checks, return None: near-misses and ambiguity never auto-write.
    """
    # non-dict candidates (malformed envelope rows) carry no title: skip them
    matches = [c for c in candidates
               if isinstance(c, dict)
               and fold(c.get("display_name")) == fold(query_title)]
    if author_surname is not None:
        s = author_surname.lower()
        matches = [c for c in matches
                   if any(s in (author_display_name(a) or "").lower()
                          for a in _list_or_empty(c.get("authorships")))]
    if year is not None:
        matches = [c for c in matches
                   if str(c.get("publication_year")) == str(year)]
    if len(matches) == 1:
        return matches[0]
    return None


def now_iso():
    """Current time, ISO 8601 UTC with Z suffix."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# pure corpus logic: inbox queue, citation graph, generated index
# ---------------------------------------------------------------------------

PAGE_SIZE = 100
HARVEST_PER_ANCHOR_CAP = 100
HARVEST_DEFAULT_LIMIT = 300

REF_RE = re.compile(r"^(doi|arxiv|title):(.+)$", re.S)
WID_RE = re.compile(r"^W\d+$")
# Local manual captures (not OpenAlex): LOCAL-<token>
PAPER_ID_RE = re.compile(r"^(?:W\d+|LOCAL-[A-Za-z0-9]+)$")


class IdentityError(ValueError):
    """Id rejected before a path join or an OpenAlex id filter."""


def checked_id(value, pattern):
    """bare_wid, then pattern.match. An empty string fails the match and
    raises like any other bad id; only parse_ids skips empty tokens."""
    bare = bare_wid(value)
    if not pattern.match(bare):
        raise IdentityError("rejected id: " + bare)
    return bare


def confined_path(lit_dir, *parts):
    """Join under lit_dir. Refuse a resolved path that is not lit_dir or a child."""
    base = Path(lit_dir).resolve()
    path = Path(lit_dir).joinpath(*parts)
    resolved = path.resolve()
    if resolved != base and base not in resolved.parents:
        raise IdentityError("path escapes corpus: " + str(resolved))
    return path


def paper_path(lit_dir, wid, pattern):
    return confined_path(lit_dir, "papers", checked_id(wid, pattern) + ".json")


def chunk_ids(ids, size=PAGE_SIZE):
    """Dedupe preserving first-seen order, then split into chunks of at most
    `size`. Chunks are computed after skip/dedupe (spec)."""
    seen = set()
    unique = []
    for raw in ids:
        w = bare_wid(raw)
        if w and w not in seen:
            seen.add(w)
            unique.append(w)
    return [unique[i:i + size] for i in range(0, len(unique), size)]


def parse_ref(ref):
    """Parse one inbox ref. Returns (kind, value) or None when malformed.

    kind is "doi", "wid", "arxiv", or "title". "W<digits>" is a wid; anything
    else must carry one of the three kind prefixes.
    """
    if not ref:
        return None
    r = str(ref).strip()
    if WID_RE.match(r):
        return ("wid", r)
    m = REF_RE.match(r)
    if m:
        return (m.group(1), m.group(2).strip())
    return None


def entry_key(entry):
    """Normalize one inbox entry to its dedupe key form (spec: doi refs to
    normalized DOI, W-ids to W-id, title-form and arxiv-form to folded title)."""
    kind, value = entry["_ref"]
    if kind == "doi":
        return "doi:" + (bare_doi(value) or value)
    if kind == "wid":
        return "wid:" + value
    if kind == "arxiv" and not entry.get("title"):
        return "arxiv:" + value
    return "title:" + fold(entry.get("title") or "")


def corpus_keys(papers_dir):
    """Known-ID set for inbox dedupe: canonical W-ids, bare normalized DOIs,
    and folded display_names of existing records."""
    keys = set()
    for path in sorted(Path(papers_dir).glob("*.json")):
        rec = _read_paper_json(path)
        if not rec or not rec.get("id"):
            # Corrupt or id-less record: skipped for dedupe so --inbox keeps
            # working; --audit names the culprit file.
            continue
        keys.add("wid:" + rec["id"])
        if rec.get("doi"):
            keys.add("doi:" + rec["doi"])
        if rec.get("display_name"):
            keys.add("title:" + fold(rec["display_name"]))
    return keys


def dedupe_inbox(entries, known_keys):
    """Return (kept, duplicates). Duplicate = key in known_keys, or key equal
    to an earlier entry in the same file."""
    kept, duplicates, seen = [], [], set()
    for entry in entries:
        k = entry_key(entry)
        if k in known_keys or k in seen:
            duplicates.append(entry)
        else:
            seen.add(k)
            kept.append(entry)
    return kept, duplicates


def _valid_edge(e):
    return (isinstance(e, dict)
            and isinstance(e.get("source"), str)
            and isinstance(e.get("target"), str)
            and PAPER_ID_RE.match(e["source"])
            and PAPER_ID_RE.match(e["target"]))


def _edge_or_none(e):
    if not isinstance(e, dict):
        return None
    source, target = e.get("source"), e.get("target")
    if not isinstance(source, str) or not isinstance(target, str):
        return None
    if not (PAPER_ID_RE.match(source) and PAPER_ID_RE.match(target)):
        return None
    return {"source": source, "target": target}


def union_edges(existing, new):
    """Union edge lists, deduped on (source, target), input order preserved."""
    out, seen = [], set()
    for e in list(existing) + list(new):
        edge = _edge_or_none(e)
        if edge is None:
            continue
        key = (edge["source"], edge["target"])
        if key not in seen and key[0] != key[1]:
            seen.add(key)
            out.append(edge)
    return out


def resolve_alias(wid, aliases):
    """Follow alias chains to the final canonical W-id. Cycle-safe."""
    if not isinstance(aliases, dict):
        return wid
    seen = set()
    while isinstance(wid, str) and wid in aliases and wid not in seen:
        seen.add(wid)
        nxt = aliases[wid]
        if not isinstance(nxt, str):
            break
        wid = nxt
    return wid


def remap_edges(edges, aliases):
    """Repoint every edge endpoint through the full alias table."""
    out = []
    for e in edges or []:
        edge = _edge_or_none(e)
        if edge is None:
            continue
        source = resolve_alias(edge["source"], aliases)
        target = resolve_alias(edge["target"], aliases)
        if (isinstance(source, str) and isinstance(target, str)
                and PAPER_ID_RE.match(source) and PAPER_ID_RE.match(target)):
            out.append({"source": source, "target": target})
    return out


# ---------------------------------------------------------------------------
# pure corpus logic: analysis briefs (sidecar .lit/briefs/<W-id>.json)
# ---------------------------------------------------------------------------

BRIEF_SCHEMA_VERSION = 1
BRIEF_STATUS = ("pending", "partial", "ready", "stale")   # stale reserved, v1 never writes it
BRIEF_BASIS = ("none", "abstract", "fulltext", "mixed")
CLAIM_TYPES = ("contribution", "finding", "method", "limit", "assumption", "other")
CLAIM_BASIS = ("abstract", "fulltext", "human")
CLAIM_CONFIDENCE = ("low", "med", "high")
CLAIM_REQUIRED = ("id", "text", "type", "confidence", "basis")
AGENT_TEXT_FIELDS = ("overview", "methods_tests", "limits", "why_it_matters", "notes")


def present_str(value):
    """A string field is present when non-null with stripped length > 0."""
    return isinstance(value, str) and bool(value.strip())


def present_claims(claims):
    """A claims array is present when at least one claim has present text."""
    return any(isinstance(c, dict) and present_str(c.get("text"))
               for c in claims or [])


def empty_agent_block():
    """Agent-owned fields; the agent block is fully replaced on re-enrich."""
    return {"overview": "", "claims": [], "methods_tests": "", "limits": "",
            "why_it_matters": "", "related_in_corpus": [], "open_questions": [],
            "notes": ""}


def empty_human_block():
    """Human-owned fields; merge-only. null means "not dictated by the user"."""
    return {"overview": None, "claims": [], "methods_tests": None, "limits": None,
            "why_it_matters": None, "open_questions": [], "notes": None}


def new_brief(wid, paper_captured_at=None):
    """The stub shape: pending, no stamps, empty shells. No placeholder claims."""
    return {"id": wid,
            "schema_version": BRIEF_SCHEMA_VERSION,
            "status": "pending",
            "basis": "none",
            "enriched_at": None,
            "enrichment_source": None,
            "paper_captured_at": paper_captured_at,
            "agent": empty_agent_block(),
            "human": empty_human_block()}


def paper_capture_stamp(paper):
    """The paper record's capture stamp (captured_at), or None."""
    if not isinstance(paper, dict):
        return None
    stamp = paper.get("captured_at")
    return stamp if isinstance(stamp, str) and stamp.strip() else None


def derive_basis(agent):
    """Top-level basis from agent.claims basis values only (human claims never
    move it). No claims with present text -> none; all-abstract -> abstract;
    all-fulltext -> fulltext; any other combination (including human-only,
    which is unexpected) -> mixed."""
    bases = [c.get("basis") for c in (agent or {}).get("claims") or []
             if isinstance(c, dict) and present_str(c.get("text"))]
    if not bases:
        return "none"
    if set(bases) == {"abstract"}:
        return "abstract"
    if set(bases) == {"fulltext"}:
        return "fulltext"
    return "mixed"


def nonempty_agent(agent):
    """Any agent-authored content at all (spec: pending vs partial gate)."""
    a = agent or {}
    return bool(present_str(a.get("overview"))
                or present_str(a.get("methods_tests"))
                or present_str(a.get("limits"))
                or present_str(a.get("why_it_matters"))
                or present_str(a.get("notes"))
                or (a.get("open_questions") or [])
                or (a.get("related_in_corpus") or [])
                or present_claims(a.get("claims")))


def ready_content(agent, union_ids):
    """Ready predicate on the agent block: overview, at least one claim with
    present text, methods_tests / limits / why_it_matters present, every such
    claim carrying allowed type / confidence / basis enums, and every
    supports / contradicts target existing in the agent+human claim-id union."""
    a = agent or {}
    if not present_str(a.get("overview")):
        return False
    claims = [c for c in a.get("claims") or []
              if isinstance(c, dict) and present_str(c.get("text"))]
    if not claims:
        return False
    for field in ("methods_tests", "limits", "why_it_matters"):
        if not present_str(a.get(field)):
            return False
    for c in claims:
        if c.get("type") not in CLAIM_TYPES:
            return False
        if c.get("confidence") not in CLAIM_CONFIDENCE:
            return False
        if c.get("basis") not in CLAIM_BASIS:
            return False
        for t in (c.get("supports") or []) + (c.get("contradicts") or []):
            if t not in union_ids:
                return False
    return True


def derive_status(agent, union_ids):
    """Closed function; stored status is ignored. pending -> ready -> partial."""
    if not nonempty_agent(agent):
        return "pending"
    if ready_content(agent, union_ids):
        return "ready"
    return "partial"


class BriefValidationError(Exception):
    """--brief-write rejects the payload before any file is written."""


def validate_claim(claim, where):
    """Schema-validate one claim object. id / text / type / confidence / basis
    are required (text may be "" and simply counts as absent for derivation;
    id must be non-empty). Optional: support, page, section, supports,
    contradicts."""
    if not isinstance(claim, dict):
        raise BriefValidationError(where + ": claim is not an object")
    for field in CLAIM_REQUIRED:
        if field not in claim:
            raise BriefValidationError(where + ": missing required field " + field)
    if not isinstance(claim["id"], str) or not claim["id"].strip():
        raise BriefValidationError(where + ": id must be a non-empty string")
    if not isinstance(claim["text"], str):
        raise BriefValidationError(where + ": text must be a string")
    if claim["type"] not in CLAIM_TYPES:
        raise BriefValidationError(where + ": illegal type " + repr(claim["type"]))
    if claim["confidence"] not in CLAIM_CONFIDENCE:
        raise BriefValidationError(where + ": illegal confidence "
                                   + repr(claim["confidence"]))
    if claim["basis"] not in CLAIM_BASIS:
        raise BriefValidationError(where + ": illegal basis " + repr(claim["basis"]))
    for field in ("support", "page", "section"):
        if field in claim and claim[field] is not None and not isinstance(claim[field], str):
            raise BriefValidationError(where + ": " + field + " must be a string or null")
    for field in ("supports", "contradicts"):
        if field not in claim:
            continue
        if not isinstance(claim[field], list):
            raise BriefValidationError(where + ": " + field + " must be an array")
        for t in claim[field]:
            if not isinstance(t, str) or not t.strip():
                raise BriefValidationError(
                    where + ": " + field + " element must be a non-empty string")


def validate_claim_lists(agent, human):
    """Schema-validate every claim in both lists, then enforce claim-id
    uniqueness and supports / contradicts target existence over the union.
    Returns the union id set. Raises BriefValidationError."""
    ids = []
    for where, block in (("agent", agent), ("human", human)):
        claims = (block or {}).get("claims") or []
        if not isinstance(claims, list):
            raise BriefValidationError(where + ".claims must be an array")
        for i, c in enumerate(claims):
            validate_claim(c, "{0}.claims[{1}]".format(where, i))
            ids.append(c["id"])
    union = set(ids)
    if len(union) != len(ids):
        raise BriefValidationError(
            "duplicate claim ids across agent+human claims")
    for where, block in (("agent", agent), ("human", human)):
        for i, c in enumerate((block or {}).get("claims") or []):
            for field in ("supports", "contradicts"):
                for t in c.get(field) or []:
                    if t not in union:
                        raise BriefValidationError(
                            "{0}.claims[{1}].{2}: target {3} not in the "
                            "claim union".format(where, i, field, t))
    return union


def validate_brief(brief):
    """Structural validation of one stored brief. Returns a list of problem
    strings; empty means valid. Also re-derives basis and status so a
    hand-edited file cannot claim a status its content does not support."""
    problems = []
    if not isinstance(brief, dict):
        return ["brief is not an object"]
    if brief.get("schema_version") != BRIEF_SCHEMA_VERSION:
        problems.append("schema_version must be " + str(BRIEF_SCHEMA_VERSION))
    if brief.get("status") not in BRIEF_STATUS:
        problems.append("illegal status " + repr(brief.get("status")))
    if brief.get("basis") not in BRIEF_BASIS:
        problems.append("illegal basis " + repr(brief.get("basis")))
    for field in ("enriched_at", "enrichment_source", "paper_captured_at"):
        if brief.get(field) is not None and not isinstance(brief[field], str):
            problems.append(field + " must be a string or null")
    if brief.get("enrichment_source") not in ("agent", "mixed", None):
        problems.append("enrichment_source must be agent, mixed, or null")
    agent = brief.get("agent")
    human = brief.get("human")
    if not isinstance(agent, dict):
        problems.append("agent must be an object")
        agent = {}
    if not isinstance(human, dict):
        problems.append("human must be an object")
        human = {}
    ids = set()
    try:
        ids = validate_claim_lists(agent, human)
    except BriefValidationError as exc:
        problems.append(str(exc))
    for where, block, allow_none in (("agent", agent, False), ("human", human, True)):
        for field in AGENT_TEXT_FIELDS:
            value = block.get(field)
            if value is None:
                if not allow_none:
                    problems.append(where + "." + field + " must be a string")
            elif not isinstance(value, str):
                problems.append(where + "." + field + " must be a string")
        questions = block.get("open_questions")
        if questions is not None and (not isinstance(questions, list)
                                      or any(not isinstance(q, str) for q in questions)):
            problems.append(where + ".open_questions must be an array of strings")
    related = agent.get("related_in_corpus")
    if related is not None and not isinstance(related, list):
        problems.append("agent.related_in_corpus must be an array")
    elif isinstance(related, list):
        for i, r in enumerate(related):
            if (not isinstance(r, dict) or not present_str(r.get("id"))
                    or not PAPER_ID_RE.match(str(r.get("id")))):
                problems.append("agent.related_in_corpus[{0}] needs an object "
                                "with a W-id".format(i))
            elif r.get("note") is not None and not isinstance(r.get("note"), str):
                problems.append("agent.related_in_corpus[{0}].note must be a "
                                "string".format(i))
    if not problems:
        if derive_basis(agent) != brief.get("basis"):
            problems.append("basis does not match derive_basis")
        if derive_status(agent, ids) != brief.get("status"):
            problems.append("status does not match derive_status")
    return problems


# ---------------------------------------------------------------------------
# pure corpus logic: review protocol (.lit/protocol.json)
# ---------------------------------------------------------------------------

PROTOCOL_SCHEMA_VERSION = 1
PROTOCOL_FIELDS = ("schema_version", "created", "purpose", "purpose_kind",
                   "method", "reporting_standard", "truncations",
                   "refresh_days", "upstream", "sources", "scheme",
                   "eligibility", "seeds", "doe_cell_id")
PROTOCOL_PURPOSE_KINDS = ("answer_question", "map_evidence", "answer_fast",
                          "synthesise_reviews", "explain_mechanism",
                          "keep_current", "measure_field", "other")
PROTOCOL_REPORTING_STANDARDS = ("PRISMA_2020", "PRISMA_ScR", "ROSES",
                                "RAMESES", "COCHRANE_RAPID", "NONE")
# Grant and Booth (2009) typology of 14 review types (spec: Method slugs).
PROTOCOL_TYPOLOGY_METHODS = ("critical_review", "literature_review",
                             "mapping_review", "meta_analysis",
                             "mixed_studies_review", "overview",
                             "qualitative_systematic_review", "rapid_review",
                             "scoping_review", "state_of_the_art_review",
                             "systematic_review",
                             "systematic_search_and_review",
                             "systematized_review", "umbrella_review")
# Extensions outside the typology (spec): realist_synthesis (RAMESES),
# living_systematic_review (systematic plus refresh cadence),
# bibliometric_analysis (DOE method level).
PROTOCOL_EXTENSION_METHODS = ("realist_synthesis",
                              "living_systematic_review",
                              "bibliometric_analysis")
PROTOCOL_METHODS = PROTOCOL_TYPOLOGY_METHODS + PROTOCOL_EXTENSION_METHODS
PROTOCOL_ELIGIBILITY_LOGICS = ("focused_question", "evidence_map",
                               "programme_theory", "descriptive")
PROTOCOL_ELIGIBILITY_FIELDS = ("logic", "include", "exclude", "year_from",
                               "year_to", "languages")
PROTOCOL_SOURCE_IDS = ("openalex", "crossref", "europepmc", "arxiv",
                       "semantic_scholar")
PROTOCOL_SCHEME_IDS = ("openalex_topics", "user_taxonomy")
PROTOCOL_METHODS_BY_FAMILY = {
    "systematic": ("systematic_review", "meta_analysis",
                   "qualitative_systematic_review", "mixed_studies_review",
                   "systematic_search_and_review", "living_systematic_review",
                   "umbrella_review"),
    "rapid": ("rapid_review",),
    "map": ("scoping_review", "mapping_review"),
    "theory": ("realist_synthesis",),
    "descriptive": ("critical_review", "literature_review", "overview",
                    "state_of_the_art_review", "systematized_review",
                    "bibliometric_analysis"),
}
PROTOCOL_METHOD_FAMILY = {m: f for f, ms in PROTOCOL_METHODS_BY_FAMILY.items()
                          for m in ms}
PROTOCOL_FAMILY_LOGIC = {"systematic": "focused_question",
                         "rapid": "focused_question",
                         "map": "evidence_map",
                         "theory": "programme_theory",
                         "descriptive": "descriptive"}
# Allowed reporting standards per family, default first. NONE is
# descriptive-only: refused for systematic, rapid, map, and theory methods.
PROTOCOL_FAMILY_STANDARDS = {
    "systematic": ("PRISMA_2020", "ROSES"),
    "rapid": ("COCHRANE_RAPID", "PRISMA_2020"),
    "map": ("PRISMA_ScR", "ROSES"),
    "theory": ("RAMESES",),
    "descriptive": ("NONE",),
}
# purpose_kind -> (method, reporting_standard) defaults, systematic-first.
# "other" has no default: the payload must name method (spec step 149).
PROTOCOL_PURPOSE_METHOD_DEFAULTS = {
    "answer_question": ("systematic_review", "PRISMA_2020"),
    "map_evidence": ("scoping_review", "PRISMA_ScR"),
    "answer_fast": ("rapid_review", "COCHRANE_RAPID"),
    "synthesise_reviews": ("umbrella_review", "PRISMA_2020"),
    "explain_mechanism": ("realist_synthesis", "RAMESES"),
    "keep_current": ("living_systematic_review", "PRISMA_2020"),
    "measure_field": ("bibliometric_analysis", "NONE"),
    "other": None,
}
# Allowed (method, upstream.method) ladder pairs. A method absent here takes
# no upstream at all; any other upstream pair fails validation.
PROTOCOL_UPSTREAM_LADDER = {
    "systematic_review": ("scoping_review", "mapping_review"),
    "meta_analysis": ("systematic_review",),
    "umbrella_review": ("systematic_review", "meta_analysis",
                        "qualitative_systematic_review"),
    "living_systematic_review": ("systematic_review",),
    "rapid_review": ("systematic_review",),
}
PROTOCOL_SOURCE_BIAS_NOTES = {
    "openalex": ("Broad multidisciplinary index; topic and OA fields "
                 "machine-readable; legacy concepts field deprecated."),
    "crossref": "Metadata only for many records, no abstract guarantee; per-work `license[]` feeds rights bands.",
    "europepmc": ("Biomedical skew; full-text links present, licence field "
                  "absent on sampled records."),
    "arxiv": ("Preprints only; physics and CS skew; no peer-review signal."),
    "semantic_scholar": ("Keyed use only; keyless shared pool returned "
                         "HTTP 429."),
}
PROTOCOL_CREATED_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
PROTOCOL_TOPIC_RE = re.compile(r"^T[0-9]+\Z")
PROTOCOL_LANGUAGE_RE = re.compile(r"^[a-z]{2}\Z")
PROTOCOL_DOE_CELL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*\Z")

assert len(PROTOCOL_METHODS) == 17 and len(set(PROTOCOL_METHODS)) == 17
assert sorted(PROTOCOL_METHOD_FAMILY) == sorted(PROTOCOL_METHODS)


def _protocol_int(value):
    """True-level ints only; bool is an int subclass and must not pass."""
    return isinstance(value, int) and not isinstance(value, bool)


def _protocol_str_list_problems(value, path, non_empty):
    """Problems for a JSON string-array field: elements must be non-empty
    strings; an empty array fails only when non_empty."""
    if not isinstance(value, list):
        return [path + " must be an array"]
    problems = []
    for i, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            problems.append("{0}[{1}] must be a non-empty string"
                            .format(path, i))
    if non_empty and not value:
        problems.append(path + " must be a non-empty array")
    return problems


def apply_protocol_defaults(payload):
    """Fill absent keys only, per spec --init-protocol step 4. Mutates and
    returns payload; a non-dict payload returns unchanged for the caller to
    reject. Explicit values are never rewritten, only validated later.
    `created` is stamped by the caller via now_iso(); any payload value is
    replaced there, never here."""
    if not isinstance(payload, dict):
        return payload
    payload.setdefault("schema_version", PROTOCOL_SCHEMA_VERSION)
    if "purpose_kind" not in payload:
        payload["purpose_kind"] = "answer_question"
    purpose_kind = payload.get("purpose_kind")
    defaults = (PROTOCOL_PURPOSE_METHOD_DEFAULTS.get(purpose_kind)
                if isinstance(purpose_kind, str) else None)
    if defaults is not None and "method" not in payload:
        payload["method"] = defaults[0]
    if "reporting_standard" not in payload:
        method = payload.get("method")
        if isinstance(method, str) and method in PROTOCOL_METHOD_FAMILY:
            standard = PROTOCOL_FAMILY_STANDARDS[
                PROTOCOL_METHOD_FAMILY[method]][0]
        elif "method" not in payload and defaults is not None:
            standard = defaults[1]
        else:
            standard = None
        if standard is not None:
            payload["reporting_standard"] = standard
    payload.setdefault("truncations", [])
    payload.setdefault("refresh_days", None)
    payload.setdefault("upstream", None)
    if "sources" not in payload:
        payload["sources"] = [
            {"id": "openalex",
             "bias_note": PROTOCOL_SOURCE_BIAS_NOTES["openalex"]}]
    elif isinstance(payload["sources"], list):
        for entry in payload["sources"]:
            if (isinstance(entry, dict) and "bias_note" not in entry
                    and isinstance(entry.get("id"), str)
                    and entry.get("id") in PROTOCOL_SOURCE_BIAS_NOTES):
                entry["bias_note"] = PROTOCOL_SOURCE_BIAS_NOTES[entry["id"]]
    if "scheme" not in payload:
        payload["scheme"] = {"id": "openalex_topics", "boundary": [],
                             "labels": []}
    elif isinstance(payload["scheme"], dict):
        payload["scheme"].setdefault("id", "openalex_topics")
        payload["scheme"].setdefault("boundary", [])
        payload["scheme"].setdefault("labels", [])
    if "eligibility" not in payload:
        payload["eligibility"] = {}
    if isinstance(payload["eligibility"], dict):
        eligibility = payload["eligibility"]
        if ("logic" not in eligibility
                and isinstance(payload.get("method"), str)
                and payload.get("method") in PROTOCOL_METHOD_FAMILY):
            eligibility["logic"] = PROTOCOL_FAMILY_LOGIC[
                PROTOCOL_METHOD_FAMILY[payload["method"]]]
        eligibility.setdefault("exclude", [])
        eligibility.setdefault("year_from", None)
        eligibility.setdefault("year_to", None)
        eligibility.setdefault("languages", [])
    payload.setdefault("seeds", [])
    payload.setdefault("doe_cell_id", None)
    return payload


def validate_protocol(protocol):
    """Validate one .lit/protocol.json object. Returns a list of problem
    strings; empty means valid. Problems accumulate in spec check order
    (unknown/missing keys; types and enums; method/standard pair; family
    logic; truncations/refresh_days conditionals; upstream ladder; sources;
    scheme; eligibility; seeds; doe_cell_id; created) and name the JSON
    path. No early return except a non-dict top level."""
    problems = []
    if not isinstance(protocol, dict):
        return ["protocol must be an object"]
    for key in protocol:
        if key not in PROTOCOL_FIELDS:
            problems.append("unknown key: " + str(key))
    for field in PROTOCOL_FIELDS:
        if field not in protocol:
            problems.append(field + " is required")
    if "schema_version" in protocol:
        version = protocol.get("schema_version")
        if not _protocol_int(version) or version != PROTOCOL_SCHEMA_VERSION:
            problems.append("schema_version must be "
                            + str(PROTOCOL_SCHEMA_VERSION))
    if "purpose" in protocol and not present_str(protocol.get("purpose")):
        problems.append("purpose must be a non-empty string")
    if ("purpose_kind" in protocol
            and protocol.get("purpose_kind") not in PROTOCOL_PURPOSE_KINDS):
        problems.append("illegal purpose_kind "
                        + repr(protocol.get("purpose_kind")))
    if ("method" in protocol
            and protocol.get("method") not in PROTOCOL_METHODS):
        problems.append("illegal method " + repr(protocol.get("method")))
    if ("reporting_standard" in protocol
            and protocol.get("reporting_standard")
            not in PROTOCOL_REPORTING_STANDARDS):
        problems.append("illegal reporting_standard "
                        + repr(protocol.get("reporting_standard")))
    if "truncations" in protocol:
        problems.extend(_protocol_str_list_problems(
            protocol.get("truncations"), "truncations", False))
    if "refresh_days" in protocol:
        refresh = protocol.get("refresh_days")
        if refresh is not None and (not _protocol_int(refresh) or refresh < 1):
            problems.append("refresh_days must be null or an integer >= 1")
    if "upstream" in protocol:
        upstream = protocol.get("upstream")
        if upstream is not None:
            if not isinstance(upstream, dict):
                problems.append("upstream must be an object or null")
            else:
                for key in upstream:
                    if key not in ("method", "ref"):
                        problems.append("upstream." + str(key)
                                        + " is an unknown key")
                if "method" not in upstream:
                    problems.append("upstream.method is required")
                elif upstream.get("method") not in PROTOCOL_METHODS:
                    problems.append("upstream.method is not a known method: "
                                    + repr(upstream.get("method")))
                if "ref" not in upstream:
                    problems.append("upstream.ref is required")
                elif not present_str(upstream.get("ref")):
                    problems.append("upstream.ref must be a non-empty string")
    method = protocol.get("method")
    standard = protocol.get("reporting_standard")
    if (isinstance(method, str) and method in PROTOCOL_METHOD_FAMILY
            and isinstance(standard, str)
            and standard in PROTOCOL_REPORTING_STANDARDS):
        allowed = PROTOCOL_FAMILY_STANDARDS[PROTOCOL_METHOD_FAMILY[method]]
        if standard not in allowed:
            problems.append("reporting_standard " + repr(standard)
                            + " is not allowed for method " + repr(method)
                            + "; allowed: " + ", ".join(allowed))
    eligibility = protocol.get("eligibility")
    logic = eligibility.get("logic") if isinstance(eligibility, dict) else None
    if (isinstance(method, str) and method in PROTOCOL_METHOD_FAMILY
            and isinstance(logic, str)
            and logic in PROTOCOL_ELIGIBILITY_LOGICS):
        expected = PROTOCOL_FAMILY_LOGIC[PROTOCOL_METHOD_FAMILY[method]]
        if logic != expected:
            problems.append("eligibility.logic must be " + expected
                            + " for method " + repr(method))
    truncations = protocol.get("truncations")
    if method == "rapid_review":
        if isinstance(truncations, list) and not truncations:
            problems.append("truncations must be non-empty for method "
                            "'rapid_review'")
    elif isinstance(method, str) and method in PROTOCOL_METHOD_FAMILY:
        if isinstance(truncations, list) and truncations:
            problems.append("truncations must be empty unless method is "
                            "'rapid_review'")
    refresh_days = protocol.get("refresh_days")
    if method == "living_systematic_review":
        if "refresh_days" in protocol and refresh_days is None:
            problems.append("refresh_days must be an integer >= 1 for "
                            "method 'living_systematic_review'")
    elif isinstance(method, str) and method in PROTOCOL_METHOD_FAMILY:
        if refresh_days is not None:
            problems.append("refresh_days must be null unless method is "
                            "'living_systematic_review'")
    upstream = protocol.get("upstream")
    if isinstance(upstream, dict):
        upstream_method = upstream.get("method")
        if (isinstance(method, str) and method in PROTOCOL_METHODS
                and isinstance(upstream_method, str)
                and upstream_method in PROTOCOL_METHODS
                and upstream_method
                not in PROTOCOL_UPSTREAM_LADDER.get(method, ())):
            problems.append("upstream.method " + repr(upstream_method)
                            + " is not on the ladder for method "
                            + repr(method))
    if "sources" in protocol:
        sources = protocol.get("sources")
        if not isinstance(sources, list):
            problems.append("sources must be an array")
        else:
            if not sources:
                problems.append("sources must be a non-empty array")
            seen_sources = set()
            for i, entry in enumerate(sources):
                path = "sources[{0}]".format(i)
                if not isinstance(entry, dict):
                    problems.append(path + " must be an object")
                    continue
                for key in entry:
                    if key not in ("id", "bias_note"):
                        problems.append(path + "." + str(key)
                                        + " is an unknown key")
                source_id = entry.get("id")
                if source_id not in PROTOCOL_SOURCE_IDS:
                    problems.append(path + ".id is not a known source id: "
                                    + repr(source_id))
                elif source_id in seen_sources:
                    problems.append(path + ".id duplicates source "
                                    + repr(source_id))
                else:
                    seen_sources.add(source_id)
                if not present_str(entry.get("bias_note")):
                    problems.append(path + ".bias_note must be a "
                                    "non-empty string")
            if sources and "openalex" not in seen_sources:
                problems.append("sources must include openalex")
    if "scheme" in protocol:
        scheme = protocol.get("scheme")
        if not isinstance(scheme, dict):
            problems.append("scheme must be an object")
        else:
            for key in scheme:
                if key not in ("id", "boundary", "labels"):
                    problems.append("scheme." + str(key)
                                    + " is an unknown key")
            for field in ("id", "boundary", "labels"):
                if field not in scheme:
                    problems.append("scheme." + field + " is required")
            scheme_id = scheme.get("id")
            if "id" in scheme and scheme_id not in PROTOCOL_SCHEME_IDS:
                problems.append("scheme.id is not a known scheme id: "
                                + repr(scheme_id))
            boundary = scheme.get("boundary")
            labels = scheme.get("labels")
            if scheme_id == "openalex_topics":
                if isinstance(boundary, list):
                    seen_topics = set()
                    for i, topic in enumerate(boundary):
                        if (not isinstance(topic, str)
                                or not PROTOCOL_TOPIC_RE.match(topic)):
                            problems.append(
                                "scheme.boundary[{0}] must be an OpenAlex "
                                "topic id (T<digits>)".format(i))
                        elif topic in seen_topics:
                            problems.append(
                                "scheme.boundary[{0}] duplicates topic "
                                .format(i) + repr(topic))
                        else:
                            seen_topics.add(topic)
                elif "boundary" in scheme:
                    problems.append("scheme.boundary must be an array")
                if isinstance(labels, list) and labels:
                    problems.append("scheme.labels must be empty for scheme "
                                    "'openalex_topics'")
                elif "labels" in scheme and not isinstance(labels, list):
                    problems.append("scheme.labels must be an array")
            elif scheme_id == "user_taxonomy":
                if isinstance(boundary, list) and boundary:
                    problems.append("scheme.boundary must be empty for "
                                    "scheme 'user_taxonomy'")
                elif "boundary" in scheme and not isinstance(boundary, list):
                    problems.append("scheme.boundary must be an array")
                if isinstance(labels, list):
                    problems.extend(_protocol_str_list_problems(
                        labels, "scheme.labels", False))
                    seen_labels = set()
                    for i, label in enumerate(labels):
                        if isinstance(label, str) and label.strip():
                            if label in seen_labels:
                                problems.append(
                                    "scheme.labels[{0}] duplicates label "
                                    .format(i) + repr(label))
                            seen_labels.add(label)
                elif "labels" in scheme:
                    problems.append("scheme.labels must be an array")
    if "eligibility" in protocol:
        if not isinstance(eligibility, dict):
            problems.append("eligibility must be an object")
        else:
            for key in eligibility:
                if key not in PROTOCOL_ELIGIBILITY_FIELDS:
                    problems.append("eligibility." + str(key)
                                    + " is an unknown key")
            for field in PROTOCOL_ELIGIBILITY_FIELDS:
                if field not in eligibility:
                    problems.append("eligibility." + field + " is required")
            if ("logic" in eligibility
                    and eligibility.get("logic")
                    not in PROTOCOL_ELIGIBILITY_LOGICS):
                problems.append("eligibility.logic is not a known "
                                "eligibility logic: "
                                + repr(eligibility.get("logic")))
            if "include" in eligibility:
                problems.extend(_protocol_str_list_problems(
                    eligibility.get("include"), "eligibility.include", True))
            if "exclude" in eligibility:
                problems.extend(_protocol_str_list_problems(
                    eligibility.get("exclude"), "eligibility.exclude", False))
            years = {}
            for field in ("year_from", "year_to"):
                if field not in eligibility:
                    continue
                year = eligibility.get(field)
                if year is None:
                    years[field] = None
                elif not _protocol_int(year) or not 1000 <= year <= 9999:
                    problems.append("eligibility." + field
                                    + " must be a four-digit year or null")
                else:
                    years[field] = year
            if (years.get("year_from") is not None
                    and years.get("year_to") is not None
                    and years["year_from"] > years["year_to"]):
                problems.append("eligibility.year_from must be <= "
                                "eligibility.year_to")
            if "languages" in eligibility:
                languages = eligibility.get("languages")
                if not isinstance(languages, list):
                    problems.append("eligibility.languages must be an array")
                else:
                    for i, language in enumerate(languages):
                        if (not isinstance(language, str)
                                or not PROTOCOL_LANGUAGE_RE.match(language)):
                            problems.append(
                                "eligibility.languages[{0}] must be a "
                                "two-letter ISO 639-1 code".format(i))
    if "seeds" in protocol:
        seeds = protocol.get("seeds")
        if not isinstance(seeds, list):
            problems.append("seeds must be an array")
        else:
            seen_seeds = set()
            for i, seed in enumerate(seeds):
                if (not isinstance(seed, str)
                        or not PAPER_ID_RE.match(seed)):
                    problems.append("seeds[{0}] must match PAPER_ID_RE "
                                    "(W<digits> or LOCAL-<token>)".format(i))
                elif seed in seen_seeds:
                    problems.append("seeds[{0}] duplicates seed ".format(i)
                                    + repr(seed))
                else:
                    seen_seeds.add(seed)
    if "doe_cell_id" in protocol:
        doe_cell_id = protocol.get("doe_cell_id")
        if doe_cell_id is not None and (
                not isinstance(doe_cell_id, str)
                or not PROTOCOL_DOE_CELL_ID_RE.match(doe_cell_id)):
            problems.append("doe_cell_id must be null or an "
                            "alphanumeric-led id")
    if "created" in protocol:
        created = protocol.get("created")
        if (not isinstance(created, str)
                or not PROTOCOL_CREATED_RE.match(created)):
            problems.append("created must be an ISO 8601 UTC timestamp "
                            "(YYYY-MM-DDTHH:MM:SSZ)")
    return problems


INDEX_TEMPLATE = r"""> Generated by lit_fetch.py. Do not edit; the next capture or brief write regenerates this file.

# Literature corpus (`.lit/`)

This is the project's captured literature corpus: papers pulled from research
conversations, normalized from OpenAlex metadata. Read this file first each
session; it carries the counts and the query recipes.

| metric | count |
|---|---|
| papers (full records) | __PAPERS__ |
| edges | __EDGES__ |
| boundary nodes (edge endpoints without records) | __BOUNDARY__ |
| inbox pending | __INBOX__ |
| briefs | __BRIEFS__ |
| briefs pending | __BRIEFS_PENDING__ |
| briefs partial | __BRIEFS_PARTIAL__ |

last-synced: __GENERATED__

Records live in `papers/<W-id>.json`. The citation graph lives in
`graph/edges.jsonl`, one `{"source": ..., "target": ...}` per line, where
`source` cites `target`. Boundary nodes appear only as edge endpoints; promote
one by fetching its W-id (pass it to `--ids`).

Analysis briefs live in `briefs/<W-id>.json`, one file per captured paper. The briefs pending and briefs partial rows count the stored status field and are the drain queue. They refresh after a successful capture, merge, `--brief-write`, or `--brief-restub`.

Data architecture (fields, joins, lifecycle, rationale): `docs/data-architecture.md` in the jgs-lit-memory repo (https://github.com/jgsystemsconsulting/jgs-lit-memory/blob/main/docs/data-architecture.md).

## Facets (computed at index regeneration)

__FACETS__
Facets count records on disk at regeneration time. `(none)` rows mean the
record predates the `keywords` / `primary_topic` fields or lacks the value.

## Query recipes (Git Bash)

Grep for a title fragment across the corpus:

```bash
grep -ril "fragment" .lit/papers/
```

Extract boundary IDs (edge endpoints with no record yet):

```bash
python -c "import json,glob,pathlib;edges=[json.loads(l) for l in open('.lit/graph/edges.jsonl') if l.strip()];have={pathlib.Path(p).stem for p in glob.glob('.lit/papers/*.json')};print('\n'.join(sorted(({e['source'] for e in edges}|{e['target'] for e in edges})-have)))"
```

Count edges per paper:

```bash
python -c "import json,collections;c=collections.Counter();[c.update([json.loads(l)['source'] for l in open('.lit/graph/edges.jsonl') if l.strip()]) for _ in [0]];print(c.most_common())"
```

Find papers citing a given W-id (who cites W123):

```bash
python -c "import json;print('\n'.join(json.loads(l)['source'] for l in open('.lit/graph/edges.jsonl') if json.loads(l)['target']=='W123'))"
```

## Caveats

`referenced_works` is lossy relative to printed reference lists: OpenAlex
matches references by DOI, so the stored graph is biased toward DOI-matchable
citations. Treat the graph as biased, not authoritative.

License: OpenAlex metadata is CC0. Reconstructed abstracts are for local
corpus use; do not redistribute them.
"""


def _facet_rows(counts, limit=None):
    rows = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    if limit is not None:
        rows = rows[:limit]
    return "".join("| {0} | {1} |\n".format(name, n) for name, n in rows)


def _decade_label(year):
    if not isinstance(year, int) or isinstance(year, bool):
        return "(none)"
    return "{0}s".format(year // 10 * 10)


def facet_tables(papers):
    """Markdown facet tables over normalized records: primary topic,
    top-25 keywords, decade, source, seed flag. Missing values count under
    `(none)`; old records without keywords/primary_topic keys stay valid."""
    topics, keywords, decades, sources, seeds = {}, {}, {}, {}, {}
    for rec in papers or []:
        if not isinstance(rec, dict):
            continue
        topic = rec.get("primary_topic")
        tname = topic.get("display_name") if isinstance(topic, dict) else None
        tname = tname or "(none)"
        topics[tname] = topics.get(tname, 0) + 1
        for kw in rec.get("keywords") or []:
            if isinstance(kw, str) and kw:
                keywords[kw] = keywords.get(kw, 0) + 1
        if not any(isinstance(k, str) and k for k in (rec.get("keywords") or [])):
            keywords["(none)"] = keywords.get("(none)", 0) + 1
        d = _decade_label(rec.get("publication_year"))
        decades[d] = decades.get(d, 0) + 1
        src = rec.get("source") or "(none)"
        sources[src] = sources.get(src, 0) + 1
        key = "seed=true" if rec.get("seed") else "seed=false"
        seeds[key] = seeds.get(key, 0) + 1

    def table(title, rows):
        return "### {0}\n\n| value | papers |\n|---|---|\n{1}\n".format(title, rows)

    return (table("Primary topic", _facet_rows(topics))
            + table("Keywords (top 25)", _facet_rows(keywords, 25))
            + table("Decade", _facet_rows(decades))
            + table("Source", _facet_rows(sources))
            + table("Seed", _facet_rows(seeds)))


def render_index(papers, edges, boundary, inbox_pending,
                 briefs, briefs_pending, briefs_partial, generated_at,
                 facets=""):
    """Fill the generated .lit/SKILL.md template. Placeholder replacement, not
    str.format, so the recipe snippets can contain braces freely."""
    text = INDEX_TEMPLATE
    for key, value in [("PAPERS", papers), ("EDGES", edges),
                       ("BOUNDARY", boundary), ("INBOX", inbox_pending),
                       ("BRIEFS", briefs),
                       ("BRIEFS_PENDING", briefs_pending),
                       ("BRIEFS_PARTIAL", briefs_partial),
                       ("GENERATED", generated_at), ("FACETS", facets)]:
        text = text.replace("__" + key + "__", str(value))
    return text


# ---------------------------------------------------------------------------
# corpus write model (atomic everywhere)
# ---------------------------------------------------------------------------

def atomic_write(path, text):
    """Write text atomically: temp file in the same directory, then os.replace."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    if tmp.is_symlink():
        # A planted <name>.tmp symlink would aim write_text outside the
        # corpus; unlink so the write lands on a fresh regular file.
        tmp.unlink()
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def ensure_corpus(lit_dir):
    """Create the corpus directory tree on first use in a fresh --dir."""
    for sub in ("papers", "briefs", "graph", "findings"):
        confined_path(lit_dir, sub).mkdir(parents=True, exist_ok=True)


class Run:
    """Accumulates the end-of-run summary block."""

    def __init__(self):
        self.written = 0
        self.skipped = 0
        self.failed = 0
        self.failures = []

    def fail(self, identifier, reason):
        self.failed += 1
        self.failures.append((identifier, reason))

    def summary(self):
        lines = ["written={0} skipped={1} failed={2}".format(
            self.written, self.skipped, self.failed)]
        lines += ["failed: {0} ({1})".format(i, r) for i, r in self.failures]
        return "\n".join(lines)


def write_record(record, lit_dir):
    """Atomically write one normalized record. File name equals record id."""
    atomic_write(paper_path(lit_dir, record["id"], WID_RE),
                 json.dumps(record, indent=2, ensure_ascii=False) + "\n")


def write_one(payload, lit_dir, run, seed, source):
    """Normalize and write one record with post-fetch skip-if-exists.

    The canonical id is only knowable after the fetch, so the skip happens
    here. An existing canonical record is never rewritten: its seed and
    captured_at stay untouched, and the run counts it as skipped.
    Returns (record, wrote). The first successful paper write also creates
    the pending brief stub; a stub failure is surfaced as brief_stub_failed
    and counted as a run failure (never silent), while the paper write stands."""
    record = normalize_work(payload, seed=seed, source=source)
    path = paper_path(lit_dir, record["id"], WID_RE)
    if path.exists():
        run.skipped += 1
        return record, False
    write_record(record, lit_dir)
    run.written += 1
    try:
        ensure_brief_stub(lit_dir, record["id"])
    except Exception as exc:
        print("brief_stub_failed: {0}: {1}".format(
            record["id"], str(exc) or exc.__class__.__name__), file=sys.stderr)
        run.fail("brief-stub:" + record["id"],
                 str(exc) or exc.__class__.__name__)
    return record, True


def edges_of(records):
    """Citation edges from normalized records: source cites target, bare W-ids."""
    edges = []
    for r in records or []:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str):
            continue
        if not PAPER_ID_RE.match(r["id"]):
            continue
        for target in _clean_refs(r.get("referenced_works")):
            edges.append({"source": r["id"], "target": target})
    return edges


def load_edges(lit_dir):
    p = Path(lit_dir) / "graph" / "edges.jsonl"
    if not p.exists():
        return []
    try:
        text = p.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise RuntimeError("corrupt graph file edges.jsonl: {0}".format(exc)) from exc
    # OSError deliberately propagates unwrapped (spec graph-wrap-clean)
    try:
        edges = [json.loads(line) for line in text.splitlines() if line.strip()]
    except json.JSONDecodeError as exc:
        raise RuntimeError("corrupt graph file edges.jsonl: {0}".format(exc)) from exc
    if not all(_valid_edge(e) for e in edges):
        raise RuntimeError("corrupt graph file edges.jsonl: invalid edge line")
    return edges


def load_aliases(lit_dir):
    p = Path(lit_dir) / "graph" / "aliases.json"
    if not p.exists():
        return {}
    try:
        text = p.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise RuntimeError("corrupt graph file aliases.json: {0}".format(exc)) from exc
    # OSError deliberately propagates unwrapped (spec graph-wrap-clean)
    try:
        aliases = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError("corrupt graph file aliases.json: {0}".format(exc)) from exc
    if not isinstance(aliases, dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in aliases.items()):
        raise RuntimeError("corrupt graph file aliases.json: invalid alias mapping")
    return aliases


def save_aliases(lit_dir, aliases):
    atomic_write(confined_path(lit_dir, "graph", "aliases.json"),
                 json.dumps(aliases, indent=2, sort_keys=True) + "\n")


def remap_brief(lit_dir, old, new):
    """Move the brief sidecar when a paper id merges old -> new.

    Missing old brief: nothing to do. Missing new brief: write the old brief
    under the new id and delete the old file. Both present: the newer-mtime
    file's agent block wins, and non-empty human fields from the other file
    fill empty slots of the winner's human block (never drop non-empty human;
    an exact conflict keeps the newer). The old file is removed either way.
    paper_captured_at is refreshed from the paper record when it exists."""
    old_p, new_p = brief_path(lit_dir, old), brief_path(lit_dir, new)
    if old_p == new_p or not old_p.exists():
        return
    old_b = load_brief(lit_dir, old)
    new_b = load_brief(lit_dir, new)
    if new_b is None:
        winner = old_b
    else:
        winner, loser = ((old_b, new_b)
                         if old_p.stat().st_mtime >= new_p.stat().st_mtime
                         else (new_b, old_b))
        human = dict(winner.get("human") or empty_human_block())
        for key, value in (loser.get("human") or {}).items():
            if value in (None, "", []) or human.get(key) not in (None, "", []):
                continue
            human[key] = value
        winner = dict(winner)
        winner["human"] = human
    paper_p = paper_path(lit_dir, new, PAPER_ID_RE)
    if paper_p.exists():
        winner["paper_captured_at"] = paper_capture_stamp(
            json.loads(paper_p.read_text(encoding="utf-8")))
    winner["id"] = new
    atomic_write(new_p, json.dumps(winner, indent=2, ensure_ascii=False) + "\n")
    old_p.unlink()


def rewrite_related_briefs(lit_dir, old, new):
    """Repoint agent.related_in_corpus old -> new across all briefs.

    Per-brief best effort: a corrupt brief is skipped with a stderr note and
    the merge proceeds; the audit gate owns corrupt-file reporting."""
    for p in sorted((Path(lit_dir) / "briefs").glob("*.json")):
        stem = p.stem
        try:
            brief = json.loads(p.read_text(encoding="utf-8"))
            related = (brief.get("agent") or {}).get("related_in_corpus")
            if not isinstance(related, list):
                continue
            changed = False
            out = []
            for entry in related:
                rid = entry.get("id") if isinstance(entry, dict) else None
                if rid == old:
                    if new == stem or any(
                            (e or {}).get("id") == new
                            for e in related if e is not entry) or any(
                            (e or {}).get("id") == new for e in out):
                        changed = True
                        continue  # self-link or duplicate: drop
                    entry = dict(entry, id=new)
                    changed = True  # pure rewrite must also fire the write
                elif rid == stem:
                    changed = True
                    continue  # self-link inherited from the winner's block: drop
                out.append(entry)
            if changed:
                brief.setdefault("agent", {})["related_in_corpus"] = out
                atomic_write(brief_path(lit_dir, stem),
                             json.dumps(brief, indent=2, ensure_ascii=False) + "\n")
        except Exception:
            print("skipping unreadable or unwritable brief for related_in_corpus rewrite: {0}".format(stem),
                  file=sys.stderr)


def write_edges(lit_dir, new_edges):
    """Union new edges into edges.jsonl, healing as we go: existing and new
    endpoints are both remapped through the full alias table before the union,
    so stale endpoints collapse onto canonical ones. Full idempotent rewrite,
    atomic."""
    aliases = load_aliases(lit_dir)
    existing = remap_edges(load_edges(lit_dir), aliases)
    combined = union_edges(existing, remap_edges(new_edges, aliases))
    atomic_write(confined_path(lit_dir, "graph", "edges.jsonl"),
                 "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in combined))
    return len(combined)


def boundary_nodes(lit_dir):
    """Edge endpoints that have no papers/<id>.json. No placeholder records
    are ever created for them (spec)."""
    papers_dir = Path(lit_dir) / "papers"
    have = {p.stem for p in papers_dir.glob("*.json")} if papers_dir.is_dir() else set()
    endpoints = set()
    for e in load_edges(lit_dir):
        if not _valid_edge(e):
            continue
        endpoints.add(bare_wid(e["source"]))
        endpoints.add(bare_wid(e["target"]))
    return endpoints - have


def count_inbox(lit_dir):
    p = Path(lit_dir) / "inbox.jsonl"
    if not p.exists():
        return 0
    return sum(1 for line in p.read_text(encoding="utf-8").splitlines() if line.strip())


def brief_inventory(lit_dir):
    """Sorted briefs/*.json entries as (canonical_id, path, brief_or_None).

    canonical_id resolves the file stem through the alias table; every file
    appears once, debris included."""
    aliases = load_aliases(lit_dir)
    d = Path(lit_dir) / "briefs"
    if not d.is_dir():
        return []
    entries = []
    for p in sorted(d.glob("*.json")):
        entries.append((resolve_alias(p.stem, aliases), p, _read_brief_json(p)))
    return entries


def canonical_entries(inventory):
    """Inventory deduped by canonical id; first entry in sorted order wins."""
    seen = set()
    out = []
    for cid, path, brief in inventory:
        if cid in seen:
            continue
        seen.add(cid)
        out.append((cid, path, brief))
    return out


def count_briefs(lit_dir):
    """Alias-resolved, canonical-deduped brief counts: (total, pending, partial).

    Missing briefs/ is (0, 0, 0) and does not create the directory. Flat
    *.json glob. Unreadable, non-dict, and any other status stay in total
    only."""
    total = pending = partial = 0
    for _cid, _p, brief in canonical_entries(brief_inventory(lit_dir)):
        total += 1
        status = brief.get("status") if brief else None
        if status == "pending":
            pending += 1
        elif status == "partial":
            partial += 1
    return (total, pending, partial)


def regenerate_index(lit_dir):
    """Regenerate .lit/SKILL.md after any successful write operation."""
    ensure_corpus(lit_dir)
    papers = len(list((Path(lit_dir) / "papers").glob("*.json")))
    briefs, briefs_pending, briefs_partial = count_briefs(lit_dir)
    records = []
    for p in sorted((Path(lit_dir) / "papers").glob("*.json")):
        rec = _read_paper_json(p)
        if rec is not None:
            records.append(rec)
    text = render_index(papers, len(load_edges(lit_dir)),
                        len(boundary_nodes(lit_dir)), count_inbox(lit_dir),
                        briefs, briefs_pending, briefs_partial,
                        now_iso(), facets=facet_tables(records))
    atomic_write(confined_path(lit_dir, "SKILL.md"), text)


# ---------------------------------------------------------------------------
# brief sidecar IO (.lit/briefs/<W-id>.json)
# ---------------------------------------------------------------------------

def briefs_dir(lit_dir):
    return Path(lit_dir) / "briefs"


def brief_path(lit_dir, wid):
    return confined_path(lit_dir, "briefs", checked_id(wid, PAPER_ID_RE) + ".json")


def load_brief(lit_dir, wid):
    """The stored brief, or None when absent. Raises on corrupt JSON so
    callers fail loudly instead of silently dropping a brief."""
    p = brief_path(lit_dir, wid)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def ensure_brief_stub(lit_dir, wid):
    """Create the pending stub when the brief file is missing; leave any
    existing brief untouched. wid must already be the canonical id.
    paper_captured_at is copied from the paper's capture stamp when the paper
    record exists and carries one. Returns True when a stub was created."""
    p = brief_path(lit_dir, wid)
    if p.exists():
        return False
    paper_p = paper_path(lit_dir, wid, PAPER_ID_RE)
    captured = None
    if paper_p.exists():
        captured = paper_capture_stamp(
            json.loads(paper_p.read_text(encoding="utf-8")))
    atomic_write(p, json.dumps(new_brief(wid, captured),
                               indent=2, ensure_ascii=False) + "\n")
    return True


# ---------------------------------------------------------------------------
# OpenAlex network layer (the only code that touches the network)
# ---------------------------------------------------------------------------

BASE_URL = "https://api.openalex.org"
TIMEOUT = 30
MAX_ATTEMPTS = 5
BACKOFF_SCHEDULE = (1, 2, 4, 8, 16)
UA = "lit_fetch/1.0 (jgs-lit-memory)"
SELECT_FIELDS = ("id,doi,display_name,publication_date,publication_year,"
                 "authorships,referenced_works,cited_by_count,topics,"
                 "keywords,primary_topic,"
                 "open_access,primary_location,abstract_inverted_index")


class BudgetExhausted(Exception):
    """X-RateLimit-Remaining read 0: abort the run, keep completed writes."""


class BackoffExhausted(Exception):
    """A call kept failing through the full backoff schedule. The message is
    "backoff exhausted after N attempts: <url>" with every api_key query
    value replaced by REDACTED, so str(exc), repr(exc), and exc.args are
    safe to store in the corpus or print."""

    def __init__(self, url):
        safe = re.sub(r"([?&]api_key=)[^&#]*", r"\g<1>REDACTED", url)
        super().__init__("backoff exhausted after {0} attempts: {1}".format(
            MAX_ATTEMPTS, safe))


def _retry_delay(headers, attempt_index):
    """Retry-After (seconds) when the response carries one, else the schedule."""
    if headers is not None:
        try:
            ra = headers.get("Retry-After")
        except AttributeError:
            ra = None
        if ra:
            try:
                return float(ra)
            except ValueError:
                pass
    return BACKOFF_SCHEDULE[min(attempt_index, len(BACKOFF_SCHEDULE) - 1)]


ALLOWED_HOSTS = (
    "api.openalex.org",
    "api.crossref.org",
    "www.ebi.ac.uk",
    "export.arxiv.org",
    "api.semanticscholar.org",
)


def _assert_host(url, expected_host=None):
    safe = re.sub(r"([?&]api_key=)[^&#]*", r"\g<1>REDACTED", url)
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    try:
        port = parsed.port
    except ValueError:
        raise urllib.error.URLError("rejected URL: " + safe)
    if (parsed.scheme != "https" or host not in ALLOWED_HOSTS
            or port not in (None, 443)
            or parsed.username or parsed.password
            or (expected_host is not None and host != expected_host)):
        raise urllib.error.URLError("rejected URL: " + safe)


class PinnedRedirectHandler(urllib.request.HTTPRedirectHandler):
    # ponytail: max_redirections/max_repeats keep urllib defaults; bump only if a host legitimately chains redirects.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        expected = (urllib.parse.urlparse(req.full_url).hostname or "").lower()
        joined = urllib.parse.urljoin(req.full_url, newurl)
        _assert_host(joined, expected)
        return super().redirect_request(req, fp, code, msg, headers, joined)


_OPENER = urllib.request.build_opener(PinnedRedirectHandler())


def _urlopen(req, timeout):
    return _OPENER.open(req, timeout=timeout)


def http_get(url, timeout=TIMEOUT, headers=None):
    """GET a URL. Returns (status, headers, body_text).

    Retries 429 and 5xx on the backoff schedule; Retry-After overrides.
    Always returns the tuple once a 200 body is in hand, including when
    x-ratelimit-remaining is 0: budget-abort is the caller's job (verb loops
    stop before the next call). The returned body is the canonical work when
    the final URL stayed on the request's own allowlisted host; an off-host
    hop or final URL is rejected. Extra headers merge over the default
    User-Agent and never appear in exception text.
    """
    expected_host = (urllib.parse.urlparse(url).hostname or "").lower()
    _assert_host(url, expected_host)
    merged = {"User-Agent": UA}
    merged.update(headers or {})
    for value in merged.values():
        if not str(value).isprintable():
            raise urllib.error.URLError("rejected header value")
    for attempt in range(MAX_ATTEMPTS):
        req = urllib.request.Request(url, headers=merged)
        try:
            with _urlopen(req, timeout) as resp:
                _assert_host(resp.geturl(), expected_host)
                body = resp.read().decode("utf-8")
                headers = {k.lower(): v for k, v in resp.headers.items()}
                return resp.status, headers, body
        except urllib.error.HTTPError as e:
            if not (e.code == 429 or 500 <= e.code < 600):
                raise
            headers = e.headers
        # failed attempt: sleep the schedule (Retry-After overrides), then retry
        time.sleep(_retry_delay(headers, attempt))
    raise BackoffExhausted(url)


def with_params(path, params, api_key):
    """Build an API URL. api_key appended when present; no mailto, ever."""
    if api_key:
        params = dict(params, api_key=api_key)
    return BASE_URL + path + "?" + urllib.parse.urlencode(params)


def work_url(identifier, api_key):
    """Singleton work URL: /works/doi:<doi> or /works/<W-id> (free)."""
    return with_params("/works/" + urllib.parse.quote(identifier, safe=":/"),
                       {"select": SELECT_FIELDS}, api_key)


def ids_filter_url(wids, api_key):
    """Batch list URL: pipe-OR filter, per-page=100 (budgeted)."""
    return with_params("/works",
                       {"filter": "ids.openalex:" + "|".join(wids),
                        "per-page": str(PAGE_SIZE),
                        "select": SELECT_FIELDS}, api_key)


def cites_filter_url(wid, api_key, cursor=None):
    """Citing-works list URL: cites filter, per-page=100, cursor paging.
    First page passes cursor=None (no cursor param); later pages pass
    meta.next_cursor token back."""
    params = {"filter": "cites:" + wid, "per-page": str(PAGE_SIZE),
              "select": SELECT_FIELDS}
    if cursor is not None:
        params["cursor"] = cursor
    return with_params("/works", params, api_key)


def search_url(title, api_key):
    """Verified title search URL (budgeted)."""
    return with_params("/works", {"search": title, "per-page": "5",
                                  "select": SELECT_FIELDS}, api_key)


def openalex_search_url(query, filters, api_key, per_page, cursor,
                        select=None):
    """--search OpenAlex URL. search_url beside this stays title verification."""
    params = {"search": query, "per-page": str(per_page),
              "cursor": cursor,
              "select": select or ("id,doi,display_name,publication_year,"
                                   "authorships,language,open_access,"
                                   "primary_location,primary_topic,"
                                   "abstract_inverted_index")}
    if filters:
        params["filter"] = ",".join(filters)
    return with_params("/works", params, api_key)


# ---------------------------------------------------------------------------
# F2 candidate shape helpers (closed record; shared by every adapter)
# ---------------------------------------------------------------------------

CANDIDATE_FIELDS = ("source", "native_id", "ids", "title", "authors", "year",
                    "language", "abstract", "primary_topic", "oa", "licences",
                    "full_text_urls", "source_url", "found_by")
CANDIDATE_ID_FIELDS = ("doi", "openalex", "arxiv", "pmid", "pmcid", "s2")
_TAG_RE = re.compile(r"<[^>]+>")


def strip_tags(text):
    """Tag-strip helper: '<[^>]+>' removal, unescape, whitespace collapse."""
    if not isinstance(text, str):
        return None
    cleaned = " ".join(html.unescape(_TAG_RE.sub("", text)).split())
    return cleaned or None


def _collapse(value):
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    return cleaned or None


def _candidate_year(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, float):
        # Integer-valued floats coerce; fractional floats must not truncate.
        return int(value) if value.is_integer() else None
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _closed_licences(values):
    """Licence entries rebuilt to closed shape; malformed entries drop."""
    closed = []
    for entry in values:
        if not isinstance(entry, dict):
            continue
        licence = entry.get("licence")
        if not (isinstance(licence, str) and licence):
            continue
        applies_to = entry.get("applies_to")
        delay_days = entry.get("delay_days")
        if isinstance(delay_days, bool):
            delay_days = None
        elif isinstance(delay_days, float) and not delay_days.is_integer():
            delay_days = None
        elif delay_days is not None:
            try:
                delay_days = int(delay_days)
            except (TypeError, ValueError, OverflowError):
                delay_days = None
        closed.append({
            "licence": licence,
            "applies_to": applies_to if isinstance(applies_to, str) and applies_to else None,
            "delay_days": delay_days,
        })
    return closed


def _closed_full_text_urls(values):
    """Full-text URL entries rebuilt to closed shape; malformed entries drop."""
    closed = []
    for entry in values:
        if not isinstance(entry, dict):
            continue
        url = entry.get("url")
        if not (isinstance(url, str) and url):
            continue
        kind = entry.get("kind")
        open_value = entry.get("open")
        closed.append({
            "url": url,
            "kind": kind if isinstance(kind, str) and kind in (
                "pdf", "html", "landing", "unknown") else "unknown",
            "open": open_value if isinstance(open_value, bool) else None,
        })
    return closed


def _closed_topic(value):
    """primary_topic forced None unless it is _primary_topic-shaped output."""
    if not isinstance(value, dict) or set(value) != {"id", "display_name"}:
        return None
    topic_id = value.get("id")
    display_name = value.get("display_name")
    if topic_id is not None and not (isinstance(topic_id, str) and topic_id):
        return None
    if display_name is not None and not (isinstance(display_name, str) and display_name):
        return None
    if topic_id is None and display_name is None:
        return None
    return {"id": topic_id, "display_name": display_name}


def make_candidate(source, native_id, query, rank, ids=None, title=None,
                   authors=None, year=None, language=None, abstract=None,
                   primary_topic=None, oa=None, licences=None,
                   full_text_urls=None, source_url=None):
    """Closed candidate assembly: every key always present."""
    given_ids = ids if isinstance(ids, dict) else {}
    closed_ids = {
        field: (given_ids.get(field) if isinstance(given_ids.get(field), str)
                and given_ids.get(field) else None)
        for field in CANDIDATE_ID_FIELDS}
    given_oa = oa if isinstance(oa, dict) else {}
    is_oa = given_oa.get("is_oa")
    return {
        "source": source,
        "native_id": native_id,
        "ids": closed_ids,
        "title": _collapse(title),
        "authors": [name for name in _list_or_empty(authors)
                    if isinstance(name, str) and name],
        "year": _candidate_year(year),
        "language": language if isinstance(language, str) and language else None,
        "abstract": strip_tags(abstract) if isinstance(abstract, str) else None,
        "primary_topic": _closed_topic(primary_topic),
        "oa": {
            "is_oa": is_oa if isinstance(is_oa, bool) else None,
            "oa_url": (given_oa.get("oa_url")
                       if isinstance(given_oa.get("oa_url"), str)
                       and given_oa.get("oa_url") else None),
        },
        "licences": _closed_licences(_list_or_empty(licences)),
        "full_text_urls": _closed_full_text_urls(_list_or_empty(full_text_urls)),
        "source_url": source_url,
        "found_by": {"source": source, "query": query, "rank": rank},
    }


def normalize_candidates(payloads, normalize_one, query, rank_offset=0):
    """Map hit payloads, drop malformed, return (candidates, dropped)."""
    candidates, dropped = [], 0
    for raw_idx, payload in enumerate(_list_or_empty(payloads)):
        candidate = normalize_one(payload, query, rank_offset + raw_idx + 1)
        if candidate is None:
            dropped += 1
        else:
            candidates.append(candidate)
    return candidates, dropped


def normalize_openalex_candidate(payload, query, rank):
    """One OpenAlex --search hit -> closed candidate, or None (dropped)."""
    if not isinstance(payload, dict):
        return None
    native_id = bare_wid(payload.get("id"))
    if native_id is None or not WID_RE.match(native_id):
        return None
    oa = payload.get("open_access") if isinstance(
        payload.get("open_access"), dict) else {}
    oa_url = oa.get("oa_url") if isinstance(oa.get("oa_url"), str) and oa.get(
        "oa_url") else None
    licences = []
    location = payload.get("primary_location")
    if isinstance(location, dict) and location.get("license"):
        licences.append({"licence": location.get("license"),
                         "applies_to": location.get("version"),
                         "delay_days": None})
    full_text_urls = []
    if oa_url:
        kind = "pdf" if oa_url.lower().endswith(".pdf") else "landing"
        full_text_urls.append({"url": oa_url, "kind": kind, "open": True})
    return make_candidate(
        "openalex", native_id, query, rank,
        ids={"doi": bare_doi(payload.get("doi")), "openalex": native_id,
             "arxiv": None, "pmid": None, "pmcid": None, "s2": None},
        title=payload.get("display_name"),
        authors=[name for name in (
            author_display_name(item)
            for item in _list_or_empty(payload.get("authorships")))
            if name],
        year=payload.get("publication_year"),
        language=payload.get("language"),
        abstract=reconstruct_abstract(payload.get("abstract_inverted_index")),
        primary_topic=_primary_topic(payload.get("primary_topic")),
        oa={"is_oa": oa.get("is_oa"), "oa_url": oa_url},
        licences=licences, full_text_urls=full_text_urls,
        source_url=OA_PREFIX + native_id)


# Sentinel for "argument not supplied": lets verb_search pass resolved
# Crossref headers (including None) without triggering the per-call note.
_HEADERS_DEFAULT = object()


def openalex_count(query, filters, api_key, warn=True):
    """Count call (per-page=1, select=id); returns meta.count or None.

    warn=False suppresses the keyless warning (verb_search warns once).
    """
    if warn:
        warn_keyless("search", api_key)
    url = openalex_search_url(query, filters, api_key, 1, "*", select="id")
    status, headers, body = http_get(url)
    if headers.get("x-ratelimit-remaining") == "0":
        raise BudgetExhausted("x-ratelimit-remaining 0 after search count")
    envelope = json.loads(body)
    if not isinstance(envelope, dict):
        return None
    meta = envelope.get("meta")
    if not isinstance(meta, dict):
        return None
    return meta.get("count")


def openalex_search(query, filters, api_key, limit, warn=True):
    """Fetch OpenAlex --search pages; returns (candidates, dropped, count).

    Stops at limit, empty page, or null next_cursor; BudgetExhausted on
    remaining 0 checked after each page. warn=False suppresses the keyless
    warning (verb_search warns once per run).
    """
    if warn:
        warn_keyless("search", api_key)
    per_page = min(limit, 200)
    candidates, dropped, cursor, count = [], 0, "*", None
    rank_offset = 0
    while len(candidates) < limit:
        url = openalex_search_url(query, filters, api_key, per_page, cursor)
        status, headers, body = http_get(url)
        if headers.get("x-ratelimit-remaining") == "0":
            raise BudgetExhausted("x-ratelimit-remaining 0 after search page")
        envelope = json.loads(body)
        if not isinstance(envelope, dict):
            break
        meta = envelope.get("meta")
        if not isinstance(meta, dict):
            meta = {}
        if count is None:
            count = meta.get("count")
        page = envelope.get("results")
        if not isinstance(page, list):
            break
        if not page:
            break
        room = limit - len(candidates)
        page_payloads = page[:room]
        page_candidates, page_dropped = normalize_candidates(
            page_payloads, normalize_openalex_candidate, query,
            rank_offset=rank_offset)
        candidates.extend(page_candidates)
        dropped += page_dropped
        rank_offset += len(page)
        cursor = meta.get("next_cursor")
        if not cursor or len(candidates) >= limit:
            break
    return candidates, dropped, count


# ---------------------------------------------------------------------------
# F2 Crossref and Europe PMC adapters (--search)
# ---------------------------------------------------------------------------

def _phrase_list(phrases):
    """Include phrases as a clean list: embedded double quotes stripped,
    blank and non-string entries dropped."""
    if isinstance(phrases, str):
        phrases = [phrases]
    cleaned = []
    for phrase in _list_or_empty(phrases):
        if isinstance(phrase, str):
            text = phrase.replace('"', "").strip()
            if text:
                cleaned.append(text)
    return cleaned


def crossref_search_url(phrases, year_from, year_to, rows, cursor):
    """Crossref --search URL. cursor None omits the cursor param (count call)."""
    params = {"query.bibliographic": " ".join(_phrase_list(phrases)),
              "rows": str(rows),
              "select": ("DOI,title,author,published,license,URL,abstract,"
                         "link,type")}
    filters = []
    if year_from:
        filters.append("from-pub-date:{0}-01-01".format(year_from))
    if year_to:
        filters.append("until-pub-date:{0}-12-31".format(year_to))
    if filters:
        params["filter"] = ",".join(filters)
    if cursor is not None:
        params["cursor"] = cursor
    return "https://api.crossref.org/works?" + urllib.parse.urlencode(params)


def crossref_notes(languages, boundary):
    """Spec Crossref notes for the count line and search file (Task 5)."""
    notes = ["relevance-ranked bag-of-words; count includes any-term matches"]
    if languages:
        notes.append("language filter not applied")
    if boundary:
        notes.append("scheme boundary not applied")
    return notes


def crossref_user_agent():
    """Crossref User-Agent: polite-pool form when CROSSREF_MAILTO is set,
    else the default UA. The address appears in the UA only, never a URL."""
    mailto = os.environ.get("CROSSREF_MAILTO")
    if mailto:
        return "lit_fetch/1.0 (jgs-lit-memory; mailto:{0})".format(mailto)
    return UA


def _crossref_headers():
    """Polite-pool headers when CROSSREF_MAILTO set; one stderr note line
    and the default UA otherwise."""
    if os.environ.get("CROSSREF_MAILTO"):
        return {"User-Agent": crossref_user_agent()}
    print("note: crossref without CROSSREF_MAILTO; using public pool",
          file=sys.stderr)
    return None


def normalize_crossref_candidate(payload, query, rank):
    """One Crossref --search hit -> closed candidate, or None (dropped)."""
    if not isinstance(payload, dict):
        return None
    native_id = bare_doi(payload.get("DOI"))
    if native_id is None:
        return None
    titles = payload.get("title")
    if isinstance(titles, (list, tuple)):
        title = titles[0] if titles else None
    else:
        title = titles
    authors = []
    for entry in _list_or_empty(payload.get("author")):
        if not isinstance(entry, dict):
            continue
        family = entry.get("family")
        if isinstance(family, str) and family.strip():
            given = entry.get("given")
            parts = [given, family] if isinstance(given, str) and given.strip() else [family]
            name = " ".join(" ".join(parts).split())
        else:
            raw_name = entry.get("name")
            name = " ".join(raw_name.split()) if isinstance(raw_name, str) else ""
        if name:
            authors.append(name)
    year = None
    published = payload.get("published")
    if isinstance(published, dict):
        parts = published.get("date-parts")
        if isinstance(parts, (list, tuple)) and parts:
            first = parts[0]
            if isinstance(first, (list, tuple)) and first:
                year = first[0]
    licences = []
    is_oa = None
    for entry in _list_or_empty(payload.get("license")):
        if not isinstance(entry, dict):
            continue
        licences.append({"licence": entry.get("URL"),
                         "applies_to": entry.get("content-version"),
                         "delay_days": entry.get("delay-in-days")})
        url = entry.get("URL")
        if isinstance(url, str) and "creativecommons.org" in url:
            is_oa = True
    full_text_urls = []
    for entry in _list_or_empty(payload.get("link")):
        if not isinstance(entry, dict):
            continue
        content_type = entry.get("content-type")
        kind = ("pdf" if isinstance(content_type, str)
                and content_type.lower() == "application/pdf" else "unknown")
        full_text_urls.append({"url": entry.get("URL"), "kind": kind,
                               "open": None})
    return make_candidate(
        "crossref", native_id, query, rank,
        ids={"doi": native_id, "openalex": None, "arxiv": None,
             "pmid": None, "pmcid": None, "s2": None},
        title=title, authors=authors, year=year, language=None,
        abstract=payload.get("abstract"),
        oa={"is_oa": is_oa, "oa_url": None},
        licences=licences, full_text_urls=full_text_urls,
        source_url=payload.get("URL"))


def crossref_search(phrases, year_from, year_to, limit,
                    headers=_HEADERS_DEFAULT):
    """Fetch Crossref --search pages; returns (candidates, dropped, count).

    Stops at limit or a short page (fewer items than rows); count is the
    first page message.total-results. headers=_HEADERS_DEFAULT resolves via
    _crossref_headers() (prints absent-mailto note); pass resolved headers
    (incl None) to suppress the note.
    """
    rows = min(limit, 1000)
    if headers is _HEADERS_DEFAULT:
        headers = _crossref_headers()
    query = " ".join(_phrase_list(phrases))
    candidates, dropped, cursor, count = [], 0, "*", None
    rank_offset = 0
    while len(candidates) < limit:
        url = crossref_search_url(phrases, year_from, year_to, rows, cursor)
        status, resp_headers, body = http_get(url, headers=headers)
        envelope = json.loads(body)
        if not isinstance(envelope, dict):
            break
        message = envelope.get("message")
        if not isinstance(message, dict):
            message = {}
        if count is None:
            count = message.get("total-results")
        page = message.get("items")
        if not isinstance(page, list):
            break
        if not page:
            break
        room = limit - len(candidates)
        page_candidates, page_dropped = normalize_candidates(
            page[:room], normalize_crossref_candidate, query,
            rank_offset=rank_offset)
        candidates.extend(page_candidates)
        dropped += page_dropped
        rank_offset += len(page)
        next_cursor = message.get("next-cursor")
        if len(page) < rows or not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor
    return candidates, dropped, count


def crossref_count(phrases, year_from, year_to, headers=_HEADERS_DEFAULT):
    """Crossref count call (rows=0, no cursor); returns total-results.

    headers=_HEADERS_DEFAULT resolves via _crossref_headers(); pass resolved
    headers (incl None) to suppress the absent-mailto note.
    """
    url = crossref_search_url(phrases, year_from, year_to, 0, None)
    if headers is _HEADERS_DEFAULT:
        headers = _crossref_headers()
    status, _resp_headers, body = http_get(url, headers=headers)
    envelope = json.loads(body)
    if not isinstance(envelope, dict):
        return None
    message = envelope.get("message")
    if not isinstance(message, dict):
        return None
    return message.get("total-results")


def _europepmc_query(phrases, year_from, year_to):
    """Translated Europe PMC query: quoted phrases OR-joined, PUB_YEAR
    clause only when a year bound is set."""
    query = "(" + " OR ".join(
        '"{0}"'.format(phrase) for phrase in _phrase_list(phrases)) + ")"
    if year_from or year_to:
        query += " AND PUB_YEAR:[{0} TO {1}]".format(year_from or "*",
                                                     year_to or "*")
    return query


def europepmc_search_url(phrases, year_from, year_to, page_size, cursor_mark,
                         result_type="core"):
    """Europe PMC --search URL. cursor_mark None omits it (count call)."""
    params = {"query": _europepmc_query(phrases, year_from, year_to),
              "format": "json", "resultType": result_type,
              "pageSize": str(page_size)}
    if cursor_mark is not None:
        params["cursorMark"] = cursor_mark
    return ("https://www.ebi.ac.uk/europepmc/webservices/rest/search?"
            + urllib.parse.urlencode(params))


def europepmc_notes(languages, boundary):
    """Spec Europe PMC notes for the count line and search file (Task 5)."""
    notes = []
    if languages:
        notes.append("language filter not applied")
    if boundary:
        notes.append("scheme boundary not applied")
    return notes


def _candidate_id_text(value):
    """Id value as text: strings pass, ints stringify, the rest is None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    return value if isinstance(value, str) and value else None


def _europepmc_authors(payload):
    """fullName over authorList.author, else authorString split on ', '
    with the trailing full stop removed."""
    author_list = payload.get("authorList")
    authors = []
    if isinstance(author_list, dict):
        for entry in _list_or_empty(author_list.get("author")):
            if isinstance(entry, dict):
                name = entry.get("fullName")
                if isinstance(name, str) and name.strip():
                    authors.append(" ".join(name.split()))
    if authors:
        return authors
    author_string = payload.get("authorString")
    if not isinstance(author_string, str):
        return []
    text = author_string.strip()
    if text.endswith("."):
        text = text[:-1].strip()
    return [" ".join(part.split()) for part in text.split(", ") if part.strip()]


def normalize_europepmc_candidate(payload, query, rank):
    """One Europe PMC --search hit -> closed candidate, or None (dropped)."""
    if not isinstance(payload, dict):
        return None
    source_value = payload.get("source")
    id_value = _candidate_id_text(payload.get("id"))
    if not (isinstance(source_value, str) and source_value.strip()
            and id_value is not None and id_value.strip()):
        return None
    source_value = source_value.strip()
    id_value = id_value.strip()
    native_id = "{0}:{1}".format(source_value, id_value)
    raw_oa = payload.get("isOpenAccess")
    is_oa = True if raw_oa == "Y" else False if raw_oa == "N" else None
    full_text_list = payload.get("fullTextUrlList")
    ft_entries = []
    if isinstance(full_text_list, dict):
        ft_entries = [entry for entry in _list_or_empty(
            full_text_list.get("fullTextUrl")) if isinstance(entry, dict)]
    oa_url = None
    full_text_urls = []
    for entry in ft_entries:
        url = entry.get("url")
        availability = entry.get("availabilityCode")
        if (oa_url is None and availability == "OA"
                and isinstance(url, str) and url):
            oa_url = url
        style = entry.get("documentStyle")
        style = style.lower() if isinstance(style, str) else ""
        kind = {"pdf": "pdf", "html": "html", "doi": "landing"}.get(
            style, "unknown")
        open_value = (True if availability == "OA"
                      else False if availability == "S" else None)
        full_text_urls.append({"url": url, "kind": kind, "open": open_value})
    licence = payload.get("license")
    licences = []
    if isinstance(licence, str) and licence:
        licences.append({"licence": licence, "applies_to": None,
                         "delay_days": None})
    return make_candidate(
        "europepmc", native_id, query, rank,
        ids={"doi": bare_doi(payload.get("doi")), "openalex": None,
             "arxiv": None, "pmid": _candidate_id_text(payload.get("pmid")),
             "pmcid": _candidate_id_text(payload.get("pmcid")), "s2": None},
        title=payload.get("title"), authors=_europepmc_authors(payload),
        year=payload.get("pubYear"), language=payload.get("language"),
        abstract=payload.get("abstractText"),
        oa={"is_oa": is_oa, "oa_url": oa_url},
        licences=licences, full_text_urls=full_text_urls,
        source_url="https://europepmc.org/article/{0}/{1}".format(
            source_value, id_value))


def europepmc_search(phrases, year_from, year_to, limit):
    """Fetch Europe PMC --search pages; returns (candidates, dropped, count).

    Stops at limit, an empty result list, or a repeated nextCursorMark;
    count is the first page hitCount.
    """
    page_size = min(limit, 1000)
    query = _europepmc_query(phrases, year_from, year_to)
    candidates, dropped, cursor_mark, count = [], 0, "*", None
    rank_offset = 0
    while len(candidates) < limit:
        url = europepmc_search_url(phrases, year_from, year_to, page_size,
                                   cursor_mark)
        status, headers, body = http_get(url)
        envelope = json.loads(body)
        if not isinstance(envelope, dict):
            break
        if count is None:
            count = envelope.get("hitCount")
        result_list = envelope.get("resultList")
        if not isinstance(result_list, dict):
            result_list = {}
        page = result_list.get("result")
        if not isinstance(page, list):
            break
        if not page:
            break
        room = limit - len(candidates)
        page_candidates, page_dropped = normalize_candidates(
            page[:room], normalize_europepmc_candidate, query,
            rank_offset=rank_offset)
        candidates.extend(page_candidates)
        dropped += page_dropped
        rank_offset += len(page)
        next_mark = envelope.get("nextCursorMark")
        if not next_mark or next_mark == cursor_mark:
            break
        cursor_mark = next_mark
    return candidates, dropped, count


def europepmc_count(phrases, year_from, year_to):
    """Europe PMC count call (resultType=idlist, pageSize=1); returns hitCount."""
    url = europepmc_search_url(phrases, year_from, year_to, 1, None,
                               result_type="idlist")
    status, headers, body = http_get(url)
    envelope = json.loads(body)
    if not isinstance(envelope, dict):
        return None
    return envelope.get("hitCount")


def _arxiv_query(phrases, year_from, year_to):
    """arXiv search_query: `(all:"p1" OR all:"p2")` plus a submittedDate
    clause when either year bound is set (missing side 1991/9999)."""
    parts = _phrase_list(phrases)
    query = "(" + " OR ".join('all:"{0}"'.format(phrase) for phrase in parts) + ")"
    if year_from is not None or year_to is not None:
        start_year = year_from if year_from is not None else 1991
        end_year = year_to if year_to is not None else 9999
        query += " AND submittedDate:[{0}01010000 TO {1}12312359]".format(
            start_year, end_year)
    return query


def arxiv_search_url(phrases, year_from, year_to, start, max_results):
    """export.arxiv.org/api/query search URL. `max_results=1` is the
    count-call form; `max_results=0` is a trap and never used here."""
    params = {"search_query": _arxiv_query(phrases, year_from, year_to),
              "start": start, "max_results": max_results}
    return ("https://export.arxiv.org/api/query?"
            + urllib.parse.urlencode(params))


def arxiv_notes(languages, boundary):
    """Spec notes: always the submission-date caveat; language/scheme
    notes when those filters are set (arXiv applies neither)."""
    notes = ["submittedDate submission date, not publication year"]
    if languages:
        notes.append("language filter not applied")
    if boundary:
        notes.append("scheme boundary not applied")
    return notes


_sleep = time.sleep


def _xml_local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _xml_children(elem, name):
    return [child for child in list(elem) if _xml_local(child.tag) == name]


def _xml_child_text(elem, name):
    for child in _xml_children(elem, name):
        text = "".join(child.itertext()).strip()
        if text:
            return text
    return None


def _arxiv_native_id(raw_id):
    """Entry id -> bare arXiv id: strip the abs/ prefix and version
    suffix (`2401.00001v3` -> `2401.00001`)."""
    if not isinstance(raw_id, str):
        return None
    text = raw_id.strip()
    for prefix in ("http://arxiv.org/abs/", "https://arxiv.org/abs/"):
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    text = re.sub(r"v\d+$", "", text.strip())
    return text or None


def _parse_arxiv_feed(body):
    """Parse an arXiv Atom feed. Refuses DOCTYPE/ENTITY bodies before
    parse (ValueError); only entry elements are read, never the
    feed-level id. Truncated/malformed XML raises ElementTree's
    ParseError for the Task 5 per-source catch."""
    text = body if isinstance(body, str) else ""
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("arxiv feed refused: DOCTYPE/ENTITY in body")
    root = xml.etree.ElementTree.fromstring(text.encode("utf-8"))
    entries = _xml_children(root, "entry")
    total = None
    for child in list(root):
        if _xml_local(child.tag) == "totalResults":
            total = _candidate_year("".join(child.itertext()).strip())
            break
    return entries, total


def normalize_arxiv_candidate(entry, query, rank):
    """One Atom <entry> element -> closed candidate, or None on a
    malformed hit (no bare id). Never reads the feed-level id."""
    native_id = _arxiv_native_id(_xml_child_text(entry, "id"))
    if native_id is None:
        return None
    doi = None
    pdf_url = None
    landing_url = None
    for child in list(entry):
        if _xml_local(child.tag) != "link":
            continue
        href = (child.get("href") or "").strip()
        if child.get("title") == "pdf" and href:
            pdf_url = href
        elif child.get("rel") == "alternate" and href:
            landing_url = href
    for child in list(entry):
        if _xml_local(child.tag) == "doi":
            doi = bare_doi("".join(child.itertext()).strip())
            break
    authors = []
    for author in _xml_children(entry, "author"):
        name = _xml_child_text(author, "name")
        if name:
            authors.append(name)
    published = _xml_child_text(entry, "published") or ""
    year = _candidate_year(published[:4]) if len(published) >= 4 else None
    full_text_urls = []
    if pdf_url:
        full_text_urls.append({"url": pdf_url, "kind": "pdf", "open": True})
    if landing_url:
        full_text_urls.append({"url": landing_url, "kind": "landing",
                               "open": True})
    return make_candidate(
        "arxiv", native_id, query, rank,
        ids={"doi": doi, "openalex": None, "arxiv": native_id,
             "pmid": None, "pmcid": None, "s2": None},
        title=_xml_child_text(entry, "title"),
        authors=authors, year=year, language=None,
        abstract=_xml_child_text(entry, "summary"),
        oa={"is_oa": True, "oa_url": pdf_url}, licences=[],
        full_text_urls=full_text_urls,
        source_url="https://arxiv.org/abs/" + native_id)


def arxiv_search(phrases, year_from, year_to, limit):
    """Paginated arXiv fetch: `start` advances by the returned count;
    stops at `limit`, an empty page, or the 30,000 API ceiling. Sleeps 3s
    before every page request via the patchable `_sleep` hook. Returns
    (candidates, dropped, count) with count from the first page
    opensearch:totalResults. A refused (DOCTYPE/ENTITY) feed raises
    ValueError; truncated XML raises ParseError."""
    page_size = min(limit, 2000)
    query = _arxiv_query(phrases, year_from, year_to)
    candidates = []
    dropped = 0
    count = None
    rank_offset = 0
    start = 0
    while len(candidates) < limit:
        if start >= 30000:
            break
        _sleep(3)
        url = arxiv_search_url(phrases, year_from, year_to, start, page_size)
        status, headers, body = http_get(url)
        entries, total = _parse_arxiv_feed(body)
        if count is None:
            count = total
        if not entries:
            break
        room = limit - len(candidates)
        sliced = entries[:room]
        page_candidates, page_dropped = normalize_candidates(
            sliced, normalize_arxiv_candidate, query,
            rank_offset=rank_offset)
        candidates.extend(page_candidates)
        dropped += page_dropped
        rank_offset += len(entries)
        if count is not None and start + len(entries) >= count:
            break
        start += len(entries)
    return candidates, dropped, count


def arxiv_count(phrases, year_from, year_to):
    """Count call: max_results=1, start=0 (never 0 results, the trap);
    returns opensearch:totalResults, or None when absent. Malformed
    XML raises ParseError for the caller to catch."""
    url = arxiv_search_url(phrases, year_from, year_to, 0, 1)
    status, headers, body = http_get(url)
    entries, total = _parse_arxiv_feed(body)
    return total


def s2_api_key():
    """SEMANTIC_SCHOLAR_API_KEY from the environment only; None when
    unset. Sent as the x-api-key header, never in a URL."""
    key = os.environ.get("SEMANTIC_SCHOLAR_API_KEY")
    return key if key else None


S2_FIELDS = ("paperId,externalIds,title,year,authors,abstract,"
             "isOpenAccess,openAccessPdf,url,publicationDate")


def semantic_scholar_search_url(phrases, year_from, year_to, offset, limit):
    """api.semanticscholar.org graph search URL: space-joined phrases,
    year range forms `<from>-<to>` / `<from>-` / `-<to>`, probed fields."""
    params = {"query": " ".join(_phrase_list(phrases)),
              "fields": S2_FIELDS, "offset": offset, "limit": limit}
    if year_from is not None and year_to is not None:
        params["year"] = "{0}-{1}".format(year_from, year_to)
    elif year_from is not None:
        params["year"] = "{0}-".format(year_from)
    elif year_to is not None:
        params["year"] = "-{0}".format(year_to)
    return ("https://api.semanticscholar.org/graph/v1/paper/search?"
            + urllib.parse.urlencode(params))


def semantic_scholar_notes(languages, boundary):
    """Spec notes: always the relevance/approximate caveat; language and
    scheme notes when set (S2 applies neither filter)."""
    notes = ["relevance-ranked; total approximate"]
    if languages:
        notes.append("language filter not applied")
    if boundary:
        notes.append("scheme boundary not applied")
    return notes


def normalize_s2_candidate(payload, query, rank):
    """One Semantic Scholar hit -> closed candidate, or None when
    paperId is missing. Never raises on a malformed hit."""
    if not isinstance(payload, dict):
        return None
    native_id = payload.get("paperId")
    if not isinstance(native_id, str) or not native_id.strip():
        return None
    native_id = native_id.strip()
    external = payload.get("externalIds")
    if not isinstance(external, dict):
        external = {}
    arxiv_id = external.get("ArXiv")
    if isinstance(arxiv_id, str) and arxiv_id.strip():
        arxiv_id = _arxiv_native_id(arxiv_id.strip())
    else:
        arxiv_id = None
    pdf = payload.get("openAccessPdf")
    pdf_url = None
    pdf_licence = None
    pdf_status = None
    if isinstance(pdf, dict):
        raw_url = pdf.get("url")
        if isinstance(raw_url, str) and raw_url.strip():
            pdf_url = raw_url.strip()
        raw_licence = pdf.get("license")
        if isinstance(raw_licence, str) and raw_licence.strip():
            pdf_licence = raw_licence.strip()
        raw_status = pdf.get("status")
        if isinstance(raw_status, str) and raw_status.strip():
            pdf_status = raw_status.strip()
    authors = []
    for author in _list_or_empty(payload.get("authors")):
        if isinstance(author, dict):
            name = author.get("name")
            if isinstance(name, str) and name.strip():
                authors.append(name.strip())
    licences = []
    if pdf_licence:
        licences.append({"licence": pdf_licence, "applies_to": pdf_status,
                         "delay_days": None})
    full_text_urls = []
    if pdf_url:
        full_text_urls.append({"url": pdf_url, "kind": "pdf", "open": True})
    source_url = payload.get("url")
    if not isinstance(source_url, str) or not source_url.strip():
        source_url = "https://www.semanticscholar.org/paper/" + native_id
    return make_candidate(
        "semantic_scholar", native_id, query, rank,
        ids={"doi": bare_doi(external.get("DOI")), "openalex": None,
             "arxiv": arxiv_id,
             "pmid": _candidate_id_text(external.get("PubMed")),
             "pmcid": _candidate_id_text(external.get("PubMedCentral")),
             "s2": native_id},
        title=payload.get("title"), authors=authors,
        year=payload.get("year"), language=None,
        abstract=payload.get("abstract"),
        oa={"is_oa": payload.get("isOpenAccess") if isinstance(
                payload.get("isOpenAccess"), bool) else None,
            "oa_url": pdf_url},
        licences=licences, full_text_urls=full_text_urls,
        source_url=source_url)


def semantic_scholar_search(phrases, year_from, year_to, limit):
    """Paginated S2 fetch: `offset` follows `next`; stops at `limit`,
    absent `next`, or the 1,000-result ceiling. Returns (candidates,
    dropped, count) with count from the first page `total` (approximate).
    No key means no request: raises ValueError before any fetch.
    Malformed JSON raises ValueError for the caller to catch."""
    api_key = s2_api_key()
    if not api_key:
        raise ValueError("SEMANTIC_SCHOLAR_API_KEY not set; source skipped")
    headers = {"x-api-key": api_key}
    query = " ".join(_phrase_list(phrases))
    candidates = []
    dropped = 0
    count = None
    rank_offset = 0
    offset = 0
    while len(candidates) < limit:
        if offset >= 1000:
            break
        page_limit = min(limit - len(candidates), 100)
        url = semantic_scholar_search_url(phrases, year_from, year_to,
                                          offset, page_limit)
        status, resp_headers, body = http_get(url, headers=headers)
        payload = json.loads(body)
        if not isinstance(payload, dict):
            break
        if count is None:
            count = _candidate_year(payload.get("total"))
        page = payload.get("data")
        if not isinstance(page, list) or not page:
            break
        room = limit - len(candidates)
        sliced = page[:room]
        page_candidates, page_dropped = normalize_candidates(
            sliced, normalize_s2_candidate, query,
            rank_offset=rank_offset)
        candidates.extend(page_candidates)
        dropped += page_dropped
        rank_offset += len(page)
        next_offset = payload.get("next")
        if not isinstance(next_offset, int) or isinstance(next_offset, bool):
            break
        if next_offset <= offset:
            break
        offset = next_offset
    return candidates, dropped, count


def semantic_scholar_count(phrases, year_from, year_to):
    """Count call: limit=1; returns `total` (approximate) or None on a
    non-object envelope. No key raises ValueError before any request;
    malformed JSON raises ValueError for the caller to catch."""
    api_key = s2_api_key()
    if not api_key:
        raise ValueError("SEMANTIC_SCHOLAR_API_KEY not set; source skipped")
    url = semantic_scholar_search_url(phrases, year_from, year_to, 0, 1)
    status, headers, body = http_get(url, headers={"x-api-key": api_key})
    payload = json.loads(body)
    if not isinstance(payload, dict):
        return None
    return _candidate_year(payload.get("total"))


def parse_envelope(body):
    """Results list from a list/filter/search envelope
    {"meta": ..., "results": [...]}. A non-object envelope or a
    non-list ``results`` yields [] (no rows), never a crash: one
    malformed chunk cannot abort later chunks or skip index regen."""
    data = json.loads(body)
    if not isinstance(data, dict):
        return []
    results = data.get("results", [])
    return results if isinstance(results, list) else []


def parse_anchor_file(text):
    """Parse anchor input into deduped W-id list, first-seen order kept.

    Accepts JSON list ids, JSON object "anchors" list, or
    pipe/newline/comma separated text. Each token bare_wid-normalized and
    checked WID_RE; bad token raises IdentityError naming it and
    no partial list returned.
    """
    raw = str(text).strip()
    tokens = None
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        data = None
    def _tok(t):
        if isinstance(t, dict) and "id" in t:
            return str(t["id"])
        return str(t)
    if isinstance(data, list):
        tokens = [_tok(t) for t in data]
    elif isinstance(data, dict) and isinstance(data.get("anchors"), list):
        tokens = [_tok(t) for t in data["anchors"]]
    if tokens is None:
        tokens = [t for t in re.split(r"[|,\n\r]+", raw) if t.strip()]
    out, seen = [], set()
    for token in tokens:
        token = token.strip().strip('"')
        if not token:
            continue
        wid = checked_id(token, WID_RE)  # IdentityError names token
        if wid not in seen:
            seen.add(wid)
            out.append(wid)
    return out


def pool_degrees(layer1, layer2):
    """Merge two candidate pools {wid: {"anchors": set, "cited_by_count",
    "publication_year"}} by unioning anchor sets. Scalar fields keep
    first pool's value (layer 1 wins)."""
    merged = {}
    for pool in (layer1, layer2):
        for wid, info in (pool or {}).items():
            if wid not in merged:
                merged[wid] = {"anchors": set(info.get("anchors") or ()),
                               "cited_by_count": info.get("cited_by_count") or 0,
                               "publication_year": info.get("publication_year")}
            else:
                merged[wid]["anchors"] |= set(info.get("anchors") or ())
    return merged


def rank_candidates(pool):
    """Rank candidate pool deterministically: pool degree (anchor count)
    desc, cited_by_count desc, publication_year desc (None last), W-id asc.
    Output rows: {"id", "degree", "cited_by_count", "publication_year",
    "anchors": sorted list}."""
    rows = []
    for wid, info in (pool or {}).items():
        anchors = sorted(info.get("anchors") or ())
        rows.append({"id": wid, "degree": len(anchors),
                     "cited_by_count": info.get("cited_by_count") or 0,
                     "publication_year": info.get("publication_year"),
                     "anchors": anchors})
    rows.sort(key=lambda r: (-r["degree"], -r["cited_by_count"],
                             -(r["publication_year"] or -1), r["id"]))
    return rows


def warn_keyless(call_type, api_key):
    """One warning line before any budgeted call when no key is configured."""
    if not api_key:
        print("warning: {0} without OPENALEX_API_KEY; the keyless budget is "
              "$0.10/day and this call is budgeted".format(call_type),
              file=sys.stderr)


# ---------------------------------------------------------------------------
# verbs and CLI
# ---------------------------------------------------------------------------

def promote_payload(payload, lit_dir, run, seed=True, source="capture"):
    """Write one already-fetched payload: record (skip-if-exists) plus edges,
    then regenerate the index when anything changed (record written or edges
    added), so edge-only changes never leave the index stale."""
    ensure_corpus(lit_dir)
    edges_before = len(load_edges(lit_dir))
    record, wrote = write_one(payload, lit_dir, run, seed, source)
    edges_after = write_edges(lit_dir, edges_of([record]))
    if wrote or edges_after != edges_before:
        regenerate_index(lit_dir)
    return record


def capture_identifier(identifier, is_wid_form, lit_dir, api_key, run):
    """Singleton capture by DOI form or W-id. Records the 301 merge alias when
    a W-id request resolves to a different canonical id, and prints one merge
    note. DOI requests need no alias entry: they dedupe through the canonical
    id itself."""
    ensure_corpus(lit_dir)
    status, headers, body = http_get(work_url(identifier, api_key))
    payload = json.loads(body)
    if not isinstance(payload, dict):
        raise IdentityError("rejected payload: not an object")
    canonical = checked_id(payload.get("id"), WID_RE)
    requested = bare_wid(identifier) if is_wid_form else None
    aliases = load_aliases(lit_dir)
    if requested and requested != canonical and requested not in aliases:
        aliases[requested] = canonical
        save_aliases(lit_dir, aliases)
        print("merge: {0} -> {1}".format(requested, canonical))
        try:
            remap_brief(lit_dir, requested, canonical)
        except Exception as exc:
            run.fail("brief-remap:" + requested,
                     str(exc) or exc.__class__.__name__)
    return promote_payload(payload, lit_dir, run, seed=True, source="capture")


def verb_title(title, author, year, lit_dir, api_key, run):
    """Verified title search. Returns True when the paper is present
    afterwards: written now, or already in the corpus via skip-if-exists.

    On no verified hit: writes nothing, counts one failure, and prints the top
    candidates for a human decision. Either way, when the response carried
    x-ratelimit-remaining 0 the call raises BudgetExhausted after the
    response is handled (header-after-success, as in verb_ids), so loops stop
    before the next budgeted call."""
    warn_keyless("title search", api_key)
    status, headers, body = http_get(search_url(title, api_key))
    candidates = parse_envelope(body)
    hit = verify_title(title, candidates, author, year)
    if hit is None:
        run.fail(title, "verification failed")
        print("no single verified match; top candidates:")
        for c in candidates[:5]:
            if isinstance(c, dict):
                print("  {0}  {1}  {2}".format(bare_wid(c.get("id", "W?")),
                                               c.get("publication_year"),
                                               c.get("display_name")))
            else:
                print("  W?  None  None")
    else:
        promote_payload(hit, lit_dir, run, seed=True, source="capture")
    if headers.get("x-ratelimit-remaining") == "0":
        raise BudgetExhausted("x-ratelimit-remaining 0 after title search")
    return hit is not None


def parse_ids(raw):
    """Split a pipe-separated id string, normalize, dedupe, preserve order.

    A part that bare_wid reduces to empty is skipped. Any other part that
    is not a W-id raises IdentityError. The call does not return a partial list.
    """
    out, seen = [], set()
    for part in str(raw).split("|"):
        if not bare_wid(part):
            continue
        w = checked_id(part, WID_RE)
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out


def verb_ids(raw_ids, lit_dir, api_key, seed_flag, run):
    """Batch fetch by W-id. Skips ids already in the corpus before chunking.
    An id whose alias-resolved canonical file exists is skipped the same way, before the keyless warning.
    Warns keyless before the budgeted call, writes seed=false source="fetch"
    records (seed_flag overrides), unions edges once per chunk, and reports
    ids absent from a response as 404 failures. When a response carries
    x-ratelimit-remaining 0, remaining chunks are aborted with one budget
    failure; completed writes stand. Index regenerates when the record set or
    the edge set changed."""
    ensure_corpus(lit_dir)
    try:
        ids = parse_ids(raw_ids)
    except IdentityError as exc:
        print("error: " + str(exc), file=sys.stderr)
        sys.exit(2)
    if not ids:
        print("error: --ids needs at least one W-id", file=sys.stderr)
        sys.exit(2)
    aliases = load_aliases(lit_dir)
    todo = [w for w in ids
            if not paper_path(lit_dir, w, WID_RE).exists()
            and not paper_path(lit_dir, resolve_alias(w, aliases), PAPER_ID_RE).exists()]
    run.skipped += len(ids) - len(todo)
    if not todo:
        return
    warn_keyless("batch --ids", api_key)
    edges_before = len(load_edges(lit_dir))
    chunks = chunk_ids(todo)
    for i, chunk in enumerate(chunks):
        status, headers, body = http_get(ids_filter_url(chunk, api_key))
        results = parse_envelope(body)
        # skip rows that are not objects or carry no usable id: one bad row
        # must not abort later chunks or skip index regeneration
        by_id = {bare_wid(r["id"]): r for r in results
                 if isinstance(r, dict) and r.get("id")}
        records = []
        for wid in chunk:
            payload = by_id.get(wid) or by_id.get(resolve_alias(wid, aliases))
            if payload is None and len(chunk) == 1 and len(by_id) == 1:
                # single-id filter returned exactly one different canonical:
                # treat as a 301 merge (OpenAlex collapsed the requested id)
                only = next(iter(by_id.values()))
                if bare_wid(only["id"]) != wid:
                    payload = only
            if payload is None:
                run.fail(wid, "404; requested id absent from response; "
                         "use --openalex for merged ids")
                continue
            try:
                canonical = checked_id(payload["id"], WID_RE)
            except IdentityError as exc:
                run.fail(wid, str(exc))
                continue
            if canonical != wid and wid not in aliases:
                aliases[wid] = canonical
                save_aliases(lit_dir, aliases)
                print("merge: {0} -> {1}".format(wid, canonical))
                try:
                    remap_brief(lit_dir, wid, canonical)
                except Exception as exc:
                    run.fail("brief-remap:" + wid,
                             str(exc) or exc.__class__.__name__)
            try:
                record, wrote = write_one(payload, lit_dir, run,
                                          seed=seed_flag, source="fetch")
            except IdentityError as exc:
                run.fail(wid, str(exc) or exc.__class__.__name__)
                continue
            records.append(record)
        write_edges(lit_dir, edges_of(records))
        if headers.get("x-ratelimit-remaining") == "0":
            remaining = sum(len(c) for c in chunks[i + 1:])
            if remaining:
                run.fail("{0} remaining id(s)".format(remaining),
                         "budget exhausted; re-run when the daily budget resets")
                print("budget exhausted; completed writes stand")
            break
    edges_after = len(load_edges(lit_dir))
    if run.written or edges_after != edges_before:
        regenerate_index(lit_dir)


def _harvest_layer1(anchors, api_key):
    """Pool works anchors cite: scalar fields only, fetched in
    PAGE_SIZE chunks ids filter. Returns ({wid: pool-entry}, missing)
    where missing lists anchor ids absent from the ids response,
    in chunk order."""
    pool = {}
    missing = []
    for chunk in chunk_ids(anchors):
        status, headers, body = http_get(ids_filter_url(chunk, api_key))
        by_id = {bare_wid(r["id"]): r for r in parse_envelope(body)
                 if isinstance(r, dict) and r.get("id")}
        for wid in chunk:
            payload = by_id.get(wid)
            if payload is None:
                missing.append(wid)
                continue
            for ref in _clean_refs(payload.get("referenced_works")):
                if ref not in pool:
                    pool[ref] = {"anchors": set(), "cited_by_count": 0,
                                 "publication_year": None}
                pool[ref]["anchors"].add(wid)
    return pool, missing


def _harvest_scalars(wids, api_key):
    """Fill cited_by_count / publication_year pool one ids-filter
    pass. Unknown ids keep zero defaults."""
    found = {}
    for chunk in chunk_ids(list(wids)):
        status, headers, body = http_get(ids_filter_url(chunk, api_key))
        for r in parse_envelope(body):
            if isinstance(r, dict) and r.get("id"):
                found[bare_wid(r["id"])] = r
    return found


def _harvest_layer2(anchors, api_key, per_anchor_cap):
    """Pool works anchor: cursor-paged cites queries,
    per-anchor cap on rows read. Returns {wid: pool-entry}."""
    pool = {}
    for anchor in anchors:
        cursor = None
        read = 0
        while read < per_anchor_cap:
            status, headers, body = http_get(
                cites_filter_url(anchor, api_key, cursor=cursor))
            data = json.loads(body)
            rows = data.get("results") if isinstance(data, dict) else []
            if not isinstance(rows, list):
                rows = []
            for row in rows:
                if read >= per_anchor_cap:
                    break
                read += 1
                if not isinstance(row, dict) or not row.get("id"):
                    continue
                wid = bare_wid(row["id"])
                if wid not in pool:
                    pool[wid] = {"anchors": set(),
                                 "cited_by_count": row.get("cited_by_count") or 0,
                                 "publication_year": row.get("publication_year")}
                pool[wid]["anchors"].add(anchor)
            meta = data.get("meta") if isinstance(data, dict) else {}
            nxt = meta.get("next_cursor") if isinstance(meta, dict) else None
            if not rows or not nxt:
                break
            cursor = nxt
    return pool


def verb_harvest(anchor_path, lit_dir, api_key, run, dry_run=False,
                 out_path=None, limit=HARVEST_DEFAULT_LIMIT,
                 per_anchor_cap=HARVEST_PER_ANCHOR_CAP):
    """Two-layer anchor snowball. Layer 1: works anchors cite
    referenced_works, fetched fresh here). Layer 2: works citing anchors via
    OpenAlex cites filter, cursor paged, capped per anchor. Ranking:
    pool degree desc, cited_by_count desc, publication year desc, W-id asc.

    Dry-run writes ranked candidates JSON out_path (default
    candidates.json in cwd) and touches nothing in lit_dir. Apply
    writes top `limit` candidates through promote_payload
    seed=true, source="harvest"; skip-if-exists makes re-runs safe, and
    budget abort keeps completed writes (the Run summary prints in main).
    Malformed anchor input exits 2 before any network call or write.
    """
    try:
        text = Path(anchor_path).read_text(encoding="utf-8")
    except OSError as exc:
        print("error: cannot read anchors {0}: {1}".format(anchor_path, exc),
              file=sys.stderr)
        sys.exit(2)
    try:
        anchors = parse_anchor_file(text)
    except IdentityError as exc:
        print("error: " + str(exc), file=sys.stderr)
        sys.exit(2)
    if not anchors:
        print("error: --harvest needs one anchor W-id", file=sys.stderr)
        sys.exit(2)
    warn_keyless("harvest", api_key)
    layer1, missing = _harvest_layer1(anchors, api_key)
    if missing:
        print("error: anchor(s) not found: " + ",".join(missing),
              file=sys.stderr)
        sys.exit(2)
    scalars = _harvest_scalars(layer1.keys(), api_key)
    for wid, info in layer1.items():
        row = scalars.get(wid)
        if row is not None:
            info["cited_by_count"] = row.get("cited_by_count") or 0
            info["publication_year"] = row.get("publication_year")
    layer2 = _harvest_layer2(anchors, api_key, per_anchor_cap)
    ranked = rank_candidates(pool_degrees(layer1, layer2))
    ranked = [r for r in ranked if r["id"] not in anchors]
    if dry_run:
        dest = Path(out_path) if out_path else Path("candidates.json")
        dest.write_text(json.dumps(ranked, indent=2) + "\n", encoding="utf-8")
        print("harvest dry-run: {0} candidates -> {1}".format(len(ranked), dest))
        return 0
    ensure_corpus(lit_dir)
    aliases = load_aliases(lit_dir)
    todo = [r["id"] for r in ranked[:limit]]
    for chunk in chunk_ids(todo):
        status, headers, body = http_get(ids_filter_url(chunk, api_key))
        by_id = {bare_wid(r["id"]): r for r in parse_envelope(body)
                 if isinstance(r, dict) and r.get("id")}
        for wid in chunk:
            payload = by_id.get(wid) or by_id.get(resolve_alias(wid, aliases))
            if payload is None:
                run.fail(wid, "404; candidate absent harvest response")
                continue
            promote_payload(payload, lit_dir, run, seed=True, source="harvest")
            if headers.get("x-ratelimit-remaining") == "0":
                run.fail("harvest budget exhausted",
                         "completed writes stand; re-run resume")
                print("budget exhausted; completed writes stand")
                return 1
    return 0 if run.failed == 0 else 1


def read_inbox(lit_dir):
    """Read inbox entries as dicts, skipping blank lines. Attaches the parsed
    ref as the internal "_ref" key (None when unparseable). A line that is not
    a JSON object is kept as a dict with the raw line in "ref", "_ref" None,
    and "_fail_reason" set. This function does not write and does not record
    a failure."""
    p = Path(lit_dir) / "inbox.jsonl"
    if not p.exists():
        return []
    entries = []
    # ponytail: file-level UnicodeDecodeError from read_text still aborts
    # before the per-line guard. Upgrade path: a decode handler on the read
    # if a later finding requires it.
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            entry = None
        if not isinstance(entry, dict):
            entries.append({"ref": line, "_ref": None,
                            "_fail_reason": "unparseable JSON line"})
            continue
        entry["_ref"] = parse_ref(entry.get("ref"))
        entries.append(entry)
    return entries


def resolve_entry(entry, kind, value, lit_dir, api_key, run):
    """Promote one inbox entry. Returns True on success, False on a
    verification failure (already reported by verb_title); raises on hard
    errors (404, network, budget)."""
    if kind == "doi":
        capture_identifier("doi:" + bare_doi(value), False, lit_dir, api_key, run)
        return True
    if kind == "wid":
        capture_identifier(value, True, lit_dir, api_key, run)
        return True
    title = entry.get("title") or (value if kind == "title" else None)
    if not title:
        raise ValueError("no title available to search")
    return verb_title(title, entry.get("author"), entry.get("year"),
                      lit_dir, api_key, run)


def verb_inbox(lit_dir, api_key, run):
    """Triage the inbox: dedupe, resolve every entry, then rewrite the inbox
    exactly once, atomically, keeping only entries that remain. Failures stay
    queued with their reason in "last_error". A line that is not a JSON object
    is kept the same way, raw text in "ref". A BudgetExhausted abort
    re-raises before the rewrite, leaving the original queue file intact, and
    re-runs are idempotent through skip-if-exists."""
    entries = read_inbox(lit_dir)
    parseable = [e for e in entries if e["_ref"]]
    malformed = [e for e in entries if not e["_ref"]]
    for e in malformed:
        e.pop("_ref", None)
        reason = e.pop("_fail_reason", "unparseable ref")
        run.fail(e.get("ref", "?"), reason)
        e["last_error"] = reason
    papers_dir = Path(lit_dir) / "papers"
    known = corpus_keys(papers_dir) if papers_dir.is_dir() else set()
    kept, duplicates = dedupe_inbox(parseable, known)
    run.skipped += len(duplicates)
    if any(e["_ref"][0] in ("title", "arxiv") for e in kept):
        warn_keyless("inbox title/arxiv search", api_key)
    remaining = list(malformed)
    for entry in kept:
        kind, value = entry.pop("_ref")
        try:
            ok = resolve_entry(entry, kind, value, lit_dir, api_key, run)
            if not ok:
                entry["last_error"] = "verification failed"
                remaining.append(entry)
        except BudgetExhausted:
            raise
        except Exception as exc:
            reason = str(exc) or exc.__class__.__name__
            entry["last_error"] = reason
            run.fail(entry.get("ref", "?"), reason)
            remaining.append(entry)
    atomic_write(confined_path(lit_dir, "inbox.jsonl"),
                 "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in remaining))
    if run.written:
        regenerate_index(lit_dir)


def verb_status(lit_dir):
    """Corpus summary to stdout. Read-only; never regenerates the index.
    last-synced reads the generated index's timestamp line and prints
    "never" when no generated index exists yet."""
    papers_dir = Path(lit_dir) / "papers"
    papers = len(list(papers_dir.glob("*.json"))) if papers_dir.is_dir() else 0
    edges = len(load_edges(lit_dir))
    boundary = len(boundary_nodes(lit_dir))
    pending = count_inbox(lit_dir)
    briefs, briefs_pending, briefs_partial = count_briefs(lit_dir)
    last = "never"
    index_path = Path(lit_dir) / "SKILL.md"
    if index_path.exists():
        m = re.search(r"^last-synced: (.+)$",
                      index_path.read_text(encoding="utf-8"), re.M)
        if m:
            last = m.group(1).strip()
    print("papers={0} edges={1} boundary={2} inbox_pending={3} "
          "briefs={4} briefs_pending={5} briefs_partial={6}".format(
        papers, edges, boundary, pending, briefs, briefs_pending, briefs_partial))
    print("last-synced: {0}".format(last))
    return 0


CHECK_DOI = "10.1038/nature12373"   # live-probed 2026-09-16 (plan Research section)
CHECK_ID = "W2741809807"            # live-probed 2026-09-16 (plan Research section)


def verb_check(api_key):
    """Live smoke test of the four load-bearing endpoint forms. Exit 1 when
    any form fails. Run on first use and whenever OpenAlex behaves oddly."""
    ok = True
    doi_result = {}

    def probe(name, fn):
        nonlocal ok
        try:
            fn()
            print("OK   " + name)
        except Exception as exc:
            ok = False
            print("FAIL {0}: {1}".format(name, exc))

    def probe_doi():
        payload = json.loads(http_get(work_url("doi:" + CHECK_DOI, api_key))[2])
        doi_result["wid"] = bare_wid(payload["id"])

    def probe_wid():
        payload = json.loads(http_get(work_url(CHECK_ID, api_key))[2])
        assert bare_wid(payload["id"]) == CHECK_ID

    def probe_batch():
        url = ids_filter_url([CHECK_ID, doi_result.get("wid", CHECK_ID)], api_key)
        results = parse_envelope(http_get(url)[2])
        assert isinstance(results, list)

    def probe_search():
        results = parse_envelope(http_get(
            search_url("crystal structure prediction", api_key))[2])
        assert isinstance(results, list)

    probe("doi singleton   /works/doi:" + CHECK_DOI, probe_doi)
    probe("W-id singleton  /works/" + CHECK_ID, probe_wid)
    probe("two-ID batch filter", probe_batch)
    probe("title search", probe_search)
    return 0 if ok else 1


def _read_brief_json(path):
    """Parsed brief JSON from a path, or None when unreadable or malformed."""
    try:
        brief = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        return None
    return brief if isinstance(brief, dict) else None


def _read_paper_json(path):
    """Parsed paper JSON from a path, or None when unreadable or malformed."""
    try:
        paper = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        return None
    return paper if isinstance(paper, dict) else None


def verb_enrich_pending(lit_dir):
    """List briefs awaiting enrichment as JSONL, one object per canonical id
    (alias-resolved, deduped):
    {"id", "status", "basis"} for pending and partial; unreadable or malformed
    representative files print {"id", "status": "invalid", "basis": null}
    (list label only). ready and stale rows are skipped. Read-only; empty
    corpus exits 0."""
    for cid, _p, brief in canonical_entries(brief_inventory(lit_dir)):
        status = brief.get("status") if brief else None
        if status in ("pending", "partial"):
            print(json.dumps({"id": cid, "status": status,
                              "basis": brief.get("basis")}))
        elif status not in BRIEF_STATUS:
            print(json.dumps({"id": cid, "status": "invalid", "basis": None}))
    return 0


def verb_brief_status(lit_dir, wid):
    """Brief counts by status and basis over the alias-resolved,
    canonical-deduped listing; with a W-id, print that brief's JSON.
    Read-only."""
    aliases = load_aliases(lit_dir)
    if wid and wid != "all":
        canonical = resolve_alias(bare_wid(wid), aliases)
        brief = load_brief(lit_dir, canonical)
        if brief is None:
            print("error: no brief for {0}".format(canonical), file=sys.stderr)
            return 1
        print(json.dumps(brief, indent=2, ensure_ascii=False))
        return 0
    status_counts, basis_counts, total = {}, {}, 0
    for _cid, _p, brief in canonical_entries(brief_inventory(lit_dir)):
        total += 1
        status = brief.get("status") if brief else None
        basis = brief.get("basis") if brief else None
        if status not in BRIEF_STATUS:
            status = "invalid"
        if basis not in BRIEF_BASIS:
            basis = "invalid"
        status_counts[status] = status_counts.get(status, 0) + 1
        basis_counts[basis] = basis_counts.get(basis, 0) + 1
    print("briefs=" + str(total))
    for key in BRIEF_STATUS + ("invalid",):
        print("status {0}={1}".format(key, status_counts.get(key, 0)))
    for key in BRIEF_BASIS + ("invalid",):
        print("basis {0}={1}".format(key, basis_counts.get(key, 0)))
    return 0


def _check_brief_file(path, label):
    """Print OK/FAIL for one brief file; True when valid."""
    brief = _read_brief_json(path)
    if brief is None:
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            print("FAIL {0}: unreadable ({1})".format(label, exc))
            return False
        print("FAIL {0}: brief is not an object".format(label))
        return False
    problems = validate_brief(brief)
    brief_id = brief.get("id")
    stem = path.stem
    if brief_id != stem:
        problems.append(
            "brief id {0} does not match filename stem {1}".format(
                brief_id, stem))
    for problem in problems:
        print("FAIL {0}: {1}".format(label, problem))
    if not problems:
        print("OK " + str(label))
    return not problems


def verb_brief_check(lit_dir, wid):
    """Validate one brief (--brief-check W...) or every brief under briefs/.
    Returns 1 when any brief is invalid."""
    aliases = load_aliases(lit_dir)
    if wid and wid != "all":
        canonical = resolve_alias(bare_wid(wid), aliases)
        # OpenAlex W-ids are uppercase; LOCAL-* keep original case
        if WID_RE.match(canonical):
            canonical = canonical.upper()
        p = brief_path(lit_dir, canonical)
        if not p.exists():
            print("error: no brief for {0}".format(canonical), file=sys.stderr)
            return 1
        return 0 if _check_brief_file(p, canonical) else 1
    ok = True
    for cid, p, _brief in brief_inventory(lit_dir):
        if not _check_brief_file(p, cid):
            ok = False
    return 0 if ok else 1


def verb_brief_write(lit_dir, raw_id, payload_path, human_flag):
    """Validate a brief payload and atomically write it.

    --id resolves through the paper alias table and must have a paper record.
    The payload's agent object is required and replaces the stored agent
    block. The human block is kept unless --human, in which case the payload
    must carry a human object and replaces. id, schema_version, status,
    basis, enriched_at, enrichment_source, and paper_captured_at are
    script-owned: payload values for them are ignored, status and basis are
    derived from content. On any validation failure the previous brief file
    is left untouched and no temp file is left behind."""
    aliases = load_aliases(lit_dir)
    wid = resolve_alias(bare_wid(raw_id), aliases)
    paper_p = paper_path(lit_dir, wid, PAPER_ID_RE)
    if not paper_p.exists():
        print("error: no paper record for {0}; fetch the paper before "
              "writing its brief".format(wid), file=sys.stderr)
        return 1
    try:
        payload = json.loads(Path(payload_path).read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        print("error: cannot read payload {0}: {1}".format(payload_path, exc),
              file=sys.stderr)
        return 1
    if not isinstance(payload, dict) or not isinstance(payload.get("agent"), dict):
        print("error: brief payload needs an agent object", file=sys.stderr)
        return 1
    existing = load_brief(lit_dir, wid)
    if human_flag:
        if not isinstance(payload.get("human"), dict):
            print("error: --human needs a human object in the payload",
                  file=sys.stderr)
            return 1
        # Normalize onto the full human shell so missing keys stay null/[]
        # (payload may only carry the fields the agent wants to set).
        human = dict(empty_human_block())
        human.update(payload["human"])
    else:
        human = (existing or {}).get("human") or empty_human_block()
    agent = payload["agent"]
    try:
        ids = validate_claim_lists(agent, human)
    except BriefValidationError as exc:
        print("error: {0}".format(exc), file=sys.stderr)
        return 1
    paper = _read_paper_json(paper_p)
    if paper is None:
        print("error: cannot read paper record {0}".format(paper_p.name),
              file=sys.stderr)
        return 1
    brief = {"id": wid,
             "schema_version": BRIEF_SCHEMA_VERSION,
             "status": derive_status(agent, ids),
             "basis": derive_basis(agent),
             "enriched_at": now_iso(),
             "enrichment_source": "mixed" if human_flag else "agent",
             "paper_captured_at": paper_capture_stamp(paper),
             "agent": agent,
             "human": human}
    problems = validate_brief(brief)
    if problems:
        for problem in problems:
            print("error: {0}".format(problem), file=sys.stderr)
        return 1
    atomic_write(brief_path(lit_dir, wid),
                 json.dumps(brief, indent=2, ensure_ascii=False) + "\n")
    regenerate_index(lit_dir)
    print("brief written: {0} status={1} basis={2}".format(
        wid, brief["status"], brief["basis"]))
    return 0


AUDIT_MIN_CLAIMS = 3

def audit_problems(paper, brief, dup_of=None, held=None):
    """Quality bar a brief must meet beyond schema validity. Pure; returns
    problem strings. Abstract-only is accepted only when no open-access copy
    is recorded and the agent notes say why full text was not read."""
    if brief is None:
        return ["no brief"]
    problems = list(validate_brief(brief))
    if brief.get("status") != "ready":
        problems.append("status {0}, not ready".format(brief.get("status")))
    a = brief.get("agent")
    if not isinstance(a, dict):
        # validate_brief already appended the agent-type problem; audit reads
        # on with an empty agent instead of raising on type confusion.
        a = {}
    claims_list = a.get("claims")
    if not isinstance(claims_list, list):
        claims_list = []
    claims = [c for c in claims_list
              if isinstance(c, dict) and present_str(c.get("text"))]
    if len(claims) < AUDIT_MIN_CLAIMS:
        problems.append("{0} claims, need {1}".format(len(claims), AUDIT_MIN_CLAIMS))
    if not a.get("open_questions"):
        problems.append("no open_questions")
    related = a.get("related_in_corpus")
    if not isinstance(related, list):
        related = []
    if not related:
        problems.append("no related_in_corpus")
    for r in related:
        rid = r.get("id") if isinstance(r, dict) else None
        if rid == brief.get("id"):
            problems.append("related_in_corpus links to itself")
        elif held is not None and rid not in held:
            problems.append("related_in_corpus {0} is not in the corpus".format(rid))
    if brief.get("basis") == "abstract":
        notes = a.get("notes")
        if notes is not None and not isinstance(notes, str):
            pass  # validate_brief already appended "agent.notes must be a
            # string" (AGENT_TEXT_FIELDS); do not duplicate it here
        elif paper.get("oa_url") and "fulltext-unavailable:" not in (notes or ""):
            problems.append("abstract basis but oa_url present; read the full text, "
                            "or record 'fulltext-unavailable: <what failed>' in notes")
        elif not present_str(notes):
            problems.append("abstract basis needs notes saying why full text was not read")
    if dup_of:
        problems.append("duplicate title of {0}; merge with --merge".format(dup_of))
    return problems

def verb_audit(lit_dir, allow_pending=False):
    """Quality gate over the whole corpus. Prints one FAIL line per problem,
    then a summary. Returns 1 when any paper fails or the inbox is not empty.
    With allow_pending, a stored pending stub brief counts as allowed instead
    of failing; missing briefs, unreadable files, duplicates, partial/ready
    problems, and inbox entries still fail."""
    papers_dir = Path(lit_dir) / "papers"
    first, bad = {}, 0
    pending_allowed = 0
    paths = sorted(papers_dir.glob("*.json")) if papers_dir.is_dir() else []
    held = {p.stem for p in paths}
    for p in paths:
        paper = _read_paper_json(p)
        if paper is None:
            print("FAIL {0}: unreadable paper json".format(p.stem))
            bad += 1
            continue
        key = fold(paper.get("display_name"))
        dup_of = first.get(key) if key else None
        first.setdefault(key, p.stem)
        try:
            bp = brief_path(lit_dir, p.stem)
        except IdentityError:
            # Hand-copied file such as "W1 (1).json": name the culprit and
            # keep auditing the rest instead of dying at checked_id.
            print("FAIL {0}: not a valid paper id".format(p.stem))
            bad += 1
            continue
        if not bp.exists():
            brief = None
        else:
            brief = _read_brief_json(bp)
            if brief is None:
                print("FAIL {0}: unreadable brief json".format(p.stem))
                bad += 1
                continue
        if allow_pending and brief is not None and brief.get("status") == "pending" \
                and not dup_of:
            pending_allowed += 1
            continue
        problems = audit_problems(paper, brief, dup_of, held)
        for problem in problems:
            print("FAIL {0}: {1}".format(p.stem, problem))
        bad += bool(problems)
    inbox = count_inbox(lit_dir)
    if inbox:
        print("FAIL inbox: {0} entries pending".format(inbox))
    if allow_pending:
        print("audit papers={0} failing={1} inbox={2} pending_allowed={3}".format(
            len(paths), bad, inbox, pending_allowed))
    else:
        print("audit papers={0} failing={1} inbox={2}".format(len(paths), bad, inbox))
    return 1 if bad or inbox else 0

def verb_merge(lit_dir, raw_old, raw_new):
    """Fold a duplicate record (preprint, second version) into the kept one:
    alias old -> new, repoint edges, merge the brief, delete the old record."""
    old, new = bare_wid(raw_old), bare_wid(raw_new)
    old_p = paper_path(lit_dir, old, PAPER_ID_RE)
    new_p = paper_path(lit_dir, new, PAPER_ID_RE)
    if old == new:
        print("error: --merge and --into must name different papers",
              file=sys.stderr)
        return 1
    if not new_p.exists():
        print("error: no paper record for {0} (--into)".format(new),
              file=sys.stderr)
        return 1
    if not old_p.exists():
        print("error: no paper record for {0}".format(old), file=sys.stderr)
        return 1
    aliases = load_aliases(lit_dir)
    # Refuse a reverse cycle before ANY write: remap_brief writes and
    # unlinks, so a post-remap guard would leave merged briefs behind.
    if resolve_alias(new, aliases) == old:
        print("error: alias cycle: {0} already resolves to {1}".format(new, old),
              file=sys.stderr)
        return 1
    # Merge briefs BEFORE saving the alias so a corrupt duplicate brief
    # aborts with no half-applied merge: papers intact, alias unsaved.
    try:
        remap_brief(lit_dir, old, new)
    except Exception as exc:
        print("error: brief-remap failed: {0}".format(
            str(exc) or exc.__class__.__name__), file=sys.stderr)
        return 1
    aliases[old] = new
    save_aliases(lit_dir, aliases)
    old_p.unlink()
    rewrite_related_briefs(lit_dir, old, new)
    write_edges(lit_dir, [])
    regenerate_index(lit_dir)
    print("merged: {0} -> {1}".format(old, new))
    return 0

def verb_brief_restub(lit_dir, raw_id):
    """Reset the agent shell and script-owned enrich fields of one brief to
    the pending stub shape. The human block and an already-set
    paper_captured_at are kept."""
    aliases = load_aliases(lit_dir)
    wid = resolve_alias(bare_wid(raw_id), aliases)
    existing = load_brief(lit_dir, wid)
    if existing is None:
        if not paper_path(lit_dir, wid, PAPER_ID_RE).exists():
            print("error: no paper record for {0} (--brief-restub)".format(wid),
                  file=sys.stderr)
            return 1
        ensure_brief_stub(lit_dir, wid)
        regenerate_index(lit_dir)
        print("brief stubbed: {0}".format(wid))
        return 0
    brief = new_brief(wid, existing.get("paper_captured_at"))
    brief["human"] = existing.get("human") or empty_human_block()
    atomic_write(brief_path(lit_dir, wid),
                 json.dumps(brief, indent=2, ensure_ascii=False) + "\n")
    regenerate_index(lit_dir)
    print("brief restubbed: {0}".format(wid))
    return 0


def verb_init_protocol(lit_dir, file_path):
    target = lit_dir / "protocol.json"
    if target.exists() or target.is_symlink():
        print("error: {0} exists; edit it and run --protocol-check".format(target),
              file=sys.stderr)
        return 1
    try:
        with open(file_path, encoding="utf-8") as fh:
            payload = json.load(fh)
    except (OSError, ValueError) as exc:
        print("error: cannot read payload {0}: {1}".format(file_path, exc),
              file=sys.stderr)
        return 1
    if not isinstance(payload, dict):
        print("error: cannot read payload {0}: top-level value must be an "
              "object".format(file_path), file=sys.stderr)
        return 1
    resolved = confined_path(lit_dir, "protocol.json")
    protocol = apply_protocol_defaults(payload)
    protocol["created"] = now_iso()
    problems = validate_protocol(protocol)
    if problems:
        for problem in problems:
            print("FAIL protocol: {0}".format(problem))
        return 1
    ensure_corpus(lit_dir)
    atomic_write(resolved, json.dumps(protocol, indent=2, ensure_ascii=False) + "\n")
    print("protocol written: {0} (method={1}, standard={2})".format(
        resolved, protocol.get("method"), protocol.get("reporting_standard")))
    return 0


def load_protocol(lit_dir):
    """Protocol read path factored from verb_protocol_check.

    Returns (protocol, problems); problems is [] only on a valid protocol.
    """
    target = lit_dir / "protocol.json"
    if target.is_symlink():
        return None, ["{0} is a symlink".format(target)]
    if not target.exists():
        return None, ["no protocol.json under {0}".format(lit_dir)]
    try:
        resolved = confined_path(lit_dir, "protocol.json")
    except ValueError as exc:
        return None, [str(exc)]
    try:
        with open(resolved, encoding="utf-8") as fh:
            protocol = json.load(fh)
    except (OSError, ValueError) as exc:
        return None, [str(exc)]
    problems = validate_protocol(protocol)
    if problems:
        return None, problems
    return protocol, []


def verb_protocol_check(lit_dir):
    protocol, problems = load_protocol(lit_dir)
    if problems:
        for problem in problems:
            print("FAIL protocol: {0}".format(problem))
        return 1
    print("OK protocol")
    return 0


# ---------------------------------------------------------------------------
# --search: per-source query translation, count lines, files, log
# ---------------------------------------------------------------------------

SEARCH_DEFAULT_LIMIT = 200
SEARCH_MAX_LIMIT = 1000
_SEARCH_ENDPOINTS = {
    "openalex": "https://api.openalex.org/works",
    "crossref": "https://api.crossref.org/works",
    "europepmc": "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
    "arxiv": "https://export.arxiv.org/api/query",
    "semantic_scholar": "https://api.semanticscholar.org/graph/v1/paper/search",
}


def _search_inputs(protocol):
    eligibility = protocol.get("eligibility") or {}
    scheme = protocol.get("scheme") or {}
    phrases = eligibility.get("include") or []
    year_from = eligibility.get("year_from")
    year_to = eligibility.get("year_to")
    languages = eligibility.get("languages") or []
    boundary = []
    if scheme.get("id") == "openalex_topics":
        boundary = scheme.get("boundary") or []
    return phrases, year_from, year_to, languages, boundary


def _openalex_query(phrases):
    cleaned = _phrase_list(phrases)
    return " OR ".join('"{0}"'.format(p) for p in cleaned)


def _openalex_filters(year_from, year_to, languages, boundary):
    filters = []
    if boundary:
        filters.append("primary_topic.id:{0}".format("|".join(boundary)))
    if year_from is not None:
        filters.append("from_publication_date:{0}-01-01".format(year_from))
    if year_to is not None:
        filters.append("to_publication_date:{0}-12-31".format(year_to))
    if languages:
        filters.append("language:{0}".format("|".join(languages)))
    return filters


def _search_query_spec(source_id, protocol, api_key):
    """Per-source translated query for verb_search.

    Returns (kind, args, endpoint, params, notes, found_by_query).
    `args` are the adapter call arguments after source-specific inputs.
    Endpoint/params describe the count/search requests for the result
    file and log: paging params (cursor/cursorMark/start/offset/next)
    omitted, secrets (api_key/x-api-key/mailto) never included.
    `found_by_query` is the adapters' own translated query string (the
    same string each adapter stores in every record's found_by.query).
    """
    phrases, year_from, year_to, languages, boundary = _search_inputs(protocol)
    if source_id == "openalex":
        query = _openalex_query(phrases)
        filters = _openalex_filters(year_from, year_to, languages, boundary)
        params = {"search": query}
        if filters:
            params["filter"] = ",".join(filters)
        params["select"] = ("id,doi,display_name,publication_year,"
                            "authorships,language,open_access,"
                            "primary_location,primary_topic,"
                            "abstract_inverted_index")
        return ("openalex", (query, filters, api_key),
                _SEARCH_ENDPOINTS[source_id], params, [], query)
    if source_id == "crossref":
        query = " ".join(_phrase_list(phrases))
        params = {"query.bibliographic": query}
        parts = []
        if year_from is not None:
            parts.append("from-pub-date:{0}-01-01".format(year_from))
        if year_to is not None:
            parts.append("until-pub-date:{0}-12-31".format(year_to))
        if parts:
            params["filter"] = ",".join(parts)
        params["select"] = ("DOI,title,author,published,license,URL,"
                            "abstract,link,type")
        return ("crossref", (phrases, year_from, year_to),
                _SEARCH_ENDPOINTS[source_id], params,
                crossref_notes(languages, boundary), query)
    if source_id == "europepmc":
        query = _europepmc_query(phrases, year_from, year_to)
        params = {"query": query, "format": "json", "resultType": "core"}
        return ("europepmc", (phrases, year_from, year_to),
                _SEARCH_ENDPOINTS[source_id], params,
                europepmc_notes(languages, boundary), query)
    if source_id == "arxiv":
        query = _arxiv_query(phrases, year_from, year_to)
        params = {"search_query": query}
        return ("arxiv", (phrases, year_from, year_to),
                _SEARCH_ENDPOINTS[source_id], params,
                arxiv_notes(languages, boundary), query)
    # semantic_scholar
    query = " ".join(_phrase_list(phrases))
    params = {"query": query}
    year = None
    if year_from is not None and year_to is not None:
        year = "{0}-{1}".format(year_from, year_to)
    elif year_from is not None:
        year = "{0}-".format(year_from)
    elif year_to is not None:
        year = "-{0}".format(year_to)
    if year:
        params["year"] = year
    params["fields"] = S2_FIELDS
    return ("semantic_scholar", (phrases, year_from, year_to),
            _SEARCH_ENDPOINTS[source_id], params,
            semantic_scholar_notes(languages, boundary), query)



def _search_redact(text, secrets):
    out = str(text)
    for secret in secrets:
        if secret:
            out = out.replace(str(secret), "<redacted>")
    mailto = os.environ.get("CROSSREF_MAILTO")
    if mailto:
        out = out.replace(mailto, "<redacted>")
    return out


def _search_log_append_silent(lit_dir, entry, secrets):
    """Best-effort log append for fail paths; failures only reported."""
    try:
        _search_log_append(lit_dir, entry)
    except Exception as exc:
        reason = _search_redact(exc, secrets) or exc.__class__.__name__
        print("note: search log append failed for {0}: {1}".format(
            entry.get("source"), reason), file=sys.stderr)


def _search_log_append(lit_dir, entry):
    """Append one JSON line to search/log.jsonl via read + atomic_write.

    ponytail: whole-file rewrite per source (log stays small); switch to
    append-open only if logs ever grow past a few thousand lines.
    """
    log_path = confined_path(lit_dir, "search", "log.jsonl")
    lines = []
    if log_path.exists():
        with open(log_path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    lines.append(json.dumps(entry, ensure_ascii=False, sort_keys=True))
    atomic_write(log_path, "\n".join(lines) + "\n")


def _search_count_line(source_id, count, limit, query, filters, notes):
    """Exact count-line shape (spec Verb contracts example)."""
    line = 'search {0}: count={1} limit={2} query="{3}"'.format(
        source_id, count, limit, query)
    if source_id == "openalex" and filters:
        line += " filter=" + ",".join(filters)
    if notes:
        line += " note=" + "; ".join(notes)
    return line


def verb_search(lit_dir, api_key, dry_run, limit, sources):
    """--search verb: per-source count line, then fetch+write unless dry-run.

    Per-source catch (BackoffExhausted, BudgetExhausted, ValueError incl.
    JSONDecodeError, xml ParseError, URLError): FAIL line, no file for that
    source this run, log fail line on real runs, continue others, exit 1.
    Crossref headers resolved once here and passed to count+search (note
    prints once per run); OpenAlex keyless warning issued once here and
    suppressed on both adapter calls. Bare adapter calls keep defaults.
    """
    if limit is None:
        limit = SEARCH_DEFAULT_LIMIT
    protocol, problems = load_protocol(lit_dir)
    if problems:
        for problem in problems:
            print("FAIL protocol: {0}".format(problem))
        return 1
    declared = []
    for entry in protocol.get("sources") or []:
        if isinstance(entry, dict) and entry.get("id"):
            declared.append(entry["id"])
    secrets = [api_key, s2_api_key()]
    exit_code = 0
    # --source filtering: undeclared ids FAIL and skip; order follows protocol.
    wanted = list(sources) if sources else []
    for sid in wanted:
        if sid not in declared:
            print("FAIL {0}: not declared in protocol.json".format(sid))
            exit_code = 1
    selected = [sid for sid in declared if not wanted or sid in wanted]
    crossref_headers = _crossref_headers() if "crossref" in selected else None
    if "openalex" in selected:
        warn_keyless("search", api_key)
    for source_id in selected:
        kind, args, endpoint, params, notes, found_by_query = _search_query_spec(
            source_id, protocol, api_key)
        page_params = params
        query_display = found_by_query
        filters_display = []
        if source_id == "openalex":
            # Count-line display is the space-joined phrases (spec example);
            # found_by.query keeps the boolean form with embedded quotes.
            query_display = " ".join(
                _phrase_list(_search_inputs(protocol)[0]))
            filters_display = list(args[1])
        run_at = now_iso()
        count = None
        try:
            if source_id == "semantic_scholar" and not s2_api_key():
                raise ValueError("SEMANTIC_SCHOLAR_API_KEY not set; source skipped")
            if source_id == "openalex":
                count = openalex_count(args[0], args[1], args[2], warn=False)
            elif source_id == "crossref":
                count = crossref_count(args[0], args[1], args[2],
                                       headers=crossref_headers)
            elif source_id == "europepmc":
                count = europepmc_count(args[0], args[1], args[2])
            elif source_id == "arxiv":
                count = arxiv_count(args[0], args[1], args[2])
            else:
                count = semantic_scholar_count(args[0], args[1], args[2])
            if count is None:
                raise ValueError("count missing in {0} envelope".format(
                    source_id))
        except (BackoffExhausted, BudgetExhausted, ValueError,
                xml.etree.ElementTree.ParseError, urllib.error.URLError,
                OSError, http.client.HTTPException) as exc:
            reason = _search_redact(exc, secrets) or exc.__class__.__name__
            print("FAIL {0}: {1}".format(source_id, reason))
            exit_code = 1
            if not dry_run:
                _search_log_append_silent(lit_dir, {
                    "run_at": run_at, "source": source_id,
                    "status": "fail", "endpoint": endpoint,
                    "params": page_params, "count": count,
                    "limit": limit, "fetched": 0, "notes": notes,
                    "reason": reason}, secrets)
            continue
        print(_search_count_line(source_id, count, limit, query_display,
                                 filters_display, notes))
        if dry_run:
            continue
        try:
            if source_id == "openalex":
                records, dropped, _fetch_total = openalex_search(
                    args[0], args[1], args[2], limit, warn=False)
            elif source_id == "crossref":
                records, dropped, _fetch_total = crossref_search(
                    args[0], args[1], args[2], limit,
                    headers=crossref_headers)
            elif source_id == "europepmc":
                records, dropped, _fetch_total = europepmc_search(
                    args[0], args[1], args[2], limit)
            elif source_id == "arxiv":
                records, dropped, _fetch_total = arxiv_search(
                    args[0], args[1], args[2], limit)
            else:
                records, dropped, _fetch_total = semantic_scholar_search(
                    args[0], args[1], args[2], limit)
        except (BackoffExhausted, BudgetExhausted, ValueError,
                xml.etree.ElementTree.ParseError, urllib.error.URLError,
                OSError, http.client.HTTPException) as exc:
            reason = _search_redact(exc, secrets) or exc.__class__.__name__
            print("FAIL {0}: {1}".format(source_id, reason))
            exit_code = 1
            _search_log_append_silent(lit_dir, {
                "run_at": run_at, "source": source_id,
                "status": "fail", "endpoint": endpoint,
                "params": page_params, "count": count,
                "limit": limit, "fetched": 0, "notes": notes,
                "reason": reason}, secrets)
            continue
        fetched = len(records)
        payload = {
            "schema_version": 1,
            "source": source_id,
            "run_at": run_at,
            "query": {"endpoint": endpoint, "params": page_params},
            "notes": notes,
            "count": count,
            "limit": limit,
            "fetched": fetched,
            "dropped": dropped,
            "records": records,
        }
        target = confined_path(lit_dir, "search", "{0}.json".format(source_id))
        try:
            atomic_write(target, json.dumps(payload, indent=2,
                                            ensure_ascii=False) + "\n")
        except Exception as exc:
            reason = _search_redact(exc, secrets) or exc.__class__.__name__
            print("FAIL {0}: {1}".format(source_id, reason))
            exit_code = 1
            continue
        _search_log_append_silent(lit_dir, {
            "run_at": run_at, "source": source_id, "status": "ok",
            "endpoint": endpoint, "params": page_params,
            "count": count, "limit": limit, "fetched": fetched,
            "notes": notes, "reason": None}, secrets)
        print("wrote search/{0}.json: fetched={1} dropped={2}".format(
            source_id, fetched, dropped))
    return exit_code


# ---------------------------------------------------------------------------
# --candidates: merge per-source search files into one deduplicated pool
# ---------------------------------------------------------------------------

def _candidate_rank(record):
    """found_by.rank as int; malformed records sort last within source."""
    found_by = record.get("found_by") if isinstance(record, dict) else None
    rank = found_by.get("rank") if isinstance(found_by, dict) else None
    if isinstance(rank, bool) or not isinstance(rank, int):
        return 10 ** 9
    return rank


def _candidate_ladder_keys(record):
    """Ladder keys for one record, highest first: doi, wid, then title+year.

    Title key exists only when year is set and fold(title) has at least
    three words (spec Merge and dedupe).
    """
    keys = []
    ids = record.get("ids") if isinstance(record, dict) else None
    if not isinstance(ids, dict):
        ids = {}
    doi = ids.get("doi")
    if isinstance(doi, str) and doi:
        keys.append("doi:" + doi)
    wid = ids.get("openalex")
    if isinstance(wid, str) and wid:
        keys.append("wid:" + wid)
    year = record.get("year") if isinstance(record, dict) else None
    if _protocol_int(year):
        folded = fold(record.get("title"))
        if len(folded.split()) >= 3:
            keys.append("title:{0}|{1}".format(folded, year))
    return keys


def _group_members_conflict_title(member_dois, record):
    """True when a title-key hit meets a group carrying a different DOI.

    Guards spec: a title match never joins two records whose ids.doi are
    both non-null and differ. Checked against every member DOI.
    """
    record_doi = _record_doi(record)
    if not record_doi:
        return False
    return any(doi != record_doi for doi in member_dois if doi)


def _record_doi(record):
    ids = record.get("ids") if isinstance(record, dict) else None
    if not isinstance(ids, dict):
        return None
    doi = ids.get("doi")
    return doi if isinstance(doi, str) and doi else None


def _member_dois(members):
    return [_record_doi(member) for member in members]


def _candidate_first_non_null(members, values_of):
    """First non-null value across members in priority order."""
    for member in members:
        value = values_of(member)
        if value is not None:
            return value
    return None


def _candidate_first_author_value(members):
    for member in members:
        authors = member.get("authors")
        if isinstance(authors, list) and authors:
            return list(authors)
    return []


def _candidate_union_entries(members, field):
    """Union across members, first-seen order, exact duplicates dropped."""
    seen, out = set(), []
    for member in members:
        values = member.get(field)
        if not isinstance(values, list):
            continue
        for entry in values:
            marker = json.dumps(entry, sort_keys=True, ensure_ascii=False)
            if marker in seen:
                continue
            seen.add(marker)
            out.append(entry)
    return out


def _assemble_candidate(members):
    """Assemble one merged candidate (closed shape) from group members.

    Members arrive in fixed source priority order, then found_by.rank.
    """
    ids_out = {}
    for field in CANDIDATE_ID_FIELDS:
        ids_out[field] = _candidate_first_non_null(
            members, lambda m, f=field: (
                m.get("ids") or {}).get(f)
            if isinstance(m.get("ids"), dict) and (
                m.get("ids") or {}).get(f) else None)
    ids_conflict = False
    for field in CANDIDATE_ID_FIELDS:
        seen_values = set()
        for member in members:
            member_ids = member.get("ids")
            if not isinstance(member_ids, dict):
                continue
            value = member_ids.get(field)
            if isinstance(value, str) and value:
                seen_values.add(value)
        if len(seen_values) > 1:
            ids_conflict = True
            break
    title = _candidate_first_non_null(
        members, lambda m: m.get("title") if isinstance(
            m.get("title"), str) and m.get("title") else None)
    year = _candidate_first_non_null(
        members, lambda m: m.get("year")
        if not isinstance(m.get("year"), bool)
        and m.get("year") is not None else None)
    abstract = _candidate_first_non_null(
        members, lambda m: m.get("abstract") if isinstance(
            m.get("abstract"), str) and m.get("abstract") else None)
    primary_topic = _candidate_first_non_null(
        members, lambda m: m.get("primary_topic")
        if isinstance(m.get("primary_topic"), dict) else None)
    oa_values = []
    for member in members:
        oa = member.get("oa")
        if isinstance(oa, dict) and isinstance(oa.get("is_oa"), bool):
            oa_values.append(oa.get("is_oa"))
    if any(oa_values):
        is_oa = True
    elif oa_values:
        is_oa = False
    else:
        is_oa = None
    oa_url = _candidate_first_non_null(
        members, lambda m: (m.get("oa") or {}).get("oa_url")
        if isinstance(m.get("oa"), dict)
        and isinstance((m.get("oa") or {}).get("oa_url"), str)
        and (m.get("oa") or {}).get("oa_url") else None)
    first = members[0]
    first_keys = _candidate_ladder_keys(first)
    if first_keys:
        key = first_keys[0]
    else:
        key = "{0}:{1}".format(first.get("source"), first.get("native_id"))
    if ids_out.get("openalex"):
        promote, ref = "wid", ids_out["openalex"]
    elif ids_out.get("doi"):
        promote, ref = "doi", "doi:" + ids_out["doi"]
    elif title:
        promote, ref = "title", "title:" + title
    else:
        promote, ref = "none", None
    return {
        "key": key,
        "ids": ids_out,
        "ids_conflict": ids_conflict,
        "title": title,
        "authors": _candidate_first_author_value(members),
        "year": year,
        "abstract": abstract,
        "primary_topic": primary_topic,
        "oa": {"is_oa": is_oa, "oa_url": oa_url},
        "licences": _candidate_union_entries(members, "licences"),
        "full_text_urls": _candidate_union_entries(
            members, "full_text_urls"),
        "found_by": [member.get("found_by") for member in members],
        "members": [{"source": member.get("source"),
                     "native_id": member.get("native_id")}
                    for member in members],
        "promote": promote,
        "ref": ref,
    }


def _ordered_candidate_records(per_source_records):
    """Flatten per-source records in PROTOCOL_SOURCE_IDS priority, then rank.

    Accepts a {source_id: [records]} mapping or an iterable of
    (source_id, records) pairs. Sources outside PROTOCOL_SOURCE_IDS keep
    appended order after the known five.
    """
    if hasattr(per_source_records, "items"):
        pairs = list(per_source_records.items())
    else:
        pairs = list(per_source_records or [])
    by_source = {}
    extra_order = []
    for source_id, records in pairs:
        if source_id not in by_source:
            by_source[source_id] = []
            if source_id not in PROTOCOL_SOURCE_IDS:
                extra_order.append(source_id)
        if isinstance(records, list):
            by_source[source_id].extend(records)
    ordered_sources = ([sid for sid in PROTOCOL_SOURCE_IDS
                        if sid in by_source]
                       + [sid for sid in extra_order
                          if sid in by_source])
    flat = []
    for source_id in ordered_sources:
        records = [r for r in by_source[source_id]
                   if isinstance(r, dict)]
        records.sort(key=_candidate_rank)
        flat.extend(records)
    return flat


def _candidate_groups(per_source_records):
    """Group records by ladder; returns (groups, merge_conflicts).

    Groups never merge after creation. A record whose keys hit two
    different groups joins the group found by its highest ladder key and
    counts one conflict. A title-key hit meeting a group with a different
    non-null DOI starts a new group and counts one conflict. A record
    with no ladder key starts its own group and never joins.
    """
    records = _ordered_candidate_records(per_source_records)
    groups = []  # list of member lists, creation order
    key_to_group = {}
    conflicts = 0
    for record in records:
        keys = _candidate_ladder_keys(record)
        if not keys:
            groups.append([record])
            continue
        hits = []  # (ladder position, key, group index), ladder order
        for position, key in enumerate(keys):
            if key in key_to_group:
                hits.append((position, key, key_to_group[key]))
        hit_groups = set(idx for _pos, _key, idx in hits)
        title_blocked = False
        if len(hits) == 1 and hits[0][1].startswith("title:"):
            title_blocked = _group_members_conflict_title(
                _member_dois(groups[hits[0][2]]), record)
        if title_blocked:
            conflicts += 1
            idx = len(groups)
            groups.append([record])
            for key in keys:
                key_to_group[key] = idx
            continue
        if not hits:
            idx = len(groups)
            groups.append([record])
            for key in keys:
                key_to_group[key] = idx
            continue
        if len(hit_groups) > 1:
            conflicts += 1
        idx = hits[0][2]
        groups[idx].append(record)
        for key in keys:
            key_to_group[key] = idx
    return groups, conflicts


def merge_candidates(per_source_records):
    """Merge per-source candidate records into deduplicated candidates.

    Input: {source_id: [candidate records]} (or (source_id, records)
    pairs). Records visited in PROTOCOL_SOURCE_IDS order, then
    found_by.rank. Returns (candidates, merge_conflicts); already-captured
    exclusion stays with verb_candidates, which owns corpus_keys.
    """
    groups, conflicts = _candidate_groups(per_source_records)
    return [_assemble_candidate(members) for members in groups], conflicts


def _candidate_group_captured(members, known_keys):
    """True when any member matches corpus_keys (wid, doi, or folded title)."""
    if not known_keys:
        return False
    for member in members:
        ids = member.get("ids") if isinstance(member.get("ids"), dict) else {}
        wid = ids.get("openalex")
        if isinstance(wid, str) and wid and ("wid:" + wid) in known_keys:
            return True
        doi = ids.get("doi")
        if isinstance(doi, str) and doi and ("doi:" + doi) in known_keys:
            return True
        title = member.get("title")
        if isinstance(title, str) and title and (
                "title:" + fold(title)) in known_keys:
            return True
    return False


def _licence_signal(candidate):
    """cc_licence / oa_no_licence / none per spec Pool file and report."""
    for entry in candidate.get("licences") or []:
        if not isinstance(entry, dict):
            continue
        licence = entry.get("licence")
        if not isinstance(licence, str):
            continue
        lowered = licence.lower()
        if "creativecommons.org" in lowered or lowered.startswith("cc"):
            return "cc_licence"
    oa = candidate.get("oa") if isinstance(candidate.get("oa"), dict) else {}
    if oa.get("is_oa"):
        return "oa_no_licence"
    return "none"


def verb_candidates(lit_dir, out_path):
    """--candidates verb: merge search/<id>.json files into candidates.json.

    Protocol load failure prints FAIL protocol lines and exits 1 with no
    pool written (shared rule: any problem, no write). Readable protocol:
    missing/unreadable source files print FAIL and contribute nothing;
    the pool is written in both cases and exit is 0 only when every
    protocol source was readable. No network; no papers/briefs/inbox/
    index changes. --out escape exits 2 via confined_path before any read.
    """
    try:
        pool_path = (confined_path(lit_dir, out_path) if out_path
                     else confined_path(lit_dir, "candidates.json"))
    except ValueError as exc:
        print("error: " + str(exc), file=sys.stderr)
        sys.exit(2)
    protocol, problems = load_protocol(lit_dir)
    if problems:
        for problem in problems:
            print("FAIL protocol: {0}".format(problem))
        return 1
    declared = []
    for entry in protocol.get("sources") or []:
        if isinstance(entry, dict) and entry.get("id"):
            declared.append(entry["id"])
    per_source, per_source_counts, missing = {}, {}, []
    exit_code = 0
    for source_id in declared:
        source_path = confined_path(lit_dir, "search",
                                     "{0}.json".format(source_id))
        try:
            with open(source_path, encoding="utf-8") as fh:
                payload = json.load(fh)
            if not isinstance(payload, dict):
                raise ValueError("search file is not a JSON object")
            records = payload.get("records")
            if not isinstance(records, list):
                raise ValueError("search file records is not an array")
        except (OSError, ValueError):
            print("FAIL {0}: no search results; run --search "
                  "--source {0}".format(source_id))
            missing.append(source_id)
            per_source[source_id] = []
            per_source_counts[source_id] = {
                "fetched": 0, "search_count": None}
            exit_code = 1
            continue
        per_source[source_id] = records
        fetched = payload.get("fetched")
        if not _protocol_int(fetched):
            fetched = len(records)
        search_count = payload.get("count")
        if not _protocol_int(search_count):
            search_count = None
        per_source_counts[source_id] = {
            "fetched": fetched, "search_count": search_count}
    groups, conflicts = _candidate_groups(per_source)
    records_in = sum(len(records) for records in per_source.values())
    known_keys = set()
    papers_dir = Path(lit_dir) / "papers"
    if papers_dir.exists():
        known_keys = corpus_keys(papers_dir)
    candidates, already_captured = [], 0
    for members in groups:
        if _candidate_group_captured(members, known_keys):
            already_captured += 1
            continue
        candidates.append(_assemble_candidate(members))
    by_promote = {"wid": 0, "doi": 0, "title": 0, "none": 0}
    licence_signals = {"cc_licence": 0, "oa_no_licence": 0, "none": 0}
    unmatched = 0
    for candidate in candidates:
        by_promote[candidate["promote"]] = (
            by_promote.get(candidate["promote"], 0) + 1)
        licence_signals[_licence_signal(candidate)] += 1
        if not candidate["ids"].get("openalex"):
            unmatched += 1
    duplicates_merged = records_in - len(groups)
    counts = {
        "per_source": per_source_counts,
        "missing_sources": missing,
        "records_in": records_in,
        "duplicates_merged": duplicates_merged,
        "merge_conflicts": conflicts,
        "already_captured": already_captured,
        "candidates": len(candidates),
        "unmatched": unmatched,
        "by_promote": by_promote,
        "licence_signals": licence_signals,
    }
    pool = {
        "schema_version": 1,
        "built_at": now_iso(),
        "protocol_sources": declared,
        "counts": counts,
        "candidates": candidates,
    }
    atomic_write(pool_path, json.dumps(pool, indent=2,
                                       ensure_ascii=False) + "\n")
    for source_id in declared:
        print("candidates {0}: fetched={1}".format(
            source_id, per_source_counts[source_id]["fetched"]))
    print("candidates merged: {0}".format(duplicates_merged))
    print("candidates conflicts: {0}".format(conflicts))
    print("candidates already_captured: {0}".format(already_captured))
    print("candidates candidates: {0}".format(len(candidates)))
    print("candidates unmatched: {0}".format(unmatched))
    print("candidates by_promote: wid={0} doi={1} title={2} none={3}".format(
        by_promote.get("wid", 0), by_promote.get("doi", 0),
        by_promote.get("title", 0), by_promote.get("none", 0)))
    print("candidates licence_signals: cc_licence={0} "
          "oa_no_licence={1} none={2}".format(
              licence_signals["cc_licence"],
              licence_signals["oa_no_licence"], licence_signals["none"]))
    print("wrote {0}".format(pool_path))
    return exit_code


# ---------------------------------------------------------------------------
# screening queue: --screen, --screen-decide, --screen-promote (F3)
# ---------------------------------------------------------------------------
SCREEN_STATES = ("include", "exclude", "ambiguous")
SCREEN_DECIDERS = ("human", "llm")
SCREEN_COUNT_STATES = ("unseen", "rule", "include", "exclude", "ambiguous",
                       "conflict")
SCREEN_LIST_STATES = SCREEN_COUNT_STATES + ("audit", "all")
SCREEN_DEFAULT_LIMIT = 50
SCREEN_MAX_LIMIT = 1000
SCREEN_BASE_KEYS = ("schema_version", "seq", "event", "at", "key", "ids",
                    "members", "title", "year")
SCREEN_EVENT_KEYS = {
    "decide": SCREEN_BASE_KEYS + ("state", "reason", "decider", "model",
                                  "prompt_sha256", "supersedes"),
    "promote": SCREEN_BASE_KEYS + ("ref", "entry_key", "via"),
}
SCREEN_PAYLOAD_KEYS = ("decider", "model", "prompt", "decisions")
SCREEN_DECISION_KEYS = ("key", "state", "reason")
SHA256_RE = re.compile(r"^[0-9a-f]{64}\Z")


def atomic_write_bytes(path, data):
    """Byte-exact sibling of atomic_write (no newline translation).

    Used where bytes must survive unchanged: prompt files are named by the
    SHA-256 of their bytes, and promotion preserves inbox bytes.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    if tmp.is_symlink():
        tmp.unlink()
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _screen_line_problem(obj, prev_seq, seen_seqs, lit_dir, hashes):
    """First problem of one decisions.jsonl line, or None when valid."""
    if not isinstance(obj, dict):
        return "not a JSON object"
    event = obj.get("event")
    if event not in SCREEN_EVENT_KEYS:
        return "event must be decide or promote"
    if set(obj) != set(SCREEN_EVENT_KEYS[event]):
        return "keys do not match the {0} event".format(event)
    if not _protocol_int(obj["schema_version"]) or obj["schema_version"] != 1:
        return "schema_version must be 1"
    seq = obj["seq"]
    if not _protocol_int(seq):
        return "seq must be an integer greater than {0}".format(prev_seq)
    if prev_seq == 0 and seq != 1:
        return "first seq must be 1"
    if seq <= prev_seq:
        return "seq must be an integer greater than {0}".format(prev_seq)
    if (not isinstance(obj["key"], str) or not obj["key"]
            or not isinstance(obj["ids"], dict)
            or not isinstance(obj["members"], list)):
        return "snapshot key, ids, or members malformed"
    if event == "promote":
        if obj["via"] not in ("queued", "already_queued"):
            return "via must be queued or already_queued"
        if not all(isinstance(obj[f], str) and obj[f]
                   for f in ("ref", "entry_key")):
            return "ref and entry_key must be non-empty strings"
        return None
    if obj["state"] not in SCREEN_STATES:
        return "state must be include, exclude, or ambiguous"
    if not isinstance(obj["reason"], str) or not obj["reason"].strip():
        return "reason must be a non-empty string"
    if obj["decider"] not in SCREEN_DECIDERS:
        return "decider must be human or llm"
    if obj["decider"] == "human":
        if obj["model"] is not None or obj["prompt_sha256"] is not None:
            return "human line needs null model and prompt_sha256"
    else:
        if not isinstance(obj["model"], str) or not obj["model"].strip():
            return "llm line needs a non-empty model"
        sha = obj["prompt_sha256"]
        if not isinstance(sha, str) or not SHA256_RE.match(sha):
            return "prompt_sha256 must be 64 lowercase hex"
        if sha not in hashes:
            path = confined_path(lit_dir, "screen", "prompts", sha + ".txt")
            try:
                data = path.read_bytes()
            except OSError:
                hashes[sha] = "prompt file missing: " + sha
            else:
                if hashlib.sha256(data).hexdigest() != sha:
                    hashes[sha] = "prompt file hash mismatch: " + sha
                else:
                    hashes[sha] = None
        if hashes[sha]:
            return hashes[sha]
    sup = obj["supersedes"]
    if not isinstance(sup, list) or len(sup) != len(set(
            s for s in sup if _protocol_int(s))) or not all(
            _protocol_int(s) and s in seen_seqs for s in sup):
        return "supersedes must list earlier seq numbers"
    return None


def _screen_load_log(lit_dir):
    """Read and validate screen/decisions.jsonl.

    Returns (lines, problems); lines are the valid event dicts in file
    order, problems are "line <n>: <problem>" strings. Absent file means
    an empty log.
    """
    path = confined_path(lit_dir, "screen", "decisions.jsonl")
    if not path.exists():
        return [], []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [], ["line 1: cannot read {0}: {1}".format(path, exc)]
    lines, problems, prev, seen, hashes = [], [], 0, set(), {}
    for n, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except ValueError:
            obj = None
        problem = _screen_line_problem(obj, prev, seen, lit_dir, hashes)
        if problem:
            problems.append("line {0}: {1}".format(n, problem))
            continue
        prev = obj["seq"]
        seen.add(prev)
        lines.append(obj)
    return lines, problems


def _screen_log_append(lit_dir, events):
    """Append event lines: read, append, atomic_write (search log idiom).

    ponytail: whole-file rewrite per append; switch to append-open if logs
    reach thousands of lines.
    """
    path = confined_path(lit_dir, "screen", "decisions.jsonl")
    lines = []
    if path.exists():
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    lines.extend(json.dumps(e, ensure_ascii=False, separators=(",", ":"))
                 for e in events)
    atomic_write(path, "\n".join(lines) + "\n")


def _screen_pool_ok(pool):
    if not isinstance(pool, dict) or not isinstance(pool.get("candidates"), list):
        return False
    return all(isinstance(c, dict) and isinstance(c.get("key"), str)
               and isinstance(c.get("ids"), dict)
               and isinstance(c.get("members"), list)
               for c in pool["candidates"])


def _screen_preconditions(lit_dir):
    """Shared screen preconditions in spec order.

    Returns (protocol, pool, log), or None after printing FAIL lines.
    """
    protocol, problems = load_protocol(lit_dir)
    if problems:
        for problem in problems:
            print("FAIL protocol: {0}".format(problem))
        return None
    try:
        with open(confined_path(lit_dir, "candidates.json"),
                  encoding="utf-8") as fh:
            pool = json.load(fh)
    except (OSError, ValueError):
        pool = None
    if not _screen_pool_ok(pool):
        print("FAIL candidates: no candidates.json under {0}; "
              "run --candidates".format(lit_dir))
        return None
    log, problems = _screen_load_log(lit_dir)
    if problems:
        for problem in problems:
            print("FAIL screen: {0}".format(problem))
        return None
    return protocol, pool, log


def _screen_member_ids(obj):
    return ["{0}:{1}".format(m.get("source"), m.get("native_id"))
            for m in obj.get("members") or [] if isinstance(m, dict)]


def _screen_join(cands, log):
    """Reattach log lines to pool candidates (spec Join algorithm).

    Returns {"attached": {index: [lines]}, "orphans": [line],
    "conflicts": [(line, reason, [indices])], "superseded": set(seq)}.
    """
    by_key = {}
    by_id = {"doi": {}, "openalex": {}, "arxiv": {}}
    by_member = {}
    for i, c in enumerate(cands):
        by_key.setdefault(c["key"], []).append(i)
        for field, index in by_id.items():
            value = c["ids"].get(field)
            if isinstance(value, str) and value:
                index.setdefault(value, []).append(i)
        for member in set(_screen_member_ids(c)):
            by_member.setdefault(member, []).append(i)
    attached, orphans, conflicts, superseded = {}, [], [], set()
    for line in log:
        if line["event"] == "decide":
            superseded.update(line["supersedes"])
        hits = by_key.get(line["key"], [])
        if len(hits) != 1:
            hits = []  # duplicate pool key: unmatched by the key step
        for field in ("doi", "openalex", "arxiv"):
            value = line["ids"].get(field)
            if not hits and isinstance(value, str) and value:
                hits = by_id[field].get(value, [])
        if not hits:
            found = set()
            for member in _screen_member_ids(line):
                found.update(by_member.get(member, []))
            hits = sorted(found)
        if not hits:
            orphans.append(line)
        elif len(hits) > 1:
            conflicts.append((line, "ambiguous match", hits))
        elif any(isinstance(line["ids"].get(f), str) and line["ids"].get(f)
                 and cands[hits[0]]["ids"].get(f)
                 and line["ids"].get(f) != cands[hits[0]]["ids"].get(f)
                 for f in ("doi", "openalex")):
            conflicts.append((line, "ids contradict", hits))
        else:
            attached.setdefault(hits[0], []).append(line)
    return {"attached": attached, "orphans": orphans,
            "conflicts": conflicts, "superseded": superseded}


def _screen_effective(lines, superseded):
    """(state, tier, tier_lines) from attached lines, or None when no live
    decide line. Human tier outranks LLM tier; disagreement is conflict."""
    live = [l for l in lines
            if l["event"] == "decide" and l["seq"] not in superseded]
    if not live:
        return None
    human = [l for l in live if l["decider"] == "human"]
    tier_lines = human or live
    states = set(l["state"] for l in tier_lines)
    state = states.pop() if len(states) == 1 else "conflict"
    return state, ("human" if human else "llm"), tier_lines


def _screen_audit(attached):
    """Audit counts over attached lines (spec LLM guard item 3)."""
    llm = audited = agree = 0
    pending = []
    for i, lines in attached.items():
        decides = [l for l in lines if l["event"] == "decide"]
        llm_lines = [l for l in decides if l["decider"] == "llm"]
        if not llm_lines:
            continue
        llm += 1
        first_llm = min(l["seq"] for l in llm_lines)
        later = [l for l in decides
                 if l["decider"] == "human" and l["seq"] > first_llm]
        if not later:
            pending.append(i)
            continue
        audited += 1
        human = min(later, key=lambda l: l["seq"])
        before = max((l for l in llm_lines if l["seq"] < human["seq"]),
                     key=lambda l: l["seq"])
        if before["state"] == human["state"]:
            agree += 1
    return {"llm": llm, "audited": audited, "need": _screen_need(llm),
            "agree": agree, "pending": pending}


def _screen_need(llm):
    """ceil(0.10 * llm) in exact integer arithmetic; 0 when llm is 0."""
    return (llm + 9) // 10


def _screen_view(cands, log):
    """Join plus per-candidate effective state and audit counts."""
    view = _screen_join(cands, log)
    view["effective"] = [
        _screen_effective(view["attached"].get(i, []), view["superseded"])
        for i in range(len(cands))]
    view["audit"] = _screen_audit(view["attached"])
    return view


def _screen_live_conflicts(view):
    return [c for c in view["conflicts"]
            if c[0]["seq"] not in view["superseded"]]


def _sj(value):
    return json.dumps(value, ensure_ascii=False)


def _screen_languages(lit_dir, cands):
    """index -> sorted known two-letter languages (spec language_known_only)."""
    by_source = {}
    for source in PROTOCOL_SOURCE_IDS:
        try:
            with open(confined_path(lit_dir, "search", source + ".json"),
                      encoding="utf-8") as fh:
                records = json.load(fh).get("records")
        except (OSError, ValueError, AttributeError):
            continue
        if not isinstance(records, list):
            continue
        langs = {}
        for rec in records:
            if isinstance(rec, dict) and isinstance(rec.get("language"), str):
                langs[str(rec.get("native_id"))] = rec["language"].lower()
        by_source[source] = langs
    out = []
    for c in cands:
        known = set()
        for m in c["members"]:
            if not isinstance(m, dict):
                continue
            code = by_source.get(m.get("source"), {}).get(
                str(m.get("native_id")))
            if code and PROTOCOL_LANGUAGE_RE.match(code):
                known.add(code)
        out.append(sorted(known))
    return out


def _screen_rule(candidate, langs, eligibility):
    """Structured-eligibility reason text, or None (spec rule_derived)."""
    reasons = []
    year = candidate.get("year")
    lo, hi = eligibility.get("year_from"), eligibility.get("year_to")
    if _protocol_int(year) and ((lo is not None and year < lo)
                                or (hi is not None and year > hi)):
        reasons.append("year {0} outside {1}-{2}".format(
            year, "*" if lo is None else lo, "*" if hi is None else hi))
    wanted = eligibility.get("languages") or []
    if wanted and langs and not set(langs) & set(wanted):
        reasons.append("language {0} not in {1}".format(
            ",".join(langs), ",".join(wanted)))
    return "; ".join(reasons) or None


def _screen_stale_notes(lit_dir, protocol, pool):
    notes = []
    declared = [s.get("id") for s in protocol.get("sources") or []
                if isinstance(s, dict)]
    built_at = pool.get("built_at") or ""
    for source in declared:
        try:
            with open(confined_path(lit_dir, "search", source + ".json"),
                      encoding="utf-8") as fh:
                run_at = json.load(fh).get("run_at")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(run_at, str) and run_at > built_at:
            notes.append("note: search/{0}.json newer than candidates.json; "
                         "run --candidates".format(source))
    if declared != pool.get("protocol_sources"):
        notes.append("note: protocol sources differ from candidates.json; "
                     "run --candidates")
    return notes


def _screen_key_order(cands, indices):
    return sorted(indices, key=lambda i: hashlib.sha256(
        cands[i]["key"].encode("utf-8")).hexdigest())


def _screen_print_block(name, lines, limit):
    for line in lines[:limit]:
        print(line)
    if len(lines) > limit:
        print("{0} truncated: shown={1} total={2}".format(
            name, limit, len(lines)))


def verb_screen(lit_dir, state, limit):
    """--screen: read-only queue, counts, orphans, conflicts."""
    loaded = _screen_preconditions(lit_dir)
    if loaded is None:
        return 1
    protocol, pool, log = loaded
    cands = pool["candidates"]
    elig = protocol.get("eligibility") or {}
    view = _screen_view(cands, log)
    langs = _screen_languages(lit_dir, cands)
    rules = [_screen_rule(c, langs[i], elig) for i, c in enumerate(cands)]
    states = []
    for i in range(len(cands)):
        eff = view["effective"][i]
        states.append(eff[0] if eff else ("rule" if rules[i] else "unseen"))
    print("screen pool: built_at={0} candidates={1} sources={2} logic={3}".format(
        pool.get("built_at"), len(cands),
        ",".join(str(s) for s in pool.get("protocol_sources") or []),
        elig.get("logic") or "none"))
    for field in ("include", "exclude"):
        for i, text in enumerate(elig.get(field) or []):
            print("screen {0}[{1}]: {2}".format(field, i, _sj(text)))
    lo, hi = elig.get("year_from"), elig.get("year_to")
    print("screen window: year_from={0} year_to={1} languages={2}".format(
        "none" if lo is None else lo, "none" if hi is None else hi,
        ",".join(elig.get("languages") or []) or "none"))
    print("screen states: " + " ".join(
        "{0}={1}".format(s, states.count(s)) for s in SCREEN_COUNT_STATES))
    audit = view["audit"]
    print("screen audit: llm={0} audited={1} need={2} agree={3}".format(
        audit["llm"], audit["audited"], audit["need"], audit["agree"]))
    promoted = [i for i, lines in view["attached"].items()
                if any(l["event"] == "promote" for l in lines)]
    print("screen promoted: {0} retracted={1}".format(
        len(promoted), sum(1 for i in promoted if states[i] != "include")))
    live_conflicts = _screen_live_conflicts(view)
    print("screen orphans: {0}".format(len(view["orphans"])))
    print("screen conflicts: {0}".format(len(live_conflicts)))
    for note in _screen_stale_notes(lit_dir, protocol, pool):
        print(note)
    if state == "all":
        chosen = list(range(len(cands)))
    elif state == "audit":
        chosen = _screen_key_order(cands, audit["pending"])
    else:
        chosen = [i for i in range(len(cands)) if states[i] == state]
    queue = []
    for i in chosen:
        c, eff = cands[i], view["effective"][i]
        line = "queue {0} state={1} year={2} lang={3} promote={4} title={5}".format(
            c["key"], states[i],
            "null" if c.get("year") is None else c.get("year"),
            ",".join(langs[i]) or "null", c.get("promote"), _sj(c.get("title")))
        if eff:
            line += " decider={0}".format(eff[1])
            if eff[0] != "conflict":
                line += " reason=" + _sj(eff[2][-1]["reason"])
        if rules[i]:
            line += " rule=" + _sj(rules[i])
        queue.append(line)
    _screen_print_block("queue", queue, limit)
    orphans = ["orphan seq={0} event={1} key={2} state={3} title={4}".format(
        l["seq"], l["event"], l["key"], l.get("state") or "null",
        _sj(l.get("title"))) for l in view["orphans"]]
    _screen_print_block("orphan", orphans, limit)
    conflicts = ["conflict seq={0} key={1} reason={2} matches={3}".format(
        l["seq"], l["key"], reason, ",".join(cands[h]["key"] for h in hits))
        for l, reason, hits in live_conflicts]
    for i, eff in enumerate(view["effective"]):
        if eff and eff[0] == "conflict":
            conflicts.append("conflict candidate={0} seqs={1} states={2}".format(
                cands[i]["key"], ",".join(str(l["seq"]) for l in eff[2]),
                ",".join(l["state"] for l in eff[2])))
    _screen_print_block("conflict", conflicts, limit)
    return 0


def _screen_snapshot(candidate):
    return {
        "key": candidate["key"],
        "ids": {f: candidate["ids"].get(f) for f in CANDIDATE_ID_FIELDS},
        "members": [{"source": m.get("source"), "native_id": m.get("native_id")}
                    for m in candidate["members"] if isinstance(m, dict)],
        "title": candidate.get("title"),
        "year": candidate.get("year"),
    }


def _screen_event(seq, event, candidate, **fields):
    line = {"schema_version": 1, "seq": seq, "event": event, "at": now_iso()}
    line.update(_screen_snapshot(candidate))
    line.update(fields)
    return line


def _screen_payload_problems(payload):
    """Top-level FAIL decide problems for a decide payload."""
    problems = []
    for k in payload:
        if k not in SCREEN_PAYLOAD_KEYS:
            problems.append("unknown key: {0}".format(k))
    decider = payload.get("decider")
    if decider not in SCREEN_DECIDERS:
        problems.append("decider must be human or llm")
    for field in ("model", "prompt"):
        value = payload.get(field)
        if decider == "llm" and (not isinstance(value, str) or not value.strip()):
            problems.append("{0} must be a non-empty string for llm".format(field))
        if decider == "human" and field in payload:
            problems.append("{0} not allowed for human".format(field))
    decisions = payload.get("decisions")
    if not isinstance(decisions, list) or not decisions:
        problems.append("decisions must be a non-empty array")
    return problems


def verb_screen_decide(lit_dir, file_path):
    """--screen-decide: shared preconditions, payload read, all-or-nothing
    validation, then prompt file and decide lines."""
    loaded = _screen_preconditions(lit_dir)
    if loaded is None:
        return 1
    _protocol, pool, log = loaded
    try:
        with open(file_path, encoding="utf-8") as fh:
            payload = json.load(fh)
    except (OSError, ValueError) as exc:
        print("error: cannot read payload {0}: {1}".format(file_path, exc),
              file=sys.stderr)
        return 1
    if not isinstance(payload, dict):
        print("error: cannot read payload {0}: top-level value must be an "
              "object".format(file_path), file=sys.stderr)
        return 1
    cands = pool["candidates"]
    view = _screen_view(cands, log)
    first_index = {}
    for i, c in enumerate(cands):
        first_index.setdefault(c["key"], i)
    failures = ["FAIL decide: " + p for p in _screen_payload_problems(payload)]
    decisions = payload.get("decisions")
    targets, seen = [], set()
    for n, d in enumerate(decisions if isinstance(decisions, list) else []):
        tag = "FAIL decide[{0}]: ".format(n)
        if not isinstance(d, dict):
            failures.append(tag + "decision must be an object")
            continue
        for k in d:
            if k not in SCREEN_DECISION_KEYS:
                failures.append(tag + "unknown key: {0}".format(k))
        key = d.get("key")
        index = first_index.get(key) if isinstance(key, str) else None
        if index is None:
            failures.append(tag + "key not in candidates.json: {0}".format(key))
        if d.get("state") not in SCREEN_STATES:
            failures.append(tag + "state must be include, exclude, or ambiguous")
        if not isinstance(d.get("reason"), str) or not d["reason"].strip():
            failures.append(tag + "reason must be a non-empty string")
        if isinstance(key, str) and key in seen:
            failures.append(tag + "duplicate key in payload: {0}".format(key))
        if isinstance(key, str):
            seen.add(key)
        if index is not None and payload.get("decider") == "llm" and any(
                l["event"] == "decide" and l["decider"] == "human"
                and l["seq"] not in view["superseded"]
                for l in view["attached"].get(index, []) + [
                    l for l, _reason, hits in view["conflicts"]
                    if index in hits]):
            failures.append(tag + "human decision stands: {0}".format(key))
        targets.append((index, d))
    if failures:
        for line in failures:
            print(line)
        return 1
    decider = payload["decider"]
    sha = None
    if decider == "llm":
        data = payload["prompt"].encode("utf-8")
        sha = hashlib.sha256(data).hexdigest()
        prompt_path = confined_path(lit_dir, "screen", "prompts", sha + ".txt")
        if not prompt_path.exists():
            atomic_write_bytes(prompt_path, data)
    seq = log[-1]["seq"] if log else 0
    events, named = [], set()
    for index, d in targets:
        sup = sorted(set(
            [l["seq"] for l in view["attached"].get(index, [])
             if l["event"] == "decide"]
            + [l["seq"] for l, _reason, hits in view["conflicts"]
               if index in hits]))
        named.update(sup)
        seq += 1
        events.append(_screen_event(
            seq, "decide", cands[index], state=d["state"],
            reason=d["reason"], decider=decider,
            model=payload.get("model") if decider == "llm" else None,
            prompt_sha256=sha, supersedes=sup))
    _screen_log_append(lit_dir, events)
    for e in events:
        print("decided {0}: {1} ({2})".format(e["key"], e["state"], decider))
    print("screen decide: recorded={0} superseded={1}".format(
        len(events), len(named)))
    return 0


def _screen_author(candidate):
    """Last whitespace token of the first author that, stripped of .,;,
    is two or more characters (spec inbox_entry_shape; "Smith J" gives
    Smith, "J. K." gives None)."""
    authors = candidate.get("authors")
    if not isinstance(authors, list) or not authors \
            or not isinstance(authors[0], str):
        return None
    for token in reversed(authors[0].split()):
        token = token.strip(".,;")
        if len(token) >= 2:
            return token
    return None


def _screen_entry(candidate, reason):
    sources = set(m.get("source") for m in candidate["members"]
                  if isinstance(m, dict))
    return {
        "ref": candidate["ref"],
        "title": candidate["title"],
        "author": _screen_author(candidate),
        "year": None if sources == {"arxiv"} else candidate.get("year"),
        "note": "screen include: " + reason,
        "added_at": now_iso(),
    }


def _screen_keys(candidate):
    keys = set()
    if candidate["ids"].get("openalex"):
        keys.add("wid:" + candidate["ids"]["openalex"])
    if candidate["ids"].get("doi"):
        keys.add("doi:" + candidate["ids"]["doi"])
    keys.add("title:" + fold(candidate.get("title")))
    return keys


def verb_screen_promote(lit_dir, dry_run):
    """--screen-promote: append reviewed includes to inbox.jsonl."""
    loaded = _screen_preconditions(lit_dir)
    if loaded is None:
        return 1
    _protocol, pool, log = loaded
    cands = pool["candidates"]
    view = _screen_view(cands, log)
    audit = view["audit"]
    gate_met = audit["audited"] >= audit["need"]
    papers_dir = Path(lit_dir) / "papers"
    known = corpus_keys(papers_dir) if papers_dir.exists() else set()
    queued_refs = {}
    for entry in read_inbox(lit_dir):
        if entry.get("_ref") is not None:
            queued_refs.setdefault(entry_key(entry), entry.get("ref"))
    new_entries, markers = [], []
    counts = {"queued": 0, "skipped": 0, "held": 0}
    for i, c in enumerate(cands):
        eff = view["effective"][i]
        if not eff or eff[0] != "include":
            continue
        key = c["key"]
        promotes = [l for l in view["attached"].get(i, [])
                    if l["event"] == "promote"]
        keys = _screen_keys(c)
        hit = sorted(k for k in keys if k in queued_refs)
        if promotes:
            print("skip {0}: already promoted {1}".format(
                key, promotes[-1]["ref"]))
        elif c.get("promote") == "none":
            print("skip {0}: promote=none".format(key))
        elif not c.get("title"):
            print("skip {0}: no title".format(key))
        elif eff[1] == "llm" and not gate_met:
            print("held {0}: llm include awaiting audit ({1}/{2})".format(
                key, audit["audited"], audit["need"]))
            counts["held"] += 1
            continue
        elif keys & known:
            print("skip {0}: already captured".format(key))
        elif hit:
            ref = queued_refs[hit[0]]
            print("skip {0}: already queued {1}".format(key, ref))
            markers.append((c, ref, hit[0], "already_queued"))
        else:
            entry = _screen_entry(c, eff[2][-1]["reason"])
            print("{0} {1}: {2}".format(
                "would queue" if dry_run else "queued", key, entry["ref"]))
            new_entries.append(entry)
            markers.append((c, entry["ref"],
                            entry_key(dict(entry, _ref=parse_ref(entry["ref"]))),
                            "queued"))
            counts["queued"] += 1
            continue
        counts["skipped"] += 1
    if dry_run:
        print("screen promote: would_queue={0} skipped={1} held={2} "
              "(dry run)".format(counts["queued"], counts["skipped"],
                                 counts["held"]))
        return 0
    if new_entries:
        inbox = confined_path(lit_dir, "inbox.jsonl")
        data = inbox.read_bytes() if inbox.exists() else b""
        if data and not data.endswith(b"\n"):
            data += b"\n"
        data += "".join(json.dumps(e, ensure_ascii=False) + "\n"
                        for e in new_entries).encode("utf-8")
        atomic_write_bytes(inbox, data)
    if markers:
        seq = log[-1]["seq"] if log else 0
        events = []
        for c, ref, ekey, via in markers:
            seq += 1
            events.append(_screen_event(seq, "promote", c, ref=ref,
                                        entry_key=ekey, via=via))
        _screen_log_append(lit_dir, events)
    print("screen promote: queued={0} skipped={1} held={2}".format(
        counts["queued"], counts["skipped"], counts["held"]))
    return 0


# ---------------------------------------------------------------------------
# scheme assignment: --scheme, --scheme-assign, --scheme-check (F4)
# ---------------------------------------------------------------------------
SCHEME_LOG_PATH = ("scheme", "assignments.jsonl")
SCHEME_PROMPTS_SUBDIR = ("scheme", "prompts")
SCHEME_LIST_STATES = ("unknown", "in", "out", "conflict", "audit", "all")
SCHEME_DEFAULT_LIMIT = 50
SCHEME_MAX_LIMIT = 1000
SCHEME_EVENT_KEYS = ("schema_version", "seq", "event", "at", "paper_id",
                    "labels", "reason", "decider", "model",
                    "prompt_sha256", "supersedes")
SCHEME_PAYLOAD_KEYS = ("decider", "model", "prompt", "assignments")
SCHEME_ASSIGNMENT_KEYS = ("paper_id", "labels", "reason")


def _scheme_declared_labels(protocol):
    scheme = (protocol.get("scheme") or {})
    out = []
    for label in scheme.get("labels") or []:
        if isinstance(label, str) and label.strip():
            out.append(label.strip())
    return out


def _scheme_label_map(protocol):
    """fold(stripped) -> declared label (stripped); first declared wins."""
    mapping = {}
    for label in _scheme_declared_labels(protocol):
        mapping.setdefault(fold(label), label)
    return mapping


def _scheme_line_problem(obj, prev_seq, seen_seqs, lit_dir, hashes,
                        declared):
    """First problem of one assignments.jsonl line, or None when valid."""
    if not isinstance(obj, dict):
        return "not a JSON object"
    if set(obj) != set(SCHEME_EVENT_KEYS):
        return "keys do not match the assign event"
    if not _protocol_int(obj["schema_version"]) or obj["schema_version"] != 1:
        return "schema_version must be 1"
    seq = obj["seq"]
    if not _protocol_int(seq):
        return "seq must be an integer greater than {0}".format(prev_seq)
    if prev_seq == 0 and seq != 1:
        return "first seq must be 1"
    if seq <= prev_seq:
        return "seq must be an integer greater than {0}".format(prev_seq)
    if obj.get("event") != "assign":
        return "event must be assign"
    if (not isinstance(obj["paper_id"], str)
            or not PAPER_ID_RE.match(obj["paper_id"])):
        return "paper_id must match paper id (W<digits> or LOCAL-<token>)"
    labels = obj["labels"]
    if (not isinstance(labels, list)
            or not all(isinstance(x, str) for x in labels)
            or labels != sorted(labels)
            or len(labels) != len(set(labels))
            or any(x not in declared for x in labels)):
        return "labels must be a sorted deduplicated subset of declared labels"
    if not isinstance(obj["reason"], str) or not obj["reason"].strip():
        return "reason must be a non-empty string"
    if obj["decider"] not in SCREEN_DECIDERS:
        return "decider must be human or llm"
    if obj["decider"] == "human":
        if obj["model"] is not None or obj["prompt_sha256"] is not None:
            return "human line needs null model and prompt_sha256"
    else:
        if not isinstance(obj["model"], str) or not obj["model"].strip():
            return "llm line needs a non-empty model"
        sha = obj["prompt_sha256"]
        if not isinstance(sha, str) or not SHA256_RE.match(sha):
            return "prompt_sha256 must be 64 lowercase hex"
        if sha not in hashes:
            try:
                path = confined_path(lit_dir, *SCHEME_PROMPTS_SUBDIR,
                                    sha + ".txt")
            except ValueError:
                hashes[sha] = "prompt file missing: " + sha
                path = None
            try:
                data = path.read_bytes() if path is not None else b""
            except OSError:
                hashes[sha] = "prompt file missing: " + sha
            else:
                if path is not None:
                    if hashlib.sha256(data).hexdigest() != sha:
                        hashes[sha] = "prompt file hash mismatch: " + sha
                    else:
                        hashes[sha] = None
        if hashes[sha]:
            return hashes[sha]
    sup = obj["supersedes"]
    if not isinstance(sup, list) or len(sup) != len(set(
            s for s in sup if _protocol_int(s))) or not all(
            _protocol_int(s) and s in seen_seqs for s in sup):
        return "supersedes must list earlier seq numbers"
    return None


def _scheme_load_log(lit_dir, declared):
    """Read and validate scheme/assignments.jsonl.

    Returns (lines, problems) in the `_screen_load_log` shape; declared is
    the set of declared label strings for the subset check.
    """
    path = confined_path(lit_dir, *SCHEME_LOG_PATH)
    if not path.exists():
        return [], []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [], ["line 1: cannot read {0}: {1}".format(path, exc)]
    lines, problems, prev, seen, hashes = [], [], 0, set(), {}
    by_seq = {}
    for n, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except ValueError:
            obj = None
        problem = _scheme_line_problem(obj, prev, seen, lit_dir, hashes,
                                      declared)
        if problem:
            problems.append("line {0}: {1}".format(n, problem))
            continue
        bad_sup = [old for old in obj["supersedes"]
                  if by_seq[old]["paper_id"] != obj["paper_id"]]
        if bad_sup:
            problems.append("line {0}: supersedes names a different "
                            "paper".format(n))
            continue
        prev = obj["seq"]
        seen.add(prev)
        by_seq[prev] = obj
        lines.append(obj)
    return lines, problems


def _scheme_log_append(lit_dir, events):
    """Append assign lines: read, append, atomic_write (search log idiom)."""
    path = confined_path(lit_dir, *SCHEME_LOG_PATH)
    lines = []
    if path.exists():
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    lines.extend(json.dumps(e, ensure_ascii=False, separators=(",", ":"))
                for e in events)
    atomic_write(path, "\n".join(lines) + "\n")


def _scheme_papers(lit_dir):
    """Stored-id -> record map over papers/*.json, first sorted glob wins."""
    paper_map = {}
    folder = Path(lit_dir) / "papers"
    if folder.is_dir():
        for path in sorted(folder.glob("*.json")):
            paper = _read_paper_json(path)
            if paper is not None and isinstance(
                    paper.get("id"), str) and paper["id"]:
                paper_map.setdefault(paper["id"], paper)
    return paper_map


def _scheme_preconditions(lit_dir):
    """Shared scheme preconditions in spec order.

    Returns (protocol, paper_map, log), or None after printing FAIL lines.
    """
    protocol, problems = load_protocol(lit_dir)
    if problems:
        for problem in problems:
            print("FAIL protocol: {0}".format(problem))
        return None
    paper_map = _scheme_papers(lit_dir)
    if not paper_map:
        print("FAIL scheme: no papers under {0}/papers; run --inbox or a "
             "capture verb".format(lit_dir))
        return None
    declared = set(_scheme_declared_labels(protocol))
    log, problems = _scheme_load_log(lit_dir, declared)
    if problems:
        for problem in problems:
            print("FAIL scheme: {0}".format(problem))
        return None
    return protocol, paper_map, log


def _scheme_live_lines(lines, superseded):
    return [l for l in lines if l["seq"] not in superseded]


def _scheme_effective(lines, superseded):
    """(facet, detail, tier_lines) for one paper's assign lines."""
    live = _scheme_live_lines(lines, superseded)
    if not live:
        return None
    human = [l for l in live if l["decider"] == "human"]
    tier_lines = human or live
    label_sets = set(tuple(l["labels"]) for l in tier_lines)
    if len(label_sets) != 1:
        return "conflict", {}, tier_lines
    chosen = tier_lines[-1]
    facet = "in" if chosen["labels"] else "out"
    detail = {"labels": list(chosen["labels"]),
             "decider": chosen["decider"], "reason": chosen["reason"]}
    return facet, detail, tier_lines


def _scheme_audit_pending(by_paper, superseded):
    pending = []
    for paper_id, lines in by_paper.items():
        live = _scheme_live_lines(lines, superseded)
        llm = [l for l in live if l["decider"] == "llm"]
        if not llm:
            continue
        first_llm = min(l["seq"] for l in llm)
        if not any(l["decider"] == "human" and l["seq"] > first_llm
                  for l in live):
            pending.append(paper_id)
    return sorted(pending, key=lambda p: hashlib.sha256(
        p.encode("utf-8")).hexdigest())


def _scheme_view(protocol, papers, log):
    """Derive facet per paper plus orphans, conflicts, audit pending.

    papers is a list of records (stored fields). One pure function of
    (protocol scheme, paper, log view) shared by all three verbs.
    """
    scheme = protocol.get("scheme") or {}
    superseded = set()
    by_paper = {}
    for line in log:
        superseded.update(line["supersedes"])
        by_paper.setdefault(line["paper_id"], []).append(line)
    facets = {}
    if scheme.get("id") == "user_taxonomy":
        for paper in papers:
            pid = paper["id"]
            eff = _scheme_effective(by_paper.get(pid, []), superseded)
            if eff is None:
                facets[pid] = ("unknown", {"labels": None,
                                          "decider": None,
                                          "reason": None})
            else:
                facets[pid] = (eff[0], eff[1])
        known = set(paper["id"] for paper in papers)
        orphans = [l for l in log if l["paper_id"] not in known]
        pending = _scheme_audit_pending(
            {pid: ls for pid, ls in by_paper.items() if pid in known},
            superseded)
    else:
        boundary = set(scheme.get("boundary") or [])
        for paper in papers:
            pid = paper["id"]
            topic = paper.get("primary_topic")
            tid = topic.get("id") if isinstance(topic, dict) else None
            name = topic.get("display_name") if isinstance(
                topic, dict) else None
            detail = {"topic": tid if isinstance(tid, str) else None,
                     "name": name if isinstance(name, str) else None,
                     "source": paper.get("source")}
            if not boundary or detail["topic"] is None:
                facets[pid] = ("unknown", detail)
            elif detail["topic"] in boundary:
                facets[pid] = ("in", detail)
            else:
                facets[pid] = ("out", detail)
        orphans = list(log)
        pending = []
    conflicts = sorted(pid for pid, v in facets.items()
                        if v[0] == "conflict")
    return {"facets": facets, "orphans": orphans, "conflicts": conflicts,
            "superseded": superseded, "audit_pending": pending,
            "by_paper": by_paper}


def _scheme_source_token(paper):
    src = paper.get("source")
    return src if isinstance(src, str) and src else "(none)"


def _scheme_basis_lines(protocol, papers, view):
    """Boundary, basis, by-source and circularity lines (spec honesty block)."""
    scheme = protocol.get("scheme") or {}
    scheme_id = scheme.get("id")
    boundary = scheme.get("boundary") or []
    if scheme_id == "openalex_topics":
        boundary_line = "scheme boundary: size={0} empty={1} " \
            "topic-filter=primary_topic.id".format(
                len(boundary), "true" if not boundary else "false")
        filtered = bool(boundary)
    else:
        boundary_line = "scheme boundary: size=0 empty=true topic-filter=none"
        filtered = False
    basis_line = "scheme basis: scheme_id={0} filtered-source={1} " \
        "filtered-by={2} unfiltered-sources=stored-source-values".format(
            scheme_id,
            "openalex" if filtered else "none",
            "boundary-at-search" if filtered else "none")
    counts = {}
    for paper in papers:
        token = _scheme_source_token(paper)
        seg = counts.setdefault(token, {"in": 0, "out": 0, "unknown": 0,
                                   "conflict": 0})
        seg[view["facets"][paper["id"]][0]] += 1
    segments = []
    for token in sorted(counts):
        seg = counts[token]
        text = "{0}: in={1} out={2} unknown={3}".format(
            token, seg["in"], seg["out"], seg["unknown"])
        if scheme_id == "user_taxonomy" and seg["conflict"]:
            text += " conflict={0}".format(seg["conflict"])
        segments.append(text)
    by_source = "scheme by-source: " + "; ".join(segments)
    if scheme_id == "user_taxonomy":
        circularity = "scheme circularity: NOT_RUN user_taxonomy-no-boundary; " \
            "labels are recorded judgments"
    elif filtered:
        circularity = "scheme circularity: NOT_RUN " \
            "boundary_pre_filters_openalex_pool; no corpus-wide purity claimed"
    else:
        circularity = "scheme circularity: NOT_RUN no-boundary-in-search; " \
            "no corpus-wide purity claimed"
    return [boundary_line, basis_line, by_source, circularity]


def _scheme_queue_line(scheme_id, paper, view):
    pid = paper["id"]
    facet, detail = view["facets"][pid]
    if scheme_id == "user_taxonomy":
        labels = detail.get("labels")
        return "assign {0} facet={1} labels={2} decider={3} reason={4}".format(
            pid, facet,
            _sj(labels) if labels is not None else "null",
            detail.get("decider") or "null",
            _sj(detail["reason"]) if detail.get("reason") else "null")
    return "assign {0} facet={1} topic={2} name={3} source={4}".format(
        pid, facet, _sj(detail.get("topic")), _sj(detail.get("name")),
        _scheme_source_token(paper))


def verb_scheme(lit_dir, state, limit):
    """--scheme: read-only facet queue, counts, basis and orphans."""
    loaded = _scheme_preconditions(lit_dir)
    if loaded is None:
        return 1
    protocol, paper_map, log = loaded
    papers = [paper_map[pid] for pid in sorted(paper_map)]
    scheme_id = (protocol.get("scheme") or {}).get("id")
    view = _scheme_view(protocol, papers, log)
    print("scheme: {0}".format(scheme_id))
    for line in _scheme_basis_lines(protocol, papers, view):
        print(line)
    facet_counts = {"in": 0, "out": 0, "unknown": 0, "conflict": 0}
    for facet, _detail in view["facets"].values():
        facet_counts[facet] += 1
    print("scheme facets: papers={0} in={1} out={2} unknown={3} "
          "conflict={4}".format(len(papers), facet_counts["in"],
                              facet_counts["out"],
                              facet_counts["unknown"],
                              facet_counts["conflict"]))
    print("scheme orphans: {0}".format(len(view["orphans"])))
    if state == "all":
        chosen = [p["id"] for p in papers]
    elif state == "audit":
        chosen = list(view["audit_pending"])
    else:
        chosen = [p["id"] for p in papers
                  if view["facets"][p["id"]][0] == state]
    queue = [_scheme_queue_line(scheme_id, paper_map[pid], view)
             for pid in chosen]
    _screen_print_block("queue", queue, limit)
    orphans = ["orphan seq={0} paper_id={1} labels={2}".format(
        l["seq"], l["paper_id"], _sj(l["labels"]))
        for l in view["orphans"]]
    _screen_print_block("orphan", orphans, limit)
    conflicts = []
    for pid in view["conflicts"]:
        eff = _scheme_effective(view["by_paper"].get(pid, []),
                              view["superseded"])
        tier = eff[2] if eff else []
        conflicts.append("conflict paper_id={0} seqs={1} deciders={2}".format(
            pid, ",".join(str(l["seq"]) for l in tier),
            ",".join(l["decider"] for l in tier)))
    _screen_print_block("conflict", conflicts, limit)
    return 0


def _scheme_payload_problems(payload):
    """Top-level FAIL assign problems for an assign payload."""
    problems = []
    for k in payload:
        if k not in SCHEME_PAYLOAD_KEYS:
            problems.append("unknown key: {0}".format(k))
    decider = payload.get("decider")
    if decider not in SCREEN_DECIDERS:
        problems.append("decider must be human or llm")
    for field in ("model", "prompt"):
        value = payload.get(field)
        if decider == "llm" and (not isinstance(value, str) or not value.strip()):
            problems.append("{0} must be a non-empty string for llm".format(field))
        if decider == "human" and field in payload:
            problems.append("{0} not allowed for human".format(field))
    assignments = payload.get("assignments")
    if not isinstance(assignments, list) or not assignments:
        problems.append("assignments must be a non-empty array")
    return problems


def verb_scheme_assign(lit_dir, file_path):
    """--scheme-assign: record user-taxonomy labels; refused under openalex."""
    loaded = _scheme_preconditions(lit_dir)
    if loaded is None:
        return 1
    protocol, paper_map, log = loaded
    scheme_id = (protocol.get("scheme") or {}).get("id")
    if scheme_id == "openalex_topics":
        print("FAIL assign: scheme is openalex_topics; assignments derive "
              "from stored primary_topic; edit protocol scheme boundary "
              "or switch scheme to user_taxonomy")
        return 1
    try:
        with open(file_path, encoding="utf-8") as fh:
            payload = json.load(fh)
    except (OSError, ValueError) as exc:
        print("error: cannot read payload {0}: {1}".format(file_path, exc),
              file=sys.stderr)
        return 1
    if not isinstance(payload, dict):
        print("error: cannot read payload {0}: top-level value must be an "
              "object".format(file_path), file=sys.stderr)
        return 1
    label_map = _scheme_label_map(protocol)
    papers = [paper_map[pid] for pid in sorted(paper_map)]
    view = _scheme_view(protocol, papers, log)
    failures = ["FAIL assign: " + p for p in _scheme_payload_problems(payload)]
    assignments = payload.get("assignments")
    targets, seen = [], set()
    for n, a in enumerate(assignments if isinstance(assignments, list) else []):
        tag = "FAIL assign[{0}]: ".format(n)
        if not isinstance(a, dict):
            failures.append(tag + "assignment must be an object")
            continue
        for k in a:
            if k not in SCHEME_ASSIGNMENT_KEYS:
                failures.append(tag + "unknown key: {0}".format(k))
        pid = a.get("paper_id")
        if not isinstance(pid, str) or not PAPER_ID_RE.match(pid):
            failures.append(tag + "paper_id must match paper id "
                            "(W<digits> or LOCAL-<token>)")
        elif pid not in paper_map:
            failures.append(tag + "paper not in papers/: {0}".format(pid))
        raw_labels = a.get("labels")
        canonical = []
        if not isinstance(raw_labels, list) or not all(
                isinstance(x, str) for x in raw_labels):
            failures.append(tag + "labels must be an array of strings")
        else:
            for raw in raw_labels:
                declared = label_map.get(fold(raw.strip()))
                if declared is None:
                    failures.append(tag + "unknown label: {0}".format(raw))
                elif declared in canonical:
                    failures.append(tag + "duplicate label: {0}".format(declared))
                else:
                    canonical.append(declared)
            canonical.sort()
        if not isinstance(a.get("reason"), str) or not a["reason"].strip():
            failures.append(tag + "reason must be a non-empty string")
        if isinstance(pid, str) and pid in seen:
            failures.append(tag + "duplicate paper in payload: {0}".format(pid))
        if isinstance(pid, str):
            seen.add(pid)
        if (isinstance(pid, str) and pid in paper_map
                and payload.get("decider") == "llm"):
            live = _scheme_live_lines(view["by_paper"].get(pid, []),
                                      view["superseded"])
            if any(l["decider"] == "human" for l in live):
                failures.append(tag + "human decision stands: {0}".format(pid))
        targets.append((pid, canonical, a.get("reason")))
    if failures:
        for line in failures:
            print(line)
        return 1
    decider = payload["decider"]
    sha = None
    if decider == "llm":
        data = payload["prompt"].encode("utf-8")
        sha = hashlib.sha256(data).hexdigest()
        prompt_path = confined_path(lit_dir, *SCHEME_PROMPTS_SUBDIR,
                                    sha + ".txt")
        if not prompt_path.exists():
            atomic_write_bytes(prompt_path, data)
    seq = log[-1]["seq"] if log else 0
    events, named = [], set()
    for pid, canonical, reason in targets:
        sup = sorted(l["seq"] for l in
                     _scheme_live_lines(view["by_paper"].get(pid, []),
                                        view["superseded"]))
        named.update(sup)
        seq += 1
        events.append({
            "schema_version": 1, "seq": seq, "event": "assign",
            "at": now_iso(), "paper_id": pid, "labels": canonical,
            "reason": reason, "decider": decider,
            "model": payload.get("model") if decider == "llm" else None,
            "prompt_sha256": sha, "supersedes": sup})
    _scheme_log_append(lit_dir, events)
    for e in events:
        print("assigned {0}: labels={1} ({2})".format(
            e["paper_id"], _sj(e["labels"]), decider))
    print("scheme assign: recorded={0} superseded={1}".format(
        len(events), len(named)))
    return 0


def verb_scheme_check(lit_dir):
    """--scheme-check: read-only FAIL-line validator over store and derivation."""
    loaded = _scheme_preconditions(lit_dir)
    if loaded is None:
        return 1
    protocol, paper_map, log = loaded
    papers = [paper_map[pid] for pid in sorted(paper_map)]
    scheme_id = (protocol.get("scheme") or {}).get("id")
    view = _scheme_view(protocol, papers, log)
    if scheme_id == "openalex_topics":
        for line in _scheme_basis_lines(protocol, papers, view):
            print(line)
        if log:
            for line in view["orphans"]:
                print("FAIL scheme: orphan seq={0} paper_id={1}".format(
                    line["seq"], line["paper_id"]))
            return 1
        print("scheme check: OK derived=openalex_topics stored=0")
        return 0
    problems = []
    for pid in view["conflicts"]:
        problems.append("FAIL scheme: conflict on {0}".format(pid))
    for line in view["orphans"]:
        problems.append("FAIL scheme: orphan seq={0} paper_id={1}".format(
            line["seq"], line["paper_id"]))
    if problems:
        for line in problems:
            print(line)
        return 1
    unknown = sum(1 for facet, _d in view["facets"].values()
                  if facet == "unknown")
    print("scheme check: OK papers={0} stored={1} unknown={2} "
          "orphans=0".format(len(papers), len(log), unknown))
    llm_papers = set()
    for lines in view["by_paper"].values():
        if any(l["decider"] == "llm" for l in lines):
            llm_papers.update(l["paper_id"] for l in lines)
    if llm_papers:
        print("audit: llm={0} unaudited={1}".format(
            len(llm_papers), len(view["audit_pending"])))
    return 0


VERB_FLAGS = ("doi", "openalex", "arxiv", "title", "ids", "inbox", "status", "check",
              "enrich_pending", "brief_status", "brief_check",
              "brief_write", "brief_restub", "audit", "merge", "harvest",
              "init_protocol", "protocol_check", "search", "candidates",
              "screen", "screen_decide", "screen_promote",
              "scheme", "scheme_assign", "scheme_check")


def build_parser():
    p = argparse.ArgumentParser(
        prog="lit_fetch.py",
        description="Capture OpenAlex works into a .lit corpus.")
    p.add_argument("--doi", help="capture by DOI (singleton, free)")
    p.add_argument("--openalex", help="capture by OpenAlex W-id (singleton, free)")
    p.add_argument("--arxiv", help="arXiv id; requires --title (no arXiv lookup exists)")
    p.add_argument("--title", help="verified title search; also the modifier of --arxiv")
    p.add_argument("--author", help="surname disambiguator for --title/--arxiv")
    p.add_argument("--year", help="year disambiguator for --title/--arxiv")
    p.add_argument("--ids", help='pipe-separated W-ids, e.g. "W123|W456"')
    p.add_argument("--harvest", metavar="FILE",
                   help="anchor W-id file (JSON list or pipe-separated); two-layer snowball. Ranking: pool degree desc, cited_by_count desc, year desc, W-id asc")
    p.add_argument("--dry-run", action="store_true",
                   help="with --harvest: write ranked candidates only, no .lit writes; with --search: print count lines, write nothing; with --screen-promote: print would-queue lines, write nothing")
    p.add_argument("--out", help="pool JSON path for --harvest --dry-run (default candidates.json in cwd) or --candidates (default candidates.json under --dir)")
    p.add_argument("--search", action="store_true",
                   help="run protocol-driven per-source searches; write search/<id>.json and search/log.jsonl")
    p.add_argument("--candidates", action="store_true",
                   help="merge search/<id>.json files into deduplicated candidates.json pool")
    p.add_argument("--screen", action="store_true",
                   help="screening queue and counts (read-only); see --state and --limit")
    p.add_argument("--screen-decide", action="store_true",
                   help="record screening decisions from the --file payload")
    p.add_argument("--screen-promote", action="store_true",
                   help="append reviewed includes to inbox.jsonl; --dry-run previews")
    p.add_argument("--scheme", action="store_true",
                   help="scheme assignment queue and counts (read-only); see "
                        "--state and --limit")
    p.add_argument("--scheme-assign", action="store_true",
                   help="record user-taxonomy labels from the --file payload")
    p.add_argument("--scheme-check", action="store_true",
                   help="validate scheme store and derivation (read-only)")
    p.add_argument("--state", choices=tuple(dict.fromkeys(
        SCREEN_LIST_STATES + SCHEME_LIST_STATES)), default=None,
        help="with --screen (default unseen) or --scheme (default unknown): "
             "block to list")
    p.add_argument("--source", action="append", metavar="ID", default=None,
                   help="with --search: run only this source id (repeatable)")
    p.add_argument("--limit", type=int, default=None,
                   help="with --harvest apply: max seeds write (default 300; 0 emits none); with --search: max records per source (default 200, range 1-1000); with --screen: max lines per listed block (default 50, range 1-1000); with --scheme: max lines per listed block (default 50, range 1-1000)")
    p.add_argument("--per-anchor-cap", type=int, default=HARVEST_PER_ANCHOR_CAP,
                   help="with --harvest: max citing works read per anchor (default 100)")
    p.add_argument("--inbox", action="store_true", help="triage .lit/inbox.jsonl")
    p.add_argument("--status", action="store_true", help="print corpus summary")
    p.add_argument("--check", action="store_true", help="live smoke test of endpoint forms")
    p.add_argument("--enrich-pending", action="store_true",
                   help="list briefs awaiting enrichment (pending and partial)")
    p.add_argument("--brief-status", nargs="?", const="all", metavar="W-ID",
                   help="brief counts by status and basis; optional W-id detail")
    p.add_argument("--brief-check", nargs="?", const="all", metavar="W-ID",
                   help="validate one brief or all; non-zero on invalid")
    p.add_argument("--brief-write", action="store_true",
                   help="write the brief for --id from the --file payload")
    p.add_argument("--brief-restub", action="store_true",
                   help="reset the --id brief agent shell to pending")
    p.add_argument("--audit", action="store_true",
                   help="quality gate: every brief complete, no duplicates, empty inbox")
    p.add_argument("--allow-pending", action="store_true",
                   help="with --audit: count pending brief stubs, do not fail on them")
    p.add_argument("--merge", metavar="W-ID",
                   help="fold this duplicate record into --into")
    p.add_argument("--into", metavar="W-ID", help="kept record for --merge")
    p.add_argument("--init-protocol", action="store_true",
                   help="initialize the review protocol from the --file payload")
    p.add_argument("--protocol-check", action="store_true",
                   help="validate the existing review protocol")
    p.add_argument("--id", help="W-id target of --brief-write/--brief-restub")
    p.add_argument("--file", help="payload JSON path for --brief-write, "
                                  "--init-protocol, --screen-decide, "
                                  "and --scheme-assign")
    p.add_argument("--human", action="store_true",
                   help="--brief-write also replaces the human block from the payload")
    p.add_argument("--dir", default=".lit", help="corpus root (default .lit)")
    p.add_argument("--api-key", default=os.environ.get("OPENALEX_API_KEY"),
                   help="OpenAlex API key (default env OPENALEX_API_KEY)")
    p.add_argument("--seed", action="store_true",
                   help="mark --ids records seed=true (batch override only)")
    return p


def pick_verb(args):
    if args.arxiv and not args.title:
        print("error: --arxiv requires --title (OpenAlex has no arXiv ID "
              "lookup); supply the exact title, or capture the DOI with --doi",
              file=sys.stderr)
        sys.exit(2)
    names = [n for n in VERB_FLAGS if getattr(args, n)]
    if args.arxiv and "title" in names:
        names.remove("title")   # --title is the required modifier of --arxiv
    if len(names) != 1:
        print("error: give exactly one of --doi/--openalex/--arxiv/--title/"
              "--ids/--harvest/--search/--candidates/--screen/--screen-decide/"
              "--screen-promote/--scheme/--scheme-assign/--scheme-check/"
              "--inbox/--status/--check/--enrich-pending/"
              "--brief-status/--brief-check/--brief-write/--brief-restub/"
              "--audit/--merge/--init-protocol/--protocol-check",
              file=sys.stderr)
        sys.exit(2)
    return names[0]


def validate_verb(args, verb):
    if args.state is not None and verb not in ("screen", "scheme"):
        print("error: --state needs --screen or --scheme", file=sys.stderr)
        sys.exit(2)
    if verb == "doi":
        d = bare_doi(args.doi)
        if not d or not d.startswith("10."):
            print("error: --doi expects a DOI like 10.1038/nature12373",
                  file=sys.stderr)
            sys.exit(2)
    if verb == "openalex":
        if not WID_RE.match(args.openalex.strip()):
            print("error: --openalex expects a W-id like W2741809807",
                  file=sys.stderr)
            sys.exit(2)
    if verb in ("brief_write", "brief_restub"):
        if not args.id or not PAPER_ID_RE.match(bare_wid(args.id)):
            print("error: --id expects W-id or LOCAL-id", file=sys.stderr)
            sys.exit(2)
    if verb == "merge":
        ids = (args.merge or "", args.into or "")
        if not all(PAPER_ID_RE.match(bare_wid(i)) for i in ids):
            print("error: --merge W-id or LOCAL-id needs --into W-id or LOCAL-id", file=sys.stderr)
            sys.exit(2)
    if verb == "brief_check" and args.brief_check != "all":
        if not args.brief_check or not PAPER_ID_RE.match(bare_wid(args.brief_check)):
            print("error: --brief-check expects W-id or LOCAL-id",
                  file=sys.stderr)
            sys.exit(2)
    if verb == "brief_status" and args.brief_status != "all":
        if not args.brief_status or not PAPER_ID_RE.match(bare_wid(args.brief_status)):
            print("error: --brief-status expects W-id or LOCAL-id",
                  file=sys.stderr)
            sys.exit(2)
    if verb == "brief_write" and not args.file:
        print("error: --brief-write needs --file <payload.json>", file=sys.stderr)
        sys.exit(2)
    if verb == "init_protocol" and not args.file:
        print("error: --init-protocol needs --file <payload.json>", file=sys.stderr)
        sys.exit(2)
    if verb == "search":
        if args.out is not None or args.per_anchor_cap != HARVEST_PER_ANCHOR_CAP:
            print("error: --out/--per-anchor-cap need --harvest",
                  file=sys.stderr)
            sys.exit(2)
        for sid in (args.source or []):
            if sid not in PROTOCOL_SOURCE_IDS:
                print("error: --source expects one of: "
                      + ", ".join(PROTOCOL_SOURCE_IDS), file=sys.stderr)
                sys.exit(2)
        if args.limit is not None and not 1 <= args.limit <= SEARCH_MAX_LIMIT:
            print("error: --limit for --search must be in range 1-1000",
                  file=sys.stderr)
            sys.exit(2)
    elif verb == "harvest":
        if args.source:
            print("error: --source needs --search", file=sys.stderr)
            sys.exit(2)
    elif verb in ("screen", "screen_decide", "screen_promote",
                  "scheme", "scheme_assign", "scheme_check"):
        if args.out is not None or args.per_anchor_cap != HARVEST_PER_ANCHOR_CAP:
            print("error: --out/--per-anchor-cap need --harvest",
                  file=sys.stderr)
            sys.exit(2)
        if args.source:
            print("error: --source needs --search", file=sys.stderr)
            sys.exit(2)
        if args.dry_run and verb != "screen_promote":
            print("error: --dry-run needs --harvest, --search, or "
                  "--screen-promote", file=sys.stderr)
            sys.exit(2)
        if verb == "screen":
            if args.limit is not None and not 1 <= args.limit <= SCREEN_MAX_LIMIT:
                print("error: --limit for --screen must be in range 1-1000",
                      file=sys.stderr)
                sys.exit(2)
        elif verb == "scheme":
            if args.limit is not None and not 1 <= args.limit <= SCHEME_MAX_LIMIT:
                print("error: --limit for --scheme must be in range 1-1000",
                      file=sys.stderr)
                sys.exit(2)
        elif args.limit is not None:
            print("error: --limit needs --harvest, --search, --screen, "
                  "or --scheme", file=sys.stderr)
            sys.exit(2)
        if verb == "screen_decide" and not args.file:
            print("error: --screen-decide needs --file <payload.json>",
                  file=sys.stderr)
            sys.exit(2)
        if verb == "scheme_assign" and not args.file:
            print("error: --scheme-assign needs --file <payload.json>",
                  file=sys.stderr)
            sys.exit(2)
    elif verb == "candidates":
        if args.dry_run or args.source:
            print("error: --dry-run needs --harvest, --search, or --screen-promote; "
                  "--source needs --search",
                  file=sys.stderr)
            sys.exit(2)
        if args.per_anchor_cap != HARVEST_PER_ANCHOR_CAP:
            print("error: --per-anchor-cap needs --harvest",
                  file=sys.stderr)
            sys.exit(2)
    else:
        if args.dry_run or args.out is not None or args.source:
            print("error: --dry-run/--out need --harvest, --search, or "
                  "--screen-promote; "
                  "--source needs --search",
                  file=sys.stderr)
            sys.exit(2)
        if args.per_anchor_cap != HARVEST_PER_ANCHOR_CAP:
            print("error: --dry-run/--out/--per-anchor-cap need --harvest",
                  file=sys.stderr)
            sys.exit(2)


def main(argv=None):
    args = build_parser().parse_args(argv)
    verb = pick_verb(args)
    validate_verb(args, verb)
    lit_dir = Path(args.dir)
    api_key = args.api_key or None
    run = Run()
    try:
        if verb == "doi":
            try:
                capture_identifier("doi:" + bare_doi(args.doi), False,
                                   lit_dir, api_key, run)
            except BudgetExhausted:
                raise
            except Exception as exc:
                run.fail(args.doi, str(exc) or exc.__class__.__name__)
        elif verb == "openalex":
            try:
                capture_identifier(bare_wid(args.openalex), True,
                                   lit_dir, api_key, run)
            except BudgetExhausted:
                raise
            except Exception as exc:
                run.fail(args.openalex, str(exc) or exc.__class__.__name__)
        elif verb == "arxiv":
            print("note: resolving by verified title search (arXiv id "
                  + args.arxiv + " is not an OpenAlex lookup key)")
            try:
                verb_title(args.title, args.author, args.year,
                           lit_dir, api_key, run)
            except BudgetExhausted:
                raise
            except Exception as exc:
                run.fail(args.arxiv, str(exc) or exc.__class__.__name__)
        elif verb == "title":
            try:
                verb_title(args.title, args.author, args.year,
                           lit_dir, api_key, run)
            except BudgetExhausted:
                raise
            except Exception as exc:
                run.fail(args.title, str(exc) or exc.__class__.__name__)
        elif verb == "ids":
            verb_ids(args.ids, lit_dir, api_key, args.seed, run)
        elif verb == "harvest":
            verb_harvest(args.harvest, lit_dir, api_key, run,
                         dry_run=args.dry_run, out_path=args.out,
                         limit=(HARVEST_DEFAULT_LIMIT if args.limit is None
                                else args.limit),
                         per_anchor_cap=args.per_anchor_cap)
        elif verb == "search":
            return verb_search(lit_dir, api_key, args.dry_run, args.limit,
                               args.source)
        elif verb == "candidates":
            return verb_candidates(lit_dir, args.out)
        elif verb == "screen":
            return verb_screen(lit_dir, args.state or "unseen",
                               args.limit or SCREEN_DEFAULT_LIMIT)
        elif verb == "screen_decide":
            return verb_screen_decide(lit_dir, args.file)
        elif verb == "screen_promote":
            return verb_screen_promote(lit_dir, args.dry_run)
        elif verb == "scheme":
            return verb_scheme(lit_dir, args.state or "unknown",
                               args.limit or SCHEME_DEFAULT_LIMIT)
        elif verb == "scheme_assign":
            return verb_scheme_assign(lit_dir, args.file)
        elif verb == "scheme_check":
            return verb_scheme_check(lit_dir)
        elif verb == "inbox":
            verb_inbox(lit_dir, api_key, run)
        elif verb == "status":
            return verb_status(lit_dir)
        elif verb == "check":
            return verb_check(api_key)
        elif verb == "enrich_pending":
            return verb_enrich_pending(lit_dir)
        elif verb == "brief_status":
            return verb_brief_status(lit_dir, args.brief_status)
        elif verb == "brief_check":
            return verb_brief_check(lit_dir, args.brief_check)
        elif verb == "brief_write":
            return verb_brief_write(lit_dir, args.id, args.file, args.human)
        elif verb == "brief_restub":
            return verb_brief_restub(lit_dir, args.id)
        elif verb == "audit":
            return verb_audit(lit_dir, allow_pending=args.allow_pending)
        elif verb == "merge":
            return verb_merge(lit_dir, args.merge, args.into)
        elif verb == "init_protocol":
            return verb_init_protocol(lit_dir, args.file)
        elif verb == "protocol_check":
            return verb_protocol_check(lit_dir)
    except BudgetExhausted:
        print(run.summary())
        print("budget exhausted; completed writes stand")
        return 1
    except Exception as exc:
        print(run.summary())
        print("error: " + (str(exc) or exc.__class__.__name__))
        return 1
    print(run.summary())
    return 0 if run.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
