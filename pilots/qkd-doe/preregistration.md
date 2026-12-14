# QKD DOE pilot preregistration

prereg-commit: 2026-12-14

## Design

Generator D = -ABC. Defining relation I = -ABCD. Resolution IV. Main effects are clean of two-factor interactions. Two-factor interactions alias in pairs: AB = -CD, AC = -BD, AD = -BC. Each main effect aliases with one three-factor interaction (A = -BCD, B = -ACD, C = -ABD, D = -ABC); the screening read assumes three-factor terms are negligible.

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

Sign coding: plus (+1) is level 1, minus (-1) is level 0. Cells in signs: C1 (-,-,-,+), C2 (-,-,+,-), C3 (-,+,-,-), C4 (-,+,+,+), C5 (+,-,-,-), C6 (+,-,+,+), C7 (+,+,-,+), C8 (+,+,+,-). D equals the negative product ABC in every row. Plus cells: A {C5,C6,C7,C8}, B {C3,C4,C7,C8}, C {C2,C4,C6,C8}, D {C1,C4,C6,C7}. Minus cells are the complements.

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
| 1 | Bennett and Brassard 1984, BB84 | 10.1016/j.tcs.2014.05.025 | W2015179126 | expert citation |
| 2 | Ekert 1991, E91 | 10.1103/physrevlett.67.661 | W2051051926 | expert citation |
| 3 | Bennett, Brassard and Mermin 1992 | 10.1103/physrevlett.68.557 | W1997124098 | expert citation |
| 4 | Shor and Preskill 2000 | 10.1103/physrevlett.85.441 | W2071764857 | expert citation |
| 5 | Lo and Chau 1999 | 10.1126/science.283.5410.2050 | W1970006170 | expert citation |
| 6 | Koashi 2009 | 10.1088/1367-2630/11/4/045018 | W2135571249 | expert citation |
| 7 | Scarani, Acin, Ribordy and Gisin 2004 | 10.1103/physrevlett.92.057901 | W2110033949 | expert citation |
| 8 | Lo, Curty and Qi 2012 | 10.1103/physrevlett.108.130503 | W2020272675 | expert citation |
| 9 | Jennewein, Simon, Weihs, Weinfurter and Zeilinger 2000 | 10.1103/physrevlett.84.4729 | W2038359097 | expert citation |
| 10 | Chapuran et al. 2009 | 10.1088/1367-2630/11/10/105001 | W2063806864 | survey bibliography |
| 11 | Inamori, Lutkenhaus and Mayers 2007 | 10.1140/epjd/e2007-00010-4 | W1984829133 | expert citation |
| 12 | Boaron et al. 2018, 421 km | 10.1103/physrevlett.121.190502 | W2849152050 | survey bibliography |
| 13 | Yin et al. 2016, 404 km MDI-QKD | 10.1103/physrevlett.117.190501 | W2472755367 | survey bibliography |
| 14 | Liu et al. 2019, twin-field experiment | 10.1103/physrevlett.123.100505 | W2912318904 | survey bibliography |
| 15 | Jouguet, Kunz-Jacques and Leverrier 2011 | 10.1103/physreva.84.062317 | W1988256065 | expert citation |
| 16 | Ralph 1999 | 10.1103/physreva.61.010303 | W2002758003 | expert citation |
| 17 | Takemoto et al. 2015 | 10.1038/srep14383 | W2410492503 | survey bibliography |
| 18 | Lo and Preskill 2007, decoy state | 10.1103/physrevlett.94.230504 | W2047463679 | expert citation |
| 19 | Gottesman, Lo, Lutkenhaus and Preskill 2004 | 10.26421/qic4.5-1 | W1585033983 | expert citation |
| 20 | Tang et al. 2013, MDI-QKD polarization demo | 10.1103/physreva.88.052303 | W1964157978 | survey bibliography |

The full seed table ships with 20 resolved rows at preregistration commit; each row's id cell carries the resolved storage id. Row shape: n, citation, DOI (exact string used for the DOI join, no URL prefix), id (resolved seed), provenance (one of: expert citation, survey bibliography, anthology).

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

Resolution log (parent Step 6, 2026-12-14; corrected at final review): each candidate resolved DOI first, then title, then W-id, and verified against the stored record's title and authors before its row entered the table. Labels name the resolved record's actual authors. Dropped candidates recorded: BB84 companion DOI 10.5555/1800468.1800471 returned HTTP 404, title fallback resolved the TCS 2014 record; authored DOI guesses that returned 404 dropped; guesses whose fuzzy DOI match landed on a different paper dropped or relabelled to that paper's actual authors where the record itself is a QKD anchor; candidates with no single verified title match dropped (verification failed). Set frozen at 20, at the design-power stop. Amendment rule: the pilot protocol seeds field stays amendable until run 1 completes; post-commit edits append amendment log rows in the table below and never rewrite recorded text; a threshold amendment after any cell search run invalidates the preregistration and the analysis reads exploratory.
