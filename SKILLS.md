<!-- Copyright (c) 2026 JG Systems Consulting Ltd. Source: https://github.com/jgsystemsconsulting/jgs-lit-memory. See LICENSE. -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Skills index

Hand-maintained index; keep in sync with each `skills/<name>/SKILL.md` frontmatter when a skill changes. 4 skills.

| Skill | Description |
|-------|-------------|
| [lit-capture](skills/lit-capture/SKILL.md) | Capture scholarly papers met in research conversations into this project's .lit corpus, triage the capture inbox, and answer literature questions from the local corpus before re-searching. After capture, drain the paper-brief enrichment queue with --enrich-pending. |
| [lit-protocol](skills/lit-protocol/SKILL.md) | Set up a machine-readable review protocol (.lit/protocol.json) for a new literature review corpus. Use when starting a literature review or building a corpus on a topic, or when asking which review method fits a stated purpose. Ships SKILL.md only and runs shared lit_fetch.py verbs. |
| [lit-screen](skills/lit-screen/SKILL.md) | Screen a literature review candidate pool. Use when candidates.json exists and the user wants to screen search results, decide includes and excludes with reasons, audit LLM screening, or send reviewed includes to the capture inbox. Ships SKILL.md only and runs lit-capture's shared lit_fetch.py verbs. Not for capturing a single paper (lit-capture), setting up a review protocol (lit-protocol), or running searches (lit-capture --search). |
| [lit-scheme](skills/lit-scheme/SKILL.md) | Assign captured papers to the protocol's declared category scheme. Use after capture and screening when a paper needs its scheme facet: boundary in/out/unknown under openalex_topics, or declared labels under user_taxonomy. Ships SKILL.md only and runs the shared lit_fetch.py verbs --scheme, --scheme-assign, and --scheme-check. Not for capturing a paper (lit-capture), screening candidates (lit-screen), or editing the protocol itself (lit-protocol). |
