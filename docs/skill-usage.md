<!-- Copyright (c) 2026 JG Systems Consulting Ltd. Source: https://github.com/jgsystemsconsulting/jgs-lit-memory. See LICENSE. -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Using jgs-lit-memory

## Prerequisites

- Python 3.9+ on PATH (standard library only; no pip packages).
- Network access to `api.openalex.org`. Singleton DOI and W-id lookups are
  free. Title searches, batches, and inbox triage draw on a daily budget;
  set `OPENALEX_API_KEY` for the full budget (setup:
  [The OpenAlex API key](#the-openalex-api-key)).
- A host that can load Agent Skills (`SKILL.md`). ZCode is the default
  install target. Claude Code, Copilot CLI, OpenClaw, and Codex read the
  folder natively. Gemini gets a small extension install that still includes
  `lit_fetch.py`. Cursor uses the installer transform (rule file only). See
  [other-agents.md](other-agents.md).
- A project repo you run research conversations in. The `.lit/` corpus lives
  at that repo's root and is git-tracked there.
- For review protocols (`--init-protocol`, `--protocol-check`): the `lit-capture`
  skill installed, since `lit-protocol`, `lit-screen`, and `lit-scheme` ship `SKILL.md`
  only and run the shared `lit_fetch.py` script from that install.

## Install

```bash
python install.py                 # ZCode, flat ~/.zcode/skills/lit-capture/
python install.py --dry-run       # preview, write nothing
python install.py --agent claude  # namespaced ~/.claude/skills/jgs/lit-capture/
python install.py --agent all     # every user-global agent
python install.py --list-agents
```

Restart the agent session so it discovers the skill.

## The OpenAlex API key

The script runs without a key. Singleton DOI and W-id lookups are free, and
budgeted calls (title searches, batches, inbox triage with search entries)
draw on a small keyless daily budget, with a warning printed before the first
budgeted call. A key raises the daily budget tenfold and lets you track
usage.

To get and install one:

1. Sign in at [openalex.org](https://openalex.org) (email or ORCID; the
   account is free).
2. Copy your key at [openalex.org/settings/api](https://openalex.org/settings/api).
3. Set it as an environment variable named `OPENALEX_API_KEY`:

   ```bash
   setx OPENALEX_API_KEY "<key>"    # Windows: persistent user variable; new processes only
   export OPENALEX_API_KEY="<key>"  # macOS/Linux: add the line to .bashrc or .zshrc to persist
   ```

Processes already running keep the environment they started with, so open a
new terminal or restart the agent session afterwards. Then verify:

```bash
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --check
```

`--check` smoke-tests all four endpoint forms with the key active. Your daily
usage is visible at [openalex.org/settings/usage](https://openalex.org/settings/usage).

The key is optional per project and per machine: set it once per account
where you research, and every repo running `lit_fetch.py` picks it up. It is
read from the `OPENALEX_API_KEY` environment variable or accepted by the
`--api-key` flag, and it is never written into the corpus. The key doubles as
your openalex.org sign-in credential, so treat it like a password: never
commit it, and expect rotating it (Settings, API key) to end other sessions
immediately. See [SECURITY.md](../SECURITY.md).

## Invoke / first run

The `lit-capture` skill is conversational, not a slash command. It triggers
when a paper comes up in a research conversation with enough identity to
fetch (DOI, arXiv id, OpenAlex W-id, or exact title plus author and/or year)
and looks worth keeping, or when you ask to capture, save, or file a paper.

```text
Capture this one: 10.1038/nature12373
Save that arXiv paper, 1706.03762, "Attention Is All You Need"
What do we have on citation graph bias? Check the corpus first.
```

The skill scans the conversation for identifiers, dedupes against the
corpus, then either appends JSONL lines to `.lit/inbox.jsonl` (offline
capture) or runs `lit_fetch.py` (online capture) with your consent. All
script invocations go through the installed skill folder, for example:

```bash
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --status
```

## Resolution verbs

One resolution verb per invocation.

| Invocation | Behavior |
|---|---|
| `--doi <doi>` | Singleton capture by DOI (free). seed=true, source="capture". |
| `--openalex <W-id>` | Singleton capture by W-id (free). Same write semantics. |
| `--arxiv <id> --title <t>` | No arXiv lookup exists in OpenAlex; resolves through the verified title search. Bare `--arxiv` is a usage error. |
| `--title <t> [--author <surname>] [--year <yyyy>]` | Budgeted search with client-side verification. Near-misses print as candidates and write nothing. |
| `--ids "W1\|W2\|..."` | Batch fetch, 100 per call, skips existing records. seed=false, source="fetch"; `--seed` overrides. |
| `--inbox` | Triage `.lit/inbox.jsonl`: dedupe, resolve, rewrite the queue once. Failures stay queued with their reason. |
| `--status` | Corpus summary. Read-only. |
| `--check` | Live smoke test of the four endpoint forms. |
| `--enrich-pending` | List briefs awaiting enrichment: `pending` and `partial` as JSONL rows; unreadable files are labeled `invalid`. Aliased ids are resolved to their canonical id. Read-only. |
| `--brief-status [W-id]` | Brief counts by status and basis; with an id, print that brief's JSON. Aliased ids are resolved to their canonical id. Read-only. |
| `--brief-check [W-id]` | Validate one brief or all (schema, id vs filename, claim graph, derived fields). Aliased ids are resolved to their canonical id; every file is still validated. Exit 1 when invalid. |
| `--brief-write --id <W-id> --file <payload.json> [--human]` | Validate and atomically write a brief. Replaces the `agent` block, keeps `human` unless `--human`, derives `status` and `basis`. |
| `--brief-restub --id <W-id>` | Reset the brief's agent shell and enrich stamps to pending. Keeps `human`. Creates the pending stub when none exists. |
| `--audit` | Quality gate: every paper has a ready brief with 3+ claims, open questions and a related-paper link, full-text basis when an open copy exists, no duplicate titles, empty inbox. Exit 1 on any FAIL. |
| `--merge <W-old> --into <W-kept>` | Fold a duplicate version into the kept record: alias, repoint edges, merge briefs, delete the old record. |

Common flags: `--dir <path>` (default `.lit`), `--api-key <key>` (default env
`OPENALEX_API_KEY`), `--seed`, `--author`, `--year`. Exit codes: 0 success or
already present, 1 any failure (including an invalid `--brief-check` result
or a rejected `--brief-write`), 2 usage error.

## Paper briefs

First load of a paper also creates `.lit/briefs/<W-id>.json`, a `pending`
stub the chat agent fills by draining the enrichment queue. The Python
script never calls an LLM; it stubs, lists, validates, and atomically
writes. The agent drafts brief content (overview, claims with an in-paper
`supports` / `contradicts` graph, methods, limits, why it matters) and
submits it through `--brief-write`; `status` and `basis` are derived by the
script and never taken from the payload. `human` fields are merge-only: a
normal write preserves them, and `--human` replaces them only when the user
dictated human notes this turn. After updating this repo, re-run
`python install.py` so installed skill copies pick up the new verbs.

## Corpus layout

`.lit/` lives in the project that produced it and is git-tracked there:

```
.lit/
  papers/<W-id>.json      one normalized record per paper
  briefs/<W-id>.json      analysis sidecar per paper (agent-authored, script-validated)
  graph/edges.jsonl       {"source": citing W-id, "target": cited W-id}, one per line
  graph/aliases.json      {"alias W-id": "canonical W-id"} recorded on 301 merges
  findings/<YYYY>-<slug>.md  optional human notes
  inbox.jsonl             offline capture queue
  protocol.json           review protocol when the corpus has one; see below
  search/<id>.json + log.jsonl  per-source search results and run log
  candidates.json         merged candidate pool (rebuilt each run)
  screen/decisions.jsonl  screening decisions and promote markers (append-only)
  screen/prompts/<sha256>.txt  exact LLM screening prompts, content-addressed
  scheme/assignments.jsonl   scheme assignment events under user_taxonomy (append-only)
  scheme/prompts/<sha256>.txt  exact LLM scheme prompts, content-addressed
  SKILL.md                generated corpus contract; never hand-edited
```

All writes are atomic (temp file plus `os.replace`). A crash mid-batch
leaves completed records on disk and never a half-written file. Edges are a
full-rewrite idempotent union, so the next successful run heals partial runs.

## Review protocols

`lit-protocol` sets up the review protocol for a new corpus. The file
`.lit/protocol.json` records purpose, review method, reporting
standard, declared sources, category scheme, eligibility logic, and
seed set. It is a review protocol, not a corpus-kit completeness
protocol. The skill ships `SKILL.md` only and runs the shared
`lit_fetch.py` script offline. Both verbs make no network calls.

```bash
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --protocol-check
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --init-protocol --file payload.json
```

`--init-protocol` reads an agent-written payload JSON file. It fills
absent defaults, stamps `created`, validates the whole protocol,
and writes `.lit/protocol.json`. It refuses to overwrite an existing
file. Print output on success names the file written with its method
and standard. A minimal payload needs only `purpose` and
`eligibility.include`. The systematic-first defaults map a focused
question to `systematic_review` with `PRISMA_2020`.

`--protocol-check` is read-only. It prints `OK protocol` and exits 0
when the file validates. It prints one `FAIL protocol:` line per
problem and exits 1 when the file is missing, unreadable, invalid
JSON, or fails validation. Run it before starting a new protocol to
see whether one already exists, and after every hand edit.

## Search and candidates

`--search` runs the sources declared in a valid `protocol.json` and
`--candidates` merges the per-source result files into one candidate
pool. Neither verb writes a paper record, a brief, or an inbox entry.
Run the dry run first and read the counts before any real run:

```bash
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --search --dry-run
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --search [--limit N] [--source <id>]
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --candidates [--out <path inside --dir>]
```

The dry run prints one `search <id>: count=<n> limit=<n> query="<q>"`
line per source whose count call succeeds (failing count call prints
`FAIL` instead) and writes nothing. A real run prints the
count line, then `wrote search/<id>.json: fetched=<n> dropped=<d>`
per written source. The default limit is 200 records per source and
the maximum is 1000. `--source` is repeatable and runs only that
declared source. Exit 0 means every selected source succeeded.
Exit 1 means a source printed a `FAIL` line, a named source was not
declared in `protocol.json`, or the protocol failed to load.
Bad flag shapes exit 2 and fetch and write nothing.

`--candidates` makes no network call. It reads each declared
source in protocol order from `search/<id>.json`. A missing or
unreadable result file prints
`FAIL <id>: no search results; run --search --source <id>`, that
source contributes nothing, the pool is still written, and the run
exits 1. The default pool path is `candidates.json` under `--dir`;
an `--out` path outside `--dir` exits 2. The report prints one
`candidates <id>: fetched=<n>` line per declared source, then merged,
conflicts, already captured, candidates, unmatched, promote, and
licence signal counts, then `wrote <path>`.

Each candidate carries a `promote` class (`wid`, `doi`, `title`, or
`none`) and an inbox grammar `ref` (a bare W-id, `doi:<doi>`,
`title:<title>`, or `null`). A candidate with no OpenAlex id stays
unmatched in the pool. Promote it later through the existing capture
verb for its class; F2 writes no inbox entries itself.

Two environment variables support the new sources. `CROSSREF_MAILTO`
is optional: when set, Crossref requests carry it in the `User-Agent`
headers for the polite pool and it never appears in a query string;
when unset, the run proceeds on the public pool and prints one note
line. `SEMANTIC_SCHOLAR_API_KEY` is required for Semantic Scholar:
without it the source prints
`FAIL semantic_scholar: SEMANTIC_SCHOLAR_API_KEY not set; source skipped`,
sends no request, and the run exits 1 while the other sources
continue. OpenAlex keeps using `OPENALEX_API_KEY`. Keep key values
out of `protocol.json`, result files, and the log; name keys only.

## Screening

`lit-screen` screens the candidate pool through three offline verbs.
`--screen` is read-only: it prints the pool line, the protocol
include and exclude entries as JSON strings, the year and language
window, the six state counts (unseen, rule, include, exclude,
ambiguous, conflict), the audit counts, the promoted count, the
orphan and conflict counts, any stale-pool `note:` lines, then the
queue block for `--state` (default `unseen`, plus `audit` and `all`)
capped by `--limit` (default 50), orphan lines, and conflict lines.

```bash
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --screen [--state S] [--limit N]
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --screen-decide --file payload.json
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --screen-promote [--dry-run]
```

Decisions live in `screen/decisions.jsonl` under the corpus, an
append-only log of `decide` and `promote` events. Every line carries
an identity snapshot (key, the six ids, member sources and native
ids, title, year), so `--screen` reattaches lines to the current
pool by key, then DOI, then W-id, then arXiv id, then member id. A
line that matches nothing is an orphan; a line that matches two
candidates or contradicts its match on DOI or W-id is a conflict,
attached to nothing. `candidates.json` is never written by a screen
verb.

A decide payload is closed: `decider`, plus `model` and `prompt`
required for `llm` and forbidden for `human`, plus a non-empty
`decisions` array of `{key, state, reason}`. An LLM prompt is stored
once at `screen/prompts/<sha256>.txt` and every LLM line carries the
hash; a missing or tampered prompt file fails every screen verb. An
LLM batch on a candidate with a live human line fails whole (`human
decision stands`). A new decision supersedes the earlier attached
lines for its candidate, which resolves conflicts.

Promotion sends effective `include` candidates to `inbox.jsonl` in
pool order. Skips name their reason: already promoted, `promote=none`
(never written), no title (never written), LLM-tier include held
while the audit gate is unmet, already captured in `papers/`, and
already queued in the inbox (which writes only the marker). Need is
`ceil(0.10 * llm)` for the audit gate. Entries carry `ref`, `title`,
`author`, `year`, `note`, and `added_at`; the year is null when every
member came from arXiv. `--dry-run` prints `would queue` lines and
writes nothing. Decisions changed after promotion do not retract the
inbox entry; `--screen` counts them as retracted.

## Scheme assignment

`lit-scheme` assigns each captured paper a facet under the one scheme the
protocol declares, through three verbs that make no network call and no
LLM call. `--scheme` is read-only: it prints the scheme id, the basis,
boundary, by-source, facets, and circularity lines, then the chosen queue
block (default `unknown`, plus `in`, `out`, `conflict`, `audit`, and `all`
under `--state`, capped by `--limit`), orphan lines, and conflict lines.
`--scheme-check` is read-only: it prints `scheme check: OK` or one `FAIL scheme:`
line per problem. `--scheme-assign --file` is the only write: it records
assignments under `user_taxonomy` only and refuses under `openalex_topics`.

```bash
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --scheme [--state S] [--limit N]
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --scheme-assign --file payload.json
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --scheme-check
```

Derivation and store differ by scheme. Under `openalex_topics` the facet
derives at read time from the stored `primary_topic` id against the declared
boundary: in-boundary is `in`, a non-empty boundary with an out-of-boundary
id is `out`, and a null or missing topic or an empty boundary is `unknown`,
never `out`. Nothing is persisted, so a protocol boundary edit takes effect
on the next read. Under `user_taxonomy` the facet comes from the live
assignment store: `scheme/assignments.jsonl` holds append-only `assign`
events, and every LLM prompt sits at `scheme/prompts/<sha256>.txt`, named by
the SHA-256 of its exact bytes, with the hash carried on the event line.
An empty `labels` list is an explicit `out`; no live line is `unknown`;
same-tier live lines that disagree are `conflict`. A new line supersedes
earlier lines for its paper, a live `human` line outranks every LLM line,
and lines naming papers not in `papers/` list as orphans on both read-only
verbs. Assignment never lands in `papers/*.json`, briefs, the graph,
`candidates.json`, or `protocol.json`.

The circularity account is printed verbatim on `--scheme`. Under a nonempty
`openalex_topics` boundary it reads `scheme circularity: NOT_RUN boundary_pre_filters_openalex_pool; no corpus-wide purity claimed`, because
the boundary already filtered the OpenAlex pool at search time. Under
`user_taxonomy` it reads `scheme circularity: NOT_RUN user_taxonomy-no-boundary; labels are recorded judgments`.

## Limits

- Abstracts come only from `abstract_inverted_index`, are null on roughly 40
  to 55 percent of works, and keep their trailing junk verbatim. The corpus
  is for identity, graph, and retrieval, not full text.
- `referenced_works` is lossy relative to printed reference lists; the graph
  is biased toward DOI-matchable citations.
- OpenAlex metadata is CC0. Reconstructed abstracts are for local corpus
  use.

Skill index: [SKILLS.md](../SKILLS.md).
