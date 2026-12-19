<!-- Copyright (c) 2026 JG Systems Consulting Ltd. Source: https://github.com/jgsystemsconsulting/jgs-lit-memory. See LICENSE. -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# jgs-lit-memory

<p align="center">
  <img src="https://img.shields.io/badge/licence-MPL--2.0-blue" alt="Licence: MPL-2.0">
  <img src="https://img.shields.io/badge/version-1.4.0-green" alt="Version 1.4.0">
  <img src="https://img.shields.io/badge/skills-4-blueviolet" alt="4 skills">
  <img src="https://img.shields.io/badge/tested%20with-ZCode-8A2BE2" alt="Tested with ZCode">
  <img src="https://img.shields.io/badge/tested%20with-Claude%20Code-8A2BE2" alt="Tested with Claude Code">
</p>

**Capture the papers once: one record, the citation graph, and an analysis brief per paper. Query the corpus, not the internet, next time.**

`lit_fetch.py` captures scholarly papers from OpenAlex into a per-project
`.lit/` corpus: one normalized JSON record per paper, citation edges between
them, optional findings notes, and a low-friction inbox for offline capture.
The companion `lit-capture` skill drives the capture procedure from research
conversations, so the next session queries the local corpus instead of
re-searching the same papers. Built for people who do literature-heavy work
inside coding agents: ZCode, Claude Code, Cursor, Codex, Gemini CLI, and
Copilot.

## Why

Research conversations re-find the same papers every week. The corpus answers
"do we have it?" from one normalized record per paper under `papers/` and
"who cites whom?" from `graph/edges.jsonl`. Neither layer records claims,
methods, limits, or why a paper matters here. Paper briefs do: one analysis
sidecar per paper at `.lit/briefs/<W-id>.json`. Full pitch:
[jgsystemsconsulting.github.io/jgs-lit-memory](https://jgsystemsconsulting.github.io/jgs-lit-memory/).

## Prerequisites

- Python 3.9+ (standard library only; no pip packages)
- Network access to `api.openalex.org`; an OpenAlex API key is optional
  (singleton DOI and W-id lookups are free, budgeted calls warn without one).
  Setup: [docs/skill-usage.md](docs/skill-usage.md#the-openalex-api-key)

## Install

```bash
git clone https://github.com/jgsystemsconsulting/jgs-lit-memory
cd jgs-lit-memory
python install.py                 # ZCode, flat ~/.zcode/skills/lit-capture/
python install.py --agent claude  # Claude Code, ~/.claude/skills/jgs/lit-capture/
python install.py --agent all     # every user-global host
python install.py --dry-run
python install.py --list-agents
```

Wrappers: `install.sh`, `install.ps1`. Native agents (ZCode, Claude Code,
OpenClaw, Copilot CLI, Codex) get the whole skill folder, so `SKILL.md` and
`lit_fetch.py` land together. Gemini gets an extension directory with
`GEMINI.md`, `SKILL.md`, `gemini-extension.json`, and `lit_fetch.py`. Cursor
gets one `.mdc` rule file only; the script stays in the clone or a native
install. Edits happen in this repo and get re-installed. An existing flat
mirror (for example `~/.claude/skills/lit-capture/`) keeps working as the
documented fallback. An install that refuses with "non-skill path" means the
destination holds a stray directory: delete it, or pass `--dest` to install
elsewhere. Per-host paths:
[docs/other-agents.md](docs/other-agents.md). Restart the agent session after
installing.

### Install with your AI agent

Copy the prompt below into your coding agent (ZCode, Claude Code, Cursor, or
similar). It reads this README and installs the pack autonomously.

```text
Install jgs-lit-memory v1.4.0 (agent skill pack). Read the README and follow it. Do not invent steps.

Repository: https://github.com/jgsystemsconsulting/jgs-lit-memory

Do this in order.

1. Read README.md and docs/skill-usage.md. If the host is not ZCode, also read docs/other-agents.md.
2. Prerequisites: Python 3.9+ (stdlib only; no pip packages). Network access to api.openalex.org. An OpenAlex API key is optional.
3. Clone https://github.com/jgsystemsconsulting/jgs-lit-memory if you are not already in that clone. Run python install.py --dry-run and show the plan. Do not write files in this step.
4. Install for the host you detected.
    python install.py                  # ZCode → ~/.zcode/skills/lit-capture/
    python install.py --agent claude   # Claude Code → ~/.claude/skills/jgs/lit-capture/
    python install.py --agent cursor   # from the project that should receive the rules; writes .cursor/rules/lit-capture.mdc, lit-protocol.mdc, lit-screen.mdc, and lit-scheme.mdc
    --agent all installs user-global hosts only (zcode, claude, openclaw, copilot, codex, gemini). It does not install Cursor. Use it only if the user asked for every user-global host. Wrappers: install.sh, install.ps1. For Cursor, leave lit_fetch.py in this clone or in a native install. Do not copy it into .cursor/rules/.
5. Verify by host. Do not apply the other host's check.
    - Not Cursor: the installed folder contains SKILL.md and lit_fetch.py (4 skills, matches SKILLS.md; lit-protocol, lit-screen, and lit-scheme carry SKILL.md only).
    - Cursor: the repo contains .cursor/rules/lit-capture.mdc, lit-protocol.mdc, lit-screen.mdc, and lit-scheme.mdc. The script is this clone's skills/lit-capture/lit_fetch.py, or a native install elsewhere. See docs/other-agents.md.
6. After each capture, drain the brief queue with --enrich-pending and write briefs through the script (--brief-write). See docs/skill-usage.md. Do not stop at capture.
7. Tell the user to fully restart the agent session so it rediscovers skills, then show this first-run example: "Capture this one: 10.1038/nature12373".

Note the MPL-2.0 licence in LICENSE and brand policy in TRADEMARKS.md.

If a step fails (Python missing, wrong skill count on a non-Cursor install, install path refused, or a Cursor check that looks for lit_fetch.py inside .cursor/rules/), stop and report the exact failure and the README section that applies. Do not invent a layout.
```

## Review protocols

The `lit-protocol` skill sets up one machine-readable review protocol
(`.lit/protocol.json`) per corpus. It records purpose, review method,
reporting standard, declared sources, category scheme, eligibility
logic, and seed set before any papers are captured. It ships
`SKILL.md` only and runs the shared `lit_fetch.py` verbs
`--init-protocol` and `--protocol-check`. A review protocol here
means `.lit/protocol.json`. The corpus-kit completeness protocol
is a different artefact.

## Screening

The `lit-screen` skill screens the `candidates.json` pool. `--screen`
prints the queue and the counts; decisions are recorded with a reason
and a decider (`human` or `llm` with its model and exact prompt) in
`screen/decisions.jsonl`, where they survive pool rebuilds. LLM
includes promote only after a 10% human audit sample. `--screen-promote`
appends reviewed includes to `inbox.jsonl` for normal capture.
`lit-screen` ships `SKILL.md` only and runs the shared `lit_fetch.py`
verbs `--screen`, `--screen-decide`, and `--screen-promote`, all
offline and with no network or LLM call.

## Scheme

`lit-scheme` skill assigns each captured paper a facet under the protocol's
declared scheme. `--scheme` derives the facet read-only (boundary in/out/unknown
from stored `primary_topic` under `openalex_topics`, or declared labels under
`user_taxonomy`); `--scheme-assign --file` records `user_taxonomy` labels in
`scheme/assignments.jsonl` with LLM prompts content-addressed under
`scheme/prompts/<sha256>.txt`; `--scheme-check` validates the store and derivation
read-only. Assignment is never stored in papers, briefs, graph, or
`protocol.json`. The script prints `scheme circularity: NOT_RUN boundary_pre_filters_openalex_pool; no corpus-wide purity claimed` under a
nonempty `openalex_topics` boundary, and no corpus-wide purity is ever claimed.

## Usage

The `lit-capture` skill is conversational. It triggers when a paper with a
DOI, arXiv id, OpenAlex W-id, or exact title comes up and looks worth
keeping, or when you ask to capture, save, or file a paper:

```text
Capture this one: 10.1038/nature12373
Save that arXiv paper, 1706.03762, "Attention Is All You Need"
What do we have on citation graph bias? Check the corpus first.
```

The flow, start to finish:

```mermaid
flowchart LR
  P[Paper mentioned in conversation] --> X[Extract identifiers]
  X --> D{Already in corpus?}
  D -->|yes| Q[Report, done]
  D -->|no| O{Online now?}
  O -->|no| I[Append to .lit/inbox.jsonl]
  O -->|yes| F[lit_fetch.py fetch]
  I --> T[--inbox triage later]
  T --> F
  F --> C[papers/ + graph/edges.jsonl]
  C --> B[briefs/ stub per paper]
  B --> W["--brief-write drain"]
  W --> Q
```

Direct script use, one resolution verb per invocation:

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
| `--brief-check [W-id]` | Validate one brief or all (schema, id vs filename, claim graph, derived fields). Aliased ids are resolved to their canonical id; every file still validated. Exit 1 when invalid. |
| `--brief-write --id <W-id> --file <payload.json> [--human]` | Validate and atomically write a brief. Replaces the `agent` block, keeps `human` unless `--human`, derives `status` and `basis`. |
| `--brief-restub --id <W-id>` | Reset the brief's agent shell and enrich stamps to pending. Keeps `human`. Creates the pending stub when none exists. |
| `--audit` | Quality gate: every paper has a ready brief with 3+ claims, open questions and a related-paper link, full-text basis (abstract passes with a `fulltext-unavailable:` note if an open copy exists, or with any non-empty notes if none exists), no duplicate titles, empty inbox. Exit 1 on any FAIL. |
| `--merge <W-old> --into <W-kept>` | Fold a duplicate version into the kept record: alias, repoint edges, merge briefs, delete the old record. |

Common flags: `--dir <path>` (default `.lit`), `--api-key <key>` (default env
`OPENALEX_API_KEY`), `--seed`, `--author`, `--year`. Exit codes: 0 success or
already present, 1 any failure, 2 usage error.

Full invoke and first-run detail: [docs/skill-usage.md](docs/skill-usage.md).
Skill index: [SKILLS.md](SKILLS.md).

## Corpus layout

Data model, field rules, joins, and design rationale:
[docs/data-architecture.md](docs/data-architecture.md).

`.lit/` lives in the project that produced it and is git-tracked there:

```
.lit/
  papers/<W-id>.json      one normalized record per paper
  briefs/<W-id>.json      analysis sidecar per paper (agent-authored, script-validated)
  graph/edges.jsonl       {"source": citing W-id, "target": cited W-id}, one per line
  graph/aliases.json      {"alias W-id": "canonical W-id"} recorded on 301 merges
  findings/<YYYY>-<slug>.md  optional human notes
  inbox.jsonl             offline capture queue
  SKILL.md                generated corpus contract; never hand-edited
```

All writes are atomic (temp file plus `os.replace`). A crash mid-batch
leaves completed records on disk and never a half-written file. Edges are a
full-rewrite idempotent union, so the next successful run heals partial runs.

## Limits

- Abstracts come only from `abstract_inverted_index`, are null on roughly 40
  to 55 percent of works, and keep their trailing junk verbatim. The corpus
  is for identity, graph, and retrieval, not full text.
- `referenced_works` is lossy relative to printed reference lists; the graph
  is biased toward DOI-matchable citations.
- OpenAlex metadata is CC0. Reconstructed abstracts are for local corpus use.
- Without an API key, budgeted calls (batches, title searches, inbox triage
  with search entries) draw on a small keyless daily budget and the script
  warns first. Singleton DOI and W-id lookups are free.

## Use with other agents

`install.py` targets ZCode (default, flat), Claude Code, OpenClaw, GitHub
Copilot CLI, and OpenAI Codex CLI natively, Gemini CLI as an extension, and
Cursor as project-local rules. `--agent all` covers the user-global hosts.
Paths and transform notes: [docs/other-agents.md](docs/other-agents.md).

## Testing

```bash
python test_lit_fetch.py                    # offline checks; network is faked
python skills/lit-capture/lit_fetch.py --check  # live smoke test of endpoint forms
python scripts/check_release.py             # release gate
```

Set `OPENALEX_API_KEY` for the full daily budget. Where to get one and how
to set it: [docs/skill-usage.md](docs/skill-usage.md#the-openalex-api-key).

## Licence

MPL-2.0. Copyright (c) 2026 JG Systems Consulting Ltd. See [LICENSE](LICENSE) and [TRADEMARKS.md](TRADEMARKS.md).
Fork, adapt, and redistribute under the same terms. See
[CONTRIBUTING.md](CONTRIBUTING.md).

To request a commercial or academic licence for JGSC Labs products, or if
you are unsure which licence you need, see
[labs.jgsystemsconsulting.com/licensing.html](https://labs.jgsystemsconsulting.com/licensing.html).

## Support

Bugs: open a GitHub issue using the bug-report form. Improvements: the
improvement form. Questions: [Discussions](https://github.com/jgsystemsconsulting/jgs-lit-memory/discussions).
Security: see [SECURITY.md](SECURITY.md) (private advisory; do not open a
public issue). Product and support email: support@jgsystemsconsulting.com.

Version: 1.4.0. History: [CHANGELOG.md](CHANGELOG.md).
