# Copyright (c) 2026 JG Systems Consulting Ltd. Source: https://github.com/jgsystemsconsulting/jgs-lit-memory. See LICENSE.
# SPDX-License-Identifier: MPL-2.0
"""Pilot-level checks for doe_score.py. Run: python pilots/qkd-doe/test_doe_score.py"""

import contextlib
import importlib.util
import io
import json
import pathlib
import sys
import tempfile

PILOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(PILOT.parents[1] / "skills" / "lit-capture"))

import lit_fetch  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "doe_score", str(PILOT / "doe_score.py"))
doe_score = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(doe_score)

SEED = "W101"
SEED_DOI = "10.1/qkd"
TOPIC = "T10448"


def _paper(paper_id=SEED, topic=TOPIC, source="openalex", doi=SEED_DOI):
    return {"id": paper_id, "display_name": "A paper", "doi": doi,
            "publication_year": 2021,
            "primary_topic": {"id": topic, "display_name": "Quantum Cryptography"},
            "source": source}


def _protocol(cell_seeds, boundary, doe_cell_id):
    payload = {
        "purpose": "quantum key distribution",
        "eligibility": {"include": ["quantum key distribution"],
                        "year_from": 1984, "year_to": 2024, "languages": []},
        "sources": [{"id": "openalex"}],
        "scheme": {"id": "openalex_topics", "boundary": list(boundary),
                   "labels": []},
        "seeds": list(cell_seeds),
        "doe_cell_id": doe_cell_id,
    }
    lit_fetch.apply_protocol_defaults(payload)
    payload["created"] = "2026-12-14T00:00:00Z"
    return payload


def _render_prereg(commit_at="2026-01-01", seed_rows=None):
    rows = seed_rows if seed_rows is not None else [
        ("1", "Synthetic seed", SEED_DOI, SEED, "expert citation")]
    lines = ["# fixture preregistration", "",
             "prereg-commit: {0}".format(commit_at), "",
             "| cell | A | B | C | D |", "|---|---|---|---|---|"]
    for cell in sorted(doe_score.CELLS):
        levels = doe_score.CELLS[cell]["levels"]
        lines.append("| {0} | {1} | {2} | {3} | {4} |".format(
            cell, levels[0], levels[1], levels[2], levels[3]))
    lines += ["", "| response | threshold |", "|---|---|",
              "| recall_candidates | RECORD_ONLY |",
              "| recall_captured | RECORD_ONLY |",
              "| precision | RECORD_ONLY |",
              "| coverage | RECORD_ONLY |",
              "| agreement | RECORD_ONLY |", "",
              "| n | citation | doi | id | provenance |",
              "|---|---|---|---|---|"]
    for n, cit, doi, sid, prov in rows:
        lines.append("| {0} | {1} | {2} | {3} | {4} |".format(
            n, cit, doi, sid, prov))
    lines += ["", "## Amendment log", "",
              "| n | date | change | reason |", "|---|---|---|---|", ""]
    return "\n".join(lines)


def build_tree(root, with_pool=True, commit_at="2026-01-01",
               search_at=None, seeds=None):
    seeds = list(seeds) if seeds is not None else [SEED]
    pilot_obj = {
        "purpose": "quantum key distribution",
        "method": "systematic_review",
        "reporting_standard": "PRISMA_2020",
        "eligibility": {"logic": "focused_question",
                        "include": ["quantum key distribution"],
                        "exclude": [], "year_from": 1984, "year_to": 2024,
                        "languages": ["en"]},
        "sources": [{"id": "openalex", "bias_note": "openalex coverage note"}],
        "scheme": {"id": "openalex_topics", "boundary": [TOPIC]},
        "seeds": seeds,
        "doe_cell_id": None,
        "created": "2026-12-14T00:00:00Z",
    }
    (root / "pilot-protocol.json").write_text(
        json.dumps(pilot_obj, indent=2) + "\n", encoding="utf-8")
    (root / "preregistration.md").write_text(
        _render_prereg(commit_at=commit_at), encoding="utf-8")
    for cell in sorted(doe_score.CELLS):
        knob = doe_score.cell_knobs(cell, pilot_obj)
        cell_dir = root / "cells" / cell
        cell_dir.mkdir(parents=True, exist_ok=True)
        payload = _protocol(seeds, knob["boundary"], cell)
        payload["method"] = knob["method"]
        payload["reporting_standard"] = knob["reporting_standard"]
        payload["eligibility"]["logic"] = knob["logic"]
        payload["sources"] = knob["sources_list"]
        (cell_dir / "protocol.json").write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        (cell_dir / "papers").mkdir(exist_ok=True)
        (cell_dir / "papers" / (SEED + ".json")).write_text(
            json.dumps(_paper()) + "\n", encoding="utf-8")
        basis = doe_score.responses(
            seeds, [], [_paper()], None,
            {"id": "openalex_topics", "boundary": knob["boundary"]},
            {SEED: SEED_DOI})["basis_lines"]
        (cell_dir / "scheme.stdout.txt").write_text(
            "\n".join(basis) + "\n", encoding="utf-8")
        if with_pool:
            cands = [{"key": "wid:" + SEED,
                      "ids": {"doi": SEED_DOI, "openalex": SEED, "arxiv": None,
                              "pmid": None, "pmcid": None, "s2": None},
                      "members": [{"source": "openalex", "native_id": SEED}],
                      "title": "QKD paper", "year": 2021}]
            (cell_dir / "candidates.json").write_text(
                json.dumps({"schema_version": 1,
                            "built_at": "2026-12-14T00:00:00Z",
                            "protocol_sources": ["openalex"],
                            "counts": {}, "candidates": cands}) + "\n",
                encoding="utf-8")
        if search_at is not None:
            sdir = cell_dir / "search"
            sdir.mkdir(exist_ok=True)
            (sdir / "log.jsonl").write_text(
                json.dumps({"run_at": search_at, "source": "openalex",
                            "status": "ok"}) + "\n", encoding="utf-8")
    return root


def _run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = doe_score.main(argv)
    return code, out.getvalue(), err.getvalue()

def test_f5_prereg_counts_all_eight_cells():
    text = (PILOT / "preregistration.md").read_text(encoding="utf-8")
    pre = doe_score.parse_preregistration(text)
    assert [c["cell"] for c in pre["cells"]] == ["C%d" % i for i in range(1, 9)]
    for factor in "ABCD":
        levels = {c[factor] for c in pre["cells"]}
        assert len(levels) == 2, (factor, levels)
    for cell_row in pre["cells"]:
        signs = doe_score.CELLS[cell_row["cell"]]
        parsed = (cell_row["A"], cell_row["B"], cell_row["C"], cell_row["D"])
        assert parsed == signs["levels"], (cell_row["cell"], parsed)
        assert signs["D"] == -(signs["A"] * signs["B"] * signs["C"])
    obj = json.loads((PILOT / "pilot-protocol.json").read_text(encoding="utf-8"))
    res = doe_score.resolve_seeds(pre["seeds"], obj.get("seeds") or [],
                                  pre["dois"])
    assert res["ok"], res
    for seed in obj.get("seeds") or []:
        assert lit_fetch.PAPER_ID_RE.match(seed), seed
    # negative arms: order swap and set difference must not read as frozen.
    rows = doe_score.resolve_seeds(["W1", "W2"], ["W2", "W1"],
                                   {"W1": "10.1/a", "W2": "10.1/b"})
    assert rows["ok"] is False and "order" in rows["detail"]
    rows = doe_score.resolve_seeds(["W1"], ["W2"], {"W1": "10.1/a"})
    assert rows["ok"] is False and rows["detail"].startswith("seed set differs")


def test_f5_scorer_stdout_contract():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_tree(pathlib.Path(tmp))
        code, out, err = _run_main(["doe_score.py", str(root)])
        assert code == 0, (code, out, err)
        assert out.endswith("\n")
        for cell in sorted(doe_score.CELLS):
            assert ("cell " + cell + ":") in out, cell
        code, out, err = _run_main(["doe_score.py"])
        assert code == 2 and err.startswith("error:"), (code, err)
        code, out, err = _run_main(["doe_score.py", "a", "b"])
        assert code == 2 and err.startswith("error:"), (code, err)
        bad_root = pathlib.Path(tmp) / "bad"
        bad_root.mkdir(parents=True, exist_ok=True)
        bad = build_tree(bad_root)
        (bad / "cells" / "C1" / "protocol.json").write_text(
            "{}\n", encoding="utf-8")
        code, out, err = _run_main(["doe_score.py", str(bad)])
        assert code == 1, (code, out, err)
        assert any(line.startswith("FAIL C1:") for line in out.splitlines())
        # I4 conformance: mutate one cell knob, expect FAIL naming field.
        conf_root = pathlib.Path(tmp) / "conf"
        conf_root.mkdir(parents=True, exist_ok=True)
        conf = build_tree(conf_root)
        c1p = conf / "cells" / "C1" / "protocol.json"
        cobj = json.loads(c1p.read_text(encoding="utf-8"))
        cobj["doe_cell_id"] = "C2"
        c1p.write_text(json.dumps(cobj, indent=2) + chr(10), encoding="utf-8")
        code, out, err = _run_main(["doe_score.py", str(conf)])
        assert code == 1, (code, out, err)
        assert any(line.startswith("FAIL C1:") and "doe_cell_id" in line for line in out.splitlines()), out
        # I3 capture: corrupt scheme.stdout.txt basis line, expect FAIL.
        cap_root = pathlib.Path(tmp) / "cap"
        cap_root.mkdir(parents=True, exist_ok=True)
        cap = build_tree(cap_root)
        cap_file = cap / "cells" / "C3" / "scheme.stdout.txt"
        cap_file.write_text("scheme basis: forged" + chr(10), encoding="utf-8")
        code, out, err = _run_main(["doe_score.py", str(cap)])
        assert code == 1, (code, out, err)
        assert any(line.startswith("FAIL C3:") and "scheme basis:" in line for line in out.splitlines()), out
        # minor: corrupt papers/*.json prints reason line, not silent skip.
        cor_root = pathlib.Path(tmp) / "cor"
        cor_root.mkdir(parents=True, exist_ok=True)
        cor = build_tree(cor_root)
        (cor / "cells" / "C1" / "papers" / "bad.json").write_text("BADJSON" + chr(10), encoding="utf-8")
        code, out, err = _run_main(["doe_score.py", str(cor)])
        assert code == 1, (code, out, err)
        assert any(line.startswith("FAIL C1:") and "corrupt papers/" in line and "bad.json" in line for line in out.splitlines()), out
        # minor: missing pilot files -> error: + exit 2, no traceback.
        empty = pathlib.Path(tmp) / "empty"
        empty.mkdir(parents=True, exist_ok=True)
        code, out, err = _run_main(["doe_score.py", str(empty)])
        assert code == 2 and err.startswith("error:") and "Traceback" not in err, (code, err)
        # I4 depth: llm-audit cell with unaudited llm decides FAILs.
        dep_root = pathlib.Path(tmp) / "dep"
        dep_root.mkdir(parents=True, exist_ok=True)
        dep = build_tree(dep_root)
        cand = json.loads((dep / "cells" / "C1" / "candidates.json").read_text(encoding="utf-8"))["candidates"][0]
        prompt_bytes = b"fixture prompt" + chr(10).encode("utf-8")
        import hashlib as _hl
        prompt_sha = _hl.sha256(prompt_bytes).hexdigest()
        prompt_path = dep / "cells" / "C1" / "screen" / "prompts" / (prompt_sha + ".txt")
        prompt_path.parent.mkdir(parents=True, exist_ok=True)
        prompt_path.write_bytes(prompt_bytes)
        ev = {"schema_version": 1, "seq": 1, "event": "decide",
              "at": "2026-12-13T00:00:00Z", "key": cand["key"],
              "ids": cand["ids"], "members": cand["members"],
              "title": cand["title"], "year": cand["year"],
              "state": "include", "reason": "fixture", "decider": "llm",
              "model": "glm-5.3", "prompt_sha256": prompt_sha,
              "supersedes": []}
        logp = dep / "cells" / "C1" / "screen" / "decisions.jsonl"
        logp.parent.mkdir(parents=True, exist_ok=True)
        logp.write_text(json.dumps(ev) + chr(10), encoding="utf-8")
        code, out, err = _run_main(["doe_score.py", str(dep)])
        assert code == 1, (code, out, err)
        assert any(line.startswith("FAIL C1:") and "depth llm-audit" in line for line in out.splitlines()), out


def test_f5_scorer_ignores_missing_pool():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_tree(pathlib.Path(tmp), with_pool=False)
        code, out, err = _run_main(["doe_score.py", str(root)])
        assert code == 0, (code, out, err)
        assert "candidates missing" in out and "missing candidates.json" in out
        for cell in sorted(doe_score.CELLS):
            assert ("cell " + cell + ":") in out
        assert "recall_captured=1/1" in out


def test_f5_amendment_order_warning():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_tree(pathlib.Path(tmp), commit_at="2026-12-01",
                          search_at="2026-01-01T00:00:00Z")
        code, out, err = _run_main(["doe_score.py", str(root)])
        assert code == 0, (code, out, err)
        assert "warn: preregistration commit 2026-12-01 postdates" in out
    with tempfile.TemporaryDirectory() as tmp:
        root = build_tree(pathlib.Path(tmp), commit_at="2026-01-01",
                          search_at="2026-12-01T00:00:00Z")
        code, out, err = _run_main(["doe_score.py", str(root)])
        assert code == 0
        assert "postdates" not in out


CHECKS = [
    test_f5_prereg_counts_all_eight_cells,
    test_f5_scorer_stdout_contract,
    test_f5_scorer_ignores_missing_pool,
    test_f5_amendment_order_warning,
]


def main():
    failed = 0
    for check in CHECKS:
        try:
            check()
            print("PASS " + check.__name__)
        except Exception as exc:
            failed += 1
            print("FAIL " + check.__name__ + ": "
                  + exc.__class__.__name__ + ": " + str(exc))
    if failed:
        print(str(failed) + " check(s) failed")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
