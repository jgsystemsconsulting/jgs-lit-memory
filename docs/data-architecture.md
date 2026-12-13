<!-- Copyright (c) 2026 JG Systems Consulting Ltd. Source: https://github.com/jgsystemsconsulting/jgs-lit-memory. See LICENSE. -->
<!-- SPDX-License-Identifier: MIT -->

# Data architecture: what the skills create, and why

`lit_fetch.py` turns a paper mentioned in a conversation into files in a
per-project `.lit/` corpus, git-tracked in that project. No database, no
server, no pip packages. A reader who knows only this page can answer four
questions: what files exist, what fields they carry, how the files join, and
why each choice was made.

For the day-to-day procedure, read `skills/lit-capture/SKILL.md`. For
install and usage, read the [README](../README.md). This page covers the data
model only.

## The sixty-second version

Three layers, one directory each:

- **Papers** (`papers/<W-id>.json`): one normalized record per paper. Answers
  "do we have it?" without touching the network.
- **Graph** (`graph/edges.jsonl`): one line per citation, `source` cites
  `target`. Answers "who cites whom?" and shows which cited works have no
  record yet.
- **Briefs** (`briefs/<W-id>.json`): one analysis sidecar per paper, holding
  claims, methods, limits, and why the paper matters to the project. Answers
  the questions the first two layers cannot.

Two queue files feed the layers. `inbox.jsonl` holds papers named while
offline. Every successful write regenerates `.lit/SKILL.md`, the corpus
contract a fresh agent session reads first. `findings/` holds optional human
notes.

```text
.lit/
  papers/<W-id>.json          one normalized record per paper
  briefs/<W-id>.json          analysis sidecar per paper
  graph/edges.jsonl           {"source": ..., "target": ...} per line
  graph/aliases.json          {"old W-id": "canonical W-id"} after merges
  findings/<YYYY>-<slug>.md   optional human notes
  inbox.jsonl                 offline capture queue
  SKILL.md                    generated corpus contract; never hand-edit
```

## How the layers join

```mermaid
erDiagram
    PAPER ||--|| BRIEF : "id = filename stem"
    PAPER ||--o{ EDGE : "source cites target"
    PAPER }o--o{ PAPER : "referenced_works (raw, lossy)"
    INBOX }o--o| PAPER : "ref resolves to W-id"
    BRIEF }o--o{ PAPER : "agent.related_in_corpus"
```

Edges carry one extra class of node. A cited W-id with no paper record is a
boundary node: it appears as an edge endpoint only, with no placeholder file.
Fetching that W-id later promotes it to a full record, and the endpoint stays
the same string. Counts in `.lit/SKILL.md` report boundary nodes separately,
so a reader can see how much of the graph is promoted and how much is not.

A merge (`--merge <old> --into <new>`) folds a duplicate version into the
kept record. The script records the alias in `graph/aliases.json`, repoints
every edge endpoint and every `related_in_corpus` link to the canonical id,
merges the two briefs, deletes the old paper and brief files, and rewrites
the graph by full union. Alias lookup follows chains, so an id recorded twice
still resolves in one step at read time.

## Paper records: `papers/<W-id>.json`

One file per paper, written by `normalize_work()` in
`skills/lit-capture/lit_fetch.py`. The record id is the bare OpenAlex W-id,
and the file name is that id plus `.json`. The id is checked against
`^W\d+$` before any write, so a malformed payload fails loudly instead of
landing a stray file.

| Field | Source in the OpenAlex payload | Rule |
|---|---|---|
| `id` | `id` | Bare W-id, checked. Always equals the file name. |
| `doi` | `doi` | Bare DOI, lowercase, `https://doi.org/` prefix stripped. Null when absent. |
| `display_name` | `display_name` | Title, passed through, nullable. |
| `publication_date` | `publication_date` | Passed through, nullable. |
| `publication_year` | `publication_year` | Passed through, nullable. |
| `cited_by_count` | `cited_by_count` | Passed through, nullable. |
| `authors` | `authorships[].author.display_name` | Display names only; empty entries dropped. |
| `topics` | `topics[].display_name` | Topic names only. |
| `keywords` | `keywords[]` | Keyword names; non-object and blank entries dropped. |
| `primary_topic` | `primary_topic` | `{id, display_name}` with a bare topic id, or null when both parts are absent. |
| `oa_url` | `open_access.oa_url` | Open-access copy URL, or null. |
| `venue` | `primary_location.source.display_name` | Journal or source name, or null. |
| `referenced_works` | `referenced_works` | Cited W-ids, filtered to `^W\d+$`. Raw material for the graph layer. |
| `seed` | caller | True for capture, title search, and harvest; false for batch `--ids` unless `--seed` is passed. |
| `captured_at` | script | ISO 8601 UTC stamp, set at write time. |
| `source` | caller | One of `capture`, `fetch`, `harvest`. Says which verb wrote the record. |
| `abstract` | `abstract_inverted_index` | Reconstructed by joining the inverted index word for word, junk included. Null on roughly 40 to 55 percent of works. |

Two rules govern the whole layer. An existing record is never rewritten:
capture skips a paper already on disk, so a re-fetch cannot silently replace
the version a project has been citing. The record stores only what OpenAlex
returned, normalized to bare ids and plain names, because the corpus must
stay readable by eye and by `grep` with no tooling running.

Known gap, stated plainly: `PAPER_ID_RE` also accepts `LOCAL-<token>` ids,
and edges, briefs, and merges will carry them. Nothing in the script mints a
`LOCAL-` record today; `normalize_work()` requires a `W\d+` id. Local or
preprint-only papers therefore enter the corpus by hand at present, and the
readers above already handle them.

## Briefs: `briefs/<W-id>.json`

A brief is the analysis sidecar for one paper: what the paper claims, how it
tested those claims, where it is limited, and why it matters here. The split
between the script and the agent is the design. The agent authors content.
The script owns the schema, the stamps, and the derived fields, and it never
calls a language model. `validate_brief()` re-derives `status` and `basis`
from content on every check, so a hand-edited file cannot fake a ready brief.

Top-level fields:

| Field | Owner | Rule |
|---|---|---|
| `id` | script | Paper W-id. Equals the file name. |
| `schema_version` | script | `1` (`BRIEF_SCHEMA_VERSION`). |
| `status` | derived | `pending`, `partial`, or `ready`. `stale` is reserved and v1 never writes it. Stored values are ignored on validation; the value is recomputed from the agent block. |
| `basis` | derived | `none`, `abstract`, `fulltext`, or `mixed`. Derived from agent claims only. |
| `enriched_at` | script | ISO stamp of the last successful write, or null on a stub. |
| `enrichment_source` | script | `agent`, `mixed` when `--human` was passed, or null on a stub. |
| `paper_captured_at` | script | Copied from the paper record at write time. A mismatch flags a brief written against an older capture. |
| `agent` | agent | Replaced in full on every `--brief-write`. |
| `human` | human, via script | Merge-only: kept across agent writes unless `--human` replaces it. Null text fields mean "not dictated by the user". |

The agent block carries `overview`, `methods_tests`, `limits`,
`why_it_matters`, and `notes` as strings (empty string on a fresh stub),
plus three lists: `claims`, `related_in_corpus`, and `open_questions`. The
human block carries the same text fields and the same claim and question
lists, defaulting to null or empty. On merge of two briefs, the newer file's
agent block wins, and non-empty human fields from the losing file fill empty
slots in the winner, so dictated content is never dropped.

Each claim is an object with required `id`, `text`, `type`, `confidence`,
and `basis`. The enums are closed: type is one of `contribution`, `finding`,
`method`, `limit`, `assumption`, `other`; confidence is `low`, `med`, or
`high`; basis is `abstract`, `fulltext`, or `human`. `support`, `page`, and
`section` are optional strings or null. `supports` and `contradicts` are
optional arrays of claim ids, and every target must exist in the union of
agent and human claim ids. Claim ids are unique across that union.

Derivation rules, closed functions in the script:

- `status` is `pending` when the agent block is empty. It is `ready` when
  the overview is present, at least one claim has text, `methods_tests`,
  `limits`, and `why_it_matters` are present, every present claim passes the
  enums, and every `supports`/`contradicts` target exists. Anything else
  non-empty is `partial`.
- `basis` follows the agent claims: none gives `none`, all abstract gives
  `abstract`, all fulltext gives `fulltext`, anything mixed gives `mixed`.

Lifecycle: capturing a paper creates a pending stub (`new_brief()` via
`ensure_brief_stub()`). The agent drains the queue with `--enrich-pending`,
authors a payload, and writes it with `--brief-write`. Validation runs
before the write; on failure the previous file stays on disk untouched.
`--brief-restub` resets the agent shell to pending and keeps the human
block. `--audit` is the quality gate over the whole corpus: every paper has
a ready brief, claims and open questions present, a related-paper link
recorded, no duplicate titles, and an empty inbox.

## Graph: `graph/edges.jsonl` and `graph/aliases.json`

Each line of `edges.jsonl` is one object with exactly two keys, `source` and
`target`, where source cites target. Extra keys on input are stripped. Both
endpoints must match the paper id pattern. The set is a union with duplicates
removed and self-loops dropped, rewritten in full on every capture, so a run
interrupted mid-batch heals on the next successful run. Edges are derived
from each record's `referenced_works` at write time; the paper file stays
the source of truth and the graph is a rebuildable index over it.

`aliases.json` is a flat map of superseded id to canonical id, written by
`--merge`. Readers resolve through it, following chains with a cycle guard,
so old W-ids in notes and briefs keep working after a fold.

## Inbox: `inbox.jsonl`

The inbox is the offline queue. Each line is one entry whose `ref` field
takes one of four forms: `doi:<doi>`, a bare `W<digits>` W-id, `arxiv:<id>`,
or `title:<title>`. `title` is required for the arXiv and title forms to
resolve, because OpenAlex has no arXiv lookup; the script verifies the
title match client-side and writes nothing on a near miss. Optional `author`
and `year` narrow a title search. `note` and `added_at` are operator
convention from the skill procedure; the script does not read them.

Triage (`--inbox`) parses every line, drops entries already in the corpus or
duplicated in the queue, resolves the rest, and rewrites the file once,
keeping only the failures, each with a `last_error` reason. Lines too
malformed to parse are kept raw as their own `ref`. If the API budget runs
out mid-triage, the rewrite never happens and the whole queue stays intact.

## Findings and the generated index

`findings/<YYYY>-<slug>.md` files are optional human diary notes. The script
only creates the empty directory; it never reads or writes a finding. The
skill procedure (`skills/lit-capture/SKILL.md`) fixes the shape: a `# title`
heading, then bullet lines naming a W-id, a capture date and reason, and a
claim worth remembering. No frontmatter.

`.lit/SKILL.md` is generated, never hand-edited. It carries the corpus
counts, the facets (primary topic, keywords, decade, source, seed), query
recipes for Git Bash, and the graph-bias caveats. It regenerates after a
capture, a merge, a brief write, or a brief restub. To change what it says,
edit `INDEX_TEMPLATE` in `lit_fetch.py`; editing a generated copy is lost on
the next write.

## Why it is built this way

| Choice | Reason | Enforced by |
|---|---|---|
| Plain files in the project, git-tracked | The corpus travels with the work, diffs in review, and needs no service to read. `grep` is the query engine. | Layout; `.lit/` in the consuming repo |
| Id equals file name | A record is findable by listing one directory. No index lookup stands between a W-id and its file. | `checked_id()`, `paper_path()`, `brief_path()` |
| Existing paper records never rewritten | A capture cannot silently change the record a project already cites. Duplicates fold through `--merge` instead. | Skip-if-exists on write |
| Atomic writes, temp file plus `os.replace` | A crash mid-batch leaves completed records and never a half-written file. A symlink at the temp path is refused. | `atomic_write()` |
| Script owns validation and stamps, never calls a model | Content and bookkeeping stay separate. The agent writes prose; the script decides whether the result is a valid brief and stamps when. | `validate_brief()`, `verb_brief_write()` |
| `status` and `basis` derived, never trusted from payload | A hand edit cannot promote a stub to ready. The stored field is a cache of the derivation, useful for counting. | `derive_status()`, `derive_basis()` |
| Human block merge-only | User-dictated text survives re-enrichment by an agent. Only an explicit `--human` write replaces it. | `verb_brief_write()`, `remap_brief()` |
| Graph as rebuildable union over `referenced_works` | The paper files are the source of truth. A damaged or partial graph heals by rewriting the union. | `write_edges()` |
| Boundary nodes with no placeholder record | The graph shows citations to works not yet captured, without inventing records nobody fetched. | Edge endpoints minus paper stems |
| Inbox rewrite keeps failures only | Triage is idempotent. Re-running it after a network or budget failure resumes from the intact queue. | `verb_inbox()` |

## Limits to keep in mind

- Abstracts reconstruct from `abstract_inverted_index` only. They are null
  on roughly 40 to 55 percent of works, and trailing junk is kept as
  returned. The corpus supports identity, graph, and retrieval work, not
  reading full text.
- `referenced_works` is lossy against printed reference lists, because
  OpenAlex matches references by DOI. Treat the graph as biased toward
  DOI-matchable citations, not authoritative.
- OpenAlex metadata is CC0. Reconstructed abstracts are for local corpus
  use; do not redistribute them.
- Without an API key, budgeted calls draw on a small keyless daily budget.
  Singleton DOI and W-id lookups are free.
- `LOCAL-` ids are accepted by readers and merges but minted by nothing.
  See the gap note under paper records.

## Where to go next

- Run the capture and brief procedure: `skills/lit-capture/SKILL.md`.
- Invoke and install detail: [docs/skill-usage.md](skill-usage.md).
- Why the corpus exists at all: the [README](../README.md).
- Companion site with the same pitch at public depth:
  [index.html](index.html).
- Planned full-text populate workflow (design spec, not yet built):
  `docs/superpowers/specs/2026-12-12-fulltext-populate-workflow-design.md`
  in the jgs-lit-memory repo. It adds a gitignored `.lit/fulltext/`
  sidecar and a `--fulltext` verb; this page gains a matching section when
  that lands.
