# QKD DOE pilot preregistration

prereg-commit: PENDING

## Design

Generator D = ABC. Defining relation I = ABCD. Resolution IV. Main effects are clean of two-factor interactions. Two-factor interactions alias in pairs: AB = CD, AC = BD, AD = BC. Each main effect aliases with one three-factor interaction (A = BCD, B = ACD, C = ABD, D = ABC); the screening read assumes three-factor terms are negligible.

Factor table:

| factor | level 0 | level 1 | knob |
|---|---|---|---|
| A Method | systematic_review, PRISMA_2020, focused_question | scoping_review, PRISMA_ScR, evidence_map | protocol `method`, `reporting_standard`, `eligibility.logic` |
| B Sources | openalex | openalex, crossref, europepmc, arxiv | protocol `sources` ids in declaration order |
| C Seed | topic-filter | keyword | protocol `scheme.boundary` exactly ["T10020"] at level 0, [] at level 1; `scheme.id` stays `openalex_topics` |
| D Depth | human | llm-audit | operator procedure: `decider` in the `--screen-decide` payload and the audit step |

The boundary topic T10020 is Quantum Information and Cryptography. The boundary value never derives from the seed set.

Cell table:

| cell | A | B | C | D |
|---|---|---|---|---|
| C1 | systematic | openalex-solo | topic-filter | llm-audit |
| C2 | systematic | openalex-solo | keyword | human |
| C3 | systematic | multi | topic-filter | human |
| C4 | systematic | multi | keyword | llm-audit |
| C5 | scoping | openalex-solo | topic-filter | human |
| C6 | scoping | openalex-solo | keyword | llm-audit |
| C7 | scoping | multi | topic-filter | llm-audit |
| C8 | scoping | multi | keyword | human |

Sign coding: plus (+1) is level 1, minus (-1) is level 0. Cells in signs: C1 (-,-,-,+), C2 (-,-,+,-), C3 (-,+,-,-), C4 (-,+,+,+), C5 (+,-,-,-), C6 (+,-,+,+), C7 (+,+,-,+), C8 (+,+,+,-). D equals the product ABC in every row. Plus cells: A {C5,C6,C7,C8}, B {C3,C4,C7,C8}, C {C2,C4,C6,C8}, D {C1,C4,C6,C7}. Minus cells are the complements.

## Held constants

- Pilot topic wording: "quantum key distribution".
- Year window: year_from 1984, year_to 2024.
- Languages: ["en"].
- Search limit: 200.
- Eligibility include phrases under focused_question: ["quantum key distribution"].
- Eligibility include phrases under evidence_map: ["quantum key distribution", "quantum cryptography key distribution"].
- Eligibility exclude phrases: [].
- Screening text source: title plus abstract from `--screen` output.
- Screening cutoff: 50 records per cell in shipped `--screen` SHA-256 output order, full pool when smaller.
- Factor assignment table: the cell table above. Anything not in the factor table or this list does not vary between cells.

## Responses and thresholds

Four scored responses: recall vs seed set (candidate include-join and captured-paper join), precision, category coverage, audit agreement. Formulas are in the spec Design section. Numerators and denominators print raw beside every rate.

Two runbook covariates, never scored: records screened per hour and OpenAlex credit exposure. No score, threshold, or stop reads them.

| response | threshold |
|---|---|
| recall_candidates | RECORD_ONLY |
| recall_captured | RECORD_ONLY |
| precision | RECORD_ONLY |
| coverage | RECORD_ONLY |
| agreement | RECORD_ONLY |

A threshold records either a numeric value or the literal token RECORD_ONLY. Recorded means: the results report prints the value in every cell row and no win, stop, or verdict reads it. Only one threshold binds a verdict in F5, and it binds nothing yet: recall at the winning cell gets a numeric threshold only when a reviewer commits one before run 1. Absent that commit, every response threshold reads RECORD_ONLY and the results report states why. Precision, category coverage, and audit agreement read RECORD_ONLY unconditionally in the first run.

## Seed set

No seed was nominated or confirmed through an OpenAlex topic query.

| n | citation | doi | id | provenance |
|---|---|---|---|---|
| 1 | Bennett and Brassard 1984, BB84 | 10.5555/1800468.1800471 | RESOLVE | expert citation |
| 2 | Ekert 1991, E91 | 10.1103/physrevlett.67.661 | RESOLVE | expert citation |
| 3 | Shor and Preskill 2000 | 10.1103/physrevlett.85.441 | RESOLVE | expert citation |
| 4 | QKD seed candidate 4 | RESOLVE | RESOLVE | expert citation |
| 5 | QKD seed candidate 5 | RESOLVE | RESOLVE | expert citation |
| 6 | QKD seed candidate 6 | RESOLVE | RESOLVE | expert citation |
| 7 | QKD seed candidate 7 | RESOLVE | RESOLVE | expert citation |
| 8 | QKD seed candidate 8 | RESOLVE | RESOLVE | expert citation |
| 9 | QKD seed candidate 9 | RESOLVE | RESOLVE | expert citation |
| 10 | QKD seed candidate 10 | RESOLVE | RESOLVE | expert citation |
| 11 | QKD seed candidate 11 | RESOLVE | RESOLVE | expert citation |
| 12 | QKD seed candidate 12 | RESOLVE | RESOLVE | expert citation |
| 13 | QKD seed candidate 13 | RESOLVE | RESOLVE | expert citation |
| 14 | QKD seed candidate 14 | RESOLVE | RESOLVE | expert citation |
| 15 | QKD seed candidate 15 | RESOLVE | RESOLVE | expert citation |
| 16 | QKD seed candidate 16 | RESOLVE | RESOLVE | expert citation |
| 17 | QKD seed candidate 17 | RESOLVE | RESOLVE | expert citation |
| 18 | QKD seed candidate 18 | RESOLVE | RESOLVE | expert citation |
| 19 | QKD seed candidate 19 | RESOLVE | RESOLVE | expert citation |
| 20 | QKD seed candidate 20 | RESOLVE | RESOLVE | expert citation |
| 21 | QKD seed candidate 21 | RESOLVE | RESOLVE | expert citation |
| 22 | QKD seed candidate 22 | RESOLVE | RESOLVE | expert citation |
| 23 | QKD seed candidate 23 | RESOLVE | RESOLVE | expert citation |
| 24 | QKD seed candidate 24 | RESOLVE | RESOLVE | expert citation |
| 25 | QKD seed candidate 25 | RESOLVE | RESOLVE | expert citation |

The full seed table ships with 25 candidate rows at preregistration commit; each row's id cell reads RESOLVE until Step 6 replaces it with the resolved storage id. The table above shows the first three rows with their filled shape. The remaining rows follow the same shape: n, citation, DOI (exact string used for the DOI join, no URL prefix), id (RESOLVE then the resolved seed), provenance (one of: expert citation, survey bibliography, anthology).

Freeze rule: the seed set freezes before run 1 at up to 30 expert-anchored PAPER_ID_RE ids with per-seed provenance. The pilot protocol `seeds` field is amendable until run 1 completes. Post-freeze changes are amendments. A set landing below 20 after resolution is a design-power failure and a runbook stop.

Resolution rule: each candidate resolves through shipped capture verbs, DOI first, OpenAlex W-id second, title third. A candidate that fails to resolve or resolves to a non-QKD paper drops with a recorded reason. LOCAL ids validate but no search surface returns them, so they structurally drag recall down; DOI and W-id resolutions win over any LOCAL fallback. Where both a DOI and a W-id exist, the scorer reads the DOI from this table's doi column and the W-id from the id column.

Canonicity: F5 never claims the resolved set is canonical. Canonicity review is a human gate outside mechanical resolution.

## Cutoff, completeness and stop rules

Cutoff: 50 screened records per cell in shipped `--screen` output order, or full pool when smaller. Depth applies uniformly across the prefix. A cell counts complete at 50 decide lines, or at full-pool decide coverage when the pool is smaller. Incomplete cells score with the incompleteness printed.

Repeat run: one repeat of the winning cell after the full eight, reported as repeatability evidence. The repeat never silently replaces the original cell's scores.

Stop conditions, each tied to a shipped observable: OpenAlex budget exhaustion; zero eligibility protocol failure (`--protocol-check` FAIL); `FAIL <source>: not declared in protocol.json`; seed set landing below 20 after resolution. No stop stops nothing, and no condition depends on an unshipped counter.

## Amendment log

| n | date | change | reason |
|---|---|---|---|
