---
name: lit-protocol
description: Set up a machine-readable review protocol for a new literature review corpus. Use when the user wants to start a literature review or build a corpus on a topic, set up a systematic review, or asks which review method fits a stated purpose. Writes .lit/protocol.json through lit-capture's shared lit_fetch.py script. Not for capturing a single paper (lit-capture) or for a corpus-kit completeness protocol.
---

<!-- Copyright (c) 2026 JG Systems Consulting Ltd. Source: https://github.com/jgsystemsconsulting/jgs-lit-memory. See LICENSE. -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# lit-protocol

Run the procedure. A review protocol here means the
machine-readable file `.lit/protocol.json` recording the purpose,
review method, reporting standard, declared sources, category
scheme, eligibility logic, and seed set for one corpus. The
corpus-kit completeness protocol is a different artefact and this
skill does not create it. Assignment results under the declared
scheme belong to lit-scheme.

The protocol lives in the `.lit/` root of the current
project repo and is git-tracked there. This skill ships no script. It
invokes the shared script at its installed path, so no PATH setup is needed:

```bash
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --protocol-check
```

Common flags: `--dir <path>` (the corpus root, default `.lit`; always
the repo root).

## Prerequisites

- Python 3.9+ (standard library only; no pip packages) reachable as
  `python`.
- lit-capture installed. This skill reuses its `lit_fetch.py` script.
  The installer installs every discovered skill, so a normal install
  covers this prerequisite.
- The script's default install path is ZCode
  (`~/.zcode/skills/lit-capture/lit_fetch.py`); on other hosts
  substitute that host's installed path (for example
  `~/.claude/skills/jgs/lit-capture/lit_fetch.py` or
  `~/.gemini/extensions/jgs-lit-capture/lit_fetch.py`).

## When to use

User wants to start a literature review or build a corpus on a
topic ("start a review on X", "build a corpus on X", "set up a
systematic review"), or asks which review method fits a purpose.

Do not use this skill for a single paper worth keeping
(lit-capture), for a literature question a corpus may already
answer (lit-capture), for a corpus-kit completeness protocol, or
when a valid `protocol.json` already exists and the user wants
captures rather than a new review.

## Workflow

1. Run `--protocol-check` first.

```bash
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --protocol-check
```

`OK protocol` means a protocol exists. Report its method and
purpose, and stop unless the user asks to change it. A `FAIL protocol`
line means no valid protocol exists yet, or the current file needs
fixing. Missing `protocol.json`: continue with steps 2 to 6 to create
one. Existing but invalid `protocol.json`: hand-edit it following each
`FAIL protocol:` line, rerun `--protocol-check`, and skip steps 2
to 6. Init refuses to overwrite by design. A symlink FAIL means
`.lit/protocol.json` is a link, and the check refuses it outright:
ask the user, remove the link, then continue with steps 2 to 6 to
create a real file; replacing a symlink with hand-edited content
means hand-editing the whole file and rerunning the check.

A stderr line starting `error:` is a different failure class from the
`FAIL protocol:` lines: on `--init-protocol` it means the target
already exists ("exists; edit it and run --protocol-check") or the
payload cannot be read ("cannot read payload"), and both exit 1.
Report the `error:` line verbatim and fix that cause; do not treat it
as a validation problem to fix in the payload JSON. An argparse
"unrecognized arguments" error means the installed lit-capture script
predates the protocol verbs: reinstall or upgrade the lit-capture
skill, then rerun.

2. Ask the user for the review purpose in one question. Classify the
   purpose as a `purpose_kind` and state the default method and
   reporting standard that classification implies. The script defaults
   are systematic-first. A focused question, or an unclear purpose,
   defaults to `systematic_review` with `PRISMA_2020`. Mapping
   purposes default to `scoping_review` with `PRISMA_ScR`. Fast
   answers default to `rapid_review` with `COCHRANE_RAPID`. Other
   kinds follow the defaults table in the script,
   `PROTOCOL_PURPOSE_METHOD_DEFAULTS`.

3. Confirm or change the method with the user when the purpose is not
   a focused question. Explain the ladder in one line when the user
   wants mapping plus answering. One protocol holds one method. Two
   stages couple through `upstream` on a second protocol. They do
   not mix into one protocol.

   When the chosen method is `rapid_review`, ask the user which
   truncations apply (for example, "search at most two databases");
   when it is `living_systematic_review`, ask for the refresh interval
   in days. Never invent either value: the script rejects a rapid
   review with empty `truncations` and a living review without a
   `refresh_days` integer.

4. Draft the eligibility `include` and `exclude` criteria with the
   user. Write each `include` entry as short searchable phrases, for
   example "quantum key distribution", not as criteria sentences. The
   search verb quotes each entry per source as a phrase or joins the
   entries with spaces. Leave `languages` empty unless the user
   restricts language, and note the bias cost when they do. One
   protocol carries one eligibility logic, and the logic must match
   the method family.

5. Declare sources. The default is OpenAlex only. Add Crossref,
   Europe PMC, arXiv, or Semantic Scholar only on user request,
   and keep the script's bias notes for each declared source. Sources
   are declarations of intent. No capture verb consults them, but the
   search verb runs the declared sources. Semantic Scholar needs
   `SEMANTIC_SCHOLAR_API_KEY` in the environment at search time; keep
   the key value out of `protocol.json`, which is git-tracked.
   Crossref uses the optional `CROSSREF_MAILTO` environment variable
   as the polite pool address. OpenAlex uses `OPENALEX_API_KEY`.

6. Write the payload to a temp file outside `.lit/`, then run
   `--init-protocol --file <tmp>`. The script fills absent
   defaults, stamps `created`, validates, and writes
   `.lit/protocol.json`. It refuses to overwrite an existing
   file. Fix every `FAIL protocol:` line it prints and rerun
   until it exits 0. A minimal payload needs only `purpose` and
   `eligibility.include`, plus the conditional requirements above:
   `truncations` for a rapid review and `refresh_days` for a living
   review. Example:

```json
{"purpose": "Which QKD protocols demonstrated finite-key security in field trials?", "eligibility": {"include": ["quantum key distribution"]}}
```

```bash
python "$HOME/.zcode/skills/lit-capture/lit_fetch.py" --init-protocol --file payload.json
```

7. Run `--protocol-check` and report `OK protocol` plus the method
   and reporting standard. Committing is left to the user. Delete
   the temp payload file from step 6 once init succeeds, so a
   draft payload does not linger in the repo.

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

The script owns defaults, stamps, schema, enums, the ladder and pairing
rules, and validation. The agent owns purpose text, eligibility
wording, seed choice, and the conversation with the user.

Report `FAIL protocol:` lines as printed. Fix the payload from those
lines. Do not claim a protocol exists until `--protocol-check`
prints `OK protocol`. Do not invent a purpose, eligibility
criteria, or seeds the user did not state. Leave optional fields at
script defaults when the user gives no instruction for them.
