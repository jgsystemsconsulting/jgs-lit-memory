# QKD DOE pilot results (template)

Status: TEMPLATE. F5 execute ships no live numbers. Fill after the operator runs the eight cells post-merge.

## Design recap

- Pilot: QKD DOE screening pilot. Generator D = -ABC. Defining relation I = -ABCD. Resolution IV.
- Held constants: copied from `preregistration.md`.
- Preregistration commit: SLOT (hash and date). Amendment count: SLOT.

## Per-cell table

| cell | A | B | C | D | pool | decided | recall_candidates | recall_captured | precision | coverage | agreement | complete |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| C1 | systematic | openalex-solo | topic-filter | llm-audit | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT |
| C2 | systematic | openalex-solo | keyword | human | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT |
| C3 | systematic | multi | topic-filter | human | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT |
| C4 | systematic | multi | keyword | llm-audit | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT |
| C5 | scoping | openalex-solo | topic-filter | human | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT |
| C6 | scoping | openalex-solo | keyword | llm-audit | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT |
| C7 | scoping | multi | topic-filter | llm-audit | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT |
| C8 | scoping | multi | keyword | human | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT | SLOT |

Each rate slot carries its raw numerator and denominator from scorer output, e.g. `12/30`. Both recalls print side by side. Dropped levels (rapid, bibliometric, OpenAlex+Crossref alone, title-only) defer to the follow-up response-surface run and appear nowhere as executed levels.

## Per-cell honesty lines

Paste scorer output verbatim per cell: the `scheme basis:`, `scheme by-source:`, and `scheme circularity:` lines re-derived at score time. SLOT per cell.

## Factorial analysis

Main-effect contrasts per factor per response: SLOT (scorer output, contributing cell ids beside every mean).

Factor win read (factory rule: a factor level wins only if it improves recall without violating its cost or precision guard): SLOT.

Threshold statement: SLOT. In the all-RECORD_ONLY first run this reads: no numeric threshold bound a verdict; the guard is vacuous; every response is recorded only.

## Winning defaults

Record the winning configuration here and as a hand edit in `pilot-protocol.json` validated by `--protocol-check`. No separate defaults document exists.

- Winning cell: SLOT.
- Winning factor levels: SLOT.
- Pilot protocol edit applied: SLOT (fields changed, validation run, date).

## Covariate appendix

Records screened per hour and OpenAlex credit exposure procedure estimates with their limits. SLOT. Neither folds into any response.

## Honesty block

- Circularity: the F4 NOT_RUN line appears per cell verbatim. Category coverage on topic-filtered OpenAlex cells is self-referential; no corpus-wide purity is claimed anywhere.
- Aliasing: resolution IV design. Main effects are clean of two-factor interactions. Two-factor interactions alias in pairs (AB = -CD, AC = -BD, AD = -BC) and none receives an individual estimate. Each main effect aliases with one three-factor interaction (A = -BCD, B = -ACD, C = -ABD, D = -ABC); the read assumes three-factor terms negligible and says so.
- Unmeasurable responses: records screened per hour and OpenAlex credit spend have no shipped observable. Both appear as procedure covariates only. Any prose claiming a measured rate or spend number from shipped surfaces is false.
- Audit absence: human-depth cells carry agreement NA_STRUCTURAL, never 0, 1, or a sibling cell's value.
- Method factor: method changes only protocol fields and operator rationale; the method main effect is directional evidence from an unblinded procedure.
- Preregistration status: commit hash, amendment count, and whether any amendment postdates a cell search. A post-search threshold amendment marks the analysis exploratory.

## Constraints discovered during the run

SLOT. Name each with its observable: budget aborts, empty pools, incomplete cells, thinned contrasts.
