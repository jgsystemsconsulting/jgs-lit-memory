---
name: lit-protocol
description: Set up a machine-readable review protocol for a new literature review corpus. Use when user wants to start a literature review or build a corpus on a topic, set up a systematic review, or asks which review method fits a stated purpose. Writes .lit/protocol.json through lit-capture's shared lit_fetch.py script. Not for capturing a single paper (lit-capture) or for a corpus-kit completeness protocol.
---

<!-- Copyright (c) 2026 JG Systems Consulting Ltd. Source: https://github.com/jgsystemsconsulting/jgs-lit-memory. See LICENSE. -->
<!-- SPDX-License-Identifier: MIT -->

# lit-protocol

Run procedure. A review protocol here means the machine-readable
file `.lit/protocol.json` recording purpose, review method, reporting
standard, declared sources, category scheme, eligibility logic, and
seed set for one corpus. The corpus-kit completeness protocol is a
different artefact and this skill does not create it.

Protocol lives in `.lit/` root of current
project repo and git-tracked there. This skill ships no script. It
invokes shared script installed path so no PATH setup needed:

```bash
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --protocol-check
```

Common flags: `--dir <path>` (corpus root, default `.lit`; always
repo root).

## Prerequisites

- Python 3.9+ (standard library only; no pip packages) reachable as
  `python`.
- lit-capture installed. This skill reuses its `lit_fetch.py` script.
  The installer installs every discovered skill, so a normal install
  covers this prerequisite.
- script default install is ZCode
  (`~/.zcode/skills/lit-capture/lit_fetch.py`); on other hosts
  substitute host's installed path (for example
  `~/.claude/skills/jgs/lit-capture/lit_fetch.py` or
  `~/.gemini/extensions/jgs-lit-capture/lit_fetch.py`).

## When to use

User wants to start a literature review or build a corpus on a
topic ("start a review on X", "build a corpus on X", "set up a
systematic review"), or asks which review method fits a purpose.

Do not use this skill for a single paper worth keeping
(lit-capture), for a literature question a corpus may already
answer (lit-capture), for a corpus-kit completeness protocol, or
when a valid `protocol.json` already exists and user wants
captures rather than a new review.

## Workflow

1. Run `--protocol-check` first.

```bash
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --protocol-check
```

`OK protocol` means a protocol exists. Report its method and
purpose, and stop unless user asks to change it. A `FAIL protocol`
line means no valid protocol exists yet, or the current file needs
fixing. Missing `protocol.json`: continue steps 2 to 6 to create
one. Existing but invalid `protocol.json`: hand-edit it per each
`FAIL protocol:` line, rerun `--protocol-check`, and skip steps 2
to 6. Init refuses overwrite by design.

2. Ask user for review purpose in one question. Classify purpose
   as a `purpose_kind` and state the default method and reporting
   standard that classification implies. The script defaults are
   systematic-first. A focused question, or an unclear purpose,
   defaults to `systematic_review` with `PRISMA_2020`. Mapping
   purposes default to `scoping_review` with `PRISMA_ScR`. Fast
   answers default to `rapid_review` with `COCHRANE_RAPID`. Other
   kinds follow the defaults table in script
   `PROTOCOL_PURPOSE_METHOD_DEFAULTS`.

3. Confirm or change the method with user when purpose is not a
   focused question. Explain ladder in one line when user wants
   mapping plus answering. One protocol holds one method. Two
   stages couple through `upstream` on a second protocol. They do
   not mix into one protocol.

4. Draft eligibility `include` and `exclude` criteria with user.
   Leave `languages` empty unless user restricts language, and
   note bias cost when they do. One protocol carries one
   eligibility logic, and logic must match method family.

5. Declare sources. Default is OpenAlex only. Add Crossref,
   Europe PMC, arXiv, or Semantic Scholar only on user request,
   and keep script's bias notes for each declared source. Sources
   are declarations of intent. No capture verb consults them.

6. Write payload to a temp file outside `.lit/`, then run
   `--init-protocol --file <tmp>`. The script fills absent
   defaults, stamps `created`, validates, and writes
   `.lit/protocol.json`. It refuses to overwrite an existing
   file. Fix every `FAIL protocol:` line it prints and rerun
   until it exits 0. A minimal payload needs only `purpose` and
   `eligibility.include`. Example:

```json
{"purpose": "Which QKD protocols demonstrated finite-key security in field trials?", "eligibility": {"include": ["field trial reporting finite-key security analysis"]}}
```

```bash
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --init-protocol --file payload.json
```

7. Run `--protocol-check` and report `OK protocol` plus method
   and reporting standard. Committing is left to user.

## Never

- Never hand-write `created`, and never write `protocol.json`
  directly on first creation. The script stamps and validates it.
- Never put an API key, token, or credential in any protocol
  field. `protocol.json` is git-tracked.
- Never fetch or capture papers as part of this skill. Sources
  are declarations. Fetching belongs to later explicit verbs.
- Never mix two methods or two eligibility logics in one
  protocol. Couple stages through `upstream` instead.
- Never edit `.lit/SKILL.md` and never create `CORPUS.md`. The
  generated entrypoint stays `.lit/SKILL.md`.
- Never quote PRISMA-ScR or PRISMA-S item counts. Those counts
  are unverified and stay out of protocol text.

## Honesty

Script owns defaults, stamps, schema, enums, ladder and pairing
rules, and validation. Agent owns purpose text, eligibility
wording, seed choice, and conversation with user.

Report `FAIL protocol:` lines as printed. Fix payload from those
lines. Do not claim a protocol exists until `--protocol-check`
prints `OK protocol`. Do not invent purpose, eligibility
criteria, or seeds user did not state. Leave optional fields at
script defaults when user gives no instruction for them.
