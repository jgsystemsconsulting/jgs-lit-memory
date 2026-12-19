# Copyright (c) 2026 JG Systems Consulting Ltd. Source: https://github.com/jgsystemsconsulting/jgs-lit-memory. See LICENSE.
# SPDX-License-Identifier: MPL-2.0
"""QKD DOE pilot scorer: read-only over per-cell corpus trees.

Runs on Python 3.9, stdlib only. Imports shipped pure helpers from
skills/lit-capture/lit_fetch.py by resolving that directory relative
to this file. Writes nothing, makes no network call, reads no clock
value that changes output.
"""

import json
import pathlib
import re
import sys

_PILOT_DIR = pathlib.Path(__file__).resolve().parent
_REPO = _PILOT_DIR.parents[1]
sys.path.insert(0, str(_REPO / "skills" / "lit-capture"))

import lit_fetch  # noqa: E402

FACTORS = ("A", "B", "C", "D")

# Cell rows: A method, B sources, C seed, D depth. Sign +1 is level 1.
CELLS = {
    "C1": {"A": -1, "B": -1, "C": -1, "D": 1,
           "levels": ("systematic", "openalex-solo", "topic-filter", "llm-audit")},
    "C2": {"A": -1, "B": -1, "C": 1, "D": -1,
           "levels": ("systematic", "openalex-solo", "keyword", "human")},
    "C3": {"A": -1, "B": 1, "C": -1, "D": -1,
           "levels": ("systematic", "multi", "topic-filter", "human")},
    "C4": {"A": -1, "B": 1, "C": 1, "D": 1,
           "levels": ("systematic", "multi", "keyword", "llm-audit")},
    "C5": {"A": 1, "B": -1, "C": -1, "D": -1,
           "levels": ("scoping", "openalex-solo", "topic-filter", "human")},
    "C6": {"A": 1, "B": -1, "C": 1, "D": 1,
           "levels": ("scoping", "openalex-solo", "keyword", "llm-audit")},
    "C7": {"A": 1, "B": 1, "C": -1, "D": 1,
           "levels": ("scoping", "multi", "topic-filter", "llm-audit")},
    "C8": {"A": 1, "B": 1, "C": 1, "D": -1,
           "levels": ("scoping", "multi", "keyword", "human")},
}

_METHOD_KNOBS = {
    -1: ("systematic_review", "PRISMA_2020", "focused_question"),
    1: ("scoping_review", "PRISMA_ScR", "evidence_map"),
}
_SOURCE_KNOBS = {
    -1: ["openalex"],
    1: ["openalex", "crossref", "europepmc", "arxiv"],
}
_BOUNDARY_KNOBS = {-1: ["T10020"], 1: []}
_DEPTH_KNOBS = {-1: "human", 1: "llm-audit"}

RESPONSES = ("recall_candidates", "recall_captured", "precision",
             "coverage", "agreement")
_RESPONSES = RESPONSES

_ALIAS_BLOCK = (
    "aliasing: resolution IV (I = -ABCD); main effects clean of "
    "two-factor interactions; two-factor aliases AB = -CD, AC = -BD, "
    "AD = -BC (no two-factor term estimated); main effects alias with "
    "three-factor terms: A = -BCD, B = -ACD, C = -ABD, D = -ABC"
)

_CELL_ROW_RE = re.compile(
    r"^\|\s*(C[1-8])\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|"
    r"\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|")


def _table_rows(lines, header_hint):
    rows = []
    for i, line in enumerate(lines):
        if header_hint in line and line.strip().startswith("|"):
            j = i + 1
            while j < len(lines) and lines[j].strip().startswith("|"):
                row = [c.strip() for c in lines[j].strip().strip("|").split("|")]
                if row and not set(row[0]) <= set("-: "):
                    rows.append(row)
                j += 1
            break
    return rows


def parse_preregistration(text):
    lines = text.splitlines()
    cells = []
    commit_at = None
    seeds = []
    dois = {}
    thresholds = {}
    amendments = 0
    in_amendments = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## Amendment log"):
            in_amendments = True
            continue
        if stripped.startswith("## ") and in_amendments:
            in_amendments = False
        m = _CELL_ROW_RE.match(stripped)
        if m:
            cells.append({"cell": m.group(1),
                          "A": m.group(2), "B": m.group(3),
                          "C": m.group(4), "D": m.group(5)})
        if stripped.startswith("prereg-commit:"):
            value = stripped.split(":", 1)[1].strip()
            commit_at = None if value == "PENDING" else value
        if in_amendments and stripped.startswith("|"):
            cells_row = [c.strip() for c in stripped.strip("|").split("|")]
            if cells_row and cells_row[0].isdigit():
                amendments += 1
    for row in _table_rows(lines, "| n | citation |"):
        if len(row) >= 5 and row[3] != "RESOLVE":
            seeds.append(row[3])
            dois[row[3]] = row[2]
    for row in _table_rows(lines, "| response | threshold |"):
        if len(row) >= 2 and row[0] in RESPONSES and row[1]:
            raw = row[1]
            if raw == "RECORD_ONLY":
                thresholds[row[0]] = raw
            else:
                try:
                    thresholds[row[0]] = float(raw)
                except ValueError:
                    thresholds[row[0]] = raw
    return {"cells": cells, "commit_at": commit_at, "seeds": seeds,
            "dois": dois, "amendments": amendments,
            "thresholds": thresholds}

def resolve_seeds(prereg_seeds, protocol_seeds, doi_map):
    if list(prereg_seeds) == list(protocol_seeds):
        return {"ok": True,
                "dois": {s: doi_map[s] for s in prereg_seeds if s in doi_map},
                "detail": "ok"}
    if set(prereg_seeds) == set(protocol_seeds):
        return {"ok": False,
                "dois": {s: doi_map[s] for s in prereg_seeds if s in doi_map},
                "detail": "seed order differs: preregistration order != protocol order"}
    return {"ok": False, "dois": {},
            "detail": "seed set differs: preregistration seeds != protocol seeds"}


def load_pilot(pilot):
    pilot_obj = json.loads(
        (pilot / "pilot-protocol.json").read_text(encoding="utf-8"))
    prereg = parse_preregistration(
        (pilot / "preregistration.md").read_text(encoding="utf-8"))
    return pilot_obj, prereg


def cell_knobs(cell, pilot_obj):
    row = CELLS[cell]
    method, standard, logic = _METHOD_KNOBS[row["A"]]
    source_ids = list(_SOURCE_KNOBS[row["B"]])
    bias = {}
    for entry in pilot_obj.get("sources") or []:
        if isinstance(entry, dict):
            bias[entry.get("id")] = entry.get("bias_note") or "note"
    return {
        "cell": cell,
        "A": row["A"], "B": row["B"], "C": row["C"], "D": row["D"],
        "levels": row["levels"],
        "method": method, "reporting_standard": standard, "logic": logic,
        "sources_ids": source_ids,
        "sources_list": [{"id": s, "bias_note": bias.get(s, "coverage note")}
                         for s in source_ids],
        "boundary": list(_BOUNDARY_KNOBS[row["C"]]),
        "depth": _DEPTH_KNOBS[row["D"]],
    }


def read_candidates(cell_dir):
    path = cell_dir / "candidates.json"
    if not path.exists():
        return None, "missing candidates.json"
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, "unreadable candidates.json: {0}".format(exc)
    cands = obj.get("candidates")
    if not isinstance(cands, list):
        return None, "candidates.json carries no candidates array"
    return cands, None


def read_papers(cell_dir):
    papers = []
    reasons = []
    folder = cell_dir / "papers"
    if not folder.exists():
        return papers, reasons
    for path in sorted(folder.glob("*.json")):
        try:
            papers.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            reasons.append("{0}: {1}".format(path.name, exc))
    return papers, reasons


def cell_protocol_problems(cell, protocol, pilot_obj, knob):
    problems = []
    def check(field, actual, expected):
        if actual != expected:
            problems.append("{0} mismatch: {1!r} != {2!r}".format(
                field, actual, expected))
    check("method", protocol.get("method"), knob["method"])
    check("reporting_standard", protocol.get("reporting_standard"),
          knob["reporting_standard"])
    eligibility = protocol.get("eligibility") or {}
    check("eligibility.logic", eligibility.get("logic"), knob["logic"])
    source_ids = [e.get("id") if isinstance(e, dict) else e
                  for e in protocol.get("sources") or []]
    check("sources", source_ids, knob["sources_ids"])
    scheme = protocol.get("scheme") or {}
    pilot_scheme = pilot_obj.get("scheme") or {}
    check("scheme.id", scheme.get("id"),
          pilot_scheme.get("id") or "openalex_topics")
    check("scheme.boundary", scheme.get("boundary"), knob["boundary"])
    check("doe_cell_id", protocol.get("doe_cell_id"), cell)
    check("seeds", protocol.get("seeds") or [],
          pilot_obj.get("seeds") or [])
    return problems


def _basis_capture_problems(cell_dir, expected_lines):
    prefixes = ("scheme basis:", "scheme by-source:", "scheme circularity:")
    want = {}
    for line in expected_lines:
        for prefix in prefixes:
            if line.startswith(prefix):
                want[prefix] = line
    path = cell_dir / "scheme.stdout.txt"
    if not path.exists():
        return ["scheme capture missing (scheme.stdout.txt)"]
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return ["scheme capture unreadable: {0}".format(exc)]
    got = {}
    for line in text.splitlines():
        for prefix in prefixes:
            if line.startswith(prefix):
                got[prefix] = line
    problems = []
    for prefix in prefixes:
        if prefix not in want:
            continue
        if prefix not in got:
            problems.append("{0} missing in scheme capture".format(prefix))
        elif got[prefix] != want[prefix]:
            problems.append("{0} mismatch: capture {1!r} != derived {2!r}"
                            .format(prefix, got[prefix], want[prefix]))
    return problems


def _member_native_ids(cand):
    out = set()
    for member in cand.get("members") or []:
        if isinstance(member, dict):
            native = member.get("native_id")
            if isinstance(native, str) and native:
                out.add(native)
    return out


def seed_hits(seeds, candidates, doi_map):
    hits = []
    if candidates is None:
        return hits
    for seed in seeds:
        doi = doi_map.get(seed)
        match = None
        for i, cand in enumerate(candidates):
            ids = cand.get("ids") or {}
            if ids.get("openalex") == seed:
                match = i
                break
            if doi and ids.get("doi") == doi:
                match = i
                break
            if seed in _member_native_ids(cand):
                match = i
                break
        hits.append({"seed": seed, "joined": match is not None,
                     "index": match})
    return hits


def cell_states(candidates, log_lines, rules=None):
    view = lit_fetch._screen_view(candidates, log_lines)
    states = []
    for i in range(len(candidates)):
        eff = view["effective"][i]
        if eff:
            states.append(eff[0])
        elif rules is not None and rules[i]:
            states.append("rule")
        else:
            states.append("unseen")
    return states

def responses(seeds, candidates, papers, view, scheme, doi_map):
    seed_count = len(seeds)
    protocol = {"scheme": {"id": scheme.get("id") or "openalex_topics",
                           "boundary": list(scheme.get("boundary") or []),
                           "labels": []}}
    scheme_view = lit_fetch._scheme_view(protocol, papers, [])
    basis_lines = lit_fetch._scheme_basis_lines(protocol, papers, scheme_view)
    captured = 0
    for seed in seeds:
        doi = doi_map.get(seed)
        for paper in papers:
            if paper.get("id") == seed or (doi and paper.get("doi") == doi):
                captured += 1
                break
    out = {
        "seeds": seed_count,
        "pool": len(candidates) if candidates is not None else 0,
        "decided": 0,
        "recall_captured": (captured, seed_count),
        "basis_lines": basis_lines,
    }
    boundary = list(scheme.get("boundary") or [])
    if not boundary:
        out["coverage"] = (None, seed_count, "RECORD_NO_SCORE")
    else:
        facets = scheme_view["facets"]
        in_count = sum(1 for s in seeds
                       if facets.get(s, ("unknown",))[0] == "in")
        out["coverage"] = (in_count, seed_count)
    if candidates is None or view is None:
        out["candidate_missing"] = True
        out["recall_candidates"] = (None, seed_count)
        out["precision"] = (None, 0)
        out["agreement"] = (None, 0, "NA_STRUCTURAL")
        out["audit_counts"] = (0, 0)
        return out
    out["candidate_missing"] = False
    hits = seed_hits(seeds, candidates, doi_map)
    includes = 0
    for hit in hits:
        if hit["joined"]:
            eff = view["effective"][hit["index"]]
            if eff and eff[0] == "include":
                includes += 1
    out["recall_candidates"] = (includes, seed_count)
    inc = exc = 0
    for eff in view["effective"]:
        if not eff:
            continue
        if eff[0] == "include":
            inc += 1
        elif eff[0] == "exclude":
            exc += 1
    out["decided"] = inc + exc
    if inc + exc == 0:
        out["precision"] = (None, 0)
    else:
        out["precision"] = (inc, inc + exc)
    audit = view["audit"]
    out["audit_counts"] = (audit["agree"], audit["audited"])
    if audit["audited"] > 0:
        out["agreement"] = (audit["agree"], audit["audited"])
    else:
        out["agreement"] = (None, 0, "NA_STRUCTURAL")
    return out


def completeness(pool_size, decide_count):
    target = min(50, pool_size)
    if decide_count >= target:
        return ("complete", target)
    return ("incomplete", target)


def main_effects(cell_values):
    out = {}
    for factor in FACTORS:
        out[factor] = {}
        plus_cells = [c for c in CELLS if CELLS[c][factor] == 1]
        minus_cells = [c for c in CELLS if CELLS[c][factor] == -1]
        for name in _RESPONSES:
            plus_vals = [cell_values[c][name] for c in plus_cells
                         if cell_values.get(c) is not None
                         and cell_values[c].get(name) is not None]
            minus_vals = [cell_values[c][name] for c in minus_cells
                          if cell_values.get(c) is not None
                          and cell_values[c].get(name) is not None]
            plus_mean = sum(plus_vals) / len(plus_vals) if plus_vals else None
            minus_mean = (sum(minus_vals) / len(minus_vals)
                          if minus_vals else None)
            effect = None
            if plus_mean is not None and minus_mean is not None:
                effect = plus_mean - minus_mean
            out[factor][name] = {"plus": plus_mean, "minus": minus_mean,
                                 "effect": effect,
                                 "plus_cells": plus_cells,
                                 "minus_cells": minus_cells}
    return out

def evaluate_thresholds(cell_values, thresholds):
    lines = []
    numeric = {k: v for k, v in (thresholds or {}).items()
               if isinstance(v, (int, float)) and not isinstance(v, bool)}
    effects = main_effects(cell_values)
    for factor in FACTORS:
        for name in RESPONSES:
            eff = effects[factor][name]
            if eff["effect"] is None:
                lines.append(
                    "main {0} {1}: effect=absent "
                    "plus_cells={2} minus_cells={3}".format(
                        factor, name, ",".join(eff["plus_cells"]),
                        ",".join(eff["minus_cells"])))
            else:
                lines.append(
                    "main {0} {1}: plus={2:.4f} minus={3:.4f} effect={4:.4f} "
                    "plus_cells={5} minus_cells={6}".format(
                        factor, name, eff["plus"], eff["minus"],
                        eff["effect"], ",".join(eff["plus_cells"]),
                        ",".join(eff["minus_cells"])))
    if not numeric:
        lines.append("thresholds: RECORD_ONLY (no numeric threshold "
                     "binds a verdict; guard vacuous)")
        for factor in FACTORS:
            eff = effects[factor]["recall_captured"]
            if eff["effect"] is None:
                lines.append(
                    "win {0}: no read (missing cells "
                    "plus={1} minus={2})".format(
                        factor, ",".join(eff["plus_cells"]),
                        ",".join(eff["minus_cells"])))
            elif eff["effect"] == 0:
                lines.append(
                    "win {0}: tie effect=0.0000 guard=vacuous".format(factor))
            else:
                direction = "plus" if eff["effect"] > 0 else "minus"
                lines.append(
                    "win {0}: direction {1} effect={2:.4f} "
                    "guard=vacuous".format(factor, direction, eff["effect"]))
        lines.append(_ALIAS_BLOCK)
        return lines, False
    failed = False
    for factor in FACTORS:
        recall_eff = effects[factor]["recall_captured"]["effect"]
        direction = None
        if recall_eff is not None and recall_eff != 0:
            direction = "plus" if recall_eff > 0 else "minus"
        suppressed = False
        for name, bar in sorted(numeric.items()):
            for cell in CELLS:
                values = cell_values.get(cell)
                if not values:
                    continue
                if CELLS[cell][factor] != (1 if direction == "plus" else -1):
                    continue
                value = values.get(name)
                if value is not None and value < bar:
                    suppressed = True
        if recall_eff is None:
            lines.append("win {0}: no read".format(factor))
        elif recall_eff == 0:
            lines.append(
                "win {0}: tie effect=0.0000 (no direction; "
                "numeric guard not applied)".format(factor))
        elif suppressed:
            failed = True
            lines.append(
                "win {0}: suppressed (numeric guard violated in "
                "{1} cells)".format(factor, direction))
        else:
            lines.append("win {0}: direction {1}".format(factor, direction))
    lines.append(_ALIAS_BLOCK)
    return lines, failed


def _fmt_pair(pair):
    if pair is None:
        return "absent"
    if len(pair) == 3:
        return pair[2]
    num, den = pair
    if num is None:
        return "absent (n={0})".format(den)
    return "{0}/{1}".format(num, den)


def score_cell(cell_dir, cell, pilot_obj):
    protocol, problems = lit_fetch.load_protocol(cell_dir)
    if problems:
        lines = ["FAIL {0}: {1}".format(cell, p) for p in problems]
        return ({"cell": cell, "failed": True, "complete": "incomplete",
                 "pool": 0, "decided": 0}, lines, True)
    knob = cell_knobs(cell, pilot_obj)
    conformance = cell_protocol_problems(cell, protocol, pilot_obj, knob)
    proto_view = dict(protocol)
    pilot_scheme = pilot_obj.get("scheme") or {}
    proto_view["scheme"] = {"id": pilot_scheme.get("id") or "openalex_topics",
                            "boundary": knob["boundary"], "labels": []}
    screen_log, screen_problems = lit_fetch._screen_load_log(cell_dir)
    scheme = proto_view["scheme"]
    declared = set(scheme.get("labels") or [])
    scheme_log, scheme_problems = lit_fetch._scheme_load_log(cell_dir, declared)
    fail_lines = ["FAIL {0}: {1}".format(cell, x) for x in conformance]
    fail_lines += ["FAIL {0}: {1}".format(cell, x) for x in screen_problems]
    fail_lines += ["FAIL {0}: {1}".format(cell, x) for x in scheme_problems]
    cands, reason = read_candidates(cell_dir)
    papers, paper_reasons = read_papers(cell_dir)
    fail_lines += ["FAIL {0}: corrupt papers/{1}".format(cell, r)
                   for r in paper_reasons]
    seeds = list(pilot_obj.get("seeds") or [])
    _, prereg = load_pilot(cell_dir.parents[1])
    doi_map = prereg["dois"]
    view = None
    if cands is not None:
        view = lit_fetch._screen_view(cands, screen_log)
    resp = responses(seeds, cands, papers, view, scheme, doi_map)
    pool = len(cands) if cands is not None else 0
    decide_lines = sum(1 for l in screen_log if l.get("event") == "decide")
    status, target = completeness(pool, decide_lines)
    if knob["depth"] == "llm-audit" and view is not None:
        audit = view["audit"]
        if audit["llm"] > 0 and audit["audited"] < audit["need"]:
            fail_lines.append(
                "FAIL {0}: depth llm-audit audit incomplete "
                "audited={1} need={2} llm={3}".format(
                    cell, audit["audited"], audit["need"], audit["llm"]))
    capture_problems = _basis_capture_problems(cell_dir, resp["basis_lines"])
    fail_lines += ["FAIL {0}: {1}".format(cell, x) for x in capture_problems]
    capture = cell_dir / "scheme.stdout.txt"
    if not capture.exists():
        status = "incomplete"
    values = {"cell": cell, "pool": pool, "decided": resp["decided"],
              "complete": status}
    for name in _RESPONSES:
        if name == "recall_candidates":
            pair = resp["recall_candidates"]
        elif name == "recall_captured":
            pair = resp["recall_captured"]
        elif name == "precision":
            pair = resp["precision"]
        elif name == "coverage":
            pair = resp["coverage"]
        else:
            pair = resp["agreement"]
        values[name] = None
        if pair[0] is not None and pair[1]:
            values[name] = pair[0] / pair[1]
    levels = ",".join(knob["levels"])
    lines = list(fail_lines)
    lines.append("cell {0}: levels={1} pool={2} decided={3} "
                 "complete={4} target={5}".format(
                     cell, levels, pool, resp["decided"], status, target))
    if reason is not None:
        lines.append("cell {0}: candidates missing ({1})".format(cell, reason))
    lines.append("cell {0}: recall_candidates={1} recall_captured={2} "
                 "precision={3} coverage={4} agreement={5}".format(
                     cell, _fmt_pair(resp["recall_candidates"]),
                     _fmt_pair(resp["recall_captured"]),
                     _fmt_pair(resp["precision"]),
                     _fmt_pair(resp["coverage"]),
                     _fmt_pair(resp["agreement"])))
    lines.append("cell {0}: audit agree/audited={1}/{2}".format(
        cell, resp["audit_counts"][0], resp["audit_counts"][1]))
    for basis in resp["basis_lines"]:
        lines.append("cell {0}: {1}".format(cell, basis))
    failed = bool(fail_lines)
    if failed:
        values = {"cell": cell, "failed": True, "complete": status,
                  "pool": pool, "decided": resp["decided"]}
        for name in RESPONSES:
            values[name] = None
    return values, lines, failed

def _earliest_search_at(cells_root):
    earliest = None
    for cell in CELLS:
        log_path = cells_root / cell / "search" / "log.jsonl"
        if not log_path.exists():
            continue
        for raw in log_path.read_text(encoding="utf-8").splitlines():
            if not raw.strip():
                continue
            try:
                entry = json.loads(raw)
            except ValueError:
                continue
            run_at = entry.get("run_at")
            if isinstance(run_at, str):
                day = run_at[:10]
                if earliest is None or day < earliest:
                    earliest = day
    return earliest


def main(argv):
    if len(argv) != 2:
        print("error: usage: doe_score.py <pilot-dir>", file=sys.stderr)
        return 2
    pilot = pathlib.Path(argv[1])
    if not pilot.is_dir():
        print("error: pilot directory absent: {0}".format(pilot),
              file=sys.stderr)
        return 2
    try:
        pilot_obj, prereg = load_pilot(pilot)
    except (OSError, ValueError) as exc:
        print("error: cannot load pilot in {0}: {1}".format(pilot, exc),
              file=sys.stderr)
        return 2
    seeds = resolve_seeds(prereg["seeds"], pilot_obj.get("seeds") or [],
                          prereg["dois"])
    cells_root = pilot / "cells"
    commit_at = prereg["commit_at"]
    earliest = _earliest_search_at(cells_root) if cells_root.exists() else None
    if commit_at and earliest and commit_at > earliest:
        print("warn: preregistration commit {0} postdates earliest "
              "cell search {1}".format(commit_at, earliest))
    if not cells_root.exists():
        print("no live data: cells/ absent")
    if not seeds["ok"]:
        print("warn: seeds not frozen: {0}".format(seeds["detail"]))
    cell_values = {}
    any_failed = False
    for cell in sorted(CELLS):
        cell_dir = cells_root / cell
        if not cell_dir.is_dir():
            cell_values[cell] = None
            print("cell {0}: missing (no tree at {1})".format(cell, cell_dir))
            continue
        values, lines, failed = score_cell(cell_dir, cell, pilot_obj)
        cell_values[cell] = None if failed else values
        any_failed = any_failed or failed
        for line in lines:
            print(line)
    thresholds = prereg.get("thresholds") or {}
    analysis, threshold_failed = evaluate_thresholds(cell_values, thresholds)
    print("analysis:")
    for line in analysis:
        print(line)
    print("preregistration: commit={0} amendments={1}".format(
        commit_at or "absent", prereg["amendments"]))
    if any_failed or threshold_failed:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
