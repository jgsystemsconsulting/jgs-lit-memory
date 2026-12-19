<!-- Copyright (c) 2026 JG Systems Consulting Ltd. Source: https://github.com/jgsystemsconsulting/jgs-lit-memory. See LICENSE. -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Changelog

Single-source history for jgs-lit-memory. Tags are three-component semver
(`vMAJOR.MINOR.PATCH`).

## [Unreleased]

- New scheme assignment verbs and `lit-scheme` skill (F4). `--scheme` derives
  each captured paper's facet read-only and prints the search-basis and
  circularity account; `--scheme-assign --file` records `user_taxonomy` labels in
  `scheme/assignments.jsonl` with LLM prompts content-addressed under
  `scheme/prompts/`; `--scheme-check` validates the store and derivation
  read-only. Under `openalex_topics` assignment derives from stored
  `primary_topic` against the declared boundary and writes nothing. No network
  call, no LLM call, and no circularity check: the script prints `NOT_RUN` and
  claims no corpus-wide purity. Skill count surfaces move 3 to 4. No version bump.

- New screening verbs and `lit-screen` skill. `--screen` prints the
  screening queue and counts read-only; `--screen-decide --file`
  records include, exclude, and ambiguous decisions with reasons in
  `screen/decisions.jsonl` (append-only, joined to the current pool
  by identifier snapshot so decisions survive rebuilds);
  `--screen-promote [--dry-run]` appends reviewed includes to
  `inbox.jsonl` and writes promote markers. LLM decisions require a
  model and the exact prompt (stored content-addressed under
  `screen/prompts/`), never override a human decision, and promote
  only after a 10% human audit sample in SHA-256 key order.
  `lit-screen` ships `SKILL.md` only and runs the shared script.
  Skill count surfaces move from 2 to 3. No version bump.
- New `--search` and `--candidates` verbs in `lit_fetch.py`.
  `--search` runs the sources declared in a valid `protocol.json`,
  prints one count line per source, and writes `search/<id>.json`
  plus one append to `search/log.jsonl` per real source run; the
  `--dry-run` form writes nothing and the default limit is 200 per
  source (maximum 1000). `--candidates` merges the result files into
  `candidates.json` under `--dir` with per-source counts, merged,
  conflict, already captured, unmatched, promote, and licence signal
  counts, and a `promote` class with an inbox grammar `ref` per
  candidate. Neither verb writes paper records, briefs, or inbox
  entries. `CROSSREF_MAILTO` feeds the Crossref polite pool address
  and `SEMANTIC_SCHOLAR_API_KEY` is required for Semantic Scholar,
  which sends no request without it. Docs sync in
  `skills/lit-capture/SKILL.md`, `skills/lit-protocol/SKILL.md`,
  `docs/skill-usage.md`, and `docs/data-architecture.md`.
  No version bump.
- New `lit-protocol` skill. It sets up one machine-readable review
  protocol (`.lit/protocol.json`) per corpus before capture begins.
  The skill ships `SKILL.md` only and runs the shared `lit_fetch.py`
  verbs `--init-protocol` and `--protocol-check` offline.
  `--init-protocol` fills defaults, stamps `created`, validates, and
  refuses to overwrite an existing file. `--protocol-check` prints
  `OK protocol` or one `FAIL protocol:` line per problem. Docs sync
  in `SKILLS.md`, `README.md`, `docs/skill-usage.md`, and
  `docs/data-architecture.md`. No version bump.

## [1.4.0] - 2026-12-11

- `--brief-restub` creates the pending stub when the paper exists and the
  brief does not: a lost brief file has a documented repair path.
- Brief inventories resolve alias ids to canonical ids before counting:
  `--enrich-pending`, `--brief-status`, `--brief-check` walk the full
  alias-resolved inventory; generated index and `--status` counts agree.
- `--audit` survives type-confused briefs (non-object agent, non-list
  claims or `related_in_corpus`) and stray non-W-id paper file names:
  named FAIL lines and the loop completes; corrupt or id-less paper JSON
  no longer breaks `--inbox` dedupe.
- Brief validation rejects non-string or blank `supports`/`contradicts`
  claim-link elements: each element must be a non-empty string.
- `fold()` keeps Unicode letters and digits (NFKD accent strip, casefold),
  so titles with Greek letters or CJK no longer collide in title
  verification and inbox dedupe; `Café` still matches `cafe`.
- `atomic_write` refuses a planted `<name>.tmp` symlink, closing the last
  write-confinement gap; graph, index, inbox, and `ensure_corpus` writes
  already ran through `confined_path`.
- Corrupt graph files fail cleanly: unreadable or malformed
  `graph/edges.jsonl` and `graph/aliases.json` raise a `RuntimeError`
  naming the file, instead of a raw decode traceback.
- `--merge` errors split same-id, missing old, missing kept; reverse alias
  cycles refused; briefs merge before alias save so a corrupt brief aborts
  cleanly; bystander `related_in_corpus` rewritten to the kept id, keeper
  self-links scrubbed.
- `--brief-write` names the paper record when it is unreadable.
- Malformed OpenAlex responses no longer abort a capture run: type-confused
  work fields and malformed list envelopes (`results` missing, null or
  non-list, non-object rows) are skipped or reported per id, later chunks
  still run, and the index still regenerates. Garbage `referenced_works`
  entries are filtered to valid W-ids.
- Install: dangling `--link` symlinks replaced on reinstall; Windows
  `install.ps1` prefers `python` over the Store-stub `python3` alias.
- CI: smoke tests the Cursor `.mdc` transform; offline suite runs on
  Windows.
- Docs: README and site verb tables carry alias resolution and restub stub
  creation; site gains an OpenClaw agent cell and a mobile overflow fix.

## [1.3.0] - 2026-11-03

- `--audit` quality gate. A paper passes with a ready brief holding at least
  three claims, an open question and a related-paper link. Abstract basis
  passes only when no open-access copy exists and the notes say why. Duplicate
  titles and a non-empty inbox fail the gate.
- `--merge <W-old> --into <W-kept>` folds a duplicate version into one record
  and repoints edges. Briefs mtime-merge on fold: the newer file's agent
  block wins, non-empty human notes from both sides survive except where
  they conflict (an exact conflict keeps the newer file's value).
- `--audit` also fails related-paper links that point at the paper itself
  or at a record not in the corpus.
- A listed open-access copy that fails to download passes the gate when the
  notes start with `fulltext-unavailable:`, so records keep their `oa_url`.
- `LOCAL-*` ids work in `--brief-write`, `--brief-check` and
  `related_in_corpus`, for standards and regulations without an OpenAlex work.
- Self-citation edges are dropped on write.

## [1.2.1] - 2026-09-22

Gemini installs now run. The extension destination gains `lit_fetch.py`
beside `SKILL.md`, the install docs state per-host reality, and CI fails if
the script ever drops out of the Gemini path again. Brief checking gets
harder to fool and the marketplace blurbs match what ships.

- `install_gemini` copies `lit_fetch.py` into the extension dest, so
  `--agent gemini` and `--agent all` produce a runnable extension
  (`GEMINI.md`, `SKILL.md`, `gemini-extension.json`, `lit_fetch.py`)
- README, `docs/other-agents.md`, and `docs/skill-usage.md` now describe
  native whole-folder, Gemini four-file extension, and Cursor rule-only
  installs, including the installed Gemini script path
- CI packaging smoke asserts the four-file Gemini layout under
  `.tmp-install-check-gemini/jgs-lit-capture/`
- `--brief-check` fails when a brief's `id` does not equal its
  `briefs/<stem>.json` filename; the comparison uses the file stem, never
  the alias-resolved label, and single-mode lookup uppercases the resolved
  id; `docs/skill-usage.md` names the new check
- SKILLS.md index row and the five plugin/marketplace descriptions name the
  three-layer corpus (records, citation edges, analysis briefs)

## [1.2.0] - 2026-09-22

OpenAlex-unavailable fallback. The lit-capture skill now prescribes what to
do when OpenAlex is unreachable, rate-limited, or out of budget: diagnose
with `--check`, suggest a free OpenAlex API key, and fetch the paper
directly from the open web until OpenAlex answers again. Corpus identity
stays intact: no invented W-ids, offline inbox queue in the meantime,
idempotent re-run on recovery.

- New "When OpenAlex is unavailable" section in the lit-capture skill:
  `--check` diagnosis, API-key suggestion, direct web fallback (arXiv PDF,
  arXiv Atom metadata, DOI landing page, Crossref), offline inbox queue
  instead of hand-written records, `--inbox` plus `--enrich-pending` on
  recovery
- Favicon: the landing page ships `docs/favicon.svg` (three-layer mark on a
  paper badge) linked from the page head, replacing the empty `data:` stub.
  Meets `RR-B-20` as of release-repo-standard 1.15
- lit_fetch stops inbox and title runs when a response carries
  `x-ratelimit-remaining: 0`; completed writes stand, remaining work fails
  with a budget reason
- lit_fetch redacts the `api_key` query value in BackoffExhausted messages,
  so failure text is safe to print and store in the corpus
- Docs: README mirrors the reader contract, the landing page leads with the
  three-layer product (verb table, limits), skill-usage gains an OpenAlex
  API key setup section; maintainer-only trees (docs/superpowers, .zcode)
  are gitignored

## [1.1.0] - 2026-09-18

Paper analysis-brief sidecars. On first successful paper write, the corpus
gains a `pending` brief at `.lit/briefs/<W-id>.json`. The chat agent drains
the enrichment queue and submits validated JSON; the script owns stubs,
validation, stamps, and derived `status` / `basis`. No LLM calls in Python.

- Brief schema, presence rules, stub factory, and script-derived `status` /
  `basis` (stdlib only, single-file `lit_fetch.py`)
- Claim and brief-level validation with atomic writes; failed writes leave
  the previous brief untouched
- Automatic pending stub on first paper write; stub failure surfaces without
  undoing the paper record
- Alias remap for briefs on both 301 merge sites
- Read verbs: `--enrich-pending`, `--brief-status`, `--brief-check`
- Write verbs: `--brief-write`, `--brief-restub`, `--human` (merge-only human
  block unless `--human`)
- Skill procedure and usage docs for the enrichment loop

## [1.0.0] - 2026-09-17

First public release. `lit_fetch.py` captures scholarly papers from OpenAlex
into a per-project `.lit/` corpus, driven by the `lit-capture` skill from
research conversations.

- One normalized JSON record per paper (`papers/<W-id>.json`), citation edges
  between them (`graph/edges.jsonl`), alias remap for merged works, optional
  findings notes, and an offline capture inbox
- Resolution verbs: DOI, OpenAlex W-id, arXiv id through verified title
  search, budgeted title search with client-side verification, batch fetch
  (100 per call), inbox triage, corpus status, endpoint smoke check
- Atomic corpus writes (temp file plus `os.replace`); a crash mid-batch
  leaves completed records and no half-written files; edges are an idempotent
  full-rewrite union that heals partial runs
- OpenAlex budget guard with exponential backoff and keyless daily-budget
  warnings; singleton DOI and W-id lookups are free
- Offline test suite (stdlib only, network faked)
- Release Repo Standard (Base + RR-S): LICENSE, SECURITY.md, installers,
  host manifests, GitHub Pages landing page, CI integrity gate
- Licence-enquiry page linked from the landing page, README, and GitHub
  Release notes
- Paste-ready agent install prompt in the README
