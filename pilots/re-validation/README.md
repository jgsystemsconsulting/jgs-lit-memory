# Requirements engineering validation pilot

Status: instance description only. F5 execute authors no RE seed set and runs no RE cell.

## Shape

Directory mirrors `pilots/qkd-doe/`: `preregistration.md`, `runbook.md`, `doe_score.py` (same scorer, copied or re-pointed after the QKD run), `pilot-protocol.json`, `results.md`, and one gitignored cell tree under `cells/` at the QKD winning factor levels.

## Inherited defaults

The RE preregistration cites the winning cell id and levels from `pilots/qkd-doe/results.md`. It records the weakness it inherited (low winning recall, thinned cells) instead of papering over the defaults it cites. If no winning cell exists yet, this pilot waits.

## Seed rule

Same provenance rule as QKD: expert-anchored citations and bibliography sources only, at most 30 papers, no seed nominated or confirmed through an OpenAlex topic query, DOI first then W-id then title, human canonicity gate. Authoring the RE seed set is post-QKD operator work, not F5 execute work.

## Run

Follow `pilots/qkd-doe/runbook.md` for the single RE cell under the winning defaults, then run the same scoring script over the RE cell tree.
